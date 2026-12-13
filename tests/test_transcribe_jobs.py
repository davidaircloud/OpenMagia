"""Milestone 4 (round-10 P1) — transcription as CANCELLABLE JOBS.

The native review required routing local transcription through a job/cancel
lifecycle instead of running it synchronously inside the HTTP handler. These
tests pin, without any real provider or model weights:

* the honest degradation contract at the HTTP layer (503 + SRT/VTT hint when
  no local provider is installed — previously only tested at the nle layer),
* the queued -> done / error / cancelled lifecycle of a job,
* cancellation of a running job (the provider's cancel_event is set and the
  worker settles the job in "cancelled"),
* project isolation: one project can neither read nor cancel another
  project's job,
* the bounded concurrent-job cap (429) and scratch-workdir cleanup.

The provider itself is faked; nothing imports faster-whisper, spawns a real
transcriber or touches the network.
"""
import json
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import server

CUES = [{"start": 0.0, "end": 1.5, "text": "Hello"},
        {"start": 2.0, "end": 3.25, "text": "World"}]
PROVIDER = {"kind": "cli", "command": "whisper-cli", "path": "/bin/whisper-cli",
            "note": "local whisper CLI; audio never leaves this machine"}


def project(slug="t-transcribe"):
    return {"slug": slug,
            "media": [{"id": "m1", "name": "clip a", "kind": "video", "src": "a.mp4"}],
            "tracks": [{"id": "V1", "kind": "video", "name": "Video 1", "clips": []},
                       {"id": "A1", "kind": "audio", "name": "Audio 1", "clips": []}],
            "subtitles": {"cues": []}}


def wait_for(jid, states, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        payload, code = server.transcription_job_status(jid, "t-transcribe")
        if payload["state"] in states:
            return payload
        time.sleep(0.02)
    raise AssertionError(f"job {jid} never reached {states}")


def wait_running(jid, timeout=5.0):
    """Wait until the worker thread actually claimed the job."""
    return wait_for(jid, {"running", "done", "error", "cancelled"}, timeout)


class TranscribeJobTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(__file__).parent  # unused placeholder; jobs use PROJECTS
        patcher = mock.patch.object(server, "PROJECTS", Path(
            __import__("tempfile").mkdtemp(prefix="om-tjobs-")))
        self.projects = patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(__import__("shutil").rmtree, str(self.projects), ignore_errors=True)
        # never leak worker threads between tests
        self.addCleanup(self._drain_jobs)

    def _drain_jobs(self):
        with server.transcribe_jobs_lock:
            jobs = list(server.transcribe_jobs.values())
            for job in jobs:
                job["cancel"].set()
        deadline = time.time() + 5
        while time.time() < deadline and any(
                j["state"] in ("queued", "running") for j in jobs):
            time.sleep(0.02)
        with server.transcribe_jobs_lock:
            server.transcribe_jobs.clear()

    def start(self, proj=None, model="base"):
        return server.start_transcription_job(proj or project(), "m1", model)

    # -- validation + honest degradation -----------------------------------

    def test_unknown_media_is_404(self):
        with mock.patch.object(server.nle, "find_transcriber", return_value=PROVIDER):
            payload, code = server.start_transcription_job(project(), "nope")
        self.assertEqual(code, 404)
        self.assertIn("no such media", payload["error"])

    def test_no_provider_is_503_with_import_hint(self):
        with mock.patch.object(server.nle, "find_transcriber", return_value=None):
            payload, code = self.start()
        self.assertEqual(code, 503)
        self.assertIn("import an SRT/VTT", payload["error"])

    # -- lifecycle ------------------------------------------------------------

    def test_done_job_holds_cues_and_cleans_workdir(self):
        seen = {}

        def fake(media_path, workdir, provider=None, model="base", cancel_event=None):
            # mirror nle.transcribe_media: the provider works inside workdir
            Path(workdir).mkdir(parents=True, exist_ok=True)
            seen["workdir_exists"] = Path(workdir).is_dir()
            return CUES, dict(PROVIDER, model=model)

        with mock.patch.object(server.nle, "find_transcriber", return_value=PROVIDER), \
                mock.patch.object(server.nle, "transcribe_media", side_effect=fake):
            payload, code = self.start()
            self.assertEqual(code, 200)
            self.assertEqual(payload["state"], "queued")
            done = wait_for(payload["jobId"], {"done"})
        self.assertTrue(seen["workdir_exists"])
        self.assertEqual(done["cues"], CUES)
        self.assertEqual(done["provider"]["model"], "base")
        # error cleanup: the per-job scratch dir is gone after finishing
        uploads = self.projects / "t-transcribe" / "uploads"
        self.assertFalse(list(uploads.glob("transcribe-*")))

    def test_error_job_keeps_the_provider_message(self):
        def fake(media_path, workdir, provider=None, model="base", cancel_event=None):
            raise RuntimeError("local faster-whisper weights for 'tiny' are not installed")

        with mock.patch.object(server.nle, "find_transcriber", return_value=PROVIDER), \
                mock.patch.object(server.nle, "transcribe_media", side_effect=fake):
            payload, code = self.start(model="tiny")
            failed = wait_for(payload["jobId"], {"error", "cancelled"})
        self.assertEqual(failed["state"], "error")  # not mislabelled cancelled
        self.assertIn("not installed", failed["error"])

    def test_cancel_stops_a_running_job(self):
        def fake(media_path, workdir, provider=None, model="base", cancel_event=None):
            self.assertIsNotNone(cancel_event, "worker must pass its cancel event")
            if cancel_event.wait(5):
                raise RuntimeError("transcription cancelled")
            return CUES, PROVIDER

        with mock.patch.object(server.nle, "find_transcriber", return_value=PROVIDER), \
                mock.patch.object(server.nle, "transcribe_media", side_effect=fake):
            payload, code = self.start()
            jid = payload["jobId"]
            wait_for(jid, {"running"})
            cancel_payload, cancel_code = server.cancel_transcription_job(jid, "t-transcribe")
            self.assertEqual(cancel_code, 200)
            self.assertEqual(cancel_payload["state"], "cancelling")
            stopped = wait_for(jid, {"cancelled", "done"})
        self.assertEqual(stopped["state"], "cancelled")
        self.assertNotIn("cues", stopped)  # no result payload on a cancelled job

    def test_precancelled_job_reports_cancelled(self):
        gate = threading.Event()

        def fake(media_path, workdir, provider=None, model="base", cancel_event=None):
            gate.wait(5)  # keep the worker from starting before the cancel lands
            if cancel_event.is_set():
                raise RuntimeError("transcription cancelled")
            return CUES, PROVIDER

        with mock.patch.object(server.nle, "find_transcriber", return_value=PROVIDER), \
                mock.patch.object(server.nle, "transcribe_media", side_effect=fake):
            payload, _ = self.start()
            jid = payload["jobId"]
            server.cancel_transcription_job(jid, "t-transcribe")
            gate.set()
            stopped = wait_for(jid, {"cancelled", "done"})
        self.assertEqual(stopped["state"], "cancelled")  # cancel beat the worker

    def test_finished_job_cancel_reports_final_state(self):
        with mock.patch.object(server.nle, "find_transcriber", return_value=PROVIDER), \
                mock.patch.object(server.nle, "transcribe_media",
                                  return_value=(CUES, PROVIDER)):
            payload, _ = self.start()
            wait_for(payload["jobId"], {"done"})
            cancel_payload, code = server.cancel_transcription_job(
                payload["jobId"], "t-transcribe")
        self.assertEqual(code, 200)
        self.assertEqual(cancel_payload["state"], "done")

    # -- project isolation ------------------------------------------------------

    def test_other_project_cannot_read_or_cancel_the_job(self):
        gate = threading.Event()

        def fake(media_path, workdir, provider=None, model="base", cancel_event=None):
            gate.wait(5)
            if cancel_event.is_set():
                raise RuntimeError("transcription cancelled")
            return CUES, PROVIDER

        with mock.patch.object(server.nle, "find_transcriber", return_value=PROVIDER), \
                mock.patch.object(server.nle, "transcribe_media", side_effect=fake):
            payload, _ = self.start()
            jid = payload["jobId"]
            payload_b, code_b = server.transcription_job_status(jid, "some-other-project")
            cancel_b, code_c = server.cancel_transcription_job(jid, "some-other-project")
            gate.set()
        self.assertEqual(code_b, 404)
        self.assertEqual(code_c, 404)
        self.assertNotIn("cues", payload_b)

    # -- bounded background work ---------------------------------------------------

    def test_concurrent_job_cap(self):
        gate = threading.Event()

        def fake(media_path, workdir, provider=None, model="base", cancel_event=None):
            gate.wait(5)
            if cancel_event.is_set():
                raise RuntimeError("transcription cancelled")
            return CUES, PROVIDER

        with mock.patch.object(server, "MAX_TRANSCRIBE_JOBS", 2), \
                mock.patch.object(server.nle, "find_transcriber", return_value=PROVIDER), \
                mock.patch.object(server.nle, "transcribe_media", side_effect=fake):
            first, _ = self.start()
            second, _ = self.start()
            third, code = self.start()
            self.assertEqual(code, 429)
            self.assertIn("already running", third["error"])
            # release only after both workers are actually running
            wait_running(first["jobId"])
            wait_running(second["jobId"])
            gate.set()
            wait_for(first["jobId"], {"cancelled", "done"})
            wait_for(second["jobId"], {"cancelled", "done"})


class TranscribeHttpContractTests(unittest.TestCase):
    """Handler-level contract (round-5 reviewer improvement): the exact HTTP
    shapes the UI relies on, over a real in-process server on an ephemeral
    port with an isolated projects directory."""

    @classmethod
    def setUpClass(cls):
        import shutil
        import tempfile
        cls.tmp = Path(tempfile.mkdtemp(prefix="om-tjobs-http-"))
        cls._patch = mock.patch.object(server, "PROJECTS", cls.tmp)
        cls._patch.start()
        (cls.tmp / "t-transcribe").mkdir()
        (cls.tmp / "t-transcribe" / "project.json").write_text(json.dumps(project()))
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        import shutil
        cls.server.shutdown()
        cls.server.server_close()
        cls._patch.stop()
        shutil.rmtree(str(cls.tmp), ignore_errors=True)

    def call(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_503_and_job_flow_over_http(self):
        with mock.patch.object(server.nle, "find_transcriber", return_value=None):
            code, payload = self.call("POST", "/api/subtitles/transcribe",
                                      {"mediaId": "m1"})
        self.assertEqual(code, 503)
        self.assertIn("import an SRT/VTT", payload["error"])

        with mock.patch.object(server.nle, "find_transcriber", return_value=PROVIDER), \
                mock.patch.object(server.nle, "transcribe_media",
                                  return_value=(CUES, PROVIDER)):
            code, payload = self.call("POST", "/api/subtitles/transcribe",
                                      {"mediaId": "m1"})
            self.assertEqual(code, 200)
            self.assertEqual(payload["state"], "queued")
            jid = payload["jobId"]
            deadline = time.time() + 5
            while time.time() < deadline:
                code, status = self.call("GET", f"/api/subtitles/transcribe/{jid}")
                if status["state"] == "done":
                    break
                time.sleep(0.02)
            self.assertEqual(code, 200)
            self.assertEqual(status["state"], "done")
            self.assertEqual(status["cues"], CUES)
            self.assertEqual(status["provider"]["command"], "whisper-cli")

        code, payload = self.call("GET", "/api/subtitles/transcribe/doesnotexist")
        self.assertEqual(code, 404)
        code, payload = self.call("POST", "/api/subtitles/transcribe/doesnotexist/cancel")
        self.assertEqual(code, 404)
        code, payload = self.call("POST", "/api/subtitles/transcribe",
                                  {"mediaId": "missing"})
        self.assertEqual(code, 404)


if __name__ == "__main__":
    unittest.main()
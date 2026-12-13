"""Milestone 4 — subtitles: cue model, SRT/VTT round-trips, burn-in gate and
the optional local transcription providers (all external commands mocked)."""
import collections
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import nle
import server

CUES = [{"start": 0.0, "end": 1.5, "text": "Hello"},
        {"start": 2.0, "end": 3.25, "text": "World"}]


class CueModelTests(unittest.TestCase):
    def test_time_formatting(self):
        self.assertEqual(nle.format_subtitle_time(3661.005, "srt"), "01:01:01,005")
        self.assertEqual(nle.format_subtitle_time(65.5, "vtt"), "00:01:05.500")

    def test_srt_and_vtt_layout(self):
        srt = nle.cues_to_subtitle_text(CUES, "srt")
        self.assertTrue(srt.startswith("1\n00:00:00,000 --> 00:00:01,500\nHello\n"))
        vtt = nle.cues_to_subtitle_text(CUES, "vtt")
        self.assertTrue(vtt.startswith("WEBVTT\n"))
        self.assertIn("00:00:02,000 --> ", srt)
        self.assertNotIn("00:00:02,000", vtt)  # vtt uses dots
        with self.assertRaises(ValueError):
            nle.cues_to_subtitle_text(CUES, "ass")

    def test_validate_cues_sorts_and_rejects(self):
        self.assertEqual(nle.validate_cues(list(reversed(CUES))), CUES)
        self.assertIsNone(nle.validate_cues("nope"))
        self.assertIsNone(nle.validate_cues([{"start": 2, "end": 1, "text": "x"}]))
        self.assertEqual(nle.validate_cues([{"start": 0, "end": 1, "text": "  "}]), [])
        self.assertEqual(nle.validate_cues([{"start": -5, "end": 1, "text": "clamped"}]),
                         [{"start": 0.0, "end": 1.0, "text": "clamped"}])

    def test_parse_round_trip(self):
        srt = nle.cues_to_subtitle_text(CUES, "srt")
        self.assertEqual(nle.parse_subtitle_text(srt, "srt"), CUES)
        vtt = nle.cues_to_subtitle_text(CUES, "vtt")
        self.assertEqual(nle.parse_subtitle_text(vtt, "vtt"), CUES)

    def test_parse_ignores_junk_blocks(self):
        text = "1\nnot a time\nxx\n\n2\n00:00:01,000 --> 00:00:02,000\nkept\n"
        self.assertEqual(nle.parse_subtitle_text(text), 
                         [{"start": 1.0, "end": 2.0, "text": "kept"}])

    def test_write_subtitle_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = nle.write_subtitle_file(CUES, "srt", Path(tmp) / "a.srt")
            self.assertEqual(nle.parse_subtitle_text(Path(path).read_text()), CUES)


class BurnInGateTests(unittest.TestCase):
    def test_burn_in_filter_escapes_path_and_styles(self):
        vf = nle.burn_in_subtitle_vf("/tmp/a b/x.srt", "FontSize=30")
        self.assertTrue(vf.startswith("subtitles=filename='/tmp/a b"))
        self.assertIn("force_style='FontSize=30'", vf)

    def test_support_detection_uses_ffmpeg_filter_list(self):
        nle._sub_support_cache.clear()
        with mock.patch.object(nle.shutil, "which", return_value="ffmpeg"), \
                mock.patch.object(nle, "run", return_value=SimpleNamespace(
                        returncode=0, stdout=" ... subtitles V->V ... \n", stderr="")):
            self.assertTrue(nle.subtitle_support()["available"])
        nle._sub_support_cache.clear()
        with mock.patch.object(nle.shutil, "which", return_value=None):
            self.assertFalse(nle.subtitle_support()["available"])
        nle._sub_support_cache.clear()

    def test_export_refuses_burn_in_without_libass(self):
        project = {"name": "subs", "media": [], "canvas": {"width": 64, "height": 64},
                   "tracks": [{"id": "V1", "kind": "video", "muted": False,
                               "clips": [{"id": "c", "mediaId": "m", "start": 0, "in": 0, "out": 1}]}],
                   "subtitles": {"cues": CUES, "burnIn": True}}
        with mock.patch.object(nle, "subtitle_support", return_value={"available": False, "reason": "needs libass"}):
            with tempfile.TemporaryDirectory() as tmp:
                with self.assertRaises(RuntimeError) as ctx:
                    nle.export_project(project, tmp)
        self.assertIn("libass", str(ctx.exception))


class TranscriberTests(unittest.TestCase):
    def test_no_provider_is_not_an_error_state_for_the_editor(self):
        with mock.patch.object(nle.shutil, "which", return_value=None):
            with mock.patch.object(nle, "_faster_whisper_installed", return_value=False):
                self.assertIsNone(nle.find_transcriber())
                with self.assertRaises(RuntimeError) as ctx:
                    nle.transcribe_media("x.mp4", "wd")
        self.assertIn("import an SRT/VTT", str(ctx.exception))

    def test_transcribe_runs_local_cli_and_parses_srt(self):
        srt = nle.cues_to_subtitle_text(CUES, "srt")
        def fake_run(cmd, workdir, cancel_event=None):
            Path(workdir, "media.srt").write_text(srt)
            return 0, "", ""
        with mock.patch.object(nle, "_run_provider", side_effect=fake_run) as run:
            provider = {"command": "whisper-cli", "path": "/bin/whisper-cli"}
            with tempfile.TemporaryDirectory() as tmp:
                cues, used = nle.transcribe_media("x.wav", tmp, provider=provider)
        self.assertEqual(cues, CUES)
        self.assertEqual(used["command"], "whisper-cli")
        # the child runs inside the job workdir (round-10 cwd regression)
        self.assertEqual(str(run.call_args.args[1]), tmp)

    def test_transcribe_failure_raises_clearly(self):
        with mock.patch.object(nle, "_run_provider", return_value=(1, "", "model missing")):
            with tempfile.TemporaryDirectory() as tmp:
                with self.assertRaises(RuntimeError) as ctx:
                    nle.transcribe_media("x.wav", tmp,
                                         provider={"command": "whisper", "path": "/bin/whisper"})
        self.assertIn("model missing", str(ctx.exception))

    def test_provider_child_receives_workdir_cwd(self):
        """Regression: the CLI backend previously called run(cmd, cwd=...) on
        a run() that accepted no cwd — every real CLI transcription died with
        TypeError. _run_provider must launch inside the job workdir."""
        seen = {}
        class FakeProc:
            returncode = 0
            def communicate(self, timeout=None):
                return "", ""
        def fake_popen(cmd, **kw):
            seen["cwd"] = kw.get("cwd")
            return FakeProc()
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(nle.subprocess, "Popen", side_effect=fake_popen):
                code, out, err = nle._run_provider(["whisper-cli", "x.wav"], tmp)
        self.assertEqual(code, 0)
        self.assertEqual(seen["cwd"], str(tmp))

    def test_precancelled_event_raises_before_spawning(self):
        event = threading.Event()
        event.set()
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(nle.subprocess, "Popen") as popen:
            with self.assertRaises(RuntimeError) as ctx:
                nle._run_provider(["whisper-cli"], tmp, cancel_event=event)
        popen.assert_not_called()
        self.assertIn("cancelled", str(ctx.exception))

    def test_cancellation_during_run_terminates_child(self):
        class FakeProc:
            returncode = 0
            terminated = False
            def communicate(self, timeout=None):
                # the provider finishes just as the user cancels
                event.set()
                return "", ""
        event = threading.Event()
        proc = FakeProc()
        proc.terminate = lambda: setattr(proc, "terminated", True)
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(nle.subprocess, "Popen", return_value=proc):
            with self.assertRaises(RuntimeError) as ctx:
                nle._run_provider(["whisper-cli"], tmp, cancel_event=event)
        self.assertIn("cancelled", str(ctx.exception))


class ModuleTranscriberTests(unittest.TestCase):
    """faster-whisper module backend (round-9 M4 step): detection is
    importability-only, weights must already exist locally (no automatic
    downloads), and module output carries word-level timings, per-word
    confidence and language metadata. All external pieces are faked — no
    module install, no weights, no network."""

    Word = collections.namedtuple("Word", ["start", "end", "word", "probability"])
    Seg = collections.namedtuple("Seg", ["start", "end", "text", "words"])
    Info = collections.namedtuple("Info", ["language", "language_probability"])

    def _fake_faster_whisper(self, calls):
        outer = self

        class FakeModel:
            def __init__(self, weights, device=None):
                calls.append(("init", weights, device))

            def transcribe(self, path, **kw):
                calls.append(("transcribe", path, kw))
                segs = [outer.Seg(0.0, 1.2, " hola mundo ",
                                  [outer.Word(0.0, 0.5, " hola", 0.97),
                                   outer.Word(0.5, 1.2, " mundo", 0.88)]),
                        outer.Seg(2.0, 2.4, " ", [])]  # textless -> skipped
                return iter(segs), outer.Info("es", 0.934)

        module = types.ModuleType("faster_whisper")
        module.WhisperModel = FakeModel
        module.__version__ = "1.2.1"
        return module

    def test_detection_uses_importability_only(self):
        import importlib.util as ilu
        with mock.patch.object(ilu, "find_spec", return_value=None):
            self.assertFalse(nle._faster_whisper_installed())
        with mock.patch.object(ilu, "find_spec", return_value=object()):
            self.assertTrue(nle._faster_whisper_installed())
        with mock.patch.object(ilu, "find_spec", side_effect=ImportError("boom")):
            self.assertFalse(nle._faster_whisper_installed())

    def test_module_backend_detected_when_cli_absent(self):
        with mock.patch.object(nle.shutil, "which", return_value=None):
            with mock.patch.object(nle, "_faster_whisper_installed", return_value=True):
                provider = nle.find_transcriber()
        self.assertEqual(provider["kind"], "module")
        self.assertEqual(provider["command"], "faster-whisper")
        self.assertIn("never leaves this machine", provider["note"])

    def test_cli_backend_still_preferred_when_present(self):
        with mock.patch.object(nle.shutil, "which", return_value="/bin/whisper"):
            with mock.patch.object(nle, "_faster_whisper_installed", return_value=True):
                provider = nle.find_transcriber()
        self.assertEqual(provider["kind"], "cli")

    def test_missing_weights_raise_and_no_module_is_touched(self):
        calls = []
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict("os.environ", {"HF_HOME": tmp}), \
                mock.patch.dict(sys.modules, {"faster_whisper": self._fake_faster_whisper(calls)}):
            with self.assertRaises(RuntimeError) as ctx:
                nle._transcribe_with_module("x.wav", "tiny", tmp)
        self.assertIn("not installed", str(ctx.exception))
        self.assertIn("docs/TRANSCRIPTION.md", str(ctx.exception))
        self.assertEqual(calls, [])  # fake WhisperModel never constructed

    def test_local_directory_weights_pass_through(self):
        calls = []
        with tempfile.TemporaryDirectory() as model_dir, \
                tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(sys.modules, {"faster_whisper": self._fake_faster_whisper(calls)}):
            Path(model_dir, "model.bin").write_text("fake")
            cues, provider = nle._transcribe_with_module("x.wav", model_dir, tmp)
        self.assertEqual(calls[0][1], model_dir)
        self.assertEqual(cues[0]["text"], "hola mundo")
        self.assertEqual(provider["language"], "es")

    def test_cached_hf_snapshot_resolves_without_download(self):
        with tempfile.TemporaryDirectory() as tmp:
            hub = Path(tmp) / "hub" / "models--Systran--faster-whisper-tiny" / "snapshots"
            (hub / "aaa111").mkdir(parents=True)  # snapshot without weights
            (hub / "bbb222").mkdir(parents=True)
            (hub / "bbb222" / "model.bin").write_text("fake")
            with mock.patch.dict("os.environ", {"HF_HOME": tmp}):
                resolved = nle._local_whisper_model_dir("tiny")
        self.assertEqual(resolved, str(hub / "bbb222"))

    def test_module_transcribe_returns_word_level_metadata(self):
        calls = []
        with tempfile.TemporaryDirectory() as model_dir, \
                tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(sys.modules, {"faster_whisper": self._fake_faster_whisper(calls)}):
            Path(model_dir, "model.bin").write_text("fake")
            cues, provider = nle._transcribe_with_module("x.wav", model_dir, tmp)
        self.assertEqual(len(cues), 1)  # textless segment skipped
        cue = cues[0]
        self.assertEqual((cue["start"], cue["end"], cue["text"]), (0.0, 1.2, "hola mundo"))
        self.assertEqual([w["text"] for w in cue["words"]], ["hola", "mundo"])
        self.assertEqual(cue["words"][1]["confidence"], 0.88)
        self.assertEqual(cue["confidence"], round((0.97 + 0.88) / 2, 3))
        self.assertEqual(provider["kind"], "module")
        self.assertEqual(provider["language"], "es")
        self.assertEqual(provider["languageProbability"], 0.934)
        self.assertEqual(provider["libraryVersion"], "1.2.1")
        self.assertTrue(calls[-1][2]["word_timestamps"])  # word timings requested

    def test_transcribe_media_routes_module_provider(self):
        sentinel = ([{"start": 0.0, "end": 1.0, "text": "x"}],
                    {"kind": "module", "command": "faster-whisper"})
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(nle, "_transcribe_with_module",
                                   return_value=sentinel) as m:
                with mock.patch.object(nle, "run") as run:
                    cues, provider = nle.transcribe_media(
                        "x.wav", tmp, provider={"kind": "module", "command": "faster-whisper"})
        self.assertEqual(cues, sentinel[0])
        self.assertEqual(provider["kind"], "module")
        m.assert_called_once()
        run.assert_not_called()  # never shells out for the module backend

    def test_precancelled_module_job_raises_before_model_load(self):
        calls = []
        event = threading.Event()
        event.set()
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(sys.modules,
                                 {"faster_whisper": self._fake_faster_whisper(calls)}):
                with self.assertRaises(RuntimeError) as ctx:
                    nle._transcribe_with_module("x.wav", "tiny", tmp,
                                                cancel_event=event)
        self.assertIn("cancelled", str(ctx.exception))
        self.assertEqual(calls, [])  # weights check and module load never reached

    def test_module_backend_stops_at_segment_boundary_on_cancel(self):
        outer = self
        event = threading.Event()
        class CancelModel:
            def __init__(self, weights, device=None):
                pass
            def transcribe(self, path, **kw):
                def gen():
                    yield outer.Seg(0.0, 1.0, " first ", [])
                    event.set()  # the user cancels while segment 2 renders
                    yield outer.Seg(1.0, 2.0, " second ", [])
                return gen(), outer.Info("en", 0.9)
        module = types.ModuleType("faster_whisper")
        module.WhisperModel = CancelModel
        with tempfile.TemporaryDirectory() as model_dir, \
                tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(sys.modules, {"faster_whisper": module}):
            Path(model_dir, "model.bin").write_text("fake")
            with self.assertRaises(RuntimeError) as ctx:
                nle._transcribe_with_module("x.wav", model_dir, tmp,
                                            cancel_event=event)
        self.assertIn("cancelled", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
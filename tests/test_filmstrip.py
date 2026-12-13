"""Milestone 1: cached visible-range timeline filmstrips.

Covered here: the nle timestamp sampler (clamping, scaling, failure paths),
the server-side FilmstripCache (poster-first response, dedup by source
fingerprint + time bucket + width, bounded background queue, source-change
invalidation) and the POST /api/filmstrip contract at the cache boundary.
FFmpeg itself is mocked, matching the existing NLE test style.
"""
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import nle
import server


def fake_run_factory(commands, release=None):
    """Fake nle.run: records commands and writes a tiny JPEG for -frames:v."""
    def fake_run(command):
        commands.append(command)
        if release is not None:
            release.wait(5)
        if "-frames:v" in command:
            Path(command[-1]).write_bytes(b"\xff\xd8\xff\xd9")
        if "frame=best_effort_timestamp_time" in command:
            return SimpleNamespace(returncode=0, stderr="", stdout="")
        return SimpleNamespace(returncode=0, stderr="", stdout='{"streams":[],"format":{"duration":"8"}}')
    return fake_run


class SampleThumbTests(unittest.TestCase):
    def test_low_fps_source_clamps_to_last_frame_interval(self):
        commands = []
        info = {"duration": 4.0, "streams": [{"avg_frame_rate": "5/1"}]}
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(nle, "probe", return_value=info), \
                mock.patch.object(nle, "run", side_effect=fake_run_factory(commands)):
            out = Path(tmp) / "tile.jpg"
            # 5fps source: last frame is at 3.8s, so 3.9 must clamp to 3.8
            self.assertEqual(nle.sample_thumb(Path(tmp) / "v.mp4", out, 3.9, 160), out)
        cmd = commands[0]
        self.assertEqual(cmd[cmd.index("-ss") + 1], "3.800")

    def test_midfile_fast_seek_miss_falls_back_to_accurate_seek(self):
        # Simulate a source where the fast-seek attempt exits 0 but writes
        # no file mid-clip; the accurate output-seek retry must succeed.
        calls = []

        def fake_run(command):
            calls.append(command)
            if "-frames:v" in command and "-ss" in command and command.index("-ss") > command.index("-i"):
                Path(command[-1]).write_bytes(b"\xff\xd8\xff\xd9")
            return SimpleNamespace(returncode=0, stderr="", stdout="")

        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(nle, "probe", return_value={"duration": 8.0}), \
                mock.patch.object(nle, "run", side_effect=fake_run):
            out = Path(tmp) / "tile.jpg"
            self.assertEqual(nle.sample_thumb(Path(tmp) / "v.mp4", out, 4.0, 160), out)
        self.assertEqual(len(calls), 2)
        first, second = calls
        self.assertLess(first.index("-ss"), first.index("-i"))  # fast seek first
        self.assertGreater(second.index("-ss"), second.index("-i"))  # accurate retry

    def test_end_of_clip_fallback_uses_bounded_sseof(self):
        # Near EOF the fallback must stay cheap: a bounded -sseof window
        # instead of decoding the whole file from 0.
        calls = []

        def fake_run(command):
            calls.append(command)
            if "-sseof" in command:
                Path(command[-1]).write_bytes(b"\xff\xd8\xff\xd9")
            return SimpleNamespace(returncode=0, stderr="", stdout="")

        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(nle, "probe", return_value={"duration": 8.0}), \
                mock.patch.object(nle, "run", side_effect=fake_run):
            out = Path(tmp) / "tile.jpg"
            self.assertEqual(nle.sample_thumb(Path(tmp) / "v.mp4", out, 7.9, 160), out)
        self.assertEqual(len(calls), 2)
        second = calls[1]
        self.assertIn("-sseof", second)
        back = float(second[second.index("-sseof") + 1].lstrip("-"))
        # ts=7.9, dur=8.0, interval=0.04 -> back ~0.18s, far below full length
        self.assertLess(back, 1.0)
        self.assertGreater(back, 0.0)
        self.assertLess(second.index("-sseof"), second.index("-i"))  # input seek

    def test_sample_thumb_uses_real_probe_payload_shape(self):
        # Drive sample_thumb through the ACTUAL nle.probe ffprobe call so the
        # mocked payload cannot diverge from production. The fake ffprobe only
        # reports fields the -show_entries list asks for (ffprobe semantics):
        # if probe ever stopped requesting avg_frame_rate/r_frame_rate the
        # low-fps clamp regresses to the 0.04 default and this fails.
        commands = []

        def fake_run(command):
            commands.append(command)
            if "-show_entries" in command:
                stream_keys = set()
                for i, part in enumerate(command):
                    if part == "-show_entries" and command[i + 1].startswith("stream="):
                        stream_keys.update(command[i + 1][len("stream="):].split(","))
                stream = {}
                for key, value in (("width", 320), ("height", 240),
                                   ("avg_frame_rate", "5/1"), ("r_frame_rate", "5/1")):
                    if key in stream_keys:
                        stream[key] = value
                return SimpleNamespace(returncode=0, stderr="",
                                       stdout=json.dumps({"streams": [stream],
                                                          "format": {"duration": "4.0"}}))
            if "-frames:v" in command:
                # emulate the 5fps/4s fixture: last frame at 3.8s; a fast seek
                # to 3.800 succeeds, anything past it writes nothing (rc 234)
                if "-ss" in command:
                    if float(command[command.index("-ss") + 1]) > 3.8 + 1e-6:
                        return SimpleNamespace(returncode=234, stderr="past last frame", stdout="")
                Path(command[-1]).write_bytes(b"\xff\xd8\xff\xd9")
            return SimpleNamespace(returncode=0, stderr="", stdout="")

        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(nle.shutil, "which", return_value="/fake/ffprobe"), \
                mock.patch.object(nle, "run", side_effect=fake_run):
            out = Path(tmp) / "tile.jpg"
            self.assertEqual(nle.sample_thumb(Path(tmp) / "v.mp4", out, 3.9, 160), out)
        extraction = [c for c in commands if "-frames:v" in c]
        self.assertTrue(extraction)  # succeeded on the fast seek; no fallback
        self.assertEqual(extraction[0][extraction[0].index("-ss") + 1], "3.800")

    def test_no_ffprobe_fallback_payload_reports_frame_rate(self):
        # Without ffprobe, probe parses the ffmpeg stderr line ("5 fps") and
        # returns the same streams shape, so frame_interval still sees the
        # real rate and end-of-clip clamping keeps working.
        stderr_text = (
            "Input #0, mov,mp4,m4a,3gp,3g2,mj2, from 'v.mp4':\n"
            "  Duration: 00:00:04.00, start: 0.000000, bitrate: 100 kb/s\n"
            "    Stream #0:0[0x1](und): Video: h264 (High), yuv420p, 320x240"
            " [SAR 1:1 DAR 4:3], 5 fps, 5 tbr, 12800 tbn\n"
        )

        def fake_run(command):
            if "-hide_banner" in command:
                return SimpleNamespace(returncode=0, stderr=stderr_text, stdout="")
            if "-frames:v" in command:
                Path(command[-1]).write_bytes(b"\xff\xd8\xff\xd9")
            return SimpleNamespace(returncode=0, stderr="", stdout="")

        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(nle.shutil, "which", return_value=None), \
                mock.patch.object(nle, "run", side_effect=fake_run):
            info = nle.probe(Path(tmp) / "v.mp4")
            self.assertAlmostEqual(nle.frame_interval(info), 0.2)
            out = Path(tmp) / "tile.jpg"
            self.assertEqual(nle.sample_thumb(Path(tmp) / "v.mp4", out, 3.9, 160), out)

    def test_sample_thumb_clamps_to_duration_and_scales(self):
        commands = []
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(nle, "probe", return_value={"duration": 5.0}), \
                mock.patch.object(nle, "run", side_effect=fake_run_factory(commands)):
            out = Path(tmp) / "strip" / "tile.jpg"
            self.assertEqual(nle.sample_thumb(Path(tmp) / "v.mp4", out, 9.5, 160, q=4), out)
        cmd = commands[0]
        # clamp to duration - 0.04 so valid strip times never miss tiles
        self.assertEqual(cmd[cmd.index("-ss") + 1], "4.960")
        self.assertEqual(cmd[cmd.index("-vf") + 1], "scale=160:-2")
        self.assertEqual(cmd[cmd.index("-q:v") + 1], "4")
        self.assertLess(cmd.index("-ss"), cmd.index("-i"))  # fast seek for tiles

    def test_sample_thumb_negative_time_clamps_to_zero(self):
        commands = []
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(nle, "probe", return_value={"duration": 5.0}), \
                mock.patch.object(nle, "run", side_effect=fake_run_factory(commands)):
            nle.sample_thumb(Path(tmp) / "v.mp4", Path(tmp) / "t.jpg", -3, 160)
        self.assertEqual(commands[0][commands[0].index("-ss") + 1], "0.000")

    def test_sample_thumb_returns_none_when_ffmpeg_fails(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(nle, "probe", return_value={"duration": 5.0}), \
                mock.patch.object(nle, "run", return_value=SimpleNamespace(returncode=1, stderr="", stdout="")):
            self.assertIsNone(nle.sample_thumb(Path(tmp) / "v.mp4", Path(tmp) / "t.jpg", 1.0))

    def test_make_thumb_keeps_its_poster_time(self):
        commands = []
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(nle, "probe", return_value={"duration": 10.0}), \
                mock.patch.object(nle, "run", side_effect=fake_run_factory(commands)):
            self.assertIsNotNone(nle.make_thumb(Path(tmp) / "v.mp4", Path(tmp) / "poster.jpg"))
        cmd = commands[0]
        self.assertEqual(cmd[cmd.index("-ss") + 1], "0.200")
        self.assertEqual(cmd[cmd.index("-q:v") + 1], "3")


class FilmstripCacheTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        project_dir = root / "film"
        (project_dir / "media").mkdir(parents=True)
        video = project_dir / "media" / "clip-a.mp4"
        video.write_bytes(b"0123456789")
        self.project = {"slug": "film", "media": [
            {"id": "m1", "kind": "video", "src": "media/clip-a.mp4", "thumb": "/media/thumbs/old.jpg"},
            {"id": "m2", "kind": "audio", "src": "media/clip-a.aac"},
        ]}
        self.media = self.project["media"][0]
        self.cache = server.FilmstripCache(max_workers=2, max_times=4)
        patcher = mock.patch.object(server, "PROJECTS", root)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self._tmp.cleanup)
        # Runs first (LIFO): no worker may outlive its test and race the
        # next test's mocks or the temp-dir cleanup.
        self.addCleanup(lambda: self.assertTrue(self.cache.quiesce(10), "workers leaked past test cleanup"))

    def media_by_id(self, mid):
        return next(m for m in self.project["media"] if m["id"] == mid)

    def wait_until(self, predicate, timeout=5):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if predicate():
                return True
            time.sleep(0.02)
        return False

    def wait_idle(self, timeout=5):
        """Wait until every queued sample finished (tiles written, not just dispatched)."""
        return self.wait_until(lambda: self.cache.inflight() == 0, timeout)

    def test_poster_returns_immediately_without_extraction(self):
        commands = []
        with mock.patch.object(nle, "probe", return_value={"duration": 8.0}), \
                mock.patch.object(nle, "run", side_effect=fake_run_factory(commands)):
            start = time.time()
            result = self.cache.get(self.project, self.media, [0.5, 1.5], 160)
            elapsed = time.time() - start
            self.assertTrue(self.wait_idle())  # let queued tiles finish here
        self.assertEqual(result["poster"], "/media/thumbs/old.jpg")
        self.assertEqual(result["tiles"], [])
        self.assertEqual(result["pending"], 2)
        self.assertEqual(result["width"], 160)
        self.assertLess(elapsed, 1.0)  # poster-first: no blocking extraction

    def test_bucket_dedup_and_cached_reuse(self):
        commands = []
        with mock.patch.object(nle, "probe", return_value={"duration": 8.0}), \
                mock.patch.object(nle, "run", side_effect=fake_run_factory(commands)):
            # 1.00 / 1.01 / 1.02 all fall into the same 0.05s bucket
            first = self.cache.get(self.project, self.media, [1.0, 1.01, 1.02], 160)
            self.assertEqual(first["pending"], 1)
            self.assertTrue(self.wait_idle())  # wait for the tile FILE, not dispatch
            second = self.cache.get(self.project, self.media, [1.0, 1.01, 1.02], 160)
        self.assertEqual(len(second["tiles"]), 1)
        self.assertEqual(second["tiles"][0]["t"], 1.0)
        self.assertTrue(second["tiles"][0]["url"].startswith("/media/thumbs/strips/"))
        self.assertEqual(second["pending"], 0)

    def test_two_trims_of_same_file_share_tiles(self):
        commands = []
        with mock.patch.object(nle, "probe", return_value={"duration": 8.0}), \
                mock.patch.object(nle, "run", side_effect=fake_run_factory(commands)):
            self.cache.get(self.project, self.media, [2.0], 160)  # trim A
            self.assertTrue(self.wait_idle())
            first_calls = len(commands)
            # trim B of the same source reuses the identical fingerprint tile
            other = self.cache.get(self.project, self.media, [2.0], 160)
        self.assertEqual(len(commands), first_calls)
        self.assertEqual(len(other["tiles"]), 1)

    def test_different_width_is_a_separate_cache_entry(self):
        commands = []
        with mock.patch.object(nle, "probe", return_value={"duration": 8.0}), \
                mock.patch.object(nle, "run", side_effect=fake_run_factory(commands)):
            self.cache.get(self.project, self.media, [2.0], 160)
            self.assertTrue(self.wait_idle())
            other = self.cache.get(self.project, self.media, [2.0], 96)
        self.assertEqual(other["tiles"], [])
        self.assertEqual(other["pending"], 1)

    def test_pending_is_bounded_and_source_change_invalidates(self):
        release = threading.Event()
        commands = []
        with mock.patch.object(nle, "probe", return_value={"duration": 8.0}), \
                mock.patch.object(nle, "run", side_effect=fake_run_factory(commands, release)):
            # queue the max 4 in-flight samples, then request more while busy
            first = self.cache.get(self.project, self.media, [0.5, 1.5, 2.5, 3.5, 4.5], 160)
            self.assertEqual(first["pending"], 4)
            overflow = self.cache.get(self.project, self.media, [5.5, 6.5], 160)
            self.assertEqual(overflow["pending"], 0)  # queue full, bounded
            # a replaced source file gets a new fingerprint and no stale tiles
            video = server.proj_dir("film") / "media" / "clip-a.mp4"
            video.write_bytes(b"replacement-source-bytes")
            changed = self.cache.get(self.project, self.media, [0.5], 160)
            self.assertEqual(changed["tiles"], [])
            release.set()
            self.assertTrue(self.cache.quiesce(10))

    def test_bad_times_and_kinds_are_ignored(self):
        with mock.patch.object(nle, "probe", return_value={"duration": 8.0}), \
                mock.patch.object(nle, "run", side_effect=fake_run_factory([])):
            audio = self.cache.get(self.project, self.media_by_id("m2"), [1.0], 160)
            self.assertEqual(audio, {"poster": None, "tiles": [], "pending": 0, "width": 160})
            messy = self.cache.get(self.project, self.media, ["x", -1, None, 2.0], 160)
            self.assertEqual(messy["pending"], 1)

    def test_missing_media_file_is_safe(self):
        media = {"id": "gone", "kind": "video", "src": "media/missing.mp4"}
        result = self.cache.get(self.project, media, [1.0], 160)
        self.assertEqual(result["tiles"], [])
        self.assertIsNone(result["poster"])

    def test_worker_survives_ffmpeg_failure_and_tombstones_bucket(self):
        with mock.patch.object(nle, "probe", return_value={"duration": 8.0}), \
                mock.patch.object(nle, "run", return_value=SimpleNamespace(returncode=1, stderr="", stdout="")):
            result = self.cache.get(self.project, self.media, [1.0], 160)
            self.assertEqual(result["pending"], 1)
            self.assertTrue(self.wait_idle())  # worker finishes with a failed extraction
            again = self.cache.get(self.project, self.media, [1.0], 160)
            self.assertEqual(again["tiles"], [])
            # failed bucket is tombstoned: repeated scroll passes stop re-queueing
            self.assertEqual(again["pending"], 0)
            self.assertEqual(self.cache.inflight(), 0)

    def test_quiesce_waits_for_every_worker(self):
        # Regression: quiesce used to return True as soon as the first joined
        # thread exited, silently leaving other workers running. Two workers:
        # the first sleeps briefly then writes; the second blocks until
        # released. quiesce must stay False while the slow worker is alive.
        release = threading.Event()
        commands = []

        def fake_run(command):
            commands.append(command)
            if "-frames:v" not in command:
                return SimpleNamespace(returncode=0, stderr="", stdout="")
            name = Path(command[-1]).name
            if name.endswith("-2000.jpg"):  # slow worker's 2.0s bucket
                release.wait(5)
            elif name.endswith("-1000.jpg"):  # medium worker's 1.0s bucket
                time.sleep(0.3)
            Path(command[-1]).write_bytes(b"\xff\xd8\xff\xd9")
            return SimpleNamespace(returncode=0, stderr="", stdout="")

        strip_dir = server.proj_media_dir(self.project) / "thumbs" / "strips"
        with mock.patch.object(nle, "probe", return_value={"duration": 8.0}), \
                mock.patch.object(nle, "run", side_effect=fake_run):
            self.cache.get(self.project, self.media, [1.0], 160)  # fast worker
            self.cache.get(self.project, self.media, [2.0], 160)  # slow worker
            self.assertFalse(self.cache.quiesce(1.0),
                             "quiesce returned while the slow worker was still alive")
            release.set()
            self.assertTrue(self.cache.quiesce(10))
            self.assertEqual(self.cache.inflight(), 0)
        self.assertTrue((strip_dir / self._tile_name(1.0)).is_file())
        self.assertTrue((strip_dir / self._tile_name(2.0)).is_file())

    def _tile_name(self, tb, width=160):
        video = server.proj_dir("film") / "media" / "clip-a.mp4"
        fp = self.cache.fingerprint(video)
        return "%s-%d-%d.jpg" % (fp, width, int(round(tb * 1000)))

    def test_tombstone_set_is_capped(self):
        # A transient ffmpeg failure must not be permanent for the process
        # lifetime: once the tombstone cap is exceeded the set expires and
        # affected buckets get one more extraction chance.
        capped = server.FilmstripCache(max_workers=2, max_times=8, max_failed=2)
        with mock.patch.object(nle, "probe", return_value={"duration": 8.0}), \
                mock.patch.object(nle, "run",
                                return_value=SimpleNamespace(returncode=1, stderr="", stdout="")):
            for t in (1.0, 2.0, 3.0):
                capped.get(self.project, self.media, [t], 160)
                self.assertTrue(self.wait_until(lambda: capped.inflight() == 0))
            self.assertLessEqual(len(capped._failed), 2)
            # 1.0's tombstone expired when the cap rolled over -> re-queued once
            again = capped.get(self.project, self.media, [1.0], 160)
            self.assertGreaterEqual(again["pending"], 1)
            self.assertTrue(self.wait_until(lambda: capped.inflight() == 0))
        self.assertTrue(capped.quiesce(10))

    def test_stale_tiles_are_evicted_from_strip_dir(self):
        # Replaced sources orphan old-fingerprint tiles; tiles older than
        # tile_max_age are evicted when new work is queued.
        strip_dir = server.proj_media_dir(self.project) / "thumbs" / "strips"
        strip_dir.mkdir(parents=True, exist_ok=True)
        stale = strip_dir / "aaaa00001111-160-1000.jpg"
        stale.write_bytes(b"\xff\xd8\xff\xd9")
        past = time.time() - 30 * 24 * 3600
        os.utime(stale, (past, past))
        fresh = strip_dir / "bbbb00002222-160-5000.jpg"
        fresh.write_bytes(b"\xff\xd8\xff\xd9")
        with mock.patch.object(nle, "probe", return_value={"duration": 8.0}), \
                mock.patch.object(nle, "run", side_effect=fake_run_factory([])):
            self.cache.get(self.project, self.media, [1.0], 160)
            self.assertTrue(self.wait_idle())
        self.assertFalse(stale.exists(), "stale tile should be evicted")
        self.assertTrue(fresh.exists(), "recent tiles must not be evicted")

    def test_executor_injection_runs_jobs_synchronously(self):
        sync = server.FilmstripCache(executor=lambda thunk: thunk(), max_times=4)
        commands = []
        with mock.patch.object(nle, "probe", return_value={"duration": 8.0}), \
                mock.patch.object(nle, "run", side_effect=fake_run_factory(commands)):
            first = sync.get(self.project, self.media, [3.0], 160)
            self.assertEqual(first["pending"], 1)
            second = sync.get(self.project, self.media, [3.0], 160)
        self.assertEqual(len(second["tiles"]), 1)  # tile written before get returned
        self.assertEqual(second["pending"], 0)


if __name__ == "__main__":
    unittest.main()
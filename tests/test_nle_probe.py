import unittest
from unittest import mock

import nle


class NleProbeTests(unittest.TestCase):
    def test_probe_uses_ffmpeg_when_ffprobe_is_unavailable(self):
        stderr = ("Duration: 00:00:05.25, start: 0.000000, bitrate: 1200 kb/s\n"
                  "Stream #0:0: Video: h264, yuv420p, 896x512\n"
                  "Stream #0:1: Audio: aac, 48000 Hz, stereo\n")
        result = mock.Mock(returncode=0, stdout="", stderr=stderr)
        with mock.patch.object(nle.shutil, "which", return_value=None), \
             mock.patch.object(nle, "run", return_value=result) as run:
            info = nle.probe("clip.mp4")
        self.assertEqual(info, {"duration": 5.25, "w": 896, "h": 512,
                                "hasAudio": True, "streams": []})  # no fps line -> empty streams
        self.assertEqual(run.call_args.args[0][0], "ffmpeg")

    def test_probe_ffprobe_requests_frame_rates(self):
        # Production contract: the ffprobe call must request avg_frame_rate and
        # r_frame_rate so frame_interval works on real ffprobe payloads.
        captured = {}

        def fake_run(command):
            if any("select_streams" in part for part in command) and "v:0" in command:
                captured["argv"] = command
                return mock.Mock(returncode=0, stdout='{"streams":[{"width":320,"height":240,'
                                   '"avg_frame_rate":"25/1","r_frame_rate":"25/1"}],'
                                   '"format":{"duration":"4.0"}}', stderr="")
            return mock.Mock(returncode=0, stdout="audio\n", stderr="")

        with mock.patch.object(nle.shutil, "which", return_value="/fake/ffprobe"), \
             mock.patch.object(nle, "run", side_effect=fake_run):
            info = nle.probe("clip.mp4")
        entries = [captured["argv"][i + 1] for i, p in enumerate(captured["argv"])
                   if p == "-show_entries" and captured["argv"][i + 1].startswith("stream=")]
        self.assertTrue(entries)
        for entry in entries:
            self.assertIn("avg_frame_rate", entry)
            self.assertIn("r_frame_rate", entry)
        self.assertEqual(info["streams"][0]["avg_frame_rate"], "25/1")
        self.assertAlmostEqual(nle.frame_interval(info), 0.04)


if __name__ == "__main__":
    unittest.main()

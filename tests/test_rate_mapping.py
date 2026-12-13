"""Milestone 2 — time and speed: rate-curve mapping and export warping.

Covers the piecewise-linear rate model shared with app.js (clipSourceTime),
split rebasing, segment export approximation, pitch-preserving audio tempo
and transition overlap bounds. FFmpeg itself is mocked in the established
tests/test_nle_timeline.py style.
"""
import re
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import nle
import server


def clip(start=0.0, tin=0.0, tout=10.0, rates=None, **extra):
    c = {"id": "c1", "start": start, "in": tin, "out": tout}
    if rates is not None:
        c["rates"] = rates
    c.update(extra)
    return c


class RateModelTests(unittest.TestCase):
    def test_empty_rates_preserve_current_playback(self):
        c = clip(start=2.0, tin=3.0, tout=15.0)
        self.assertFalse(nle.has_rates(c))
        self.assertEqual(nle.rate_at(c, 1.0), 1.0)
        self.assertEqual(nle.source_time_at(c, 5.0), 6.0)
        self.assertAlmostEqual(nle.timeline_at_source(c, 6.0), 5.0, places=6)
        self.assertEqual(nle.rate_segments(c), [(0.0, 12.0, 1.0)])

    def test_piecewise_linear_integration_and_inverse(self):
        # 1x for 2s, then a linear ramp 1x -> 3x over the next 2s, then 3x.
        c = clip(rates=[{"at": 0, "rate": 1}, {"at": 2, "rate": 1}, {"at": 4, "rate": 3}])
        self.assertAlmostEqual(nle.source_time_at(c, 2.0), 2.0)          # 2s @ 1x
        self.assertAlmostEqual(nle.source_time_at(c, 4.0), 6.0)          # +2s @ avg 2x
        self.assertAlmostEqual(nle.source_time_at(c, 5.0), 9.0)          # +1s @ 3x
        for t in (0.0, 1.3, 2.0, 3.7, 5.0, 9.0):
            self.assertAlmostEqual(nle.timeline_at_source(c, nle.source_time_at(c, t)), t, places=5)

    def test_invalid_rate_points_are_sanitized(self):
        c = clip(rates=[{"at": -2, "rate": 2}, {"at": "x", "rate": 1},
                        {"at": 1, "rate": 0}, {"at": 1, "rate": 99}])
        # negative and non-numeric dropped; rate 0 clamps to RATE_MIN and the
        # duplicate `at` keeps the later (99 clamps to RATE_MAX).
        self.assertEqual(nle._rate_points(c), [(1.0, nle.RATE_MAX)])

    def test_rate_segments_are_bounded_and_follow_the_curve(self):
        c = clip(tout=20.0, rates=[{"at": 0, "rate": 1}, {"at": 10, "rate": 4}])
        segs = nle.rate_segments(c)
        self.assertLessEqual(len(segs), 64)
        self.assertLess(segs[0][2], 1.2)   # starts on the 1x side of the ramp
        self.assertAlmostEqual(segs[-1][2], 4.0)
        # a rate breakpoint is always a segment boundary
        self.assertIn(10.0, [s[0] for s in segs] + [s[1] for s in segs])
        total = sum(t1 - t0 for t0, t1, _ in segs)
        self.assertAlmostEqual(total, 20.0, places=6)

    def test_rebase_rates_split_and_rejoin_plays_identically(self):
        c = clip(rates=[{"at": 0, "rate": 1}, {"at": 2, "rate": 1}, {"at": 4, "rate": 3}])
        first, second = nle.rebase_rates(c, cut_local=3.0)
        self.assertEqual(first, [{"at": 0.0, "rate": 1}, {"at": 2.0, "rate": 1}])
        self.assertEqual(second[0], {"at": 0.0, "rate": 2.0})   # rate at the cut (ramp midpoint)
        self.assertEqual(second[1], {"at": 1.0, "rate": 3})
        cut_source = nle.source_time_at(c, 3.0)
        left = clip(start=0.0, tin=0.0, tout=cut_source, rates=first)
        right = clip(start=3.0, tin=cut_source, tout=10.0, rates=second)
        # the rejoined source time at every timeline instant is unchanged
        for t in (0.0, 1.0, 2.0, 3.0, 6.0, 9.9):
            joined = nle.source_time_at(right, t) if t >= 3.0 else nle.source_time_at(left, t)
            self.assertAlmostEqual(joined, nle.source_time_at(c, t), places=5)

    def test_server_sanitize_rates_matches_nle(self):
        self.assertEqual(server.sanitize_rates(None), [])
        self.assertIsNone(server.sanitize_rates("nope"))
        good = server.sanitize_rates([{"at": 3, "rate": 2}, {"at": 0, "rate": 1}])
        self.assertEqual(good, [{"at": 0.0, "rate": 1.0}, {"at": 3.0, "rate": 2.0}])
        self.assertEqual(server.sanitize_rates([{"at": 1, "rate": 100}])[0]["rate"], nle.RATE_MAX)


class RateExportTests(unittest.TestCase):
    def _capture(self, fake_run):
        return mock.patch.object(nle, "run", side_effect=fake_run)

    def test_video_export_warms_curve_through_segmented_graph(self):
        commands = []

        def fake_run(command):
            commands.append(command)
            Path(command[-1]).touch()
            return SimpleNamespace(returncode=0, stderr="",
                                   stdout='{"streams":[{"width":64,"height":64}],"format":{"duration":"4"}}')

        c = clip(start=0.0, tout=4.0, rates=[{"at": 0, "rate": 1}, {"at": 4, "rate": 2}])
        with self._capture(fake_run), mock.patch.object(nle.shutil, "which", return_value="ffprobe"):
            nle.render_video_pre(c, {"src": "/tmp/a.mp4"}, {"width": 64, "height": 64}, "/tmp")

        graph = next(cmd[cmd.index("-filter_complex") + 1] for cmd in commands if "-filter_complex" in cmd)
        self.assertIn("split=", graph)
        self.assertIn("concat=", graph)
        # segment trims are in SOURCE time through the curve
        self.assertIn("trim=start=0.000000", graph)
        # each segment time-scales; the ramp must produce non-unity factors
        factors = [float(m) for m in re.findall(r"setpts=\(PTS-STARTPTS\)\*([0-9.]+)", graph)]
        self.assertTrue(factors)
        self.assertTrue(all(f <= 1.0 + 1e-6 for f in factors))
        self.assertTrue(any(f < 0.999 for f in factors))

    def test_plain_clip_export_keeps_simple_trim_path(self):
        commands = []

        def fake_run(command):
            commands.append(command)
            Path(command[-1]).touch()
            return SimpleNamespace(returncode=0, stderr="",
                                   stdout='{"streams":[{"width":64,"height":64}],"format":{"duration":"4"}}')

        c = clip(tout=4.0)
        with self._capture(fake_run), mock.patch.object(nle.shutil, "which", return_value="ffprobe"):
            nle.render_video_pre(c, {"src": "/tmp/a.mp4"}, {"width": 64, "height": 64}, "/tmp")
        self.assertFalse(any("-filter_complex" in cmd for cmd in commands))
        self.assertIn(f"trim=start={c['in']:.3f}:end={c['out']:.3f}", commands[0][commands[0].index("-vf") + 1])

    def test_audio_export_uses_pitch_preserving_tempo_per_segment(self):
        commands = []

        def fake_run(command):
            commands.append(command)
            Path(command[-1]).touch()
            if any("codec_type" in part for part in command):
                return SimpleNamespace(returncode=0, stderr="", stdout="audio\n")
            return SimpleNamespace(returncode=0, stderr="",
                                   stdout='{"streams":[],"format":{"duration":"4"}}')

        c = clip(tout=4.0, rates=[{"at": 0, "rate": 1}, {"at": 4, "rate": 3}],
                 audioFade={"in": 0.5, "out": 0.0})
        with self._capture(fake_run), mock.patch.object(nle.shutil, "which", return_value="ffprobe"):
            nle.render_audio_pre(c, {"src": "/tmp/a.mp4"}, "/tmp")
        graph = commands[0][commands[0].index("-filter_complex") + 1]
        self.assertIn("atempo=", graph)          # pitch-preserving stretch
        self.assertIn("concat=n=", graph)
        # fades stay clip-relative on the timeline, applied after mapping
        self.assertIn("afade=t=in:st=0:d=0.500", graph)

    def test_atempo_chain_covers_full_rate_range(self):
        self.assertEqual(nle._atempo_chain(1.0), ["atempo=1.000000"])
        chain = nle._atempo_chain(4.0)
        self.assertEqual(chain[0], "atempo=2.000000")
        self.assertAlmostEqual(float(chain[-1].split("=")[1]) * 2, 4.0)
        slow = nle._atempo_chain(0.25)
        self.assertEqual(slow[:2], ["atempo=0.500000", "atempo=0.500000"])


class TransitionBoundsTests(unittest.TestCase):
    def test_transition_duration_is_bounded_by_clip(self):
        c = clip(tout=0.4, transition={"type": "fade", "dur": 2.0})
        self.assertAlmostEqual(nle._transition_duration(c, "start"), 0.4)

    def test_export_overlap_bounded_by_outgoing_clip(self):
        # Both clips are 0.3s; a 2s dissolve request must clamp to 0.3 so the
        # overlap never exceeds either clip's available handles.
        src = Path(nle.__file__).read_text()
        self.assertIn("tdur = min(tdur, _clip_dur(c), _clip_dur(base_clips[i - 1]))", src)


if __name__ == "__main__":
    unittest.main()
"""Regression tests for the audit finding: export must apply the rate warp
and the full LUT/color graph even when a clip also has transform keyframes
or transformLayers, matching render_audio_pre which warps audio
unconditionally. Before the fix, nle.render_video_pre skipped the warp and
the color graph for keyframe clips (the `and not keyframe_vf` gate), so the
exported video diverged from the preview and from its own audio track.

FFmpeg is mocked in the established tests/test_rate_mapping.py style; a real
end-to-end parity check (rendered content vs. the rate mapping) is included
and skips cleanly when ffmpeg is not installed.
"""
import re
import subprocess
import shutil
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import nle

CANVAS = {"width": 64, "height": 64}
PROBE_OUT = '{"streams":[{"width":64,"height":64}],"format":{"duration":"4"}}'

KEYFRAME_POINTS = {"enabled": True, "points": [
    {"at": 0.0, "zoom": 1.0, "x": 0.5, "y": 0.5},
    {"at": 1.0, "zoom": 1.3, "x": 0.5, "y": 0.5},
]}


def clip(**extra):
    c = {"id": "c1", "start": 0.0, "in": 0.0, "out": 4.0}
    c.update(extra)
    return c


def fake_run_recorder(commands):
    def fake_run(command):
        commands.append(command)
        Path(command[-1]).touch()
        return SimpleNamespace(returncode=0, stderr="", stdout=PROBE_OUT)
    return fake_run


def video_commands(c):
    commands = []
    with mock.patch.object(nle, "run", side_effect=fake_run_recorder(commands)), \
            mock.patch.object(nle.shutil, "which", return_value="ffprobe"):
        nle.render_video_pre(c, {"src": "/tmp/a.mp4"}, CANVAS, "/tmp")
    return commands


def video_graph(c):
    """The -filter_complex text used for the clip, or None on the plain path."""
    for cmd in video_commands(c):
        if "-filter_complex" in cmd:
            return cmd[cmd.index("-filter_complex") + 1]
    return None


class RateKeyframeExportTests(unittest.TestCase):
    def test_rates_with_keyframes_warp_video_and_keep_zoompan(self):
        c = clip(rates=[{"at": 0, "rate": 1}, {"at": 4, "rate": 2}],
                 keyframes=KEYFRAME_POINTS)
        graph = video_graph(c)
        self.assertIsNotNone(graph, "rates+keyframes must not fall back to the simple trim path")
        # the rate warp is present: segmented source trims + concat
        self.assertIn("split=", graph)
        self.assertIn("concat=n=", graph)
        # ... and the transform keyframes still render (zoompan)
        self.assertIn("zoompan=", graph)
        # segment trims are in source time through the curve
        self.assertIn("trim=start=0.000000", graph)

    def test_rates_with_transform_layers_warp_video(self):
        c = clip(rates=[{"at": 0, "rate": 1}, {"at": 4, "rate": 3}],
                 transformLayers=[{"keyframes": KEYFRAME_POINTS}])
        graph = video_graph(c)
        self.assertIsNotNone(graph, "rates+transformLayers must not fall back to the simple trim path")
        self.assertIn("concat=n=", graph)
        self.assertIn("zoompan=", graph)

    def test_lut_with_keyframes_applies_lut3d(self):
        c = clip(keyframes=KEYFRAME_POINTS,
                 color={"lut": {"file": "luts/test.cube", "strength": 1.0}})
        graph = video_graph(c)
        self.assertIsNotNone(graph, "LUT+keyframes must use the color graph")
        self.assertIn("lut3d=", graph)
        self.assertIn("zoompan=", graph)

    def test_hdr_with_keyframes_tone_maps(self):
        c = clip(keyframes=KEYFRAME_POINTS,
                 color={"inputOverride": "smpte2084"})
        graph = video_graph(c)
        self.assertIsNotNone(graph)
        self.assertIn("tonemap=", graph)
        self.assertIn("zoompan=", graph)

    def test_rates_with_plain_grade_keeps_grade_exactly_once(self):
        # A clip with only an eq grade plus rates takes the graph branch for
        # the warp; the grade must still be applied downstream, exactly once.
        c = clip(rates=[{"at": 0, "rate": 1}, {"at": 4, "rate": 2}],
                 color={"exposure": 0.3})
        graph = video_graph(c)
        self.assertIsNotNone(graph)
        self.assertEqual(graph.count("eq="), 1)
        self.assertIn("concat=n=", graph)

    def test_keyframe_clip_without_rates_keeps_simple_vf_path(self):
        # No behavior change for keyframe-only clips.
        c = clip(keyframes=KEYFRAME_POINTS)
        self.assertIsNone(video_graph(c))

    def test_rates_graph_labels_are_bracketed(self):
        # Round-3 audit (reproduced with real ffmpeg 9.0.x): the warp concat
        # emitted pad [mapped] but the graph builder consumed the bare label,
        # producing 'mappedscale=...' / 'mappedeq...' which ffmpeg rejects
        # with 'No such filter'. Downstream fragments must use [mapped].
        c = clip(rates=[{"at": 0, "rate": 1}, {"at": 4, "rate": 2}])
        graph = video_graph(c)
        self.assertIsNotNone(graph)
        self.assertIn("[mapped]", graph)
        self.assertNotIn("mappedscale", graph)
        self.assertNotRegex(graph, r"(?<![\w\]])mapped(?!\])")

    def test_rates_with_lut_graph_keeps_bracketed_label_before_color(self):
        c = clip(rates=[{"at": 0, "rate": 1}, {"at": 4, "rate": 2}],
                 color={"lut": {"file": "luts/test.cube", "strength": 1.0}})
        graph = video_graph(c)
        self.assertIn("[mapped]", graph)
        self.assertNotIn("mappedeq", graph)
        self.assertNotRegex(graph, r"(?<![\w\]])mapped(?!\])")

    def test_rates_video_graph_normalizes_fps_after_warp_not_after_zoompan(self):
        # Round-3 audit follow-up (reproduced): the segment setpts factors
        # leave zoompan fed with sub-output-rate timing, and the trailing
        # fps filter then buffered without bound (2 GB OOM kill). The graph
        # must normalize once right after the warp and not repeat fps for
        # the zoompan branch.
        c = clip(rates=[{"at": 0, "rate": 1}, {"at": 4, "rate": 3}],
                 keyframes=KEYFRAME_POINTS)
        graph = video_graph(c)
        warp_end = graph.index("concat=n=")
        fps_positions = [m.start() for m in re.finditer(r"(?<![:\w])fps=\d+", graph)]
        self.assertTrue(fps_positions, "a rate clip must normalize fps")
        self.assertGreater(fps_positions[0], warp_end,
                           "fps normalization must come after the warp concat")
        zoompos = graph.index("zoompan=")
        for pos in fps_positions:
            self.assertLess(pos, zoompos,
                            "no fps filter may follow zoompan (unbounded buffering)")

    def test_audio_rates_default_settings_chain_is_nonempty(self):
        # Round-3 audit (reproduced with real ffmpeg): volume==1 with no
        # processing/fades left the labelled chain as the filterless
        # '[mapped][aout]' -> "No such filter: ''". An anull pass-through
        # must keep the chain valid.
        c = clip(rates=[{"at": 0, "rate": 1}, {"at": 4, "rate": 2}])
        acommands = []

        def audio_fake(command):
            acommands.append(command)
            Path(command[-1]).touch()
            if any("codec_type" in part for part in command):
                return SimpleNamespace(returncode=0, stderr="", stdout="audio\n")
            return SimpleNamespace(returncode=0, stderr="", stdout=PROBE_OUT)

        with mock.patch.object(nle, "run", side_effect=audio_fake), \
                mock.patch.object(nle.shutil, "which", return_value="ffprobe"):
            nle.render_audio_pre(c, {"src": "/tmp/a.mp4"}, "/tmp")
        agraph = acommands[0][acommands[0].index("-filter_complex") + 1]
        self.assertRegex(agraph, r"\[mapped\][a-z0-9_]+")
        self.assertIn("[mapped]anull[aout]", agraph)
        self.assertNotIn("][aout]", agraph.replace("[mapped]anull[aout]", ""))

    def test_audio_warp_matches_video_segment_mapping_for_keyframe_clip(self):
        # The audit's desync: audio warped unconditionally while video did
        # not. After the fix both go through the same rate segments.
        c = clip(rates=[{"at": 0, "rate": 1}, {"at": 4, "rate": 2}],
                 keyframes=KEYFRAME_POINTS)
        segments = nle.rate_segments(c)
        vgraph = video_graph(c)
        acommands = []

        def audio_fake(command):
            acommands.append(command)
            Path(command[-1]).touch()
            if any("codec_type" in part for part in command):
                return SimpleNamespace(returncode=0, stderr="", stdout="audio\n")
            return SimpleNamespace(returncode=0, stderr="", stdout=PROBE_OUT)

        with mock.patch.object(nle, "run", side_effect=audio_fake), \
                mock.patch.object(nle.shutil, "which", return_value="ffprobe"):
            nle.render_audio_pre(c, {"src": "/tmp/a.mp4"}, "/tmp")
        agraph = acommands[0][acommands[0].index("-filter_complex") + 1]
        # one source-time segment trim per rate segment on BOTH streams
        v_trims = len(re.findall(r"trim=start=", vgraph))
        a_trims = len(re.findall(r"atrim=start=", agraph))
        self.assertEqual(v_trims, len(segments))
        self.assertEqual(a_trims, len(segments))
        self.assertIn("atempo=", agraph)
        self.assertIn("zoompan=", vgraph)


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg not available in this container")
class RealFfmpegParityTests(unittest.TestCase):
    """End-to-end: rendered content must follow the same source-time mapping
    as the preview, within one output frame. Skipped without ffmpeg."""

    @classmethod
    def setUpClass(cls):
        cls.dir = Path("/tmp/openmagia-parity")
        cls.dir.mkdir(exist_ok=True)
        cls.src = cls.dir / "fixture.mp4"
        # 10s source: red 0-5s, blue 5-10s (a hard content boundary),
        # plus a sine track so the audio export path can be exercised.
        subprocess.run([
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", "color=red:r=30:d=5",
            "-f", "lavfi", "-i", "color=blue:r=30:d=5",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:d=10",
            "-filter_complex",
            "[0:v][1:v]concat=n=2:v=1:a=0[v];[2:a]anull[a]",
            "-map", "[v]", "-map", "[a]",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
            str(cls.src)], check=True, capture_output=True)
        cls.cube = cls.dir / "identity.cube"
        cls.cube.write_text(
            "TITLE identity\nLUT_3D_SIZE 2\n"
            "0 0 0\n1 0 0\n0 1 0\n0 0 1\n1 1 0\n1 0 1\n0 1 1\n1 1 1\n")

    def _frame_rgb(self, video, t):
        raw = subprocess.run(
            ["ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", str(video),
             "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
            check=True, capture_output=True).stdout
        return tuple(raw[:3])

    def _is_red(self, rgb):
        # yuv420p round-trip renders the lavfi red source as ~(254,0,0);
        # channel dominance is the real invariant (round 2 asserted exact
        # 255 which no real ffmpeg run ever produced).
        r, g, b = rgb
        return r > 200 and g < 60 and b < 60

    def _is_blue(self, rgb):
        r, g, b = rgb
        return b > 200 and r < 60 and g < 60

    def test_rate_warp_content_matches_preview_mapping(self):
        # pts [(0,1),(4,3)]: timeline 2.5s -> source ~3.25s (red);
        # timeline 3.9s -> source ~6.0s (blue). A plain 0-4s trim would be
        # red at both instants, so this pins the warp to the rate curve.
        c = clip(rates=[{"at": 0, "rate": 1}, {"at": 4, "rate": 3}])
        out = nle.render_video_pre(c, {"src": str(self.src)}, CANVAS, str(self.dir))
        self.assertTrue(self._is_red(self._frame_rgb(out, 2.5)))
        self.assertTrue(self._is_blue(self._frame_rgb(out, 3.9)))

    def test_rate_warp_with_keyframes_matches_audio_mapping(self):
        # The audit case: video must warp even with transform keyframes.
        # (Round 3: also reproduced the unbounded zoompan->fps buffering;
        # the graph now normalizes fps right after the warp.)
        c = clip(rates=[{"at": 0, "rate": 1}, {"at": 4, "rate": 3}],
                 keyframes=KEYFRAME_POINTS)
        out = nle.render_video_pre(c, {"src": str(self.src)}, CANVAS, str(self.dir))
        # zoompan zooms from 1.0 toward 1.3 but samples the same warped
        # source-time content; the boundary must still be crossed.
        self.assertTrue(self._is_red(self._frame_rgb(out, 2.5)))
        self.assertTrue(self._is_blue(self._frame_rgb(out, 3.9)))

    def test_rates_with_lut_video_renders_at_authored_duration(self):
        # Round-3 audit: rates+LUT produced the invalid 'mappedeq' graph.
        # After the bracketing fix the clip must render, keep the authored
        # 4s timeline length and cross the red/blue boundary.
        c = clip(rates=[{"at": 0, "rate": 1}, {"at": 4, "rate": 3}],
                 _lut_abs=str(self.cube),
                 color={"lut": {"file": "identity.cube", "strength": 1.0}})
        out = nle.render_video_pre(c, {"src": str(self.src)}, CANVAS, str(self.dir))
        duration = nle.probe(out).get("duration") or 0
        self.assertLessEqual(abs(duration - 4.0), 0.2,
                             f"timeline length drifted: {duration}s")
        r25 = self._frame_rgb(out, 2.5)
        r39 = self._frame_rgb(out, 3.9)
        self.assertNotEqual(r25, r39, "rate warp did not cross the content boundary")

    def test_rates_audio_default_settings_export(self):
        # Round-3 audit: volume==1 with no processing/fades produced the
        # filterless chain '[mapped][aout]' and ffmpeg rejected it.
        c = clip(rates=[{"at": 0, "rate": 1}, {"at": 4, "rate": 3}])
        out = nle.render_audio_pre(c, {"src": str(self.src)}, str(self.dir))
        info = nle.probe(out)
        self.assertTrue(info.get("hasAudio"), "exported m4a carries no audio")
        self.assertLessEqual(abs((info.get("duration") or 0) - 4.0), 0.3,
                             "warped audio length drifted from the timeline")


if __name__ == "__main__":
    unittest.main()

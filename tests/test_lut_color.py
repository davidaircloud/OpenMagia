"""Milestone 3 — color pipeline: cube validation, LUT assets, graph order,
color probing and the HDR export gate. FFmpeg/ffprobe are mocked in the
established tests/test_nle_timeline.py style (no binary required)."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import nle
import server


def cube_text(size=2):
    lines = ["TITLE test", f"LUT_3D_SIZE {size}",
             "DOMAIN_MIN 0.0 0.0 0.0", "DOMAIN_MAX 1.0 1.0 1.0"]
    for b in range(size):
        for g in range(size):
            for r in range(size):
                lines.append("%.4f %.4f %.4f" % (r / (size - 1), g / (size - 1), b / (size - 1)))
    return "\n".join(lines) + "\n"


class CubeTests(unittest.TestCase):
    def test_parse_valid_cube(self):
        meta = nle.parse_cube(cube_text(2))
        self.assertEqual(meta["size"], 2)
        self.assertEqual(meta["points"], 8)
        self.assertEqual((meta["domainMin"], meta["domainMax"]), (0.0, 1.0))

    def test_parse_rejects_bad_cubes(self):
        with self.assertRaises(nle.CubeError):
            nle.parse_cube("TITLE missing size\n0 0 0\n")
        with self.assertRaises(nle.CubeError):
            nle.parse_cube("LUT_3D_SIZE 2\n0 0 0\n1 1 1\n")  # wrong entry count
        with self.assertRaises(nle.CubeError):
            nle.parse_cube(cube_text(65))  # size out of range check
        with self.assertRaises(nle.CubeError):
            nle.parse_cube("LUT_1D_SIZE 32\n0 0 0\n")
        with self.assertRaises(nle.CubeError):
            nle.parse_cube("LUT_3D_SIZE 2\nDOMAIN_MIN 1 1 1\nDOMAIN_MAX 0 0 0\n0 0 0\n1 1 1\n0 0 0\n1 1 1\n0 0 0\n1 1 1\n")

    def test_register_lut_embeds_hashed_project_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "some.cube"
            src.write_text(cube_text(2))
            meta = nle.register_lut(root, src)
            self.assertTrue(meta["file"].startswith("luts/"))
            embedded = root / meta["file"]
            self.assertTrue(embedded.is_file())
            self.assertEqual(embedded.read_text(), cube_text(2))
            self.assertEqual(len(meta["hash"]), 12)
            # same content -> same asset, stable across projects
            again = nle.register_lut(root, src)
            self.assertEqual(again["hash"], meta["hash"])

    def test_register_lut_rejects_invalid(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.cube"
            bad.write_text("TITLE nope\n")
            with self.assertRaises(nle.CubeError):
                nle.register_lut(tmp, bad)

    def test_generated_log_cube_is_monotone_with_exact_endpoints(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "gen.cube"
            nle.generate_log_cube("genlog", path, size=9)
            meta = nle.parse_cube(path.read_text())
            self.assertEqual(meta["size"], 9)
            # parse data rows back: red axis must rise monotonically 0 -> 1
            rows = [tuple(map(float, line.split()))
                    for line in path.read_text().splitlines()
                    if line and not line[0].isalpha() and line[0] != "#"]
            axis = [rows[i][0] for i in range(9)]  # b=0,g=0 red sweep
            self.assertTrue(all(b > a for a, b in zip(axis, axis[1:])), axis)
            self.assertAlmostEqual(axis[0], 0.0, places=4)
            self.assertAlmostEqual(axis[-1], 1.0, places=4)


class ColorGraphTests(unittest.TestCase):
    def test_plain_clip_has_no_graph(self):
        graph, label = nle.color_graph({"color": {"enabled": False}}, "[0:v]")
        self.assertEqual(graph, "")
        self.assertEqual(label, "[0:v]")

    def test_lut_strength_uses_split_blend_chain_in_documented_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            lut = Path(tmp) / "test.cube"
            lut.write_text(cube_text(2))
            clip = {"color": {"enabled": True, "exposure": 0.2,
                              "lut": {"file": "luts/test.cube", "strength": 0.6}}}
            graph, label = nle.color_graph(clip, "[tr]", lut_abs=str(lut))
            # order: grade (eq) BEFORE the split/lut3d/blend, output last
            self.assertLess(graph.index("eq="), graph.index("lut3d="))
            self.assertIn("split=2", graph)
            self.assertIn("blend=all_mode=normal:all_opacity=0.600", graph)
            self.assertIn("format=yuv420p[tr_color_fin]", graph)
            self.assertEqual(label, "[tr_color_fin]")

    def test_full_strength_lut_skips_blend(self):
        with tempfile.TemporaryDirectory() as tmp:
            lut = Path(tmp) / "test.cube"
            lut.write_text(cube_text(2))
            clip = {"color": {"enabled": True,
                              "lut": {"file": "luts/test.cube", "strength": 1.0}}}
            graph, _ = nle.color_graph(clip, "[0:v]", lut_abs=str(lut))
            self.assertNotIn("blend", graph)
            self.assertIn("lut3d=file=", graph)

    def test_hdr_input_tone_maps_before_grade(self):
        clip = {"color": {"enabled": True, "inputOverride": "smpte2084"}}
        info = {"transfer": "smpte2084"}
        graph, label = nle.color_graph(clip, "[0:v]")
        self.assertIn("tonemap=hable", graph)
        self.assertLess(graph.index("tonemap=hable"), graph.index("eq="))
        # probed HDR is picked up without an explicit override
        clip2 = {"color": {"enabled": True}}
        with mock.patch.object(nle, "probe_color", return_value=info):
            transfer = nle._clip_hdr_transfer(clip2, nle.probe_color("x"))
        self.assertEqual(transfer, "smpte2084")

    def test_log_override_generates_cube_and_chains_lut3d(self):
        with tempfile.TemporaryDirectory() as tmp:
            cube = Path(tmp) / "luts" / "log-genlog.cube"
            clip = {"color": {"enabled": True, "inputOverride": "genlog"}}
            graph, label = nle.color_graph(clip, "[0:v]", log_cube_abs=str(cube))
            self.assertIn("lut3d=file=", graph)
            self.assertTrue(cube.is_file())
            self.assertLess(graph.index("lut3d"), graph.index("eq="))


class ProbeAndHdrGateTests(unittest.TestCase):
    def test_probe_color_parses_tags(self):
        payload = json.dumps({"streams": [{
            "color_transfer": "smpte2084", "color_primaries": "bt2020",
            "color_space": "bt2020nc", "pix_fmt": "yuv420p10le",
            "bits_per_raw_sample": "10"}]})
        with mock.patch.object(nle.shutil, "which", return_value="ffprobe"), \
                mock.patch.object(nle, "run", return_value=SimpleNamespace(returncode=0, stdout=payload, stderr="")):
            info = nle.probe_color("x.mp4")
        self.assertEqual(info["transfer"], "smpte2084")
        self.assertEqual(info["bits"], 10)

    def test_probe_color_without_ffprobe_is_empty(self):
        with mock.patch.object(nle.shutil, "which", return_value=None):
            self.assertEqual(nle.probe_color("x.mp4"), {})

    def test_hdr_export_gate_refuses_without_validated_10bit(self):
        nle._hdr_support_cache.clear()
        outputs = {
            "encoder=libx265": SimpleNamespace(returncode=1, stdout="", stderr="no such encoder"),
            "-filters": SimpleNamespace(returncode=0, stdout=" tonemap \n zscale \n"),
        }
        def fake_run(cmd):
            return outputs["encoder=libx265"] if "encoder=libx265" in cmd else outputs["-filters"]
        with mock.patch.object(nle, "run", side_effect=fake_run):
            support = nle.hdr_export_support()
        self.assertFalse(support["hevc10bit"])
        self.assertTrue(support["toneMapFilters"])
        self.assertTrue(support["reason"])
        project = {"name": "hdr", "media": [], "canvas": {"width": 64, "height": 64},
                   "tracks": [{"id": "V1", "kind": "video", "muted": False,
                               "clips": [{"id": "c", "mediaId": "m", "start": 0, "in": 0, "out": 1}]}],
                   "export": {"hdr": True}}
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(RuntimeError) as ctx:
                nle.export_project(project, tmp)
        self.assertIn("HDR export needs", str(ctx.exception))
        nle._hdr_support_cache.clear()

    def test_export_gate_passes_with_validated_path(self):
        nle._hdr_support_cache.clear()
        with mock.patch.object(nle, "run", return_value=SimpleNamespace(
                returncode=0, stdout="yuv420p10le \n tonemap \n zscale \n", stderr="")):
            support = nle.hdr_export_support()
        self.assertTrue(support["hevc10bit"])
        self.assertTrue(support["toneMapFilters"])
        nle._hdr_support_cache.clear()

    def test_sanitize_rates_untouched_by_color_work(self):
        # regression guard: server color wiring must not disturb rate payloads
        self.assertEqual(server.sanitize_rates([{"at": 1, "rate": 2}]),
                         [{"at": 1.0, "rate": 2.0}])

    def test_sanitize_lut_color_requires_registered_project_asset(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = {"slug": "p"}
            with mock.patch.object(server, "proj_dir", return_value=Path(tmp)):
                # not uploaded, wrong folder -> rejected
                self.assertTrue(server.sanitize_lut_color(
                    proj, {"lut": {"file": "elsewhere/x.cube"}}))
                (Path(tmp) / "luts").mkdir()
                (Path(tmp) / "luts" / "x.cube").write_text("data")
                color = {"lut": {"file": "luts/x.cube", "strength": 2.5}}
                self.assertIsNone(server.sanitize_lut_color(proj, color))
                self.assertEqual(color["lut"]["strength"], 1.0)  # normalized
                # malformed payloads rejected
                self.assertTrue(server.sanitize_lut_color(proj, {"lut": "luts/x.cube"}))
                self.assertTrue(server.sanitize_lut_color(
                    proj, {"lut": {"file": "luts/missing.cube"}}))


if __name__ == "__main__":
    unittest.main()
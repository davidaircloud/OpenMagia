import base64
import hashlib
import io
import json
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import huashu_motion


def tarball(path, files, links=()):
    with tarfile.open(path, "w:gz") as archive:
        for name, text in files.items():
            data = text.encode()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o755 if name.endswith(".js") else 0o644
            archive.addfile(info, io.BytesIO(data))
        for name, target in links:
            info = tarfile.TarInfo(name)
            info.type = tarfile.SYMTYPE
            info.linkname = target
            archive.addfile(info)
    return path


def integrity(path):
    return "sha512-" + base64.b64encode(hashlib.sha512(Path(path).read_bytes()).digest()).decode()


class HuashuMotionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        addons = self.root / "addons"
        home = addons / "huashu-motion"
        self.patches = [mock.patch.object(huashu_motion, name, value) for name, value in {
            "ADDONS": addons, "HOME": home, "PACKAGE": home / "package", "NODE_HOME": home / "node", "BIN": home / "bin",
            "DATA_HOME": home / "home", "RECEIPT": home / "installed.json"}.items()]
        for patch in self.patches:
            patch.start()
        addons.mkdir()

    def tearDown(self):
        for patch in reversed(self.patches):
            patch.stop()
        self.tmp.cleanup()

    def package(self):
        return tarball(self.root / "pkg.tgz", {
            "package/package.json": json.dumps({"version": huashu_motion.VERSION}),
            "package/cli/om.js": "// om",
            "package/skills/huashu-motion/SKILL.md": "# huashu-motion\nrules",
            "package/studio/index.html": "studio",
            "package/LICENSE": "MIT License",
        })

    def fake_install(self, archive, node_ok=True):
        def download(url, target, report, label):
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(Path(archive).read_bytes())
            report(label, 100)
            return target
        node = {"ok": node_ok, "path": "/usr/bin/node", "version": "v22.24.0", "source": "system"}
        version = mock.Mock(returncode=0, stdout=huashu_motion.VERSION + "\n", stderr="")
        return [mock.patch.object(huashu_motion, "_download", side_effect=download),
                mock.patch.object(huashu_motion, "PACKAGE_INTEGRITY", integrity(archive)),
                mock.patch.object(huashu_motion, "find_node", return_value=node),
                mock.patch.object(huashu_motion.subprocess, "run", return_value=version),
                mock.patch.object(huashu_motion, "find_ffmpeg", return_value={"ok": True, "path": "ffmpeg", "ffprobe": "ffprobe"})]

    def run_install(self, archive, **kwargs):
        patches = self.fake_install(archive)
        for patch in patches:
            patch.start()
        try:
            messages = []
            receipt = huashu_motion.install(lambda message, progress=None: messages.append(message), **kwargs)
        finally:
            for patch in reversed(patches):
                patch.stop()
        return receipt, messages

    def test_install_verifies_unpacks_skips_studio_and_writes_receipt(self):
        receipt, messages = self.run_install(self.package())
        self.assertTrue((huashu_motion.PACKAGE / "cli" / "om.js").is_file())
        self.assertTrue(huashu_motion.skill_file().is_file())
        self.assertFalse((huashu_motion.PACKAGE / "studio").exists())
        self.assertFalse((huashu_motion.HOME / "downloads").exists())
        self.assertEqual(receipt["receipt"], [str(huashu_motion.HOME.resolve())])
        self.assertEqual(json.loads(huashu_motion.RECEIPT.read_text())["version"], huashu_motion.VERSION)
        self.assertIn("Unpacking Huashu Motion", messages)
        with mock.patch.object(huashu_motion, "find_node", return_value={"ok": True, "path": "node", "version": "v22", "source": "system"}):
            current = huashu_motion.state()
            self.assertTrue(current["installed"])
            self.assertIn("rules", huashu_motion.skill_markdown())

    def test_checksum_mismatch_installs_nothing(self):
        archive = self.package()
        patches = self.fake_install(archive)
        patches[1] = mock.patch.object(huashu_motion, "PACKAGE_INTEGRITY", "sha512-" + base64.b64encode(b"x" * 64).decode())
        for patch in patches:
            patch.start()
        try:
            with self.assertRaisesRegex(ValueError, "checksum"):
                huashu_motion.install(lambda *args: None)
        finally:
            for patch in reversed(patches):
                patch.stop()
        self.assertFalse(huashu_motion.PACKAGE.exists())
        self.assertFalse(huashu_motion.RECEIPT.exists())

    def test_extraction_rejects_path_traversal_and_links_in_the_package(self):
        bad = tarball(self.root / "bad.tgz", {"package/../../escape.txt": "x"})
        with self.assertRaisesRegex(ValueError, "Unexpected file"):
            huashu_motion._extract_tar(bad, self.root / "out", "package")
        linked = tarball(self.root / "link.tgz", {"package/a.txt": "x"}, links=[("package/b", "/etc/passwd")])
        with self.assertRaisesRegex(ValueError, "Unexpected link"):
            huashu_motion._extract_tar(linked, self.root / "out2", "package")
        self.assertFalse((self.root / "escape.txt").exists())

    def test_node_archive_links_must_stay_inside_the_archive(self):
        good = tarball(self.root / "node.tgz", {"node-v1/lib/npm-cli.js": "x"},
                       links=[("node-v1/bin/npm", "../lib/npm-cli.js")])
        huashu_motion._extract_tar(good, self.root / "ok", "node-v1")
        self.assertTrue((self.root / "ok" / "node-v1" / "bin" / "npm").is_symlink())
        bad = tarball(self.root / "node-bad.tgz", {"node-v1/a": "x"}, links=[("node-v1/bin/x", "../../../outside")])
        with self.assertRaisesRegex(ValueError, "Unsafe link"):
            huashu_motion._extract_tar(bad, self.root / "no", "node-v1")

    def test_uninstall_removes_only_the_receipted_folder(self):
        self.run_install(self.package())
        neighbour = huashu_motion.ADDONS / "ffmpeg"
        neighbour.mkdir()
        result = huashu_motion.uninstall()
        self.assertEqual(result["removed"], str(huashu_motion.HOME.resolve()))
        self.assertFalse(huashu_motion.HOME.exists())
        self.assertTrue(neighbour.exists())
        with self.assertRaisesRegex(ValueError, "not installed"):
            huashu_motion.uninstall()

    def test_uninstall_refuses_a_receipt_for_another_folder(self):
        huashu_motion.HOME.mkdir()
        huashu_motion.RECEIPT.write_text(json.dumps({"receipt": [str(self.root)]}))
        with self.assertRaisesRegex(ValueError, "safe"):
            huashu_motion.uninstall()
        self.assertTrue(huashu_motion.HOME.exists())

    def test_uninstall_cleans_a_failed_first_install(self):
        (huashu_motion.HOME / "downloads").mkdir(parents=True)
        huashu_motion.uninstall()
        self.assertFalse(huashu_motion.HOME.exists())

    def test_om_runs_with_every_cache_inside_the_addon(self):
        with mock.patch.object(huashu_motion, "find_node", return_value={"ok": True, "path": "/opt/node/bin/node", "version": "v22", "source": "private"}):
            env = huashu_motion.om_env({"PATH": "/usr/bin", "HOME": "/Users/someone"})
        for key in ("OM_HOME", "OM_MUSIC", "OM_SAMPLES", "HOME"):
            self.assertTrue(env[key].startswith(str(huashu_motion.HOME)), key)
        self.assertTrue(env["PATH"].startswith("/opt/node/bin"))

    def test_skill_entry_is_an_engine_skill_with_notices(self):
        with mock.patch.object(huashu_motion, "find_node", return_value={"ok": False}):
            entry = huashu_motion.skill_entry()
        self.assertEqual(entry["kind"], "engine")
        self.assertFalse(entry["installed"])
        names = [row["name"] for row in entry["notices"]]
        self.assertIn("Huashu Motion", names)
        self.assertTrue(any(name.startswith("GSAP") for name in names))

    def test_missing_ffprobe_is_installed_into_the_addon(self):
        archive = tarball(self.root / "ffprobe.tgz", {"package/ffprobe": "binary", "package/ffprobe.exe": "binary",
                                                       "package/README.md": "x"})
        def download(url, target, report, label):
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.read_bytes())
            return target
        key = huashu_motion.platform_key()
        build = (huashu_motion.FFPROBE_BUILDS.get(key) or ("u", "", 1))[0], integrity(archive), 1
        with mock.patch.object(huashu_motion, "_download", side_effect=download), \
             mock.patch.dict(huashu_motion.FFPROBE_BUILDS, {key: build}):
            huashu_motion.HOME.mkdir()
            huashu_motion._install_ffprobe(lambda *args: None)
        name = "ffprobe.exe" if key.startswith("win") else "ffprobe"
        self.assertTrue((huashu_motion.BIN / name).is_file())
        self.assertFalse((huashu_motion.BIN / "README.md").exists())
        env = huashu_motion.om_env({"PATH": "/usr/bin"})
        self.assertIn(str(huashu_motion.BIN), env["PATH"])

    def test_install_refuses_without_ffmpeg_and_fetches_ffprobe_when_missing(self):
        patches = self.fake_install(self.package())[:4]
        for patch in patches:
            patch.start()
        try:
            with mock.patch.object(huashu_motion, "find_ffmpeg", return_value={"ok": False, "path": "", "ffprobe": ""}):
                with self.assertRaisesRegex(ValueError, "Generation tools"):
                    huashu_motion.install(lambda *args: None)
            with mock.patch.object(huashu_motion, "find_ffmpeg", return_value={"ok": False, "path": "ffmpeg", "ffprobe": ""}), \
                 mock.patch.object(huashu_motion, "_install_ffprobe") as ffprobe:
                huashu_motion.install(lambda *args: None)
                ffprobe.assert_called_once()
        finally:
            for patch in reversed(patches):
                patch.stop()

    def test_update_message_never_moves_past_the_tested_pin(self):
        self.assertIn("up to date", huashu_motion.update_message(huashu_motion.VERSION))
        self.assertIn("after testing", huashu_motion.update_message("9.9.9"))

    def test_gsap_is_never_committed_to_openmagia(self):
        root = Path(huashu_motion.__file__).resolve().parent
        tracked = [p for p in root.rglob("*") if "gsap" in p.name.lower()
                   and not any(part in ("addons", ".git", "projects", "node_modules") for part in p.relative_to(root).parts)]
        self.assertEqual(tracked, [])


class EngineSkillRouteTests(unittest.TestCase):
    def test_install_job_reports_ready_and_errors(self):
        import server
        with mock.patch.object(server.huashu_motion, "install") as install, \
             mock.patch.object(server.huashu_motion, "find_chrome", return_value={"ok": True}):
            server.install_engine_skill()
            install.assert_called_once()
        self.assertEqual(server.model_installs["huashu-motion"]["status"], "ready")
        with mock.patch.object(server.huashu_motion, "install", side_effect=ValueError("no network")):
            server.install_engine_skill()
        self.assertEqual(server.model_installs["huashu-motion"], {"status": "error", "message": "no network"})
        server.model_installs.pop("huashu-motion", None)

    def test_ui_offers_skills_tab_engine_card_and_license_rows(self):
        root = Path(huashu_motion.__file__).resolve().parent
        app = (root / "app.js").read_text()
        self.assertIn('data-model-tab="skills"', app)
        self.assertIn("/api/skills/engines/", app)
        self.assertIn("openEngineSkillDetail", app)
        self.assertIn('data-skill-filter="engine"', (root / "index.html").read_text())
        self.assertIn("Huashu Motion", (root / "NOTICE.md").read_text())


if __name__ == "__main__":
    unittest.main()

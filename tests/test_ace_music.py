"""ACE Music engine: pinned release, upgrade detection and the install path."""
import hashlib
import io
import json
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import ace_music


def release_archive(path):
    with tarfile.open(path, "w:gz") as package:
        data = b"#!/bin/sh\n"
        info = tarfile.TarInfo("acemusic")
        info.size, info.mode = len(data), 0o755
        package.addfile(info, io.BytesIO(data))
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class Harness(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        home = Path(self.td.name) / "ace-music"
        self.patches = [mock.patch.object(ace_music, "HOME", home),
                        mock.patch.object(ace_music, "CLI", home / "bin" / "acemusic"),
                        mock.patch.object(ace_music, "RECEIPT", home / "installed.json"),
                        mock.patch("platform.system", return_value="Darwin"),
                        mock.patch("platform.machine", return_value="arm64")]
        for item in self.patches:
            item.start()
            self.addCleanup(item.stop)
        self.home = home

    def install_old(self, version):
        (self.home / "bin").mkdir(parents=True)
        (self.home / "models").mkdir()
        ace_music.CLI.write_text("old")
        (self.home / "models" / "m.bin").write_bytes(b"1234")
        ace_music.RECEIPT.write_text(json.dumps({"version": version, "files": {"models/m.bin": 4}}))


class Versioning(Harness):
    def test_release_is_the_supported_version_and_port_is_local(self):
        self.assertEqual(ace_music.VERSION, "v0.4.0")
        self.assertTrue(ace_music.HOST.startswith("http://127.0.0.1:"))

    def test_older_install_still_works_and_reports_an_update(self):
        self.install_old("v0.1.0")
        state = ace_music.state()
        self.assertTrue(state["ready"])
        self.assertTrue(state["outdated"])
        self.assertEqual(state["version"], "v0.1.0")

    def test_current_install_is_not_outdated(self):
        self.install_old(ace_music.VERSION)
        self.assertFalse(ace_music.state()["outdated"])

    def test_missing_install_is_not_ready_or_outdated(self):
        state = ace_music.state()
        self.assertFalse(state["ready"] or state["outdated"])


class InstallPath(Harness):
    def run_install(self):
        archive_source = Path(self.td.name) / "source.tar.gz"
        digest = release_archive(archive_source)
        calls = []

        def fake_download(url, target):
            calls.append(url)
            Path(target).write_bytes(archive_source.read_bytes())

        response = mock.MagicMock()
        response.__enter__.return_value.read.return_value = (digest + "  file").encode()
        with mock.patch("urllib.request.urlretrieve", side_effect=fake_download), \
             mock.patch("urllib.request.urlopen", return_value=response), \
             mock.patch("subprocess.run") as run:
            outcome = ace_music.install(lambda message: None)
        return outcome, calls, run

    def test_fresh_install_downloads_the_pinned_release(self):
        outcome, calls, run = self.run_install()
        self.assertEqual(outcome, "installed")
        self.assertIn("/v0.4.0/", calls[0])
        self.assertEqual(json.loads(ace_music.RECEIPT.read_text())["version"], "v0.4.0")

    def test_upgrade_stops_the_old_service_and_replaces_the_binary(self):
        self.install_old("v0.1.0")
        outcome, calls, run = self.run_install()
        self.assertEqual(outcome, "updated")
        self.assertEqual(ace_music.CLI.read_text(), "#!/bin/sh\n")
        stops = [c for c in run.call_args_list if c.args[0][1:3] == ["service", "stop"]]
        self.assertEqual(len(stops), 1)
        self.assertFalse(ace_music.state()["outdated"])

    def test_current_install_downloads_no_new_engine(self):
        self.install_old(ace_music.VERSION)
        outcome, calls, run = self.run_install()
        self.assertEqual((outcome, calls), ("current", []))

    def test_checksum_mismatch_leaves_the_old_engine_in_place(self):
        self.install_old("v0.1.0")
        response = mock.MagicMock()
        response.__enter__.return_value.read.return_value = b"0" * 64
        with mock.patch("urllib.request.urlretrieve", side_effect=lambda u, t: Path(t).write_bytes(b"x")), \
             mock.patch("urllib.request.urlopen", return_value=response), \
             mock.patch("subprocess.run"):
            with self.assertRaises(ValueError):
                ace_music.install(lambda message: None)
        self.assertEqual(ace_music.CLI.read_text(), "old")


if __name__ == "__main__":
    unittest.main()

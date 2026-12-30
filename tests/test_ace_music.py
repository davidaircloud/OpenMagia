"""ACE Music engine: pinned release, install path, song controls and song edits."""
import hashlib
import io
import json
import sys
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
        self.assertEqual(ace_music.VERSION, "v0.4.1")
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
        self.assertIn("/v0.4.1/", calls[0])
        self.assertEqual(json.loads(ace_music.RECEIPT.read_text())["version"], "v0.4.1")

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


FAKE_ENGINE = """#!%s
import json, os, sys
home = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
args = sys.argv[1:]
plan = open(args[args.index("--plan") + 1]).read() if "--plan" in args else None
score = open(args[args.index("--score") + 1]).read() if "--score" in args else None
with open(os.path.join(home, "calls.jsonl"), "a") as log:
    log.write(json.dumps({"args": args, "plan": plan, "score": score}) + "\\n")
if "-o" in args:
    open(args[args.index("-o") + 1], "wb").write(b"audio")
if args[0] == "upload":
    print(json.dumps({"id": "u" * 32}))
elif "--json" in args:
    print(json.dumps({"id": "n" * 32}))
"""


class Songs(Harness):
    """Requests against a stand-in engine that records its command lines."""

    def setUp(self):
        super().setUp()
        self.install_old(ace_music.VERSION)
        ace_music.CLI.write_text(FAKE_ENGINE % sys.executable)
        ace_music.CLI.chmod(0o755)
        self.output = Path(self.td.name) / "song.wav"
        self.song = {"id": "m1", "kind": "audio", "status": "ready", "duration": 30.0,
                     "generation": {"engine": "ace-music", "prompt": "Warm soul",
                                    "params": {"seed": 7, "lyrics": "[Verse]\nHello"}}}

    def save_song(self, name="a" * 32, **options):
        folder = self.home / "library" / "versions" / name
        folder.mkdir(parents=True)
        (folder / "session.json").write_text(json.dumps({
            "status": "complete", "samples": 30 * 48000,
            "options": {"caption": "Warm soul", "seed": 7, "lyrics": "[Verse]\nHello", **options}}))
        return name

    def install_encoder(self):
        for name, size in ace_music.ENCODER_FILES.items():
            path = self.home / "models" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("wb") as file:
                file.truncate(size)

    def generate(self, params, media=None, prompt="Warm soul"):
        made = ace_music.generate({"prompt": prompt, "params": {"seed": 5, **params}}, self.output,
                                  lambda: False, lambda phase: None, media, Path("/songs/source.wav"))
        calls = [json.loads(line) for line in (self.home / "calls.jsonl").read_text().splitlines()]
        self.assertEqual(calls[0]["args"][:2], ["service", "start"])
        return made, calls[1:]

    def edit(self, action, media=None, **values):
        return self.generate({"song_edit": {"action": action, "media_id": "m1", **values}}, media or self.song)

    def value(self, call, name):
        return call["args"][call["args"].index(name) + 1]

    def test_tempo_key_and_time_signature_reach_the_engine_as_a_plan(self):
        made, calls = self.generate({"bpm": 92, "keyscale": "F# minor", "timesignature": "6/8", "duration_seconds": 20})
        self.assertEqual(made["song"], "n" * 32)
        self.assertEqual(calls[0]["plan"], "bpm: 92.0\nkeyscale: F# minor\ntimesignature: 6/8\n")
        self.assertEqual(calls[0]["args"][-2:], ["--", "Warm soul"])

    def test_a_song_without_controls_sends_no_plan(self):
        _, calls = self.generate({"plan_mode": "off"})
        self.assertFalse({"--plan", "--score", "--abc", "--hissyfilter"} & set(calls[0]["args"]))

    def test_supplied_score_replaces_the_written_one(self):
        _, calls = self.generate({"abc": "X:1\nK:C\nCDEF|", "plan_mode": "full"})
        self.assertEqual(calls[0]["score"], "X:1\nK:C\nCDEF|")
        self.assertNotIn("--abc", calls[0]["args"])

    def test_text_that_looks_like_an_option_stays_text(self):
        _, calls = self.generate({"lyrics": "--models"}, prompt="--out")
        self.assertIn("--lyrics=--models", calls[0]["args"])
        self.assertEqual(calls[0]["args"][-2:], ["--", "--out"])

    def test_controls_are_validated(self):
        for bad in ({"bpm": 5}, {"bpm": "fast"}, {"bpm": True}, {"bpm": float("nan")}, {"keyscale": "H major"},
                    {"timesignature": "7/3"}, {"hissyfilter": 2}):
            with self.subTest(bad), self.assertRaises(ValueError):
                ace_music.song_controls(bad)
        self.assertEqual(ace_music.song_controls({"bpm": "", "keyscale": "", "hissyfilter": 0}), {})

    def test_section_edits_become_engine_commands(self):
        song = self.save_song()
        cases = [("replace", {"from": 8, "to": 14}, ("8.0", "14.0", None)),
                 ("replace", {"from": 8, "to": 14, "length": 4}, ("8.0", "14.0", "4.0")),
                 ("insert", {"from": 10, "length": 6}, ("10.0", "10.0", "6.0")),
                 ("remove", {"from": 0, "to": 5}, ("0.0", "5.0", "0")),
                 ("extend", {"length": 12}, ("30.0", "30.0", "12.0"))]
        for action, values, (start, end, length) in cases:
            with self.subTest(action, **values):
                (self.home / "calls.jsonl").unlink(missing_ok=True)
                made, calls = self.edit(action, **values)
                self.assertEqual(made, {"song": "n" * 32, "source": song})
                self.assertEqual(calls[0]["args"][:2], ["replace", song])
                self.assertEqual((self.value(calls[0], "--from"), self.value(calls[0], "--to")), (start, end))
                self.assertEqual(self.value(calls[0], "--length") if length else None, length)
                self.assertEqual("--length" in calls[0]["args"], length is not None)

    def test_rewrite_and_render_again(self):
        song = self.save_song()
        _, calls = self.edit("continue", **{"from": 12})
        self.assertEqual(calls[0]["args"][:4], ["retake", song, "--at", "12.0"])
        (self.home / "calls.jsonl").unlink()
        _, calls = self.edit("rerender", strength=0.4)
        self.assertEqual(calls[0]["args"][:2], ["rerender", song])
        self.assertEqual(self.value(calls[0], "--strength"), "0.4")

    def test_only_changed_words_are_sent(self):
        self.save_song()
        _, calls = self.edit("replace", **{"from": 8, "to": 14}, lyrics="[Verse]\nHello", description="Warm soul")
        self.assertFalse([a for a in calls[0]["args"] if a.startswith(("--lyrics", "--description"))])
        (self.home / "calls.jsonl").unlink()
        _, calls = self.edit("replace", **{"from": 8, "to": 14}, lyrics="[Verse]\nGoodbye")
        self.assertIn("--lyrics=[Verse]\nGoodbye", calls[0]["args"])

    def test_edits_outside_the_song_are_refused(self):
        for action, values in (("replace", {"from": 0, "to": 5}), ("replace", {"from": 9, "to": 9}),
                               ("remove", {"from": 0, "to": 30}), ("insert", {"from": 40, "length": 5}),
                               ("extend", {}), ("extend", {"length": 580}), ("rerender", {"strength": 0}), ("mix", {})):
            with self.subTest(action, **values), self.assertRaises(ValueError):
                ace_music.song_edit({"action": action, "media_id": "m1", **values}, 30)

    def test_the_saved_id_wins_and_an_ambiguous_match_is_not_guessed(self):
        first = self.save_song()
        self.assertEqual(ace_music.find_song(self.song), first)
        second = self.save_song("b" * 32)
        self.assertIsNone(ace_music.find_song(self.song))
        self.assertEqual(ace_music.find_song({**self.song, "ace_song_id": second}), second)
        self.assertIsNone(ace_music.find_song({**self.song, "ace_song_id": "../../etc", "generation": {}}))

    def test_imported_song_needs_the_encoder_then_is_described_and_encoded(self):
        song = {"id": "m1", "kind": "audio", "duration": 30.0}
        with self.assertRaisesRegex(ValueError, "audio encoder"):
            self.edit("extend", song, length=10, description="Folk")
        self.install_encoder()
        with self.assertRaisesRegex(ValueError, "Describe"):
            self.edit("extend", song, length=10)
        made, calls = self.edit("extend", song, length=10, description="Folk", lyrics="La")
        self.assertEqual(made["source"], "u" * 32)
        self.assertEqual([call["args"][0] for call in calls], ["upload", "edit", "encode", "replace"])
        self.assertIn("--description=Folk", calls[1]["args"])

    def test_hissyfilter_needs_the_encoder(self):
        with self.assertRaisesRegex(ValueError, "audio encoder"):
            ace_music.check({"hissyfilter": 0.5})
        self.install_encoder()
        _, calls = self.generate({"hissyfilter": 0.5})
        self.assertEqual(self.value(calls[0], "--hissyfilter"), "0.5")

    def test_older_engine_makes_plain_songs_and_asks_for_an_update_otherwise(self):
        receipt = json.loads(ace_music.RECEIPT.read_text())
        ace_music.RECEIPT.write_text(json.dumps({**receipt, "version": "v0.1.0"}))
        ace_music.check({"lyrics": "La"})
        for params in ({"bpm": 90}, {"abc": "K:C"}, {"song_edit": {"action": "extend", "media_id": "m1", "length": 5}}):
            with self.subTest(params), self.assertRaisesRegex(ValueError, "Update ACE Music"):
                ace_music.check(params, self.song)

    def test_mcp_song_edit_goes_to_media_and_leaves_the_timeline(self):
        import editor_service
        import generation_tools
        import server
        self.save_song()
        project = {"slug": "test", "media": [self.song], "tracks": [{"id": "A1", "kind": "audio", "clips": []}]}
        body = {"revision": editor_service.revision(project), "media_id": "m1", "action": "replace",
                "from": 8, "to": 14, "lyrics": "[Verse]\nGoodbye"}
        with mock.patch("production_service.store", side_effect=lambda app, old, new, *rest: new):
            candidate = generation_tools.propose_song_edit(server, project, body)
            request = candidate["productionRequests"][-1]
            self.assertEqual(request["params"]["song_edit"]["lyrics"], "[Verse]\nGoodbye")
            self.assertEqual((request["kind"], request["params"]["music_model"]), ("music", "ace-music"))
            self.assertEqual(candidate["tracks"], project["tracks"])
            with self.assertRaises(ValueError):
                generation_tools.propose_song_edit(server, project, {**body, "to": 90})
            with self.assertRaises(ValueError):
                generation_tools.propose_song_edit(server, project, {**body, "revision": "old"})

    def test_stopping_returns_nothing(self):
        ace_music.CLI.write_text("#!/bin/sh\ncase $1 in run) exec sleep 20;; esac\n")
        self.assertIsNone(ace_music.generate({"prompt": "x", "params": {}}, self.output, lambda: True, lambda p: None))


if __name__ == "__main__":
    unittest.main()

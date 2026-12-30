"""Talking avatars: settings, placement on the timeline, queue handling and MCP."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock
import wave

import avatar_models
import avatar_worker
import editor_service
import generation_tools
import magia_intent
import server
from tests import avatar_stand_in

CHOICES = {"image_media_id": "face", "audio_media_id": "voice", "likeness_permission": True}


class SettingsTests(unittest.TestCase):
    media = [{"id": "face", "kind": "image", "status": "ready", "w": 1024, "h": 1024},
             {"id": "voice", "kind": "audio", "status": "ready", "duration": 12}]

    def test_clamp_and_validation(self):
        params = avatar_models.clamp({**CHOICES, "resolution": "8k", "seed": "x"})
        self.assertEqual((params["resolution"], params["seed"]), ("480p", 42))
        image, voice = avatar_models.validate(params, self.media)
        self.assertEqual((image["id"], voice["id"]), ("face", "voice"))
        for change in [{"image_media_id": "voice"}, {"audio_media_id": "face"}, {"likeness_permission": "yes"}]:
            with self.assertRaises(ValueError):
                avatar_models.validate(avatar_models.clamp({**CHOICES, **change}), self.media)
        with self.assertRaises(ValueError):
            avatar_models.validate(params, [self.media[0], {**self.media[1], "duration": 200}])

    def test_frame_follows_the_portrait_and_segments_cover_the_voice(self):
        self.assertEqual(avatar_models.frame_size(1920, 1080, "480p"), (480, 832))
        self.assertEqual(avatar_models.frame_size(1080, 1920, "720p"), (1280, 720))
        self.assertTrue(all(h % 16 == 0 and w % 16 == 0 for sizes in avatar_models.SIZES.values() for h, w in sizes))
        for seconds in (1, 3.72, 3.73, 12, 119.9):
            count = avatar_models.segments(seconds)
            self.assertGreaterEqual(93 + (count - 1) * 80, seconds * 25)

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg required")
    def test_lips_follow_a_later_voice_and_the_video_keeps_the_original(self):
        with tempfile.TemporaryDirectory() as folder:
            voice = str(Path(folder) / "voice.wav")
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=300:sample_rate=48000:duration=1", voice], check=True)
            with wave.open(voice) as original, wave.open(avatar_worker.delayed_voice(voice, folder)) as delayed:
                extra = delayed.getnframes() - original.getnframes()
                self.assertEqual(extra, 48000 * 2 // avatar_worker.FPS)
                self.assertEqual(set(delayed.readframes(extra)), {0})
                self.assertEqual(delayed.readframes(48000), original.readframes(48000))

    def test_worker_counts_steps_across_segments(self):
        with mock.patch.object(avatar_worker, "report") as report, mock.patch("sys.stderr"):
            log = avatar_worker.Progress()
            for line in ("  segment 2/3", "    step 4/8 12.0s"):
                log(line)
        report.assert_called_once_with("denoising avatar", 12, 24)

    def test_runtime_source_must_match_its_checksum(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict("sys.modules", {"certifi": mock.Mock(where=lambda: None)}), \
                mock.patch("urllib.request.urlopen") as download:
            download.return_value.__enter__.return_value.read.return_value = b"something else"
            with self.assertRaisesRegex(RuntimeError, "checksum"):
                avatar_worker.install_source(*avatar_models.RUNTIME_SOURCE, Path(folder) / "source")
            self.assertFalse((Path(folder) / "source").exists())

    def test_magia_answers_what_it_can_do(self):
        self.assertEqual(magia_intent.capability_question("Can you make a talking avatar?"), "avatar")


@unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
class ProjectTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name).resolve()
        self.addons = root / "addons"
        for target, name, value in [(avatar_models, "ADDONS", self.addons), (server, "PROJECTS", root / "projects"),
                                    (server, "ACTIVE_FILE", root / "active.json"), (server, "MODEL_SOURCE_FILE", root / "sources.json"),
                                    (server, "MODEL_REGISTRY_FILE", root / "registry.json"), (server, "_saved_model_sources", {}),
                                    (server, "queue", []), (server, "active_job", None)]:
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        media = root / "projects/test/media"
        media.mkdir(parents=True)
        server.subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=2", str(media / "voice.wav")], check=True)
        server.subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=s=640x640", "-frames:v", "1", str(media / "face.png")], check=True)
        self.project = {"slug": "test", "name": "Test", "canvas": {"width": 640, "height": 360}, "characters": [], "order": ["s1"],
                        "media": [{"id": "voice", "name": "Speech 1", "kind": "audio", "status": "ready", "src": "media/voice.wav", "duration": 2, "hasAudio": True},
                                  {"id": "face", "name": "Portrait", "kind": "image", "status": "ready", "src": "media/face.png", "w": 640, "h": 640}],
                        "tracks": [{"id": "V2", "kind": "video", "clips": []}, {"id": "V1", "kind": "video", "clips": []}, {"id": "A1", "kind": "audio", "clips": []}],
                        "scenes": [{"id": "s1", "name": "Avatar 1", "generation_type": "avatar", "status": "queued", "prompt": "",
                                    "params": server.clamp_generation_params(CHOICES, "avatar")}]}

    def run_job(self):
        server.save_project(self.project)
        server.run_job("s1", self.project)
        return server.load_project_slug("test")

    def test_avatar_sits_muted_over_its_speech(self):
        avatar_stand_in.install(self.addons)
        self.project["tracks"][2]["clips"] = [{"id": "a", "mediaId": "voice", "start": 3, "in": 0, "out": 2}]
        self.project["tracks"][1]["clips"] = [{"id": "b", "mediaId": "face", "start": 0, "in": 0, "out": 4}]
        done = self.run_job()
        take = next(item for item in done["media"] if item.get("scene_id") == "s1")
        self.assertEqual((take["status"], take["kind"], take["generation"]["type"], take["w"]), ("ready", "video", "avatar", 576))
        clip = done["tracks"][0]["clips"][0]
        self.assertEqual((clip["mediaId"], clip["start"], clip["muted"]), (take["id"], 3, True))
        folder = server.proj_dir("test") / "media"
        self.assertTrue(json.loads((folder / "gen-s1.seen.json").read_text())["prompt"])
        self.assertFalse(list(folder.glob("*.request.json")) + list(folder.glob("*.voice.wav")))

    def test_avatar_keeps_its_sound_when_the_speech_is_not_on_the_timeline(self):
        avatar_stand_in.install(self.addons)
        clip = self.run_job()["tracks"][1]["clips"][0]
        self.assertEqual((clip["start"], clip["muted"]), (0, False))

    def test_failure_is_saved_and_frees_the_queue(self):
        avatar_stand_in.install(self.addons)
        self.project["scenes"][0]["prompt"] = "FAIL"
        scene = self.run_job()["scenes"][0]
        self.assertEqual(scene["status"], "error")
        self.assertIn("the stand-in avatar failed", scene["error"])
        self.assertIsNone(server.active_job)

    def test_uninstall_removes_the_add_on(self):
        avatar_stand_in.install(self.addons)
        row = next(row for row in server.model_management_state()["installations"] if row.get("media") == "avatar")
        self.assertTrue(row["active"])
        server.uninstall_managed_model(row["id"])
        self.assertFalse(avatar_models.home().exists())

    def test_mcp_proposal_validates_and_starts_nothing(self):
        server.save_project(self.project)
        body = {"revision": editor_service.revision(self.project), "kind": "avatar", "prompt": "", "params": dict(CHOICES)}
        with self.assertRaisesRegex(ValueError, "Install LongCat Avatar"):
            generation_tools.propose(server, self.project, body)
        avatar_stand_in.install(self.addons)
        self.assertIn("mute it", json.dumps(generation_tools.propose(server, self.project, body)))
        self.assertEqual(server.queue, [])
        for change in [{"likeness_permission": False}, {"resolution": "4k"}, {"voice": "recording"}]:
            with self.assertRaises(ValueError):
                generation_tools.propose(server, self.project, {**body, "params": {**CHOICES, **change}})


if __name__ == "__main__":
    unittest.main()

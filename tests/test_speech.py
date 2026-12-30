"""Speech models: settings, worker parts, the queue, uninstall and MCP proposals."""
import json
from pathlib import Path
import shutil
import tempfile
import types
import unittest
from unittest import mock

import generation_tools
import editor_service
import server
import speech_models
import speech_worker
from tests import speech_stand_in

CLONE = {"voice": "recording", "voice_media_id": "rec", "voice_permission": True, "reference_text": "Hello there."}


class SettingsTests(unittest.TestCase):
    media = [{"id": "rec", "kind": "audio", "status": "ready", "duration": 8}]

    def test_every_setting_survives_a_model_switch(self):
        first = speech_models.clamp({**CLONE, "speech_model": "voxcpm2", "delivery": "whispering", "guidance": 2.4, "steps": 20, "seed": 9})
        second = speech_models.clamp({**first, "speech_model": "qwen3-tts"})
        self.assertEqual({**first, "speech_model": "qwen3-tts"}, second)

    def test_values_are_bounded_and_unknown_model_uses_the_active_one(self):
        value = speech_models.clamp({"speech_model": "other", "guidance": 99, "steps": "x", "seed": -4, "voice": 3}, "qwen3-tts")
        self.assertEqual((value["speech_model"], value["guidance"], value["steps"], value["seed"], value["voice"]),
                         ("qwen3-tts", 3, 20, 0, "recording"))

    def test_models_get_only_what_they_can_use(self):
        params = speech_models.clamp({**CLONE, "speech_model": "qwen3-tts", "delivery": "whispering"})
        request = speech_models.build_request("Hi", params, "out.wav", "ref.wav", "Hello there.")
        self.assertEqual(request["delivery"], "")
        self.assertNotIn("guidance", request)
        self.assertEqual(set(request["weights"]), {"base", "design"})
        designed = speech_models.clamp({"speech_model": "qwen3-tts", "voice": "description", "voice_description": "Old sailor", "delivery": "whispering"})
        self.assertEqual(speech_models.build_request("Hi", designed, "out.wav")["delivery"], "whispering")

    def test_validation(self):
        ok = speech_models.clamp(CLONE)
        self.assertEqual(speech_models.validate("Hi", ok, self.media)["id"], "rec")
        for script, params, media in [("", ok, self.media), ("a" * 5001, ok, self.media), ("Hi", ok, []),
                                      ("Hi", {**ok, "voice_permission": False}, self.media),
                                      ("Hi", ok, [{**self.media[0], "duration": 2}]),
                                      ("Hi", ok, [{**self.media[0], "status": "running"}]),
                                      ("Hi", speech_models.clamp({"voice": "description"}), self.media)]:
            with self.assertRaises(ValueError):
                speech_models.validate(script, params, media)

    def test_long_recording_uses_only_words_inside_the_part_that_is_sent(self):
        source = {"duration": 50, "transcript": {"words": [{"word": "in", "end": 29}, {"word": "out", "end": 31}]}}
        self.assertEqual(speech_models.reference_transcript(speech_models.clamp(CLONE), source), "in")
        self.assertEqual(speech_models.reference_transcript(speech_models.clamp(CLONE), {"duration": 8}), "Hello there.")


class WorkerTests(unittest.TestCase):
    def test_script_parts_keep_every_word_in_order(self):
        script = "One. Two!\n\nThree is a longer sentence, " + "with many words " * 40 + ". 你好。再见！"
        parts = speech_worker.split_script(script)
        self.assertEqual("".join(script.split()), "".join("".join(text for text, _ in parts).split()))
        self.assertTrue(all(len(text) <= speech_worker.PART_CHARACTERS for text, _ in parts))
        self.assertEqual(parts[-1][1], 0)

    def test_paragraphs_get_a_longer_pause(self):
        paragraph = "This paragraph is long enough to stand on its own as one part of the take."
        self.assertEqual([pause for _, pause in speech_worker.split_script(paragraph + "\n" + paragraph)],
                         [speech_worker.PARAGRAPH_PAUSE, 0])

    def run_worker(self, request):
        """Run generate() with models that only record how they were called."""
        calls = []
        try:
            import numpy
        except ImportError:
            self.skipTest("numpy is part of the speech runtime")
        result = types.SimpleNamespace(audio=numpy.zeros(2400), sample_rate=24000)

        class Model:
            def __init__(self, path): self.path = path
            def _tokenize(self, text): return text.split()
            def generate(self, **options): calls.append((self.path, options)); return [result]
            def generate_voice_design(self, **options): calls.append((self.path, options)); return [result]

        with tempfile.TemporaryDirectory() as folder, mock.patch.object(speech_worker, "report"):
            output = Path(folder) / "take.wav"
            speech_worker.generate({"output": str(output), "seed": 4, "weights": {"base": "base", "design": "design"},
                                    "delivery": "", "guidance": 2, "steps": 10, **request}, Model, lambda seed: None)
            self.assertTrue(output.is_file())
            self.assertEqual([path.name for path in Path(folder).iterdir()], ["take.wav"])
        return calls

    LONG = "This paragraph is long enough to stand on its own as one part of the take.\nAnd this second paragraph is also long enough to be spoken separately."

    def test_vox_uses_the_transcript_unless_a_delivery_is_directed(self):
        plain = self.run_worker({"model": "voxcpm2", "script": "Hi", "reference": "r.wav", "reference_text": "Hello"})[0][1]
        self.assertEqual((plain["prompt_text"], plain["prompt_audio"]), ("Hello", "r.wav"))
        self.assertNotIn("instruct", plain)
        directed = self.run_worker({"model": "voxcpm2", "script": "Hi", "reference": "r.wav", "reference_text": "Hello", "delivery": "sad (very)"})[0][1]
        self.assertEqual((directed["instruct"], directed["ref_audio"]), ("sad very", "r.wav"))
        self.assertNotIn("prompt_text", directed)

    def test_described_voice_is_designed_once_then_cloned(self):
        vox = self.run_worker({"model": "voxcpm2", "script": self.LONG, "description": "Old sailor"})
        self.assertEqual(vox[0][1]["instruct"], "Old sailor")
        self.assertNotIn("instruct", vox[1][1])
        self.assertTrue(vox[1][1]["ref_audio"].endswith(".voice.wav"))
        qwen = self.run_worker({"model": "qwen3-tts", "script": self.LONG, "description": "Old sailor", "delivery": "calm"})
        self.assertEqual([path for path, _ in qwen], ["design", "base"])
        self.assertEqual(qwen[0][1]["instruct"], "Old sailor, calm")
        self.assertEqual(qwen[1][1]["ref_text"], self.LONG.split("\n")[0])


class ProjectTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        root = Path(self.td.name).resolve()
        self.addons = root / "addons"
        for target, name, value in [(speech_models, "ADDONS", self.addons), (server, "PROJECTS", root / "projects"),
                                    (server, "ACTIVE_FILE", root / "active.json"), (server, "MODEL_SOURCE_FILE", root / "sources.json"),
                                    (server, "MODEL_REGISTRY_FILE", root / "registry.json"), (server, "_saved_model_sources", {}),
                                    (server, "queue", []), (server, "active_job", None)]:
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        media = root / "projects/test/media"
        media.mkdir(parents=True)
        if shutil.which("ffmpeg"):
            server.subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=4", str(media / "voice.wav")], check=True)
        self.project = {"slug": "test", "name": "Test", "canvas": {"width": 640, "height": 360}, "characters": [], "order": ["s1"],
                        "media": [{"id": "rec", "name": "Voice", "kind": "audio", "status": "ready", "src": "media/voice.wav", "duration": 4, "hasAudio": True}],
                        "tracks": [{"id": "V1", "kind": "video", "clips": []}, {"id": "A1", "kind": "audio", "clips": []}],
                        "scenes": [{"id": "s1", "name": "Speech 1", "generation_type": "speech", "status": "queued", "prompt": "Hello world",
                                    "params": server.clamp_generation_params({**CLONE, "speech_model": "voxcpm2"}, "speech")}]}
        server.save_project(self.project)

    def test_active_model_falls_back_to_the_one_that_is_installed(self):
        self.assertFalse(server.speech_engine_state()["ready"])
        speech_stand_in.install(self.addons, "qwen3-tts")
        self.assertEqual(server.active_speech_model(), "qwen3-tts")
        speech_stand_in.install(self.addons, "voxcpm2")
        self.assertEqual(server.active_speech_model(), "voxcpm2")
        server.select_model_source("speech_backend", model_id="qwen3-tts", role="speech_generation")
        self.assertEqual(server.active_speech_model(), "qwen3-tts")
        with self.assertRaises(ValueError):
            server.select_model_source("speech_backend", model_id="yue2", role="speech_generation")

    @unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
    def test_take_lands_on_the_audio_track_with_its_settings(self):
        speech_stand_in.install(self.addons, "voxcpm2")
        server.run_job("s1", self.project)
        done = server.load_project_slug("test")
        take = next(item for item in done["media"] if item.get("scene_id") == "s1")
        self.assertEqual((take["status"], take["kind"], take["generation"]["type"]), ("ready", "audio", "speech"))
        self.assertEqual(take["generation"]["params"]["speech_model"], "voxcpm2")
        self.assertEqual(done["tracks"][1]["clips"][0]["mediaId"], take["id"])
        folder = server.proj_dir("test") / "media"
        seen = json.loads((folder / "gen-s1.seen.json").read_text())
        self.assertEqual((seen["script"], seen["reference_text"]), ("Hello world", "Hello there."))
        self.assertFalse(list(folder.glob("*.request.json")) + list(folder.glob("*.reference.wav")))

    @unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
    def test_failure_is_saved_and_frees_the_queue(self):
        speech_stand_in.install(self.addons, "voxcpm2")
        self.project["scenes"][0]["prompt"] = "FAIL"
        server.save_project(self.project)
        server.run_job("s1", self.project)
        scene = server.load_project_slug("test")["scenes"][0]
        self.assertEqual(scene["status"], "error")
        self.assertIn("the stand-in model failed", scene["error"])
        self.assertIsNone(server.active_job)

    def test_uninstall_removes_one_model_and_keeps_the_other(self):
        for model in speech_models.MODELS:
            speech_stand_in.install(self.addons, model)
        state = server.model_management_state()
        rows = {row["backend_id"]: row for row in state["installations"] if row.get("media") == "speech"}
        self.assertEqual({key: row["active"] for key, row in rows.items()}, {"voxcpm2": True, "qwen3-tts": False})
        self.assertTrue(server.uninstall_managed_model("install-voxcpm2")["active_removed"])
        self.assertFalse((self.addons / "voxcpm2").exists())
        self.assertEqual(server.active_speech_model(), "qwen3-tts")

    def test_mcp_proposal_validates_and_starts_nothing(self):
        speech_stand_in.install(self.addons, "qwen3-tts")
        body = {"revision": editor_service.revision(self.project), "kind": "speech", "prompt": "Hello world",
                "params": {**CLONE, "speech_model": "qwen3-tts", "delivery": "angry"}}
        result = generation_tools.propose(server, self.project, body)
        self.assertIn("delivery direction is not used", json.dumps(result))
        self.assertEqual(server.queue, [])
        for change in [{"voice_permission": False}, {"speech_model": "voxcpm2"}, {"lyrics": "la"}]:
            with self.assertRaises(ValueError):
                generation_tools.propose(server, self.project, {**body, "params": {**body["params"], **change}})
        with self.assertRaises(ValueError):
            generation_tools.propose(server, self.project, {**body, "kind": "music"})


if __name__ == "__main__":
    unittest.main()

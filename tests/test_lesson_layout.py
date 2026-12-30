"""Magia composes lessons, titles and captions, and survives small-model mistakes."""
import copy
import json
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import caption_copy
import captions
import editor_routes
import lesson_layout
import magia_chat
import openmagia_mcp
import server

WORDS = [{"word": word, "start": i * .5, "end": i * .5 + .4} for i, word in enumerate(
    "Hi, I'm Vero. A computer imagined this scene. It starts as noise.".split())]


def project(captioned=True):
    voice = {"id": "voice", "kind": "audio", "name": "Vero narration", "duration": 9, "hasAudio": True}
    if captioned:
        voice["transcript"] = {"words": copy.deepcopy(WORDS)}
    clip = lambda i, m, out, **more: {"id": i, "mediaId": m, "start": 0, "in": 0, "out": out, **more}
    return {"slug": "test", "canvas": {"width": 896, "height": 512}, "media": [
        voice,
        {"id": "face", "kind": "image", "name": "Vero portrait", "w": 576, "h": 576},
        {"id": "boat", "kind": "video", "name": "Paper boat", "duration": 5, "w": 896, "h": 512, "hasAudio": True},
        {"id": "avatar", "kind": "video", "name": "Vero avatar", "duration": 9, "w": 576, "h": 576, "hasAudio": True,
         "generation": {"type": "avatar", "params": {"image_media_id": "face", "audio_media_id": "voice"}}}],
        "tracks": [{"id": "V2", "kind": "video", "name": "Overlay", "clips": []},
                   {"id": "V1", "kind": "video", "name": "Video", "clips": [clip("a", "avatar", 9, muted=True)]},
                   {"id": "A1", "kind": "audio", "name": "Audio", "clips": [clip("n", "voice", 9)]}]}


class Base(unittest.TestCase):
    def setUp(self):
        self.p = project()
        self.model = None
        def save(value):
            self.p = copy.deepcopy(value)
        def run(cmd, timeout=60):
            if isinstance(self.model, Exception):
                raise self.model
            return self.model
        self.app = SimpleNamespace(lock=threading.RLock(), load_project=lambda: copy.deepcopy(self.p), save_project=save,
                                   push_timeline_undo=lambda *a, **k: None, formatter_available=lambda: self.model is not None,
                                   run_formatter_command=run, FORMATTER_BIN="x", FORMATTER_MODEL="y", PORT=8730,
                                   timeline_magia_plan=server.timeline_magia_plan,
                                   apply_timeline_magia_plan=server.apply_timeline_magia_plan)
        magia_chat.DRAFTS.clear()

    def answer(self, value, code=0):
        self.model = SimpleNamespace(stdout=value if isinstance(value, str) else json.dumps(value), stderr="", returncode=code)

    def chat(self, message, **extra):
        return magia_chat.handle(self.app, "chat", {"project": "test", "message": message, "scope": "timeline", **extra})

    def apply(self, result):
        magia_chat.handle(self.app, "chat-apply", {"project": "test", "id": result["proposal"]["id"]})

    def clips(self, media):
        return sorted((c for t in self.p["tracks"] for c in t["clips"] if c["mediaId"] == media and not c.get("lessonBackdrop")), key=lambda c: c["start"])


class Lessons(Base):
    def test_one_sentence_builds_the_whole_lesson_and_reset_restores_it(self):
        before = copy.deepcopy(self.p)
        result = self.chat("Make a lesson where Vero presents the paper boat clip, with a title that says “How AI makes video” and captions.")
        self.assertEqual(self.p, before)
        self.apply(result)
        full, small, last = self.clips("avatar")
        boat, = self.clips("boat")
        self.assertEqual((full["start"], last["out"]), (0, 9))
        self.assertAlmostEqual(small["start"], boat["start"]); self.assertAlmostEqual(last["start"], boat["start"] + 5)
        for part in (full, small, last):
            self.assertAlmostEqual(part["start"], part["in"])  # lips stay with the voice
            self.assertTrue(part["muted"])
        self.assertTrue(boat["muted"])
        self.assertNotIn("mask", full); self.assertEqual(small["mask"]["type"], "circle")
        lanes = [t["id"] for t in self.p["tracks"]]
        owner = lambda clip: next(t["id"] for t in self.p["tracks"] if clip in t["clips"])
        self.assertLess(lanes.index(owner(small)), lanes.index(owner(boat)))
        texts = [cue["text"] for cue in captions.timeline(self.p)]
        self.assertIn("How AI makes video", texts); self.assertIn("Hi, I'm Vero.", texts)
        magia_chat.handle(self.app, "chat-reset", {"project": "test", "id": result["proposal"]["id"]})
        self.assertEqual(self.p["tracks"], before["tracks"]); self.assertNotIn("captionTracks", self.p)

    def test_asking_again_replaces_the_layout_and_title(self):
        self.apply(self.chat("Make a lesson with my presenter and a title that says “One”."))
        self.apply(self.chat("Make a lesson with my presenter in the top left corner and a title that says “Two”."))
        self.assertEqual(len(self.clips("avatar")), 3); self.assertEqual(len(self.clips("boat")), 1)
        self.assertLess(self.clips("avatar")[1]["position"]["x"], 0)
        self.assertEqual([c["text"] for c in captions.timeline(self.p)], ["Two"])

    def test_unplaced_presenter_follows_its_voice_and_long_material_is_shortened(self):
        self.p["tracks"][1]["clips"] = []; self.p["tracks"][2]["clips"][0]["start"] = 2
        self.p["media"][2]["duration"] = 30
        self.apply(self.chat("Create an educational video with my avatar explaining the paper boat"))
        parts = self.clips("avatar")
        self.assertAlmostEqual(parts[0]["start"], 2); self.assertAlmostEqual(parts[-1]["start"] + parts[-1]["out"] - parts[-1]["in"], 11)
        self.assertTrue(all(p["muted"] for p in parts)); self.assertLess(self.clips("boat")[0]["out"], 7)

    def test_presenter_voice_is_kept_when_it_is_the_only_one(self):
        self.p["tracks"][1]["clips"][0]["muted"] = False; self.p["tracks"][2]["clips"] = []
        self.apply(self.chat("Make a lesson with my presenter"))
        self.assertFalse(any(p["muted"] for p in self.clips("avatar")))

    def test_captions_on_the_presenter_survive_the_split(self):
        self.p["media"][3]["transcript"] = {"words": copy.deepcopy(WORDS)}
        captions.create(self.p, ["a"]); before = " ".join(c["text"] for c in captions.timeline(self.p))
        self.apply(self.chat("Make a lesson with my presenter"))
        shown = [c["text"] for c in captions.timeline(self.p)]
        self.assertEqual(set(before.split()), set(" ".join(shown).split()))

    def test_other_picture_at_the_same_time_is_kept(self):
        self.p["media"].append({"id": "bg", "kind": "image", "name": "Backdrop"})
        self.p["tracks"][0]["clips"] = self.p["tracks"][1]["clips"]
        self.p["tracks"][1]["clips"] = [{"id": "b", "mediaId": "bg", "start": 0, "in": 0, "out": 9}]
        self.apply(self.chat("Make a lesson with my presenter and the paper boat"))
        self.assertEqual(len(self.clips("bg")), 1); self.assertEqual(self.clips("boat")[0]["muted"], True)

    def test_missing_pieces_are_explained_and_other_requests_are_left_alone(self):
        self.p["media"] = [m for m in self.p["media"] if m["id"] != "boat"]
        self.assertIn("Media first", self.chat("Make a lesson with my presenter")["reply"])
        self.p["media"] = self.p["media"][:2]; self.p["tracks"][1]["clips"] = []
        self.assertIn("Generate → Avatar", self.chat("Make a lesson with my presenter")["reply"])
        for message in ("Plan an educational video about foxes", "Make the presenter warmer", "How do I make a lesson?", "Create an avatar"):
            self.assertIsNone(lesson_layout.chat(self.app, project(), message, {}), message)

    def test_mcp_uses_the_same_layout(self):
        self.assertEqual(openmagia_mcp.SCHEMAS["propose_lesson_layout"][0], "lesson-propose")
        import editor_service
        handler = SimpleNamespace(headers={"Host": "127.0.0.1:8730"})
        body = {"project": "test", "revision": editor_service.revision(self.p), "presenter_media_id": "avatar",
                "material_media_ids": ["face", "boat"], "intro_seconds": 1, "title": "Hello"}
        result = editor_routes.handle(handler, self.app, "lesson-propose", body)
        self.apply(result)
        self.assertEqual(self.clips("face")[0]["start"], 1)
        with self.assertRaisesRegex(ValueError, "timeline changed"):
            editor_routes.handle(handler, self.app, "lesson-propose", body)

    def test_words_stay_clear_of_the_face_and_backdrops_do_not_pile_up(self):
        for _ in range(2):
            self.apply(self.chat("Make a lesson with my presenter and a title that says “Hi”."))
            soft = [c for t in self.p["tracks"] for c in t["clips"] if c.get("lessonBackdrop")]
            self.assertEqual(len(soft), 2); self.assertTrue(all(c["muted"] and c["blur"]["enabled"] for c in soft))
        framing, title, backdrop = lesson_layout.large_framing({"w": 576, "h": 576}, self.p["canvas"])
        self.assertTrue(backdrop)
        self.assertGreater(title["x"] - title["width"] / 2, 50 + framing["position"]["x"] + 100 * 512 / 896 / 2)
        self.assertLessEqual(title["x"] + title["width"] / 2, 100)
        self.assertFalse(lesson_layout.large_framing({"w": 832, "h": 480}, self.p["canvas"])[2])
        cue = next(c for c in captions.timeline(self.p) if c["text"] == "Hi")
        self.assertAlmostEqual(cue["end"], self.clips("boat")[0]["start"])

    def test_lesson_text_stays_clear_of_the_presenter_and_other_titles(self):
        self.p["tracks"][0]["clips"] = [{"id": "b", "mediaId": "boat", "start": 0, "in": 0, "out": 5, "color": {"temperature": .9}}]
        self.apply(self.chat("Make a lesson with my presenter, a title that says “Hi” and captions"))
        soft = next(c for t in self.p["tracks"] for c in t["clips"] if c.get("lessonBackdrop"))
        self.assertNotIn("temperature", soft["color"]); self.assertEqual(self.clips("boat")[0]["color"], {"temperature": .9})
        mask = self.clips("avatar")[1]["mask"]; spoken = next(c for c in captions.timeline(self.p) if c["origin"] == "transcript")
        self.assertLess(50 + spoken["style"]["width"] / 2, mask["x"] - mask["width"] / 2)
        self.assertEqual(spoken["style"]["background_opacity"], .6)
        self.apply(self.chat("Viewers should see the words Paper boats before the boat appears"))
        first, second = (next(c["style"] for c in captions.timeline(self.p) if c["text"] == text) for text in ("Hi", "Paper boats"))
        self.assertEqual(first["x"], second["x"]); self.assertGreater(first["y"] - second["y"], 20)

    def test_presenter_by_name(self):
        self.apply(self.chat("Have Vero talk us through the boat from the top left"))
        self.assertLess(self.clips("avatar")[1]["position"]["x"], 0); self.assertLess(self.clips("avatar")[1]["position"]["y"], 0)

    def test_corner_stays_on_the_canvas_for_every_shape(self):
        for size in ((576, 576), (480, 832), (832, 480)):
            for canvas in ({"width": 896, "height": 512}, {"width": 512, "height": 896}):
                for corner in lesson_layout.CORNERS:
                    mask = lesson_layout.corner_framing({"w": size[0], "h": size[1]}, canvas, corner)["mask"]
                    for axis, extent in (("x", "width"), ("y", "height")):
                        self.assertGreater(mask[axis] - mask[extent] / 2, 0); self.assertLess(mask[axis] + mask[extent] / 2, 100)


class TitlesAndCaptions(Base):
    def test_titles_with_timing_and_place(self):
        for message, start, end, y in (
                ('Add a title that says "How AI makes video" at the top for the first 1.2 seconds', 0, 1.2, 14),
                ('Put the text "How AI makes video" at the bottom of the screen from 2 to 4.5 seconds', 2, 4.5, 82),
                ("Add a title that says How AI makes video", 0, 3, 14)):
            result = lesson_layout.title_request(message, self.p)
            self.assertEqual((result["text"], result["start"], result["end"], result["style"]["y"]), ("How AI makes video", start, end, y), message)
        for message in ("Make the text bold", "Suggest a title", "Rename the clip to title: x"):
            self.assertIsNone(lesson_layout.title_request(message, self.p), message)

    def test_title_and_captions_in_one_request(self):
        self.apply(self.chat('Add a title that says "Hello" for the first 1.2 seconds, and turn on captions for the narration.'))
        self.assertIn("Hello", [c["text"] for c in captions.timeline(self.p)]); self.assertGreater(len(captions.timeline(self.p)), 2)

    def test_turn_captions_on_and_off(self):
        self.apply(self.chat("Turn on captions for the narration.")); count = len(captions.timeline(self.p)); self.assertGreater(count, 1)
        self.apply(self.chat("Turn off the captions")); self.assertEqual(captions.timeline(self.p), [])
        self.apply(self.chat("Turn on captions")); self.assertEqual(len(captions.timeline(self.p)), count)
        self.assertIn("already on", self.chat("Turn on captions")["reply"])

    def test_captions_and_titles_are_separate(self):
        self.apply(self.chat('Add a title that says "Hello" and turn on captions'))
        self.apply(self.chat("Turn off the captions")); self.assertEqual([c["text"] for c in captions.timeline(self.p)], ["Hello"])
        self.apply(self.chat("Turn on captions"))
        self.apply(self.chat("Give the captions a black background"))
        shown = {c["text"]: c["style"]["background_opacity"] for c in captions.timeline(self.p)}
        self.assertEqual(shown.pop("Hello"), 0); self.assertEqual(set(shown.values()), {.8})

    def test_word_subtitles_can_be_turned_off(self):
        self.p["tracks"][2]["clips"][0]["subtitles"] = True
        self.apply(self.chat("Turn off the captions")); self.assertFalse(self.clips("voice")[0:1] and self.clips("voice")[0]["subtitles"])

    def test_title_timing_follows_a_named_clip(self):
        self.p["tracks"][0]["clips"] = [{"id": "b", "mediaId": "boat", "start": 2, "in": 0, "out": 5}]
        self.assertEqual({k: v for k, v in lesson_layout.title_request("Viewers should see the words Paper boats before the boat appears", self.p).items() if k != "style"},
                         {"text": "Paper boats", "start": 0, "end": 2})
        self.assertEqual(lesson_layout.moment("while the paper boat plays", self.p), (2, 7))
        self.assertIsNone(lesson_layout.title_request("Show the words as they are spoken", self.p))

    def test_fresh_narration_is_transcribed_into_phrases_and_reset_removes_them(self):
        self.p["media"][0].pop("transcript"); self.app.ROOT = "."; before = copy.deepcopy(self.p)
        job = {"id": "job", "status": "queued"}
        for message in ("Turn on captions", "Make a lesson with my presenter, a title that says “Hi” and captions"):
            with patch("editor_jobs.speech_ready", return_value=True), patch("editor_routes.handle", return_value=job) as run:
                result = self.chat(message); self.apply(result)
            self.assertIs(run.call_args[0][3]["captions"], True)
            self.p["media"][0]["transcript"] = {"words": copy.deepcopy(WORDS), "job_id": "job"}
            captions.caption_after_transcription(self.p, "voice", "job")
            self.assertIn("Hi, I'm Vero.", [c["text"] for c in captions.timeline(self.p)])
            magia_chat.handle(self.app, "chat-reset", {"project": "test", "id": result["proposal"]["id"]})
            self.assertEqual(self.p["tracks"], before["tracks"]); self.assertFalse(self.p.get("captionTracks"))
            self.assertNotIn("transcript", self.p["media"][0])

    def test_a_last_word_is_not_left_alone(self):
        words = "Here is one that a computer imagined. It starts as noise.".split()
        self.p["media"][0]["transcript"]["words"] = [{"word": w, "start": i * .3, "end": i * .3 + .25} for i, w in enumerate(words)]
        captions.create(self.p, ["n"])
        self.assertEqual([c["text"] for c in captions.timeline(self.p)], ["Here is one that a computer imagined.", "It starts as noise."])

    def test_phrases_end_with_the_sentence(self):
        captions.create(self.p, ["n"])
        self.assertEqual([c["text"] for c in captions.timeline(self.p)], ["Hi, I'm Vero.", "A computer imagined this scene.", "It starts as noise."])

    def test_model_background_is_visible(self):
        self.answer({"style": {"background": "#000000", "bold": True}})
        self.assertEqual(caption_copy.appearance(self.app, "black background", captions.infer("black background"))["background_opacity"], .8)
        self.assertEqual(caption_copy.appearance(self.app, "no background", captions.infer("no background")).get("background_opacity", 0), 0)


class SmallModel(Base):
    def test_warmer_and_brighter_does_not_drain_the_picture(self):
        wheel = {"x": .1, "y": .1}
        self.answer({"intent": "edit", "reply": "ok", "options": [], "clip_ids": ["a"], "adjustments": {"color": {
            "wheels": {"shadows": wheel, "midtones": wheel, "highlights": wheel}, "exposure": .5, "contrast": .3,
            "saturation": .2, "temperature": .1, "tint": 0, "highlights": .1, "shadows": -.1}}})
        self.apply(self.chat("Make this clip a little warmer and brighter"))
        self.assertEqual(self.clips("avatar")[0]["color"], {"enabled": True, "temperature": .1, "exposure": .5})

    def test_only_the_named_clip_changes(self):
        self.p["tracks"][0]["clips"] = [{"id": "b", "mediaId": "boat", "start": 2, "in": 0, "out": 5}]
        message = "Make the paper boat clip a little warmer and brighter, and leave Vero alone"
        for value in (None, {"intent": "adjustments", "adjustments": {"color": {"wheels": {"shadows": {"x": .05}}, "midtones": {"x": .05}},
                             "temperature": -.2, "saturation": .1, "input": "auto"}, "clip_ids": [], "tasks": []}):
            self.model = None
            if value:
                self.answer(value)
            before = copy.deepcopy(self.p); result = self.chat(message); self.assertNotIn("couldn’t", result["reply"]); self.apply(result)
            color = self.clips("boat")[0]["color"]; self.assertGreater(color["temperature"], 0); self.assertGreater(color["exposure"], 0)
            self.assertEqual(color.get("saturation", 1), 1); self.assertNotIn("color", self.clips("avatar")[0]); self.p = before

    def test_deliberate_color_values_are_kept(self):
        fix = lambda color, message: magia_chat.sensible_color(color, message, __import__("inspector_tools").infer_adjustments(message).get("color") or {})
        self.assertEqual(fix({"saturation": 0}, "make it black and white")["saturation"], 0)
        self.assertEqual(fix({"contrast": .3}, "set contrast to 0.3")["contrast"], .3)
        self.assertEqual(fix({"saturation": .4}, "desaturate it")["saturation"], .4)
        self.assertEqual(fix({"saturation": .2}, "more vivid")["saturation"], 1.2)

    def test_misplaced_keys_and_listed_defaults_are_repaired(self):
        value = magia_chat.repair_decision({"tasks": ["index-screen"], "adjustments": {"zoom": 1.2, "name": "Title", "blur": None,
                                            "delete": False, "clip_ids": ["a"], "tasks": []}}, "zoom in a bit", {})
        self.assertEqual(value, {"tasks": [], "clip_ids": ["a"], "adjustments": {"zoom": 1.2}})
        self.assertIsNone(magia_chat.repair_decision({"adjustments": {"blur": None}}, "remove the blur", {})["adjustments"]["blur"])

    def test_model_can_route_unusual_wording(self):
        self.answer({"intent": "edit", "title": {"text": "How AI makes video", "start": 0, "end": 1.2}})
        self.apply(self.chat("Viewers should see How AI makes video before the boat appears"))
        self.assertEqual(captions.timeline(self.p)[0]["text"], "How AI makes video")
        self.answer({"intent": "edit", "lesson": {"title": "Boats", "corner": "bottom-left"}})
        self.apply(self.chat("Have Vero talk us through the boat"))
        self.assertEqual(len(self.clips("avatar")), 3)

    def test_engine_failure_is_named(self):
        self.answer("", code=-6)
        self.assertIn("engine stopped", self.chat("Make it feel like a dream")["reply"])
        self.model = ValueError("The model endpoint returned HTTP 401. Check its URL, model ID and API key.")
        self.assertIn("HTTP 401", self.chat("Make it feel like a dream")["reply"])


if __name__ == "__main__":
    unittest.main()

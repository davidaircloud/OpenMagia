"""An explainer goes from an idea to a finished edit, one reviewed step at a time."""
import copy
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import avatar_models
import captions
import editor_jobs
import editor_service
import explainer
import lesson_layout
import magia_chat
import production_service as production
import server
import speech_models
import speed_map
from tests import test_production_service

PLAN = {"title": "Why boats float", "format": "16:9", "scenes": [
    {"say": "Why does a heavy steel ship float while a small coin sinks?", "show": "A huge cargo ship glides past a calm harbour.", "layout": "together"},
    {"say": "A ship is mostly air, so it pushes away a lot of water.", "show": "A hollow hull seen from above, water parting.", "layout": "corner"},
    {"say": "That water pushes back with the same weight.", "show": "Underwater view of a hull pressing down.", "layout": "full"},
    {"say": "So shape decides who floats. Try it with foil tonight!", "layout": "presenter"}]}
READY = {"ready": True}


class Explainer(test_production_service.Production):
    def setUp(self):
        super().setUp()
        self.p.update(tracks=[{"id": "V1", "kind": "video", "name": "Video", "clips": []}], captionTracks=[])
        self.app.ROOT = self.root
        explainer._LISTENING.clear()
        for target, name, value in ((speech_models, "state", lambda *_: READY), (avatar_models, "state", lambda: READY), (editor_jobs, "speech_ready", lambda *_: False),
                                    (production, "capabilities", lambda app: {"images": [{"id": "h3-image", "ready": True}], "image_model": "h3-image", "video_ready": True, "music_ready": False})):
            patcher = patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def planned(self, **changes):
        self.apply(explainer.propose(self.app, self.p, {**copy.deepcopy(PLAN), **changes})["proposal"])

    def step(self, expected, **body):
        result = explainer.next_step(self.app, self.p, body)
        self.assertEqual(result["step"], expected, result["reply"])
        return result

    def make(self, result, **fields):
        """Approve a step and let the worker finish it."""
        self.apply(result["proposal"])
        request = self.p["productionRequests"][-1]
        production.dispatch(self.app, "test", {"request_id": request["id"]})
        made = []
        for scene in [s for s in self.p["scenes"] if s["id"] in self.p["productionRequests"][-1]["scene_ids"]]:
            item = next(m for m in self.p["media"] if m.get("scene_id") == scene["id"])
            kind = {"speech": "audio", "image": "image"}.get(scene["generation_type"], "video")
            item.update(kind=kind, status="ready", src="media/x", w=576, h=576, duration=scene["params"].get("frames", 120) / 24, hasAudio=kind != "image", **fields)
            scene.update(status="ready", mediaId=item["id"])
            made.append(item)
        return made

    def finish_all(self):
        words, t = [], 0.
        for word in explainer.script(self.p["productionBoard"]).split():
            words.append({"word": word, "start": t, "end": t + .3})
            t += .55 if word.endswith((".", "?", "!")) else .35
        voice, = self.make(self.step("voice"), transcript={"words": words})
        voice["duration"] = round(t + .2, 2)
        self.make(self.step("portrait"))
        self.make(self.step("clips"))
        avatar, = self.make(self.step("avatar"))
        avatar["duration"] = voice["duration"]
        return voice, avatar, words

    def test_every_step_follows_from_the_plan_to_the_edit(self):
        self.planned()
        self.assertEqual(self.p["canvas"], {"width": 1280, "height": 720})
        voice, avatar, words = self.finish_all()
        speech = next(s for s in self.p["scenes"] if s["generation_type"] == "speech")
        self.assertEqual(speech["prompt"], " ".join(s["say"] for s in PLAN["scenes"]))
        videos = [s for s in self.p["scenes"] if s["generation_type"] == "video"]
        self.assertEqual(len(videos), 3)
        self.assertIn("cargo ship", videos[0]["prompt"])
        self.apply(self.step("edit")["proposal"])
        self.assertEqual(self.step("done")["progress"]["steps"][-1]["state"], "ready")
        # Each picture changes where its sentence starts, and the voice is whole and heard once.
        base = sorted((c for t in self.p["tracks"] for c in t["clips"] if c["mediaId"] in {v["mediaId"] for v in videos} and not c.get("lessonBackdrop")), key=lambda c: c["start"])
        starts = [next(w for w in words if w["word"] == first)["start"] for first in ("A", "That")]
        for clip, start in zip(base[1:], starts):
            self.assertAlmostEqual(clip["start"], start, delta=.3)
        sound = [c for t in self.p["tracks"] for c in t["clips"] if not c.get("muted") and (t["kind"] == "audio" or c["mediaId"] == avatar["id"])]
        self.assertEqual([(c["mediaId"], c["in"], c["out"]) for c in sound], [(voice["id"], 0., voice["duration"])])
        shown = [c for t in self.p["tracks"] for c in t["clips"] if c.get("lessonPresenter")]
        self.assertEqual([(c.get("mask") or {}).get("type") for c in sorted(shown, key=lambda c: c["start"])], ["rounded", "circle", None])
        self.assertTrue(all(abs(c["start"] - c["in"]) < 1e-6 for c in shown), "lips stay with the voice")

    def test_the_voice_is_heard_before_pictures_are_prepared(self):
        self.planned()
        self.make(self.step("voice"))
        self.make(self.step("portrait"))
        with patch.object(editor_jobs, "speech_ready", lambda *_: True), patch("editor_routes._handle") as start:
            for _ in range(2):
                self.assertNotIn("proposal", self.step("waiting"))
            start.assert_called_once()
            explainer._LISTENING = {key: 0 for key in explainer._LISTENING}
            self.make(self.step("clips"))
        self.assertEqual({s["params"]["audio_mode"] for s in self.p["scenes"] if s["generation_type"] == "video"}, {"silent"})

    def test_captions_keep_clear_of_the_presenter(self):
        self.planned()
        self.finish_all()
        self.apply(self.step("edit")["proposal"])
        clips = [c for t in self.p["tracks"] for c in t["clips"] if (c.get("mask") or {}).get("type") == "rounded"]
        spoken = [c for c in captions.timeline(self.p) if c.get("binding")]
        during = [c for c in spoken if (c["start"] + c["end"]) / 2 < clips[0]["start"] + speed_map.duration(clips[0])]
        self.assertTrue(during)
        for cue in during:
            self.assertLess(cue["style"]["x"] + cue["style"]["width"] / 2, clips[0]["mask"]["x"] - clips[0]["mask"]["width"] / 2)
        self.assertEqual(spoken[-1]["style"]["x"], 50.)

    def test_a_new_format_moves_the_captions_and_keeps_their_words(self):
        self.planned()
        self.finish_all()
        self.apply(self.step("edit")["proposal"])
        first = next(c for c in self.p["captionTracks"][-1]["cues"] + self.p["captionTracks"][0]["cues"] if c.get("origin") == "transcript")
        first["text"] = "My own words"
        first["style"]["fill"] = "#ffdd55"
        self.p["canvas"] = {"width": 720, "height": 1280}
        self.apply(self.step("edit", compose_again=True)["proposal"])
        card = next(c for t in self.p["tracks"] for c in t["clips"] if (c.get("mask") or {}).get("type") == "rounded")
        cue = next(c for c in captions.timeline(self.p) if c["id"] == first["id"])
        self.assertEqual((cue["text"], cue["style"]["fill"], cue["style"]["x"], cue["style"]["size"]), ("My own words", "#ffdd55", 50., 4.))
        self.assertLess(cue["style"]["y"], card["mask"]["y"] - card["mask"]["height"] / 2)

    def test_a_caption_moved_by_hand_stays_until_the_layout_changes(self):
        self.planned()
        self.finish_all()
        self.apply(self.step("edit")["proposal"])
        cue = lambda: next(c for t in self.p["captionTracks"] for c in t["cues"] if c.get("origin") == "transcript")
        cue()["style"]["y"] = 40.
        self.apply(self.step("edit", compose_again=True)["proposal"])
        self.assertEqual(cue()["style"]["y"], 40.)
        self.p["canvas"] = {"width": 720, "height": 1280}
        self.apply(self.step("edit", compose_again=True)["proposal"])
        self.assertNotEqual(cue()["style"]["y"], 40.)

    def test_changed_words_ask_for_a_new_voice_and_changed_pictures_for_that_picture_only(self):
        self.planned()
        self.finish_all()
        shot = self.p["productionBoard"]["scenes"][1]
        self.apply(production.prepare(self.app, self.p, {"action": "revise", "shot_ids": [shot["id"]], "fields": {"prompt": "A cutaway hull full of air."}})["proposal"])
        self.assertEqual([row["clip"] for row in self.step("clips")["proposal"]["summary"]][:1], [shot["name"]])
        self.apply(production.prepare(self.app, self.p, {"action": "revise", "shot_ids": [shot["id"]], "fields": {"say": "Ships are mostly air."}})["proposal"])
        self.step("voice")

    def test_another_portrait_gets_a_new_seed_and_a_new_talking_video(self):
        self.planned()
        self.finish_all()
        with patch.object(explainer.uuid, "uuid4", return_value=SimpleNamespace(int=77, hex="a" * 32)):
            result = self.step("portrait", again="portrait")
        self.assertIn("77", str(result["proposal"]["summary"]))
        self.make(result)
        self.step("avatar")

    def test_borrowed_faces_and_voices_need_permission(self):
        self.p["media"].append({"id": "me", "kind": "image", "status": "ready", "src": "media/me.png", "w": 512, "h": 512})
        with self.assertRaisesRegex(ValueError, "confirm that the presenter"):
            self.planned(presenter={"media_id": "me"})
        self.planned(presenter={"media_id": "me", "permission": True})
        self.make(self.step("voice"))
        self.step("clips")

    def test_plans_that_cannot_work_are_refused(self):
        long = " ".join(["word"] * 40)
        for scenes, message in (([PLAN["scenes"][0]], "2–16"), ([{"say": long, "show": "x"}] * 2, "too much"), ([{"say": "Hi"}] * 2, "shows is missing"),
                                ([{"say": "Hi", "layout": "presenter"}] * 2, "at least one scene"), ([{"say": "Hi", "show": "x", "layout": "wide"}] * 2, "layout")):
            with self.assertRaisesRegex(ValueError, message):
                explainer.propose(self.app, self.p, {"title": "T", "scenes": scenes})

    def test_magia_plans_with_the_local_model_and_moves_on(self):
        self.app.formatter_available = lambda: True
        self.app.FORMATTER_BIN = self.app.FORMATTER_MODEL = "x"
        self.app.run_formatter_command = self.app.run_magia_model = lambda *_a, **_k: SimpleNamespace(returncode=0, stdout="Sure! " + json.dumps({**PLAN, "scenes": PLAN["scenes"]}))
        self.app.magia_model_available = lambda: True
        ask = lambda text: magia_chat.handle(self.app, "chat", {"project": self.p["slug"], "message": text, "workspace": "storyboard"})
        result = ask("Make a vertical 30 second explainer about why boats float, with an avatar presenter")
        self.apply(result["proposal"])
        self.assertEqual(self.p["canvas"], {"width": 720, "height": 1280})
        self.assertEqual(self.p["productionBoard"]["lesson"]["title"], "Why boats float")
        self.assertEqual(ask("Next step")["step"], "voice")

    def test_without_a_model_the_users_own_script_is_used(self):
        self.app.formatter_available = self.app.magia_model_available = lambda: False
        self.assertIn("your own", explainer.chat(self.app, self.p, "Create an explainer about tides with a presenter", {})["reply"])
        result = explainer.chat(self.app, self.p, "Make an explainer with a presenter, script: The sea rises twice a day. The moon pulls the water towards it. "
                                "Earth turns below that bulge of water every day. So the beach you see is never the same.", {})
        self.apply(result["proposal"])
        self.assertTrue(explainer.script(self.p["productionBoard"]).startswith("The sea rises twice a day."))

    def test_other_requests_are_left_alone(self):
        for message in ("Make it warmer", "How do I make an explainer with an avatar?", "Plan a 20 second film about a forest", "Next step", "Add a presenter"):
            self.assertIsNone(explainer.chat(self.app, self.p, message, {}), message)


class Timing(unittest.TestCase):
    def sections(self, *says):
        return [{"say": say, "seconds": None} for say in says]

    def test_misheard_first_words_still_find_their_place(self):
        words = [{"word": w, "start": i * .5, "end": i * .5 + .4} for i, w in enumerate("Hello there friend Shops float on water".split())]
        times = lesson_layout.section_times(self.sections("Hello there friend", "Ships float on water"), 0, 4, words)
        self.assertAlmostEqual(times[0][1], 1.4, delta=.15)

    def test_time_is_shared_without_word_times(self):
        self.assertEqual(lesson_layout.section_times(self.sections("one two three", "four"), 0, 8), [(0, 6), (6, 8)])

    def test_short_material_is_slowed_and_then_repeats(self):
        reel = lesson_layout._Reel({"kind": "video"}, {"in": 0., "out": 4.}, "s", 4., 10.)
        pieces = [fields for _, fields in reel.take(10.)]
        self.assertAlmostEqual(sum(speed_map.duration(p) for p in pieces), 10., places=2)
        self.assertEqual(pieces[0]["speed"]["start"], .6)


def load_tests(loader, _tests, _pattern):
    suite = unittest.TestSuite(Explainer(name) for name in loader.getTestCaseNames(Explainer) if name in Explainer.__dict__)
    suite.addTests(loader.loadTestsFromTestCase(Timing))
    return suite


if __name__ == "__main__":
    unittest.main()

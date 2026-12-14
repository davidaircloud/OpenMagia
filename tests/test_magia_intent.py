import unittest
from types import SimpleNamespace
from unittest.mock import patch

import magia_chat
import magia_intent


class CapabilityQuestions(unittest.TestCase):
    def test_questions_about_what_magia_can_do(self):
        for message, topic in {
            "can you use Huashu motion?": "motion",
            "Can you use huashu": "motion",
            "Is it possible to use Huashu Motion?": "motion",
            "Do you support motion graphics?": "motion",
            "Can you make music?": "music",
            "what can you do with music?": "music",
            "Can you add captions?": "captions",
            "do you support storyboards?": "storyboard",
        }.items():
            self.assertEqual(magia_intent.capability_question(message), topic, message)

    def test_requests_are_not_questions(self):
        for message in ("Can we create an audio for the clips", "could you make a motion film about recycling?",
                        "Can you add captions to scene 2?", "Make the clips brighter",
                        "Make an 8-second motion film about this project.", "Create music for the clips."):
            self.assertIsNone(magia_intent.capability_question(message), message)


class MusicRequests(unittest.TestCase):
    def test_new_music_or_audio_is_a_music_request(self):
        for message in ("Can we create an audio for the clips", "add a soundtrack", "Create music for the clips",
                        "Suggest music for this", "we need a background track", "compose a song for the video"):
            self.assertEqual(magia_intent.music_request(message), "music", message)

    def test_sound_edits_and_lyrics_are_not(self):
        for message in ("lower the audio", "make the music quieter", "clearer dialogue", "fade the audio out",
                        "use song lyrics as captions", "Make the clips brighter", "make a motion film"):
            self.assertIsNone(magia_intent.music_request(message), message)

    def test_sound_effects_are_answered_honestly(self):
        self.assertEqual(magia_intent.music_request("add sound effects"), "effects")


class Routing(unittest.TestCase):
    def setUp(self):
        self.app = SimpleNamespace(motion_engine_state=lambda: {"ready": True})

    def test_huashu_question_gets_words_and_no_proposal(self):
        reply = magia_intent.chat(self.app, {}, "can you use Huashu motion?", {}, [])
        self.assertNotIn("proposal", reply)
        self.assertIn("Huashu Motion", reply["reply"])
        self.assertEqual(reply["suggestions"][0]["label"], "Make a motion film")

    def test_motion_question_when_not_installed_says_so(self):
        self.app.motion_engine_state = lambda: {"ready": False}
        self.assertIn("isn't installed", magia_intent.chat(self.app, {}, "Can you use Huashu Motion?", {}, [])["reply"])

    def test_audio_request_opens_the_music_draft(self):
        with patch("generation_context.music_suggestion", return_value={"reply": "draft", "music_brief": {}}) as draft:
            reply = magia_intent.chat(self.app, {"media": []}, "Can we create an audio for the clips", {}, [{"kind": "video"}])
        draft.assert_called_once()
        self.assertIn("music_brief", reply)

    def test_edits_fall_through_to_the_other_routes(self):
        self.assertIsNone(magia_intent.chat(self.app, {}, "Make the clips brighter", {}, []))
        self.assertIsNone(magia_intent.chat(self.app, {}, "lower the audio", {}, []))
        self.assertIsNone(magia_intent.chat(self.app, {}, "make a motion film about bees", {}, []))


class ModelReplies(unittest.TestCase):
    def test_javascript_style_objects_from_small_models_are_read(self):
        text = '> prompt {intent:"help"|"clarify"}\n{intent:"clarify",reply:"Sure! One track for all clips?",options:[]}\n'
        self.assertEqual(magia_chat.parse_decision(text)["reply"], "Sure! One track for all clips?")


if __name__ == "__main__":
    unittest.main()

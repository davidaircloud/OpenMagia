"""A storyboard shot can start from the shot before it, or from a chosen picture."""
import unittest

import production_service as production
from tests import test_production_service


class StoryboardContinuity(test_production_service.Production):
    def prepare(self, body):
        return production.prepare(self.app, self.p, body)["proposal"]

    def produce(self):
        self.apply(self.prepare({"action": "approve", "text_only": True}))
        self.apply(self.prepare({"action": "produce"}))
        production.dispatch(self.app, "test", {"request_id": self.p["productionRequests"][-1]["id"]})
        return [s for s in self.p["scenes"] if s.get("generation_type") == "video"]

    def test_continuation_waits_for_the_shot_before_it(self):
        self.plan()
        self.p["productionBoard"]["scenes"][1]["continue_previous"] = True
        first, second = self.produce()[:2]
        previous = next(m for m in self.p["media"] if m.get("scene_id") == first["id"])
        self.assertEqual((second["source_media_id"], second["source_frame"], second["depends_on_scene_id"], second["continuity_mode"]),
                         (previous["id"], "last", first["id"], "frame"))
        self.assertFalse(second["chain"])
        self.assertIn("Advance the new action", second["prompt"])

    def test_a_deliberate_cut_has_no_source(self):
        self.plan()
        self.assertIsNone(self.produce()[1]["source_media_id"])

    def test_a_chosen_source_is_kept(self):
        self.plan()
        self.p["media"].append({"id": "anchor", "kind": "video", "status": "ready", "src": "media/source.mp4"})
        shot = self.p["productionBoard"]["scenes"][0]
        self.apply(self.prepare({"action": "revise", "shot_ids": [shot["id"]],
                                 "fields": {"source_media_id": "anchor", "source_frame": "last"}}))
        video = self.produce()[0]
        self.assertEqual((video["source_media_id"], video["source_frame"]), ("anchor", "last"))

    def test_unclear_continuity_is_refused(self):
        self.plan()
        shots = self.p["productionBoard"]["scenes"]
        for shot, fields, message in ((0, {"continue_previous": True}, "first storyboard"),
                                      (1, {"source_media_id": "missing"}, "ready image or video"),
                                      (1, {"continue_previous": "yes"}, "true or false")):
            with self.assertRaisesRegex(ValueError, message):
                self.prepare({"action": "revise", "shot_ids": [shots[shot]["id"]], "fields": fields})

    def test_approvals_saved_with_empty_settings_stay_valid(self):
        self.plan()
        shot = self.p["productionBoard"]["scenes"][1]
        shot["continue_previous"] = False
        saved = {**production.content(shot), "continue_previous": False, "source_media_id": None, "source_frame": None}
        for value in (saved, {k: v for k, v in saved.items() if k != "video_style"}):
            shot["approved_hash"] = production.digest(value)
            self.assertTrue(production.approved(shot))
        shot["prompt"] += " Changed."
        self.assertFalse(production.approved(shot))

    def test_changing_the_source_asks_for_approval_again(self):
        self.plan()
        self.produce()
        shot = self.p["productionBoard"]["scenes"][1]
        self.assertTrue(production.approved(shot))
        shot["continue_previous"] = True
        self.assertFalse(production.approved(shot))


def load_tests(loader, _tests, _pattern):
    return unittest.TestSuite(StoryboardContinuity(name) for name in loader.getTestCaseNames(StoryboardContinuity) if name in StoryboardContinuity.__dict__)


if __name__ == "__main__":
    unittest.main()

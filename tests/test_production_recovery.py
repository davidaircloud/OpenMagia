"""Repeating a storyboard step that is already in place is a calm success."""
import copy
import unittest

import editor_service
import production_service
from tests import test_production_service


class Recovery(test_production_service.Production):
    def prepare(self, body):
        return production_service.prepare(self.app, self.p, body)["proposal"]

    def test_matching_settings_change_and_generate_nothing(self):
        self.plan()
        before, revision = copy.deepcopy(self.p), editor_service.revision(self.p)
        proposal = self.prepare({"action": "configure", "video_style": self.p["productionBoard"]["video_style"]})
        self.assertTrue(proposal["noop"])
        for _ in range(2):
            result = self.apply(proposal)
            self.assertTrue(result["noop"])
            self.assertEqual(result["revision"], revision)
        self.assertEqual(self.p, before)
        self.assertEqual(self.queue, [])

    def test_missing_style_says_what_is_needed(self):
        self.plan()
        with self.assertRaisesRegex(ValueError, "Choose a final video style or a video engine"):
            self.prepare({"action": "configure", "fields": {"prompt": "replacement brief"}})

    def test_long_storyboard_history_does_not_block_production(self):
        self.plan()
        self.p["magiaChatEdits"] = [{"id": "old-" + str(i), "status": "active", "workspace": "storyboard",
                                     "label": "Earlier plan", "changes": []} for i in range(100)]
        self.apply(self.prepare({"action": "approve", "text_only": True}))
        self.apply(self.prepare({"action": "produce"}))
        self.assertEqual(len(self.p["productionRequests"]), 1)
        self.assertEqual(len(self.p["magiaChatEdits"]), 102)


def load_tests(loader, _tests, _pattern):
    return unittest.TestSuite(Recovery(name) for name in loader.getTestCaseNames(Recovery) if name in Recovery.__dict__)


if __name__ == "__main__":
    unittest.main()

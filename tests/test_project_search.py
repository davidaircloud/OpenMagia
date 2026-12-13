"""Milestone 5 — project-scoped search (read-only navigation hints)."""
import unittest

import server

PROJ = {
    "media": [
        {"id": "m1", "name": "Sunrise beach", "kind": "video"},
        {"id": "m2", "name": "Interview take 2", "kind": "video"},
        {"id": "m3", "name": "sunset timelapse", "kind": "image"},
    ],
    "subtitles": {"cues": [
        {"id": "s1", "start": 0.0, "end": 2.0, "text": "The beach at dawn"},
        {"id": "s2", "start": 2.0, "end": 4.0, "text": "Interview about the plan"},
    ]},
    "tracks": [
        {"id": "V1", "name": "Video 1", "clips": [
            {"id": "c1", "mediaId": "m1", "start": 0},
            {"id": "c2", "mediaId": "m2", "start": 4},
        ]},
        {"id": "A1", "name": "Voice", "clips": [{"id": "c3", "mediaId": "m3", "start": 2}]},
    ],
}


class SearchTests(unittest.TestCase):
    def test_empty_query_returns_empty_sections(self):
        result = server.search_project(PROJ, "  ")
        self.assertEqual(result["media"], [])
        self.assertEqual(result["cues"], [])
        self.assertEqual(result["clips"], [])

    def test_case_insensitive_media_and_cue_hits(self):
        result = server.search_project(PROJ, "SUN")
        self.assertEqual([m["id"] for m in result["media"]], ["m1", "m3"])
        result = server.search_project(PROJ, "dawn")
        self.assertEqual(len(result["cues"]), 1)
        self.assertEqual(result["cues"][0]["start"], 0.0)

    def test_clip_hits_use_media_and_track_names(self):
        result = server.search_project(PROJ, "interview")
        self.assertEqual([c["clipId"] for c in result["clips"]], ["c2"])
        self.assertEqual(result["clips"][0]["trackName"], "Video 1")
        result = server.search_project(PROJ, "voice")
        self.assertEqual([c["clipId"] for c in result["clips"]], ["c3"])

    def test_results_are_capped_and_missing_fields_tolerated(self):
        proj = {"media": [{"id": f"m{i}", "name": "hit", "kind": "video"} for i in range(60)],
                "tracks": [{"name": None, "clips": [{"id": "x", "mediaId": "missing"}]}],
                "subtitles": {}}
        result = server.search_project(proj, "hit", limit=10)
        self.assertEqual(len(result["media"]), 10)
        # a clip whose media vanished still matches on track name only
        for hit in result["clips"]:
            self.assertEqual(hit["mediaName"], "")


if __name__ == "__main__":
    unittest.main()
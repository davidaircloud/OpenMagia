"""Milestone 5 — FTS5 ranked search, fusion and retrieval measurement.

Roadmap acceptance: "Measure top-five retrieval on a small labeled
collection" and "Fuse ranked text ... results". Visual search remains an
explicitly declared, empty channel (no ffmpeg/model here) — the fusion path
accepts visual hits so wiring one in later cannot reorder text semantics.
"""
import unittest

import project_search
import server

# A small labeled collection: each query has one expected document, and the
# decoys are designed to compete (shared generic words, near-duplicate text).
LABELED = {
    "media": [
        {"id": "m1", "name": "Drone over alpine ridge", "kind": "video",
         "description": "slow pan across snowy peaks at sunrise"},
        {"id": "m2", "name": "Kitchen interview", "kind": "video"},
        {"id": "m3", "name": "Harbor timelapse", "kind": "video"},
        {"id": "m4", "name": "Ridge runner closeup", "kind": "video"},
    ],
    "subtitles": {"cues": [
        {"id": "s1", "start": 0.0, "end": 2.0, "text": "The espresso machine hissed"},
        {"id": "s2", "start": 2.0, "end": 4.5, "text": "we reached the ridge before dawn"},
        {"id": "s3", "start": 4.5, "end": 7.0, "text": "the harbor lights flickered on"},
        {"id": "s4", "start": 7.0, "end": 9.0, "text": "nobody spoke about the invoice"},
        {"id": "s5", "start": 9.0, "end": 11.0, "text": "a drone shot of the valley"},
    ]},
    "tracks": [{"id": "V1", "name": "Main", "clips": [
        {"id": "c1", "mediaId": "m1", "start": 0},
        {"id": "c2", "mediaId": "m2", "start": 5},
        {"id": "c3", "mediaId": "m3", "start": 10},
    ]}],
}

# query -> expected (sourceType, refId) present in the top five
QUERIES = {
    "espresso": ("cue", "s1"),
    "invoice": ("cue", "s4"),
    "harbor": ("cue", "s3"),
    "snowy peaks": ("transcript", "desc:m1"),
    "dawn ridge": ("cue", "s2"),
}


class FtsSearchTests(unittest.TestCase):
    def setUp(self):
        if not project_search.fts5_available():
            self.skipTest("sqlite3 without FTS5 in this environment")

    def test_ranked_results_carry_score_and_match_type(self):
        results = project_search.search_ranked(LABELED, "espresso")
        self.assertTrue(results)
        top = results[0]
        self.assertEqual((top["sourceType"], top["refId"]), ("cue", "s1"))
        self.assertGreater(top["score"], 0)
        self.assertIn("score", top)
        self.assertIn("matchType", top)

    def test_prefix_and_diacritic_insensitive_matching(self):
        proj = {"media": [{"id": "m", "name": "caféunción", "kind": "video"}],
                "subtitles": {"cues": [{"id": "s", "start": 0, "end": 1,
                                        "text": "mañana lloverá"}]}}
        # prefix query hits "mañana"; diacritics-insensitive by tokenizer
        hits = project_search.search_ranked(proj, "mañan")
        self.assertTrue(any(r["sourceType"] == "cue" for r in hits))
        hits = project_search.search_ranked(proj, "caf")
        self.assertTrue(any(r["refId"] == "m" for r in hits))

    def test_fusion_interleaves_sources_and_caps(self):
        results = project_search.search_ranked(LABELED, "harbor")
        # "harbor" occurs in a cue, a media name and a placed clip: the fused
        # ranking must interleave the three source types into one capped list
        self.assertLessEqual(len(results), 25)
        types = {r["sourceType"] for r in results}
        self.assertEqual(types, {"cue", "media", "clip"})

    def test_visual_hits_fuse_without_breaking_text_order(self):
        text_results = project_search.search_ranked(LABELED, "harbor")
        visual = {"sourceType": "visual", "refId": "frame:3", "text": "harbor sign",
                  "relevance": 0.5}
        fused = project_search.search_ranked(LABELED, "harbor", visual_hits=[visual])
        self.assertIn("visual", [r["sourceType"] for r in fused])
        text_ids = [r["refId"] for r in fused if r["sourceType"] != "visual"]
        self.assertEqual(text_ids, [r["refId"] for r in text_results])

    def test_empty_query_and_garbage_tokens(self):
        self.assertEqual(project_search.search_ranked(LABELED, "  "), [])
        self.assertEqual(project_search.search_ranked(LABELED, '""%%'), [])

    def test_index_is_current_per_query_no_stale_entries(self):
        proj = {"media": [], "subtitles": {"cues": []}, "tracks": []}
        self.assertEqual(project_search.search_ranked(proj, "harbor"), [])
        proj["subtitles"]["cues"] = [{"id": "s9", "start": 0, "end": 1,
                                      "text": "harbor lights"}]
        hits = project_search.search_ranked(proj, "harbor")
        self.assertEqual([(r["sourceType"], r["refId"]) for r in hits], [("cue", "s9")])


class RetrievalMeasurementTests(unittest.TestCase):
    """Roadmap: measure top-five retrieval on a small labeled collection."""

    def test_top5_retrieval_on_labeled_collection(self):
        if not project_search.fts5_available():
            self.skipTest("sqlite3 without FTS5 in this environment")
        found, total = 0, 0
        misses = []
        for query, expected in QUERIES.items():
            total += 1
            results = project_search.search_ranked(LABELED, query, limit=5)
            top5 = [(r["sourceType"], r["refId"]) for r in results[:5]]
            if expected in top5:
                found += 1
            else:
                misses.append((query, expected, top5))
        # Every labeled query must retrieve its document in the top five.
        self.assertEqual(misses, [], f"top-5 retrieval misses: {misses}")
        self.assertEqual(found, total)

    def test_server_search_exposes_ranked_channel(self):
        result = server.search_project(LABELED, "espresso")
        # legacy navigation sections still present and unchanged in shape
        self.assertEqual(len(result["cues"]), 1)
        # new fused ranked channel
        self.assertEqual(result["backend"], "fts5" if project_search.fts5_available() else "substring")
        self.assertFalse(result["visualSupported"])
        self.assertEqual(result["visual"], [])
        if result["results"]:
            top = result["results"][0]
            self.assertIn("score", top)
            self.assertIn("matchType", top)


if __name__ == "__main__":
    unittest.main()

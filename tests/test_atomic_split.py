"""Milestone 6 — atomic clip split (validated, undo-backed, idempotent-by-guard).

Also covers the keyframe/layer split mirrors in nle and the subtitle-aware
undo snapshots in server.push_timeline_undo / undo_timeline.
"""
import copy
import json
import math
import unittest

import nle
import server


def make_proj():
    clip = {"id": "c1", "mediaId": "m1", "start": 0.0, "in": 0.0, "out": 10.0,
            "zoom": 1.0, "volume": 1.0,
            "transition": {"type": "cut", "dur": 0.0}}
    return {"slug": "split-test", "media": [{"id": "m1", "name": "a", "kind": "video"}],
            "tracks": [{"id": "V1", "name": "Video 1", "clips": [clip]}]}


class SplitClipAtTests(unittest.TestCase):
    def setUp(self):
        server.undo_stacks.clear()

    def test_plain_split_creates_two_clips(self):
        proj = make_proj()
        result, err = server.split_clip_at(proj, "c1", 4.0)
        self.assertIsNone(err)
        left, right = result["left"], result["right"]
        self.assertEqual(left["out"], 4.0)
        self.assertEqual((right["start"], right["in"], right["out"]), (4.0, 4.0, 10.0))
        self.assertNotEqual(left["id"], right["id"])
        self.assertEqual(len(proj["tracks"][0]["clips"]), 2)
        # right keeps the outgoing transition metadata
        self.assertEqual(right["transition"], {"type": "cut", "dur": 0.0})

    def test_split_is_undo_backed_once(self):
        proj = make_proj()
        server.split_clip_at(proj, "c1", 5.0)
        right_id = proj["tracks"][0]["clips"][-1]["id"]
        server.split_clip_at(proj, right_id, 7.0)
        stack = server.undo_stacks["split-test"]
        self.assertEqual(len(stack), 2)
        server.undo_timeline(proj)
        self.assertEqual(len(proj["tracks"][0]["clips"]), 2)  # undoes the second split
        server.undo_timeline(proj)
        self.assertEqual(len(proj["tracks"][0]["clips"]), 1)  # undoes the first
        self.assertFalse(server.undo_timeline(proj))

    def test_edge_splits_are_rejected_and_do_not_push_undo(self):
        proj = make_proj()
        for at in (0.0, 0.01, 9.99, 10.0, 12.0, "abc", None, float("nan")):
            result, err = server.split_clip_at(proj, "c1", at)
            self.assertIsNone(result)
            self.assertIsNotNone(err)
        self.assertNotIn("split-test", server.undo_stacks)

    def test_repeated_split_at_same_instant_is_rejected(self):
        proj = make_proj()
        server.split_clip_at(proj, "c1", 4.0)
        result, err = server.split_clip_at(proj, "c1", 4.0)  # now the right edge of left
        self.assertIsNone(result)
        self.assertIn("inside", err)

    def test_split_with_rates_uses_source_mapping(self):
        proj = make_proj()
        clip = proj["tracks"][0]["clips"][0]
        clip["rates"] = [{"at": 0.0, "rate": 2.0}, {"at": 10.0, "rate": 1.0}]
        result, err = server.split_clip_at(proj, "c1", 2.0)
        self.assertIsNone(err)
        left, right = result["left"], result["right"]
        # the curve ramps continuously 2 -> 1 across the clip; two timeline
        # seconds consumed the integral, not a step function
        self.assertAlmostEqual(left["out"], 3.8, places=6)
        self.assertAlmostEqual(right["in"], 3.8, places=6)
        # each half got its own anchored curve (right half anchors the cut rate;
        # the left half keeps the earlier points, like rebase_rates)
        self.assertAlmostEqual(right["rates"][0]["rate"], 1.8, places=6)
        self.assertEqual(left["rates"], [{"at": 0.0, "rate": 2.0}])

    def test_split_rejects_unknown_clip(self):
        proj = make_proj()
        result, err = server.split_clip_at(proj, "missing", 1.0)
        self.assertIsNone(result)
        self.assertEqual(err, "no such clip")


class SplitKeyframeTests(unittest.TestCase):
    CLIP = {"zoom": 2.0, "keyframes": {"points": [
        {"id": "a", "at": 0.0, "zoom": 2.0, "x": 0.4, "y": 0.5},
        {"id": "b", "at": 1.0, "zoom": 4.0, "x": 0.6, "y": 0.5},
    ]}}

    def test_split_produces_boundary_keyframes(self):
        left, right = nle.split_transform_keyframes(self.CLIP, 0.5)
        self.assertEqual(len(left["points"]), 2)
        self.assertEqual(left["points"][0]["id"], "a")
        self.assertEqual(left["points"][1]["at"], 1.0)
        self.assertEqual(right["points"][0]["at"], 0.0)
        self.assertEqual(right["points"][1]["id"], "b-right-" + right["points"][1]["id"].split("-right-")[1])
        # boundary sampled at the midpoint; a stored points array keeps its
        # own (already-normalized) zoom values, exactly like the client
        b = left["points"][1]
        self.assertAlmostEqual(b["zoom"], 3.0, places=6)
        self.assertAlmostEqual(b["x"], 0.5, places=6)

    def test_no_keyframes_returns_none_pair(self):
        left, right = nle.split_transform_keyframes({"zoom": 1.0}, 0.5)
        self.assertIsNone(left)
        self.assertIsNone(right)

    def test_transform_layers_split_independently(self):
        clip = {"zoom": 1.0, "keyframes": None,
                "transformLayers": [{"kind": "text", "keyframes": copy.deepcopy(self.CLIP["keyframes"])}]}
        left, right = nle.split_transform_layers(clip, 0.5)
        self.assertEqual(len(left), 1)
        self.assertEqual(left[0]["kind"], "text")
        self.assertEqual(len(left[0]["keyframes"]["points"]), 2)
        self.assertEqual(len(right[0]["keyframes"]["points"]), 2)
        self.assertEqual(right[0]["keyframes"]["points"][0]["at"], 0.0)


class UndoSnapshotTests(unittest.TestCase):
    def setUp(self):
        server.undo_stacks.clear()

    def test_subtitles_are_part_of_undo_snapshots(self):
        proj = make_proj()
        proj["subtitles"] = {"cues": [{"id": "s1", "start": 0.0, "end": 1.0, "text": "hi"}]}
        server.push_timeline_undo(proj)
        proj["subtitles"]["cues"].append({"id": "s2", "start": 1.0, "end": 2.0, "text": "there"})
        proj["tracks"] = []
        server.undo_timeline(proj)
        self.assertEqual(len(proj["subtitles"]["cues"]), 1)
        self.assertEqual(proj["tracks"][0]["clips"][0]["id"], "c1")

    def test_snapshot_without_subtitles_leaves_current_alone(self):
        proj = make_proj()
        server.undo_stacks.setdefault("split-test", []).append(
            json.loads(json.dumps({"tracks": copy.deepcopy(proj["tracks"]), "timelineMagia": None})))
        proj["subtitles"] = {"cues": []}
        server.undo_timeline(proj)
        self.assertEqual(proj["subtitles"], {"cues": []})


if __name__ == "__main__":
    unittest.main()
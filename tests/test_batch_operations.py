"""Milestone 6 — validated operation registry and atomic batches.

Covers the registry's validators (splitClip/trimClip/insertRange/setGrade/
setTransition), all-or-nothing validation with readable diff previews, the
single-undo-step contract, the revision guard and requestId idempotent
replay in server.batch_edit (the /api/batch handler body).
"""
import copy
import json
import unittest
from unittest import mock

import operations
import server


def project():
    return {
        "slug": "t-batch", "media": [
            {"id": "m1", "name": "clip a", "kind": "video", "src": "a.mp4"},
            {"id": "m2", "name": "clip b", "kind": "video", "src": "b.mp4"}],
        "tracks": [
            {"id": "V1", "name": "Video 1", "clips": [
                {"id": "c1", "mediaId": "m1", "start": 0.0, "in": 0.0, "out": 6.0,
                 "zoom": 1.0, "volume": 1.0, "muted": False,
                 "transition": {"type": "cut", "dur": 0.0}}]},
            {"id": "A1", "name": "Voice", "clips": []}],
        "subtitles": {"cues": []},
    }


class RegistryValidationTests(unittest.TestCase):
    def test_every_roadmap_operation_is_registered(self):
        for name in ("splitClip", "trimClip", "insertRange", "setGrade", "setTransition"):
            self.assertIn(name, operations.OPERATIONS)

    def test_unknown_operations_are_rejected_without_changes(self):
        proj = project()
        before = json.dumps(proj, sort_keys=True)
        errors, diff = operations.validate_batch(proj, [{"op": "launchMissiles"}])
        self.assertEqual(len(errors), 1)
        self.assertEqual(diff, [])
        self.assertEqual(json.dumps(proj, sort_keys=True), before)

    def test_late_invalid_operation_blocks_the_whole_batch(self):
        proj = project()
        ops = [{"op": "trimClip", "clipId": "c1", "in": 1.0, "out": 4.0},
               {"op": "trimClip", "clipId": "missing", "in": 0, "out": 1}]
        errors, diff = operations.validate_batch(proj, ops)
        self.assertEqual([e["index"] for e in errors], [1])
        # nothing was applied even though the first operation was valid
        self.assertEqual(proj["tracks"][0]["clips"][0]["in"], 0.0)

    def test_trim_validators(self):
        proj = project()
        for bad in ({"op": "trimClip", "clipId": "c1", "in": 5.0, "out": 2.0},
                    {"op": "trimClip", "clipId": "c1", "in": -1, "out": 2},
                    {"op": "trimClip", "clipId": "c1", "in": 0, "out": "x"}):
            errors, _ = operations.validate_batch(proj, [bad])
            self.assertTrue(errors, bad)

    def test_insert_range_validators(self):
        proj = project()
        errors, _ = operations.validate_batch(
            proj, [{"op": "insertRange", "trackId": "nope", "mediaId": "m2",
                    "start": 1, "in": 0, "out": 2}])
        self.assertTrue(errors)
        errors, note = operations.validate_batch(
            proj, [{"op": "insertRange", "trackId": "V1", "mediaId": "m2",
                    "start": 6, "in": 0.5, "out": 3.5}])
        self.assertEqual(errors, [])
        self.assertIn("insertRange", note[0])

    def test_insert_range_rejects_overlap_with_existing_clip(self):
        # Round-3 audit improvement: placement is validated in the registry.
        proj = project()  # c1 occupies [0, 6) on V1
        errors, _ = operations.validate_batch(
            proj, [{"op": "insertRange", "trackId": "V1", "mediaId": "m2",
                    "start": 3, "in": 0, "out": 2}])
        self.assertTrue(errors)
        self.assertIn("overlaps", errors[0]["error"])
        # adjacent placement is still allowed, and so is another track
        errors, _ = operations.validate_batch(
            proj, [{"op": "insertRange", "trackId": "V1", "mediaId": "m2",
                    "start": 6, "in": 0, "out": 2},
                   {"op": "insertRange", "trackId": "A1", "mediaId": "m1",
                    "start": 0, "in": 0, "out": 6}])
        self.assertEqual(errors, [])

    def test_batch_insert_ranges_cannot_overlap_each_other(self):
        # Validation runs on the simulated copy, so a second insertRange
        # landing on the first one is caught within the same batch.
        proj = project()
        errors, _ = operations.validate_batch(
            proj, [{"op": "insertRange", "trackId": "A1", "mediaId": "m2",
                    "start": 0, "in": 0, "out": 4},
                   {"op": "insertRange", "trackId": "A1", "mediaId": "m1",
                    "start": 2, "in": 0, "out": 2}])
        self.assertTrue(errors)
        self.assertIn("overlaps", errors[0]["error"])

    def test_set_grade_and_transition_validators(self):
        proj = project()
        errors, _ = operations.validate_batch(
            proj, [{"op": "setTransition", "clipId": "c1",
                    "transition": {"type": "explode", "dur": 1}}])
        self.assertTrue(errors)
        errors, _ = operations.validate_batch(
            proj, [{"op": "setGrade", "clipId": "c1", "color": "red"}])
        self.assertTrue(errors)
        errors, _ = operations.validate_batch(
            proj, [{"op": "setTransition", "clipId": "c1",
                    "transition": {"type": "fade", "dur": 0.5}}])
        self.assertEqual(errors, [])

    def test_split_clip_validator_mirrors_the_endpoint(self):
        proj = project()
        errors, _ = operations.validate_batch(
            proj, [{"op": "splitClip", "clipId": "c1", "at": 0.0}])
        self.assertTrue(errors)   # edge split rejected, same as /split
        errors, _ = operations.validate_batch(
            proj, [{"op": "splitClip", "clipId": "c1", "at": 3.0}])
        self.assertEqual(errors, [])


class ApplyBatchTests(unittest.TestCase):
    def test_batch_applies_as_one_undo_step_with_diff(self):
        proj = project()
        pushed = []
        ops = [{"op": "trimClip", "clipId": "c1", "in": 1.0, "out": 5.0},
               {"op": "setTransition", "clipId": "c1",
                "transition": {"type": "fade", "dur": 0.7}}]
        result, diff, err = operations.apply_batch(
            proj, ops, push_undo=lambda p: pushed.append(1))
        self.assertIsNone(err)
        self.assertTrue(result["ok"])
        self.assertEqual(len(pushed), 1, "exactly one undo snapshot per batch")
        clip = proj["tracks"][0]["clips"][0]
        self.assertEqual((clip["in"], clip["out"]), (1.0, 5.0))
        self.assertEqual(clip["transition"]["dur"], 0.7)
        self.assertEqual(len(diff), 2)

    def test_batch_split_matches_single_endpoint_math(self):
        plain, batched = project(), project()
        cut = 2.5
        single, err = operations.split_clip(plain, "c1", cut)
        self.assertIsNone(err)
        result, _diff, err = operations.apply_batch(
            batched, [{"op": "splitClip", "clipId": "c1", "at": cut}])
        self.assertIsNone(err)
        left_b = batched["tracks"][0]["clips"][0]
        right_b = [c for t in batched["tracks"] for c in t["clips"]
                   if c["id"] == result["operations"][0]["right"]][0]
        self.assertAlmostEqual(left_b["out"], single["left"]["out"], places=6)
        self.assertAlmostEqual(right_b["start"], single["right"]["start"], places=6)
        self.assertAlmostEqual(right_b["in"], single["right"]["in"], places=6)

    def test_failed_validation_never_pushes_undo(self):
        proj = project()
        pushed = []
        result, diff, err = operations.apply_batch(
            proj, [{"op": "trimClip", "clipId": "c1", "in": 9, "out": 2}],
            push_undo=lambda p: pushed.append(1))
        self.assertIsNone(result)
        self.assertEqual(pushed, [])
        self.assertTrue(err)


class BatchEndpointTests(unittest.TestCase):
    def setUp(self):
        server._batch_results.clear()
        self.proj = project()
        patcher = mock.patch.object(server, "save_project", lambda p: None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_preview_returns_diff_without_mutating(self):
        ops = [{"op": "trimClip", "clipId": "c1", "in": 1.0, "out": 4.0}]
        payload, code = server.batch_edit(self.proj, {"operations": ops})
        self.assertEqual(code, 200)
        self.assertTrue(payload["preview"])
        self.assertEqual(len(payload["diff"]), 1)
        self.assertEqual(self.proj["tracks"][0]["clips"][0]["in"], 0.0)

    def test_apply_then_duplicate_request_id_replays(self):
        ops = [{"op": "trimClip", "clipId": "c1", "in": 1.0, "out": 4.0}]
        payload, code = server.batch_edit(
            self.proj, {"operations": ops, "apply": True, "requestId": "req-1"})
        self.assertEqual((code, payload["replayed"]), (200, False))
        applied_in = self.proj["tracks"][0]["clips"][0]["in"]
        payload2, code2 = server.batch_edit(
            self.proj, {"operations": ops, "apply": True, "requestId": "req-1"})
        self.assertEqual((code2, payload2["replayed"]), (200, True))
        # replay must not re-apply
        self.assertEqual(self.proj["tracks"][0]["clips"][0]["in"], applied_in)

    def test_reused_request_id_with_different_ops_is_rejected(self):
        server.batch_edit(self.proj, {"operations":
                          [{"op": "trimClip", "clipId": "c1", "in": 1.0, "out": 4.0}],
                          "apply": True, "requestId": "req-2"})
        payload, code = server.batch_edit(
            self.proj, {"operations":
                        [{"op": "trimClip", "clipId": "c1", "in": 2.0, "out": 5.0}],
                        "apply": True, "requestId": "req-2"})
        self.assertEqual(code, 409)
        self.assertIn("different operations", payload["error"])

    def test_stale_base_revision_is_rejected_with_current(self):
        payload, code = server.batch_edit(self.proj, {
            "operations": [{"op": "trimClip", "clipId": "c1", "in": 1, "out": 4}],
            "baseRevision": "stale", "apply": True})
        self.assertEqual(code, 409)
        self.assertEqual(payload["revision"], server.project_revision(self.proj))

    def test_safe_replay_wins_over_advanced_revision(self):
        # Round-3 audit improvement: a requestId replay is checked BEFORE the
        # revision guard, so an idempotent retry with a pinned baseRevision
        # still replays the stored result after the project moved on.
        ops = [{"op": "trimClip", "clipId": "c1", "in": 1.0, "out": 4.0}]
        payload, code = server.batch_edit(self.proj, {
            "operations": ops, "apply": True, "requestId": "req-3"})
        self.assertEqual((code, payload["replayed"]), (200, False))
        pinned = payload["revision"]
        # project content changes -> revision advances
        self.proj["tracks"][0]["clips"][0]["volume"] = 0.5
        payload2, code2 = server.batch_edit(self.proj, {
            "operations": ops, "apply": True, "requestId": "req-3",
            "baseRevision": pinned})
        self.assertEqual((code2, payload2["replayed"]), (200, True))
        # ... while a fresh application with the stale pin is still 409
        payload3, code3 = server.batch_edit(self.proj, {
            "operations": [{"op": "trimClip", "clipId": "c1", "in": 2.0, "out": 4.0}],
            "apply": True, "baseRevision": pinned})
        self.assertEqual(code3, 409)

    def test_invalid_batch_is_rejected_before_any_change(self):
        ops = [{"op": "trimClip", "clipId": "c1", "in": 1.0, "out": 4.0},
               {"op": "setGrade", "clipId": "c1", "color": 5}]
        payload, code = server.batch_edit(
            self.proj, {"operations": ops, "apply": True})
        self.assertEqual(code, 400)
        self.assertEqual(self.proj["tracks"][0]["clips"][0]["in"], 0.0)


if __name__ == "__main__":
    unittest.main()

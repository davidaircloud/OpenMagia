"""Round-6 M6 convergence: the inspector's own trim/grade/transition writes
go through the SAME validated operation registry the batch clients and
assistants use (native-review P1).

Checks: manual-vs-batch result parity, atomic rejection (no change, no undo
push), exactly one undo step per inspector update, and that legacy scalar
fields keep their historic path without registry involvement.
"""
import copy
import json
import unittest
from unittest import mock

import operations
import server


def project():
    return {
        "slug": "t-inspector", "media": [
            {"id": "m1", "name": "clip a", "kind": "video", "src": "a.mp4"}],
        "tracks": [
            {"id": "V1", "name": "Video 1", "clips": [
                {"id": "c1", "mediaId": "m1", "start": 0.0, "in": 0.0, "out": 6.0,
                 "zoom": 1.0, "volume": 1.0, "muted": False,
                 "transition": {"type": "cut", "dur": 0.0}}]}],
        "subtitles": {"cues": []},
    }


def clip_of(proj):
    return proj["tracks"][0]["clips"][0]


class InspectorConvergenceTests(unittest.TestCase):
    def setUp(self):
        self.undo_pushes = []
        patcher = mock.patch.object(server, "save_project", lambda p: None)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher2 = mock.patch.object(
            server, "push_timeline_undo",
            lambda p: self.undo_pushes.append(copy.deepcopy(p)))
        patcher2.start()
        self.addCleanup(patcher2.stop)

    def test_manual_and_batch_produce_identical_clip_state(self):
        body = {"in": 1.0, "out": 4.5,
                "color": {"exposure": 0.1},
                "transition": {"type": "dissolve", "dur": 0.7}}
        manual = project()
        payload, code = server.validated_clip_update(manual, "c1", body)
        self.assertEqual(code, 200)
        batched = project()
        ops = [{"op": "trimClip", "clipId": "c1", "in": 1.0, "out": 4.5},
               {"op": "setGrade", "clipId": "c1", "color": {"exposure": 0.1}},
               {"op": "setTransition", "clipId": "c1",
                "transition": {"type": "dissolve", "dur": 0.7}}]
        result, _diff, err = operations.apply_batch(batched, ops)
        self.assertIsNone(err)
        self.assertEqual(clip_of(manual)["in"], clip_of(batched)["in"])
        self.assertEqual(clip_of(manual)["out"], clip_of(batched)["out"])
        self.assertEqual(clip_of(manual)["color"], clip_of(batched)["color"])
        self.assertEqual(clip_of(manual)["transition"], clip_of(batched)["transition"])

    def test_invalid_transition_is_atomic_and_pushes_no_undo(self):
        proj = project()
        before = json.dumps(proj, sort_keys=True)
        payload, code = server.validated_clip_update(
            proj, "c1", {"in": 1.0, "out": 4.0,
                         "transition": {"type": "explode", "dur": 1}})
        self.assertEqual(code, 400)
        self.assertIn("error", payload)
        self.assertEqual(json.dumps(proj, sort_keys=True), before)
        self.assertEqual(self.undo_pushes, [])

    def test_inspector_update_is_exactly_one_undo_step(self):
        proj = project()
        server.validated_clip_update(
            proj, "c1", {"in": 1.0, "out": 4.0,
                         "transition": {"type": "circle", "dur": 0.5}})
        # one snapshot for the whole update (before any mutation), and the
        # picker's "circle" transition is accepted (shared renderer table).
        self.assertEqual(len(self.undo_pushes), 1)
        self.assertEqual(self.undo_pushes[0]["tracks"][0]["clips"][0]["in"], 0.0)
        self.assertEqual(clip_of(proj)["transition"]["type"], "circle")

    def test_registry_covered_fields_only(self):
        proj = project()
        # scalar-only legacy updates (volume/zoom/start) bypass the registry
        payload, code = server.validated_clip_update(proj, "c1", {"volume": 0.5})
        self.assertEqual((payload, code), (None, None))
        self.assertEqual(self.undo_pushes, [])
        # unknown clip: legacy handler answers 404, helper stays out of the way
        self.assertEqual(server.validated_clip_update(proj, "nope", {"volume": 0.5}),
                         (None, None))

    def test_clearing_grade_routes_through_registry(self):
        proj = project()
        clip_of(proj)["color"] = {"exposure": 0.2}
        payload, code = server.validated_clip_update(proj, "c1", {"color": None})
        self.assertEqual(code, 200)
        self.assertNotIn("color", clip_of(proj))
        self.assertEqual(len(self.undo_pushes), 1)

    def test_stale_revision_contract_unchanged_at_endpoint_layer(self):
        # validated_clip_update itself does not gate revisions — the HTTP
        # handler's expectRevision guard runs before it (batch parity).
        proj = project()
        rev = server.project_revision(proj)
        payload, code = server.batch_edit(
            proj, {"operations": [{"op": "trimClip", "clipId": "c1",
                                   "in": 1, "out": 4}], "apply": True,
                   "baseRevision": "stale-revision"})
        self.assertEqual(code, 409)
        self.assertEqual(payload["revision"], rev)


if __name__ == "__main__":
    unittest.main()
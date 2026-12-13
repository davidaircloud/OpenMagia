"""Round-7 atomicity fix for PUT /api/clips/:id (server.update_clip).

Reproduces the two blocking audit findings and pins the repaired contract:

1. A body mixing registry fields (in/out/color/transition) with a FAILING
   legacy field (bad rates, bad removeMagiaEffects, unknown/incompatible
   trackId) must be rejected atomically: 400/404, project untouched, no undo
   snapshot, NO disk write. Before the fix, the registry change was persisted
   (save_project) before the legacy validation could fail.
2. Legacy scalar mutations (volume/zoom/start/...) now join the shared undo
   history: exactly ONE undo snapshot per mutating request, covering registry
   ops and scalars alike, and exactly ONE save_project per request.

Also pins the double-apply/normalization improvements: registry-covered keys
are no longer re-copied raw by the legacy loop, so the registry's rounding
and setTransition defaults survive (e.g. {'type':'circle'} keeps dur 0.0).
"""
import copy
import json
import unittest
from unittest import mock

import server


# captured before any mock replaces it (setUp patches the module attribute)
REAL_PUSH_TIMELINE_UNDO = server.push_timeline_undo


def project():
    return {
        "slug": "t-clip-atomic", "media": [
            {"id": "m1", "name": "clip a", "kind": "video", "src": "a.mp4"}],
        "tracks": [
            {"id": "V1", "kind": "video", "name": "Video 1", "clips": [
                {"id": "c1", "mediaId": "m1", "start": 0.0, "in": 0.0, "out": 6.0,
                 "zoom": 1.0, "volume": 1.0, "muted": False,
                 "transition": {"type": "cut", "dur": 0.0}}]},
            {"id": "A1", "kind": "audio", "name": "Audio 1", "clips": []}],
        "subtitles": {"cues": []},
    }


def clip_of(proj):
    return proj["tracks"][0]["clips"][0]


class ClipUpdateAtomicityTests(unittest.TestCase):
    def setUp(self):
        self.undo_pushes = []
        self.saves = []
        patcher = mock.patch.object(server, "save_project", lambda p: self.saves.append(copy.deepcopy(p)))
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher2 = mock.patch.object(
            server, "push_timeline_undo",
            lambda p: self.undo_pushes.append(copy.deepcopy(p)))
        patcher2.start()
        self.addCleanup(patcher2.stop)

    # -- blocking finding 1: mixed bodies must not partially persist -------

    def test_registry_plus_bad_rates_is_atomic(self):
        proj = project()
        before = json.dumps(proj, sort_keys=True)
        payload, code = server.update_clip(
            proj, "c1", {"in": 1.0, "out": 4.0, "rates": "not-a-list"})
        self.assertEqual(code, 400)
        self.assertIn("rates", payload["error"])
        self.assertEqual(json.dumps(proj, sort_keys=True), before)
        self.assertEqual(self.undo_pushes, [])
        self.assertEqual(self.saves, [])

    def test_registry_plus_bad_effect_category_is_atomic(self):
        proj = project()
        before = json.dumps(proj, sort_keys=True)
        payload, code = server.update_clip(
            proj, "c1", {"transition": {"type": "circle", "dur": 0.5},
                         "removeMagiaEffects": ["nope"]})
        self.assertEqual(code, 400)
        self.assertEqual(payload["error"], "Unknown effect category")
        self.assertEqual(json.dumps(proj, sort_keys=True), before)
        self.assertEqual(self.saves, [])

    def test_registry_plus_unknown_track_is_atomic(self):
        proj = project()
        before = json.dumps(proj, sort_keys=True)
        payload, code = server.update_clip(
            proj, "c1", {"in": 1.0, "out": 4.0, "trackId": "V9"})
        self.assertEqual(code, 404)
        self.assertEqual(payload["error"], "no such target track")
        self.assertEqual(json.dumps(proj, sort_keys=True), before)
        self.assertEqual(self.saves, [])

    def test_registry_plus_incompatible_track_is_atomic(self):
        proj = project()
        before = json.dumps(proj, sort_keys=True)
        payload, code = server.update_clip(
            proj, "c1", {"in": 1.0, "out": 4.0, "trackId": "A1"})
        self.assertEqual(code, 400)
        self.assertIn("compatible lanes", payload["error"])
        self.assertEqual(json.dumps(proj, sort_keys=True), before)
        self.assertEqual(self.saves, [])

    def test_registry_plus_bad_color_is_atomic(self):
        proj = project()
        before = json.dumps(proj, sort_keys=True)
        payload, code = server.update_clip(
            proj, "c1", {"out": 3.0,
                         "color": {"lut": {"file": "../evil.cube", "strength": 1}}})
        self.assertEqual(code, 400)
        self.assertIn("lut", payload["error"].lower())
        self.assertEqual(json.dumps(proj, sort_keys=True), before)
        self.assertEqual(self.saves, [])

    def test_invalid_registry_field_with_legacy_scalars_is_atomic(self):
        proj = project()
        before = json.dumps(proj, sort_keys=True)
        payload, code = server.update_clip(
            proj, "c1", {"transition": {"type": "explode", "dur": 1},
                         "volume": 0.5, "start": 2.0})
        self.assertEqual(code, 400)
        self.assertEqual(json.dumps(proj, sort_keys=True), before)
        self.assertEqual(self.undo_pushes, [])
        self.assertEqual(self.saves, [])

    # -- blocking finding 2: scalar edits join the shared undo history -----

    def test_legacy_scalar_edit_pushes_exactly_one_undo_and_saves_once(self):
        proj = project()
        payload, code = server.update_clip(proj, "c1", {"volume": 0.5, "zoom": 1.2})
        self.assertEqual(code, 200)
        self.assertEqual(payload["volume"], 0.5)
        self.assertEqual(len(self.undo_pushes), 1)
        # the snapshot holds the PRE-mutation state
        self.assertEqual(self.undo_pushes[0]["tracks"][0]["clips"][0]["volume"], 1.0)
        self.assertEqual(len(self.saves), 1)

    def test_undo_restores_scalar_and_registry_edit_together(self):
        server.undo_stacks.pop("t-clip-atomic", None)
        proj = project()
        try:
            with mock.patch.object(server, "push_timeline_undo", REAL_PUSH_TIMELINE_UNDO), \
                 mock.patch.object(server, "save_project", lambda p: None):
                _, code = server.update_clip(
                    proj, "c1", {"in": 1.0, "out": 4.0, "volume": 0.25})
                self.assertEqual(code, 200)
                self.assertTrue(server.undo_timeline(proj))
                clip = clip_of(proj)
                self.assertEqual(clip["in"], 0.0)
                self.assertEqual(clip["out"], 6.0)
                self.assertEqual(clip["volume"], 1.0)
        finally:
            server.undo_stacks.pop("t-clip-atomic", None)

    def test_mixed_valid_body_is_one_undo_one_save(self):
        proj = project()
        payload, code = server.update_clip(
            proj, "c1", {"in": 1.0, "out": 4.5, "start": 0.0,
                         "volume": 0.8, "trackId": "V1"})
        self.assertEqual(code, 200)
        self.assertEqual(len(self.undo_pushes), 1)
        self.assertEqual(len(self.saves), 1)
        clip = clip_of(proj)
        self.assertEqual(clip["in"], 1.0)
        self.assertEqual(clip["out"], 4.5)
        self.assertEqual(clip["volume"], 0.8)

    # -- improvement: no double-apply / normalization loss -----------------

    def test_registry_normalization_survives(self):
        proj = project()
        _, code = server.update_clip(
            proj, "c1", {"in": 1.1234567891, "out": 4.9876543219})
        self.assertEqual(code, 200)
        clip = clip_of(proj)
        # registry rounds to 6 decimals and the legacy loop no longer
        # re-copies the raw values over it
        self.assertEqual(clip["in"], 1.123457)
        self.assertEqual(clip["out"], 4.987654)

    def test_transition_default_dur_preserved(self):
        proj = project()
        _, code = server.update_clip(
            proj, "c1", {"transition": {"type": "circle"}, "start": 0.0})
        self.assertEqual(code, 200)
        clip = clip_of(proj)
        # the old legacy overwrite dropped the registry's default dur
        self.assertEqual(clip["transition"], {"type": "circle", "dur": 0.0})

    # -- preserved historic contract ---------------------------------------

    def test_unknown_clip_is_404_without_side_effects(self):
        proj = project()
        payload, code = server.update_clip(proj, "nope", {"volume": 0.5})
        self.assertEqual((code, payload["error"]), (404, "no such clip"))
        self.assertEqual(self.undo_pushes, [])
        self.assertEqual(self.saves, [])

    def test_stale_revision_guard_runs_before_anything(self):
        proj = project()
        rev = server.project_revision(proj)
        payload, code = server.update_clip(
            proj, "c1", {"expectRevision": "stale", "in": 1.0, "out": 4.0})
        self.assertEqual(code, 409)
        self.assertEqual(payload["revision"], rev)
        self.assertEqual(clip_of(proj)["in"], 0.0)
        self.assertEqual(self.saves, [])

    def test_no_mutation_keys_no_undo_no_save_noise(self):
        proj = project()
        # a body with only read-ish/unknown keys changes nothing structurally
        # (start is recomputed to the same value) but is still one save;
        # an empty body pushes no undo
        _, code = server.update_clip(proj, "c1", {})
        self.assertEqual(code, 200)
        self.assertEqual(self.undo_pushes, [])

    def test_prepare_is_pure_and_never_mutates(self):
        proj = project()
        before = json.dumps(proj, sort_keys=True)
        ops, err, code = server.prepare_clip_update(
            proj, "c1", {"in": 1.0, "out": 4.0, "rates": "bad"})
        self.assertEqual(code, 400)
        self.assertIsNone(ops)
        self.assertIsNotNone(err)
        self.assertEqual(json.dumps(proj, sort_keys=True), before)
        ops, err, code = server.prepare_clip_update(
            proj, "c1", {"in": 1.0, "out": 4.0})
        self.assertIsNone(err)
        self.assertIsNone(code)
        self.assertEqual([o["op"] for o in ops], ["trimClip"])
        # still untouched: prepare never mutates
        self.assertEqual(json.dumps(proj, sort_keys=True), before)


if __name__ == "__main__":
    unittest.main()

"""Round-6 Milestone 7: expiring, revision- and project-bound proposal
tokens (the actual write consent) applied through the shared M6 batch path.

Covers: propose validates without applying, apply refuses unknown/expired/
stale/cross-project tokens, replays applied tokens idempotently, and lands
as exactly ONE undo step.
"""
import copy
import json
import unittest
from unittest import mock

import server


def project(slug="t-prop"):
    return {
        "slug": slug, "media": [
            {"id": "m1", "name": "clip a", "kind": "video", "src": "a.mp4"}],
        "tracks": [
            {"id": "V1", "name": "Video 1", "clips": [
                {"id": "c1", "mediaId": "m1", "start": 0.0, "in": 0.0, "out": 6.0,
                 "zoom": 1.0, "volume": 1.0, "muted": False,
                 "transition": {"type": "cut", "dur": 0.0}}]}],
        "subtitles": {"cues": []},
    }


TRIM = {"op": "trimClip", "clipId": "c1", "in": 1.0, "out": 4.0}


class ProposalTests(unittest.TestCase):
    def setUp(self):
        server._proposals.clear()
        server._batch_results.clear()
        self.undo = []
        for target, name in ((server, "save_project"),):
            patcher = mock.patch.object(target, name, lambda p: None)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(server, "push_timeline_undo",
                                    lambda p: self.undo.append(copy.deepcopy(p)))
        patcher.start()
        self.addCleanup(patcher.stop)

    def propose(self, proj, ops=(TRIM,), **kw):
        return server.create_proposal(proj, {"operations": list(ops)}, **kw)

    def test_propose_validates_without_applying(self):
        proj = project()
        payload, code = self.propose(proj)
        self.assertEqual(code, 200)
        self.assertEqual(payload["status"], "awaiting-approval")
        self.assertTrue(payload["token"])
        self.assertEqual(len(payload["diff"]), 1)
        self.assertEqual(proj["tracks"][0]["clips"][0]["in"], 0.0)  # untouched
        view, code = server.proposal_view(proj, payload["token"])
        self.assertEqual((code, view["status"]), (200, "awaiting-approval"))

    def test_invalid_operations_are_rejected_at_propose_time(self):
        proj = project()
        payload, code = self.propose(proj, ops=(
            {"op": "trimClip", "clipId": "c1", "in": 5.0, "out": 2.0},))
        self.assertEqual(code, 400)
        self.assertEqual(server._proposals, {})

    def test_apply_lands_as_one_undo_step(self):
        proj = project()
        _, code = self.propose(proj, ops=(
            TRIM,
            {"op": "setTransition", "clipId": "c1",
             "transition": {"type": "fade", "dur": 0.5}}))
        token = next(iter(server._proposals))
        payload, code = server.apply_proposal(proj, token, now=1000.0)
        self.assertEqual(code, 200)
        self.assertFalse(payload["replayed"])
        self.assertEqual(proj["tracks"][0]["clips"][0]["in"], 1.0)
        self.assertEqual(len(self.undo), 1)  # exactly one undo step
        # replay is idempotent: stored result, no second application/undo
        again, code2 = server.apply_proposal(proj, token, now=1001.0)
        self.assertEqual((code2, again["replayed"]), (200, True))
        self.assertEqual(len(self.undo), 1)

    def test_expired_token_requires_fresh_approval(self):
        proj = project()
        self.propose(proj, now=1000.0, ttl=60.0)
        token = next(iter(server._proposals))
        payload, code = server.apply_proposal(proj, token, now=1061.0)
        self.assertEqual(code, 410)
        self.assertIn("expired", payload["error"])
        self.assertEqual(proj["tracks"][0]["clips"][0]["in"], 0.0)
        view, _ = server.proposal_view(proj, token)
        self.assertEqual(view["status"], "expired")

    def test_stale_revision_is_refused_with_current(self):
        proj = project()
        self.propose(proj, now=1000.0)
        token = next(iter(server._proposals))
        # the user edits the clip in the UI after approving
        proj["tracks"][0]["clips"][0]["volume"] = 0.4
        payload, code = server.apply_proposal(proj, token, now=1001.0)
        self.assertEqual(code, 409)
        self.assertEqual(payload["revision"], server.project_revision(proj))
        self.assertEqual(proj["tracks"][0]["clips"][0]["in"], 0.0)

    def test_cross_project_token_is_refused(self):
        proj = project("alpha")
        self.propose(proj, now=1000.0)
        token = next(iter(server._proposals))
        other = project("beta")
        payload, code = server.apply_proposal(other, token, now=1001.0)
        self.assertEqual(code, 404)
        self.assertIn("different project", payload["error"])
        view, _ = server.proposal_view(other, token)
        self.assertEqual(view["project"], "alpha")

    def test_unknown_token(self):
        self.assertEqual(server.apply_proposal(project(), "deadbeef")[1], 404)
        self.assertEqual(server.proposal_view(project(), "deadbeef")[1], 404)

    def test_store_is_bounded(self):
        proj = project()
        for i in range(server.MAX_PROPOSALS + 20):
            self.propose(proj, now=1000.0 + i)
        self.assertLessEqual(len(server._proposals), server.MAX_PROPOSALS)


class McpProposalSurfaceTests(unittest.TestCase):
    """The advertised MCP surface exposes propose/get/apply with scoped,
    path-free results (mcp_server dispatch through a fake transport)."""

    def setUp(self):
        import mcp_server
        self.mcp = mcp_server
        self.calls = []
        self.token = "ab" * 16

        def transport(method, path, body=None):
            self.calls.append((method, path, body))
            if path == "/api/proposals" and method == "POST":
                return 200, {"ok": True, "token": self.token,
                             "status": "awaiting-approval", "diff": ["trimClip c1"],
                             "src": "/secret/path"}  # server leak must be scrubbed
            if path == "/api/proposals/" + self.token and method == "GET":
                return 200, {"status": "awaiting-approval", "file": "/x/y"}
            if path == "/api/proposals/" + self.token + "/apply" and method == "POST":
                return 200, {"ok": True, "operations": [{"clipId": "c1"}]}
            if path.startswith("/api/inspect"):
                return 200, {"clip": {"id": "c1", "mediaName": "a.mp4"}}
            return 404, {"error": "not found"}

        self.server = mcp_server.McpServer(transport)

    def call(self, name, arguments):
        return self.server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                   "params": {"name": name, "arguments": arguments}})

    def payload(self, resp):
        import json as _json
        return _json.loads(resp["result"]["content"][0]["text"])

    def test_tools_are_advertised(self):
        listed = self.server.handle({"jsonrpc": "2.0", "id": 1,
                                     "method": "tools/list"})["result"]["tools"]
        names = {t["name"] for t in listed}
        for want in ("propose_edit_batch", "get_proposal", "apply_approved_batch",
                     "inspect_range"):
            self.assertIn(want, names)

    def test_propose_requires_operations(self):
        resp = self.call("propose_edit_batch", {})
        self.assertIn("error", resp)
        self.assertIn("operations", resp["error"]["message"])

    def test_propose_apply_flow_without_legacy_consent_fields(self):
        resp = self.call("propose_edit_batch", {"operations": [TRIM]})
        self.assertEqual(self.payload(resp)["token"], self.token)
        resp = self.call("get_proposal", {"token": self.token})
        self.assertEqual(self.payload(resp)["status"], "awaiting-approval")
        resp = self.call("apply_approved_batch", {"token": self.token})
        self.assertTrue(self.payload(resp)["ok"])

    def test_results_never_carry_paths(self):
        resp = self.call("propose_edit_batch", {"operations": [TRIM]})
        text = resp["result"]["content"][0]["text"]
        self.assertNotIn("/secret/path", text)
        resp = self.call("get_proposal", {"token": self.token})
        self.assertNotIn("/x/y", resp["result"]["content"][0]["text"])

    def test_inspect_range_query(self):
        resp = self.call("inspect_range", {"clipId": "c1"})
        self.assertTrue(self.payload(resp)["clip"]["id"])
        self.assertTrue(any(p == "/api/inspect?clipId=c1" for _, p, _ in self.calls))


TRIM = {"op": "trimClip", "clipId": "c1", "in": 1.0, "out": 4.0}

if __name__ == "__main__":
    unittest.main()
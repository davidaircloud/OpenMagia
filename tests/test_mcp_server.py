"""Milestone 7 — scoped stdio MCP server: framing + proposal-only write consent.

The HTTP transport is faked here, so these tests exercise the JSON-RPC
dispatch, the write-consent contract (propose -> human approval -> apply with
an expiring token) and the refusal of the removed legacy direct-write tools
without a live editor. The direct-write removal tests are pinned regressions
for the native round-5 P1 probe (unapproved PUT/POST through old tool names).
"""
import io
import json
import unittest

import mcp_server

LEGACY_WRITE_NAMES = ("split_clip", "update_clip", "update_subtitles")


class FakeTransport:
    """Minimal stand-in for the editor server, proposal-flow aware."""

    def __init__(self):
        self.revision = "aaaa1111"
        self.calls = []
        self.apply_response = (200, {"ok": True, "replayed": False})

    def __call__(self, method, path, body=None):
        self.calls.append((method, path, body))
        if path == "/api/revision":
            return 200, {"revision": self.revision}
        if path == "/api/state":
            return 200, {"media": [{"id": "m1", "name": "clip", "kind": "video",
                                    "path": "/private/secret/clip.mp4"}]}
        if path.startswith("/api/search"):
            return 200, {"query": "x", "media": [], "cues": [], "clips": []}
        if path == "/api/subtitles":
            return 200, {"cues": [], "burnIn": False}
        if method == "POST" and path == "/api/proposals":
            return 200, {"ok": True, "token": "tok1", "revision": self.revision,
                         "expiresAt": 9999999999.0}
        if method == "GET" and path == "/api/proposals/tok1":
            return 200, {"status": "awaiting-approval"}
        if method == "POST" and path == "/api/proposals/tok1/apply":
            return self.apply_response
        return 404, {"error": "not found"}


def tool_result(response):
    return response["result"]


class DirectWriteRemovalTests(unittest.TestCase):
    """Native round-5 P1: legacy direct-write tools must never dispatch a
    mutating transport call without an approved proposal token."""

    def setUp(self):
        self.transport = FakeTransport()
        self.server = mcp_server.McpServer(self.transport)

    def call(self, name, arguments):
        return self.server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                   "params": {"name": name, "arguments": arguments}})

    def test_legacy_names_are_refused_before_any_http_even_with_revision(self):
        # Exact probe shapes from the native review: expectRevision present,
        # no token, no approval -> must be refused with ZERO transport calls.
        probes = {
            "update_clip": {"clipId": "probe", "fields": {"volume": 0.5},
                            "expectRevision": "aaaa1111"},
            "split_clip": {"clipId": "probe", "at": 4.0, "expectRevision": "aaaa1111"},
            "update_subtitles": {"cues": [{"start": 0, "end": 1, "text": "x"}],
                                 "expectRevision": "aaaa1111"},
        }
        for name, args in probes.items():
            self.transport.calls.clear()
            resp = self.call(name, args)
            self.assertIn("error", resp, f"{name} must be refused as a JSON-RPC error")
            self.assertIn("removed", resp["error"]["message"])
            self.assertIn("propose_edit_batch", resp["error"]["message"])
            self.assertEqual(self.transport.calls, [],
                             f"{name} dispatched HTTP before the removal gate")

    def test_legacy_names_are_not_advertised_in_tools_list(self):
        listing = self.server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        names = {t["name"] for t in listing["result"]["tools"]}
        for legacy in LEGACY_WRITE_NAMES:
            self.assertNotIn(legacy, names)
        self.assertIn("propose_edit_batch", names)
        self.assertIn("apply_approved_batch", names)

    def test_removed_dispatch_branches_are_gone(self):
        # Defense in depth: even if dispatch were reached directly, the old
        # mutating branches must not exist.
        import pathlib
        source = pathlib.Path(mcp_server.__file__).read_text(encoding="utf-8")
        self.assertNotIn('"/api/clips/{clip_id}/split"', source)
        self.assertNotIn('PUT", f"/api/clips/{clip_id}"', source)
        self.assertNotIn('"/api/subtitles", body', source)


class ProposalFlowTests(unittest.TestCase):
    def setUp(self):
        self.transport = FakeTransport()
        self.server = mcp_server.McpServer(self.transport)

    def call(self, name, arguments):
        return self.server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                   "params": {"name": name, "arguments": arguments}})

    def test_propose_validates_without_applying(self):
        resp = self.call("propose_edit_batch",
                         {"operations": [{"op": "splitClip", "clipId": "c1", "at": 4.0}]})
        payload = json.loads(tool_result(resp)["content"][0]["text"])
        self.assertEqual(payload["token"], "tok1")
        self.assertEqual(self.transport.calls[-1][0], "POST")
        self.assertEqual(self.transport.calls[-1][1], "/api/proposals")

    def test_propose_requires_non_empty_operations(self):
        resp = self.call("propose_edit_batch", {"operations": []})
        self.assertIn("error", resp)
        self.assertEqual(self.transport.calls, [])

    def test_apply_requires_token(self):
        resp = self.call("apply_approved_batch", {})
        self.assertIn("error", resp)
        self.assertEqual(self.transport.calls, [])

    def test_apply_lands_through_token_endpoint(self):
        resp = self.call("apply_approved_batch", {"token": "tok1"})
        self.assertFalse(tool_result(resp).get("isError"))
        method, path, body = self.transport.calls[-1]
        self.assertEqual((method, path), ("POST", "/api/proposals/tok1/apply"))
        self.assertIsNone(body)

    def test_stale_apply_maps_409_to_is_error_with_current_revision(self):
        self.transport.apply_response = (409, {
            "error": "project changed since this proposal was approved",
            "revision": "bbbb2222"})
        resp = self.call("apply_approved_batch", {"token": "tok1"})
        result = tool_result(resp)
        self.assertTrue(result["isError"])
        payload = json.loads(result["content"][0]["text"])
        self.assertEqual(payload["status"], 409)
        self.assertEqual(payload["revision"], "bbbb2222")

    def test_expired_apply_maps_410(self):
        self.transport.apply_response = (410, {"error": "proposal expired"})
        resp = self.call("apply_approved_batch", {"token": "tok1"})
        payload = json.loads(tool_result(resp)["content"][0]["text"])
        self.assertEqual(payload["status"], 410)

    def test_get_proposal_passes_token_through(self):
        resp = self.call("get_proposal", {"token": "tok1"})
        payload = json.loads(tool_result(resp)["content"][0]["text"])
        self.assertEqual(payload["status"], "awaiting-approval")


class ReadAndFramingTests(unittest.TestCase):
    def setUp(self):
        self.transport = FakeTransport()
        self.server = mcp_server.McpServer(self.transport)

    def call(self, name, arguments):
        return self.server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                   "params": {"name": name, "arguments": arguments}})

    def test_read_tools_pass_through(self):
        resp = self.call("list_media", {})
        payload = json.loads(tool_result(resp)["content"][0]["text"])
        self.assertEqual(payload["media"], [{"id": "m1", "name": "clip", "kind": "video"}])

    def test_media_results_are_path_sanitized(self):
        resp = self.call("list_media", {})
        text = tool_result(resp)["content"][0]["text"]
        self.assertNotIn("/private/secret", text)

    def test_unknown_tool_and_method(self):
        self.assertIn("error", self.call("nope", {}))
        resp = self.server.handle({"jsonrpc": "2.0", "id": 9, "method": "bogus/method"})
        self.assertEqual(resp["error"]["code"], -32601)

    def test_initialize_and_tools_list(self):
        init = self.server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        self.assertEqual(init["result"]["protocolVersion"], mcp_server.PROTOCOL_VERSION)
        listing = self.server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        names = {t["name"] for t in listing["result"]["tools"]}
        self.assertEqual(names, {t["name"] for t in mcp_server.TOOLS})


class StdioFramingTests(unittest.TestCase):
    def test_run_stdio_handles_lines_and_skips_blank_and_bad(self):
        transport = FakeTransport()
        server = mcp_server.McpServer(transport)
        inp = io.StringIO(
            "\n"
            "not json\n"
            + json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize"}) + "\n"
            + json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n"
        )
        out = io.StringIO()
        handled = mcp_server.run_stdio(server, inp, out)
        self.assertEqual(handled, 3)
        lines = [json.loads(l) for l in out.getvalue().splitlines()]
        self.assertEqual(lines[0]["error"]["code"], -32700)  # parse error
        self.assertEqual(lines[1]["result"]["serverInfo"]["name"], "openmagia-editor")
        self.assertEqual(len(lines), 2)  # notification produced no response


if __name__ == "__main__":
    unittest.main()
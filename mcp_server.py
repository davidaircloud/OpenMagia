#!/usr/bin/env python3
"""OpenMagia scoped MCP server (Milestone 7).

Speaks newline-delimited JSON-RPC 2.0 on stdin/stdout (the MCP stdio
framing) and forwards calls to a running OpenMagia editor server over HTTP.
It is deliberately SCOPED:

  read tools    : get_revision, list_media, search_project, get_subtitles,
                  inspect_range
  proposal flow : propose_edit_batch -> human approval -> apply_approved_batch
                  (get_proposal inspects a token)

The ONLY mutating surface is the proposal flow: propose_edit_batch validates
a batch WITHOUT applying it and returns an opaque, expiring token bound to
the selected project, the exact operations and the revision at approval
time. A human approves the concrete operations, then only that token can
apply them (apply_approved_batch) — through the same validated M6 batch
path, as one undo step. Stale (409), expired (410), replayed (idempotent)
and cross-project (404) applications are all refused.

The former legacy direct-write tools (split_clip/update_clip/update_subtitles)
are REMOVED from this server's tool surface: their `expectRevision` guard was
concurrency control, not consent, so an unapproved client could mutate the
project directly. Calling an old name is refused BEFORE any HTTP dispatch
with a migration message. Externally driven edits must use
propose_edit_batch → human approval → apply_approved_batch. The editor's
own HTTP/UI contract is unchanged. Tool results never carry raw filesystem
paths.

Usage:
  python3 mcp_server.py [--base http://127.0.0.1:8756]

Example request/response pairs live in docs/MCP.md, plus a runnable demo
client in examples/mcp_client_example.py. Hosted ChatGPT transports are a
separate concern and are intentionally not implemented here.
"""
import argparse
import json
import sys
import urllib.error
import urllib.parse
import urllib.request

PROTOCOL_VERSION = "2025-03-26"
SERVER_INFO = {"name": "openmagia-editor", "title": "OpenMagia scoped editor bridge",
               "version": "1.0.0"}

TOOLS = [
    {"name": "get_revision", "description": "Current project content revision (needed before any write).",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "list_media", "description": "List project media items (id, name, kind).",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "search_project", "description": "Project-scoped search over media, subtitle cues and clips.",
     "inputSchema": {"type": "object",
                     "properties": {"query": {"type": "string"}}, "required": ["query"]}},
    {"name": "get_subtitles", "description": "Subtitle cues, burn-in flag and transcriber availability.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "inspect_range",
     "description": "Inspect one timeline clip or the clip at a timeline second (ids, source range, revision). No paths.",
     "inputSchema": {"type": "object",
                     "properties": {"clipId": {"type": "string"}, "at": {"type": "number"}}}},
    {"name": "propose_edit_batch",
     "description": "Validate an operations batch WITHOUT applying it and return an expiring approval token (bound to project, operations and revision). Operations: splitClip/trimClip/insertRange/setGrade/setTransition as in the editor.",
     "inputSchema": {"type": "object",
                     "properties": {"operations": {"type": "array"}},
                     "required": ["operations"]}},
    {"name": "get_proposal",
     "description": "Status of a proposed batch: awaiting-approval, expired or applied, plus its diff.",
     "inputSchema": {"type": "object",
                     "properties": {"token": {"type": "string"}},
                     "required": ["token"]}},
    {"name": "apply_approved_batch",
     "description": "Apply a HUMAN-APPROVED proposal token. Refuses expired (410), stale-revision (409) and cross-project (404) tokens; replays an already-applied token idempotently. Applies as ONE undo step.",
     "inputSchema": {"type": "object",
                     "properties": {"token": {"type": "string"}},
                     "required": ["token"]}},
]
# The only mutating tools are proposal-gated; expectRevision is not required
# anywhere on this surface because a proposal token IS the write consent.
WRITE_TOOLS = set()  # kept for compatibility; no tool mutates without a token
# Tools that act on the project and must stay path/secret-free in results.
SANITIZED_TOOLS = {"list_media", "search_project", "get_subtitles", "inspect_range",
                   "propose_edit_batch", "get_proposal", "apply_approved_batch"}
# Removed direct-write tool names -> migration guidance. They are refused
# before any HTTP dispatch, so an old client can never mutate without an
# approved proposal token.
RETIRED_WRITE_TOOLS = {
    "split_clip": ("split_clip was removed from the MCP surface because an "
                   "expectRevision echo is concurrency control, not consent. "
                   "Use propose_edit_batch with an {op:'splitClip',...} operation, "
                   "have a human approve it, then apply_approved_batch with the token."),
    "update_clip": ("update_clip was removed from the MCP surface because an "
                    "expectRevision echo is concurrency control, not consent. "
                    "Trim/grade/transition go through propose_edit_batch operations "
                    "(trimClip/setGrade/setTransition) + apply_approved_batch; "
                    "scalar fields like volume/muted remain editor-UI operations."),
    "update_subtitles": ("update_subtitles was removed from the MCP surface because "
                         "an expectRevision echo is concurrency control, not consent. "
                         "Subtitle cues are edited in the editor UI; externally driven "
                         "batch edits use propose_edit_batch + apply_approved_batch."),
}
_PATH_KEYS = {"src", "path", "file", "filePath", "media_dir", "absolute"}


def _sanitize(value):
    """Recursively drop raw-path/secret keys so tool results stay scoped."""
    if isinstance(value, dict):
        return {k: _sanitize(v) for k, v in value.items() if k not in _PATH_KEYS}
    if isinstance(value, list):
        return [_sanitize(v) for v in value]
    return value


class HttpTransport:
    """Default transport: talk to the running editor server over loopback HTTP."""

    def __init__(self, base_url):
        self.base_url = base_url.rstrip("/")

    def __call__(self, method, path, body=None):
        url = self.base_url + path
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(url, data=data, method=method,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as e:
            try:
                payload = json.loads(e.read().decode("utf-8") or "{}")
            except Exception:
                payload = {}
            return e.code, payload
        except OSError as e:
            raise McpError(f"editor server unreachable at {self.base_url}: {e}")


class McpError(Exception):
    pass


class McpServer:
    def __init__(self, transport):
        self.transport = transport

    # -- request dispatch -------------------------------------------------
    def handle(self, request):
        """Handle one JSON-RPC request; returns the response or None."""
        if not isinstance(request, dict):
            return self._error(None, -32600, "request must be an object")
        rid = request.get("id")
        method = request.get("method")
        params = request.get("params") or {}
        if method is None:
            return self._error(rid, -32600, "missing method")
        if "id" not in request and method.startswith("notifications/"):
            return None  # notifications get no response
        try:
            if method == "initialize":
                result = {"protocolVersion": PROTOCOL_VERSION, "serverInfo": SERVER_INFO,
                          "capabilities": {"tools": {}}}
            elif method == "tools/list":
                result = {"tools": TOOLS}
            elif method == "tools/call":
                result = self._tool_call(params)
            else:
                return self._error(rid, -32601, f"unknown method: {method}")
        except McpError as e:
            return self._error(rid, -32000, str(e))
        return {"jsonrpc": "2.0", "id": rid, "result": result}

    def _error(self, rid, code, message):
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": message}}

    # -- tools --------------------------------------------------------------
    def _tool_call(self, params):
        name = params.get("name")
        args = params.get("arguments") or {}
        if name in RETIRED_WRITE_TOOLS:
            # Refused here, BEFORE any transport call: the removed direct-write
            # tools must never dispatch a mutating HTTP request.
            raise McpError(RETIRED_WRITE_TOOLS[name])
        if name not in {t["name"] for t in TOOLS}:
            raise McpError(f"unknown tool: {name}")
        status, payload = self._dispatch(name, args)
        if name in SANITIZED_TOOLS and isinstance(payload, dict):
            payload = _sanitize(payload)
        text = json.dumps(payload, indent=2, default=str)
        if status >= 400:
            message = payload.get("error") or f"HTTP {status}"
            return {"isError": True, "content": [{"type": "text", "text": json.dumps(
                {"status": status, "error": message, **{k: v for k, v in payload.items() if k != "error"}},
                indent=2, default=str)}]}
        return {"content": [{"type": "text", "text": text}]}

    def _dispatch(self, name, args):
        if name == "get_revision":
            return self.transport("GET", "/api/revision")
        if name == "list_media":
            status, payload = self.transport("GET", "/api/state")
            if status != 200:
                return status, payload
            return 200, {"media": [{"id": m.get("id"), "name": m.get("name"),
                                    "kind": m.get("kind")} for m in payload.get("media", [])]}
        if name == "search_project":
            query = str(args.get("query") or "")
            return self.transport("GET", "/api/search?q=" + urllib.parse.quote(query))
        if name == "get_subtitles":
            return self.transport("GET", "/api/subtitles")
        if name == "inspect_range":
            qs = urllib.parse.urlencode(
                {k: v for k, v in (("clipId", args.get("clipId")), ("at", args.get("at"))) if v is not None})
            return self.transport("GET", "/api/inspect" + (("?" + qs) if qs else ""))
        if name == "propose_edit_batch":
            ops = args.get("operations")
            if not isinstance(ops, list) or not ops:
                raise McpError("operations must be a non-empty list of registry operations")
            return self.transport("POST", "/api/proposals", {"operations": ops})
        if name == "get_proposal":
            token = str(args.get("token") or "")
            if not token:
                raise McpError("token is required")
            return self.transport("GET", "/api/proposals/" + urllib.parse.quote(token))
        if name == "apply_approved_batch":
            token = str(args.get("token") or "")
            if not token:
                raise McpError("token is required")
            return self.transport("POST", "/api/proposals/" + urllib.parse.quote(token) + "/apply")
        raise McpError(f"no dispatch for {name}")


def run_stdio(server, inp=None, out=None):
    """Newline-delimited JSON-RPC loop. Returns the number of messages handled."""
    inp = inp or sys.stdin
    out = out or sys.stdout
    handled = 0
    for line in inp:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            response = {"jsonrpc": "2.0", "id": None,
                        "error": {"code": -32700, "message": "parse error"}}
        else:
            response = server.handle(request)
        handled += 1
        if response is not None:
            out.write(json.dumps(response, default=str) + "\n")
            out.flush()
    return handled


def main(argv=None):
    parser = argparse.ArgumentParser(description="OpenMagia scoped MCP stdio bridge")
    parser.add_argument("--base", default="http://127.0.0.1:8756",
                        help="base URL of the running OpenMagia editor server")
    opts = parser.parse_args(argv)
    server = McpServer(HttpTransport(opts.base))
    run_stdio(server)
    return 0


if __name__ == "__main__":
    sys.exit(main())
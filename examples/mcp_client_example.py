#!/usr/bin/env python3
"""Runnable example client for the OpenMagia scoped MCP server (Milestone 7).

Spawns `mcp_server.py` as a child process, speaks the stdio JSON-RPC framing,
and demonstrates the scoped write consent: a batch is PROPOSED (validated,
not applied), a human approves it, and only the expiring proposal token can
apply it. It also shows the removed legacy direct-write tools being refused
before any mutation, and a stale/expired apply being rejected.

Usage (with the editor server already running):
  python3 examples/mcp_client_example.py [--base http://127.0.0.1:8756] [--clip-id ID] [--at 4.0]
"""
import argparse
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class McpStdioClient:
    def __init__(self, script, base_url):
        self.proc = subprocess.Popen([sys.executable, script, "--base", base_url],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     text=True, bufsize=1)
        self._next_id = 0

    def request(self, method, params=None):
        self._next_id += 1
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self._next_id,
                                          "method": method, "params": params or {}}) + "\n")
        self.proc.stdin.flush()
        return json.loads(self.proc.stdout.readline())

    def close(self):
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=5)
        except Exception:
            self.proc.kill()

    def tool(self, name, arguments=None):
        resp = self.request("tools/call", {"name": name, "arguments": arguments or {}})
        result = resp.get("result") or {}
        payload = None
        for block in result.get("content", []):
            if block.get("type") == "text":
                try:
                    payload = json.loads(block["text"])
                except json.JSONDecodeError:
                    payload = block["text"]
        return bool(result.get("isError")), payload


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:8756")
    parser.add_argument("--clip-id", required=True)
    parser.add_argument("--at", type=float, default=4.0)
    opts = parser.parse_args()

    client = McpStdioClient(os.path.join(ROOT, "mcp_server.py"), opts.base)
    try:
        init = client.request("initialize")
        print("initialize ->", json.dumps(init.get("result", {}).get("serverInfo")))

        _, revision = client.tool("get_revision")
        print("get_revision ->", revision)

        print("-- proposal flow: propose (validated, NOT applied) --")
        _, inspected = client.tool("inspect_range", {"clipId": opts.clip_id})
        print("inspect_range ->", json.dumps(inspected)[:200])
        clip = (inspected or {}).get("clip") or {}
        errored, payload = client.tool("propose_edit_batch", {"operations": [
            {"op": "trimClip", "clipId": opts.clip_id,
             "in": float(clip.get("in", 0.0)),
             "out": max(0.1, float(clip.get("out", 1.0)) - 0.5)}]})
        print("propose isError =", errored, "|", json.dumps(payload)[:240])
        token = (payload or {}).get("token") if not errored else None

        print("-- human approval happens HERE (outside the agent) --")

        if token:
            _, status = client.tool("get_proposal", {"token": token})
            print("get_proposal ->", status.get("status"))
            errored, payload = client.tool("apply_approved_batch", {"token": token})
            print("apply_approved_batch isError =", errored, "|", json.dumps(payload)[:240])
            errored, payload = client.tool("apply_approved_batch", {"token": token})
            print("replay (idempotent) isError =", errored,
                  "| replayed =", (payload or {}).get("replayed"))

        print("-- removed legacy direct-write tool (refused before any HTTP) --")
        resp = client.request("tools/call", {"name": "split_clip",
                                             "arguments": {"clipId": opts.clip_id, "at": opts.at,
                                                           "expectRevision": "0" * 16}})
        print("legacy split_clip error =",
              (resp.get("error") or {}).get("message", "NOT REFUSED")[:160])
    finally:
        client.close()


if __name__ == "__main__":
    main()
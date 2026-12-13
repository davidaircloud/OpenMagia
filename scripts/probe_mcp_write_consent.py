#!/usr/bin/env python3
"""Durable probe for the native-review P1 (MCP direct-write bypass), pinned
in round 8 and re-verified in round 9. Lives in scripts/ (tracked) rather
than scratch/ (gitignored runtime junk); the durable unit pin remains
tests/test_mcp_server.py DirectWriteRemovalTests.

Original finding: reproduce (or disprove) the native-review P1 finding.

Finding: MCP legacy direct-write tools (split_clip/update_clip/update_subtitles)
dispatch mutating HTTP calls without any human proposal approval / expiring
token. Non-mutating: the transport is a recording fake; no bytes leave the
process and no editor server is contacted.

Run: python3 scripts/probe_mcp_write_consent.py
Exit 0 = bypass REPRODUCED (probe pre-fix) / no mutating call (post-fix).
Prints PROBE-BYPASS=REPRODUCED or PROBE-BYPASS=FIXED.
"""
import json
import sys

sys.path.insert(0, ".")
import mcp_server

CALLS = []


def recording_transport(method, path, body=None):
    """Records the mutating call instead of performing it (read-only probe)."""
    CALLS.append((method, path, body))
    if method in ("PUT", "POST"):
        return 200, {"ok": True}
    if path == "/api/revision":
        return 200, {"revision": "aaaa1111"}
    return 404, {"error": "not found"}


server = mcp_server.McpServer(recording_transport)


def call(name, arguments):
    return server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                          "params": {"name": name, "arguments": arguments}})


probes = [
    ("update_clip", {"clipId": "probe", "fields": {"volume": 0.5},
                     "expectRevision": "aaaa1111"}),
    ("split_clip", {"clipId": "probe", "at": 4.0, "expectRevision": "aaaa1111"}),
    ("update_subtitles", {"cues": [{"start": 0, "end": 1, "text": "x"}],
                          "expectRevision": "aaaa1111"}),
]

mutating = []
for name, args in probes:
    CALLS.clear()
    resp = call(name, args)
    http_mutations = [c for c in CALLS if c[0] in ("PUT", "POST")]
    if http_mutations:
        mutating.append((name, http_mutations))

# Also confirm the old names are still advertised in tools/list.
listing = server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
advertised = sorted(t["name"] for t in listing["result"]["tools"])
legacy_advertised = [n for n in ("split_clip", "update_clip", "update_subtitles")
                     if n in advertised]

if mutating:
    for name, calls in mutating:
        print(f"BYPASS via {name}: unapproved mutating transport call(s) "
              f"{[ (m, p) for m, p, _ in calls ]}")
    print(f"Advertised in tools/list: {legacy_advertised}")
    print("PROBE-BYPASS=REPRODUCED")
    sys.exit(1)
else:
    print("No mutating transport call without approval for any legacy tool name.")
    print(f"Legacy tools advertised: {legacy_advertised or 'none'}")
    print("PROBE-BYPASS=FIXED")
    sys.exit(0)
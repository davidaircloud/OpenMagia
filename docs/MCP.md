# OpenMagia scoped MCP bridge

`mcp_server.py` exposes a deliberately small, scoped MCP server over stdio
(newline-delimited JSON-RPC 2.0, protocol version `2025-03-26`). It forwards
to a running OpenMagia editor server on loopback HTTP and is intended for
local agents and scripted editing sessions. Hosted transports (for example a
ChatGPT connector) are a separate deployment concern and are not included.

Run it:

```bash
python3 server.py &                 # editor server (loopback)
python3 mcp_server.py --base http://127.0.0.1:8756
```

## Tools

| Tool | Kind | Purpose |
| --- | --- | --- |
| `get_revision` | read | current project content revision |
| `list_media` | read | media items (id, name, kind) |
| `search_project` | read | project-scoped search over media, cues, clips |
| `get_subtitles` | read | cues, burn-in flag, transcriber availability |
| `inspect_range` | read | one clip / the clip at a second: ids, source range, revision (no paths) |
| `propose_edit_batch` | consent | validate a batch WITHOUT applying; returns an expiring approval token |
| `get_proposal` | read | token status: awaiting-approval / expired / applied, plus diff |
| `apply_approved_batch` | consent | apply a HUMAN-APPROVED token as one undo step |

`apply_approved_batch` is the ONLY mutating tool. The former legacy
direct-write tools (`split_clip`, `update_clip`, `update_subtitles`) are
REMOVED from the tool surface (see below).

## Scoped write consent (the proposal flow)

The scoped consent surface is the **proposal flow**, not a revision echo:

1. `propose_edit_batch` with registry operations
   (`splitClip`/`trimClip`/`insertRange`/`setGrade`/`setTransition`) validates
   the whole batch against the current project and returns an opaque token
   bound to the selected project, the exact operations, the revision at
   proposal time, and an expiry (default 300 s). Nothing is applied.
2. A HUMAN reviews the readable diff and approves those operations.
3. `apply_approved_batch` with the token applies them through the same
   validated M6 batch path as the editor UI — atomically, as ONE undo step.

The server refuses: unknown/cross-project tokens (404), expired tokens (410 —
re-propose and re-approve), applications after the project changed (409 with
the current revision — e.g. a UI undo) and replays an already-applied token
idempotently (stored result, no second undo). Tool results never carry raw
filesystem paths.

## Legacy direct-write tools removed

The former `split_clip` / `update_clip` / `update_subtitles` tools were
revision-guarded, but `expectRevision` is CONCURRENCY control, not consent: a
client could mutate the project directly without any human approving the
operations. They are therefore no longer advertised in `tools/list`, and
calling an old name is refused by the bridge BEFORE any HTTP dispatch, with
a migration message pointing to the proposal flow. Pinned by
`tests/test_mcp_server.py` (`DirectWriteRemovalTests`) and a recording-
transport probe (`scripts/probe_mcp_write_consent.py`).

Migration:

- split → `propose_edit_batch` with a `{op:'splitClip', clipId, at}`
  operation, human approval, then `apply_approved_batch`.
- trim / grade / transition → the same flow with `trimClip` / `setGrade` /
  `setTransition` operations.
- scalar fields (volume, mute, …) and subtitle cues remain editor-UI
  operations; they are intentionally not part of the MCP write surface.

The editor's own HTTP/UI contract is unchanged, and all applied batches are
atomic server-side operations that land behind the editor's undo stack
(`/api/undo`).

## Visual search limitations

`search_project` includes a visual channel built by `visual_index.py`:
frame sampling requires an ffmpeg binary (skipped without one), and the
built-in descriptor (`omhist-v1`) is a coarse color/brightness histogram, so
visible-object queries are limited to color/brightness cues. A real local
embedding model can replace it via the `register_embedder` plugin point;
no model is downloaded, installed or required automatically, and removal of
all optional models leaves text search fully functional.

## Example session

```json
{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}
{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"get_revision","arguments":{}}}
{"jsonrpc":"2.0","id":4,"method":"tools/call","params":{"name":"propose_edit_batch",
 "arguments":{"operations":[{"op":"splitClip","clipId":"ab12cd34ef","at":4.0}]}}}
{"jsonrpc":"2.0","id":5,"method":"tools/call","params":{"name":"apply_approved_batch",
 "arguments":{"token":"<human-approved token>"}}}
```

A runnable demo client lives at `examples/mcp_client_example.py`; it shows
the proposal flow (propose → human approval → apply), a replayed application
and the refusal of the removed legacy direct-write tool names:

```bash
python3 examples/mcp_client_example.py --clip-id <clipId> --at 4.0
```
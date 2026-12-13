# OpenMagia editor implementation — December 13, 2026

Implemented in the canonical OpenMagia checkout. The existing no-frills panels and design system are retained. Project media and installed generation models are preserved.

## Controls and behavior

| Existing panel | Implemented behavior |
| --- | --- |
| Timeline | Image posters and video contact sheets. One bounded FFmpeg decode pass per source fingerprint, immutable JPEG cache, lazy visible-sheet loading, no decoder per thumbnail. Unchanged refreshes preserve filmstrip nodes. |
| Inspector → Clip | Start/end speed controls from 0.125× to 8×. Positive source-anchored ramps, pitch-preserving audio, shared preview/export mapping, trim/split mapping, atomic split with one Undo. |
| Inspector → Transitions / Animate | Existing picture transitions, picture fade edges and audio fades remain editable; durations are timeline seconds after retiming. |
| Inspector → Color | Validated project-owned .cube input and look LUTs; automatic metadata detection, explicit Rec.709, Rec.2020 PQ/HLG and camera Log input. PQ/HLG tone-map into Rec.709. Log uses the camera-specific Log-to-Rec.709 LUT. LUT/input changes automatically render an accurate cached preview through the export color pipeline. Existing live grading remains available. |
| Inspector → Clip → Subtitles & footage search | Managed local speech installation, cancellable word-timestamp transcription, editable source-time word boundaries and text, word subtitles in the program monitor, timeline-mapped SRT/VTT export, MP4 soft subtitles and optional video burn-in. |
| Media search | Filename, dialogue phrase, Apple Vision scene labels and recognized screen text. Results include actual source timestamps; matching timeline clips seek through the speed mapping. Screen indexing is started from the selected clip panel. |
| Magia | Existing local model-assisted editing; a built-in MCP connection configuration for Claude Desktop, Codex and other desktop clients supporting stdio MCP. Agents can inspect, search, propose and apply revision-bound edits. |

## Editing and media conventions

Original media remains unchanged. In/out points and recognized word boundaries use source seconds. Clip starts, transition lengths, animation duration and fade lengths use timeline seconds. Ramp anchors remain absolute source times when trimming or splitting. Ramps use 48 source-anchored segments consistently in JavaScript and Python; audio uses chained FFmpeg atempo filters and the same segment lengths.

The shared operation service validates a complete candidate before saving. Manual add/update/move/delete and agent edits use it. Requests check the project revision, include idempotency IDs and create one undo snapshot. Edits fail on stale revisions rather than overwriting a newer timeline. Analysis workers reload their original project before persisting, reject changed sources and support cancellation.

LUT imports validate declared size, domain, finite RGB values and exact row count before storing a content-addressed copy in media/luts. Input transforms precede the existing grade and look LUT. Rec.709 export metadata is written explicitly. HDR support here means HDR input with SDR tone mapping; this is not an HDR mastering/export workflow. Accurate color previews use the same FFmpeg color filters as export; existing immediate slider previews are approximate until rendered.

Speech uses faster-whisper 1.2.1, PyAV 15.1.0 and CTranslate2 4.6.2 in addons/speech. The compatible versions are pinned because newer PyAV removed an argument required by this faster-whisper release. The multilingual base model is downloaded on first transcription. Files remain on-device. Word probabilities are retained, and automatic timing is explicitly marked for review; sample-accurate alignment is not claimed.

Screen search uses macOS Vision classification and OCR, sampling at least every two seconds and at most 120 frames. It is label/text retrieval, not a general semantic embedding search. Result times are taken from the actual decoded frame PTS. Vision currently requires macOS and Apple developer command-line tools. Existing transcript/index data is invalidated if the source fingerprint changes.

## MCP

Run `python3 openmagia_mcp.py` with the editor running. Standard input/output carry newline-delimited JSON-RPC only. In Magia, **Copy MCP connection** supplies the exact executable, script and editor URL for this installation. Supported tools are inspect_project, search_footage, propose_edit, apply_edit, transcribe_media, index_screen and analysis_job. Desktop stdio connectivity does not provide a hosted ChatGPT web connector or consume a Claude/ChatGPT plan automatically.

## Verification

- 123 focused Python checks pass, including actual FFmpeg speed-ramped picture/audio output duration, HDR tone mapping, LUT rendering, subtitle mux/burn-in, source/timeline conversion, word validation and revision validation.
- Existing JavaScript checks pass for effect controls, repeated-media decoder isolation, audio fade gain, loop boundaries and transform composition/splitting.
- Real stdio MCP process: initialize, tools/call, dialogue search, proposal, atomic apply, duplicate request, stale revision rejection and Undo passed against an isolated fixture project.
- Real local speech synthesis/transcription returned all nine expected words with word boundaries and probabilities. Real Vision indexing returned screen labels and OCR for decoded fixture frames.
- Browser verification uses the actual editor panels and an isolated fixture project, including filmstrips, speed controls, split/Undo, LUT import/preview and timestamped search.
- Full Python suite: 322 tests, with nine existing music integration failures/errors under this installation. These are reproducible with unchanged HEAD server/NLE code; focused editor tests pass. No claim is made that the entire repository suite is green.

## Remaining validation limits

No HDR mastering display was available. Hand-timed multilingual alignment accuracy, difficult overlap/silence recognition and a labeled semantic retrieval benchmark have not been measured. Chromium was exercised; a Safari performance benchmark has not been completed. These limits do not prevent the implemented controls from being used, but they bound the accuracy/performance claims.

## Reproduce the focused checks

```sh
python3 -m unittest tests.test_editor_tools tests.test_timeline_previews tests.test_nle_timeline tests.test_nle_probe -q
node tests/test_effect_logic.js
python3 tests/editor_fixture_server.py
# In a second terminal, with Playwright available:
node tests/editor-browser.cjs
python3 tests/editor_mcp_smoke.py
```

The fixture server uses a temporary project directory on port 18730. Browser and MCP checks target that isolated server. `OPENMAGIA_PLAYWRIGHT` can point to an existing Playwright package directory. Neither smoke test should target an active user project.

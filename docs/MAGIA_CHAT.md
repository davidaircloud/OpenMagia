# Guided Magia chat

The timeline Magia side sheet now starts with four suggestion tiles and a chat composer. The effects checklist, recipe selector and redundant apply footer are replaced by a conversation.

- Ask what Magia can do, request a recommendation, or describe an edit.
- Choose the selected clip or whole edit from one compact scope control. Requests such as “the whole edit” can also change scope conversationally.
- The selected model receives bounded conversation history and actual clip names, timing, track type and audio availability. If it is unavailable, clearly labeled guided suggestions remain usable.
- Supported chat proposals cover transitions, camera movement, grading, pacing, cutaways, audio fades, voice cleanup and loudness. Detailed speed, LUT and subtitle controls remain in the Inspector. No footage content is invented from filenames.
- Each proposal lists its target and clip changes. **Apply changes** is the only way to confirm it. A message, suggestion tile or reply chip never applies an edit.
- Proposals retain the exact server-generated plan and project revision. A changed project requires a fresh proposal; the plan is not regenerated while applying.
- Applied edits remain below the composer, with Reset for each applied group and Reset all. Settings are restored from their saved prior values, including fields that were originally absent. Original media is never modified.
- Reset refuses to overwrite later edits to the same settings. Reset all unwinds groups in reverse order atomically, preserving unrelated manual edits. Timeline Undo restores both the timeline and the applied-edit list.
- Conversations survive closing/reopening the sheet and are cached per project in session storage. Applied-edit records are stored with the project. Background model requests do not hold the timeline lock.

## Verification

`python3 -m unittest tests.test_magia_chat tests.test_editor_tools tests.test_timeline_previews tests.test_nle_timeline tests.test_nle_probe -q` covers chat help, exact proposal/apply/reset, duplicate confirmation, stale revisions, explicit exclusions, silent sources, local-model context and bounded output, grade/LUT preservation, and existing editor behavior.

For browser verification, start `OPENMAGIA_TEST_GUIDED=1 python3 tests/editor_fixture_server.py`, then run `node tests/magia-chat-browser.cjs` with Playwright available. The test uses real timeline selection, suggestion tiles, help, reply chips, confirmation, close/reopen, reset, keyboard submission, cancellation, and a compact viewport. Fixture projects are temporary; user media is not used. The configured model was also exercised separately through the HTTP chat endpoint.

Final verification: 134 focused Python checks pass, existing JavaScript checks pass, and the full browser chat flow passes without page errors. The complete repository suite runs 333 tests and retains the same nine pre-existing music integration failures/errors. The live server was restarted with the chat backend, preserving the active project.

## Models and MCP setup

Settings → **Magia & agents** contains two separate connections:

1. **Chat model** chooses the existing OpenMagia model or an OpenAI-compatible endpoint, regardless of provider. Supply the provider’s base URL, model ID and optional API key, then Test connection and Save model. This selection affects Magia chat without replacing the generation or prompt-refinement engines. API keys are stored in a user-private file outside the served application directory and are never included in configuration responses. Changing the endpoint does not forward a previously saved key to a new server. Redirects are not followed with credentials.
2. **External editing agents · MCP** provides JSON for Claude Desktop and other clients, a ChatGPT/Codex CLI command, TOML configuration, and raw stdio settings. These are generated for the installed Python executable, script path and editor port. Existing client configurations should be merged, not replaced. The copy/download controls and step-by-step instructions are available directly in Settings. Test MCP launches the actual bridge and checks initialize, tool discovery and project inspection.

The server advertises 11 tools, including get_editing_guide, ask_magia, apply_magia_suggestion and reset_magia_suggestion. External agents can use their own model through MCP; they do not depend on the model selected for the built-in chat. The editing guide describes supported operations, source/timeline time units and the inspect/propose/confirm/apply workflow. Guided suggestions created through the Magia tools appear with Reset controls. Generic editing tools retain project revision checks and Undo.

The Magia menu is grouped beside Close and links to these Settings. The welcome screen uses the same wand SVG as the timeline button. Model labels and the explanatory text below the composer have been removed.

Connection verification adds real HTTP tests against an independent compatible model server, credential persistence/redaction checks, generated client configuration checks and a browser flow through Settings, MCP self-test, authenticated model connection and a chat response. The focused editor/chat/connection suite passes 139 checks.

The live MCP self-test passes with 11 tools. External-agent calls to get_editing_guide, ask_magia, apply_magia_suggestion and reset_magia_suggestion were verified through a real stdio process against the isolated fixture. The full repository suite now runs 338 tests and retains the same nine pre-existing music failures/errors; all 139 focused editor/chat/connection checks pass. Existing model selections were preserved during deployment.

## Full Inspector control update

Magia and MCP now share the full typed Inspector editing vocabulary, including precise color, framing, animation, transition, mask/blur, speed, timing, audio and subtitle controls. The MCP catalog has expanded to 30 tools. See [Inspector agent controls](INSPECTOR_AGENTS.md) for the current controls, job behavior and verification. Earlier counts in this document record previous milestones. The live server was restarted and its 30-tool MCP self-test passed without changing the active project or timeline.

## Timeline-aware recommendations and grading

Magia supplies source kind, source dimensions, canvas, current Inspector settings and neighboring clips to the connected model, while keeping changes within the selected scope. Recommendations flag reduced zoom and shifted framing, suggest centered 1× cover, and explain that cover can crop edges. Mixed image/video sequences are identified. The empty-state framing tile adapts to the current selection. Capability and explanatory questions are read-only, including a full supported toolkit answer that works without a model.

Internal suggested transitions use short dissolves rather than randomized effects. Preview and export continue outgoing video into unused source handles at the final speed-ramp rate, hold the authored endpoint framing, and fall back to a held frame when source runs out. Internal end fades are suppressed when the next clip has a blend, preventing double fades to black. Authored starts, source trims and overall duration are preserved.

The Color panel includes original Shadows/Midtones/Highlights wheels. Drag, arrow keys (Shift for larger steps), Home, double-click and individual Reset are supported. `color.wheels.<range>.{x,y}` uses normalized opponent axes: positive x favors red over cyan, positive y favors yellow over blue. Explicit RGB tonal curves in FFmpeg render the grade; the immediate canvas approximation is replaced by an accurate rendered color preview after commit. Imported LUTs and other grade fields survive partial wheel edits. These fields are in the shared Inspector/MCP schema; guided chat also understands “cool shadows” and “warm highlights.”

Appearance in Settings selects persisted Dark, Light or Studio palettes. The composer uses a static gradient border and subtle glow; reply buttons have larger targets and keyboard focus indicators. No decorative animation is required.

Verification: `python3 -m unittest tests.test_magia_quality -q` includes mixed-source framing proposal/apply/reset and an actual FFmpeg handle/dissolve/wheel render. `tests/magia-quality-browser.cjs` checks wheel keyboard edits and persistence/reset, read-only full capability answers, and screenshots of the chat and wheels in all three themes.

## Generation context, soundtracks and lyric captions

Generated source records retain their prompt, original direction, parameters, seed, type, model/engine and saved lyrics. Existing scene-linked records are backfilled without overwriting retained generation values. A generated song also retains its performed lyric text and the media IDs/purpose of a Magia soundtrack draft. The metadata travels with the project, independently of the scene list.

The Inspector shows collapsible generation details next to the source preview. “Suggest music for this video” produces a metadata-informed, editable music brief. “Use this music draft” opens the music composer; generation still requires its normal explicit action.

“Use the saved song lyrics as captions” prepares a confirmation-bound proposal for an audio-track song. Alignment uses recognized word timestamps and preserves authored text. It requires at least 65% matched lyric words, reports unmatched words and coverage, and marks timing for review; it does not invent missing word times. The captions follow audio trims/speed on the video timeline and can export as SRT/VTT or burn in. The existing Reset/Undo workflow restores the prior transcript and caption settings. MCP exposes `align_song_lyrics`; Magia can propose the same task.

`tests/test_generation_context.py` and `tests/generation-context-browser.cjs` verify metadata retention, contextual drafts, no automatic generation, lyric alignment, mismatch reporting, SRT export and exact reset.

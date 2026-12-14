# Magia: integrated AI production plan

Status: core caption and visual production workflow implemented; see [usage and verification](../MAGIA_PRODUCTION.md). The sections below retain the original design goals, including future refinements, and are not an assertion that every refinement is shipped. Prepared December 13, 2026. The reference screenshots inform the interaction pattern; this is an original OpenMagia workflow and design.

## Product direction

Make the principal workflow: **describe → review the visual storyboard → approve production → refine in Magia**. Keep the existing manual editor available throughout. One chat component serves the timeline and storyboard, with context-specific tools and a visible scope. Avoid a second collection of forms, decorative controls or compulsory configuration.

Storyboard mode becomes the place to plan the film, see image previews, choose captions and a soundtrack, and approve production. Timeline Magia becomes the place to revise the resulting edit or selected scenes. The same typed operations are exposed through MCP.

The primary experience is a simple prompt composer and useful suggestion tiles. Show advanced settings progressively. Reuse the wand, gradient composer, existing panel tabs and theme tokens. No additional floating chat toolbar is required.

## What the current code already provides

| Foundation | Current implementation | Required extension |
| --- | --- | --- |
| Timeline chat | `magia_chat.py`, revision-bound proposals, confirmation, reset, source-scoped analysis | Structured caption and production intents; persistent asynchronous production plans |
| Inspector and MCP | Shared `inspector_tools.py` schema and `editor_routes.py`; stdio bridge | Caption styling, local font catalog, storyboard review and generation/version tools |
| Captions | Source word transcripts, lyric alignment, word editing, SRT/VTT, optional burn-in | Editable overlay cues, styles, layout, caption lanes, phrase/word modes |
| Picture generation | Existing image/video model registry, `run_job`, pending media, references and scene continuation | Image previews associated with storyboard scene revisions; candidate generation versions |
| Storyboard | `make_magia_storyboard`, persisted draft, Cast/style/references, batch validation and generation | Visual review, per-scene approval, image/video/music dependency plan, conversational changes |
| Sound | Song metadata, performed lyrics, metadata-informed soundtrack drafts | Soundtrack as an optional production step tied to the approved storyboard |
| Jobs | Serial generation queue and separate bounded analysis jobs | One production orchestrator over existing queues, durable progress and dependency recovery |

Important current constraints: `create_storyboard_batch` creates video scenes, requires 2–24 cards, and clears the draft after creation. The caption compositor currently uses one fixed white word with black stroke at 90% canvas height. Export derives plain SRT cues and uses a separate FFmpeg subtitle burn-in pass. These are foundations, not a styled-caption or visual-storyboard system yet.

## User experience

### Storyboard Magia

1. Enter an idea, optionally duration and aspect ratio. Suggestion tiles can offer a social story, product film, or music-led sequence.
2. Magia proposes scene cards: shot description, approximate duration, optional on-screen copy, visual style, and optional music direction. Defaults come from project settings and installed model capabilities.
3. Choose **Generate previews** when an image model is ready. Offer two simple treatments: sketch storyboard or realistic preview. These are visual direction presets, not separate engines. Image production is an explicit job; text planning stays usable without an image model, and installation is offered without starting a download automatically.
4. Review each card's image, prompt and caption. Edit, regenerate only that preview, or approve it. Changing a scene's prompt, style, references or image invalidates that scene's approval.
5. **Generate approved scenes** shows the selected scenes, expected duration, chosen image/video/music models and generation steps. After confirmation, orchestrate approved video production, the optional soundtrack, and caption assembly.
6. Play the film, switch to storyboard, or refine any shot through Magia. Music and captions can be omitted independently. Storyboard and realistic previews are labeled as previews; final generated shots can differ.

The initial image previews are a lightweight approval stage. A full music render does not need to run before visual approval. Offer a music brief first, then one reviewed soundtrack job as part of production. Do not add invented music-generation controls to engines that do not support them.

### Timeline and caption Magia

Example suggestions depend on actual media and selection:

- Add dialogue captions: transcribe the chosen audio, then create editable overlay cues.
- Use this song's saved lyrics: align to recognized audio words, report unmatched words, and create overlay cues.
- Suggest captions for this social video: draft editorial text from the brief/storyboard and available analysis; show the wording for review. Do not represent it as a transcript or claim unseen visual evidence.
- Make these captions bold with a dark background; move them higher; add a subtle shadow.
- Apply this style to selected caption cues, selected video clips, a time range, or the whole edit.
- Extend scene 2 by three seconds; regenerate scene 2 at night; suggest music that follows the sequence.

An explanatory question receives an answer. A styling request proposes styling changes. A request for new footage proposes a generation job. If scope is unambiguous, use it directly. If “larger” could mean zoom or duration, offer concise choices such as **Zoom in**, **Hold longer**, **Generate more footage**.

## Caption design and rendering

### Persistent data

Introduce `captionTracks` and `captionStyle` in the project, initially separate from media tracks to preserve existing assumptions that every media-track clip has a `mediaId`, source in/out and a video/audio kind. Project caption tracks are still rendered as real caption lanes in the timeline through a dedicated view adapter.

Each cue has a stable ID, editable text, provenance (`transcript`, `lyrics`, `editorial` or `manual`), scope/binding and timing:

- Speech/lyric cues bind to the specific timeline audio/video clip, media ID and source word IDs. Add stable word IDs and transcript versions during migration. Derive timeline positions using `speed_map`; trims and speed ramps must keep alignment.
- Editorial text binds to a storyboard scene or timeline clip, with local timeline offsets. Offer explicit absolute sequence timing for text intentionally spanning scenes.
- A clip used twice gets separate caption instances. Restrict song captions to chosen video clips by intersecting their timeline ranges, without rewriting the original transcript.
- Editing displayed caption text does not silently change source transcript or saved generation lyrics.
- Re-transcribing a source or replacing a generated take requires explicit reconciliation of cue bindings. Do not bind an old cue to a new word merely because its array index matches.

Use a project default style and per-cue overrides. Bulk styling applies to the chosen scope. Show “Mixed” for a selection with different values; reset removes only the selected overrides. “Whole edit” is an explicit scope, not a change to shared source media.

### Inspector controls

Start with editable text, word/phrase display, local font family and available face, font size, weight, italic, fill, alignment, position, max width and line spacing. Add a progressive **Appearance** section with background color/opacity/padding, stroke color/width, shadow color/offset/blur, and glow color/strength. Provide a small number of original presets such as Plain, Readable, and Emphasis. Keep all values editable.

Allow positioning in the preview and precise Inspector input, with normalized coordinates and format-aware safe margins. Reflow on aspect-ratio changes. Define stacking order and simultaneous-speaker behavior; do not concatenate unrelated sources into an unexplained single caption. Cap lines and allow deliberate manual line breaks.

### Local fonts and preview/export parity

A server-side font catalog is needed: the browser cannot reliably enumerate system fonts without additional permissions. On macOS, use CoreText to list installed families/faces and resolve weights, italic variants and glyph coverage. Use opaque catalog IDs; MCP and the browser must not supply arbitrary font file paths. Do not download or bundle font files.

Persist family/face preferences and fallbacks, not private filesystem paths. A moved project with a missing font must show the fallback and offer replacement; no silent font download or unsupported synthetic face. If a system face cannot be represented faithfully by browser CSS, use the authoritative local render for that face.

Use one canonical text-layout/render service for preview and export. For Apple Silicon, a small CoreText/CoreGraphics helper can render transparent caption plates using actual installed fonts, backgrounds, stroke, shadow and glow. The browser can show an immediate draft while typing, then replace it with the exact cached plate. FFmpeg composites those same plates at the same coordinates/times. This avoids promising that browser Canvas and default libass will independently match complex styling. Render at project resolution; bound work and cache by text/style/font fingerprint. Avoid a new process per video frame.

Keep metadata and text editable; caches are rebuildable. Export styled captions as burned-in picture pixels, with optional separate SRT/VTT carrying text/timing. Plain SRT does not preserve glow, fonts or background styling. Offer ASS only when the supported style subset is defined and tested. Windows/Linux need explicit font/render adapters or a declared limited fallback before equivalent styling is advertised.

## Smart scene changes and regeneration

Classify commands before execution:

| Request | Execution |
| --- | --- |
| Make a shot bigger | Zoom/reframe when that intent is clear |
| Make an image last longer | Adjust timeline duration and optionally motion |
| Extend video using unused source | Extend the source trim only when valid handles exist |
| Slow the shot down | Speed edit with explicit timing impact |
| Generate more action | New footage continuation job, followed by a reviewed splice |
| Change scene to night/snow/new action | New generation revision using saved prompt, approved references and compatible model |
| Make text bold or add glow | Caption styling only; no picture generation |

Continuation must use the actual final source frame at the selected trim, not an unrelated full-file endpoint. Respect the chosen engine's first-frame/reference support, duration/frame limits and audio behavior. If the engine has no native extension operation, describe the action as generating a continuation clip. Do not claim temporal continuity is guaranteed.

Before confirming an extension, show what happens to neighboring clips, linked audio, captions and overall duration: use a gap, ripple linked items, or stage a take for placement. Never create illegal overlaps or silently move only picture while leaving captions/music behind.

Keep the original take playable while generating. A job produces a candidate media version, with provenance and parent/version IDs. After success, preview the candidate and switch takes after approval, or auto-insert only if the user already approved that exact placement plan and the destination revision is unchanged. If the user edited the destination meanwhile, stage the result for review. Failure or cancellation leaves the original take and edit intact. Undo restores the take/placement; completed candidate files can stay available in Media.

## Production orchestration and progress

Add a durable production-plan/job layer around the existing generation queue and analysis jobs, rather than starting a competing renderer. A plan can contain dependencies such as scene plan → image previews → approval → video jobs → final timing → captions/music placement → ready edit.

Serialize heavy model work on the existing generation resource lock. The current queue and sheet queue must participate in the same resource policy; do not run image, video and music model loads concurrently merely because they use separate HTTP routes. Bounded speech/font/render work can use the analysis policy where safe. Persist jobs per project and recover on restart; reconcile active processes before restarting interrupted work.

Use durable states: draft, queued, waiting for dependency, running, awaiting review, ready, failed, cancelled. Approval is a separate revision-bound record, not just a status string. Distinguish progress phase from actual measurable percentage; show elapsed time or an estimate only when supported.

For every production/regeneration job:

- Timeline: show the original thumbnail plus a generating badge/phase, and a reserved pending span for a new continuation where appropriate.
- Media panel: show a distinct pending candidate tile with the same job identity, status and cancel/retry actions. Preserve the original media tile.
- Storyboard: show per-scene image/video state, approval and latest candidate.
- Magia: show a compact job card using the same persisted record, with cancel, retry, review and keep-original actions.

Reloads, project switches and external MCP actions must show the same state. Bind completion to project, scene revision, source fingerprint and destination edit revision; merge into the newest project snapshot under lock. Use request IDs to prevent duplicate renders on repeated clicks or MCP retries.

## Shared architecture and MCP

Incrementally extract small services rather than rewrite `server.py` at once:

- `captions.py`: cue schema, source/clip timing, scope resolution, migration and caption operations.
- `local_fonts.py` plus native helpers: local catalog, face resolution and authoritative plate rendering.
- `production_service.py`: durable plans/jobs, capability checks, dependency dispatch, approvals, candidate takes and queue adapters.
- `storyboard_agent.py`: conversational plan/review over the existing storyboard generator, model adapters and Cast/style/reference records.

Extend `editor_service` validation, `inspector_tools`, `magia_chat` candidate snapshots, delta/reset and timeline Undo to include caption data. The current candidate mechanism stores media tracks and a small list of project settings; adding a UI control alone will not make caption edits reversible. Version the project format and migrate old `subtitles: true` clips into default caption bindings without duplicating visible text.

Retain existing routes as adapters. Proposed new typed operations and MCP tools should cover:

- Inspect production/model/render capabilities and local font catalog.
- List caption tracks/cues, propose text/timing/style changes, create speech/lyric/editorial captions, reset caption changes.
- Draft/revise a storyboard, generate preview images, approve scene revisions.
- Propose/confirm production, continuation or regeneration; inspect/cancel/retry jobs; review/switch candidate takes.

Names are implementation proposals, not existing APIs. Every mutating tool uses the same validation, scope, proposal and revision checks as the UI. Review approvals and generation execution are separate tools. An MCP tool success must never mean “generation finished” when it only queued work.

## Build order and completion gates

| Stage | Deliverable | Required verification |
| --- | --- | --- |
| 1. Editable captions | First-class cue data/lanes, source bindings, words/lyrics/editorial text, local font catalog, manual styling and authoritative preview/export | Same text, font, layout and appearance in preview/export; trim/speed/split mapping; missing font fallback; Unicode, wrapping and multiline; scoped edits, reset/Undo, save/reload |
| 2. Smarter caption Magia | Natural style/text/scope requests, social-caption suggestions, complete MCP caption controls | Read-only questions; precise typed proposals; no invented transcript; correct selected clips/ranges; external MCP edits appear immediately |
| 3. Generation revisions | Durable job adapters, candidate takes, actual trim-boundary continuation, explicit placement/ripple plan, synchronized progress | Original remains playable; stale completion cannot replace newer edits; failure/cancel/retry/restart recovery; idempotent execution; audio/caption alignment after placement |
| 4. Visual storyboard | Simplified storyboard chat, original scene cards, installed-model image previews, per-scene revision approval | Missing-model behavior; regenerate one preview only; invalidated approval; Cast/style/reference continuity; no generation before the explicit preview/production action |
| 5. Integrated production | Approved storyboard dispatches supported video, optional music and final caption assembly using one shared resource policy | Real installed-model end-to-end run; partial failure recovery; project switch/reload; cancel dependent jobs; complete preview/export; durable provenance |

The flagship release is complete after stage 5's real end-to-end test, not after a chat mockup. Prove a small vertical slice first: one scene, real caption styling, one image preview and one reviewed candidate generation, then scale it into the full storyboard.

## Acceptance scenarios

1. From a generated song with saved lyrics: create captions over selected video clips, set an installed bold face and dark background, move them into safe margins, export, and reset the style without deleting aligned words.
2. From a social-story prompt: draft scene-specific editorial captions; revise one line in chat; approve sketch or realistic previews; generate approved shots and one soundtrack; retain all prompts and versions.
3. Ask “Make scene 2 three seconds longer”: show supported reuse/continuation options and placement impact. While it runs, original scene 2 still plays and pending status appears in all four views. Review the new take; cancellation retains the original.
4. Through MCP: inspect fonts and captions, propose italic text with stroke/shadow, apply to one scene, inspect job state, and reset. The normal panels show the exact same state.
5. Reopen the app after interruption: restore the storyboard, approvals, text styles and job states. Do not duplicate completed generations or silently restart an expensive render.

No production models are invoked merely to produce this plan. Website claims and release notes should describe these new workflows only after their acceptance gates pass.

# Magia production and editable captions

Open **Storyboard → Magia** to describe a film. Suggestion tiles offer social stories, music-led films, sketch previews and help. Apply the scene plan to review it; planning does not start generation. The model selected in **Settings → Magia & agents** supplies creative writing when available, with an editable deterministic plan otherwise.

## Review and produce

Each scene has a prompt, duration, optional caption and realistic/sketch treatment. Generate image previews with an installed image model, then approve the scene cards. An explicit text-only approval is available when a preview is unnecessary. Editing scene content invalidates approval.

**Produce approved scenes** prepares a confirmation showing video jobs and an optional instrumental soundtrack. The existing generation queue processes them one at a time. Media, the timeline Generation lane and Magia show progress. Completed takes remain candidates until **Review sequence placement → Apply changes**. Placement adds the new sequence, editable captions and available music after the current edit.

Ask timeline Magia to extend or regenerate a selected scene. Extensions reuse unused source footage or a longer still hold when possible. Generated continuations use the last visible source frame; revised takes preserve saved prompts and references. Generation and placement are separate confirmations. A clip edited during generation is protected from replacement. Generated results remain available in Media.

Generation can be cancelled and failed jobs explicitly retried. Reset/Undo cancels pending jobs owned by the reverted request while retaining completed source media. Interrupted running production jobs require an explicit retry after restart.

## Captions

Select a timeline clip and open **Inspector → Captions**. Create phrase or word cues from available source word timestamps, or add editorial on-screen text. Align saved song lyrics through Magia first when lyric timing is unavailable. Speech recognition/lyric alignment requires its installed runtime and a timing review; lyrics are never given invented precise timestamps.

Caption lanes are selectable in the timeline. The Inspector provides text, timing, installed font family, bold/italic, size, fill, position, width and alignment. Appearance adds background color/opacity/padding, stroke, shadow, glow and line spacing. The manual Inspector edits the selected caption. Magia and MCP can additionally target a caption track, selected clips, time ranges or all captions. Drag the position handle in the preview for placement.

Source-bound captions follow clip moves, trims, splits and speed changes. Editing displayed text preserves original transcripts and generation lyrics. Attached text shows its visibility range with the clip. Detach explicitly at the bottom of its styling controls to edit independent Show at / Hide at timing. Editorial suggestions are based on saved creative context and remain reviewable text; they are not presented as dialogue or visual recognition.

macOS renders installed fonts locally. No font files are downloaded, bundled or sent to a model. Missing faces produce a fallback notice. Preview, storyboard caption overlays and video export use the same cached transparent text plates. SRT/VTT carry text and timing, not appearance. Styled rendering currently requires macOS; the source checkout builds its small native renderer with the existing Apple command-line toolchain on first use.

## Agents

Reconnect an existing MCP session to discover the new tools:

- `list_local_fonts`, `inspect_captions`, `propose_captions`
- `inspect_production`, `draft_storyboard`, `propose_storyboard_action`
- `propose_scene_generation`, `propose_production_placement`
- `cancel_production`, `retry_production_job`

Use the inspected revision for proposals. `apply_inspector_edit` / `apply_magia_suggestion` applies the reviewed stored candidate; reset and timeline Undo remain available. A proposal starts no model inference until confirmed. Never infer user approval from a generated preview.

## Verification

Unit tests cover caption timing/splits/speed, scoped styling, validation, local font fallback, native preview/export pixels, exact storyboard approval, candidate placement, stale-clip protection, duplicate dispatch, and cancellation. Browser acceptance covers the actual chat, Inspector, scene cards, local font selection, preview generation, approval, video/music jobs, placement, captions and reload persistence. The production browser fixture uses deterministic FFmpeg media rather than claiming to test model output quality. Stdio MCP acceptance exercises the real bridge and live fixture service.

Validation on December 13, 2026: 418 unit tests passed with one skip; JavaScript logic checks, caption browser checks, full production browser workflow and stdio MCP checks passed. Dark, light and studio appearances were checked. The installed Magia model returned the requested bold/italic, 70% black background and 8px shadow values in 1.7 seconds, and drafted “Snow drifts in silence” from a winter-forest brief. A fresh full image/video/music inference run was not part of this acceptance pass; the installed generation adapters are reused by the production queue.

## Separate conversations and media context

Timeline and storyboard Magia keep separate conversation histories, composer drafts, pending suggestions, production activity and applied-edit lists for each project. Existing chat history is retained in the timeline conversation; Storyboard starts clean. **New chat** in the options menu clears only the current conversation. **Reset all** affects only edits from the current workspace.

When the timeline has only audio, caption requests offer visual planning before starting alignment or transcription. Instrumental generation settings are distinguished from songs with lyrics. **Plan visuals for this music** opens a fresh storyboard conversation, uses the saved music direction and retains the existing song instead of drafting a second soundtrack. With an empty picture track, the completed visuals are proposed at the existing song’s start.

Context update verification: the 421-test suite passes with one skip; browser checks cover separate histories/drafts, reload, legacy-history preservation, and the audio-only handoff.

## Storyboard controls and recurring Cast

The storyboard now separates four steps: choose the final look; review recurring characters; preview and approve scenes; make the video. **Final video style** preserves the scene’s visual style by default, including cartoons or illustrations. Photorealistic video and animated sketch remain explicit choices. Each scene’s preview-look selector controls only its planning image. When the treatments differ, the preview is a composition reference rather than an exact opening frame. A reference-capable video engine is required for that conversion; otherwise generate previews matching the final look. Final style changes invalidate scene approval while preserving reusable preview images.

Generate a scene image inside its preview area, or generate the batch above the scene grid. These manual buttons start generation directly. During generation they become Cancel controls; running/queued text and a spinner remain in the preview. Cancellation of one scene preserves the rest of the batch and restores its earlier preview when available. Failures offer retry in place. The separate job-list panels have been removed. Status text uses theme text colors, with contrast checked in dark, light and studio appearances. Chat presents compact production status with spacing around its actions.

**Suggest characters from scenes** prepares editable recurring-character briefs. You can also add a character or reuse one from the project’s Cast. Generate and approve a reference, then choose the scenes it appears in. The approved image IDs are passed to the existing image/video reference system for every assigned scene. Character references help preserve identity but every generated scene still needs review. No character is silently approved, and no generated reference is attached to the film before that review. Generated references are retained in Cast for reuse; removing a storyboard assignment preserves the library asset.

MCP’s `propose_storyboard_action` supports `configure`, `suggest-characters`, `add-character`, `characters`, `approve-character`, `revise-character`, `assign-character` and `remove-character`. Proposal confirmation remains required for agent-started generation. `cancel_production` accepts an optional `scene_id` to cancel a single job in a batch.

Verification for this refinement: the 427-test suite passes with one skip. Browser acceptance checks the single-click preview controls, in-frame spinners/cancellation, restoration of a previous preview, character approval/reference reuse, final-style confirmation and status contrast in all three themes. Stdio MCP checks final-style changes, scene assignment and reset. These generation workflow tests use the deterministic fixture adapter, not a claim that AI identity or visual quality is guaranteed.

## Preview, format, generation properties and arranging clips

Click any scene or character thumbnail for a large image modal. The close control follows the app’s existing sheets; Escape also closes the modal. Duration fields explicitly show seconds. The storyboard Magia button uses the same wand icon as the timeline.

Previews follow the project format, or a supported explicit chat format such as 16:9, 9:16 or 1:1. New home format selections use exact output proportions. Image jobs request economical, correctly proportioned preview dimensions. When an engine requires nearby native dimensions, its delivered image is fitted to the requested canvas without stretching. Video model dimensions use supported landscape/portrait presets rather than falling back to a square; the timeline export uses the project canvas.

Approval updates the scene button to Approved. Confirming storyboard generation closes the chat and returns to the scene cards. No running-status tile is appended to storyboard chat. Scene progress describes the selected look and a readable worker phase.

Ask timeline Magia to **organize clips** or **close gaps**. The reviewed command moves clips together on the main picture track, preserving source trims, order and speed. Linked audio follows its picture; continuous music and unrelated tracks keep their positions. Undo and Reset are available. MCP exposes the same operation as `propose_close_gaps` with optional explicit track IDs.

MCP now also exposes `propose_generation` for image, video and music assets, with typed model properties, references, lyrics, duration, seed and quality controls where supported. Proposals show the effective engine settings; no job starts until confirmed, and no generated asset is automatically inserted on the timeline. An empty creative direction returns a missing-details response. A storyboard request without a subject asks what it should be about. Existing-music storyboards use saved music direction and lyrics as creative context. Song trims needed to match a shorter visual sequence appear in the placement proposal; source audio remains unchanged.

While ACE Music is the active music model, `propose_generation` also takes `bpm`, `keyscale`, `timesignature`, `score` (ABC) and `hissyfilter`. `propose_song_edit` prepares a new version of a song in Media: `replace`, `insert`, `remove`, `extend`, `continue` (keep the start and write the rest again) or `rerender`. Times are seconds in the source song. The original song and the timeline stay as they are. Imported songs and the Hissyfilter need the optional ACE Music audio encoder.

Motion films from Huashu Motion (an optional engine skill) have their own pair of MCP tools: `list_motion_templates` lists the templates and the word fields each takes, and `propose_motion_film` prepares a film from a prompt, an optional template, optional words and a length. In the Magia side sheet, asking for a "motion film" (or naming Huashu) prepares the same proposal. Nothing is made until it is applied; the film then runs on its own motion worker, outside the serial H3 queue, and lands in Media and at the end of the Video track.

A storyboard can use Huashu Motion as its video engine. `draft_storyboard` takes `engine` (`h3` or `huashu-motion`), `scene_count` and `seconds`, and keeps the scene count and length exactly; without an engine it picks Huashu Motion when the idea asks for motion graphics, a whiteboard or kinetic type, or when no video model is installed. Motion scenes are written as on-screen words, never live action, each gets a template, and they need no image previews: approval is of the scene text. Produce makes one film per scene on the motion worker as candidate takes, and "Use these takes" places them like any other storyboard. In Storyboard the engine is a "Video engine" choice above the scenes; `configure` with `engine` switches it over MCP. `inspect_production` lists both engines and what each can make.

Scene approval covers what a scene says (prompt, length, caption, references), not how it is rendered, so changing the final video look or the engine keeps approvals. `video_style` on `configure` is saved on the board; on `produce` it applies to that run only.

Suggestions are pinned to the revision they were made on. When one is applied after a sibling changed the project, it is prepared again on the new revision and applied if it still does exactly the same thing; otherwise the error names the refreshed suggestion to review. `list_magia_suggestions`, `refresh_magia_suggestion` and `dismiss_magia_suggestion` manage the rest, and stale errors carry the current revision.

`list_projects`, `create_project` and `open_project` let an agent start or switch projects; creating and opening take two calls, the second with `confirmed: true` after the user agrees, because they change what the editor shows. `import_media` copies an image, video or sound (a path on this Mac, or base64 up to 40 MB) into Media. When a storyboard is created from outside the open tab, the editor says so.

Image, video, music and Cast jobs share the serial generation queue, which also excludes simultaneous character-sheet workers. Local chat/planning inference yields while a heavy generation is active; guided operations remain available. This controls concurrent inference, rather than claiming a fixed total RAM limit across external model servers.

Refinement verification: the 439-test suite passes with one skip, including real FFmpeg canvas fitting, gap closing/linked audio, song-context composition and queue admission. Browser checks cover modal enlargement/close, 16:9 format, original visual style, approval feedback, duration labels, matching icons, automatic production handoff and gap closing. Stdio MCP checks all three generation types/properties, clarification and reviewed arranging. Workflow generation uses deterministic fixture media; no new visual-quality claim is implied.

Direct storyboard controls commit atomically, and navigation/manual-draft autosaves do not expire unrelated edit proposals. Current MCP discovery advertises 43 tools. Reconnect existing MCP sessions after an update to refresh their tool catalog.

## December 14 workflow refinements

Attached captions open inside the owning video’s Captions & on-screen text panel. The text box stays above its expandable Style section. Add text layer creates an editable card immediately; type into it without a second confirmation. Standalone text retains an independent Inspector. Font, Spacing, Line spacing and text/background/glow colors share the per-caption editor. Reset and Detach appear at the end; the card header has a circular delete X.

Animate combines keyframes and transitions in one UI group. Existing named MCP transition and animation tools remain compatible. Magia/MCP may style groups of captions; manual Inspector styling applies only to the selected cue. `propose_media_sequence` takes ordered `media_ids`, optional `track_id`, `start` and `still_duration`, and returns a reviewed placement candidate. Apply/reset use the existing Inspector proposal tools.

Production batch summaries separate scene selection, character readiness and the next action. Missing or unapproved references are named; generation actions remain secondary, approval/confirmation actions are purple. Continue becomes available once references for the selected scenes are approved.

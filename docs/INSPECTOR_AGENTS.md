# Inspector controls for Magia and MCP

The Inspector tabs share a typed editing vocabulary in `inspector_tools.py`. Magia receives the same JSON schema, bounds and units advertised by the MCP tools. Specific adjustments merge into existing nested settings instead of replacing a clip’s LUTs, input transform or other unrelated controls.

| Inspector tab | Agent controls |
| --- | --- |
| Clip | Media label, timeline start, source trims, speed/ramp anchors, mute, gain, subtitle display/export setting, reviewed timeline clip removal |
| Transform | Zoom multiplier and position in canvas percent |
| Color | Exposure, contrast, saturation, temperature, tint, highlights, shadows, bypass, HDR/Log input choice and project-owned input/look LUTs |
| Animate | Image motion presets, video motion translated into exportable keyframes, enable/disable animation, editable keyframe points and independent transform layers, audio fades |
| Transitions | Add, replace, clear, enable or disable fade/dissolve/wipe/slide/circle edges with timeline-second durations |
| Effects | Blur intensity/bypass, every existing mask shape and its position/size/inversion, voice/noise/compression/loudness processing |

Color grades automatically queue accurate previews for up to four selected picture sources. Completed preview settings and URLs are stored with the project, so changes made through an external MCP client also appear accurately in the normal editor. Cache changes do not invalidate an unrelated creative-edit proposal, and replacing a media source invalidates its cached preview. Original media remains unchanged.

## Natural instructions

Magia can turn a request such as “the video should reflect cold weather” into a cooler temperature and an optional restrained contrast/saturation adjustment. It does not claim to create snow, change the scene’s actual weather, or inspect visual content it has not analyzed. Precise requests such as exposure -0.5, blur 8, zoom 1.2× or a normalized animation point are validated against the actual Inspector ranges.

The local-model response parser retains the outer decision object when adjustments contain nested JSON. It accepts a valid adjustment response even if the model omits optional fields, while rejecting unsupported settings, non-finite numbers and invented clip IDs. The configured Qwen model was exercised with a real cold-weather request and returned a valid negative temperature adjustment.

Picture controls apply to picture tracks in a whole-edit request; audio-only lanes are not given visual effects. Source trim and speed values use source seconds; clip start, fade and transition lengths use timeline seconds. Keyframe positions and image centers use 0–1, while ordinary framing position uses canvas percent.

## MCP tools

The server advertises typed editing, caption and production tools. `get_inspector_tools` returns the schema and conventions, and `inspect_clip` supplies current values and the project revision. `propose_inspector_edit` can combine controls; named proposal tools cover timing, transform, color, animation, transitions, effects, speed, audio and subtitles. `apply_inspector_edit` confirms the exact stored candidate, and `reset_inspector_edit` restores the affected settings while protecting later manual edits.

LUT import, accurate preview jobs, word transcription, source word editing, subtitle export, burn-in, screen indexing and job inspection/cancellation are available separately. Magia can queue transcription, indexing and preview jobs after confirmation, with at most four jobs per request. Jobs remain bound to the original project/source. Reset and Undo cancel queued jobs; resetting generated analysis restores prior words/index data unless it was manually edited later.

Media labels can be changed without renaming source files. Removing a timeline clip is proposed before application and can be reset, including restoring its original track position. Reset refuses to overlap a newer clip placed in that gap.

## Inspector seam

The primary tab row’s actual height is observed and used for the secondary sticky row. The rows overlap by one CSS pixel with an opaque seam, and the secondary row starts without the old padding gap. Tests exercise scrolling at two viewport widths.

## Verification

- 156 focused editor/chat/connection/Inspector checks pass, along with the existing JavaScript checks.
- Real local Qwen inference returns a typed cold-weather adjustment.
- Real stdio MCP calls validate all-tab proposals, LUT import, accurate previews, FFmpeg export, apply/reset and restorable clip removal.
- Real speech synthesis and transcription exercise confirmed job submission, word timestamps, subtitle export and reset of the generated analysis.
- Browser checks verify the closed tab seam, natural cold-weather grading, exact blur/zoom values, confirmation, Inspector values and reset.
- Full repository suite: 355 tests, retaining the same nine pre-existing music integration failures/errors; no new failures.

Restart/reconnect an already-running MCP client connection to discover the expanded tool list. Settings → Magia & agents provides the exact configuration and a real MCP handshake/tool-discovery self-test.

Editable caption lanes, installed-font controls and storyboard production now share this workflow. See [Magia production](MAGIA_PRODUCTION.md) for the new tools and current verification.

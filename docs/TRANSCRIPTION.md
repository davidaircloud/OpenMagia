# Local transcription providers (Milestone 4)

Subtitle transcription is OPTIONAL. The editor stays fully manually editable
offline with every optional model removed: paste/import SRT/VTT, edit cues,
export or burn in — none of that requires any provider.

## Provider detection (`nle.find_transcriber`)

Two strictly-local backends are detected, in this order:

1. **CLI** — `whisper`, `whisper-cli` or `whisper-cpp` on PATH. Output is
   parsed as SRT (`nle.parse_subtitle_text`).
2. **Module** — the `faster_whisper` Python module, when the user installed
   it locally. Detection is importability-only (`importlib.util.find_spec`):
   nothing is imported, loaded or contacted during detection.

When neither exists, `GET /api/subtitles` reports `transcriber: null` and
`POST /api/subtitles/transcribe` answers 503 with the import-SRT/VTT hint.
That is a supported state, not an error condition.

## Cancellable jobs (roadmap M4)

Transcription runs as a bounded background job, never inside the HTTP
request (`server.start_transcription_job`; at most `MAX_TRANSCRIBE_JOBS`
concurrent jobs, finished jobs pruned after an hour):

- `POST /api/subtitles/transcribe` `{mediaId, model?}` → `{jobId, state:
  "queued"}` (or 503 without a provider, 429 when the cap is reached).
- `GET /api/subtitles/transcribe/<jobId>` → `{jobId, state, error?}`; in
  state `done` it also carries `cues` and `provider`. States: `queued`,
  `running`, `done`, `error`, `cancelled`.
- `POST /api/subtitles/transcribe/<jobId>/cancel` flags the job's cancel
  event: the CLI provider child process is terminated; the module backend
  stops at its next transcript-segment boundary. Jobs are project-scoped —
  another project gets 404 — and the per-job scratch workdir is always
  removed. Results are held for review only; nothing auto-saves cues into
  the project.

The editor polls the job and fills the cue sheet when the cues arrive; the
cancel button is live while the job runs. Closing the sheet does not cancel
the job (it settles server-side and is pruned later).

## Install / removal (managed optional dependency)

- Install: `python3 -m pip install -r requirements-transcribe.in`
- Removal: `python3 -m pip uninstall faster-whisper`

## Model-weights policy: no automatic downloads

The app never downloads or auto-loads model weights. For the module backend,
`nle._local_whisper_model_dir` resolves the requested model to a directory
that ALREADY exists:

- an explicit local model directory path, or
- a snapshot in the local Hugging Face cache
  (`$HF_HOME/hub/models--Systran--faster-whisper-<size>/snapshots/*/model.bin`).

When the weights are missing the job settles in state `error` with a clear
message pointing here (previously a synchronous 500). Install weights
manually, e.g.:

```text
huggingface-cli download Systran/faster-whisper-tiny
```

Audio never leaves the machine in either backend.

## Word-level output

The module backend requests word timestamps and returns cues that keep the
usual `start`/`end`/`text` keys (so editing, search and export are unchanged)
plus `words` (per-word text, source start/end, confidence) and a mean
per-cue `confidence`; the provider object reports detected `language`,
`languageProbability` and the library version. This is the data the roadmap's
correction/alignment step consumes; uncertain or unaligned words can be
flagged for manual correction before cues are grouped and saved.

## What is NOT yet claimed

M4 acceptance still requires measured word-boundary accuracy (median ≤100 ms,
p95, unmatched words, silence/overlapping-voice coverage on hand-timed
English/Spanish fixtures). That measurement needs installed weights and
hand-timed fixtures; it has not been run in the workshop container and must
not be reported as passing until it is.
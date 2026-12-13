# Optional local semantic search (Milestone 5)

Project-scoped visual search ships with a deterministic, dependency-free
channel (`visual_index.omhist-v1`: sampled frames → colour histograms +
named colour words). That channel is the offline default and never depends
on any model.

This document describes the OPTIONAL semantic upgrade: a locally installed
embedding model plugged in through an explicit registration call. Nothing is
ever downloaded or auto-loaded by the app.

## Contract (`visual_index.register_embedder`)

An embedder is a plain dict:

```python
{
    "name": str,                                   # model/library identity tag
    "embed_frame": callable(bytes_rgb, w, h) -> list[float],  # REQUIRED for vectors
    "embed_text":  callable(str) -> list[float],   # required for query ranking
}
```

- `register_embedder(embedder)` installs it; `unregister_embedder()` removes
  it (the removal path). `embedder_name()` returns its identity tag.
- Indexing keeps BOTH channels per frame: the histogram `descriptor` is
  always stored, and `vector` is added when `embed_frame` succeeds. A frame
  whose embedding fails still keeps its histogram entry.
- Query ranking: `visual_index.semantic_hits(index, query, limit=5)` embeds
  the raw query with `embed_text` and ranks media by cosine similarity to
  their best frame vector. Relevance is the clamped cosine in [0, 1]; hits
  carry `matchType: "visual-semantic"` and the embedder's own `model` tag.
  The server fuses these with the histogram/FTS5 results and reports the
  active embedder as `visualSemanticModel` in `/api/search`.
- Cache consistency: index records store the embedder identity; registering,
  replacing or removing the embedder invalidates cached vectors, so a stale
  model can never silently rank queries.
- Honest degradation: no embedder, no `embed_text`, an embedding failure, an
  empty query or an index built without vectors all yield `[]` from
  `semantic_hits` — the histogram/text channels are unaffected.

## Bundled adapter (`semantic_adapter.py`, local weights only)

The repo ships a concrete, managed optional adapter — not a skeleton. It
declares one model family: a CLIP-style dual text+image ONNX export with a
wordpiece `vocab.txt`, ONNX inputs `input_ids` (`[1, L]` int) and
`pixel_values` (`[1, 3, S, S]` float, CLIP mean/std normalised). The adapter
provides the model-specific tokenizer (greedy wordpiece with `##`
continuations, `[CLS]/[SEP]` wrapping, `[UNK]` fallback), the frame
preprocessing (area-average resize + CLIP normalisation, pure Python), and
explicit activation/removal:

Because the declared family is ONE graph with BOTH inputs required, every
`session.run` feeds both inputs: the real modality plus a zero-filled tensor
for the unused tower (valid for independent dual-tower CLIP exports — the text
output depends only on `input_ids` and vice versa). The image tensor is a
true rank-4 `[1, 3, S, S]` nested list; the embedding output is selected by
name (a name containing "text" is the text embedding, otherwise declaration
order) and a batched `[1, D]` row is accepted. Statically declared shapes
drive the zero-fill sizes, and a static `S` that disagrees with `image_size`
is rejected up front with an actionable message instead of a runtime tensor
error.

```python
import semantic_adapter
# ACTIVATE — validates local weights, creates the onnxruntime session
# (fail-fast), registers with visual_index. NEVER downloads anything.
semantic_adapter.register_local_embedder("/path/to/weights")
#   weights dir needs: model.onnx + vocab.txt (+ optional adapter_config.json
#   {"image_size": 224, "max_len": 77})
# REMOVE — histogram channel becomes the default again:
semantic_adapter.deactivate_local_embedder()
```

Honest degradation (all covered by `tests/test_semantic_adapter.py`):
missing weights raise `WeightsNotFoundError` listing the missing files;
a missing `onnxruntime` raises `EmbedderLibraryNotFoundError` with the pip
hint; an ONNX model with unexpected input names or unexpected declared input
ranks (e.g. a flattened pixel tensor) is rejected as
`AdapterError` before any embedding runs. `onnxruntime` is imported lazily
only on explicit activation, and no HTTP stack is imported at all — the
tests run activation + embedding with sockets blocked to prove it.

Generic adapters (Sentence-Transformers, other ONNX exports) can still be
plugged straight into the `visual_index.register_embedder` dict contract
above; the bundled one is the supported default path.

The registration point is process-local Python: today it is exercised by
tests and any future settings/installer integration; the app itself never
imports a third-party embedding library on the user's behalf.

## Install / removal

- Install: the user installs the embedding library into their own Python
  environment (`python3 -m pip install onnxruntime`) and downloads model
  weights manually (see `semantic_adapter.py` for the declared family).
  There is no managed requirements file because the model/budget choice
  belongs to the user (see BRIEF).
- Removal: `semantic_adapter.deactivate_local_embedder()` (or
  `visual_index.unregister_embedder()`) for the session; deleting the
  weights file and the project's `.visual-cache` directory removes
  everything on disk. Cached vectors are invalidated automatically when
  the embedder changes.

## What is NOT yet claimed

Top-five retrieval measurements on a labelled collection (visible-only object
queries and spoken-only phrase queries, per the roadmap) have NOT been run:
no embedding model is installed in the workshop container, and installing one
is a model/budget decision recorded in the project docs. The bundled adapter
(`semantic_adapter.py`), the ranking math, cache invalidation and fallback
behaviour are tested with deterministic fakes and a fake ONNX runtime; real-
model accuracy must not be reported as passing until it is actually measured
on installed weights.
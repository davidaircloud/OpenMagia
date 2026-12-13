"""Concrete OPTIONAL local semantic adapter for Milestone 5 (M5).

This module is the BUNDLED, managed adapter requested by the native-review
P1 ("ship a concrete managed optional adapter with model-specific
preprocessing/tokenizer, local-weights selection and explicit
activation/removal path; missing weights must degrade honestly"). It
replaces the previous user-written skeleton in docs/SEMANTIC_SEARCH.md.

Model family (declared, not guessed at runtime): a CLIP-style dual
text+image ONNX export with

  * ``model.onnx`` exposing inputs ``input_ids`` (int64 [1, L]) and
    ``pixel_values`` (float32 rank-4 [1, 3, S, S], mean/std normalised), and
  * ``vocab.txt`` — a wordpiece vocabulary, one piece per line, including
    the special tokens ``[PAD] [UNK] [CLS] [SEP]``.

Joint-graph feed contract (round-13 native-review P1 fix): the declared
family is ONE graph with BOTH inputs required, so every ``session.run``
feeds BOTH inputs — the real modality plus a zero-filled tensor for the
unused tower (valid for independent dual-tower CLIP exports: the text
tower's output depends only on ``input_ids`` and vice versa). The embedding
output is selected by name (a name containing "text" is the text embedding;
otherwise declaration order, matching input order) and a batched
``[1, D]`` output row is accepted. Static declared shapes drive the
zero-fill sizes; a static ``S`` that disagrees with ``image_size`` is
rejected up front with an actionable message.

An optional ``adapter_config.json`` next to the weights may override
``image_size`` and ``max_len``.

Honest-degradation guarantees (all tested in tests/test_semantic_adapter.py):

  * Missing weights            -> WeightsNotFoundError listing the missing
    files and the install hint; NOTHING is downloaded, ever.
  * Missing runtime library    -> EmbedderLibraryNotFoundError with the
    pip hint; onnxruntime is imported lazily ONLY on explicit activation.
  * Wrong session input names  -> AdapterError before any embedding runs.
  * No network access: this module imports no HTTP stack; activation and
    embedding run with sockets blocked in the tests.

Activation / removal (explicit, process-local):

    import semantic_adapter, visual_index
    semantic_adapter.register_local_embedder("/path/to/weights")  # ACTIVATE
    visual_index.unregister_embedder()                            # REMOVE
"""
from __future__ import annotations

import json
import os
import re
import unicodedata

import visual_index

ADAPTER_NAME = "onnx-clip-wordpiece-local-v1"
DEFAULT_IMAGE_SIZE = 224
DEFAULT_MAX_LEN = 77
# CLIP ViT-B/32 normalisation constants (model-family specific).
CLIP_MEAN = (0.48145466, 0.4578275, 0.40821073)
CLIP_STD = (0.26862954, 0.26130258, 0.27577711)
REQUIRED_FILES = ("model.onnx", "vocab.txt")
SPECIAL_TOKENS = ("[PAD]", "[UNK]", "[CLS]", "[SEP]")

_PUNCT_RE = re.compile(r"[^0-9a-zà-ž\s'-]+", re.UNICODE)


class AdapterError(RuntimeError):
    """Base error for the local semantic adapter."""


class WeightsNotFoundError(AdapterError):
    """Local weights are missing/incomplete. Never triggers a download."""


class EmbedderLibraryNotFoundError(AdapterError):
    """The optional embedding runtime library is not installed."""


def _install_hint():
    return ("Install the optional dependencies yourself (the app never does "
            "this): python3 -m pip install onnxruntime, then download the "
            "model weights manually. See docs/SEMANTIC_SEARCH.md.")


def _redownload_hint():
    # For failures that happen AFTER onnxruntime loaded successfully, the
    # pip line is noise: the library is already installed there.
    return ("Re-download the model weights manually so the file matches the "
            "declared adapter family (see docs/SEMANTIC_SEARCH.md); the app "
            "never downloads anything.")


def _static_dim(shape, index, default):
    """Int value of a declared ONNX axis, or ``default`` when dynamic."""
    try:
        return int(shape[index])
    except (TypeError, ValueError, IndexError):
        return default


def _zero_tensor(shape):
    """Nested zero list for the given shape (zero-fill for the unused tower)."""
    if len(shape) == 1:
        return [0.0] * shape[0]
    return [_zero_tensor(shape[1:]) for _ in range(shape[0])]


def _nchw_batch(flat, size):
    """Reshape a flat channel-major NCHW list into a rank-4 [1, 3, S, S]
    nested list — the exact rank the declared graph requires."""
    plane = size * size
    return [[[[flat[c * plane + y * size + x] for x in range(size)]
              for y in range(size)] for c in range(3)]]


def _as_vector(value):
    """Coerce one session output to list[float]; accepts [D] or batched
    [1, D] (numpy arrays via tolist()). Deeper ranks are rejected loudly."""
    tolist = getattr(value, "tolist", None)
    if callable(tolist):
        value = tolist()
    if isinstance(value, (list, tuple)):
        if len(value) == 1 and isinstance(value[0], (list, tuple)):
            value = value[0]  # squeeze the single-row batch dimension
        if any(isinstance(x, (list, tuple)) for x in value):
            raise AdapterError(
                "unsupported embedding output rank: expected [D] or [1, D], "
                f"got a deeper nested value")
    try:
        return [float(x) for x in value]
    except TypeError as exc:
        raise AdapterError(f"unsupported embedding output value: {exc}")


class WordpieceTokenizer:
    """Minimal greedy-longest-match wordpiece tokenizer for the declared
    model family. Reads ``vocab.txt`` shipped with the weights; unknown
    words map to [UNK], sub-word continuations are prefixed with '##'
    (wordpiece convention), output is wrapped in [CLS] ... [SEP] and
    clamped to ``max_len`` (last position kept for [SEP])."""

    def __init__(self, vocab_path: str, max_len: int = DEFAULT_MAX_LEN):
        if not os.path.isfile(vocab_path):
            raise WeightsNotFoundError(
                f"tokenizer vocabulary not found: {vocab_path} — {_install_hint()}")
        self.max_len = int(max_len)
        self.vocab = {}
        with open(vocab_path, "r", encoding="utf-8") as fh:
            for line in fh:
                piece = line.rstrip("\n")
                if piece and piece not in self.vocab:
                    self.vocab[piece] = len(self.vocab)
        missing = [t for t in SPECIAL_TOKENS if t not in self.vocab]
        if missing:
            raise WeightsNotFoundError(
                f"vocab.txt lacks special tokens {missing}; the adapter's "
                "declared model family requires them")
        self.pad = self.vocab["[PAD]"]
        self.unk = self.vocab["[UNK]"]
        self.cls = self.vocab["[CLS]"]
        self.sep = self.vocab["[SEP]"]

    @staticmethod
    def normalize(text: str) -> str:
        text = unicodedata.normalize("NFKC", str(text)).lower()
        return re.sub(r"\s+", " ", _PUNCT_RE.sub(" ", text)).strip()

    def _word_pieces(self, word: str):
        pieces, start = [], 0
        while start < len(word):
            for end in range(len(word), start, -1):
                piece = word[start:end]
                if start > 0:
                    piece = "##" + piece
                if piece in self.vocab:
                    pieces.append(piece)
                    start = end
                    break
            else:  # no vocab match for the remaining suffix
                pieces.append("##UNK" if start > 0 and "##UNK" in self.vocab else "[UNK]")
                break
        return pieces

    def encode(self, text: str):
        ids = [self.cls]
        for word in self.normalize(text).split():
            for piece in self._word_pieces(word):
                ids.append(self.vocab.get(piece, self.unk))
        if self.max_len < 2:
            raise AdapterError("max_len must be >= 2 ([CLS], [SEP])")
        return ids[: self.max_len - 1] + [self.sep]


def preprocess_frame(pixels, w: int, h: int, size: int = DEFAULT_IMAGE_SIZE):
    """Pure-python frame preprocessing for the declared model family.

    ``pixels`` is RGB bytes (len == w*h*3). Downsamples to ``size``x``size``
    by area averaging (integer box sampling), scales to [0,1] and applies
    the CLIP mean/std per channel. Returns a FLAT NCHW list of length
    3*size*size (channel-major: all R rows, then G, then B)."""
    w, h, size = int(w), int(h), int(size)
    if w <= 0 or h <= 0:
        raise AdapterError("frame dimensions must be positive")
    if len(pixels) != w * h * 3:
        raise AdapterError(f"expected {w * h * 3} RGB bytes, got {len(pixels)}")
    out = [0.0] * (3 * size * size)
    # Integer box sampling: each output pixel averages its source box.
    for oy in range(size):
        y0, y1 = oy * h // size, max(oy * h // size + 1, (oy + 1) * h // size)
        for ox in range(size):
            x0, x1 = ox * w // size, max(ox * w // size + 1, (ox + 1) * w // size)
            acc_r = acc_g = acc_b = 0.0
            n = 0
            for sy in range(y0, y1):
                row = sy * w
                for sx in range(x0, x1):
                    base = (row + sx) * 3
                    acc_r += pixels[base]
                    acc_g += pixels[base + 1]
                    acc_b += pixels[base + 2]
                    n += 1
            if n:
                idx = oy * size + ox
                out[idx] = (acc_r / n / 255.0 - CLIP_MEAN[0]) / CLIP_STD[0]
                out[size * size + idx] = (acc_g / n / 255.0 - CLIP_MEAN[1]) / CLIP_STD[1]
                out[2 * size * size + idx] = (acc_b / n / 255.0 - CLIP_MEAN[2]) / CLIP_STD[2]
    return out


class OnnxLocalEmbedder:
    """Bundled optional embedder: CLIP-style ONNX export + wordpiece text.

    Constructing with a weights directory validates the LOCAL files only
    (no library import, no session). The onnxruntime session is created
    lazily on first use so a merely-constructed embedder is cheap."""

    def __init__(self, weights_dir: str, providers=("CPUExecutionProvider",)):
        if not weights_dir or not os.path.isdir(weights_dir):
            raise WeightsNotFoundError(
                f"weights directory not found: {weights_dir!r} — {_install_hint()}")
        missing = [f for f in REQUIRED_FILES
                   if not os.path.isfile(os.path.join(weights_dir, f))]
        if missing:
            raise WeightsNotFoundError(
                f"weights directory {weights_dir!r} is missing {missing} — "
                + _install_hint())
        self.weights_dir = weights_dir
        self.providers = tuple(providers)
        self.image_size = DEFAULT_IMAGE_SIZE
        self.max_len = DEFAULT_MAX_LEN
        config_path = os.path.join(weights_dir, "adapter_config.json")
        if os.path.isfile(config_path):
            with open(config_path, "r", encoding="utf-8") as fh:
                cfg = json.load(fh)
            self.image_size = int(cfg.get("image_size", DEFAULT_IMAGE_SIZE))
            self.max_len = int(cfg.get("max_len", DEFAULT_MAX_LEN))
        self._tokenizer = None
        self._session = None
        # Filled by _ensure_runtime from the session's declared metadata.
        self._static_pixel_h = None
        self._static_text_len = None
        self._text_output = None
        self._image_output = None

    # -- lazy, explicitly-activated runtime ------------------------------
    def _ensure_runtime(self):
        if self._session is None:
            try:
                import onnxruntime  # optional; imported ONLY on activation
            except ImportError as exc:
                raise EmbedderLibraryNotFoundError(
                    "onnxruntime is not installed — " + _install_hint()) from exc
            try:
                self._session = onnxruntime.InferenceSession(
                    os.path.join(self.weights_dir, "model.onnx"),
                    providers=list(self.providers))
            except EmbedderLibraryNotFoundError:
                raise
            except Exception as exc:
                # A corrupt/incompatible model.onnx surfaces here as a raw
                # library error (e.g. protobuf InvalidArgument); wrap it so
                # the honest-degradation contract stays the declared family.
                # onnxruntime loaded fine in this branch, so the remedy is a
                # re-download, NOT a pip install (round-13 review note).
                raise AdapterError(
                    f"onnxruntime could not load {os.path.join(self.weights_dir, 'model.onnx')}: "
                    f"{exc} — the file does not match the declared adapter family "
                    "(CLIP-style ONNX export with input_ids + pixel_values). "
                    + _redownload_hint()) from exc
            inputs = {}
            for spec in self._session.get_inputs():
                shape = list(getattr(spec, "shape", None) or [])
                inputs[getattr(spec, "name", None)] = shape
            names = set(inputs)
            if not {"input_ids", "pixel_values"} <= names:
                raise AdapterError(
                    f"model.onnx inputs {sorted(str(n) for n in names)} do not "
                    "match the declared adapter family (needs input_ids + "
                    "pixel_values)")
            # Validate the declared tensor ranks BEFORE any embedding runs:
            # input_ids must be rank-2 [batch, L], pixel_values rank-4
            # [batch, 3, S, S] (the native-round12 P1: a flat [1, 3, S*S]
            # feed cannot satisfy a real rank-4 graph).
            if len(inputs["input_ids"]) != 2:
                raise AdapterError(
                    f"model.onnx input_ids has declared rank "
                    f"{len(inputs['input_ids'])} ({inputs['input_ids']}), "
                    "expected rank-2 [batch, seq]")
            if len(inputs["pixel_values"]) != 4:
                raise AdapterError(
                    f"model.onnx pixel_values has declared rank "
                    f"{len(inputs['pixel_values'])} ({inputs['pixel_values']}), "
                    "expected rank-4 [batch, 3, H, W]")
            # Static shapes drive the zero-fill sizes for the joint feed;
            # dynamic axes stay None (no invented defaults).
            self._static_pixel_h = _static_dim(inputs["pixel_values"], 2, None)
            self._static_text_len = _static_dim(inputs["input_ids"], 1, None)
            # Output selection: prefer a name containing 'text' for the text
            # role; otherwise declaration order (matching input order). A
            # single output serves both roles (single-embedding exports).
            self._text_output = self._image_output = None
            get_outputs = getattr(self._session, "get_outputs", None)
            if callable(get_outputs):
                outputs = [getattr(o, "name", None) for o in get_outputs()]
                if outputs:
                    text_idx = next(
                        (k for k, n in enumerate(outputs)
                         if n and "text" in str(n).lower()), 0)
                    self._text_output = outputs[text_idx]
                    others = [n for k, n in enumerate(outputs) if k != text_idx]
                    self._image_output = others[0] if others else self._text_output
        if self._tokenizer is None:
            self._tokenizer = WordpieceTokenizer(
                os.path.join(self.weights_dir, "vocab.txt"), max_len=self.max_len)
        return self._session

    def _run(self, feeds, role):
        """Feed the JOINT graph (all declared inputs) and return one float
        vector from the role-selected output."""
        output_name = self._text_output if role == "text" else self._image_output
        results = self._session.run(
            [output_name] if output_name is not None else None, feeds)
        if not results:
            raise AdapterError(
                f"model.onnx returned no output for role {role!r}")
        return _as_vector(results[0])

    def warmup(self):
        """Force the library/session/tokenizer checks up front so explicit
        activation fails honestly instead of at first search."""
        self._ensure_runtime()
        return self

    def embed_text(self, text):
        self._ensure_runtime()
        ids = self._tokenizer.encode(text)
        # Joint contract: BOTH inputs are always fed. The image tower gets a
        # zero-filled rank-4 tensor (harmless for independent dual-tower CLIP
        # graphs; the text output depends only on input_ids).
        s = getattr(self, "_static_pixel_h", None) or self.image_size
        feeds = {
            "input_ids": [[int(i) for i in ids]],
            "pixel_values": _zero_tensor([1, 3, s, s]),
        }
        return self._run(feeds, "text")

    def embed_frame(self, pixels, w, h):
        self._ensure_runtime()
        s = self.image_size
        declared_h = getattr(self, "_static_pixel_h", None)
        if declared_h is not None and declared_h != s:
            raise AdapterError(
                f"model.onnx declares pixel_values H={declared_h} but the "
                f"adapter would feed S={s}; set image_size={declared_h} in "
                "adapter_config.json next to the weights")
        flat = preprocess_frame(pixels, w, h, size=s)
        # Joint contract: BOTH inputs are always fed. The text tower gets
        # [PAD]-filled ids at the declared (or default) length.
        text_len = getattr(self, "_static_text_len", None) or self.max_len
        feeds = {
            "pixel_values": _nchw_batch(flat, s),
            "input_ids": [[self._tokenizer.pad] * text_len],
        }
        return self._run(feeds, "image")

    def as_embedder(self):
        """visual_index-compatible embedder dict with an honest identity tag."""
        return {
            "name": f"{ADAPTER_NAME}({os.path.basename(os.path.normpath(self.weights_dir))})",
            "embed_frame": self.embed_frame,
            "embed_text": self.embed_text,
        }


def register_local_embedder(weights_dir, providers=("CPUExecutionProvider",)):
    """EXPLICIT activation path: validate local weights, create the runtime
    session (fail-fast) and register the embedder with visual_index.

    Returns the registered identity tag. Raises WeightsNotFoundError /
    EmbedderLibraryNotFoundError / AdapterError with actionable messages;
    never downloads anything."""
    embedder = OnnxLocalEmbedder(weights_dir, providers=providers).warmup()
    visual_index.register_embedder(embedder.as_embedder())
    return visual_index.embedder_name()


def deactivate_local_embedder():
    """EXPLICIT removal path: the histogram channel becomes the default."""
    visual_index.unregister_embedder()

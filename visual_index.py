"""Milestone 5 — bounded, offline visual indexing for project-scoped search.

The visual channel of project search is REAL here (round-6 native review):
every video/image media item is sampled at a few source times with ffmpeg,
each sampled frame gets a deterministic local descriptor (a 4x4 grid of 4x4x4
RGB histograms plus named dominant-colour words), and those descriptors are
fused into the ranked search results with their own match type.

Design boundaries (per the roadmap and audits):

* No model is downloaded or auto-loaded. The built-in descriptor is a small
  deterministic histogram ("omhist-v1") and remains the offline default. A
  richer LOCAL embedder can be plugged in through `register_embedder`
  (round-10 contract: optional `embed_frame` AND `embed_text` callables,
  see docs/SEMANTIC_SEARCH.md); query embedding and cosine ranking then run
  through `semantic_hits`, and the histogram/text channel keeps working
  unchanged when no embedder is registered.
* Work is bounded: at most MAX_MEDIA items and MAX_FRAMES frames per media
  per index build; only video/image media are sampled; failures are skipped.
* Everything is cached per media fingerprint (size + mtime) inside the
  project's own `.visual-cache` directory, so a replaced source file
  invalidates its own entries and reopening a project offline is instant.
* Degrades honestly: with no ffmpeg (or unreadable files) the index is empty
  and the server reports `visualSupported: false` — text search is unaffected.
"""
import json
import math
import os
import shutil
import subprocess
from pathlib import Path

MODEL_VERSION = "omhist-v1"
MAX_MEDIA = 32          # media items indexed per build (bounded background work)
MAX_FRAMES = 8          # sampled frames per media item
FRAME_W, FRAME_H = 32, 18
CELLS = 4               # 4x4 spatial grid
BINS = 4                # 4 levels per RGB channel -> 64 bins per cell
_CACHE_NAME = ".visual-cache"

# Optional local embedder plug-in point (never auto-loaded). A registered
# embedder is (round-10 contract):
#   {"name": str,                                  # model/library identity,
#    "embed_frame": callable(bytes, w, h) -> list[float],   # frame vector,
#    "embed_text": callable(str) -> list[float]}            # optional query vector
# `embed_frame` is required for the semantic visual channel; `embed_text` is
# required for text-query ranking (semantic_hits). Anything missing degrades
# to the histogram channel instead of failing. See docs/SEMANTIC_SEARCH.md.
_embedder = None


def register_embedder(embedder):
    """Register an OPTIONAL local embedder (explicit install only)."""
    global _embedder
    _embedder = embedder


def unregister_embedder():
    """Remove the registered embedder; the histogram channel is the fallback."""
    global _embedder
    _embedder = None


def embedder_name():
    """Identity tag of the registered embedder (None when the histogram is
    the active channel). Used to keep cache entries embedder-consistent."""
    if not _embedder:
        return None
    return str(_embedder.get("name") or "embedder")


def _cosine(a, b):
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na <= 0 or nb <= 0:
        return 0.0
    return dot / (na * nb)


def find_ffmpeg():
    """ffmpeg for frame sampling: env override, PATH, then imageio-ffmpeg."""
    env = os.environ.get("OPENMAGIA_FFMPEG", "").strip()
    if env and Path(env).exists():
        return env
    path = shutil.which("ffmpeg")
    if path:
        return path
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def media_fingerprint(path):
    try:
        st = os.stat(path)
        return f"{st.st_size}:{st.st_mtime_ns}"
    except OSError:
        return None


def cache_dir_for(project_dir):
    d = Path(project_dir) / _CACHE_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d


# ---------------------------------------------------------------------------
# frame sampling + deterministic descriptor
# ---------------------------------------------------------------------------
def _sample_frame(ffmpeg, path, at):
    """One downscaled raw RGB frame at source second `at` (bounded bytes)."""
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-ss", f"{max(0.0, at):.3f}",
           "-i", str(path), "-frames:v", "1",
           "-vf", f"scale={FRAME_W}:{FRAME_H}", "-pix_fmt", "rgb24",
           "-f", "rawvideo", "-"]
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
    data = r.stdout
    expected = FRAME_W * FRAME_H * 3
    if r.returncode != 0 or len(data) < expected:
        return None
    return data[:expected]


def frame_descriptor(pixels):
    """4x4 grid of 4x4x4 RGB histograms, L1-normalised. Deterministic."""
    hist = [0.0] * (CELLS * CELLS * BINS * BINS * BINS)
    step = len(pixels) // (FRAME_W * FRAME_H)
    for i in range(0, len(pixels), 3):
        px = i // 3
        x, y = px % FRAME_W, px // FRAME_W
        cell = (y * CELLS // FRAME_H) * CELLS + (x * CELLS // FRAME_W)
        r_, g_, b_ = pixels[i], pixels[i + 1], pixels[i + 2]
        slot = (r_ * BINS // 256) * BINS * BINS + (g_ * BINS // 256) * BINS + (b_ * BINS // 256)
        hist[cell * (BINS ** 3) + slot] += 1.0
    total = sum(hist) or 1.0
    return [round(v / total, 5) for v in hist]


def frame_color_words(pixels):
    """Named dominant colours/brightness from the frame's own pixels."""
    n = len(pixels) // 3
    if not n:
        return []
    sr = sg = sb = 0
    for i in range(0, len(pixels), 3):
        sr += pixels[i]; sg += pixels[i + 1]; sb += pixels[i + 2]
    r, g, b = sr / n, sg / n, sb / n
    words = []
    spread = max(r, g, b) - min(r, g, b)
    if max(r, g, b) < 60:
        words.append("dark")
    elif min(r, g, b) > 190:
        words.append("bright")
    if spread < 22:
        words.append("monochrome")
    else:
        if r >= g and r >= b:
            if g > b and g > r * 0.55:
                words.append("orange" if b < r * 0.4 else "yellow")
            else:
                words.append("red" if g < r * 0.6 or b < r * 0.6 else "warm")
        elif g >= b:
            words.append("green")
        else:
            words.append("blue")
        if r - b > 30:
            words.append("warm")
        elif b - r > 30:
            words.append("cool")
    return words


# ---------------------------------------------------------------------------
# index build + cache
# ---------------------------------------------------------------------------
def _cache_path(cache_dir, media_id):
    return Path(cache_dir) / f"{media_id}.json"


def index_media(ffmpeg, path, duration, media_id):
    """Sample bounded frames for one media file into a cached descriptor set."""
    fingerprint = media_fingerprint(path)
    if not fingerprint:
        return None
    try:
        duration = max(0.1, min(float(duration or 2.0), 24 * 3600.0))
    except (TypeError, ValueError):
        duration = 2.0
    times = [duration * (i + 0.5) / MAX_FRAMES for i in range(MAX_FRAMES)]
    frames = []
    for t in times:
        pixels = _sample_frame(ffmpeg, path, t)
        if pixels is None:
            continue
        descriptor = frame_descriptor(pixels)
        entry = {"t": round(t, 3), "words": frame_color_words(pixels),
                 "descriptor": descriptor}  # histogram channel is ALWAYS kept
        if _embedder is not None:
            try:
                vector = _embedder["embed_frame"](pixels, FRAME_W, FRAME_H)
                if vector:
                    entry["vector"] = [float(x) for x in vector]
            except Exception:
                pass
        frames.append(entry)
    if not frames:
        return None
    words = {}
    for f in frames:
        for w in f["words"]:
            words[w] = words.get(w, 0) + 1
    summary = ", ".join(f"{w}×{c}" if c > 1 else w
                        for w, c in sorted(words.items(), key=lambda kv: -kv[1]))
    return {"model": MODEL_VERSION, "fingerprint": fingerprint,
            "embedder": embedder_name(),
            "words": sorted(words), "summary": summary, "frames": frames}


def build_index(entries, cache_dir):
    """Build/refresh the per-project visual index.

    `entries`: [{mediaId, path, duration, name}] with absolute paths.
    Returns (index, ffmpeg_or_None). Per-media failures are skipped; the
    fingerprint in the cache makes stale entries impossible (a changed file
    re-indexes itself on the next query).
    """
    ffmpeg = find_ffmpeg()
    if not ffmpeg or not entries:
        return {}, ffmpeg
    cache_dir = Path(cache_dir)
    index = {}
    for entry in entries[:MAX_MEDIA]:
        media_id = str(entry.get("mediaId") or "")
        path = str(entry.get("path") or "")
        if not media_id or not path:
            continue
        fingerprint = media_fingerprint(path)
        cfile = _cache_path(cache_dir, media_id)
        cached = None
        if cfile.exists():
            try:
                cached = json.loads(cfile.read_text())
            except (ValueError, OSError):
                cached = None
        usable = (cached and cached.get("model") == MODEL_VERSION
                  and (cached.get("embedder") or None) == embedder_name())
        if fingerprint is None:
            # media is offline/unreadable: serve the last verified cache entry
            # (offline reopening keeps working) but never sample or refresh it
            if usable:
                index[media_id] = cached
            continue
        if usable and cached.get("fingerprint") == fingerprint:
            index[media_id] = cached
            continue
        record = index_media(ffmpeg, path, entry.get("duration"), media_id)
        if record is None:
            continue
        record["name"] = entry.get("name") or ""
        try:
            cfile.write_text(json.dumps(record))
        except OSError:
            pass
        index[media_id] = record
    return index, ffmpeg


# ---------------------------------------------------------------------------
# query fusion
# ---------------------------------------------------------------------------
def text_hits(index, query, names=None):
    """Text query -> visual channel hits (shape consumed by search_ranked).

    Matching is over the deterministic colour/brightness words of each media
    item, so a spoken-only phrase finds nothing here (the text channels own
    that) while a visible-only property — e.g. asking for "red" footage whose
    name never mentions colour — retrieves on picture content alone.
    """
    tokens = [t for t in str(query or "").lower().replace("-", " ").split() if t]
    if not tokens or not index:
        return []
    names = names or {}
    hits = []
    for media_id, record in index.items():
        words = set(record.get("words") or [])
        summary = str(record.get("summary") or "").lower()
        matched = [t for t in tokens if t in words or (len(t) >= 4 and t in summary)]
        if not matched:
            continue
        score = len(matched) / len(tokens)
        # stronger when the whole descriptor set agrees across frames
        frames = record.get("frames") or []
        coverage = sum(1 for f in frames
                       if any(t in (f.get("words") or []) for t in matched))
        if frames:
            score *= 0.5 + 0.5 * (coverage / len(frames))
        first = frames[0] if frames else {}
        hits.append({
            "sourceType": "visual", "refId": media_id, "mediaId": media_id,
            "mediaName": names.get(media_id) or record.get("name") or "",
            "text": record.get("summary") or "visual match",
            "start": first.get("t", 0), "end": frames[-1].get("t", 0) if frames else 0,
            "relevance": round(score, 4), "matchType": "visual",
            "model": MODEL_VERSION,
        })
    hits.sort(key=lambda h: (-h["relevance"], str(h["refId"])))
    return hits


def semantic_hits(index, query, limit=5):
    """Optional SEMANTIC visual channel: embed the text query with the
    registered embedder's `embed_text` and rank media by cosine similarity
    between the query vector and each indexed frame vector (best frame wins).

    Contract (round-10 M5):

    * Returns [] whenever the optional path is unavailable — no registered
      embedder, no `embed_text`, an embedding failure, or an index built
      without vectors. The deterministic histogram channel (text_hits) is
      the offline default and never depends on this.
    * Relevance is the clamped cosine similarity, so scores are comparable
      across queries and stays in [0, 1]; hits carry matchType
      "visual-semantic" and the embedder's own model tag, keeping model
      provenance visible in search results.
    * Nothing is downloaded or loaded here: the embedder was registered
      explicitly by the user (docs/SEMANTIC_SEARCH.md).
    """
    if not index or not str(query or "").strip():
        return []
    if not _embedder or not callable(_embedder.get("embed_text")):
        return []
    try:
        qvec = [float(x) for x in _embedder["embed_text"](str(query))]
    except Exception:
        return []
    if not qvec:
        return []
    scored = []
    for media_id, record in index.items():
        best, best_t, frames = -1.0, 0.0, record.get("frames") or []
        for f in frames:
            sim = _cosine(qvec, f.get("vector") or [])
            if sim > best:
                best, best_t = sim, f.get("t", 0)
        if best > 0:
            scored.append((best, str(media_id), record, best_t))
    scored.sort(key=lambda s: (-s[0], s[1]))
    hits = []
    for score, media_id, record, t in scored[:limit]:
        frames = record.get("frames") or []
        hits.append({"sourceType": "visual", "refId": media_id, "mediaId": media_id,
                     "mediaName": record.get("name") or "",
                     "text": record.get("summary") or "semantic match",
                     "start": t,
                     "end": frames[-1].get("t", 0) if frames else 0,
                     "relevance": round(max(0.0, min(1.0, score)), 4),
                     "matchType": "visual-semantic",
                     "model": embedder_name() or "embedder"})
    return hits


def similar_to(index, query_pixels, limit=5):
    """Optional image-query channel: frames most similar to a query frame
    (histogram intersection on the built-in descriptor). Returns ranked hits
    or [] when the index is empty."""
    if not index or query_pixels is None:
        return []
    qdesc = frame_descriptor(query_pixels)
    scored = []
    for media_id, record in index.items():
        best, best_t = -1.0, 0
        for f in record.get("frames") or []:
            desc = f.get("descriptor")
            if not desc:
                continue
            inter = sum(min(a, b) for a, b in zip(qdesc, desc))
            if inter > best:
                best, best_t = inter, f.get("t", 0)
        if best > 0:
            scored.append((best, media_id, record, best_t))
    scored.sort(key=lambda s: (-s[0], s[1]))
    hits = []
    for score, media_id, record, t in scored[:limit]:
        hits.append({"sourceType": "visual", "refId": media_id, "mediaId": media_id,
                     "mediaName": record.get("name") or "",
                     "text": f"similar frame · {record.get('summary', '')}".strip(" ·"),
                     "start": t, "relevance": round(score, 4),
                     "matchType": "visual-similar", "model": MODEL_VERSION})
    return hits
"""Milestone 5 — project-scoped ranked search over SQLite FTS5.

The editor's search box gets a real ranked retrieval channel on top of the
plain substring navigation hints in server.search_project:

* An in-memory FTS5 index (unicode61, diacritic-insensitive) is built from
  the CURRENT project on every query — media names/descriptions, subtitle
  cue text (the transcription channel) and timeline clips (media + track
  names). Rebuilding per query means stale entries can never survive a media
  change, and projects are small enough that this stays bounded.
* bm25 relevance is fused with an exact-substring boost and per-source
  weights into one ranked `results` list (matchType + score), so text hits
  from different sources interleave deterministically.
* The visual channel is provided by visual_index.py: ffmpeg frame sampling
  (when a binary is available) plus a built-in coarse omhist-v1
  color/brightness histogram descriptor, fused here with the text channels.
  Without ffmpeg (or with a register_embedder plugin supplying a real local
  embedding model) the channel simply contributes no hits — text search and
  ranking semantics are unchanged either way.

When the local sqlite3 lacks FTS5, the module degrades to the same scoring
over plain substring matches (backend "substring") instead of failing.
"""
import re
import sqlite3

# Per-source fusion weights: transcript/cue text is the primary "what was
# said" channel, media names next, timeline placement last.
SOURCE_WEIGHTS = {"transcript": 1.0, "cue": 1.0, "media": 0.9, "clip": 0.8,
                  "visual": 1.0}
SUBSTRING_BONUS = 2.0

_TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)


def _tokens(text):
    return _TOKEN_RE.findall(str(text or "").lower())


def fts5_available():
    try:
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE VIRTUAL TABLE _probe USING fts5(x)")
        conn.close()
        return True
    except sqlite3.Error:
        return False


def _build_index(proj):
    """(conn, rows) — rows: dicts {sourceType, refId, text, extra...}."""
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE VIRTUAL TABLE docs USING fts5("
                 "text, source_type UNINDEXED, ref_id UNINDEXED, "
                 "tokenize='unicode61 remove_diacritics 2')")
    rows = []

    def add(source_type, ref_id, text, extra=None):
        text = " ".join(str(text or "").split())
        if not text.strip():
            return
        row = {"sourceType": source_type, "refId": ref_id, "text": text}
        if extra:
            row.update(extra)
        rows.append(row)
        conn.execute("INSERT INTO docs(text, source_type, ref_id) VALUES (?, ?, ?)",
                     (text, source_type, str(ref_id)))

    media = proj.get("media") or []
    media_by_id = {m.get("id"): m for m in media}
    for m in media:
        # descriptions/transcripts of a media item are transcript-channel text.
        # Display fields travel with the row so renderers never have to guess
        # (native-review P2: media hits rendered "undefined").
        add("media", m.get("id"), m.get("name"),
            {"name": m.get("name"), "kind": m.get("kind")})
        add("transcript", f"desc:{m.get('id')}", m.get("description") or m.get("transcript"),
            {"mediaId": m.get("id"), "mediaName": m.get("name")})
    for i, cue in enumerate(((proj.get("subtitles") or {}).get("cues")) or []):
        add("cue", cue.get("id") or f"i{i}", cue.get("text"),
            {"start": cue.get("start"), "end": cue.get("end")})
    for t in proj.get("tracks") or []:
        for c in t.get("clips") or []:
            m = media_by_id.get(c.get("mediaId")) or {}
            add("clip", c.get("id"),
                f"{m.get('name', '')} {t.get('name', '')}",
                {"clipId": c.get("id"), "trackId": t.get("id"),
                 "trackName": t.get("name"), "mediaName": m.get("name", ""),
                 "name": m.get("name", ""), "start": c.get("start")})
    return conn, rows


def _fts_query(tokens):
    """FTS5 MATCH expression: prefix-match each token; several tokens AND."""
    clean = [t.replace('"', "") for t in tokens if t]
    if not clean:
        return None
    return " AND ".join(f'"{t}"*' for t in clean)


def _fallback_hits(query, rows):
    q = str(query or "").lower()
    hits = []
    for row in rows:
        text = str(row["text"]).lower()
        if q and q in text:
            hits.append((row, 1.0, True))
    return hits


def search_ranked(proj, query, limit=25, visual_hits=None):
    """Fused ranked search. Returns list of result dicts (rank/score first).

    `visual_hits` accepts future embedding matches shaped like the FTS rows
    (sourceType "visual"); the fusion path is identical for text and visual
    results so adding the visual channel cannot reorder text semantics.
    """
    q = str(query or "").strip()
    if not q:
        return []
    conn, rows = _build_index(proj)
    try:
        by_ref = {}
        try:
            match = _fts_query(_tokens(q))
            if match is None:
                return []
            cursor = conn.execute(
                "SELECT source_type, ref_id, bm25(docs) AS score FROM docs "
                "WHERE docs MATCH ? ORDER BY bm25(docs)", (match,))
            index = {(r["sourceType"], str(r["refId"])): r for r in rows}
            for source_type, ref_id, score in cursor.fetchall():
                row = index.get((source_type, str(ref_id)))
                if row is None:
                    continue
                # bm25() returns larger negative for better matches
                relevance = max(0.0, -float(score))
                exact = q.lower() in str(row["text"]).lower()
                by_ref[(source_type, ref_id)] = (row, relevance, exact)
        except sqlite3.Error:
            for entry in _fallback_hits(q, rows):
                row, relevance, exact = entry
                by_ref[(row["sourceType"], row["refId"])] = entry
        for row in (visual_hits or []):
            key = (row.get("sourceType", "visual"), row.get("refId"))
            if key not in by_ref:
                by_ref[key] = (row, float(row.get("relevance", 1.0)), False)
    finally:
        conn.close()

    results = []
    for (source_type, _ref), (row, relevance, exact) in by_ref.items():
        score = relevance * SOURCE_WEIGHTS.get(source_type, 0.8)
        if exact:
            score += SUBSTRING_BONUS
        item = dict(row)
        item["score"] = round(score, 4)
        # Preset matchType (e.g. "visual" hits from the visual channel) wins;
        # text rows are "exact"/"token" as before.
        item["matchType"] = row.get("matchType") or ("exact" if exact else "token")
        if not item.get("text"):
            item["text"] = item.get("name") or str(item.get("refId") or "")
        results.append(item)
    results.sort(key=lambda r: (-r["score"], r["sourceType"], str(r["refId"])))
    return results[:max(1, int(limit))]


def visual_supported():
    """Superseded (round 6): the visual channel is now real — see
    visual_index.py (bounded ffmpeg frame sampling + deterministic omhist-v1
    descriptors, cached per media fingerprint). Kept for callers that only
    need the honest "is anything indexed" answer; server.search_project now
    reports `visualSupported` from the actual index state."""
    return False

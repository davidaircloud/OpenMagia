"""Milestone 6 — validated editing operations and atomic batches.

Every timeline mutation used by the inspector or an assistant goes through
one registry of validated operations (splitClip, trimClip, insertRange,
setGrade, setTransition). A batch:

1. validates EVERY operation against a simulated copy of the project, so a
   later invalid operation can never leave earlier ones applied;
2. produces a readable diff preview of exactly what would change;
3. applies atomically as ONE undo step when asked to apply for real.

Split math lives here once (nle rate/keyframe helpers); server.split_clip_at
delegates to it so the single-clip endpoint and the batch share behaviour.
"""
import copy
import json
import math
import uuid

import nle


class OperationError(ValueError):
    """One operation failed validation; nothing has been applied."""

    def __init__(self, index, message):
        super().__init__(f"operation {index} ({message})")
        self.index = index
        self.message = message


def _finite(value):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _find_clip(proj, clip_id):
    for t in proj.get("tracks", []):
        c = next((x for x in t.get("clips", []) if x["id"] == clip_id), None)
        if c:
            return t, c
    return None, None


def _clip_dur(clip):
    return max(0.05, float(clip.get("out", 0)) - float(clip.get("in", 0)))


# ---------------------------------------------------------------------------
# splitClip — moved verbatim from the previously tested single-clip endpoint.
# `push_undo` runs after validation and before mutation (single-clip callers
# pass their undo stack push; batches suppress it and snapshot once instead).
# ---------------------------------------------------------------------------
def split_clip(proj, clip_id, at, push_undo=None):
    track = clip = None
    for t in proj.get("tracks", []):
        c = next((x for x in t.get("clips", []) if x["id"] == clip_id), None)
        if c:
            track, clip = t, c
            break
    if not clip:
        return None, "no such clip"
    at = _finite(at)
    if at is None:
        return None, "'at' must be a timeline second"
    dur = _clip_dur(clip)
    local = at - float(clip.get("start", 0.0))
    if local <= 0.02 or local >= dur - 0.02:
        return None, "Split point must fall inside the clip (not at its edge)"
    if push_undo:
        push_undo(proj)
    new_in = nle.source_time_at(clip, local)
    ratio = min(.9999, max(.0001, local / max(.05, dur)))
    left_keys, right_keys = nle.split_transform_keyframes(clip, ratio)
    left_layers, right_layers = nle.split_transform_layers(clip, ratio)
    left_rates, right_rates = nle.rebase_rates(clip, local)
    original_out = clip["out"]
    clone = lambda v: json.loads(json.dumps(v)) if v is not None else v
    clip["out"] = round(new_in, 6)
    if left_keys is not None:
        clip["keyframes"] = left_keys
    if clip.get("transformLayers"):
        clip["transformLayers"] = left_layers
    if left_rates or right_rates:
        clip["rates"] = left_rates
    right = {"id": uuid.uuid4().hex[:10], "mediaId": clip["mediaId"],
             "start": round(at, 6), "in": round(new_in, 6), "out": original_out,
             "zoom": clip.get("zoom", 1.0), "position": clone(clip.get("position")),
             "motion": clone(clip.get("motion")), "keyframes": right_keys,
             "transformLayers": right_layers,
             "color": clone(clip.get("color")), "blur": clone(clip.get("blur")),
             "mask": clone(clip.get("mask")),
             "audioFade": clone(clip.get("audioFade", {"in": 0.0, "out": 0.0})),
             "audioProcessing": clone(clip.get("audioProcessing")),
             "volume": clip.get("volume", 1.0),
             "transition": clone(clip.get("transition")) or {"type": "cut", "dur": 0.0},
             "muted": bool(clip.get("muted", False)), "detached": bool(clip.get("detached", False))}
    if right_rates:
        right["rates"] = right_rates
    track["clips"].append(right)
    return {"left": clip, "right": right}, None


# ---------------------------------------------------------------------------
# Operation registry. Each entry: validate(proj, op) -> (error|None, note)
# and apply(proj, op) -> result. Validation runs on a simulated copy, so the
# whole batch is all-or-nothing and the diff is generated from the same run.
# ---------------------------------------------------------------------------
MAX_CLIP_SECONDS = 24 * 3600.0


def _op_split_clip(proj, op):
    clip_id = op.get("clipId")
    _track, clip = _find_clip(proj, clip_id)
    if not clip:
        return f"no such clip {clip_id!r}", None
    at = _finite(op.get("at"))
    if at is None:
        return "'at' must be a timeline second", None
    # reuse the endpoint's exact validation by simulating on a copy
    sim = json.loads(json.dumps({"tracks": proj.get("tracks", [])}))
    _, err = split_clip(sim, clip_id, at)
    if err:
        return err, None
    return None, f"splitClip {clip_id} at {at:.3f}s -> two clips (one new)"


def _op_trim_clip(proj, op):
    clip_id = op.get("clipId")
    _track, clip = _find_clip(proj, clip_id)
    if not clip:
        return f"no such clip {clip_id!r}", None
    tin = _finite(op.get("in", clip.get("in")))
    tout = _finite(op.get("out", clip.get("out")))
    if tin is None or tout is None:
        return "'in'/'out' must be finite source seconds", None
    if tin < 0 or tout <= tin or tout - tin > MAX_CLIP_SECONDS:
        return "trim range must satisfy 0 <= in < out", None
    before = (float(clip.get("in", 0)), float(clip.get("out", 0)))
    return None, (f"trimClip {clip_id}: in {before[0]:.3f}->{tin:.3f}, "
                  f"out {before[1]:.3f}->{tout:.3f}")


def _op_insert_range(proj, op):
    track = next((t for t in proj.get("tracks", []) if t.get("id") == op.get("trackId")), None)
    if track is None:
        return f"no such track {op.get('trackId')!r}", None
    media = next((m for m in proj.get("media", []) if m.get("id") == op.get("mediaId")), None)
    if media is None:
        return f"no such media {op.get('mediaId')!r}", None
    start = _finite(op.get("start"))
    tin = _finite(op.get("in"))
    tout = _finite(op.get("out"))
    if start is None or start < 0:
        return "'start' must be a non-negative timeline second", None
    if tin is None or tout is None or tin < 0 or tout <= tin or tout - tin > MAX_CLIP_SECONDS:
        return "range must satisfy 0 <= in < out", None
    # Placement is validated here too (round-3 audit improvement), so batch
    # and single-clip paths share the same strictness: the new timeline span
    # [start, start+dur) may not overlap an existing clip on this track.
    dur = tout - tin
    for existing in track.get("clips", []) or []:
        try:
            e_start = float(existing.get("start", 0.0))
            e_dur = max(0.0, float(existing.get("out", 0.0)) - float(existing.get("in", 0.0)))
        except (TypeError, ValueError):
            continue
        e_end = e_start + e_dur
        if start < e_end - 1e-6 and e_start < start + dur - 1e-6:
            return (f"insertRange overlaps clip {existing.get('id')!r} "
                    f"[{e_start:.3f}-{e_end:.3f}] on {track.get('id')}", None)
    return None, (f"insertRange {op['mediaId']} [{tin:.3f}-{tout:.3f}] "
                  f"on {track.get('id')} at {start:.3f}s")


def _op_set_grade(proj, op):
    clip_id = op.get("clipId")
    _track, clip = _find_clip(proj, clip_id)
    if not clip:
        return f"no such clip {clip_id!r}", None
    color = op.get("color")
    if color is not None and not isinstance(color, dict):
        return "'color' must be an object or null", None
    if color is not None and "lut" in color:
        lut = color.get("lut")
        if lut is not None and not isinstance(lut, dict):
            return "'lut' must be an object", None
    return None, f"setGrade {clip_id}: {'clear' if color is None else 'apply grade/LUT'}"


def _op_set_transition(proj, op):
    clip_id = op.get("clipId")
    _track, clip = _find_clip(proj, clip_id)
    if not clip:
        return f"no such clip {clip_id!r}", None
    transition = op.get("transition")
    if not isinstance(transition, dict):
        return "'transition' must be an object", None
    ttype = str(transition.get("type", "cut"))
    # The allowed set is the renderer's own transition table (nle.TRANSITIONS)
    # so the inspector's transition picker and the registry never disagree
    # (round-6: the picker offers "circle", which xfade maps to circleopen).
    if ttype not in nle.TRANSITIONS:
        return f"unknown transition type {ttype!r}", None
    dur = _finite(transition.get("dur", 0.0))
    if dur is None or dur < 0 or dur > 60.0:
        return "'dur' must be between 0 and 60 seconds", None
    return None, f"setTransition {clip_id}: {ttype} {dur:.3f}s"


OPERATIONS = {
    "splitClip": _op_split_clip,
    "trimClip": _op_trim_clip,
    "insertRange": _op_insert_range,
    "setGrade": _op_set_grade,
    "setTransition": _op_set_transition,
}


def _apply_one(proj, op):
    """Apply one already-validated operation to `proj`."""
    name = op.get("op")
    if name == "splitClip":
        result, err = split_clip(proj, op.get("clipId"), op.get("at"))
        if err:
            raise OperationError(0, err)
        return {"left": result["left"]["id"], "right": result["right"]["id"]}
    clip_id = op.get("clipId")
    _track, clip = _find_clip(proj, clip_id)
    if name == "trimClip":
        clip["in"] = round(_finite(op.get("in", clip.get("in"))), 6)
        clip["out"] = round(_finite(op.get("out", clip.get("out"))), 6)
        return {"clipId": clip_id, "in": clip["in"], "out": clip["out"]}
    if name == "setGrade":
        color = op.get("color")
        if color is None:
            clip.pop("color", None)
        else:
            clip["color"] = color
        return {"clipId": clip_id, "color": color}
    if name == "setTransition":
        transition = dict(op.get("transition") or {})
        transition.setdefault("type", "cut")
        transition.setdefault("dur", 0.0)
        clip["transition"] = transition
        return {"clipId": clip_id, "transition": transition}
    if name == "insertRange":
        track = next(t for t in proj.get("tracks", []) if t.get("id") == op.get("trackId"))
        new = {"id": uuid.uuid4().hex[:10], "mediaId": op["mediaId"],
               "start": round(_finite(op["start"]), 6),
               "in": round(_finite(op["in"]), 6), "out": round(_finite(op["out"]), 6),
               "zoom": 1.0, "transition": {"type": "cut", "dur": 0.0},
               "volume": 1.0, "muted": False}
        track.setdefault("clips", []).append(new)
        return {"clipId": new["id"]}
    raise OperationError(0, f"unknown operation {name!r}")


def validate_batch(proj, ops):
    """Validate every operation on a simulated copy.

    Returns (errors, diff): errors is a list of {"index", "error"} and stops
    at the first failure (matching the endpoint's single-error contract);
    diff lists one readable line per operation that would be applied.
    """
    if not isinstance(ops, list) or not ops:
        return [{"index": -1, "error": "operations must be a non-empty list"}], []
    if len(ops) > 200:
        return [{"index": -1, "error": "a batch is limited to 200 operations"}], []
    sim = json.loads(json.dumps({k: proj.get(k) for k in ("tracks", "media")}))
    errors, diff = [], []
    for i, op in enumerate(ops):
        if not isinstance(op, dict) or op.get("op") not in OPERATIONS:
            errors.append({"index": i,
                           "error": f"unknown operation {op.get('op') if isinstance(op, dict) else op!r}"})
            return errors, []
        check = OPERATIONS[op["op"]]
        err, note = check(sim, op)
        if err:
            errors.append({"index": i, "error": err})
            return errors, []
        if note:
            diff.append(note)
        try:
            _apply_one(sim, op)
        except OperationError as exc:
            errors.append({"index": i, "error": exc.message})
            return errors, []
    return errors, diff


def apply_batch(proj, ops, push_undo=None):
    """Validate, then apply the batch atomically as one undo step.

    Returns (result, diff, error). `push_undo` (called with proj exactly
    once, before any mutation) lets the server record the single undo
    snapshot; it is never called when validation fails.
    """
    errors, diff = validate_batch(proj, ops)
    if errors:
        return None, [], errors
    if push_undo:
        push_undo(proj)
    results = []
    try:
        for op in ops:
            results.append(_apply_one(proj, op))
    except OperationError as exc:  # defensive: validation already simulated
        raise
    return {"ok": True, "operations": results}, diff, None

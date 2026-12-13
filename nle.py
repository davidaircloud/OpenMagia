#!/usr/bin/env python3
"""OpenMagia NLE — media probing, clip pre-rendering, and ffmpeg composition.

The timeline is a small non-linear edit: ordered tracks (video overlay tracks
plus one audio track), each holding clips that reference a media item with a
trim window [in, out], an optional zoom, and (on video) a transition into it.
Export pre-renders every clip to a normalized intermediate, then composes with
ffmpeg: xfade for base-track transitions, overlay for upper video tracks, and
acrossfade/amix for audio.
"""
import json
import math
import os
import re
import subprocess
import shutil
import time
from pathlib import Path

FPS = 24

# UI transition name -> (ffmpeg xfade transition, default seconds)
TRANSITIONS = {
    "cut":      ("fade", 0.0),
    "dissolve": ("dissolve", 0.5),
    "fade":     ("fade", 0.5),
    "wipe":     ("wipeleft", 0.5),
    "slide":    ("slideleft", 0.5),
    "circle":   ("circleopen", 0.5),
}


def run(cmd):
    return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def probe(path):
    """Return {duration, w, h, hasAudio, streams} for a media file.

    `streams` carries the ffprobe stream entries (including frame rates) so
    frame_interval can derive the real frame interval; both the ffprobe and
    the ffmpeg-stderr fallback return the same shape.
    """
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        r = run(["ffmpeg", "-hide_banner", "-i", str(path), "-f", "null", "-"])
        text = r.stderr or ""
        duration = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", text)
        video = re.search(r"Stream[^\n]*Video:[^\n]*?\b(\d{2,5})x(\d{2,5})\b", text)
        fps = re.search(r"Stream[^\n]*Video:[^\n]*?,\s*(\d+(?:\.\d+)?)\s+fps", text)
        has_audio = bool(re.search(r"Stream[^\n]*Audio:", text))
        seconds = ((int(duration.group(1)) * 60 + int(duration.group(2))) * 60 + float(duration.group(3))) if duration else 0.0
        streams = []
        if fps:
            # match the ffprobe payload shape so frame_interval finds the rate
            streams.append({"avg_frame_rate": "%g/1" % float(fps.group(1))})
        return {"duration": seconds, "w": int(video.group(1)) if video else 0,
                "h": int(video.group(2)) if video else 0, "hasAudio": has_audio,
                "streams": streams}
    r = run([ffprobe, "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=width,height,avg_frame_rate,r_frame_rate",
             "-show_entries", "format=duration",
             "-of", "json", str(path)])
    try:
        d = json.loads(r.stdout)
    except Exception:
        return {"duration": 0.0, "w": 0, "h": 0, "hasAudio": False, "streams": []}
    st = (d.get("streams") or [{}])[0]
    dur = float((d.get("format") or {}).get("duration") or 0)
    # audio presence
    a = run([ffprobe, "-v", "error", "-select_streams", "a:0",
             "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(path)])
    has_audio = "audio" in (a.stdout or "")
    return {"duration": dur, "w": int(st.get("width") or 0),
            "h": int(st.get("height") or 0), "hasAudio": has_audio,
            "streams": d.get("streams") or []}


def fit_generation_anchor(src, out, width, height):
    """Center-crop an opening frame to output geometry without stretching it."""
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    result = run(["ffmpeg", "-y", "-v", "error", "-i", str(src),
                  "-frames:v", "1", "-vf",
                  f"scale={int(width)}:{int(height)}:force_original_aspect_ratio=increase:flags=lanczos,"
                  f"crop={int(width)}:{int(height)},setsar=1",
                  "-update", "1", str(out)])
    if result.returncode != 0 or not out.is_file():
        raise RuntimeError("Could not prepare the opening frame without distorting its proportions.")
    return out


def frame_interval(info):
    """Estimated seconds between frames from a probe payload; 0.04 default.

    A fast forward seek can only emit the first frame at or after the seek
    time, so low-fps sources need the clamp margin to cover a whole frame
    interval or end-of-clip seeks write nothing.
    """
    for stream in (info or {}).get("streams") or []:
        for key in ("avg_frame_rate", "r_frame_rate"):
            try:
                num, den = (float(part) for part in str(stream.get(key) or "0/0").split("/", 1))
            except ValueError:
                continue
            if num > 0 and den > 0:
                interval = den / num
                if 0 < interval <= 10.0:  # ignore garbage rates below 0.1 fps
                    return interval
    return 0.04


def sample_thumb(src, out, t, max_w=320, q=3):
    """Extract the frame nearest source time `t` into a small JPEG.

    Returns the output Path on success, else None. The requested time is
    clamped to the last frame interval before the probed duration, and a
    fast-seek attempt that writes nothing (sparse or low-fps sources) is
    retried once with an accurate decode seek, so valid source times do
    not miss tiles.
    """
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    info = probe(src)
    dur = info.get("duration") or 0
    ts = 0.0
    if dur > 0:
        interval = frame_interval(info)
        ts = 0.0 if dur <= interval else max(0.0, min(float(t), dur - interval))
    cmd = ["ffmpeg", "-y", "-v", "error", "-ss", f"{ts:.3f}", "-i", str(src),
           "-frames:v", "1", "-vf", f"scale={max_w}:-2", "-q:v", str(q), str(out)]
    r = run(cmd)
    if r.returncode == 0 and out.exists():
        return out
    # Fallback for sources whose keyframe fast seek lands past the last
    # decodable frame and writes nothing. Near EOF a bounded -sseof seek keeps
    # the retry cheap (decode only a frame-interval-wide window before the
    # requested time instead of decoding the whole file from 0).
    if dur > 0 and ts >= dur - 1.0:
        interval = frame_interval(info)
        back = max(0.1, dur - ts + 2 * interval)
        cmd = ["ffmpeg", "-y", "-v", "error", "-sseof", f"-{back:.3f}", "-i", str(src),
               "-frames:v", "1", "-vf", f"scale={max_w}:-2", "-q:v", str(q), str(out)]
        r = run(cmd)
        if r.returncode == 0 and out.exists():
            return out
    # Mid-file fallback: accurate output seek (decode from start).
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(src),
           "-ss", f"{ts:.3f}", "-frames:v", "1",
           "-vf", f"scale={max_w}:-2", "-q:v", str(q), str(out)]
    r = run(cmd)
    if r.returncode != 0 or not out.exists():
        return None
    return out


def make_thumb(src, out, max_w=320):
    """Extract a single poster frame from a video to a small JPEG."""
    dur = probe(src).get("duration") or 0
    t = min(0.2, dur * 0.1) if dur > 0 else 0
    return sample_thumb(src, out, t, max_w, q=3)


def extract_frame(src, out, at="first"):
    """Extract one frame from a video to an image. at = "first" | "last" | seconds.
    Returns the output Path on success, else None."""
    src = Path(src); out = Path(out)
    dur = probe(src).get("duration") or 0
    if at == "last":
        # -sseof seeks from the end; most reliable way to grab the final frame
        # (a forward -ss can land past the last decodable frame and write nothing)
        cmd = ["ffmpeg", "-y", "-v", "error", "-sseof", "-0.1", "-i", str(src),
               "-frames:v", "1", "-update", "1", str(out)]
    else:
        if at == "first":
            t = 0.0
        else:
            try:
                t = max(0.0, min(float(at), max(0.0, dur - 0.04)))
            except (TypeError, ValueError):
                t = 0.0
            # Browser video holds the latest decoded frame until the next PTS.
            # Seeking FFmpeg directly to a time in that hold selects the next
            # stored frame instead, which is especially wrong for sparse/VFR
            # screen recordings. Resolve the visible frame's PTS first.
            ffprobe = shutil.which("ffprobe")
            if ffprobe:
                frames = run([ffprobe, "-v", "error", "-select_streams", "v:0",
                              "-show_entries", "frame=best_effort_timestamp_time",
                              "-of", "csv=p=0", str(src)])
                visible = []
                for line in (frames.stdout or "").splitlines():
                    try:
                        pts = float(line.strip().rstrip(","))
                    except (TypeError, ValueError):
                        continue
                    if pts <= t + 1e-6:
                        visible.append(pts)
                if visible:
                    t = max(visible)
        # Put -ss after the input for an accurate decoded-frame seek.  Fast
        # input seeking can stop at a neighbouring keyframe, which is visible
        # on screen recordings when a slide changes near the requested time.
        cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(src), "-ss", f"{t:.3f}",
               "-frames:v", "1", "-update", "1", str(out)]
    r = run(cmd)
    return out if (r.returncode == 0 and out.exists()) else None


def _is_image(path):
    return Path(path).suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".bmp")


def _image_motion_vf(clip, canvas):
    """ffmpeg -vf chain that reproduces the preview's pan-and-zoom (Ken Burns)
    motion for a still image, using the standard `zoompan` filter. Returns None
    if the clip has no motion (caller uses the static cover path).

    The image is first scaled to a 2x canvas cover frame (zoom headroom), then
    zoompan animates zoom + center over the clip's frames. Expressions use only
    + - * / ( ) so they never contain commas/colons that would break the
    filtergraph. Mirrors app.js motionState exactly."""
    motion = clip.get("motion") or {}
    mtype = motion.get("type")
    if not mtype or mtype == "none":
        return None
    W, H = canvas["width"], canvas["height"]
    bz = max(1.0, float(clip.get("zoom", 1.0)))  # motion only zooms in
    dur = max(0.05, float(clip["out"]) - float(clip["in"]))
    frames = max(1, int(round(dur * FPS)))
    # zoompan's output-frame counter is `on` (0 .. d-1), not `n`
    prog = f"on/{frames}"
    if mtype == "push-in":
        zeff = f"({bz})*(1+0.25*{prog})"; cx = "0.5"; cy = "0.5"
    elif mtype == "pull-out":
        zeff = f"({bz})*(1.25-0.25*{prog})"; cx = "0.5"; cy = "0.5"
    elif mtype == "pan-left":
        zeff = f"({bz})*1.3"; cx = f"(0.6-0.2*{prog})"; cy = "0.5"
    elif mtype == "pan-right":
        zeff = f"({bz})*1.3"; cx = f"(0.4+0.2*{prog})"; cy = "0.5"
    elif mtype == "pan-up":
        zeff = f"({bz})*1.3"; cx = "0.5"; cy = f"(0.6-0.2*{prog})"
    elif mtype == "pan-down":
        zeff = f"({bz})*1.3"; cx = "0.5"; cy = f"(0.4+0.2*{prog})"
    else:
        return None
    # zoompan input is the 2x cover frame (2W x 2H); center the (1/zeff) crop
    # window on (cx, cy)
    x = f"({cx})*{2 * W}-({W})/({zeff})"
    y = f"({cy})*{2 * H}-({H})/({zeff})"
    return [f"scale={2 * W}:{2 * H}:force_original_aspect_ratio=increase",
            f"crop={2 * W}:{2 * H}",
            f"zoompan=z='{zeff}':x='{x}':y='{y}':d={frames}:s={W}x{H}:fps={FPS}"]


def _transform_keyframe_vf(clip, canvas, still=False):
    """Render Inspector transform points for both preview and final export."""
    def layer_points(keyframes):
        if not keyframes or keyframes.get("enabled", True) is False:
            return []
        points = []
        raw = keyframes.get("points") or []
        if not raw and keyframes.get("start") and keyframes.get("end"):
            base = max(.1, float(clip.get("zoom", 1) or 1))
            raw = [{**keyframes[edge], "at": keyframes[edge].get("at", at),
                    "zoom": float(keyframes[edge].get("zoom", base)) / base}
                   for edge, at in (("start", 0), ("end", 1))]
        for point in raw:
            try:
                points.append({"at": max(0.0, min(1.0, float(point.get("at", 0)))),
                               "zoom": max(.1, float(point.get("zoom", 1))),
                               "x": max(0.0, min(1.0, float(point.get("x", .5)))),
                               "y": max(0.0, min(1.0, float(point.get("y", .5))))})
            except (TypeError, ValueError):
                continue
        return sorted(points, key=lambda point: point["at"])
    points = layer_points(clip.get("keyframes"))
    layers = [p for layer in clip.get("transformLayers") or [] if (p := layer_points(layer.get("keyframes")))]
    if not points and not layers:
        return None
    duration = max(.05, float(clip["out"]) - float(clip["in"]))
    frames = max(1, int(round(duration * FPS)))
    base_zoom = max(.1, float(clip.get("zoom", 1) or 1))

    def expression(points, key, multiplier=1.0):
        def value(point):
            return point[key] * multiplier
        tail = f"{value(points[-1]):.6f}"
        for index in range(len(points) - 2, -1, -1):
            left, right = points[index], points[index + 1]
            start = left["at"] * frames
            end = right["at"] * frames
            if end <= start + 1e-6:
                segment = f"{value(right):.6f}"
            else:
                progress = f"max(0,min(1,(on-{start:.6f})/{end-start:.6f}))"
                smooth = f"({progress})*({progress})*(3-2*({progress}))"
                segment = f"({value(left):.6f}+({value(right)-value(left):.6f})*({smooth}))"
            tail = f"if(lte(on,{end:.6f}),{segment},{tail})"
        return tail

    W, H = canvas["width"], canvas["height"]
    if points:
        zoom = expression(points, "zoom", base_zoom)
        center_x, center_y = expression(points, "x"), expression(points, "y")
    else:
        # Same preset values and time base as the browser's motionState.
        progress = f"on/{frames}"
        motion = (clip.get("motion") or {}).get("type", "none")
        zoom = str(base_zoom)
        center_x = center_y = "0.5"
        if motion == "push-in": zoom = f"{base_zoom}*(1+0.4*{progress})"
        elif motion == "pull-out": zoom = f"{base_zoom}*(1.4-0.4*{progress})"
        elif motion.startswith("pan-"):
            zoom = f"{base_zoom}*1.3"
            if motion == "pan-left": center_x = f"0.6-0.2*{progress}"
            elif motion == "pan-right": center_x = f"0.4+0.2*{progress}"
            elif motion == "pan-up": center_y = f"0.6-0.2*{progress}"
            elif motion == "pan-down": center_y = f"0.4+0.2*{progress}"
    for layer in layers:
        zoom = f"({zoom})*({expression(layer, 'zoom')})"
        center_x = f"({center_x})+({expression(layer, 'x')})-0.5"
        center_y = f"({center_y})+({expression(layer, 'y')})-0.5"
    center_x, center_y = f"max(0,min(1,{center_x}))", f"max(0,min(1,{center_y}))"
    x = f"({center_x})*{2*W}-{W}/({zoom})"
    y = f"({center_y})*{2*H}-{H}/({zoom})"
    return [f"scale={2*W}:{2*H}:force_original_aspect_ratio=increase", f"crop={2*W}:{2*H}",
            f"zoompan=z='{zoom}':x='{x}':y='{y}':d={frames if still else 1}:s={W}x{H}:fps={FPS}"]


def _color_vf(clip):
    """Native FFmpeg equivalent of the browser's non-destructive color panel."""
    c = clip.get("color") or {}
    if not c or c.get("enabled", True) is False:
        return []
    exposure = max(-2.0, min(2.0, float(c.get("exposure", 0))))
    contrast = max(.0, min(2.0, float(c.get("contrast", 1))))
    saturation = max(0.0, min(2.0, float(c.get("saturation", 1))))
    temperature = max(-1.0, min(1.0, float(c.get("temperature", 0))))
    tint = max(-1.0, min(1.0, float(c.get("tint", 0))))
    highlights = max(-1.0, min(1.0, float(c.get("highlights", 0))))
    shadows = max(-1.0, min(1.0, float(c.get("shadows", 0))))
    # eq provides deterministic exposure/contrast/saturation and tonal shaping.
    brightness = max(-1.0, min(1.0, (2 ** exposure - 1) * .35 + highlights * .08 + shadows * .05))
    gamma = max(.1, min(3.0, 1 + shadows * .22 - highlights * .12))
    filters = [f"eq=brightness={brightness:.4f}:contrast={contrast:.4f}:saturation={saturation:.4f}:gamma={gamma:.4f}"]
    if abs(temperature) > .001 or abs(tint) > .001:
        r = temperature * .12 + tint * .025
        g = tint * .10
        b = -temperature * .12 - tint * .025
        filters.append(f"colorbalance=rs={r:.4f}:gs={g:.4f}:bs={b:.4f}:rm={r:.4f}:gm={g:.4f}:bm={b:.4f}")
    return filters


# ---------------------------------------------------------------------------
# Milestone 3 — color pipeline: probe, input transforms, LUT assets, SDR/HDR.
#
# Explicit pipeline order (documented for review):
#   decode range -> input transform into the working space (Rec.709 SDR or
#   the documented HDR->SDR tone-map chain) -> exposure/white-balance grade
#   (_color_vf) -> LUT conversion+apply at chosen strength -> output transform.
# ---------------------------------------------------------------------------
import hashlib


class CubeError(ValueError):
    """Invalid or unsupported .cube LUT."""


# HDR (PQ/HLG) to SDR working space. Standard ffmpeg recipe: expand to linear
# light, tone-map with Hable, re-encode Rec.709. Used when an HDR source is
# previewed/exported without an HDR display or validated 10-bit path.
HDR_TO_SDR_VF = {
    "smpte2084": "zscale=transfer=linear:npl=1000,format=gbrpf32le,"
                 "zscale=prescale=penable=1,colorspace=bt2020nc=bt709,"
                 "tonemap=hable:desat=0:peak=100,"
                 "zscale=range=limited,format=yuv420p",
    "arib-std-b67": "zscale=trc=bt1886:trc_in=linear,format=gbrpf32le,"
                    "zscale=prescale=penable=1,colorspace=bt2020nc=bt709,"
                    "tonemap=hable:desat=0,zscale=range=limited,format=yuv420p",
}

# Input-transform registry for camera Log sources. The bundled profile is a
# documented exponential-response approximation (monotone, endpoints exact at
# black and white) that any measured camera curve can replace: drop a
# calibrated .cube into the project's luts/ and reference it as the input
# override. Physical camera validation needs real Log footage and a
# color-managed display; neither exists in this build environment, so the
# profile is shipped labeled as an approximation (see WORKLOG).
CAMERA_LOG_PROFILES = {
    "genlog": {"label": "Generic log (exp 2.2) -> Rec.709", "k": 2.2},
}


def probe_color(path):
    """Color metadata for one media file: {transfer, primaries, matrix,
    pixFmt, bits}. Empty dict when ffprobe is unavailable. Returns raw tag
    strings (e.g. 'smpte2084', 'bt709', 'unknown') so callers can decide."""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return {}
    r = run([ffprobe, "-v", "error", "-select_streams", "v:0",
             "-show_entries",
             "stream=color_transfer,color_primaries,color_space,pix_fmt,bits_per_raw_sample",
             "-of", "json", str(path)])
    try:
        st = (json.loads(r.stdout).get("streams") or [{}])[0]
    except Exception:
        return {}
    bits = st.get("bits_per_raw_sample")
    try:
        bits = int(bits) if bits not in (None, "N/A") else None
    except ValueError:
        bits = None
    return {"transfer": st.get("color_transfer") or "unknown",
            "primaries": st.get("color_primaries") or "unknown",
            "matrix": st.get("color_space") or "unknown",
            "pixFmt": st.get("pix_fmt") or "unknown", "bits": bits}


def parse_cube(text):
    """Parse and validate an Adobe/Resolve .cube 3D LUT.

    Supports TITLE, LUT_3D_SIZE, DOMAIN_MIN/DOMAIN_MAX and # comments.
    Raises CubeError for missing size, unsupported dimensions or malformed
    data. Returns {"size", "domainMin", "domainMax", "points"}.
    """
    size = None
    domain_min, domain_max = 0.0, 1.0
    data = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        head = parts[0].lower()
        if head == "title":
            continue
        if head == "lut_3d_size":
            try:
                size = int(float(parts[1]))
            except (IndexError, ValueError):
                raise CubeError("LUT_3D_SIZE must be an integer")
            continue
        if head == "domain_min":
            try:
                domain_min = float(parts[1])
            except (IndexError, ValueError):
                raise CubeError("DOMAIN_MIN must be numeric")
            continue
        if head == "domain_max":
            try:
                domain_max = float(parts[2] if len(parts) > 2 else parts[1])
            except (IndexError, ValueError):
                raise CubeError("DOMAIN_MAX must be numeric")
            continue
        if head in ("lut_1d_size", "lut_1d"):  # 1D LUTs are out of scope
            raise CubeError("only 3D LUTs (LUT_3D_SIZE) are supported")
        try:
            vals = [float(x) for x in parts[:3]]
        except ValueError:
            raise CubeError(f"malformed data row: {line[:60]}")
        if len(vals) < 3:
            raise CubeError(f"malformed data row: {line[:60]}")
        data.append(vals)
    if size is None:
        raise CubeError("missing LUT_3D_SIZE")
    if not (2 <= size <= 64):
        raise CubeError(f"LUT_3D_SIZE {size} outside the supported 2..64 range")
    if len(data) != size ** 3:
        raise CubeError(f"expected {size ** 3} entries for size {size}, found {len(data)}")
    if domain_max <= domain_min:
        raise CubeError("DOMAIN_MAX must exceed DOMAIN_MIN")
    return {"size": size, "domainMin": domain_min, "domainMax": domain_max,
            "points": len(data)}


def register_lut(project_root, source_path):
    """Validate a .cube, embed a project-relative hashed copy, return meta.

    The copy under <project>/luts/<sha256-12>.cube makes exports reproducible
    and independent of where the original file lived.
    """
    src = Path(source_path)
    text = src.read_text(errors="replace")
    meta = parse_cube(text)
    digest = hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()[:12]
    luts_dir = Path(project_root) / "luts"
    luts_dir.mkdir(parents=True, exist_ok=True)
    dest = luts_dir / f"{digest}.cube"
    if not dest.exists():
        dest.write_text(text)
    return {"file": f"luts/{dest.name}", "hash": digest, "size": meta["size"],
            "domainMin": meta["domainMin"], "domainMax": meta["domainMax"]}


def generate_log_cube(profile, path, size=17):
    """Write a documented camera-Log -> Rec.709 .cube from published curves.

    Applied to linearized RGB as a per-channel inverse-log plus Rec.709
    OETF, which is the documented approximation for the bundled profile.
    """
    if profile not in CAMERA_LOG_PROFILES:
        raise CubeError(f"no bundled profile {profile!r}")
    k = CAMERA_LOG_PROFILES[profile]["k"]
    denom = math.expm1(k)
    def inv_log(v):
        # monotone, inv_log(0)=0, inv_log(1)=1
        return math.expm1(k * v) / denom
    def oeta709(l):
        return 1.099 * l ** 0.45 - 0.099 if l >= 0.018 else 4.5 * l
    lines = [f'TITLE "{CAMERA_LOG_PROFILES[profile]["label"]}"',
             f"LUT_3D_SIZE {size}", "DOMAIN_MIN 0.0 0.0 0.0", "DOMAIN_MAX 1.0 1.0 1.0"]
    for b in range(size):
        for g in range(size):
            for r in range(size):
                v = [r / (size - 1), g / (size - 1), b / (size - 1)]
                out = [min(1.0, max(0.0, oeta709(inv_log(x)))) for x in v]
                lines.append("%.6f %.6f %.6f" % tuple(out))
    Path(path).write_text("\n".join(lines) + "\n")
    return Path(path)


def _clip_hdr_transfer(clip, media_info=None):
    """Effective HDR transfer for a clip: explicit override first, then the
    probed source tag. Returns None when the clip is SDR."""
    color = clip.get("color") or {}
    override = color.get("inputOverride")
    if override in HDR_TO_SDR_VF:
        return override
    if override == "slog2":
        return None  # handled as a Log cube, not a tone-map
    info = media_info or {}
    transfer = info.get("transfer")
    return transfer if transfer in HDR_TO_SDR_VF else None


def color_graph(clip, in_label, lut_abs=None, log_cube_abs=None):
    """Full color pipeline as one filter-graph fragment.

    Order: input transform (HDR tone-map or Log cube) -> grade (_color_vf) ->
    LUT apply at strength -> output transform. Returns
    (graph_text, out_label). graph_text is empty for a pass-through clip.
    """
    color = clip.get("color") or {}
    parts, cur = [], in_label
    if color.get("enabled", True) is False and not color.get("lut"):
        return "", in_label
    out_name = in_label.strip("[]") + "_color"
    # 1. input transform
    hdr = _clip_hdr_transfer(clip)
    if hdr:
        parts.append(f"{in_label}{HDR_TO_SDR_VF[hdr]}[{out_name}]")
        cur = f"[{out_name}]"
    elif (color.get("inputOverride") or "") in CAMERA_LOG_PROFILES:
        profile = color["inputOverride"]
        cube = Path(log_cube_abs) if log_cube_abs else Path("luts") / f"log-{profile}.cube"
        if not cube.exists():
            cube.parent.mkdir(parents=True, exist_ok=True)
            generate_log_cube(profile, cube)
        parts.append(f"{in_label}lut3d=file='{cube}':interp=trilinear[{out_name}]")
        cur = f"[{out_name}]"
    # 2. grade
    grade = _color_vf(clip)
    if grade:
        parts.append(f"{cur}{','.join(grade)}[{out_name}_grd]")
        cur = f"[{out_name}_grd]"
    # 3. LUT at strength (blend keeps the original beneath when partial)
    lut_meta = color.get("lut") or {}
    lut_file = lut_abs or (lut_meta.get("file") if lut_meta.get("file") else None)
    if lut_meta and lut_file:
        strength = max(0.0, min(1.0, float(lut_meta.get("strength", 1.0))))
        if strength <= 0:
            pass
        elif strength >= 0.999:
            parts.append(f"{cur}lut3d=file='{lut_file}':interp=trilinear[{out_name}_lut]")
            cur = f"[{out_name}_lut]"
        else:
            parts.append(f"{cur}split=2[{out_name}_sa][{out_name}_sb]")
            parts.append(f"[{out_name}_sb]lut3d=file='{lut_file}':interp=trilinear[{out_name}_sl]")
            parts.append(f"[{out_name}_sa][{out_name}_sl]blend=all_mode=normal:all_opacity={strength:.3f}[{out_name}_lut]")
            cur = f"[{out_name}_lut]"
    # 4. output transform (Rec.709 SDR delivery; HDR tagging is the export
    # gate's job, see hdr_export_support)
    parts.append(f"{cur}format=yuv420p[{out_name}_fin]")
    return ";".join(parts), f"[{out_name}_fin]"


_hdr_support_cache = {}


def hdr_export_support():
    """Is a validated 10-bit HDR encode path available in this ffmpeg?

    Native HDR export is only advertised when libx265 with 10-bit input is
    present AND zscale/tonemap filters exist for the SDR fallback. The result
    is cached; without it the server must refuse HDR export and tone-map.
    """
    if "state" in _hdr_support_cache:
        return dict(_hdr_support_cache["state"])
    r = run(["ffmpeg", "-hide_banner", "-h", "encoder=libx265"])
    hevc10 = r.returncode == 0 and "yuv420p10le" in (r.stdout or "")
    f = run(["ffmpeg", "-hide_banner", "-filters"])
    filters = f.stdout or ""
    tone_map_ok = " tonemap " in f" {filters} " and " zscale " in f" {filters} "
    state = {"hevc10bit": bool(hevc10), "toneMapFilters": bool(tone_map_ok),
             "reason": None if (hevc10 and tone_map_ok) else
             "HDR export needs an ffmpeg build with libx265 10-bit and "
             "zscale/tonemap filters; SDR tone-mapped export remains available."}
    _hdr_support_cache["state"] = state
    return dict(state)


def _blur_vf(clip):
    """Native blur matching the inspector's 0–40px Canvas blur control."""
    blur = clip.get("blur") or {}
    if not blur or blur.get("enabled", True) is False:
        return []
    amount = max(0.0, min(40.0, float(blur.get("amount", 0) or 0)))
    if amount < .05:
        return []
    radius = max(1, min(40, int(round(amount))))
    return [f"boxblur=luma_radius={radius}:luma_power=1:chroma_radius={max(1, radius//2)}:chroma_power=1"]


def _mask_condition(clip, canvas):
    """Return an FFmpeg geq expression for the inspector's normalized mask."""
    mask = clip.get("mask") or {}
    kind = str(mask.get("type") or "none")
    if mask.get("enabled", True) is False or kind == "none":
        return None
    W, H = canvas["width"], canvas["height"]
    cx = W * max(0.0, min(100.0, float(mask.get("x", 50)))) / 100.0
    cy = H * max(0.0, min(100.0, float(mask.get("y", 50)))) / 100.0
    mw = W * max(1.0, min(100.0, float(mask.get("width", 70)))) / 100.0
    mh = H * max(1.0, min(100.0, float(mask.get("height", 70)))) / 100.0
    if kind == "circle":
        rx = ry = max(1.0, min(mw, mh) / 2.0)
    else:
        rx, ry = max(1.0, mw / 2.0), max(1.0, mh / 2.0)
    if kind == "split":
        condition = f"lte(X,{cx:.6f})"
    elif kind == "cinematic":
        condition = f"gte(Y,{cy-ry:.6f})*lte(Y,{cy+ry:.6f})"
    elif kind == "diamond":
        condition = f"lte(abs((X-{cx:.6f})/{rx:.6f})+abs((Y-{cy:.6f})/{ry:.6f}),1)"
    elif kind == "heart":
        nx, ny = f"((X-{cx:.6f})/{rx:.6f})", f"(-1*(Y-{cy:.6f})/{ry:.6f})"
        condition = f"lte((({nx})^2+({ny})^2-1)^3-({nx})^2*({ny})^3,0)"
    elif kind == "star":
        nx, ny = f"((X-{cx:.6f})/{rx:.6f})", f"((Y-{cy:.6f})/{ry:.6f})"
        condition = f"lte(hypot({nx},{ny}),0.62+0.38*cos(5*atan2({ny},{nx})))"
    elif kind in ("ellipse", "circle"):
        condition = f"lte(((X-{cx:.6f})/{rx:.6f})^2+((Y-{cy:.6f})/{ry:.6f})^2,1)"
    else:
        condition = (f"gte(X,{cx-rx:.6f})*lte(X,{cx+rx:.6f})*"
                     f"gte(Y,{cy-ry:.6f})*lte(Y,{cy+ry:.6f})")
    return f"1-({condition})" if mask.get("invert", False) else condition


def _base_mask_vf(clip, canvas):
    condition = _mask_condition(clip, canvas)
    if not condition:
        return []
    return [f"geq=r='r(X,Y)*({condition})':g='g(X,Y)*({condition})':b='b(X,Y)*({condition})'"]


def _cover_vf(zoom, canvas):
    """Match canvas drawCover for a centered, static clip transform."""
    W, H = canvas["width"], canvas["height"]
    zoom = max(0.1, float(zoom or 1.0))
    filters = [f"scale={W}:{H}:force_original_aspect_ratio=increase", f"crop={W}:{H}"]
    if abs(zoom - 1.0) < 0.0001:
        return filters
    zw = max(2, int(round(W * zoom)) // 2 * 2)
    zh = max(2, int(round(H * zoom)) // 2 * 2)
    filters.append(f"scale={zw}:{zh}")
    if zoom > 1.0:
        filters.append(f"crop={W}:{H}:(iw-{W})/2:(ih-{H})/2")
    else:
        filters.append(f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:black")
    return filters


def _atempo_chain(rate):
    """Pitch-preserving tempo filters covering ffmpeg's 0.5..2 per-instance
    limit. rate is source-seconds per timeline-second (playback speed)."""
    speed = max(0.05, min(20.0, float(rate)))
    chain = []
    while speed > 2.0:
        chain.append(f"atempo={2.0:.6f}")
        speed /= 2.0
    while speed < 0.5:
        chain.append(f"atempo={0.5:.6f}")
        speed /= 0.5
    chain.append(f"atempo={speed:.6f}")
    return chain


def _rate_warp_complex(clip, stream_in="0:v", label="mapped"):
    """ffmpeg filter graph that renders the clip's rate curve as bounded
    constant-rate segments and concatenates them on the timeline.

    Returns (graph_prefix, final_label). Each segment trims the source range
    the curve consumes and rescales its timestamps to the authored timeline
    length, so the exported clip matches the preview mapping exactly.
    """
    dur = max(0.04, float(clip["out"]) - float(clip["in"]))
    segments = rate_segments(clip)
    split_src = "asplit" if stream_in.endswith(":a") else "split"
    parts = [f"[{stream_in}]{split_src}={len(segments)}" +
             "".join(f"[rs{i}]" for i in range(len(segments)))]
    labels = []
    for i, (t0, t1, rate) in enumerate(segments):
        s0 = source_time_at(clip, float(clip["start"]) + t0)
        s1 = source_time_at(clip, float(clip["start"]) + t1)
        s1 = max(s1, s0 + 1e-4)
        factor = (t1 - t0) / (s1 - s0)
        if stream_in.endswith(":a"):
            chain = [f"atrim=start={s0:.6f}:end={s1:.6f}", "asetpts=PTS-STARTPTS"]
            chain.extend(_atempo_chain(1.0 / factor if factor else 1.0))
        else:
            chain = [f"trim=start={s0:.6f}:end={s1:.6f}",
                     f"setpts=(PTS-STARTPTS)*{factor:.6f}", "setsar=1"]
        parts.append(f"[rs{i}]{','.join(chain)}[ws{i}]")
        labels.append(f"[ws{i}]")
    is_audio = stream_in.endswith(":a")
    parts.append("".join(labels) +
                 f"concat=n={len(segments)}:v={0 if is_audio else 1}:a={1 if is_audio else 0}[{label}]")
    return ";".join(parts), label


def render_video_pre(clip, media, canvas, outdir, mode="cover"):
    """Render one video-track clip to a normalized intermediate mp4.

    mode "cover"   (base track): fill the canvas, zoom scales up + crops center.
    mode "contain" (overlays):   picture-in-picture — width = canvas*zoom, height
                                 proportional, centered by the overlay filter.
    Freeze (image) media is looped for the clip duration.
    """
    out = Path(outdir) / f"{clip['id']}.mp4"
    dur = max(0.04, float(clip["out"]) - float(clip["in"]))
    W, H = canvas["width"], canvas["height"]
    zoom = max(0.1, float(clip.get("zoom", 1.0)))
    src = media["src"]

    if mode == "contain":
        # PiP: width scales with zoom, height keeps aspect (even dimension)
        scale = f"scale=w='ceil(iw*max({W}/iw,{H}/ih)*{zoom:.9f}/2)*2':h='ceil(ih*max({W}/iw,{H}/ih)*{zoom:.9f}/2)*2'"
        tail = [f"fps={FPS}", "setsar=1", "format=yuv420p"]
    else:
        # First make the plain cover frame, then apply the user's zoom to that
        # frame. Scaling and cropping at the same enlarged size cancels zoom;
        # this order matches the browser canvas compositor instead.
        scale = ",".join(_cover_vf(zoom, canvas))
        tail = [f"fps={FPS}", "setsar=1", "format=yuv420p"]

    if _is_image(src):
        mvf = (_transform_keyframe_vf(clip, canvas, still=True) or _image_motion_vf(clip, canvas)) if mode == "cover" else None
        if mvf:
            # motion: feed a single frame; zoompan emits the whole clip (d frames)
            vf = mvf + _color_vf(clip) + _blur_vf(clip) + _position_vf(clip, canvas) + _base_mask_vf(clip, canvas) + tail
            cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(src),
                   "-vf", ",".join(vf),
                   "-c:v", "libx264", "-crf", "18", "-preset", "veryfast",
                   "-pix_fmt", "yuv420p", str(out)]
        else:
            vf = [scale] + _color_vf(clip) + _blur_vf(clip) + (_position_vf(clip, canvas) if mode == "cover" else []) + (_base_mask_vf(clip, canvas) if mode == "cover" else []) + tail
            cmd = ["ffmpeg", "-y", "-v", "error", "-loop", "1", "-i", str(src),
                   "-t", f"{dur:.3f}", "-vf", ",".join(vf),
                   "-c:v", "libx264", "-crf", "18", "-preset", "veryfast",
                   "-pix_fmt", "yuv420p", str(out)]
    else:
        keyframe_vf = _transform_keyframe_vf(clip, canvas) if mode == "cover" else None
        vf = [f"trim=start={clip['in']:.3f}:end={clip['out']:.3f}", "setpts=PTS-STARTPTS"] + (
              keyframe_vf if keyframe_vf else [scale]) + _color_vf(clip) + _blur_vf(clip) + (
              _position_vf(clip, canvas) if mode == "cover" else []) + (
              _base_mask_vf(clip, canvas) if mode == "cover" else []) + tail
        cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(src),
               "-vf", ",".join(vf),
               "-c:v", "libx264", "-crf", "18", "-preset", "veryfast",
               "-pix_fmt", "yuv420p", "-an", str(out)]
        # Milestone 2/3 graph mode: rate warping and/or the full color
        # pipeline (input transform -> grade -> LUT -> output) need labelled
        # filter stages, so switch this clip to -filter_complex. This also
        # applies to clips that carry transform keyframes/layers: the warp and
        # the color graph run upstream of the transform chain, so the export
        # matches the preview and the unconditionally warped audio track.
        color_meta = clip.get("color") or {}
        use_color_graph = bool(color_meta.get("lut")) or _clip_hdr_transfer(clip) or \
            (color_meta.get("inputOverride") or "") in CAMERA_LOG_PROFILES
        if has_rates(clip) or use_color_graph:
            parts = []
            cur = "[0:v]"
            rate_warped = False
            if has_rates(clip):
                warp, label = _rate_warp_complex(clip)
                parts.append(warp)
                # The concat stage emitted [label]; downstream fragments must
                # consume the bracketed pad label, not the bare name
                # ('mappedscale=...' is not a filter and fails in ffmpeg).
                cur = f"[{label}]"
                rate_warped = True
                # Normalize the warped stream to the canvas rate before any
                # downstream stage: the per-segment setpts factors rescale PTS
                # below the output rate, and feeding that irregular timing
                # into zoompan makes the trailing fps filter buffer without
                # bound (real-ffmpeg 2 GB OOM kill reproduced). zoompan and
                # the fps filter here both target FPS, so the warp-side fps
                # is the single rate-normalization point for this branch.
                parts.append(f"{cur}fps={FPS}[wf]")
                cur = "[wf]"
            else:
                parts.append(f"[0:v]trim=start={clip['in']:.3f}:end={clip['out']:.3f},"
                             "setpts=PTS-STARTPTS[tr]")
                cur = "[tr]"
            # Grade is normally carried by color_graph; when the graph is not
            # needed (rates only) it stays downstream with the transform chain.
            downstream_color = _color_vf(clip)
            if use_color_graph:
                frag, colabel = color_graph(clip, cur, lut_abs=clip.get("_lut_abs"),
                                            log_cube_abs=clip.get("_log_cube_abs"))
                if frag:
                    parts.append(frag)
                    cur = colabel
                    downstream_color = []
            rest = (keyframe_vf if keyframe_vf else [scale]) + downstream_color + _blur_vf(clip) + (
                _position_vf(clip, canvas) if mode == "cover" else []) + (
                _base_mask_vf(clip, canvas) if mode == "cover" else []) + (
                [f for f in tail if f != f"fps={FPS}"] if rate_warped else tail)
            parts.append(f"{cur}{','.join(rest)}[vout]")
            cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(src),
                   "-filter_complex", ";".join(parts), "-map", "[vout]",
                   "-c:v", "libx264", "-crf", "18", "-preset", "veryfast",
                   "-pix_fmt", "yuv420p", "-an", str(out)]
    r = run(cmd)
    if r.returncode != 0 or not out.exists():
        raise RuntimeError(f"pre-render video failed: {r.stderr.strip()[-400:]}")
    # Sparse/VFR screen recordings can have no stored frame inside a trim
    # window even though the browser correctly holds the last decoded frame.
    # FFmpeg then exits successfully but writes an empty MP4. Render that held
    # frame as a still for the authored clip duration.
    rendered = probe(out)
    if not rendered.get("w") or not rendered.get("h"):
        if _is_image(src):
            raise RuntimeError("pre-render video failed: still image produced no video stream")
        held = Path(outdir) / f"{clip['id']}-held.png"
        out.unlink(missing_ok=True)
        if not extract_frame(src, held, clip.get("in", 0)):
            raise RuntimeError("pre-render video failed: the selected time range contains no decodable frame")
        return render_video_pre(clip, {**media, "src": str(held)}, canvas, outdir, mode=mode)
    return out


def render_audio_pre(clip, media, outdir):
    """Render one audio clip (or a video clip's audio) to a normalized m4a."""
    out = Path(outdir) / f"{clip['id']}.m4a"
    src = media["src"]
    duration = _clip_dur(clip)
    fades = clip.get("audioFade") or {}
    fade_in = min(duration, max(0.0, float(fades.get("in", 0.0))))
    fade_out = min(duration, max(0.0, float(fades.get("out", 0.0))))
    if has_rates(clip):
        # Milestone 2: map audio through the same rate curve as video, with
        # pitch-preserving tempo per segment. Fades below stay clip-relative
        # on the timeline, exactly as in the preview.
        warp, label = _rate_warp_complex(clip, stream_in="0:a")
        head = warp + f";[{label}]"
        cmd_head = ["ffmpeg", "-y", "-v", "error", "-i", str(src), "-vn"]
        tail_filters = []
        filters = tail_filters
    else:
        cmd_head = ["ffmpeg", "-y", "-v", "error", "-i", str(src), "-vn"]
        head = ""
        filters = [f"atrim=start={clip['in']:.3f}:end={clip['out']:.3f}", "asetpts=PTS-STARTPTS"]
    volume = max(0.0, min(2.0, float(clip.get("volume", 1.0))))
    if volume != 1.0:
        filters.append(f"volume={volume:.3f}")
    processing = clip.get("audioProcessing") or {}
    if processing.get("voice"):
        filters.extend(["highpass=f=80", "lowpass=f=12000"])
    if processing.get("denoise"):
        filters.append("afftdn=nf=-25")
    if processing.get("compress"):
        filters.append("acompressor=threshold=0.10:ratio=3:attack=20:release=250:makeup=1.4")
    if processing.get("loudness"):
        target = max(-24.0, min(-9.0, float(processing.get("target_lufs", -16))))
        peak = max(-3.0, min(-.1, float(processing.get("true_peak", -1.5))))
        filters.append(f"loudnorm=I={target:.1f}:TP={peak:.1f}:LRA=11")
    if fade_in > 0:
        filters.append(f"afade=t=in:st=0:d={fade_in:.3f}")
    if fade_out > 0:
        filters.append(f"afade=t=out:st={max(0.0, duration-fade_out):.3f}:d={fade_out:.3f}")
    if head:
        # A labelled pad cannot stand alone: when no volume/processing/fade
        # filters were added the chain would be the filterless '[mapped][aout]'
        # ('No such filter: \'\'' in ffmpeg), so pass through anull.
        chain = ",".join(filters) if filters else "anull"
        cmd = cmd_head + ["-filter_complex", head + chain + "[aout]",
                          "-map", "[aout]", "-c:a", "aac", "-b:a", "192k", str(out)]
    else:
        cmd = cmd_head + ["-af", ",".join(filters), "-c:a", "aac", "-b:a", "192k", str(out)]
    r = run(cmd)
    if r.returncode != 0 or not out.exists() or not probe(out).get("hasAudio"):
        raise RuntimeError(f"pre-render audio failed: {r.stderr.strip()[-400:]}")
    return out


def _clip_dur(clip):
    return max(0.04, float(clip["out"]) - float(clip["in"]))


# ---------------------------------------------------------------------------
# Milestone 2 — time and speed: piecewise-linear rate curves.
#
# A clip may carry `rates`: an ordered list of {"at": seconds measured from
# the clip start on the TIMELINE, "rate": source-seconds-per-timeline-second}
# anchored to the clip's source-in. The rate between points is linear, so the
# source-time curve is piecewise quadratic. Empty/missing rate points mean a
# constant rate of 1.0 (1:1 playback), preserving every existing project.
# The browser preview maps through clipSourceTime() in app.js with the same
# math; export below and the filmstrip sampler share this module.
# ---------------------------------------------------------------------------
RATE_MIN, RATE_MAX = 0.05, 8.0


def _rate_points(clip):
    """Sanitized [(timeline-local seconds, rate)] points, sorted and deduped."""
    pts = []
    for p in (clip.get("rates") or []):
        try:
            at = float(p.get("at", 0.0))
            rate = float(p.get("rate", 1.0))
        except (TypeError, ValueError, AttributeError):
            continue
        if not math.isfinite(at) or at < 0 or not math.isfinite(rate):
            continue
        pts.append((at, max(RATE_MIN, min(RATE_MAX, rate))))
    pts.sort(key=lambda p: p[0])
    dedup = []
    for at, rate in pts:
        if dedup and dedup[-1][0] == at:
            dedup[-1] = (at, rate)
        else:
            dedup.append((at, rate))
    return dedup


def has_rates(clip):
    return bool(_rate_points(clip))


def rate_at(clip, local_t):
    """Playback rate at a timeline-local time (linear interpolation)."""
    pts = _rate_points(clip)
    if not pts:
        return 1.0
    local_t = max(0.0, float(local_t))
    if local_t <= pts[0][0]:
        return pts[0][1]
    for (t0, r0), (t1, r1) in zip(pts, pts[1:]):
        if local_t <= t1:
            if t1 <= t0:
                return r1
            f = (local_t - t0) / (t1 - t0)
            return r0 + (r1 - r0) * f
    return pts[-1][1]


def _source_offset(clip, local):
    """Source seconds consumed by `local` timeline seconds (anchored at 0)."""
    local = max(0.0, float(local))
    pts = _rate_points(clip)
    if not pts:
        return local
    segments = []
    if pts[0][0] > 0:
        segments.append((0.0, pts[0][0], pts[0][1], pts[0][1]))
    segments.extend((t0, t1, r0, r1) for (t0, r0), (t1, r1) in zip(pts, pts[1:]))
    segments.append((pts[-1][0], math.inf, pts[-1][1], pts[-1][1]))
    acc = 0.0
    for t0, t1, r0, r1 in segments:
        if local <= t0:
            break
        end = local if math.isinf(t1) else min(local, t1)
        span = end - t0
        if math.isinf(t1) or t1 <= t0:
            acc += r0 * span
        else:
            # rate ramps linearly from r0 to r1 across [t0, t1]
            acc += r0 * span + (r1 - r0) / (2.0 * (t1 - t0)) * span * span
    return acc


def source_time_at(clip, timeline_t):
    """Source time for an absolute timeline second, through the rate curve."""
    local = float(timeline_t) - float(clip.get("start", 0.0))
    return float(clip.get("in", 0.0)) + _source_offset(clip, local)


def timeline_at_source(clip, source_t):
    """Inverse of source_time_at by bounded bisection (rate > 0 always)."""
    target = float(source_t) - float(clip.get("in", 0.0))
    if target <= 0:
        return float(clip.get("start", 0.0))
    lo, hi = 0.0, 0.25
    while _source_offset(clip, hi) < target and hi < 86400.0:
        lo, hi = hi, hi * 2
    for _ in range(60):
        mid = (lo + hi) / 2
        if _source_offset(clip, mid) < target:
            lo = mid
        else:
            hi = mid
    return float(clip.get("start", 0.0)) + hi


def clip_source_span(clip):
    """(source-in, source-out) the rate curve consumes for the trim window."""
    dur = float(clip["out"]) - float(clip["in"])
    return float(clip["in"]), source_time_at(clip, float(clip.get("start", 0.0)) + max(0.04, dur))


# ---------------------------------------------------------------------------
# Milestone 6 — atomic clip split helpers. The client used to perform split
# as two sequential requests; the server now owns one atomic operation using
# these transforms, which mirror the client's previous math exactly.
# ---------------------------------------------------------------------------
def _finite(value, fallback):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return fallback
    return v if math.isfinite(v) else fallback


def transform_points(clip):
    """Normalized transform keyframe points; mirrors client storedTransformPoints.

    Returns [{id, at, zoom, x, y}] sorted by `at`; zoom is relative to the
    clip's base zoom so split math is zoom-independent, like the client.
    """
    k = (clip or {}).get("keyframes")
    if not k:
        return []
    base = max(.1, _finite(clip.get("zoom"), 1.0))
    raw = []
    if isinstance(k.get("points"), list):
        raw = k["points"]
    elif k.get("start") and k.get("end"):
        raw = [{**k["start"], "zoom": _finite(k["start"].get("zoom"), base) / base,
                "id": k["start"].get("id") or "start", "at": _finite(k["start"].get("at"), 0.0)},
               {**k["end"], "zoom": _finite(k["end"].get("zoom"), base) / base,
                "id": k["end"].get("id") or "end", "at": _finite(k["end"].get("at"), 1.0)}]
    points = []
    for i, p in enumerate(raw):
        if not isinstance(p, dict):
            continue
        points.append({"id": p.get("id") or f"kf{i}",
                       "at": min(1.0, max(0.0, _finite(p.get("at"), 0.0))),
                       "zoom": _finite(p.get("zoom"), 1.0),
                       "x": _finite(p.get("x"), .5), "y": _finite(p.get("y"), .5)})
    points.sort(key=lambda p: p["at"])
    return points


def _sample_points(points, at):
    a = b = points[0]
    for i in range(len(points) - 1):
        if points[i]["at"] <= at <= points[i + 1]["at"]:
            a, b = points[i], points[i + 1]
            break
    if at <= points[0]["at"]:
        a = b = points[0]
    if at >= points[-1]["at"]:
        a = b = points[-1]
    span = max(.0001, b["at"] - a["at"])
    q = min(1.0, max(0.0, (at - a["at"]) / span))
    e = q * q * (3 - 2 * q)  # smoothstep, matching the client
    return {key: a[key] + (b[key] - a[key]) * e for key in ("zoom", "x", "y")}


def split_transform_keyframes(clip, ratio):
    """Split keyframe lanes at `ratio`; returns (left, right) keyframe objects
    (either may be None when the clip has no keyframes)."""
    points = transform_points(clip)
    if not points:
        return None, None
    p = min(.9999, max(.0001, float(ratio)))
    boundary = _sample_points(points, p)
    stamp = int(time.time() * 1000)
    left = [{**pt, "at": round(pt["at"] / p, 6)} for pt in points if pt["at"] < p - 1e-5]
    left.append({"id": f"kf-split-left-{stamp}", "at": 1.0, **boundary})
    right = [{"id": f"kf-split-right-{stamp}", "at": 0.0, **boundary}]
    right += [{**pt, "id": f"{pt['id']}-right-{stamp}",
               "at": round((pt["at"] - p) / (1 - p), 6)} for pt in points if pt["at"] > p + 1e-5]
    kf = clip.get("keyframes") or {}
    return {**kf, "points": left}, {**kf, "points": right}


def split_transform_layers(clip, ratio):
    """Split every transform lane's keyframes; returns (left, right) layer lists."""
    layers = clip.get("transformLayers") or []
    if not layers:
        return [], []
    left_layers, right_layers = [], []
    for layer in layers:
        view = {"zoom": 1, "keyframes": layer.get("keyframes")}
        lk, rk = split_transform_keyframes(view, ratio)
        left_layers.append({**layer, "keyframes": lk})
        right_layers.append({**layer, "keyframes": rk})
    return left_layers, right_layers


def rebase_rates(clip, cut_local):
    """Split the curve at a timeline-local cut and rebase the second half.

    Returns (first_half_rates, second_half_rates). The second half anchors a
    new point at local 0 with the rate the curve had at the cut, so the
    rejoined clip plays identically.
    """
    cut_local = max(0.0, float(cut_local))
    first, second = [], []
    for p in (clip.get("rates") or []):
        try:
            at = float(p.get("at", 0.0))
            rate = float(p.get("rate", 1.0))
        except (TypeError, ValueError, AttributeError):
            continue
        if at < cut_local - 1e-9:
            first.append({"at": round(at, 6), "rate": rate})
        elif at > cut_local + 1e-9:
            second.append({"at": round(at - cut_local, 6), "rate": rate})
    if has_rates(clip):
        second.insert(0, {"at": 0.0, "rate": round(rate_at(clip, cut_local), 6)})
    return first, second


def rate_segments(clip, max_segments=64):
    """Constant-rate approximation of the curve, [(tl0, tl1, rate)].

    Export renders each segment as a trim + time-scale step, so the curve is
    bounded to a reviewable number of segments (rate changes plus length caps).
    """
    dur = max(0.04, float(clip["out"]) - float(clip["in"]))
    cuts = {0.0, dur}
    for at, _rate in _rate_points(clip):
        if 0.0 < at < dur:
            cuts.add(at)
    capped = max(dur / max_segments, 0.05)
    cut_list = sorted(cuts)
    extra = [0.0]
    t = 0.0
    while t < dur:
        t = min(dur, t + capped)
        extra.append(t)
    cuts = sorted(cuts | {x for x in extra if 0.0 < x < dur})
    segments = []
    for t0, t1 in zip(cuts, cuts[1:]):
        if t1 - t0 <= 1e-9:
            continue
        segments.append((t0, t1, round(rate_at(clip, (t0 + t1) / 2.0), 6)))
    merged = []
    for seg in segments:
        if merged and abs(merged[-1][2] - seg[2]) < 1e-6:
            merged[-1] = (merged[-1][0], seg[1], seg[2])
        else:
            merged.append(seg)
    return merged


def _transition_for(clip, edge="start"):
    """Return the latest enabled transition on the requested edge."""
    transition = clip.get("transition") or {}
    items = transition.get("items")
    if isinstance(items, list):
        candidates = [x for x in items if x and x.get("enabled", True)
                      and x.get("type") != "cut" and x.get("edge", "start") == edge
                      and float(x.get("dur", 0) or 0) > 0]
        if candidates:
            return candidates[-1]
        return {"type": "cut", "dur": 0.0}
    if edge == "start":
        return transition
    return {"type": "cut", "dur": 0.0}


def _transition_duration(clip, edge):
    """Match the preview: latest enabled transition controls each edge."""
    transition = _transition_for(clip, edge)
    if transition.get("type", "cut") == "cut" or transition.get("enabled", True) is False:
        return 0.0
    return min(_clip_dur(clip), max(0.0, float(transition.get("dur", 0.0) or 0.0)))


def _position_vf(clip, canvas):
    """Translate a full-canvas base clip exactly like Canvas 2D drawClipCover."""
    position = clip.get("position") or {}
    x = float(position.get("x", 0) or 0) / 100.0
    y = float(position.get("y", 0) or 0) / 100.0
    if abs(x) < 0.000001 and abs(y) < 0.000001:
        return []
    W, H = canvas["width"], canvas["height"]
    dx, dy = W * x, H * y
    return [f"pad={3*W}:{3*H}:{W+dx:.6f}:{H+dy:.6f}:black", f"crop={W}:{H}:{W}:{H}"]


def _base_video_track(tracks):
    """Match the browser compositor: lowest occupied, unmuted video lane."""
    visible = [t for t in tracks if t.get("kind") == "video" and not t.get("muted")]
    return next((t for t in reversed(visible) if t.get("clips")), None)


def _edge_vf(clip, edge, alpha=False):
    """Single-clip edge against black (base) or transparency (overlay)."""
    tr = _transition_for(clip, edge)
    duration = _transition_duration(clip, edge)
    if duration <= 0:
        return []
    p = f"clip(T/{duration:.9f},0,1)" if edge == "start" else f"clip(({_clip_dur(clip):.9f}-T)/{duration:.9f},0,1)"
    kind = tr.get("type")
    factor = p
    if kind == "wipe":
        factor = f"gte(X,W*(1-({p})))"
    elif kind == "circle":
        factor = f"lte(hypot(X-W/2,Y-H/2),hypot(W,H)*({p})/2)"
    if kind == "slide":
        shift = f"(1-({p}))*W" if edge == "start" else f"-(1-({p}))*W"
        x = f"X-({shift})"
        factor = f"between({x},0,W-1)"
    else:
        x = "X"
    channels = [f"{ch}='{ch}({x},Y)" + ("'" if alpha else f"*({factor})'") for ch in ("r", "g", "b")]
    if alpha:
        channels.append(f"a='alpha({x},Y)*({factor})'")
    return ["format=rgba", "geq=" + ":".join(channels)]


def _join_transition(kind):
    # xfade's P runs from one to zero. RGB avoids limited-range black/chroma
    # offsets in the dip-to-black expression.
    expressions = {
        "dissolve": "A*P+B*(1-P)",
        "fade": "if(gt(P,0.5),A*(2*P-1),B*(1-2*P))",
        "wipe": "if(gte(X,W*P),B,A)",
        "circle": "if(lte(hypot(X-W/2,Y-H/2),hypot(W,H)*(1-P)/2),B,A)",
    }
    if kind == "slide":
        return "transition=slideleft"
    return "transition=custom:expr='" + expressions.get(kind, expressions["dissolve"]) + "'"


def export_project(project, root):
    """Compose the timeline to a uniquely named project export. Returns its URL."""
    root = Path(root)
    # Media src is stored relative to the project folder; resolve to absolute
    # (shallow copies so the project dict is never mutated).
    media = {}
    for m in project.get("media", []):
        mm = dict(m)
        src = Path(m["src"])
        mm["src"] = str(src if src.is_absolute() else (root / src))
        media[m["id"]] = mm
    # Milestone 3: gate HDR delivery on the validated 10-bit path, and resolve
    # project-relative color assets so graph rendering is fingerprint-safe.
    if bool((project.get("export") or {}).get("hdr")):
        support = hdr_export_support()
        if not support["hevc10bit"] or not support["toneMapFilters"]:
            raise RuntimeError(support["reason"])
    sub_meta = project.get("subtitles") or {}
    sub_cues = sub_meta.get("cues") or []
    burn_in = bool(sub_meta.get("burnIn")) and bool(sub_cues)
    if burn_in:
        support = subtitle_support()
        if not support["available"]:
            raise RuntimeError(support["reason"])
    for t in project.get("tracks", []):
        for c in t.get("clips", []):
            color = c.get("color") or {}
            if (color.get("lut") or {}).get("file"):
                c["_lut_abs"] = str(root / color["lut"]["file"])
            if (color.get("inputOverride") or "") in CAMERA_LOG_PROFILES:
                c["_log_cube_abs"] = str(root / "luts" / f"log-{color['inputOverride']}.cube")
    tracks = project.get("tracks", [])
    canvas = project.get("canvas", {"width": 512, "height": 512})
    media_dir = root / "media"
    pre = media_dir / "pre"
    if pre.exists():
        shutil.rmtree(pre)
    pre.mkdir(parents=True, exist_ok=True)

    vtracks = [t for t in tracks if t["kind"] == "video" and not t.get("muted")]
    atracks = [t for t in tracks if t["kind"] == "audio" and not t.get("muted")]

    # Determine total timeline duration.
    total = 0.0
    for t in vtracks + atracks:
        for c in t["clips"]:
            total = max(total, c["start"] + _clip_dur(c))
    if total <= 0:
        raise RuntimeError("nothing to export — add clips to the timeline")

    # An audio-only timeline is a first-class edit, not a video with a blank
    # canvas. Preserve clip trims, processing, fades, volume, overlaps and
    # authored gaps, then deliver the natural format for that timeline.
    video_clips = [c for t in vtracks for c in t.get("clips", [])]
    if not video_clips:
        audio_items = []
        for t in atracks:
            for c in sorted(t.get("clips", []), key=lambda item: item["start"]):
                m = media[c["mediaId"]]
                if c.get("muted") or _is_image(m["src"]) or not m.get("hasAudio"):
                    continue
                rendered = render_audio_pre(c, m, pre)
                audio_items.append((float(c["start"]), rendered))
        if not audio_items:
            raise RuntimeError("nothing audible to export — unmute or add an audio clip")

        inputs = []
        filters = []
        labels = []
        for i, (start, rendered) in enumerate(audio_items):
            inputs.extend(["-i", str(rendered)])
            delay = max(0, int(start * 1000))
            filters.append(f"[{i}:a]adelay={delay}|{delay},apad[a{i}]")
            labels.append(f"[a{i}]")
        if len(labels) == 1:
            filters.append(f"{labels[0]}anull,apad,atrim=duration={total:.6f}[audioFinal]")
        else:
            filters.append(f"{''.join(labels)}amix=inputs={len(labels)}:normalize=0,alimiter,"
                           f"apad,atrim=duration={total:.6f}[audioFinal]")

        project_label = re.sub(r"[^A-Za-z0-9]+", "-", str(project.get("name") or "project")).strip("-")[:48] or "project"
        stamp = time.strftime("%Y%m%d-%H%M%S")
        stem = f"OpenMagia-{project_label}-{stamp}"
        out_mp3 = media_dir / f"{stem}.mp3"
        suffix = 2
        while out_mp3.exists():
            out_mp3 = media_dir / f"{stem}-{suffix}.mp3"
            suffix += 1
        cmd = ["ffmpeg", "-y", "-v", "error", *inputs,
               "-filter_complex", ";".join(filters), "-map", "[audioFinal]",
               "-c:a", "libmp3lame", "-b:a", "192k", "-t", f"{total:.3f}", str(out_mp3)]
        r = run(cmd)
        if r.returncode != 0 or not out_mp3.exists():
            raise RuntimeError(f"audio export failed: {r.stderr.strip()[-700:]}")
        return "/media/" + out_mp3.name

    # Timeline order is camera order: the first video lane is visually on top.
    # Playback therefore uses the lowest occupied lane as its base and paints
    # upward. Export must use the identical rule or a top overlay replaces the
    # actual scene sequence.
    base = _base_video_track(tracks)
    if base is None:
        raise RuntimeError("no video clips on the timeline")

    # Pre-render every clip.
    for t in vtracks:
        for c in t["clips"]:
            render_video_pre(c, media[c["mediaId"]], canvas, pre,
                             mode="cover" if t is base else "contain")
    for t in atracks:
        for c in t["clips"]:
            m = media[c["mediaId"]]
            if _is_image(m["src"]) or not m.get("hasAudio"):
                continue
            render_audio_pre(c, m, pre)

    inputs = []
    fc = []
    n_in = [0]
    def add_input(path):
        i = n_in[0]; n_in[0] += 1
        inputs.extend(["-i", str(path)])
        return i

    # base track chain: concat for cuts (robust, no offset math), xfade for
    # real transitions. Offsets are driven from the ACTUAL pre-rendered
    # durations (frame-quantized) and kept safely inside the running stream.
    base_clips = sorted(base["clips"], key=lambda c: c["start"])
    base_durs = [probe(pre / f"{c['id']}.mp4")["duration"] or _clip_dur(c)
                 for c in base_clips]
    prev = None
    combined = 0.0
    for i, c in enumerate(base_clips):
        idx = add_input(pre / f"{c['id']}.mp4")
        # normalize timebase + fps so concat/xfade see identical streams.
        # mp4 pre-renders can carry different container timebases (1/1000000
        # vs 1/12288); xfade rejects mismatched timebases, so force a common one.
        norm = f"[b{i}]"
        adjacent = i > 0 and abs(float(c["start"]) - (float(base_clips[i-1]["start"]) + _clip_dur(base_clips[i-1]))) < .05
        edge_filters = ([] if adjacent else _edge_vf(c, "start")) + _edge_vf(c, "end")
        normalize = [f"fps={FPS}", f"settb=1/{FPS}", *edge_filters, "format=gbrp"]
        fc.append(f"[{idx}:v]{','.join(normalize)}{norm}")
        if prev is None:
            initial_gap = max(0.0, float(c["start"]))
            if initial_gap > 1.0 / FPS:
                gap = f"[bgap{i}]"
                out = f"[v{i}]"
                fc.append(f"color=c=black:s={canvas['width']}x{canvas['height']}:r={FPS}:d={initial_gap:.6f},format=gbrp{gap}")
                fc.append(f"{gap}{norm}concat=n=2:v=1:a=0{out}")
                prev = out
                combined = initial_gap + base_durs[i]
            else:
                prev = norm
                combined = base_durs[i]
            continue
        tr = _transition_for(c, "start")
        ttype = tr.get("type", "cut")
        tname = TRANSITIONS.get(ttype, TRANSITIONS["cut"])[0]
        tdur = float(tr.get("dur", TRANSITIONS.get(ttype, TRANSITIONS["cut"])[1]))
        out = f"[v{i}]"
        if ttype == "cut" or tdur <= 0 or not adjacent:
            gap_seconds = max(0.0, float(c["start"]) - combined)
            if gap_seconds > 1.0 / FPS:
                gap = f"[bgap{i}]"
                filled = f"[vfill{i}]"
                fc.append(f"color=c=black:s={canvas['width']}x{canvas['height']}:r={FPS}:d={gap_seconds:.6f},format=gbrp{gap}")
                fc.append(f"{prev}{gap}concat=n=2:v=1:a=0{filled}")
                fc.append(f"{filled}{norm}concat=n=2:v=1:a=0{out}")
                combined += gap_seconds + base_durs[i]
            else:
                fc.append(f"{prev}{norm}concat=n=2:v=1:a=0{out}")
                combined += base_durs[i]
        else:
            # Hold the outgoing final frame after its authored endpoint. Blend
            # during the incoming clip's opening window; never consume time.
            # Overlap stays bounded by BOTH clips' available handles: the
            # incoming clip's own duration and the outgoing clip's duration
            # (the tpad hold extends the outgoing frame, never borrows time).
            tdur = min(tdur, _clip_dur(c), _clip_dur(base_clips[i - 1]))
            offset = float(c["start"])
            held = f"[hold{i}]"
            fc.append(f"{prev}tpad=stop_mode=clone:stop_duration={tdur+1/FPS:.9f}{held}")
            fc.append(f"{held}{norm}xfade={_join_transition(ttype)}:duration={tdur:.9f}:offset={offset:.9f}{out}")
            combined = offset + base_durs[i]
        prev = out
    base_label = prev

    # The lowest video lane can end before a later clip on an upper lane. Pad
    # the base to the true last active timeline endpoint so overlays are not
    # truncated when FFmpeg's main overlay input reaches EOF.
    if total > combined + 1.0 / FPS:
        padded = "[baseTimeline]"
        fc.append(f"{base_label}tpad=stop_mode=add:stop_duration={total-combined:.6f},trim=duration={total:.6f}{padded}")
        base_label = padded

    # overlay upper video tracks
    cur = base_label
    for t in reversed(vtracks):
        if t is base:
            continue
        for c in sorted(t["clips"], key=lambda c: c["start"]):
            idx = add_input(pre / f"{c['id']}.mp4")
            a = c["start"]
            clip_dur = _clip_dur(c)
            b = c["start"] + clip_dur
            out = f"[o{c['id']}]"
            overlay_in = f"[ov{c['id']}]"
            W, H = canvas["width"], canvas["height"]
            pos = c.get("position") or {}
            dx, dy = W * float(pos.get("x", 0) or 0) / 100, H * float(pos.get("y", 0) or 0) / 100
            # Compose into a transparent full-canvas layer before applying masks
            # and edge geometry, exactly as the browser does.
            overlay_filters = ["format=rgba",
                f"pad=w='max(iw,{W+2*abs(dx):.6f})':h='max(ih,{H+2*abs(dy):.6f})':x=(ow-iw)/2:y=(oh-ih)/2:color=black@0",
                f"crop={W}:{H}:(iw-{W})/2-({dx:.6f}):(ih-{H})/2-({dy:.6f})"]
            mask_condition = _mask_condition(c, canvas)
            if mask_condition:
                overlay_filters.append(
                    "geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':a='alpha(X,Y)*(" + mask_condition + ")'")
            overlay_filters.append("format=yuva420p")
            overlay_filters += _edge_vf(c, "start", alpha=True) + _edge_vf(c, "end", alpha=True)
            overlay_filters.append(f"setpts=PTS-STARTPTS+{a:.6f}/TB")
            fc.append(f"[{idx}:v]{','.join(overlay_filters)}{overlay_in}")
            pos = c.get("position") or {}
            x = float(pos.get("x", 0) or 0) / 100.0
            y = float(pos.get("y", 0) or 0) / 100.0
            fc.append(f"{cur}{overlay_in}overlay=x=0:y=0:"
                      f"enable='between(t,{a:.3f},{b:.3f})':shortest=0{out}")
            cur = out
    fc.append(f"{cur}fps={FPS}:start_time=0,tpad=stop_mode=clone:stop_duration=1,trim=duration={math.ceil(total*FPS)/FPS:.9f},settb=1/{FPS},setpts=N[videoFinal]")
    video_out = "[videoFinal]"

    # Audio stays at the authored timestamps, including silent clips and gaps.
    audio_items = []
    for t in vtracks:
        for c in sorted(t["clips"], key=lambda c: c["start"]):
            m = media[c["mediaId"]]
            if c.get("detached") or c.get("muted") or _is_image(m["src"]) or not m.get("hasAudio"):
                continue
            if not (pre / f"{c['id']}.m4a").exists():
                render_audio_pre(c, m, pre)
            audio_items.append((c["start"], pre / f"{c['id']}.m4a", False))
    for t in atracks:
        if t.get("muted"):
            continue
        for c in sorted(t["clips"], key=lambda c: c["start"]):
            m = media[c["mediaId"]]
            if _is_image(m["src"]) or not m.get("hasAudio"):
                continue
            if not (pre / f"{c['id']}.m4a").exists():
                render_audio_pre(c, m, pre)
            audio_items.append((c["start"], pre / f"{c['id']}.m4a", bool(c.get("muted"))))

    # Mix audio separately. Keeping audio inputs out of the already-complex
    # video filter graph avoids FFmpeg binding failures when a sparse video
    # intermediate contains no stream and shifts the graph's stream indexes.
    audible = [(start, f) for start, f, muted in audio_items if not muted]
    audio_map = None
    if audible:
        mixed = pre / "timeline-audio.m4a"
        mix_inputs, mix_filters, mix_labels = [], [], []
        for i, (start, rendered) in enumerate(audible):
            mix_inputs.extend(["-i", str(rendered)])
            delay = max(0, int(start * 1000))
            mix_filters.append(f"[{i}:a]adelay={delay}|{delay},apad[a{i}]")
            mix_labels.append(f"[a{i}]")
        if len(mix_labels) == 1:
            mix_filters.append(f"{mix_labels[0]}anull,apad,atrim=duration={total:.6f}[audioFinal]")
        else:
            mix_filters.append(f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:normalize=0,alimiter,"
                               f"apad,atrim=duration={total:.6f}[audioFinal]")
        audio_cmd = ["ffmpeg", "-y", "-v", "error", *mix_inputs, "-filter_complex", ";".join(mix_filters),
                     "-map", "[audioFinal]", "-c:a", "aac", "-b:a", "192k", str(mixed)]
        audio_result = run(audio_cmd)
        if audio_result.returncode != 0 or not mixed.exists() or not probe(mixed).get("hasAudio"):
            raise RuntimeError(f"audio mix failed: {audio_result.stderr.strip()[-700:]}")
        audio_index = add_input(mixed)
        audio_map = f"{audio_index}:a:0"

    # Target output duration = the last active timeline element, rounded UP to
    # a whole frame so a clip on any visible lane can never be chopped.
    video_dur = math.ceil(max(0.04, total) * FPS) / FPS

    # ---- Mux ----
    project_label = re.sub(r"[^A-Za-z0-9]+", "-", str(project.get("name") or "project")).strip("-")[:48] or "project"
    stamp = time.strftime("%Y%m%d-%H%M%S")
    stem = f"OpenMagia-{project_label}-{stamp}"
    out_mp4 = media_dir / f"{stem}.mp4"
    suffix = 2
    while out_mp4.exists():
        out_mp4 = media_dir / f"{stem}-{suffix}.mp4"
        suffix += 1
    # The base video may be a raw input stream (single clip, no transition or
    # overlay) rather than a filter output. Map it as an input in that case.
    video_map = video_out[1:-1] if re.match(r"^\[\d+:v\]$", video_out) else video_out
    # Milestone 4: optional subtitle burn-in (validated libass path only;
    # availability was checked before rendering started).
    cmd = ["ffmpeg", "-y", "-v", "error"] + inputs
    if burn_in:
        sub_path = media_dir / f"{stem}-subs.srt"
        write_subtitle_file(sub_cues, "srt", sub_path)
        stage = burn_in_subtitle_vf(sub_path, sub_meta.get("style"))
        src_label = f"[{video_map}]" if re.match(r"^\[\d+:v\]$", video_out) else video_out
        fc = list(fc) if fc else []
        fc.append(f"{src_label}{stage}[vsub]")
        cmd += ["-filter_complex", ";".join(fc)]
        cmd += ["-map", "[vsub]"]
    else:
        if fc:
            cmd += ["-filter_complex", ";".join(fc)]
        cmd += ["-map", video_map]
    if audio_map:
        cmd += ["-map", audio_map, "-c:a", "aac", "-b:a", "192k"]
    cmd += ["-r", str(FPS), "-fps_mode", "cfr", "-t", f"{video_dur:.3f}", "-c:v", "libx264", "-crf", "18", "-preset", "medium",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out_mp4)]
    r = run(cmd)
    if r.returncode != 0 or not out_mp4.exists():
        raise RuntimeError(f"compose failed: {r.stderr.strip()[-700:]}")
    return "/media/" + out_mp4.name


# ---------------------------------------------------------------------------
# Milestone 4 — subtitles: cue model, SRT/VTT writers+parsers, burn-in and
# OPTIONAL local transcription. Everything here works offline; the only
# optional dependency is a local whisper CLI, detected, never assumed.
# ---------------------------------------------------------------------------


def format_subtitle_time(seconds, fmt="srt"):
    seconds = max(0.0, float(seconds))
    ms = int(round(seconds * 1000))
    h, rem = divmod(ms, 3600000)
    m, rem = divmod(rem, 60000)
    s, ms = divmod(rem, 1000)
    sep = "," if fmt == "srt" else "."
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def validate_cues(value):
    """Validate/normalize a subtitle cue list for storage.

    Returns a sorted list of {start, end, text} or None when the payload is
    not a cue list. Cues need numeric times with end > start and non-empty
    text; ordering/sorting is normalized so export and preview agree.
    """
    if not isinstance(value, list):
        return None
    cues = []
    for item in value:
        if not isinstance(item, dict):
            continue
        try:
            start = float(item.get("start", 0.0))
            end = float(item.get("end", 0.0))
        except (TypeError, ValueError):
            continue
        text = str(item.get("text", "")).strip()
        if not math.isfinite(start) or not math.isfinite(end) or not text:
            continue
        start = max(0.0, start)
        if end <= start:
            return None
        cues.append({"start": round(start, 3), "end": round(end, 3), "text": text})
    cues.sort(key=lambda c: (c["start"], c["end"]))
    return cues


def cues_to_subtitle_text(cues, fmt="srt"):
    if fmt not in ("srt", "vtt"):
        raise ValueError("subtitle format must be srt or vtt")
    out = [] if fmt == "srt" else ["WEBVTT", ""]
    for i, cue in enumerate(cues, start=1):
        if fmt == "srt":
            out.append(str(i))
        out.append(f"{format_subtitle_time(cue['start'], fmt)} --> {format_subtitle_time(cue['end'], fmt)}")
        out.append(str(cue["text"]))
        out.append("")
    return "\n".join(out) + ("\n" if cues or fmt == "vtt" else "")


def parse_subtitle_text(text, fmt="srt"):
    """Parse SRT or VTT into the cue model (import path)."""
    cues = []
    time_re = re.compile(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)")
    blocks = re.split(r"\r?\n\s*\r?\n", str(text).replace("WEBVTT", "").strip())
    for block in blocks:
        lines = [ln for ln in block.strip().splitlines() if ln.strip()]
        idx = next((i for i, ln in enumerate(lines) if "-->" in ln), None)
        if idx is None:
            continue
        m = time_re.search(lines[idx])
        if not m:
            continue
        nums = [int(x) for x in m.groups()]
        start = nums[0] * 3600 + nums[1] * 60 + nums[2] + nums[3] / 1000.0
        end = nums[4] * 3600 + nums[5] * 60 + nums[6] + nums[7] / 1000.0
        body = "\n".join(lines[idx + 1:]).strip() or "\n".join(lines[:idx]).strip()
        body = re.sub(r"^\d+\s*$", "", body.strip())
        if not body or end <= start:
            continue
        cues.append({"start": round(start, 3), "end": round(end, 3), "text": body})
    cues.sort(key=lambda c: (c["start"], c["end"]))
    return cues


def write_subtitle_file(cues, fmt, path):
    Path(path).write_text(cues_to_subtitle_text(cues, fmt), encoding="utf-8")
    return str(path)


_sub_support_cache = {}


def subtitle_support():
    """Can this ffmpeg burn in subtitles? Needs the libass `subtitles`
    filter. Cached; burn-in refuses with a clear message when absent."""
    if "state" in _sub_support_cache:
        return dict(_sub_support_cache["state"])
    ffmpeg = shutil.which("ffmpeg")
    available = False
    if ffmpeg:
        r = run([ffmpeg, "-hide_banner", "-filters"])
        available = bool(re.search(r"\bsubtitles\b", r.stdout or ""))
    state = {"available": available,
             "reason": None if available else
             "Subtitle burn-in needs an ffmpeg build with the libass "
             "subtitles filter; SRT/VTT export works without it."}
    _sub_support_cache["state"] = state
    return dict(state)


def burn_in_subtitle_vf(sub_path, style=None):
    """The burn-in filter stage for export (documented default styling)."""
    style = style or "FontSize=22,Outline=1,Shadow=0,MarginV=30"
    escaped = str(sub_path).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\\\'")
    return f"subtitles=filename='{escaped}':force_style='{style}'"


def _faster_whisper_installed():
    """True when the OPTIONAL local faster-whisper module is importable.

    Detection only checks importability (stdlib `importlib.util.find_spec`):
    no third-party import happens here, no model is loaded and nothing
    touches the network. Model WEIGHTS are still required separately (see
    `_local_whisper_model_dir`) and are never downloaded automatically.
    """
    try:
        import importlib.util
        return importlib.util.find_spec("faster_whisper") is not None
    except (ImportError, ValueError):
        return False


def find_transcriber():
    """Detect an OPTIONAL local speech-to-text provider. None when absent —
    the editor must stay fully usable without it (import SRT/VTT instead).

    Two strictly-local backends are recognized: a whisper-compatible CLI on
    PATH, or the faster-whisper Python module when the user installed it
    locally. Neither backend sends audio anywhere, and neither downloads
    model weights automatically.
    """
    for command in ("whisper", "whisper-cli", "whisper-cpp"):
        path = shutil.which(command)
        if path:
            return {"kind": "cli", "command": command, "path": path,
                    "note": "local whisper CLI; audio never leaves this machine"}
    if _faster_whisper_installed():
        return {"kind": "module", "command": "faster-whisper", "path": "",
                "note": "local faster-whisper module; audio never leaves this machine"}
    return None


def _local_whisper_model_dir(model):
    """Resolve a faster-whisper model to an ALREADY-INSTALLED local directory.

    Accepts a direct model directory path, or a size/name (e.g. "tiny")
    present in the local Hugging Face cache. Returns None when the weights
    are not installed: automatic model downloads are disabled by policy —
    see docs/TRANSCRIPTION.md for the manual install and removal path.
    """
    if os.path.isdir(str(model)):
        return str(model)
    hub = Path(os.environ.get("HF_HOME") or (Path.home() / ".cache" / "huggingface")) / "hub"
    snapshots = hub / ("models--Systran--faster-whisper-" + str(model)) / "snapshots"
    if not snapshots.is_dir():
        return None
    best = None
    for snap in sorted(snapshots.iterdir()):
        if (snap / "model.bin").is_file():
            best = snap  # sorted order: the last valid snapshot wins
    return str(best) if best else None


def _transcribe_with_module(media_path, model, workdir=None, cancel_event=None):
    """Local faster-whisper backend: word-level timings + language metadata.

    Returns (cues, provider). Each cue keeps the SRT-style start/end/text
    keys so existing cue editing, search and export work unchanged, and adds
    a `words` list (text, source start/end, per-word confidence) plus a mean
    per-cue confidence — the data the roadmap's alignment/correction step
    needs. Raises RuntimeError when weights are missing (never downloads
    them), when the caller cancels the job, or when the module fails.

    `workdir` is accepted for signature symmetry with the CLI backend and is
    intentionally unused here (the module backend writes no intermediates).
    `cancel_event` is checked between transcript segments so a running job
    stops promptly at the next segment boundary.
    """
    if cancel_event is not None and cancel_event.is_set():
        raise RuntimeError("transcription cancelled")
    weights = _local_whisper_model_dir(model)
    if weights is None:
        raise RuntimeError(
            f"local faster-whisper weights for '{model}' are not installed; "
            "automatic model download is disabled. Install them manually "
            "(see docs/TRANSCRIPTION.md) or import an SRT/VTT file instead")
    import faster_whisper
    model_obj = faster_whisper.WhisperModel(weights, device="auto")
    segments, info = model_obj.transcribe(str(media_path), word_timestamps=True,
                                          vad_filter=False)
    cues = []
    for seg in segments:
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("transcription cancelled")
        words = []
        for w in (getattr(seg, "words", None) or []):
            words.append({"text": str(w.word).strip(),
                          "start": round(float(w.start), 3),
                          "end": round(float(w.end), 3),
                          "confidence": round(float(getattr(w, "probability", 1.0)), 3)})
        text = str(getattr(seg, "text", "") or "").strip()
        if not text:
            continue
        cue = {"start": round(float(seg.start), 3), "end": round(float(seg.end), 3),
               "text": text, "words": words}
        if words:
            cue["confidence"] = round(sum(x["confidence"] for x in words) / len(words), 3)
        cues.append(cue)
    if not cues:
        raise RuntimeError("transcription found no speech segments")
    provider = {"kind": "module", "command": "faster-whisper", "path": "",
                "note": "local faster-whisper module; audio never leaves this machine",
                "model": str(model),
                "language": str(getattr(info, "language", "") or ""),
                "languageProbability": round(float(getattr(info, "language_probability", 1.0) or 0.0), 3),
                "libraryVersion": str(getattr(faster_whisper, "__version__", "") or "")}
    return cues, provider


def _terminate_provider(proc):
    """Best-effort termination of a cancelled transcription child process."""
    try:
        proc.terminate()
    except OSError:
        pass
    try:
        proc.wait(timeout=5)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def _run_provider(cmd, workdir, cancel_event=None):
    """Run a local transcription CLI as a CANCELLABLE child process.

    Returns (returncode, stdout, stderr). Polls `cancel_event` while the
    provider runs; cancelling terminates the child and raises
    RuntimeError('transcription cancelled'). A pre-set event raises before
    the child is even started.
    """
    if cancel_event is not None and cancel_event.is_set():
        raise RuntimeError("transcription cancelled")
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, cwd=str(workdir))
    while True:
        if cancel_event is not None and cancel_event.is_set():
            _terminate_provider(proc)
            raise RuntimeError("transcription cancelled")
        try:
            out, err = proc.communicate(timeout=0.25)
            break
        except subprocess.TimeoutExpired:
            continue
    if cancel_event is not None and cancel_event.is_set():
        raise RuntimeError("transcription cancelled")
    return proc.returncode, out or "", err or ""


def transcribe_media(media_path, workdir, provider=None, model="base", cancel_event=None):
    """Run the local provider on one media file and return (cues, provider).

    Raises RuntimeError when no provider is installed, when the caller
    cancels the job, or when the provider fails. CLI output parsing goes
    through parse_subtitle_text so any whisper-compatible SRT works; the
    faster-whisper module backend returns word-level cues directly.
    `cancel_event` implements the roadmap M4 cancellation contract for both
    backends (the CLI child is terminated; the module backend stops at the
    next segment boundary).
    """
    provider = provider or find_transcriber()
    if not provider:
        raise RuntimeError("no local transcription provider; import an SRT/VTT file instead")
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    if provider.get("kind") == "module":
        return _transcribe_with_module(media_path, model, workdir, cancel_event=cancel_event)
    if provider["command"] == "whisper":
        cmd = [provider["path"], str(media_path), "--model", model,
               "--output_format", "srt", "--output_dir", str(workdir),
               "--verbose", "False"]
    else:
        cmd = [provider["path"], "-m", model, "-f", "srt",
               "-of", str(workdir / "media"), str(media_path)]
    returncode, _stdout, stderr = _run_provider(cmd, workdir, cancel_event)
    if returncode != 0:
        raise RuntimeError(f"transcription failed: {(stderr or '').strip()[-400:]}")
    found = sorted(workdir.glob("*.srt"))
    if not found:
        raise RuntimeError("transcription produced no SRT output")
    cues = parse_subtitle_text(found[0].read_text(errors="replace"), "srt")
    if not cues:
        raise RuntimeError("transcription found no speech segments")
    return cues, provider


def system_ram():
    """Read macOS RAM usage from vm_stat (no external deps)."""
    try:
        page = int(subprocess.check_output(["sysctl", "-n", "hw.pagesize"]).strip())
        total = int(subprocess.check_output(["sysctl", "-n", "hw.memsize"]).strip())
        out = subprocess.check_output(["vm_stat"], text=True)
        def pages(key):
            m = re.search(key + r":\s+(\d+)", out)
            return int(m.group(1)) if m else 0
        free = pages("Pages free")
        inactive = pages("Pages inactive")
        wired = pages("Pages wired down")
        # used = total - free - inactive (inactive is reclaimable)
        used = max(0, total - (free + inactive) * page)
        return {
            "total": total,
            "used": used,
            "free": total - used,
            "percent": round(100 * used / total, 1) if total else 0,
        }
    except Exception as e:
        return {"error": str(e)}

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
import speed_map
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
    """Return {duration, w, h, hasAudio} for a media file."""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        r = run(["ffmpeg", "-hide_banner", "-i", str(path)])
        text = r.stderr or ""
        duration = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", text)
        video = re.search(r"Stream[^\n]*Video:[^\n]*?\b(\d{2,5})x(\d{2,5})\b", text)
        has_audio = bool(re.search(r"Stream[^\n]*Audio:", text))
        seconds = ((int(duration.group(1)) * 60 + int(duration.group(2))) * 60 + float(duration.group(3))) if duration else 0.0
        return {"duration": seconds, "w": int(video.group(1)) if video else 0,
                "h": int(video.group(2)) if video else 0, "hasAudio": has_audio,
                "color_transfer":"smpte2084" if 'smpte2084' in text else 'arib-std-b67' if 'arib-std-b67' in text else 'bt709' if 'bt709' in text else None,
                "color_primaries":"bt2020" if 'bt2020' in text else 'bt709' if 'bt709' in text else None,
                "color_space":"bt2020nc" if 'bt2020nc' in text else 'bt709' if 'bt709' in text else None,
                "color_range":"tv" if '(tv' in text else 'pc' if '(pc' in text else None,
                "pix_fmt":(re.search(r'Video:[^\n]*?\b((?:yuv|gbr|rgb|bgr)[a-z0-9]+)',text).group(1) if re.search(r'Video:[^\n]*?\b((?:yuv|gbr|rgb|bgr)[a-z0-9]+)',text) else None)}
    r = run([ffprobe, "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=width,height,color_transfer,color_primaries,color_space,color_range,pix_fmt,bits_per_raw_sample", "-show_entries", "format=duration",
             "-of", "json", str(path)])
    try:
        d = json.loads(r.stdout)
    except Exception:
        return {"duration": 0.0, "w": 0, "h": 0, "hasAudio": False}
    st = (d.get("streams") or [{}])[0]
    dur = float((d.get("format") or {}).get("duration") or 0)
    # audio presence
    a = run([ffprobe, "-v", "error", "-select_streams", "a:0",
             "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(path)])
    has_audio = "audio" in (a.stdout or "")
    return {"duration": dur, "w": int(st.get("width") or 0),
            "h": int(st.get("height") or 0), "hasAudio": has_audio,
            "color_transfer":st.get("color_transfer"),"color_primaries":st.get("color_primaries"),
            "color_space":st.get("color_space"),"color_range":st.get("color_range"),
            "pix_fmt":st.get("pix_fmt"),"bits_per_raw_sample":st.get("bits_per_raw_sample")}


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


def make_thumb(src, out, max_w=320):
    """Extract a single poster frame from a video to a small JPEG."""
    out = Path(out)
    info = probe(src)
    dur = info.get("duration") or 0
    t = min(0.2, dur * 0.1) if dur > 0 else 0
    cmd = ["ffmpeg", "-y", "-v", "error", "-ss", f"{t:.3f}", "-i", str(src),
           "-frames:v", "1", "-vf", f"scale={max_w}:-2", "-q:v", "3", str(out)]
    r = run(cmd)
    if r.returncode != 0 or not out.exists():
        return None
    return out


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


def _lut_filter(path):
    # The service permits only content-addressed project-owned LUTs. Escape
    # FFmpeg's two filter parser layers for otherwise ordinary project paths.
    path = str(path).replace("\\", "\\\\").replace("'", "'\\\\''").replace(":", "\\:")
    return "lut3d=file='" + path + "':interp=tetrahedral"


def _color_vf(clip):
    c = clip.get("color") or {}
    filters = []
    profile = c.get('input', 'auto')
    transfer = clip.get('_transfer') if profile == 'auto' else {'pq':'smpte2084','hlg':'arib-std-b67'}.get(profile)
    if transfer in ('smpte2084','arib-std-b67'):
        filters += [f'zscale=primariesin=9:transferin={16 if transfer == "smpte2084" else 18}:matrixin=9:transfer=8:matrix=0:primaries=9:rangein=limited:range=full:npl=100', 'format=gbrpf32le', 'zscale=p=bt709', 'tonemap=tonemap=mobius:desat=0', 'zscale=t=bt709:m=bt709:r=tv', 'format=yuv444p10le']
    if profile == 'log' and not c.get('input_lut'):
        raise ValueError('Choose the camera Log-to-Rec.709 input LUT')
    if c.get('input_lut'): filters.append(_lut_filter(c['input_lut']))
    filters += _grade_vf(clip)
    if c.get('enabled',True) and c.get('lut'): filters.append(_lut_filter(c['lut']))
    return filters


def _grade_vf(clip):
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
    wheels=c.get('wheels') or {}
    if any(abs(float(v or 0))>.0001 for wheel in wheels.values() for v in wheel.values()):
        offsets=[]
        for name in ('shadows','midtones','highlights'):
            wheel=wheels.get(name) or {};x=max(-1,min(1,float(wheel.get('x',0))));y=max(-1,min(1,float(wheel.get('y',0))))
            offsets.append(((x+y*.5)*.25,(-x*.5+y*.5)*.25,(-x*.5-y)*.25))
        weights=('clip((128-val)/128,0,1)','1-abs(clip(val,0,255)-128)/128','clip((val-128)/127,0,1)')
        expressions=[]
        for index,channel in enumerate('rgb'):
            terms=['val']+[f"({weights[i]})*{offsets[i][index]*255:.6f}" for i in range(3)]
            expressions.append(channel+"='clip("+'+'.join(terms)+",0,255)'")
        filters.append('format=rgb24,lutrgb='+':'.join(expressions))
    return filters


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
    elif kind in ("circle", "rounded"):
        # One pixel of softness keeps a moving presenter's edge from looking jagged.
        # A rounded rectangle is a circle stretched between its corners.
        radius = rx if kind == "circle" else max(1.0, .12 * min(mw, mh))
        condition = (f"clip({radius:.6f}+0.5-hypot(max(abs(X-{cx:.6f})-{rx-radius:.6f},0),"
                     f"max(abs(Y-{cy:.6f})-{ry-radius:.6f},0)),0,1)")
    elif kind == "ellipse":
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


def _offset_vf(dx, dy, W, H, color="black"):
    """Move a picture of any size on the canvas, keeping what lies beyond the edges."""
    return [f"pad=w='max(iw,{W+2*abs(dx):.6f})':h='max(ih,{H+2*abs(dy):.6f})':x=(ow-iw)/2:y=(oh-ih)/2:color={color}",
            f"crop={W}:{H}:(iw-{W})/2-({dx:.6f}):(ih-{H})/2-({dy:.6f})"]


def _cover_vf(zoom, canvas, position=None):
    """Match canvas drawCover for a static clip transform."""
    W, H = canvas["width"], canvas["height"]
    zoom = max(0.1, float(zoom or 1.0))
    dx, dy = (canvas[side] * float((position or {}).get(axis) or 0) / 100 for side, axis in (("width", "x"), ("height", "y")))
    if abs(dx) > .0001 or abs(dy) > .0001:
        return [_scale_cover(zoom, W, H), *_offset_vf(dx, dy, W, H)]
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


def _scale_cover(zoom, W, H):
    return f"scale=w='ceil(iw*max({W}/iw,{H}/ih)*{zoom:.9f}/2)*2':h='ceil(ih*max({W}/iw,{H}/ih)*{zoom:.9f}/2)*2'"


def transition_handle(clip, media, seconds):
    """Unused source after trim, at final ramp rate; authored timeline stays fixed."""
    if _is_image(media['src']):return None
    rate=speed_map.segments(clip)[-1][2]
    available=max(0,float(media.get('duration') or 0)-float(clip['out']))
    length=min(seconds,available/rate)
    if length<1/FPS:return None
    import copy
    tail=copy.deepcopy(clip);tail.update(id=clip['id']+'-handle',start=0,**{'in':clip['out'],'out':clip['out']+length*rate})
    tail['speed']={'start':rate,'end':rate}
    # Hold the authored framing while source footage continues through the join.
    for frames in [tail.get('keyframes')]+[layer.get('keyframes') for layer in tail.get('transformLayers',[])]:
        if frames and frames.get('points'):
            point=max(frames['points'],key=lambda p:p.get('at',0));frames['points']=[{**point,'at':0},{**point,'at':1}]
    return tail


def _frame(seconds):
    return math.floor(float(seconds) * FPS + .5)


def clip_frames(clip, until=None):
    """Whole frames from this clip's start to its end, or to the clip that follows it.

    Counting on the timeline, not per clip, keeps rounding from opening a gap at a cut."""
    start = float(clip.get("start", 0))
    return max(1, _frame(start + _clip_dur(clip) if until is None else until) - _frame(start))


def render_video_pre(clip, media, canvas, outdir, mode="cover", frames=None):
    """Render one video-track clip to a normalized intermediate mp4.

    mode "cover"   (base track): fill the canvas, zoom scales up + crops center.
    mode "contain" (overlays):   picture-in-picture — width = canvas*zoom, height
                                 proportional, centered by the overlay filter.
    Freeze (image) media is looped for the clip duration.
    """
    out = Path(outdir) / f"{clip['id']}.mp4"
    dur = _clip_dur(clip)
    W, H = canvas["width"], canvas["height"]
    zoom = max(0.1, float(clip.get("zoom", 1.0)))
    src = media["src"]
    frames = frames or clip_frames(clip)
    # Some FFmpeg versions drop the last frame when the rate changes after scaling.
    # The clip gets exactly its own frames; a missing one repeats its last picture.
    # No setpts after this: newer FFmpeg then forgets the frame rate and drops frames.
    exact = [f"tpad=stop_mode=clone:stop_duration={max(1.0, frames / FPS):.3f}", f"trim=end_frame={frames}"]
    clip = {**clip, "_transfer": media.get("color_transfer")}

    if mode == "contain":
        # PiP: width scales with zoom, height keeps aspect (even dimension)
        scale = _scale_cover(zoom, W, H)
        tail = ["setsar=1", "format=yuv420p", *exact]
    else:
        # First make the plain cover frame, then apply the user's zoom to that
        # frame. Scaling and cropping at the same enlarged size cancels zoom;
        # this order matches the browser canvas compositor instead.
        scale = ",".join(_cover_vf(zoom, canvas, clip.get("position")))
        tail = ["setsar=1", "format=yuv420p", *exact]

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
            vf = [scale] + _color_vf(clip) + _blur_vf(clip) + (_base_mask_vf(clip, canvas) if mode == "cover" else []) + tail
            cmd = ["ffmpeg", "-y", "-v", "error", "-loop", "1", "-i", str(src),
                   "-t", f"{dur:.3f}", "-vf", ",".join(vf),
                   "-c:v", "libx264", "-crf", "18", "-preset", "veryfast",
                   "-pix_fmt", "yuv420p", str(out)]
    else:
        keyframe_vf = _transform_keyframe_vf(clip, canvas) if mode == "cover" else None
        vf = [f"trim=start={clip['in']:.3f}:end={clip['out']:.3f}", "setpts=PTS-STARTPTS", speed_map.video_filter(clip), f"fps={FPS}"] + (
              keyframe_vf if keyframe_vf else [scale]) + _color_vf(clip) + _blur_vf(clip) + (
              _position_vf(clip, canvas) if mode == "cover" and keyframe_vf else []) + (
              _base_mask_vf(clip, canvas) if mode == "cover" else []) + tail
        cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(src),
               "-vf", ",".join(vf),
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
        return render_video_pre(clip, {**media, "src": str(held)}, canvas, outdir, mode=mode, frames=frames)
    return out


AUDIO_RATE = 48000


def audio_channels(path):
    """Channels in the first audio stream, or 0 when they cannot be read."""
    ffprobe = shutil.which("ffprobe")
    if ffprobe:
        value = (run([ffprobe, "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=channels",
                      "-of", "csv=p=0", str(path)]).stdout or "").strip().split("\n")[0].strip(",")
        return int(value) if value.isdigit() else 0
    text = run(["ffmpeg", "-hide_banner", "-i", str(path)]).stderr or ""
    return 1 if re.search(r"Stream[^\n]*Audio:[^\n]*\bmono\b", text) else 0


def _audio_pre(outdir, clip):
    return Path(outdir) / f"{clip['id']}.wav"


def render_audio_pre(clip, media, outdir):
    """Render one audio clip (or a video clip's audio) to lossless 48 kHz stereo.

    One shared format keeps a low-rate clip from lowering the whole mix, and the
    sound is compressed only once, in the finished file."""
    out = _audio_pre(outdir, clip)
    src = media["src"]
    duration = _clip_dur(clip)
    fades = clip.get("audioFade") or {}
    fade_in = min(duration, max(0.0, float(fades.get("in", 0.0))))
    fade_out = min(duration, max(0.0, float(fades.get("out", 0.0))))
    parts = speed_map.segments(clip)
    graph = []
    for i, (x, y, rate, start, length) in enumerate(parts):
        graph.append(f"[0:a]atrim=start={x:.12f}:end={y:.12f},asetpts=PTS-STARTPTS,{speed_map.tempo(rate)},apad,atrim=duration={length:.12f}[speed{i}]")
    labels = ''.join(f'[speed{i}]' for i in range(len(parts)))
    graph.append(f"{labels}concat=n={len(parts)}:v=0:a=1[retimed]")
    filters = []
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
    # Plain mono-to-stereo conversion is 3 dB quieter than the editor plays it.
    stereo = 'pan=stereo|c0=c0|c1=c0' if audio_channels(src) == 1 else 'aformat=channel_layouts=stereo'
    filters += [f'aresample={AUDIO_RATE}', stereo, 'apad', f'atrim=duration={duration:.12f}']
    if len(parts)==1:
        filters = [f"atrim=start={clip['in']:.12f}:end={clip['out']:.12f}", 'asetpts=PTS-STARTPTS',speed_map.tempo(parts[0][2])] + filters
        audio_args=['-af',','.join(filters)]
    else:
        audio_args=['-filter_complex', ';'.join(graph + ['[retimed]' + (','.join(filters) or 'anull') + '[audio]']), '-map','[audio]']
    cmd = ['ffmpeg','-y','-v','error','-i',str(src),'-vn',*audio_args,'-ar',str(AUDIO_RATE),'-c:a','pcm_f32le','-rf64','auto',str(out)]
    r = run(cmd)
    if r.returncode != 0 or not out.exists() or not probe(out).get("hasAudio"):
        raise RuntimeError(f"pre-render audio failed: {r.stderr.strip()[-400:]}")
    return out


def _clip_dur(clip):
    return max(0.04, speed_map.duration(clip))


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
        if "color_transfer" not in mm: mm.update({k:v for k,v in probe(mm["src"]).items() if k.startswith("color_")})
        media[m["id"]] = mm
    import copy
    tracks = copy.deepcopy(project.get("tracks", []))
    for track in tracks:
        for clip in track.get('clips',[]):
            color = clip.get('color') or {}
            for key in ('lut','input_lut'):
                if color.get(key):
                    lut = (root / color[key]).resolve()
                    if root.resolve() not in lut.parents or not lut.is_file(): raise ValueError('Missing project LUT')
                    color[key] = str(lut)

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
    total=max(total,max((c['end'] for c in __import__('captions').timeline(project)),default=0))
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

    handles={}
    ordered=sorted(base["clips"],key=lambda c:c["start"])
    for outgoing,incoming in zip(ordered,ordered[1:]):
        if abs(outgoing["start"]+_clip_dur(outgoing)-incoming["start"])<.05:
            tr=_transition_for(incoming,"start")
            seconds=min(float(tr.get("dur",0)),_clip_dur(incoming)) if tr.get("type","cut")!="cut" else 0
            tail=transition_handle(outgoing,media[outgoing["mediaId"]],seconds) if seconds else None
            if tail:
                render_video_pre(tail,media[outgoing["mediaId"]],canvas,pre)
                handles[outgoing["id"]]=tail
    # Pre-render every clip.
    lengths = {}
    for t in vtracks:
        placed = sorted(t["clips"], key=lambda c: c["start"])
        for c, following in zip(placed, placed[1:] + [None]):
            touching = following and abs(c["start"] + _clip_dur(c) - following["start"]) < .05
            lengths[c["id"]] = clip_frames(c, following["start"] if touching else None)
            render_video_pre(c, media[c["mediaId"]], canvas, pre,
                             mode="cover" if t is base else "contain", frames=lengths[c["id"]])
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
    base_durs = [lengths[c["id"]] / FPS for c in base_clips]
    prev = None
    combined = 0.0
    for i, c in enumerate(base_clips):
        idx = add_input(pre / f"{c['id']}.mp4")
        # normalize timebase + fps so concat/xfade see identical streams.
        # mp4 pre-renders can carry different container timebases (1/1000000
        # vs 1/12288); xfade rejects mismatched timebases, so force a common one.
        norm = f"[b{i}]"
        adjacent = i > 0 and abs(float(c["start"]) - (float(base_clips[i-1]["start"]) + _clip_dur(base_clips[i-1]))) < .05
        following=base_clips[i+1] if i+1<len(base_clips) else None
        joining=following and abs(c["start"]+_clip_dur(c)-following["start"])<.05 and _transition_for(following,"start").get("type","cut")!="cut"
        edge_filters = ([] if adjacent else _edge_vf(c, "start")) + ([] if joining else _edge_vf(c, "end"))
        normalize = [f"fps={FPS}", f"settb=1/{FPS}", *edge_filters, "format=gbrp"]
        fc.append(f"[{idx}:v]{','.join(normalize)}{norm}")
        if c['id'] in handles:
            tail=handles[c['id']];hi=add_input(pre / f"{tail['id']}.mp4")
            hn=f"[handle{i}]";extended=f"[extended{i}]"
            fc.append(f"[{hi}:v]fps={FPS},settb=1/{FPS},format=gbrp{hn}")
            # concat resets the timebase in newer FFmpeg, and xfade needs both alike.
            fc.append(f"{norm}{hn}concat=n=2:v=1:a=0,settb=1/{FPS}{extended}")
            norm=extended
        if prev is None:
            initial_gap = _frame(c["start"]) / FPS
            if initial_gap > 0:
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
            gap_seconds = max(0.0, (_frame(c["start"]) - _frame(combined)) / FPS)
            if gap_seconds > 0:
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
            # Source handles continue outgoing motion. Pad only after handles end;
            # xfade trims the padding at the authored incoming endpoint.
            tdur = min(tdur, _clip_dur(c))
            offset = _frame(c["start"]) / FPS
            held = f"[hold{i}]"
            fc.append(f"{prev}tpad=stop_mode=clone:stop_duration={tdur+1/FPS:.9f},fps={FPS},settb=1/{FPS}{held}")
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
            first = _frame(c["start"])
            last = first + lengths[c["id"]] - 1
            out = f"[o{c['id']}]"
            overlay_in = f"[ov{c['id']}]"
            W, H = canvas["width"], canvas["height"]
            pos = c.get("position") or {}
            dx, dy = W * float(pos.get("x", 0) or 0) / 100, H * float(pos.get("y", 0) or 0) / 100
            # Compose into a transparent full-canvas layer before applying masks
            # and edge geometry, exactly as the browser does.
            overlay_filters = ["format=rgba", *_offset_vf(dx, dy, W, H, "black@0")]
            mask_condition = _mask_condition(c, canvas)
            if mask_condition:
                overlay_filters.append(
                    "geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':a='alpha(X,Y)*(" + mask_condition + ")'")
            overlay_filters.append("format=yuva420p")
            overlay_filters += _edge_vf(c, "start", alpha=True) + _edge_vf(c, "end", alpha=True)
            overlay_filters.append(f"setpts=PTS-STARTPTS+{first / FPS:.6f}/TB")
            fc.append(f"[{idx}:v]{','.join(overlay_filters)}{overlay_in}")
            pos = c.get("position") or {}
            x = float(pos.get("x", 0) or 0) / 100.0
            y = float(pos.get("y", 0) or 0) / 100.0
            fc.append(f"{cur}{overlay_in}overlay=x=0:y=0:"
                      f"enable='between(n,{first},{last})':shortest=0{out}")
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
            if not _audio_pre(pre, c).exists():
                render_audio_pre(c, m, pre)
            audio_items.append((c["start"], _audio_pre(pre, c), False))
    for t in atracks:
        if t.get("muted"):
            continue
        for c in sorted(t["clips"], key=lambda c: c["start"]):
            m = media[c["mediaId"]]
            if _is_image(m["src"]) or not m.get("hasAudio"):
                continue
            if not _audio_pre(pre, c).exists():
                render_audio_pre(c, m, pre)
            audio_items.append((c["start"], _audio_pre(pre, c), bool(c.get("muted"))))

    # Mix audio separately. Keeping audio inputs out of the already-complex
    # video filter graph avoids FFmpeg binding failures when a sparse video
    # intermediate contains no stream and shifts the graph's stream indexes.
    audible = [(start, f) for start, f, muted in audio_items if not muted]
    audio_map = None
    if audible:
        mixed = pre / "timeline-audio.wav"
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
                     "-map", "[audioFinal]", "-ar", str(AUDIO_RATE), "-c:a", "pcm_f32le", "-rf64", "auto", str(mixed)]
        audio_result = run(audio_cmd)
        if audio_result.returncode != 0 or not mixed.exists() or not probe(mixed).get("hasAudio"):
            raise RuntimeError(f"audio mix failed: {audio_result.stderr.strip()[-700:]}")
        audio_index = add_input(mixed)
        audio_map = f"{audio_index}:a:0"

    # Target output duration = the last active timeline element, rounded UP to
    # a whole frame so a clip on any visible lane can never be chopped.
    video_dur = math.ceil(max(0.04, total) * FPS) / FPS

    import editor_service
    cues = editor_service.subtitle_cues(project)
    # Text already drawn into the picture must not be sent again as a player subtitle track.
    burned = bool(project.get('subtitle_burn_in'))
    soft_cues = [] if burned else editor_service.embedded_cues(project)
    subtitle_file = pre / 'subtitles.srt'
    if soft_cues: subtitle_file.write_text(editor_service.format_cues(soft_cues),encoding='utf-8')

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
    subtitle_index = add_input(subtitle_file) if soft_cues else None
    video_map = video_out[1:-1] if re.match(r"^\[\d+:v\]$", video_out) else video_out
    cmd = ["ffmpeg", "-y", "-v", "error"] + inputs
    if fc:
        cmd += ["-filter_complex", ";".join(fc)]
    cmd += ["-map", video_map]
    if audio_map:
        cmd += ["-map", audio_map, "-c:a", "aac", "-b:a", "256k", "-ar", str(AUDIO_RATE)]
    if subtitle_index is not None:
        cmd += ['-map',f'{subtitle_index}:s:0','-c:s','mov_text','-metadata:s:s:0','language=und']
    cmd += ["-color_primaries","bt709","-color_trc","bt709","-colorspace","bt709"]
    cmd += ["-r", str(FPS), "-fps_mode", "cfr", "-t", f"{video_dur:.3f}", "-c:v", "libx264", "-crf", "18", "-preset", "medium",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out_mp4)]
    r = run(cmd)
    if r.returncode != 0 or not out_mp4.exists():
        raise RuntimeError(f"compose failed: {r.stderr.strip()[-700:]}")
    if cues and burned:
        import editor_service
        legacy_project=dict(project);legacy_project.pop('captionTracks',None)
        legacy_text=editor_service.subtitle_text(legacy_project)
        if legacy_text.strip():
            legacy_file=Path(pre)/'legacy-captions.srt';legacy_file.write_text(legacy_text)
        else:legacy_file=None
    else:legacy_file=None
    if legacy_file:
        subtitled = out_mp4.with_name(out_mp4.stem+'-subtitled.mp4')
        escaped = str(legacy_file).replace("\\","\\\\").replace(":","\\:").replace("'","'\\\\''")
        result = run(['ffmpeg','-y','-v','error','-i',str(out_mp4),'-vf',"subtitles=filename='"+escaped+"'",'-c:v','libx264','-crf','18','-c:a','copy','-movflags','+faststart',str(subtitled)])
        if result.returncode: raise RuntimeError('Subtitle burn-in failed: '+result.stderr[-500:])
        out_mp4 = subtitled
    if project.get('captionTracks'):
        import captions
        overlay=captions.export_video(project,root,pre,video_dur)
        if overlay:
            captioned=out_mp4.with_name(out_mp4.stem+'-captioned.mp4')
            result=run(['ffmpeg','-nostdin','-y','-v','error','-i',str(out_mp4),'-i',str(overlay),'-filter_complex','[0:v][1:v]overlay=0:0:format=auto[v]','-map','[v]','-map','0:a?','-map','0:s?','-c:s','copy','-c:a','copy','-c:v','libx264','-crf','18','-pix_fmt','yuv420p','-t',str(video_dur),'-movflags','+faststart',str(captioned)])
            if result.returncode:raise RuntimeError('Caption composition failed: '+result.stderr[-500:])
            out_mp4=captioned
    return "/media/" + out_mp4.name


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

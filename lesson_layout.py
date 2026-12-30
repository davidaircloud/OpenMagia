"""Compose a presenter and the material they present in one reviewed edit.

The presenter opens full screen, moves to a corner while the material plays, then
returns. One voice is heard throughout. Magia's chat and MCP share this layout,
so it works the same with or without a language model.
"""
import copy
import re
import uuid
import captions
import editor_service
import speed_map

CORNERS = {"top-left": (-1, -1), "top-right": (1, -1), "bottom-left": (-1, 1), "bottom-right": (1, 1)}
GENERIC = {"the", "and", "clip", "clips", "video", "videos", "image", "images", "picture", "photo", "shot", "scene", "avatar", "presenter",
           "lesson", "narration", "voice", "speech", "take", "generated", "new", "alone", "color", "colour", "look", "sound", "audio", "music"}
_STYLED = ("blur", "color", "zoom", "position", "motion", "keyframes", "transformLayers", "mask", "transition", "audioFade", "audioClipId")
_NOUN = r"(?:lessons?|explainers?|educational|tutorials?|presentations?|(?:my |the )?(?:presenter|avatar|teacher|host|narrator)s?)"
_REQUEST = re.compile(
    r"\b(?:compose|build|create|make|arrange|assemble|edit|turn|lay\s*out|put together|set up)\b.*\b" + _NOUN + r"\b"
    r"|\b(?:presenter|avatar|teacher|host)\b.*\b(?:corner|present(?:s|ing)?|explain(?:s|ing)?|picture[- ]in[- ]picture)\b"
    r"|\bpicture[- ]in[- ]picture\b", re.I | re.S)
_OTHER = re.compile(r"\bstoryboards?\b|\bplan\b|\b(?:generate|new) (?:an? )?(?:talking )?(?:avatar|presenter)|\b(?:warmer|cooler|brighter|darker|louder|quieter)\b", re.I)


def is_avatar(item):
    return (item.get("generation") or {}).get("type") == "avatar"


def ready(item, kinds=("video", "image")):
    return item.get("kind") in kinds and item.get("status", "ready") == "ready"


def presenters(project):
    return [item for item in project.get("media", []) if ready(item, ("video",)) and is_avatar(item)]


def named(items, message):
    """Media whose name, or all of its telling words, appear in the message, in spoken order."""
    text = str(message or "").casefold()
    found = []
    for item in items:
        name = str(item.get("name") or "").casefold().strip()
        words = [word for word in re.findall(r"\w+", name) if len(word) > 2]
        spots = [re.search(r"\b" + re.escape(word) + r"\b", text) for word in words]
        if words and all(spots):
            found.append((min(spot.start() for spot in spots), item))
    return [item for _, item in sorted(found, key=lambda pair: pair[0])]


def telling_words(item):
    return {word for word in re.findall(r"\w+", str(item.get("name") or "").casefold()) if len(word) > 2 and not word.isdigit()} - GENERIC


def loosely_named(items, message):
    """"The boat" is enough for "Paper boat" when no other item shares that word."""
    words = set(re.findall(r"\w+", str(message or "").casefold()))
    hits = [item for item in items if telling_words(item) & words]
    return hits if len(hits) == 1 else []


def _clips(project, media_id, kind="video"):
    return sorted(((track, clip) for track in project.get("tracks", []) if track["kind"] == kind
                   for clip in track["clips"] if clip["mediaId"] == media_id and not clip.get("lessonBackdrop")), key=lambda pair: pair[1]["start"])


def choose_presenter(project, media, identifier, message):
    if identifier:
        item = media.get(identifier)
        if not item or not ready(item, ("video",)):
            raise ValueError("Choose a ready presenter video from Media")
        return item
    found = presenters(project)
    return next(iter(named(found, message)), None) or next((item for item in found if _clips(project, item["id"])), None) or (found[-1] if found else None)


def choose_material(project, media, presenter, identifiers, message):
    if identifiers:
        if not isinstance(identifiers, list) or not 1 <= len(identifiers) <= 20 or len(set(map(str, identifiers))) != len(identifiers):
            raise ValueError("Choose 1–20 different Media items to present")
        items = [media.get(identifier) for identifier in identifiers]
        if any(item is None or not ready(item) or item["id"] == presenter["id"] for item in items):
            raise ValueError("Choose ready videos or images from Media to present")
        return items
    portrait = ((presenter.get("generation") or {}).get("params") or {}).get("image_media_id")
    choices = [item for item in media.values() if ready(item) and item["id"] not in (presenter["id"], portrait) and not is_avatar(item)]
    asked = named(choices, message) or loosely_named(choices, message)
    if asked:
        return asked
    placed = sorted((item for item in choices if _clips(project, item["id"])), key=lambda item: _clips(project, item["id"])[0][1]["start"])
    for kind in ("video", "image"):
        on_timeline = [item for item in placed if item["kind"] == kind]
        if on_timeline:
            return on_timeline[:20]
    videos = [item for item in choices if item["kind"] == "video"]
    return videos[-1:]


def corner_framing(source, canvas, corner):
    """A round presenter near a corner, centred on the face."""
    width, height = float(canvas["width"]), float(canvas["height"])
    w, h = float(source.get("w") or width), float(source.get("h") or height)
    cover = max(width / w, height / h)
    circle = .34 * min(width, height)
    zoom = max(.1, circle * 1.04 / (min(w, h) * cover))
    margin = .05 * min(width, height)
    side, level = CORNERS[corner]
    x, y = side * (width - circle - 2 * margin) / 2, level * (height - circle - 2 * margin) / 2
    # A tall portrait has its face above the middle, so lower it into the circle.
    spare = max(0., h * cover * zoom - circle * 1.04)
    lift = min(spare / 2, spare * .4)
    return {"zoom": round(zoom, 4), "position": {"x": round(100 * x / width, 3), "y": round(100 * (y + lift) / height, 3)},
            "mask": {"enabled": True, "type": "circle", "x": round(50 + 100 * x / width, 3), "y": round(50 + 100 * y / height, 3),
                     "width": round(100 * circle / width, 3), "height": round(100 * circle / height, 3), "invert": False}}


def large_framing(source, canvas):
    """(framing, title style, needs a backdrop) for the opening and the ending.

    A presenter shaped like the canvas fills it. Any other shape is shown whole, so
    captions stay below the face and the title gets the empty side.
    """
    width, height = float(canvas["width"]), float(canvas["height"])
    w, h = float(source.get("w") or width), float(source.get("h") or height)
    fit, cover = min(width / w, height / h), max(width / w, height / h)
    if fit / cover > .9:
        return full_framing(source, canvas), {"y": 10., "size": 7.}, False
    zoom = round(fit / cover, 4)
    if width - w * fit > 1:
        # Beside the presenter. A narrow portrait moves in from the edge.
        share = 100 * w * fit / width
        x = share / 2 if share > 45 else 30.
        left = x + share / 2
        room = 100 - left
        return ({"zoom": zoom, "position": {"x": round(x - 50, 3), "y": 0}},
                {"x": round(left + room / 2, 2), "y": 45., "width": max(10., round(room - 6, 2)), "size": 9.}, True)
    band = (100 - 100 * h * fit / height) / 2
    return {"zoom": zoom, "position": {"x": 0, "y": 0}}, {"y": round(max(8., band / 2), 2), "size": round(min(6., max(3., band / 3)), 2)}, True


def full_framing(source, canvas):
    """Fill the canvas and keep the head in view when a tall portrait is cropped."""
    width, height = float(canvas["width"]), float(canvas["height"])
    w, h = float(source.get("w") or width), float(source.get("h") or height)
    spare = max(0., h * max(width / w, height / h) - height)
    return {"zoom": 1.0, "position": {"x": 0, "y": round(100 * spare * .3 / height, 3)}}


def schedule(duration, lengths, intro=None):
    """(intro seconds, material seconds). The presenter always opens and closes the lesson."""
    edge = min(1.5, duration * .2)
    room = duration - 2 * edge
    if intro is not None:
        if isinstance(intro, bool) or not isinstance(intro, (int, float)) or not 0 <= intro <= duration - .5:
            raise ValueError("Choose an opening shorter than the presenter's video")
        room = duration - intro - min(edge, (duration - intro) * .2)
    total = sum(lengths)
    if total > room:
        lengths = [length * room / total for length in lengths]
        total = room
    if intro is None:
        intro = max(edge, min(4., (duration - total) / 2))
    return float(intro), lengths


def _free(track, start, end):
    return all(clip["start"] + speed_map.duration(clip) <= start + 1e-3 or clip["start"] >= end - 1e-3 for clip in track["clips"])


def _new_track(project, index, name):
    used = {track["id"] for track in project["tracks"]}
    number = next(n for n in range(1, 10000) if f"V{n}" not in used)
    track = {"id": f"V{number}", "kind": "video", "name": name, "muted": False, "clips": []}
    project["tracks"].insert(index, track)
    return track


def _lanes(project, start, end):
    """A free lane for the material and a free lane above it for the presenter."""
    tracks = project["tracks"]
    usable = lambda track: track["kind"] == "video" and not track.get("muted") and _free(track, start, end)
    base = next((track for track in reversed(tracks) if track["kind"] == "video" and not track.get("muted")), None)
    if base is None:
        base = _new_track(project, 0, "Video")
    if not usable(base):
        # Something already plays on the main track here; the lesson goes over it.
        base = _new_track(project, tracks.index(base), "Lesson")
    above = next((track for track in reversed(tracks[:tracks.index(base)]) if usable(track)), None)
    return base, above or _new_track(project, tracks.index(base), "Presenter")


def _voice(project, presenter):
    wanted = ((presenter.get("generation") or {}).get("params") or {}).get("audio_media_id")
    return next((clip for track, clip in _clips(project, wanted, "audio")
                 if not track.get("muted") and not clip.get("muted") and not clip.get("speed")), None) if wanted else None


def _rebind(project, moved):
    """Captions follow a clip that was split or moved to another track."""
    for track in project.get("captionTracks", []):
        for cue in track["cues"]:
            binding = cue.get("binding") or {}
            if binding.get("clip_id") in moved:
                binding["clip_id"] = moved[binding["clip_id"]]


def compose(app, project, body):
    """(candidate, summary, tasks, notes) for one lesson, without saving anything."""
    message = str(body.get("direction") or "")
    media = {item["id"]: item for item in project.get("media", [])}
    corner = body.get("corner") or "bottom-right"
    if corner not in CORNERS:
        raise ValueError("Choose a corner: " + ", ".join(CORNERS))
    presenter = choose_presenter(project, media, body.get("presenter_media_id"), message)
    if presenter is None:
        raise ValueError("Make a presenter first: Generate → Avatar turns a portrait and a voice into a talking video.")
    material = choose_material(project, media, presenter, body.get("material_media_ids"), message)
    if not material:
        raise ValueError("Add the video or image the presenter should explain to Media first, or name the one to use.")
    candidate = copy.deepcopy(project)
    placed = _clips(candidate, presenter["id"])
    if any(clip.get("speed") for _, clip in placed):
        raise ValueError("Reset the presenter's speed first, so the lips stay with the voice.")
    if placed:
        # An earlier lesson leaves the presenter in several pieces of one performance.
        offset = placed[0][1]["start"] - placed[0][1]["in"]
        placed = [(track, clip) for track, clip in placed if abs(clip["start"] - clip["in"] - offset) < .05]
        low, high = min(clip["in"] for _, clip in placed), max(clip["out"] for _, clip in placed)
        first = copy.deepcopy(placed[0][1])
    else:
        voice = _voice(candidate, presenter)
        low, high = 0., float(presenter.get("duration") or 0)
        if voice:
            offset = voice["start"] - voice["in"]
            low, high = max(low, voice["in"]), min(high, voice["out"])
        else:
            offset = max([0.] + [clip["start"] + speed_map.duration(clip) for track in candidate["tracks"] for clip in track["clips"]])
        first = {"mediaId": presenter["id"]}
    duration = high - low
    if duration < 3:
        raise ValueError("The presenter needs at least 3 seconds of video for a lesson.")
    start = offset + low
    voice = _voice(candidate, presenter)
    separate = bool(voice and abs((voice["start"] - voice["in"]) - offset) < .1)

    moved, sources, lengths = {}, [], []
    def lift(pairs, source_id):
        for track, clip in pairs:
            track["clips"].remove(clip)
            moved[clip["id"]] = source_id
    presenter_source = first.get("captionSourceId") or first.get("id") or uuid.uuid4().hex[:10]
    lift(placed, presenter_source)
    for track in candidate["tracks"]:
        track["clips"] = [clip for clip in track["clips"] if not (clip.get("lessonBackdrop")
                          and clip["start"] < start + duration and clip["start"] + speed_map.duration(clip) > start)]
    for item in material:
        existing = _clips(candidate, item["id"])[:1]
        clip = copy.deepcopy(existing[0][1]) if existing else {"mediaId": item["id"], "in": 0., "out": float(item.get("duration") or 0)}
        if item["kind"] == "image":
            clip.update({"in": 0., "out": 4.})
        source_id = clip.get("captionSourceId") or clip.get("id") or uuid.uuid4().hex[:10]
        lift(existing, source_id)
        length = speed_map.duration(clip)
        if length < .05:
            raise ValueError("“" + str(item.get("name")) + "” has no usable duration")
        sources.append((item, clip, source_id))
        lengths.append(length)
    intro, lengths = schedule(duration, lengths, body.get("intro_seconds"))
    base, above = _lanes(candidate, start, start + duration)

    def add(track, template, source_id, fields):
        clip = {key: value for key, value in template.items() if key not in _STYLED or key == "color"}
        clip.update(id=uuid.uuid4().hex[:10], captionSourceId=source_id, transition={"type": "cut", "dur": 0.0}, **fields)
        editor_service.validate_clip(clip, media[clip["mediaId"]])
        track["clips"].append(clip)
    canvas = candidate.get("canvas") or {"width": 1280, "height": 720}
    cursor, summary = start + intro, []
    for (item, clip, source_id), length in zip(sources, lengths):
        out = clip["in"] + length if not clip.get("speed") else speed_map.source_time(clip, length)
        add(base, clip, source_id, {"start": cursor, "out": out, "zoom": 1.0, "position": {"x": 0, "y": 0}, "muted": True})
        summary.append({"clip": item.get("name") or "Clip", "changes": [f"Full screen from {cursor:.1f}s to {cursor + length:.1f}s, without its own sound"]})
        cursor += length
    muted = separate or bool(first.get("muted"))
    (full, title_style, backdrop), small = large_framing(presenter, canvas), corner_framing(presenter, canvas, corner)
    points = [(start, start + intro, full), (start + intro, cursor, small), (cursor, start + duration, full)]
    for begin, end, framing in points:
        if end - begin > 1e-3:
            add(above, first, presenter_source, {"start": begin, "in": begin - offset, "out": end - offset, "muted": muted, "lessonPresenter": True, **copy.deepcopy(framing)})
    if backdrop:
        # The material itself, softened, fills the space around the presenter.
        for (_, clip, _), begin, end in ((sources[0], start, start + intro), (sources[-1], cursor, start + duration)):
            length = speed_map.duration(clip)
            while end - begin > .04:
                piece = min(length, end - begin)
                if 0 < end - begin - piece < .1:
                    piece = max(.05, piece - .1)
                out = clip["in"] + piece if not clip.get("speed") else speed_map.source_time(clip, piece)
                # Keep the camera transform but not the grade. Preview and export agree on small exposure changes only.
                camera = {key: value for key, value in (clip.get("color") or {}).items() if key in ("input", "input_lut")}
                add(base, {**clip, "color": {**camera, "enabled": True, "exposure": -.3, "saturation": .7}}, uuid.uuid4().hex[:10],
                    {"start": begin, "out": out, "zoom": 1.0, "position": {"x": 0, "y": 0}, "muted": True, "subtitles": False,
                     "blur": {"enabled": True, "amount": 30}, "lessonBackdrop": True})
                begin += piece
    rows = ([f"{'Large' if backdrop else 'Full screen'} for the first {intro:.1f}s"] if intro > 1e-3 else []) + ["Small in the " + corner.replace("-", " ") + " while the material plays"]
    if start + duration - cursor > 1e-3:
        rows.append(f"{'Large' if backdrop else 'Full screen'} again for the last {start + duration - cursor:.1f}s")
    summary.insert(0, {"clip": presenter.get("name") or "Presenter", "changes": rows})
    for track in candidate["tracks"]:
        track["clips"].sort(key=lambda clip: clip["start"])
    _rebind(candidate, moved)

    tasks, notes = [], []
    title = str(body.get("title") or "").strip()
    if title:
        end = start + (intro if intro >= .5 else min(2., duration))
        candidate = set_title(candidate, title, start, end, title_style)
        summary.append({"clip": "Title", "changes": [f"“{title}” from {start:.1f}s to {end:.1f}s"]})
    if body.get("captions"):
        spoken = [voice["id"]] if separate else [clip["id"] for track, clip in _clips(candidate, presenter["id"])]
        source = media[voice["mediaId"]] if separate else presenter
        existing = any((cue.get("binding") or {}).get("clip_id") in (*spoken, presenter_source)
                       for track in candidate.get("captionTracks", []) for cue in track["cues"])
        if existing:
            notes.append("Your captions stay as they are.")
        elif (source.get("transcript") or {}).get("words"):
            captions.create(candidate, spoken)
            summary.append({"clip": "Captions", "changes": ["Editable captions from the narration"]})
        elif hasattr(app, "ROOT") and __import__("editor_jobs").speech_ready(app.ROOT):
            tasks.append({"action": "transcribe", "media_id": source["id"], "captions": True})
            summary.append({"clip": "Captions", "changes": ["Listen to the narration, then add editable captions"]})
        else:
            notes.append("Captions need speech-to-text. Install it from the Captions panel, then ask me to turn on captions.")
    captions.validate(candidate)
    return candidate, summary, tasks, notes


def set_title(project, text, start, end, style=None, origin="lesson-title"):
    """Add on-screen text. A lesson has one title, so asking again replaces it."""
    candidate = copy.deepcopy(project)
    if origin == "lesson-title":
        for track in candidate.get("captionTracks", []):
            track["cues"] = [cue for cue in track["cues"] if cue.get("origin") != origin]
        candidate["captionTracks"] = [track for track in candidate.get("captionTracks", []) if track["cues"]]
    candidate = captions.edit(candidate, {"action": "add", "text": text, "start": start, "end": end,
                                          "style": {"y": 14., "size": 9., "bold": True, "width": 90., **(style or {})}})
    candidate["captionTracks"][-1]["cues"][-1]["origin"] = origin
    return candidate


def propose(app, project, body):
    import magia_chat
    if body.get("revision") and body["revision"] != editor_service.revision(project):
        raise ValueError("The timeline changed. Inspect it before composing the lesson.")
    candidate, summary, tasks, notes = compose(app, project, body)
    proposal = magia_chat.store_candidate(project, candidate, summary, "Lesson layout", str(body.get("direction") or ""),
                                          scope="timeline", tasks=tasks)
    reply = "Here is the lesson: the presenter opens, moves to the corner while the material plays, then returns. Review it below. Nothing has been applied yet."
    return {"reply": " ".join([reply, *notes]), "mode": "guided", "proposal": proposal,
            "suggestions": [] if body.get("title") else [{"label": "Add a title", "message": "Add a title that says “Today’s lesson” for the first 2 seconds."}]}


def options(message):
    """What a sentence asks for beyond the standard layout."""
    text = message.casefold()
    vertical = "top" if re.search(r"\b(?:top|upper)[- ]?(?:left|right)\b", text) else "bottom"
    side = "left" if re.search(r"\b(?:(?:top|upper|bottom|lower)[- ]?left|left[- ]?(?:hand )?corner)\b", text) else "right"
    title = title_text(message)
    wants = re.search(r"captions?|subtitles?", text) and not re.search(r"(?:no|without|don.t (?:add|want)|skip)\b[^.,;]*(?:captions?|subtitles?)", text)
    return {"corner": vertical + "-" + side, "title": title, "captions": bool(wants), "direction": message}


_QUOTED = r"[\"“”]([^\"“”]{1,200})[\"“”]"
_WORDS = re.compile(r"\b[Tt]he words?\s+([A-Z0-9].*)", re.S)
_TITLE_NOUN = r"\b(?:titles?|headings?|headlines?|on[- ]screen text|text)\b"


def title_text(message):
    """The words of a requested title, or None."""
    if re.search(r"\bthe words?\b", message, re.I):
        quoted = re.search(r"\bthe words?\s*" + _QUOTED, message, re.I)
        if quoted:
            return quoted[1].strip(" .,") or None
        said = _WORDS.search(message)
        if said:
            text = re.split(r"\s+(?:before|after|when|while|as|until|over|on|at|in|for|from)\b|[.,;\n]", said[1], maxsplit=1)[0]
            return text.strip(" '‘’") or None
    if not re.search(_TITLE_NOUN, message, re.I):
        return None
    quoted = re.search(_TITLE_NOUN + r"[^\"“”]*" + _QUOTED, message, re.I) or re.search(_QUOTED + r"[^\"“”]*" + _TITLE_NOUN, message, re.I)
    if quoted:
        return quoted[1].strip(" .,") or None
    said = re.search(_TITLE_NOUN + r"\s*(?:that (?:says|reads)|saying|reading|called|:)\s*(.+)", message, re.I)
    if not said:
        return None
    text = re.split(r"\s+(?:at the (?:top|bottom|start|beginning|center|middle)|for (?:the first )?\d|from \d)|,\s*(?:and|then|with)\b|\s+and (?:turn|add|show|put|make)\b|[.;\n]", said[1], maxsplit=1, flags=re.I)[0]
    return text.strip(" ,'‘’") or None


def _presenter_at(project, start, end, masked):
    avatars = {item["id"]: item for item in presenters(project)}
    for track in project.get("tracks", []):
        if track["kind"] == "video" and not track.get("muted"):
            for clip in track["clips"]:
                shaped = (clip.get("mask") or {}).get("type") == "circle"
                if clip["mediaId"] in avatars and shaped == masked and clip["start"] < end and clip["start"] + speed_map.duration(clip) > start:
                    return avatars[clip["mediaId"]], clip
    return None, None


def clear_title_style(project, start, end):
    """Where a title goes when nobody said: off the presenter's face and off another title."""
    presenter, clip = _presenter_at(project, start, end, False)
    lesson = clip is not None and any(item.get("lessonBackdrop") for track in project["tracks"] for item in track["clips"])
    style = dict(large_framing(presenter, project["canvas"])[1]) if lesson else {"y": 14.}
    taken = any(cue.get("origin") in ("title", "lesson-title") and cue["start"] < end and cue["end"] > start for cue in captions.timeline(project))
    if taken:
        style.update({"y": 14., "size": 6.} if "x" in style else {"y": style["y"] + 14})
    return style


def caption_style(project):
    """Keep a lesson's captions readable and clear of the presenter in a bottom corner."""
    presenter, clip = _presenter_at(project, 0, float("inf"), True)
    if clip is None:
        return {}
    style, mask = {"background_opacity": .6}, clip["mask"]
    if mask.get("y", 50) > 50:
        room = 2 * (abs(mask["x"] - 50) - mask["width"] / 2) - 4
        if room >= 40:
            style["width"] = round(min(85., room), 2)
        else:
            style["y"] = round(mask["y"] - mask["height"] / 2 - 8, 2)
    return style


def moment(message, project):
    """(start, end) for "before the boat appears" or "while the boat plays", or None."""
    match = re.search(r"\b(before|when|while|during|as|after)\b([^.;,]*)", message, re.I)
    if not match:
        return None
    media = {item["id"]: item for item in project.get("media", [])}
    pool = [item for item in media.values() if ready(item)]
    items = named(pool, match[2]) or loosely_named(pool, match[2])
    spots = [clip for item in items for _, clip in _clips(project, item["id"])]
    if not spots:
        return None
    clip = min(spots, key=lambda clip: clip["start"])
    start, end = clip["start"], clip["start"] + speed_map.duration(clip)
    word = match[1].casefold()
    if word == "before":
        return (max(0., start - 3), start) if start >= .3 else None
    if word == "after":
        return end, end + 3
    return start, end


def title_request(message, project, playhead=None):
    """Turn "Add a title that says …" into timed on-screen text, or None."""
    if not re.search(r"\b(?:add|put|show|place|write|insert|create|make|include|display|give|see|read)\b", message, re.I):
        return None
    if re.search(r"\b(?:rename|storyboard|motion|animated)\b", message, re.I):
        return None
    text = title_text(message)
    if not text:
        return None
    rest = message.replace(text, " ")
    number = r"(\d+(?:\.\d+)?)"
    end_of_edit = max([0.] + [clip["start"] + speed_map.duration(clip) for track in project.get("tracks", []) for clip in track["clips"]])
    start, length = 0., 3.
    window = re.search(r"\bfrom\s+" + number + r"\s*(?:s|sec(?:ond)?s?)?\s*(?:to|until|-|–)\s*" + number, rest, re.I)
    first = re.search(r"\bfirst\s+" + number + r"\s*s", rest, re.I)
    at = re.search(r"\bat\s+" + number + r"\s*s", rest, re.I)
    lasts = re.search(r"\bfor\s+" + number + r"\s*s", rest, re.I)
    around = moment(rest, project)
    if window and float(window[2]) > float(window[1]):
        start, length = float(window[1]), float(window[2]) - float(window[1])
    elif first:
        length = float(first[1])
    elif around:
        start, length = around[0], around[1] - around[0]
    else:
        if at:
            start = float(at[1])
        elif re.search(r"\b(?:here|playhead|now)\b", rest, re.I) and isinstance(playhead, (int, float)):
            start = float(playhead)
        if lasts:
            length = float(lasts[1])
    end = start + max(.1, length)
    if end_of_edit > start:
        end = min(end, end_of_edit)
    y = 82. if re.search(r"\b(?:bottom|lower)\b", rest, re.I) else 50. if re.search(r"\b(?:cent(?:er|re)|middle)\b", rest, re.I) else 14.
    placed = y != 14. or re.search(r"\b(?:top|upper)\b", rest, re.I)
    return {"text": text, "start": start, "end": end, "style": {"y": y} if placed else clear_title_style(project, start, end)}


_TEACHES = re.compile(r"\b(?:talk\w*(?: \w+)? through|walk\w*(?: \w+)? through|explain\w*|present|presents|presenting|introduc\w*|teach\w*)\b", re.I)


def chat(app, project, message, body):
    if body.get("workspace") == "storyboard" or _OTHER.search(message):
        return None
    words = set(re.findall(r"\w+", message.casefold()))
    by_name = _TEACHES.search(message) and any(telling_words(item) & words for item in presenters(project))
    if not by_name and not _REQUEST.search(message):
        return None
    if re.search(r"^\s*(?:how|what|why|which|when|can you explain)\b", message, re.I):
        return None
    layout = re.search(r"\b(?:lessons?|explainers?|educational|tutorials?|corner|picture[- ]in[- ]picture|present(?:s|ing)|explain(?:s|ing)?)\b", message, re.I)
    if not layout and not by_name:
        return None
    if not presenters(project):
        # Without a presenter this may be a request for a whole new film.
        if not re.search(r"\b(?:presenter|avatar|teacher|host)\b", message, re.I):
            return None
        return {"reply": "I need a presenter first. Generate → Avatar turns a portrait and a voice into a talking video. Then I can place it with your material and add a title and captions.",
                "mode": "guided", "suggestions": []}
    try:
        return propose(app, project, options(message))
    except ValueError as error:
        return {"reply": str(error), "mode": "guided", "suggestions": []}

"""Plan and make an explainer: an invented or permitted presenter talks while the subject plays.

A plan is an ordinary storyboard whose scenes also carry what the presenter says and how
both share the screen. Each following step is an ordinary reviewed proposal (voice, portrait,
scene videos, talking presenter, edit), so nothing is made without the user's approval. The
step is read from the project itself; stopping and continuing later needs no memory.
"""
import copy
import json
import re
import time
from types import SimpleNamespace
import uuid

import editor_service
import generation_context
import lesson_layout

SKILL = "avatar-explainer"
LAYOUTS = tuple(lesson_layout.LAYOUTS)
FORMATS = {"16:9": (1280, 720), "9:16": (720, 1280), "1:1": (768, 768)}
WORDS_PER_SECOND, MAX_SECONDS = 2.5, 110
PRESENTER = "a friendly adult presenter in their thirties with an open, trustworthy face, plain dark green sweater"
VOICE = "Warm, clear adult voice, friendly and curious, medium pitch, natural steady pace."
LOOK = "Cinematic, clean and bright, one clear subject, realistic materials, slow camera movement."
STEPS = (("voice", "Voice"), ("portrait", "Presenter"), ("clips", "Scenes"), ("avatar", "Talking presenter"), ("edit", "Finished edit"))
_LISTENING = {}


def _text(value, limit, name, required=False):
    if value is None:
        value = ""
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError(f"{name} must be text of at most {limit} characters")
    value = re.sub(r"\s+", " ", value).strip()
    if required and not value:
        raise ValueError(f"{name} is missing")
    return value


def _person(value, name, kinds, project):
    """A described presenter or voice, or one from Media that the user may use."""
    value = {} if value is None else value
    if not isinstance(value, dict) or set(value) - {"description", "media_id", "permission"}:
        raise ValueError(f"The {name} takes description, media_id and permission")
    person = {"description": _text(value.get("description"), 480, f"The {name} description"), "media_id": value.get("media_id") or None}
    if person["media_id"]:
        item = next((m for m in project.get("media", []) if m["id"] == person["media_id"]), None)
        if not item or item.get("status", "ready") != "ready" or not (item.get("kind") in kinds or (name == "voice" and item.get("hasAudio"))):
            raise ValueError(f"Choose a ready {name} from Media")
        if value.get("permission") is not True:
            raise ValueError(f"Ask the user to confirm that the {name} is theirs, an original character, or used with permission.")
        person["permission"] = True
    return person


def clean_plan(project, plan):
    """A checked plan, ready to become a storyboard."""
    scenes = plan.get("scenes")
    if not isinstance(scenes, list) or not 2 <= len(scenes) <= 16:
        raise ValueError("Plan 2–16 scenes")
    media = {item["id"]: item for item in project.get("media", [])}
    result = []
    for number, scene in enumerate(scenes, 1):
        if not isinstance(scene, dict) or set(scene) - {"say", "show", "layout", "media_id", "name"}:
            raise ValueError("Each scene takes say, show, layout, media_id and name")
        layout = scene.get("layout") or "together"
        if layout not in LAYOUTS:
            raise ValueError("Choose a scene layout: " + ", ".join(LAYOUTS))
        item = media.get(scene.get("media_id")) if scene.get("media_id") else None
        if scene.get("media_id") and (item is None or not lesson_layout.ready(item)):
            raise ValueError(f"Scene {number} needs a ready video or image from Media")
        say = _text(scene.get("say"), 600, f"What the presenter says in scene {number}", True)
        seconds = len(say.split()) / WORDS_PER_SECOND
        if seconds > 15:
            raise ValueError(f"Scene {number} says too much for one picture. Use at most {int(15 * WORDS_PER_SECOND)} words, or split it.")
        result.append({"say": say, "show": _text(scene.get("show"), 1500, f"What scene {number} shows", layout != "presenter" and item is None),
                       "layout": layout, "media_id": scene.get("media_id") or None, "seconds": round(max(1.5, seconds), 1),
                       "name": _text(scene.get("name"), 60, "The scene name") or f"Scene {number}"})
    if sum(scene["seconds"] for scene in result) > MAX_SECONDS:
        raise ValueError(f"Keep the whole script under {int(MAX_SECONDS * WORDS_PER_SECOND)} words; a talking presenter can speak for up to 2 minutes.")
    if all(scene["layout"] == "presenter" for scene in result):
        raise ValueError("Show something in at least one scene. Use the together, corner or full layout.")
    shape = plan.get("format")
    if shape is not None and shape not in FORMATS:
        raise ValueError("Choose a format: " + ", ".join(FORMATS))
    return {"title": _text(plan.get("title"), 80, "The title", True), "look": _text(plan.get("look"), 300, "The look") or LOOK, "format": shape, "scenes": result,
            "presenter": _person(plan.get("presenter"), "presenter", ("image",), project),
            "voice": _person(plan.get("voice"), "voice", ("audio",), project)}


def propose(app, project, body):
    """Turn a written plan into a storyboard to review."""
    import production_service as production
    if body.get("revision") and body["revision"] != editor_service.revision(project):
        raise ValueError("The project changed. Inspect it before planning the explainer.")
    plan = clean_plan(project, body)
    candidate = copy.deepcopy(project)
    if plan["format"]:
        candidate["canvas"] = dict(zip(("width", "height"), FORMATS[plan["format"]]))
    shots = []
    for scene in plan["scenes"]:
        prompt = scene["show"] or "The presenter talks to the camera."
        shots.append({"id": uuid.uuid4().hex[:12], "name": scene["name"],
                      "prompt": prompt if scene["layout"] == "presenter" or plan["look"] in prompt else prompt.rstrip(". ") + ". " + plan["look"],
                      "seconds": scene["seconds"], "caption": "", "preview_style": "original", "video_style": "original", "approved_hash": None,
                      "character_ids": [], "character_reference_ids": {}, "reference_media_ids": [],
                      "say": scene["say"], "layout": scene["layout"], "material_media_id": scene["media_id"]})
    candidate["productionBoard"] = {
        "id": uuid.uuid4().hex[:12], "idea": str(body.get("direction") or plan["title"])[:4000], "engine": production.H3,
        "canvas": production.storyboard_canvas(candidate), "aspect_source": "project", "preview_style": "original", "video_style": "original",
        "cast": [], "scenes": shots, "existing_music_clip_id": None, "music_brief": "",
        "lesson": {"title": plan["title"], "presenter": plan["presenter"], "voice": plan["voice"]}}
    summary = [{"clip": f"{shot['name']} · about {shot['seconds']:g}s", "changes": [
        "The presenter " + lesson_layout.LAYOUTS[shot["layout"]] + ("" if shot["layout"] == "presenter" else ": " + shot["prompt"][:200]), "“" + shot["say"] + "”"]} for shot in shots]
    result = production.store(app, project, candidate, "Plan the explainer", summary)
    return {"reply": f"Here is the plan for “{plan['title']}”, about {sum(s['seconds'] for s in shots):.0f} seconds. Apply it, change any words or pictures in Storyboard, then say “next step”.",
            "mode": "guided", "suggestions": [{"label": "Next step", "message": "Next step", "workspace": "storyboard"}], **result}


def script(board):
    return " ".join(shot.get("say", "") for shot in board["scenes"]).strip()


def portrait_prompt(lesson):
    return ("Photorealistic portrait of an invented person: " + (lesson["presenter"]["description"] or PRESENTER).rstrip(". ") +
            ". Facing the camera straight on, framed from the chest up with a little room above the head, large clear face, relaxed neutral expression, "
            "lips gently closed and fully visible, even soft light, softly blurred bright room behind, sharp focus.")


def _same(first, second):
    return re.sub(r"\s+", " ", str(first or "")).strip() == re.sub(r"\s+", " ", str(second or "")).strip()


def _newest(project, matches):
    """(ready item, busy, error) of the newest generation that matches."""
    found = [(item, generation_context.metadata(item, project)) for item in project.get("media", [])]
    found = [item for item, made in found if matches(made)]
    done = [item for item in found if item.get("status", "ready") == "ready"]
    scenes = {scene["id"]: scene for scene in project.get("scenes", [])}
    last = scenes.get(found[-1].get("scene_id")) if found else None
    state = (last or {}).get("status")
    return done[-1] if done else None, state in ("queued", "running"), (last or {}).get("error") if state == "error" else None


def _clip(project, shot):
    """(media id, busy, error) for what a scene shows."""
    if shot.get("layout") == "presenter":
        return None, False, None
    if shot.get("material_media_id"):
        return shot["material_media_id"], False, None
    scene = next((s for s in project.get("scenes", []) if s["id"] == shot.get("video_scene_id")), None)
    request = next((r for r in project.get("productionRequests", []) if scene and r["id"] == (scene.get("production") or {}).get("request_id")), None)
    made = next((s for s in (request or {}).get("shots", []) if s["id"] == shot["id"]), None)
    if not scene or not made or made.get("prompt") != shot["prompt"]:
        return None, False, None
    return scene.get("mediaId") if scene.get("status") == "ready" else None, scene.get("status") in ("queued", "running"), scene.get("error") if scene.get("status") == "error" else None


def _find(project, board):
    """Everything made for this plan so far."""
    lesson, words = board["lesson"], script(board)
    made = {"voice": _newest(project, lambda g: g.get("type") == "speech" and _same(g.get("prompt"), words))}
    picture = lesson["presenter"].get("media_id")
    made["portrait"] = ((next((m for m in project["media"] if m["id"] == picture), None), False, None) if picture else
                        _newest(project, lambda g: g.get("type") == "image" and portrait_prompt(lesson) in (g.get("original_prompt"), g.get("prompt"))))
    voice, face = made["voice"][0], made["portrait"][0]
    made["avatar"] = _newest(project, lambda g: g.get("type") == "avatar" and bool(voice and face) and
                             (g.get("params") or {}).get("audio_media_id") == voice["id"] and (g.get("params") or {}).get("image_media_id") == face["id"])
    made["clips"] = {shot["id"]: _clip(project, shot) for shot in board["scenes"] if shot.get("layout") != "presenter"}
    return made


def _edited(project, avatar):
    return bool(avatar) and any(clip.get("lessonPresenter") and clip["mediaId"] == avatar["id"] for track in project.get("tracks", []) for clip in track["clips"])


def status(project):
    """Where the explainer stands, for the storyboard and for MCP."""
    board = project.get("productionBoard") or {}
    if not board.get("lesson"):
        return None
    made, rows = _find(project, board), []
    for key, label in STEPS:
        if key == "edit":
            value = (_edited(project, made["avatar"][0]), False, None)
        elif key == "clips":
            clips = list(made["clips"].values())
            value = (all(c[0] for c in clips), any(c[1] for c in clips), next((c[2] for c in clips if c[2]), None))
        else:
            value = made[key]
        rows.append({"id": key, "label": label, "state": "ready" if value[0] else "working" if value[1] else "error" if value[2] else "waiting", "error": None if value[0] else value[2]})
    return {"title": board["lesson"]["title"], "steps": rows}


def _listen(app, project, voice):
    """Word times make each picture change exactly where its sentence starts."""
    import editor_jobs
    if (voice.get("transcript") or {}).get("words") or not editor_jobs.speech_ready(app.ROOT):
        return False
    if voice["id"] in _LISTENING:
        # One try. Without word times the scenes share the time by their number of words.
        return time.time() - _LISTENING[voice["id"]] < 120
    _LISTENING[voice["id"]] = time.time()
    import editor_routes
    try:
        editor_routes._handle(SimpleNamespace(headers={"Host": "127.0.0.1"}), app, "transcribe", {"project": project["slug"], "media_id": voice["id"]})
    except ValueError:
        return False
    return True


def next_step(app, project, body=None):
    """The next reviewed proposal, or what the plan is waiting for."""
    import generation_tools
    import production_service as production
    body, board = body or {}, project.get("productionBoard") or {}
    lesson = board.get("lesson")
    if not lesson:
        raise ValueError("Plan an explainer first.")
    if body.get("revision") and body["revision"] != editor_service.revision(project):
        raise ValueError("The project changed. Inspect it, then ask for the next step again.")
    again = body.get("again")
    if again is not None and again not in ("voice", "portrait", "avatar"):
        raise ValueError("Choose what to make again: voice, portrait or avatar")
    made, revision = _find(project, board), editor_service.revision(project)
    (voice, voice_busy, _), (face, face_busy, _), (avatar, avatar_busy, _) = made["voice"], made["portrait"], made["avatar"]

    def answer(step, reply, result=None):
        return {"step": step, "reply": reply, "mode": "guided", "progress": status(project),
                "suggestions": [] if step == "done" else [{"label": "Next step", "message": "Next step", "workspace": "storyboard"}], **(result or {})}

    def generate(kind, prompt, name, params):
        if again == {"speech": "voice", "image": "portrait"}.get(kind, kind):
            params["seed"] = uuid.uuid4().int % 2 ** 31
        result = generation_tools.propose(app, project, {"revision": revision, "kind": kind, "prompt": prompt, "name": name, "params": params})
        if not result.get("proposal"):
            raise ValueError(result.get("reply") or "This step could not be prepared")
        return result

    if again == "voice" or (not voice and not voice_busy):
        speaker = lesson["voice"]
        params = ({"voice": "recording", "voice_media_id": speaker["media_id"], "voice_permission": speaker.get("permission") is True} if speaker.get("media_id")
                  else {"voice": "description", "voice_description": speaker["description"] or VOICE, "seed": 5})
        return answer("voice", "First the voice. It says the whole script in one take, so it sounds like one person from start to end.",
                      generate("speech", script(board), lesson["title"][:40] + " voice", params))
    if again == "portrait" or (not face and not face_busy):
        return answer("portrait", "Now the presenter’s picture. Check that the whole mouth is visible; that decides how well the lips follow the voice.",
                      generate("image", portrait_prompt(lesson), lesson["title"][:40] + " presenter", {"width": 1024, "height": 1024}))
    if voice and _listen(app, project, voice):
        # The word times change the project, so later steps are prepared after them.
        return answer("waiting", "I’m listening to the voice to find where each sentence starts. Ask for the next step in a moment.")
    missing = [shot for shot in board["scenes"] if shot["id"] in made["clips"] and not any(made["clips"][shot["id"]][:2])]
    if missing and voice and again != "avatar":
        words = (voice.get("transcript") or {}).get("words") or ()
        times = lesson_layout.section_times([{"say": shot.get("say", ""), "seconds": None} for shot in board["scenes"]], 0., float(voice["duration"]), words)
        seconds = {shot["id"]: min(15., round(end - begin + .4, 1)) for shot, (begin, end) in zip(board["scenes"], times)}
        return answer("clips", "Next, the pictures the presenter talks about. Each one is as long as its sentence. They have no sound of their own in the edit.",
                      production.prepare(app, project, {"action": "produce", "approve_text": True, "shot_ids": [shot["id"] for shot in missing], "seconds": seconds,
                                                        "mute_scene_audio": True, "video_style": board.get("video_style") or "original"}))
    if voice and face and (again == "avatar" or (not avatar and not avatar_busy)):
        return answer("avatar", "Now the presenter speaks the finished voice, word for word. This is the slow step: allow about 2 minutes for each second of speech.",
                      generate("avatar", "", lesson["title"][:40] + " talking", {"image_media_id": face["id"], "audio_media_id": voice["id"], "resolution": "480p", "likeness_permission": True}))
    waiting = [label for key, label in STEPS[:4] if (any(c[1] for c in made["clips"].values()) if key == "clips" else made[key][1])]
    if waiting:
        return answer("waiting", "Still being made: " + ", ".join(waiting).lower() + ". Ask for the next step when it is ready.")
    if _edited(project, avatar) and not body.get("compose_again"):
        return answer("done", "The explainer is on the timeline. Play it, change anything you like, then export it with captions.")
    sections = [{"layout": shot.get("layout") or "together", "media_id": made["clips"][shot["id"]][0] if shot["id"] in made["clips"] else None, "say": shot.get("say", "")} for shot in board["scenes"]]
    result = lesson_layout.propose(app, project, {"presenter_media_id": avatar["id"], "sections": sections, "title": lesson["title"], "captions": True,
                                                  "corner": body.get("corner") or "bottom-right", "direction": "Edit the explainer"})
    return answer("edit", result.pop("reply"), {"proposal": result["proposal"]})


_PLANNER = (
    "You write short, lively explainer videos. A presenter talks to the camera while pictures of the subject play behind. "
    "Return only JSON: {\"title\":\"at most 6 words\",\"presenter\":\"one sentence: an invented person who fits the subject\",\"voice\":\"one sentence: age, pitch and mood of that person's voice\","
    "\"scenes\":[{\"say\":\"...\",\"show\":\"...\",\"layout\":\"together\"}]}. "
    "say: the exact spoken words, 8 to 28 words, simple and true, no emoji, no stage directions. The first sentence is a surprising fact or question. Each scene adds one idea. The last one gives the viewer a takeaway. "
    "show: one filmable moving picture of exactly what is being said, with subject, place, action and camera. No people talking, no written words, no diagrams. "
    "layout: together (presenter large in front of the picture) for the first scene and for key ideas; corner (presenter small) or full (picture only) for pictures worth seeing whole; presenter (no picture) only for the last scene. Never use the same layout three times in a row. ")


def draft(app, project, message, body):
    """Let the local model write a plan from an idea. None when there is no model or no usable plan."""
    import caption_copy
    available = getattr(app, "magia_model_available", getattr(app, "formatter_available", lambda: False))
    if not available():
        return None
    found = re.search(r"(\d+(?:\.\d+)?)\s*[-–]?\s*(seconds?|secs?|s\b|minutes?|min\b)", message, re.I)
    seconds = float(body.get("seconds") or (float(found[1]) * (60 if found[2].casefold().startswith("m") else 1) if found else 30))
    seconds = max(10, min(MAX_SECONDS, seconds))
    count = max(3, min(12, round(seconds / 6)))
    prompt = _PLANNER + f"Write exactly {count} scenes and about {round(seconds * WORDS_PER_SECOND)} spoken words in total. Use the language of the idea. Idea: " + json.dumps(message, ensure_ascii=False)
    command = [app.FORMATTER_BIN, "-m", app.FORMATTER_MODEL, "-p", prompt, "-n", "2400", "--temp", "0.5", "--no-display-prompt", "--log-disable", "--single-turn", "--simple-io"]
    runner = getattr(app, "run_magia_model", None) or app.run_formatter_command
    for _ in range(2):
        try:
            run = runner(command, timeout=120)
        except Exception:
            return None
        value = _plan_in(run.stdout) if run.returncode == 0 else None
        if value is None:
            continue
        scenes = [{key: str(scene.get(key) or "") for key in ("say", "show", "layout")} for scene in value["scenes"] if isinstance(scene, dict) and str(scene.get("say") or "").strip()]
        for index, scene in enumerate(scenes):
            if scene["layout"] not in LAYOUTS or (scene["layout"] != "presenter" and not scene["show"].strip()):
                scene["layout"] = "together" if scene["show"].strip() else "presenter"
        try:
            return propose(app, project, {"title": str(value.get("title") or "")[:80] or "Explainer", "scenes": scenes, "format": shape(message), "direction": message,
                                          "presenter": {"description": str(value.get("presenter") or "")[:480]}, "voice": {"description": str(value.get("voice") or "")[:480]}})
        except ValueError:
            continue
    return None


def _plan_in(text):
    for match in re.finditer(r"\{", str(text or "")):
        try:
            value, _ = json.JSONDecoder().raw_decode(text[match.start():])
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict) and isinstance(value.get("scenes"), list):
            return value
    return None


def shape(message):
    text = message.casefold()
    if re.search(r"9\s*:\s*16|\b(?:vertical|portrait|tiktok|reels?|shorts|phone)\b", text):
        return "9:16"
    if re.search(r"1\s*:\s*1|\bsquare\b", text):
        return "1:1"
    return "16:9" if re.search(r"16\s*:\s*9|\b(?:landscape|widescreen|youtube)\b(?! shorts)", text) else None


def from_script(message):
    """The user's own words as scenes, when a script is pasted after "script:" or in quotes."""
    found = re.search(r"\bscript\b[^:\n]{0,40}:\s*(.+)", message, re.I | re.S) or re.search(r"[\"“]([^\"“”]{60,})[\"”]", message, re.S)
    if not found:
        return None
    sentences = [part.strip() for part in re.split(r"(?<=[.!?。！？])\s+|\n+", found[1].strip(" \"“”")) if part.strip()]
    groups = []
    for sentence in sentences:
        if groups and len((groups[-1] + " " + sentence).split()) <= 18:
            groups[-1] += " " + sentence
        else:
            groups.append(sentence)
    if len(groups) < 2:
        return None
    return [{"say": text, "show": "A clear, filmable moving picture of this idea, without people talking or written words: " + text,
             "layout": "presenter" if index == len(groups) - 1 and len(groups) > 2 else ("together", "corner")[index % 2]} for index, text in enumerate(groups)]


_HOST = r"\b(?:presenter|avatar|teacher|host|talking[- ]head|narrator)s?\b"
_KIND = r"\b(?:explainers?|educational|lessons?|tutorials?|teach(?:es|ing)?|explain(?:s|ing)?|trendy|trending)\b"
_TOPIC = re.compile(r"\b(?:about|on how|on why|explain(?:s|ing)?|teach(?:es|ing)?(?: people)?(?: about)?)\s+(?!it\b|this\b|that\b|them\b)\S+", re.I)


def chat(app, project, message, body):
    """A plan request or "next step". None when the message is about something else."""
    board = project.get("productionBoard") or {}
    if board.get("lesson") and re.search(r"^\s*(?:ok(?:ay)?|yes|great|good|please)?[,. ]*(?:(?:what.?s |do |the |go to )*(?:the )?next(?: step)?|continue|carry on|keep going|go on)\s*(?:please)?[.!?]*\s*$", message, re.I):
        return _guided(lambda: next_step(app, project))
    if board.get("lesson"):
        again = re.search(r"\b(?:another|new|different|redo|again|retake)\b.*\b(voice|presenter|portrait|picture|face|talking)\b|\b(voice|presenter|portrait|picture|face|talking)\b.*\bagain\b", message, re.I)
        if again and len(message) < 120:
            word = (again[1] or again[2]).casefold()
            return _guided(lambda: next_step(app, project, {"again": "voice" if word == "voice" else "avatar" if word == "talking" else "portrait"}))
    if re.search(r"^\s*(?:how|what|why|which|when|who|can you explain)\b", message, re.I) or not re.search(r"\b(?:plan|storyboard|create|make|write|build|draft|produce|generate|want|need)\b", message, re.I):
        return None
    if not (re.search(_HOST, message, re.I) and re.search(_KIND + r"|\bvideos?\b", message, re.I)):
        return None
    lines = from_script(message)
    if not lines and not _TOPIC.search(message):
        return None
    # "A lesson where Vero presents the paper boat" arranges what is already in Media.
    material = [item for item in project.get("media", []) if lesson_layout.ready(item) and not lesson_layout.is_avatar(item)]
    if not lines and lesson_layout.presenters(project) and (lesson_layout.named(material, message) or lesson_layout.loosely_named(material, message)):
        return None
    if lines:
        title = lesson_layout.title_text(message) or " ".join(lines[0]["say"].split()[:5]).rstrip(",;:.")
        return _guided(lambda: propose(app, project, {"title": title[:80], "scenes": lines, "format": shape(message), "direction": message}))
    written = draft(app, project, message, body)
    return written or {"mode": "guided", "suggestions": [], "reply": "I need a local language model to write the script, and none is free right now. You can also send me your own: "
                       "write “Make an explainer with a presenter, script:” followed by what the presenter should say. I’ll split it into scenes."}


def _guided(action):
    try:
        return action()
    except ValueError as error:
        return {"reply": str(error), "mode": "guided", "suggestions": []}


def skills(app, body):
    """The bundled skills, or the full text of one."""
    catalog = app.skill_catalog()
    identifier = body.get("id")
    if identifier is None:
        return {"skills": [{key: item.get(key) for key in ("id", "name", "description", "category", "user_prompt")} for item in catalog]}
    item = next((item for item in catalog if item["id"] == identifier), None)
    if item is None:
        raise ValueError("Choose a skill from list_skills")
    return {"id": item["id"], "name": item["name"], "steps": item.get("steps", []), "contract": item.get("contract", {}),
            "text": (app.SKILL_ROOT / item["id"] / "SKILL.md").read_text(encoding="utf-8")}

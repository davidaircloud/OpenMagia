"""Huashu Motion films for MCP agents and the Magia side sheet.

Both paths follow the reviewed-generation rule every other generation uses:
a proposal is prepared first, nothing is made until it is applied, and the
film then runs on the motion worker (outside the H3 queue).
"""
import copy
import re
import time
import uuid

import editor_service

TEMPLATE_WORDS = (
    ("whiteboard", r"whiteboard|marker|doodle|hand[- ]?drawn"),
    ("kurzgesagt", r"science|explainer|planet|concept|kurzgesagt"),
    ("blank", r"\b(?:stat|statistic|number|figure|percent|title card)\b"),
    ("kinetic-type", r"kinetic|typograph|words?|list|steps?|launch"),
)
TRIGGER = re.compile(r"\b(?:motion[- ](?:film|graphics?|video|clip|card|title)s?|huashu)\b", re.I)


def _motion(app):
    return app.huashu_motion


def catalog(app):
    """Templates and their on-screen words, for list_motion_templates."""
    ready = bool(app.motion_engine_state()["ready"])
    return {"ready": ready,
            "install_hint": "" if ready else "Install Huashu Motion in Settings → Models → Skills.",
            "templates": _motion(app).templates() if ready else [],
            "notes": ["Words left empty are written from the prompt by the local text model.",
                      "Films are 16:9 and land in Media and at the end of the Video track.",
                      "Templates that need your screenshots, a talking-head video or the storytime "
                      "character are not offered yet."]}


def pick_template(message, canvas=None):
    if canvas and canvas.get("height", 0) > canvas.get("width", 0):
        return "whiteboard"
    text = str(message or "")
    for template_id, pattern in TEMPLATE_WORDS:
        if re.search(pattern, text, re.I):
            return template_id
    return "kinetic-type"


def propose(app, project, body):
    """Prepare a motion film. apply_inspector_edit starts it after the user confirms."""
    import production_service
    if body.get("revision") is not None and body.get("revision") != editor_service.revision(project):
        raise ValueError("The project changed. Inspect it before making a motion film.")
    if not app.motion_engine_state()["ready"]:
        raise ValueError("Install Huashu Motion in Settings → Models → Skills first.")
    motion = {"template": body.get("template") or pick_template(body.get("prompt"), project.get("canvas")),
              "fields": body.get("words") or {}, "duration": body.get("seconds")}
    if not isinstance(motion["fields"], dict) or not all(isinstance(v, str) for v in motion["fields"].values()):
        raise ValueError("Give words as text, keyed by the template's field ids.")
    scene = app.new_motion_scene(project, body.get("prompt"), motion, body.get("name"))
    template = next(t for t in _motion(app).templates() if t["id"] == scene["motion"]["template"])
    request = {"id": uuid.uuid4().hex[:16], "action": "motion", "kind": "video", "board_id": None,
               "shot_ids": [], "shots": [], "status": "approved", "created": time.time(), "scene_ids": [],
               "include_music": False, "motion_scene": scene}
    candidate = copy.deepcopy(project)
    candidate.setdefault("productionRequests", []).append(request)
    typed = scene["motion"]["fields"]
    seconds = scene["params"]["frames"] / app.FPS
    changes = ["Make a Huashu Motion film with the " + template["name"] + " template, "
               + str(round(seconds)) + " s, " + str(template["width"]) + "×" + str(template["height"]),
               ("Your words: " + "; ".join(k + " = " + v for k, v in typed.items())) if typed
               else "All words are written from the prompt",
               "Adds the film to Media and to the end of the Video track"]
    summary = [{"clip": scene["name"], "changes": changes}]
    return production_service.store(app, project, candidate, "Make motion film", summary, {"request_id": request["id"]})


def owns(app, slug, spec):
    project = app.load_project_slug(slug)
    return any(r.get("id") == spec.get("request_id") and r.get("action") == "motion"
               for r in project.get("productionRequests", []))


def dispatch(app, slug, spec):
    """Runs after the user applies the proposal."""
    with app.lock:
        project = app.load_project_slug(slug)
        request = next((r for r in project.get("productionRequests", []) if r["id"] == spec["request_id"]), None)
        if not request or request.get("status") not in ("approved", "dispatching") or request.get("scene_ids"):
            return
        scene = copy.deepcopy(request["motion_scene"])
        scene["id"] = "motion-" + request["id"][:12]
        if not any(s["id"] == scene["id"] for s in project.get("scenes", [])):
            project.setdefault("scenes", []).append(scene)
            project.setdefault("order", []).append(scene["id"])
        request.update(status="queued", scene_ids=[scene["id"]])
        app.save_project(project)
    app.enqueue_motion(scene["id"], slug)


def owns_board(app, slug, spec):
    project = app.load_project_slug(slug)
    return any(r.get("id") == spec.get("request_id") and r.get("action") == "produce" and r.get("engine") == "huashu-motion"
               for r in project.get("productionRequests", []))


def dispatch_board(app, slug, spec):
    """A storyboard on the Huashu Motion engine: one film per approved scene, as candidate takes."""
    import production_service
    with app.lock:
        project = app.load_project_slug(slug)
        request = next((r for r in project.get("productionRequests", []) if r["id"] == spec["request_id"]), None)
        if not request or request.get("status") not in ("approved", "dispatching"):
            return
        board = project.get("productionBoard") or {}
        if production_service.digest(board) != request.get("board_hash"):
            request.update(status="failed", error="Storyboard changed before dispatch. Prepare a new request.")
            app.save_project(project)
            return
        request.update(status="queued", scene_ids=[])
        films = []
        for shot in request["shots"]:
            sid = "prod-" + production_service.digest([request["id"], shot["id"]])[:16]
            request["scene_ids"].append(sid)
            if any(s["id"] == sid for s in project.get("scenes", [])):
                continue
            override = shot.get("render_override") or {}
            prompt = str(override.get("prompt") or shot.get("prompt") or "")
            if shot.get("caption"):
                prompt += " On-screen line: " + str(shot["caption"])
            motion = {"template": (shot.get("motion") or {}).get("template") or pick_template(prompt, project.get("canvas")),
                      "fields": (shot.get("motion") or {}).get("fields") or {},
                      "duration": override.get("seconds") or shot.get("seconds")}
            scene = app.new_motion_scene(project, prompt, motion, shot.get("name"), sid)
            scene.update(production={"request_id": request["id"], "board_id": request.get("board_id"),
                                     "shot_id": shot["id"], "role": "video"},
                         production_candidate=True)
            project.setdefault("scenes", []).append(scene)
            project.setdefault("order", []).append(sid)
            films.append(sid)
            for current in board.get("scenes", []):
                if current["id"] == shot["id"]:
                    current["video_scene_id"] = sid
        music = None
        if request.get("include_music"):
            music = "prod-" + production_service.digest([request["id"], "music"])[:16]
            if not any(s["id"] == music for s in project["scenes"]):
                project["scenes"].append(production_service.new_scene(
                    app, project, music, request.get("music_brief") or "Instrumental cinematic underscore", "music",
                    {"request_id": request["id"], "board_id": board.get("id"), "role": "music"}))
                project["order"].append(music)
            request["scene_ids"].append(music)
        app.save_project(project)
    for sid in films:
        app.enqueue_motion(sid, slug)
    if music:
        with app.job_lock:
            if music != app.active_job and music not in app.queue:
                app.queue.append(music)
        app.pump_queue(app.load_project_slug(slug))


def chat(app, project, message, body):
    """Magia: "make a motion film about …" becomes a reviewable proposal."""
    if body.get("workspace") == "storyboard" or not TRIGGER.search(message or ""):
        return None
    if re.search(r"^(?:what|why|how|which)\b", message.strip(), re.I) and "?" in message:
        templates = catalog(app)
        if not templates["ready"]:
            return {"reply": "Huashu Motion isn't installed. Install it in Settings → Models → Skills, "
                             "then ask me to make a motion film.", "mode": "guided", "suggestions": []}
        names = ", ".join(t["name"] for t in templates["templates"])
        return {"reply": "I can make motion films with these templates: " + names
                         + ". Tell me what the film is about and I'll prepare it for you to review.",
                "mode": "guided", "suggestions": []}
    if not app.motion_engine_state()["ready"]:
        return {"reply": "Huashu Motion isn't installed yet. Install it in Settings → Models → Skills, "
                         "then ask again.", "mode": "guided", "suggestions": []}
    seconds = re.search(r"(\d+(?:\.\d+)?)\s*(?:seconds?|secs?|s\b)", message, re.I)
    result = propose(app, project, {"prompt": message, "template": pick_template(message, project.get("canvas")),
                                    "seconds": float(seconds[1]) if seconds else None})
    return {"reply": "Review this motion film before applying. Nothing is made until you apply it.",
            "mode": "guided", "suggestions": [], **result}

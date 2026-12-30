"""Projects and media for MCP agents: list, create, open, and import files.

Creating or opening a project changes the project shown in the open editor,
so both are two-step: the first call describes what will happen, and only a
second call with confirmed: true does it, after the user agreed.
"""
import base64
import binascii
import shutil
import uuid
from pathlib import Path

import editor_service

ASPECTS = {"16:9": (896, 512), "9:16": (512, 896), "1:1": (512, 512), "4:3": (1024, 768)}
MEDIA_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp",
                    ".mp4", ".mov", ".m4v", ".webm", ".mkv",
                    ".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg", ".opus"}
MAX_BYTES = 4 * 1024 ** 3
MAX_INLINE = 40 * 1024 ** 2


def _summary(app, row):
    return {"slug": row["slug"], "name": row.get("name"), "active": row["slug"] == app.active_slug(),
            "created": row.get("created")}


def exports(app, body):
    """Finished videos and songs on disk, in every project, without opening one."""
    rows = app.list_projects()
    slug = str(body.get("slug") or "")
    if slug and not any(row["slug"] == slug for row in rows):
        raise ValueError("No project has that slug. Call list_projects.")
    found = []
    for row in rows:
        if slug and row["slug"] != slug:
            continue
        files = {path.stem: path for path in (app.proj_dir(row["slug"]) / "media").glob("OpenMagia-*")
                 if path.suffix in (".mp4", ".mp3") and path.is_file()}
        for stem, path in files.items():
            if stem + "-captioned" in files or stem + "-subtitled" in files or stem + "-subtitled-captioned" in files:
                continue  # an earlier step of the same export
            stat = path.stat()
            found.append({"project": row["slug"], "project_name": row.get("name"), "file": path.name,
                          "path": str(path.resolve()), "bytes": stat.st_size, "exported": stat.st_mtime})
    found.sort(key=lambda item: item["exported"], reverse=True)
    return {"exports": found[:200], "total": len(found)}


def handle(app, action, body):
    if action == "export-list":
        return exports(app, body)
    if action == "project-list":
        return {"active": app.active_slug(), "projects": [_summary(app, row) for row in app.list_projects()]}
    if action == "project-create":
        name = str(body.get("name") or "").strip()
        if not name or len(name) > 120:
            raise ValueError("Give the new project a name of up to 120 characters.")
        aspect = body.get("aspect") or "16:9"
        if aspect not in ASPECTS:
            raise ValueError("Choose the aspect: 16:9, 9:16, 1:1 or 4:3.")
        current = app.active_slug()
        if not body.get("confirmed"):
            return {"confirmed": False, "name": name, "aspect": aspect,
                    "message": "This creates the project “" + name + "” (" + aspect + ") and opens it in the editor"
                               + (", in place of “" + current + "”" if current else "")
                               + ". Show this to the user; call again with confirmed: true once they agree."}
        with app.lock:
            project = app.create_project(name)
            width, height = ASPECTS[aspect]
            project["canvas"] = {"width": width, "height": height}
            app.save_project(project)
        return {"confirmed": True, "project": project["slug"], "name": project["name"],
                "revision": editor_service.revision(project), "canvas": project["canvas"],
                "message": "Created and opened. Use this project slug and revision in the other tools."}
    if action == "project-open":
        slug = str(body.get("slug") or "")
        if not any(row["slug"] == slug for row in app.list_projects()):
            raise ValueError("No project has that slug. Call list_projects.")
        if not body.get("confirmed"):
            return {"confirmed": False, "slug": slug,
                    "message": "This opens “" + slug + "” in the editor in place of “" + str(app.active_slug())
                               + "”. Call again with confirmed: true once the user agrees."}
        with app.lock:
            app.set_active(slug)
            project = app.load_project()
        return {"confirmed": True, "project": slug, "revision": editor_service.revision(project)}
    raise ValueError("Unknown project tool")


def import_media(app, body):
    """Copy one image, video or sound into the active project's Media."""
    name = str(body.get("name") or "").strip()
    path, data = body.get("path"), body.get("data_base64")
    if bool(path) == bool(data):
        raise ValueError("Give either path (a file on this Mac) or data_base64 with a file name.")
    if path:
        source = Path(str(path)).expanduser()
        if not source.is_absolute():
            raise ValueError("Use an absolute file path on this Mac.")
        if not source.is_file():
            raise ValueError("No file at that path.")
        extension = source.suffix.lower()
        if extension not in MEDIA_EXTENSIONS:
            raise ValueError("Only images, videos and sound files can be imported.")
        if source.stat().st_size > MAX_BYTES:
            raise ValueError("That file is larger than 4 GB.")
        name = name or source.stem
    else:
        extension = Path(name).suffix.lower()
        if extension not in MEDIA_EXTENSIONS:
            raise ValueError("Give a file name with its extension, such as screenshot.png.")
        try:
            raw = base64.b64decode(str(data), validate=True)
        except (binascii.Error, ValueError):
            raise ValueError("data_base64 is not valid base64.") from None
        if len(raw) > MAX_INLINE:
            raise ValueError("Send files over 40 MB by path instead.")
        name = Path(name).stem
    with app.lock:
        project = app.load_project()
        if body.get("project") != project["slug"]:
            raise ValueError("The active project changed. Inspect it again.")
        uid = uuid.uuid4().hex[:10]
        target = app.proj_uploads_dir(project) / (uid + extension)
        target.parent.mkdir(parents=True, exist_ok=True)
    if path:
        shutil.copyfile(source, target)
        with target.open("rb") as handle:
            head = handle.read(16)
    else:
        target.write_bytes(raw)
        head = raw[:16]
    kind = app.sniff_kind(head, extension)
    thumb = None
    if kind == "video":
        folder = app.proj_media_dir(project) / "thumbs"
        folder.mkdir(parents=True, exist_ok=True)
        try:
            if app.nle.make_thumb(target, folder / (uid + ".jpg")):
                thumb = "/media/thumbs/" + uid + ".jpg"
        except Exception:
            pass
    with app.lock:
        project = app.load_project()
        try:
            media = app.add_media(project, target, name[:120] or "Imported", kind, "import")
        except Exception:
            target.unlink(missing_ok=True)
            raise ValueError("That file could not be read as an image, video or sound.") from None
        if thumb:
            media["thumb"] = thumb
        app.save_project(project)
    return {"media": {k: media.get(k) for k in ("id", "name", "kind", "duration", "w", "h", "hasAudio")},
            "revision": editor_service.revision(project),
            "message": "Imported into Media. Use propose_media_sequence to place it, or reference its id in storyboard scenes."}

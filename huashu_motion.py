"""Optional Huashu Motion engine skill: install, inspect and remove.

Huashu Motion (MIT, (c) 2026 Huashu) writes motion films as one HTML + GSAP
page. Nothing from it is committed to OpenMagia: the pinned npm package is
downloaded on request into addons/huashu-motion/, together with a private
Node.js runtime when the computer has no Node 22+. GSAP arrives inside that
package under its own license, so OpenMagia never ships it.

Everything Huashu Motion keeps on disk is pointed into the add-on folder, so
Uninstall removes exactly one folder recorded in the install receipt.
"""
import base64
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import posixpath
import re
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parent
ADDONS = ROOT / "addons"
HOME = ADDONS / "huashu-motion"
PACKAGE = HOME / "package"
NODE_HOME = HOME / "node"
DATA_HOME = HOME / "home"
RECEIPT = HOME / "installed.json"
BIN = HOME / "bin"

ID = "huashu-motion"
NAME = "Huashu Motion"
VERSION = "0.6.1"
PACKAGE_URL = "https://registry.npmjs.org/huashu-motion/-/huashu-motion-0.6.1.tgz"
PACKAGE_INTEGRITY = ("sha512-TXzOsX6xC9J4U9MU8rmUR1e2qhgzPeGtFRDFtFxSd31EENWX297lYnCPl"
                     "osv/LsSnpWwU0ID/UI6Rm6edreMIQ==")
REGISTRY_URL = "https://registry.npmjs.org/huashu-motion"
SOURCE_URL = "https://github.com/alchaincyf/huashu-motion"
# Huashu Motion's own studio app is never installed: OpenMagia is the editor.
SKIPPED = ("package/studio/",)

NODE_MIN_MAJOR = 22
NODE_VERSION = "22.24.0"
NODE_BUILDS = {
    "darwin-arm64": ("node-v22.24.0-darwin-arm64.tar.gz",
                     "3c50870c74752340f1413be9b5005f1b1d71dbbe8e1a890a9425568614a75b5b"),
    "darwin-x64": ("node-v22.24.0-darwin-x64.tar.gz",
                   "c31d8e8e0312aa534472f9bbc08745cc00df11ec32038a29a52c34a486478741"),
    "linux-arm64": ("node-v22.24.0-linux-arm64.tar.gz",
                    "c43161714546e5d65752727747aa2cec49248b03429bc26d406a8c1b097cee85"),
    "linux-x64": ("node-v22.24.0-linux-x64.tar.gz",
                  "041b90ba23e6cdf953295aa9eb437e4eba1e161eb492d52b63c1860ae428a463"),
    "win-x64": ("node-v22.24.0-win-x64.zip",
                "4263b6f719b291ceec663d4416100e745429f3981e76eb97d362409e635e3366"),
}

# OpenMagia's FFmpeg add-on has no ffprobe, which `om` needs to render. When
# none is found, a static ffprobe is downloaded into the add-on's bin folder
# (FFmpeg builds published on npm by ffprobe-installer, checksum pinned).
FFPROBE_BUILDS = {
    "darwin-arm64": ("https://registry.npmjs.org/@ffprobe-installer/darwin-arm64/-/darwin-arm64-5.0.1.tgz",
                     "sha512-vwNCNjokH8hfkbl6m95zICHwkSzhEvDC3GVBcUp5HX8+4wsX10SP3B+bGur7XUzTIZ4cQpgJmEIAx6TUwRepMg==", 18),
    "darwin-x64": ("https://registry.npmjs.org/@ffprobe-installer/darwin-x64/-/darwin-x64-5.1.0.tgz",
                   "sha512-J+YGscZMpQclFg31O4cfVRGmDpkVsQ2fZujoUdMAAYcP0NtqpC49Hs3SWJpBdsGB4VeqOt5TTm1vSZQzs1NkhA==", 79),
    "linux-x64": ("https://registry.npmjs.org/@ffprobe-installer/linux-x64/-/linux-x64-5.2.0.tgz",
                  "sha512-D3UeqTLYPNs7pBWPLUYGehPdRVqU8eACox4OZy3pZUZatxye2YKlvBwEfaLdL1v2Z4FOAlLUhms0kY8m8kqSRA==", 79),
    "linux-arm64": ("https://registry.npmjs.org/@ffprobe-installer/linux-arm64/-/linux-arm64-5.2.0.tgz",
                    "sha512-X1VvWtlLs6ScP73biVLuHD5ohKJKsMTa0vafCESOen4mOoNeLAYbxOVxDWAdFz9cpZgRiloFj5QD6nDj8E28yQ==", 50),
    "win-x64": ("https://registry.npmjs.org/@ffprobe-installer/win32-x64/-/win32-x64-5.1.0.tgz",
                "sha512-jMGYeAgkrdn4e2vvYt/qakgHRE3CPju4bn5TmdPfoAm1BlX1mY9cyMd8gf5vSzI8gH8Zq5WQAyAkmekX/8TSTg==", 81),
}
PACKAGE_MB = 23
NODE_MB = 190

# The same places Huashu Motion's own `om` looks, in the same order.
CHROME_PATHS = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
    "/usr/bin/google-chrome", "/usr/bin/google-chrome-stable", "/usr/bin/chromium",
    "/usr/bin/chromium-browser", "/usr/bin/microsoft-edge", "/snap/bin/chromium",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
)

# Shown in Settings and the Skills Center. Huashu Motion's bundled parts keep
# their own licenses (see the package's THIRD_PARTY.md).
NOTICES = [
    {"name": "Huashu Motion", "text": "© 2026 Huashu · MIT · optional motion films"},
    {"name": "GSAP 3.14.2", "text": "Webflow · GSAP Standard License · used inside motion films"},
    {"name": "three.js r186", "text": "MIT · used by 3D motion templates"},
    {"name": "Motion fonts (27)", "text": "SIL Open Font License 1.1"},
    {"name": "Huashu Motion music library", "text": "AI-generated by Huashu · public-domain-style dedication, no warranty"},
    {"name": "“Bean Huashu” character", "text": "© Huashu · not MIT · demo use only, not used"},
]


# --- what the computer already has ----------------------------------------

def platform_key():
    machine = platform.machine().lower()
    arch = "arm64" if machine in ("arm64", "aarch64") else "x64" if machine in ("x86_64", "amd64") else machine
    system = "darwin" if sys.platform == "darwin" else "win" if os.name == "nt" else "linux"
    return f"{system}-{arch}"


def _node_major(binary):
    try:
        run = subprocess.run([str(binary), "--version"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None, ""
    match = re.match(r"v(\d+)\.", (run.stdout or "").strip())
    return (int(match.group(1)), run.stdout.strip()) if run.returncode == 0 and match else (None, "")


def private_node():
    folder = NODE_HOME / "current"
    return folder / ("node.exe" if os.name == "nt" else "bin/node")


def find_node():
    """Node 22+: OpenMagia's private copy first, then one already installed.

    Pinokio puts its bundled Node on PATH, so under Pinokio nothing is downloaded.
    """
    candidates = [("private", private_node())]
    system = shutil.which("node")
    if system:
        candidates.append(("system", Path(system)))
    for source, binary in candidates:
        if not binary.is_file():
            continue
        major, version = _node_major(binary)
        if major and major >= NODE_MIN_MAJOR:
            return {"ok": True, "path": str(binary), "version": version, "source": source}
    return {"ok": False, "path": "", "version": "", "source": "",
            "message": "Node 22 or newer is needed; OpenMagia downloads a private copy on install."}


def find_chrome():
    override = os.environ.get("OM_CHROME")
    for path in ([override] if override else []) + list(CHROME_PATHS):
        if path and Path(path).is_file():
            return {"ok": True, "path": path}
    return {"ok": False, "path": "", "url": "https://www.google.com/chrome/",
            "message": "No Chrome, Chromium, Edge or Brave found. Motion films need one installed to preview and render."}


def find_ffmpeg():
    found = {}
    for tool in ("ffmpeg", "ffprobe"):
        name = tool + (".exe" if os.name == "nt" else "")
        local = next((folder / name for folder in (ADDONS / "ffmpeg" / "bin", BIN) if (folder / name).is_file()), None)
        found[tool] = str(local) if local else (shutil.which(tool) or "")
    ok = all(found.values())
    message = "" if found["ffmpeg"] else "Needs Generation tools from Add-ons."
    return {"ok": ok, "path": found["ffmpeg"], "ffprobe": found["ffprobe"], "message": message}


def requirements():
    return {"node": find_node(), "chrome": find_chrome(), "ffmpeg": find_ffmpeg()}


# --- install state ----------------------------------------------------------

def _folder_size(path):
    total = 0
    for item in Path(path).rglob("*"):
        try:
            if item.is_file() and not item.is_symlink():
                total += item.stat().st_size
        except OSError:
            pass
    return total


def read_receipt():
    try:
        value = json.loads(RECEIPT.read_text())
        return value if isinstance(value, dict) else None
    except (OSError, ValueError):
        return None


def om_script():
    return PACKAGE / "cli" / "om.js"


def skill_file():
    return PACKAGE / "skills" / "huashu-motion" / "SKILL.md"


def state(include_size=True):
    receipt = read_receipt()
    installed = bool(receipt) and receipt.get("version") == VERSION and om_script().is_file() and skill_file().is_file()
    needs = requirements()
    download_mb = PACKAGE_MB + (0 if needs["node"]["ok"] else NODE_MB)
    if not needs["ffmpeg"]["ffprobe"]:
        download_mb += FFPROBE_BUILDS.get(platform_key(), ("", "", 0))[2]
    return {
        "id": ID, "name": NAME, "version": (receipt or {}).get("version") or VERSION,
        "disk_gb": max(0.1, round(download_mb / 1024, 1)),
        "requirements_met": needs["chrome"]["ok"] and bool(needs["ffmpeg"]["path"]),
        "pinned_version": VERSION, "installed": installed, "present": HOME.exists(),
        "ready": installed and needs["node"]["ok"] and needs["chrome"]["ok"] and needs["ffmpeg"]["ok"],
        "path": str(HOME), "size_bytes": _folder_size(HOME) if include_size and HOME.exists() else 0,
        "installed_at": (receipt or {}).get("installed_at"), "requirements": needs,
        "source": SOURCE_URL, "license": "MIT", "author": "Huashu",
    }


def skill_entry():
    """The Skills Center card. Engine skills are kept apart from prompt skills."""
    current = state(include_size=False)
    return {
        "id": ID, "name": NAME, "kind": "engine", "type": "video", "category": "engine", "scope": "engine",
        "icon": "◐", "author": "Huashu", "license": "MIT", "version": current["version"],
        "installed": current["installed"], "ready": current["ready"], "source": SOURCE_URL,
        "source_label": "Engine skill",
        "description": ("Motion graphics, launch films and explainers written as code by an AI model and drawn "
                        "in your own Chrome. Works on any computer."),
        "notices": NOTICES,
    }


def skill_markdown():
    if not state(include_size=False)["installed"]:
        raise ValueError("Install Huashu Motion from Settings → Models → Skills to read its rulebook.")
    return skill_file().read_text(encoding="utf-8")


def om_env(base=None):
    """Environment for running `om`: Node on PATH, every cache inside the add-on."""
    env = dict(os.environ if base is None else base)
    node = find_node()
    if node["ok"]:
        env["PATH"] = str(Path(node["path"]).parent) + os.pathsep + env.get("PATH", "")
    for folder in (BIN, ADDONS / "ffmpeg" / "bin"):
        if folder.is_dir():
            env["PATH"] = str(folder) + os.pathsep + env.get("PATH", "")
    env.update(OM_HOME=str(DATA_HOME / ".huashu-motion"),
               OM_MUSIC=str(DATA_HOME / "cache" / "music"),
               OM_SAMPLES=str(DATA_HOME / "cache" / "samples"))
    # Voice models are cached under the home folder, so point it here too.
    env["HOME"] = str(DATA_HOME)
    if os.name == "nt":
        env["USERPROFILE"] = str(DATA_HOME)
    return env


def om_command(*args):
    node = find_node()
    if not node["ok"] or not om_script().is_file():
        raise ValueError("Huashu Motion is not installed.")
    return [node["path"], str(om_script()), *map(str, args)]


# --- install ------------------------------------------------------------------

def _download(url, target, report, label):
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")
    with urllib.request.urlopen(url, timeout=60) as response, partial.open("wb") as out:
        total = int(response.headers.get("Content-Length") or 0)
        done, last = 0, -1
        while True:
            chunk = response.read(1 << 20)
            if not chunk:
                break
            out.write(chunk)
            done += len(chunk)
            if total:
                percent = min(100, done * 100 // total)
                if percent != last:
                    report(label, percent)
                    last = percent
    partial.replace(target)
    return target


def _safe_member(name, root):
    path = PurePosixPath(name.replace("\\", "/"))
    if path.is_absolute() or ".." in path.parts or not path.parts or path.parts[0] != root:
        raise ValueError(f"Unexpected file in download: {name}")
    return path


def _extract_tar(archive, destination, root, skip=()):
    with tarfile.open(archive) as package:
        for member in package.getmembers():
            path = _safe_member(member.name, root)
            if any(str(path).startswith(prefix) or str(path) + "/" == prefix for prefix in skip):
                continue
            if member.issym() or member.islnk():
                if root == "package":
                    raise ValueError(f"Unexpected link in download: {member.name}")
                base = "" if member.islnk() else str(path.parent)
                resolved = posixpath.normpath(posixpath.join(base, member.linkname))
                if member.linkname.startswith("/") or not (resolved + "/").startswith(root + "/"):
                    raise ValueError(f"Unsafe link in download: {member.name}")
            elif not (member.isfile() or member.isdir()):
                raise ValueError(f"Unexpected entry in download: {member.name}")
            target = destination / Path(*path.parts)
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists() or target.is_symlink():
                target.unlink()
            if member.isfile():
                with package.extractfile(member) as source, target.open("wb") as out:
                    shutil.copyfileobj(source, out)
                os.chmod(target, 0o755 if member.mode & 0o111 else 0o644)
            elif member.islnk():
                shutil.copy2(destination / Path(*PurePosixPath(resolved).parts), target)
            else:
                os.symlink(member.linkname, target)


def _verify_integrity(archive, integrity):
    algorithm, expected = integrity.split("-", 1)
    digest = hashlib.new(algorithm, Path(archive).read_bytes()).digest()
    if base64.b64encode(digest).decode() != expected:
        raise ValueError("The download failed its checksum. Nothing was installed.")


def _install_node(report):
    key = platform_key()
    if key not in NODE_BUILDS:
        raise ValueError(f"No Node.js build for {key}. Install Node 22 or newer and try again.")
    filename, sha256 = NODE_BUILDS[key]
    downloads = HOME / "downloads"
    archive = _download(f"https://nodejs.org/dist/v{NODE_VERSION}/{filename}", downloads / filename,
                        report, "Downloading Node.js")
    if hashlib.sha256(archive.read_bytes()).hexdigest() != sha256:
        raise ValueError("Node.js download failed its checksum. Nothing was installed.")
    report("Unpacking Node.js")
    staging = NODE_HOME / "staging"
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    root = filename[:-len(".tar.gz")] if filename.endswith(".tar.gz") else filename[:-len(".zip")]
    if filename.endswith(".zip"):
        with zipfile.ZipFile(archive) as package:
            for name in package.namelist():
                _safe_member(name, root)
            package.extractall(staging)
    else:
        _extract_tar(archive, staging, root)
    current = NODE_HOME / "current"
    if current.exists():
        shutil.rmtree(current)
    (staging / root).replace(current)
    shutil.rmtree(staging, ignore_errors=True)
    archive.unlink(missing_ok=True)


def _install_ffprobe(report):
    key = platform_key()
    if key not in FFPROBE_BUILDS:
        raise ValueError(f"No ffprobe build for {key}. Install FFmpeg with ffprobe and try again.")
    url, checksum, _ = FFPROBE_BUILDS[key]
    archive = _download(url, HOME / "downloads" / "ffprobe.tgz", report, "Downloading ffprobe")
    _verify_integrity(archive, checksum)
    name = "ffprobe.exe" if key.startswith("win") else "ffprobe"
    with tarfile.open(archive) as package:
        member = package.getmember("package/" + name)
        if not member.isfile():
            raise ValueError("Unexpected ffprobe download.")
        BIN.mkdir(parents=True, exist_ok=True)
        target = BIN / name
        with package.extractfile(member) as source, target.open("wb") as out:
            shutil.copyfileobj(source, out)
    os.chmod(target, 0o755)
    archive.unlink(missing_ok=True)


def install(report, update=False):
    """Download the pinned Huashu Motion package and, if needed, Node.js.

    report(message, progress=None) is called with plain-language progress.
    """
    HOME.mkdir(parents=True, exist_ok=True)
    node = find_node()
    if not node["ok"]:
        _install_node(report)
        node = find_node()
        if not node["ok"]:
            raise ValueError("Node.js was downloaded but does not start on this computer.")
    ffmpeg = find_ffmpeg()
    if not ffmpeg["path"]:
        raise ValueError("Install Generation tools from Add-ons first. Motion films need FFmpeg.")
    if not ffmpeg["ffprobe"]:
        _install_ffprobe(report)
    if not update or not state(include_size=False)["installed"]:
        downloads = HOME / "downloads"
        archive = _download(PACKAGE_URL, downloads / f"huashu-motion-{VERSION}.tgz", report,
                            "Downloading Huashu Motion")
        _verify_integrity(archive, PACKAGE_INTEGRITY)
        report("Unpacking Huashu Motion")
        staging = HOME / "staging"
        if staging.exists():
            shutil.rmtree(staging)
        staging.mkdir()
        _extract_tar(archive, staging, "package", SKIPPED)
        if PACKAGE.exists():
            shutil.rmtree(PACKAGE)
        (staging / "package").replace(PACKAGE)
        shutil.rmtree(staging, ignore_errors=True)
        shutil.rmtree(downloads, ignore_errors=True)
    report("Checking Huashu Motion")
    run = subprocess.run(om_command("--version"), capture_output=True, text=True, timeout=60, env=om_env())
    if run.returncode != 0 or run.stdout.strip() != VERSION:
        raise ValueError("Huashu Motion was unpacked but does not start: " + (run.stderr or run.stdout).strip()[-300:])
    for folder in ("cache", ".huashu-motion"):
        (DATA_HOME / folder).mkdir(parents=True, exist_ok=True)
    receipt = {"id": ID, "version": VERSION, "path": str(HOME.resolve()), "receipt": [str(HOME.resolve())],
               "node": {"source": node["source"], "version": node["version"]},
               "installed_at": int(time.time())}
    temporary = RECEIPT.with_suffix(".tmp")
    temporary.write_text(json.dumps(receipt, indent=2) + "\n")
    temporary.replace(RECEIPT)
    return receipt


def latest_upstream_version(timeout=10):
    try:
        with urllib.request.urlopen(REGISTRY_URL + "/latest", timeout=timeout) as response:
            return str(json.loads(response.read().decode("utf-8")).get("version") or "")
    except (OSError, ValueError):
        return ""


def update_message(latest):
    if latest and latest != VERSION:
        return (f"Huashu Motion {VERSION} is installed, the version OpenMagia has tested. "
                f"Version {latest} is out upstream; OpenMagia will move to it after testing.")
    return f"Huashu Motion {VERSION} is installed and up to date."


# --- uninstall ----------------------------------------------------------------

def uninstall():
    """Delete addons/huashu-motion/ and nothing else, guarded by the receipt."""
    target = HOME.resolve()
    if target.parent != ADDONS.resolve() or target.name != ID:
        raise ValueError("Huashu Motion's folder is not where OpenMagia installed it.")
    receipt = read_receipt()
    if not receipt or str(target) not in {str(Path(p).resolve()) for p in receipt.get("receipt") or []}:
        if not HOME.exists():
            raise ValueError("Huashu Motion is not installed.")
        # A failed first install leaves a folder without a receipt; it is still ours.
        if RECEIPT.exists():
            raise ValueError("OpenMagia has no safe Huashu Motion installation receipt.")
    shutil.rmtree(target)
    return {"ok": True, "removed": str(target)}


# --- quick films ----------------------------------------------------------------
#
# Phase 2 "Quick" path from the plan: pick a template, fill its words, render.
# Only templates that need nothing but words are offered. The others want your
# own screenshots or a talking-head video (later phases), and storytime uses
# the "bean Huashu" character, which is not MIT and stays hidden.

# The only template that lays itself out again for a tall video.
PORTRAIT_TEMPLATE = "whiteboard"
QUICK_TEMPLATES = {
    "kinetic-type": "Kinetic type",
    "whiteboard": "Whiteboard",
    "kurzgesagt": "Flat science explainer",
    "blank": "Title and number",
}
# Everyday names for each template's word fields, read from the templates' own
# (Chinese) descriptions. A group is what one page or point of the film shows;
# "optional" groups can be left out, and the film then skips that page or point.
# label, help (shown as a tooltip, with an example), group, optional group.
FIELD_GUIDE = {
    "kinetic-type": {
        "titleWord": ("Big title", "The first big word or two on screen. Example: OpenMagia", "Opening", False),
        "titleSub": ("Line under the title", "A short line under the big title. Example: your films, made locally", "Opening", False),
        "item1": ("Main word", "The big word of this page. Example: Plan", "Page 1", False),
        "item1Sub": ("Supporting line", "One short line under the main word. Example: sketch every scene first", "Page 1", False),
        "item1Key": ("Word to color", "One word from the supporting line, shown in color. Example: every scene", "Page 1", False),
        "item1Label": ("Corner tag", "A small tag in the top corner. Example: Step 01", "Page 1", False),
        "item2": ("Main word", "The big word of this page. Example: Generate", "Page 2", True),
        "item2Sub": ("Supporting line", "One short line under the main word. Example: every shot on your Mac", "Page 2", True),
        "item2Key": ("Word to color", "One word from the supporting line, shown in color. Example: your Mac", "Page 2", True),
        "item2Label": ("Corner tag", "A small tag in the top corner. Example: Step 02", "Page 2", True),
        "item3": ("Main word", "The big word of this page. Example: Edit", "Page 3", True),
        "item3Sub": ("Supporting line", "One short line under the main word. Example: cut it together with Magia", "Page 3", True),
        "item3Key": ("Word to color", "One word from the supporting line, shown in color. Example: Magia", "Page 3", True),
        "item3Label": ("Corner tag", "A small tag in the top corner. Example: Step 03", "Page 3", True),
        "highlightWord": ("Word to highlight at the end", "Brushed like a highlighter on the last page. It must be part of that page's main word. Example: Edit", "Ending", False),
    },
    "whiteboard": {
        "title": ("Title", "Written across the top of the board. Example: Why local AI keeps footage private", "Title", False),
        "point1": ("Point", "A short sentence written on the board. Example: your clips never leave your Mac", "Point 1", False),
        "draw1Text": ("Drawing caption", "A few words under the little drawing next to this point. Example: no upload", "Point 1", False),
        "point2": ("Point", "A short sentence written on the board. Example: the models run on your own chip", "Point 2", True),
        "draw2Text": ("Drawing caption", "A few words under the little drawing next to this point. Example: on device", "Point 2", True),
        "point3": ("Point", "A short sentence written on the board. Example: nothing to share unless you export", "Point 3", True),
        "draw3Text": ("Drawing caption", "A few words under the little drawing next to this point. Example: you decide", "Point 3", True),
    },
    "kurzgesagt": {
        "title": ("Title", "Floats in at the top, letter by letter. Example: What is inside OpenMagia?", "Title", False),
        "center": ("Center", "The name on the big planet in the middle. Example: OpenMagia", "Outer view", False),
        "point1": ("Orbit 1", "A short label circling the center. Example: video model", "Outer view", True),
        "point2": ("Orbit 2", "A short label circling the center. Example: music model", "Outer view", True),
        "point3": ("Orbit 3", "A short label circling the center. Example: editor", "Outer view", True),
        "dive": ("Zoomed-in center", "The camera dives into one part; this names the new center. Example: Magia", "Zoomed in", False),
        "point4": ("Inner orbit 1", "A label circling the zoomed-in center. Example: suggestions", "Zoomed in", True),
        "point5": ("Inner orbit 2", "A label circling the zoomed-in center. Example: review cards", "Zoomed in", True),
    },
    "blank": {
        "kicker": ("Small heading", "Small capital letters above the title. Example: OPENMAGIA", "Title card", False),
        "title": ("Title", "The main line. Example: Your films, made on your Mac", "Title card", False),
        "subtitle": ("Subtitle", "A short line under the title. Example: plan, generate and edit locally", "Title card", False),
        "statLabel": ("Words beside the number", "Shown next to the big number (the number itself is always 100). Example: % on your own Mac", "Title card", False),
    },
}
_NOT_TEXT = re.compile(r"(image|screen|shot|svg|talk|palette|series|rect|colors?|curve\d*)$", re.IGNORECASE)
_template_cache = {}


def humanize(var_id):
    """titleWord -> Title word, item1Sub -> Item 1 sub."""
    words = re.sub(r"(?<=[a-z])(?=[A-Z0-9])|(?<=[0-9])(?=[A-Za-z])", " ", str(var_id)).lower().split()
    text = " ".join(words)
    return text[:1].upper() + text[1:]


def field_info(template_id, var_id):
    guide = FIELD_GUIDE.get(template_id, {}).get(var_id)
    if not guide:
        return {"id": var_id, "label": humanize(var_id), "help": "", "group": "Words", "optional": False}
    label, help_text, group, optional = guide
    return {"id": var_id, "label": label, "help": help_text, "group": group, "optional": optional}


def text_field(variable):
    value = variable.get("value")
    return (variable.get("type") == "string" and not _NOT_TEXT.search(str(variable.get("id") or ""))
            and not str(value or "").lstrip().startswith(("[", "{")))


def _run(args, cwd, timeout=120, on_process=None):
    """Run one om command; on_process lets the caller cancel a long render."""
    proc = subprocess.Popen(om_command(*args), cwd=str(cwd), env=om_env(), stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, start_new_session=True)
    if on_process:
        on_process(proc)
    try:
        output, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        output, _ = proc.communicate()
        raise RuntimeError(f"Huashu Motion took longer than {timeout // 60} minutes: om {args[0]}")
    finally:
        if on_process:
            on_process(None)
    if proc.returncode:
        tail = "\n".join((output or "").strip().splitlines()[-6:])
        raise RuntimeError(f"om {args[0]} failed: {tail or 'no output'}")
    return output or ""


def scan(folder):
    return json.loads(_run(["scan", str(folder)], Path(folder).parent))


def templates():
    """The Quick templates with the words each one shows on screen."""
    if not state(include_size=False)["ready"]:
        return []
    if VERSION in _template_cache:
        return _template_cache[VERSION]
    result = []
    for template_id, name in QUICK_TEMPLATES.items():
        folder = PACKAGE / "templates" / template_id
        try:
            manifest = json.loads((folder / "template.json").read_text(encoding="utf-8"))
            found = scan(folder)
        except (OSError, ValueError, RuntimeError):
            continue
        variables = found.get("variables") or []
        duration = next((v.get("value") for v in variables if v.get("id") == "duration"), None)
        result.append({
            "id": template_id, "name": name, "summary": manifest.get("summary", ""),
            "aspect": manifest.get("aspect", "16:9"), "width": found.get("width"), "height": found.get("height"),
            "duration": duration,
            "fields": [field_info(template_id, v["id"]) for v in variables if text_field(v)],
        })
    _template_cache[VERSION] = result
    return result


def fill_instruction(template, prompt, fixed):
    """Ask a text model for the on-screen words, as JSON keyed by field id."""
    empty = [f for f in template["fields"] if not str(fixed.get(f["id"]) or "").strip()]
    # Field descriptions without their examples, so the model writes about the idea, not the example.
    lines = "\n".join(f'- {f["id"]} ({f.get("group", "")}, {f["label"]}): '
                      + (f.get("help") or f["label"]).split(" Example:")[0] for f in empty)
    given = "\n".join(f"- {key}: {value}" for key, value in fixed.items() if str(value).strip())
    return ("Write the on-screen words for a short motion-graphics film. Return JSON only, one object whose keys are "
            "exactly the field ids below and whose values are short strings: titles at most 5 words, other lines "
            "at most 8 words. Use the language of the idea. A field whose name ends in Key or is highlightWord must "
            "repeat a word that appears in its matching line. Use an empty string for a field the idea has no use "
            f"for.\nTemplate: {template['name']}. {template.get('summary', '')}\nFIELDS:\n{lines}\n"
            f"ALREADY WRITTEN BY THE USER:\n{given or 'nothing'}\nIDEA:\n{str(prompt)[:4000]}")


def parse_fill(data, template):
    ids = {f["id"] for f in template["fields"]}
    if not isinstance(data, dict):
        return {}
    return {key: re.sub(r"\s+", " ", str(value)).strip()[:120] for key, value in data.items()
            if key in ids and isinstance(value, (str, int, float))}


def tidy_values(template_id, values):
    """Keep the words the film needs consistent: a colored or highlighted word must be on screen."""
    if template_id != "kinetic-type":
        return values
    values = dict(values)
    for n in (1, 2, 3):
        key, line = values.get(f"item{n}Key", ""), values.get(f"item{n}Sub", "")
        if key and key.casefold() not in line.casefold():
            values[f"item{n}Key"] = line.split()[-1] if line.split() else ""
    last = next((values.get(f"item{n}", "") for n in (3, 2, 1) if values.get(f"item{n}", "").strip()), "")
    if values.get("highlightWord") and values["highlightWord"].casefold() not in last.casefold():
        values["highlightWord"] = last
    return values


def plain_fill(template, prompt):
    """No text model: the prompt's phrases go into the fields in order."""
    phrases = [p.strip(" -–—,;:") for p in re.split(r"(?<=[.!?])\s+|\n+|\s*[;|]\s*", str(prompt or "")) if p.strip(" -–—,;:")]
    return {field["id"]: (phrases[index][:120] if index < len(phrases) else "")
            for index, field in enumerate(template["fields"])}


def signature_off(work):
    """Huashu Motion's own switch for its end-of-film "Made with huashu-motion" mark.

    MIT allows removing it; credit stays in Settings → Licenses and NOTICE.md.
    """
    page = Path(work) / "index.html"
    html = page.read_text(encoding="utf-8")
    if 'data-om-signature=' not in html:
        html, count = re.subn(r"<html\b", '<html data-om-signature="off"', html, count=1, flags=re.IGNORECASE)
        if not count:
            raise RuntimeError("Huashu Motion's page has no <html> tag to switch the signature off.")
        page.write_text(html, encoding="utf-8")


END_CREDIT = "<span>made with <b>huashu-motion</b></span>"


def end_card_without_credit(work, values):
    """The "Title and number" template closes on a "made with huashu-motion" card; show the title there."""
    page = Path(work) / "index.html"
    html = page.read_text(encoding="utf-8")
    if END_CREDIT in html:
        import html as markup
        title = markup.escape(str(values.get("title") or ""))
        page.write_text(html.replace(END_CREDIT, f"<span><b>{title}</b></span>" if title else "<span></span>"),
                        encoding="utf-8")


def set_film_canvas(work, canvas):
    """Set the film's own size; the whiteboard template lays itself out again for portrait."""
    if not isinstance(canvas, dict) or set(canvas) != {"width", "height"} or any(
            type(canvas[key]) is not int or not 64 <= canvas[key] <= 7680 for key in ("width", "height")):
        raise ValueError("Canvas requires integer width/height 64..7680")

    def resize(tag, names):
        for name, value in zip(names, (canvas["width"], canvas["height"])):
            tag, count = re.subn(r"(?<![-\w])" + name + r"=['\"]\d+['\"]", f'{name}="{value}"', tag)
            if name.startswith("data-") and count != 1:
                raise ValueError("Missing composition " + name)
        return tag

    path = Path(work) / "index.html"
    html = path.read_text(encoding="utf-8")
    roots = list(re.finditer(r"<[^>]+data-composition-id=['\"]film['\"][^>]*>", html))
    if len(roots) != 1:
        raise ValueError("Cannot locate one native film composition")
    html = html[:roots[0].start()] + resize(roots[0].group(0), ("data-width", "data-height")) + html[roots[0].end():]
    html = re.sub(r"<canvas\b[^>]*>", lambda match: resize(match.group(0), ("width", "height")), html)
    path.write_text(html, encoding="utf-8")


def make_film(work, template_id, values, report=None, on_process=None, signature=False, canvas=None):
    """om new + om set + om render. Returns the rendered mp4."""
    if template_id not in QUICK_TEMPLATES:
        raise ValueError("Choose one of the Huashu Motion templates.")
    if not state(include_size=False)["ready"]:
        raise ValueError("Install Huashu Motion in Settings → Models → Skills first.")
    work = Path(work)
    if work.exists():
        shutil.rmtree(work)
    work.parent.mkdir(parents=True, exist_ok=True)
    report = report or (lambda *_: None)
    report("starting the film", 0)
    _run(["new", str(work), "--template", template_id], work.parent)
    if not signature:
        signature_off(work)
        end_card_without_credit(work, values)
    pairs = [f"{key}={value}" for key, value in values.items()
             if re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", str(key))]
    if pairs:
        report("writing the words", 1)
        _run(["set", *pairs, str(work)], work.parent)
    if canvas and canvas["height"] > canvas["width"]:
        if template_id != PORTRAIT_TEMPLATE:
            raise ValueError("This template has no portrait layout. Choose the whiteboard template for a tall video.")
        set_film_canvas(work, canvas)
    report("drawing in Chrome", 2)
    output = _run(["render", str(work), "--silent"], work.parent, timeout=1200, on_process=on_process)
    films = sorted((work / "out").glob("*.mp4"), key=lambda p: p.stat().st_mtime)
    named = [line.strip() for line in output.splitlines() if line.strip().endswith(".mp4")]
    film = Path(named[-1]) if named and Path(named[-1]).is_file() else (films[-1] if films else None)
    if not film:
        raise RuntimeError("Huashu Motion finished without writing a video.")
    return film

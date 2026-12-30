"""Managed ACE Music Flash release and local inference adapter."""
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import re
import subprocess
import tarfile
import tempfile
import urllib.request

ROOT = Path(__file__).resolve().parent
HOME = ROOT / "addons" / "ace-music"
CLI = HOME / "bin" / "acemusic"
NAME = "ACE Music V1 Flash"
VERSION = "v0.4.1"
RECEIPT = HOME / "installed.json"
PORT = int(os.environ.get("OPENMAGIA_ACE_PORT", "23779"))
HOST = "http://127.0.0.1:%d" % PORT


# The optional add-on: encoder and tokenizer for songs OpenMagia did not make, and
# the Hissyfilter. The tokenizer adapts the BF16 language model Flash already uses.
ENCODER_NAME = "ACE Music audio encoder"
ENCODER_FILES = {
    "audio-encoder/ms2/ms2_latent_encoder.safetensors": 163512480,
    "audio-encoder/tokenizer/flash-audiotok-lm-lora.safetensors": 250113600,
    "audio-encoder/tokenizer/flash-audiotok-lm-projector.safetensors": 34637536,
    "audio-encoder/hissyfilter/hissyfilter.safetensors": 952200,
    "lm/model.safetensors": 3896914424,
}
KEYS = tuple(note + " " + mode for note in
             ("C", "C#", "Db", "D", "D#", "Eb", "E", "F", "F#", "Gb", "G", "G#", "Ab", "A", "A#", "Bb", "B")
             for mode in ("major", "minor"))
TIME_SIGNATURES = ("2/4", "3/4", "4/4", "5/4", "6/8", "12/8")
MAX_SECONDS = 600
# What each edit is called and the times it takes.
EDITS = {
    "replace": "Section replaced",
    "insert": "Music inserted",
    "remove": "Section removed",
    "extend": "Extended",
    "continue": "Regenerated ending",
    "rerender": "Rendered again",
}


def encoder_ready():
    models = HOME / "models"
    return all((models / name).is_file() and (models / name).stat().st_size == size
               for name, size in ENCODER_FILES.items())


def installed_version():
    """The release recorded when the engine was installed, or None."""
    try:
        return str(json.loads(RECEIPT.read_text()).get("version") or "") or None
    except (OSError, ValueError):
        return None


def state():
    ready = CLI.is_file() and RECEIPT.is_file()
    if ready:
        try:
            files = json.loads(RECEIPT.read_text())["files"]
            ready = bool(files) and all((HOME / p).is_file() and (HOME / p).stat().st_size == size
                                       for p, size in files.items())
        except (OSError, ValueError, KeyError):
            ready = False
    return {"ready": ready, "present": HOME.exists(), "installed": ready,
            "name": NAME, "path": str(HOME), "version": installed_version(),
            "outdated": ready and installed_version() != VERSION,
            "encoder": ready and encoder_ready()}


def install(report):
    """Install or upgrade to VERSION. Returns "installed", "updated" or "current"."""
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        raise ValueError("Managed ACE Music currently requires Apple Silicon.")
    HOME.mkdir(parents=True, exist_ok=True)
    had_cli = CLI.is_file()
    upgrading = had_cli and installed_version() != VERSION
    if not had_cli or upgrading:
        release = "https://github.com/ACE-Music/ACE-Music-V1-Flash/releases/download/" + VERSION
        archive = HOME / "release.tar.gz"
        report("Downloading ACE Music")
        urllib.request.urlretrieve(release + "/acemusic-darwin-arm64.tar.gz", archive)
        with urllib.request.urlopen(release + "/acemusic-darwin-arm64.tar.gz.sha256") as response:
            expected = response.read().decode().split()[0]
        if hashlib.sha256(archive.read_bytes()).hexdigest() != expected:
            raise ValueError("ACE Music release checksum mismatch.")
        with tarfile.open(archive) as package:
            for item in package.getmembers():
                if item.name != "acemusic" or not item.isfile():
                    raise ValueError("Unexpected ACE Music release entry.")
            if upgrading:
                # The old engine stays in place until the new one is verified.
                report("Stopping ACE Music")
                subprocess.run([str(CLI), "service", "stop"], env=environment(),
                               timeout=60, capture_output=True)
                CLI.unlink()
            package.extractall(HOME / "bin")
    for command in ("setup", "download"):
        report("Preparing runtime" if command == "setup" else "Downloading music models")
        subprocess.run([str(CLI), command, "--models", str(HOME / "models"),
                        "--source", "huggingface"], check=True)
    files = {str(p.relative_to(HOME)): p.stat().st_size
             for p in (HOME / "models").rglob("*") if p.is_file()}
    temporary = RECEIPT.with_suffix(".tmp")
    temporary.write_text(json.dumps({"version": VERSION, "files": files}))
    temporary.replace(RECEIPT)
    return "updated" if upgrading else ("current" if had_cli else "installed")


def install_encoder(report):
    """Add the optional audio encoder and Hissyfilter to an installed engine."""
    require_current()
    report("Downloading the audio encoder")
    subprocess.run([str(CLI), "setup", "--audio-encoder", "--models", str(HOME / "models"),
                    "--source", "huggingface"], check=True)
    if not encoder_ready():
        raise ValueError("The audio encoder download is incomplete. Try again.")
    # A running service only finds the encoder and filter when it starts.
    subprocess.run([str(CLI), "service", "stop"], env=environment(), timeout=60, capture_output=True)


def environment():
    return dict(os.environ, ACEMUSIC_HOST=HOST)


def require_current():
    current = state()
    if not current["ready"]:
        raise ValueError("Install ACE Music in Settings first.")
    if current["outdated"]:
        raise ValueError("Update ACE Music to " + VERSION + " first: Settings, Models, Check for updates.")


def _number(value, label, low, high):
    try:
        if isinstance(value, bool):
            raise ValueError
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(label + " must be a number.") from None
    if not math.isfinite(number) or not low <= number <= high:
        raise ValueError(f"{label} must be between {low:g} and {high:g}.")
    return number


def song_controls(params):
    """Validated tempo, key, time signature and filter; a control left empty is omitted."""
    out = {}
    if params.get("bpm") not in (None, ""):
        out["bpm"] = _number(params["bpm"], "Tempo", 20, 300)
    if params.get("keyscale"):
        if params["keyscale"] not in KEYS:
            raise ValueError('Write the key like "F# minor" or "Bb major".')
        out["keyscale"] = params["keyscale"]
    if params.get("timesignature"):
        if params["timesignature"] not in TIME_SIGNATURES:
            raise ValueError("Choose a time signature: " + ", ".join(TIME_SIGNATURES) + ".")
        out["timesignature"] = params["timesignature"]
    if params.get("hissyfilter") not in (None, ""):
        strength = _number(params["hissyfilter"], "Hissyfilter", 0, 1)
        if strength:
            out["hissyfilter"] = strength
    return out


def song_edit(edit, duration=None):
    """Validated song edit. Times are seconds in the source song."""
    if not isinstance(edit, dict):
        raise ValueError("Describe the song edit.")
    action = edit.get("action")
    if action not in EDITS:
        raise ValueError("Choose a song edit: " + ", ".join(EDITS) + ".")
    if not isinstance(edit.get("media_id"), str) or not edit["media_id"]:
        raise ValueError("Choose the song to edit.")
    out = {"action": action, "media_id": edit["media_id"]}
    end = min(MAX_SECONDS, duration) if duration else MAX_SECONDS
    if action in ("replace", "insert", "remove", "continue"):
        # New music is written from the song before it, so only a cut can start at zero.
        out["from"] = _number(edit.get("from"), "Start", 0 if action == "remove" else 0.08, end)
    if action in ("replace", "remove"):
        out["to"] = _number(edit.get("to"), "End", 0, end)
        if out["to"] - out["from"] < 0.08:
            raise ValueError("The section must end after it starts.")
        if action == "remove" and duration and out["to"] - out["from"] >= duration - 0.08:
            raise ValueError("Leave part of the song in place.")
    if action in ("insert", "extend") or (action == "replace" and edit.get("length") not in (None, "")):
        out["length"] = _number(edit.get("length"), "New music", 0.08, MAX_SECONDS)
    if duration and "length" in out:
        removed = out["to"] - out["from"] if action == "replace" else 0
        if duration - removed + out["length"] > MAX_SECONDS:
            raise ValueError("A song can be at most 600 seconds.")
    if action == "rerender" and edit.get("strength") not in (None, ""):
        out["strength"] = _number(edit["strength"], "Variation", 0.05, 1)
    if action not in ("remove", "rerender"):
        for name in ("lyrics", "description"):
            if edit.get(name) is not None:
                if not isinstance(edit[name], str) or len(edit[name]) > 4096:
                    raise ValueError("Song " + name + " must be text of at most 4,096 characters.")
                out[name] = edit[name].strip()
    return out


def find_song(media):
    """The engine's own copy of a song it made, or None when only the audio file is left."""
    library = HOME / "library" / "versions"
    known = media.get("ace_song_id")
    if isinstance(known, str) and re.fullmatch(r"[0-9a-f]{32}", known) and (library / known / "session.json").is_file():
        return known
    generation = media.get("generation") or {}
    params = generation.get("params") or {}
    if generation.get("engine") != "ace-music" or params.get("song_edit") or not library.is_dir():
        return None
    # Songs made before OpenMagia kept the ID: the same description, seed and lyrics.
    lyrics = "" if params.get("instrumental") else str(params.get("lyrics") or "").strip()
    matches = []
    for path in library.glob("*/session.json"):
        try:
            saved = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        options = saved.get("options") or {}
        if (saved.get("status") == "complete" and options.get("seed") == params.get("seed")
                and str(options.get("caption") or "").strip() == str(generation.get("prompt") or "").strip()
                and str(options.get("lyrics") or "").strip() == lyrics
                and abs(float(saved.get("samples") or 0) / 48000 - float(media.get("duration") or 0)) < 0.1):
            matches.append(path.parent.name)
    return matches[0] if len(matches) == 1 else None


def check(params, media=None):
    """Refuse a request the installed engine cannot carry out, before it is queued."""
    controls = song_controls(params)
    edit = params.get("song_edit")
    if controls or edit or params.get("abc"):
        require_current()
    if controls.get("hissyfilter") and not encoder_ready():
        raise ValueError("Install the ACE Music audio encoder in Settings, Models, Add-ons to use the Hissyfilter.")
    if not edit:
        return
    if not media or media.get("kind") != "audio" or media.get("status", "ready") != "ready":
        raise ValueError("Choose a ready song from Media.")
    edit = song_edit(edit, float(media.get("duration") or 0))
    if find_song(media):
        return
    if not encoder_ready():
        raise ValueError("Install the ACE Music audio encoder in Settings, Models, Add-ons to edit this song.")
    if not edit.get("description") and not (media.get("generation") or {}).get("prompt"):
        raise ValueError("Describe the song first, so the engine can follow it.")


def _run(command, log, cancelled, tail=()):
    """Run one engine command. Returns its JSON reply, or None when the person stopped it."""
    env = environment()
    with tempfile.TemporaryFile("w+") as reply, log.open("a") as errors:
        proc = subprocess.Popen([str(CLI), *command, "--json", *tail], env=env, stdout=reply, stderr=errors)
        while proc.poll() is None:
            if cancelled():
                subprocess.run([str(CLI), "stop"], env=env, timeout=30, capture_output=True)
                proc.terminate()
                proc.wait(timeout=30)
                return None
            try:
                proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                pass
        reply.seek(0)
        text = reply.read()
    if proc.returncode:
        raise ValueError("ACE Music generation failed. " + (log.read_text() + text)[-1500:])
    try:
        return json.loads(text)
    except ValueError:
        return {}


def _text(name, value):
    # "--name=value" keeps text that begins with a dash from being read as an option.
    return "--" + name + "=" + value


def _song_command(scene, params, folder):
    duration = max(1, min(MAX_SECONDS, float(params.get("duration_seconds") or 30)))
    command = ["run", "--duration", str(duration), "--seed", str(int(params.get("seed", 42)))]
    if not params.get("instrumental") and params.get("lyrics"):
        command.append(_text("lyrics", str(params["lyrics"])))
    if params.get("abc"):
        score = Path(folder) / "score.abc"
        score.write_text(str(params["abc"]))
        command += ["--score", str(score)]
    elif params.get("plan_mode") not in ("none", "off"):
        command.append("--abc")
    controls = song_controls(params)
    plan = [f"{name}: {controls[name]}" for name in ("bpm", "keyscale", "timesignature") if name in controls]
    if plan:
        path = Path(folder) / "plan.txt"
        path.write_text("\n".join(plan) + "\n")
        command += ["--plan", str(path)]
    if "hissyfilter" in controls:
        command += ["--hissyfilter", str(controls["hissyfilter"])]
    return command, ["--", str(scene.get("prompt") or "")]


def _edit_command(edit, params, song, media):
    action, seed = edit["action"], ["--seed", str(int(params.get("seed", 42)))]
    if action == "rerender":
        command = ["rerender", song, *seed]
        if "strength" in edit:
            command += ["--strength", str(edit["strength"])]
    elif action == "continue":
        command = ["retake", song, "--at", str(edit["from"]), *seed]
    else:
        start = float(media["duration"]) if action == "extend" else edit["from"]
        end = edit["to"] if action in ("replace", "remove") else start
        command = ["replace", song, "--from", str(start), "--to", str(end), *seed]
        length = 0 if action == "remove" else edit.get("length")
        if length is not None:
            command += ["--length", str(length)]
    generation = media.get("generation") or {}
    old = {"lyrics": (generation.get("params") or {}).get("lyrics"), "description": generation.get("prompt")}
    for name in ("lyrics", "description"):
        # Text left as it was keeps the song's own score and plan.
        if edit.get(name) and edit[name] != str(old[name] or "").strip():
            command.append(_text(name, edit[name]))
    controls = song_controls(params)
    if "hissyfilter" in controls:
        command += ["--hissyfilter", str(controls["hissyfilter"])]
    return command


def _import_song(path, edit, media, log, cancelled, report):
    """Add a song OpenMagia did not make with this engine, and encode it so it can be edited."""
    report("Encoding the song")
    uploaded = _run(["upload", str(path)], log, cancelled)
    if uploaded is None:
        return None
    song = uploaded.get("id")
    if not song:
        raise ValueError("ACE Music could not read this song.")
    generation = media.get("generation") or {}
    describe = ["edit", song, _text("description", edit.get("description") or str(generation.get("prompt") or ""))]
    lyrics = edit.get("lyrics") or str((generation.get("params") or {}).get("lyrics") or "")
    if lyrics:
        describe.append(_text("lyrics", lyrics))
    for command in (describe, ["encode", song]):
        if _run(command, log, cancelled) is None:
            return None
    return song


def generate(scene, output, cancelled, report, media=None, source=None):
    """Make a song, or a new version of the song in ``media`` whose file is ``source``.

    Returns the engine's song IDs, or None when the person stopped it.
    """
    params = scene.get("params") or {}
    if params.get("lora_id"):
        raise ValueError("ACE Music does not support YuE adapters.")
    check(params, media)
    report("Starting ACE Music")
    subprocess.run([str(CLI), "service", "start", "--models", str(HOME / "models"),
                    "--out", str(HOME / "library"), "--port", str(PORT)], env=environment(), check=True,
                   stdout=subprocess.DEVNULL)
    log = output.with_suffix(".log")
    log.write_text("")
    song = None
    with tempfile.TemporaryDirectory() as folder:
        if params.get("song_edit"):
            edit = song_edit(params["song_edit"], float(media.get("duration") or 0))
            song = find_song(media) or _import_song(source, edit, media, log, cancelled, report)
            if song is None:
                return None
            report("Editing the song")
            command, tail = _edit_command(edit, params, song, media), []
        else:
            command, tail = _song_command(scene, params, folder)
        # Never leave an earlier attempt's audio to be mistaken for this one.
        output.unlink(missing_ok=True)
        reply = _run([*command, "-o", str(output)], log, cancelled, tail)
    if reply is None:
        return None
    if not output.is_file():
        raise ValueError("ACE Music generation failed. " + log.read_text()[-1500:])
    return {"song": reply.get("id"), "source": song}

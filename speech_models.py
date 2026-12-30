"""Optional local speech models: voice cloning, designed voices and delivery.

VoxCPM2 and Qwen3-TTS both run through mlx-audio on Apple Silicon. Each keeps
its own runtime and weights in one folder under addons/, so uninstalling one
never touches the other. The editor server never imports MLX: speech_worker.py
runs inside the add-on's Python and exits when the take is written.
"""
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
ADDONS = ROOT / "addons"
WORKER = ROOT / "speech_worker.py"
LOCK = ROOT / "requirements-speech.lock"
RUNTIME_VERSION = "mlx-audio 0.6.13"

# Revisions are pinned so an install is the same model for everyone.
MODELS = {
    "voxcpm2": {
        "name": "VoxCPM2", "provider": "OpenBMB", "disk_gb": 5, "memory_min": 16,
        "summary": "Clone a voice from a short recording or describe a new one, and direct its emotion in words. 30 languages, 48 kHz.",
        "source": "https://huggingface.co/mlx-community/VoxCPM2-8bit",
        "supports": ["voice-cloning", "voice-design", "delivery", "seed"],
        "weights": {"VoxCPM2-8bit": ("mlx-community/VoxCPM2-8bit", "d52725898a0675703f7f9ddc5a4d1a3cdbb99032")},
    },
    "qwen3-tts": {
        "name": "Qwen3-TTS", "provider": "Qwen", "disk_gb": 8, "memory_min": 16,
        "summary": "Clone a voice from a short recording or describe a new one. A cloned voice follows the tone of its recording. 10 languages.",
        "source": "https://huggingface.co/mlx-community/Qwen3-TTS-12Hz-1.7B-Base-8bit",
        "supports": ["voice-cloning", "voice-design", "seed"],
        "weights": {
            "Qwen3-TTS-12Hz-1.7B-Base-8bit": ("mlx-community/Qwen3-TTS-12Hz-1.7B-Base-8bit", "e7dd0585652209fa0d7783659aad4e8a324de11c"),
            "Qwen3-TTS-12Hz-1.7B-VoiceDesign-8bit": ("mlx-community/Qwen3-TTS-12Hz-1.7B-VoiceDesign-8bit", "f90d617701d9f7f4ca499291e0b57f2b3c2fd2ee"),
        },
    },
}
DEFAULT = "voxcpm2"
MAX_SCRIPT = 5000
MIN_REFERENCE_SECONDS, MAX_REFERENCE_SECONDS = 3, 30


def home(model_id):
    return ADDONS / model_id


def managed_home(model_id):
    target = home(model_id)
    if target.is_symlink() or target.resolve() != target:
        raise ValueError(MODELS[model_id]["name"] + " requires a non-redirected managed folder.")
    return target


def python(model_id):
    return home(model_id) / "runtime" / "bin" / "python"


def _receipt(model_id):
    return home(model_id) / "installed.json"


def _receipt_value(model_id):
    """What an up-to-date install records besides its file sizes."""
    return {"runtime": RUNTIME_VERSION,
            "revisions": {name: revision for name, (_, revision) in MODELS[model_id]["weights"].items()}}


def state(model_id):
    folder = home(model_id)
    present = (folder / ".openmagia-managed").is_file() and not folder.is_symlink()
    ready = outdated = False
    if present and python(model_id).is_file():
        try:
            saved = json.loads(_receipt(model_id).read_text())
            files = saved["files"]
            ready = bool(files) and all((folder / "models" / name).stat().st_size == size
                                        for name, size in files.items())
            outdated = any(saved.get(key) != value for key, value in _receipt_value(model_id).items())
        except (OSError, ValueError, KeyError, AttributeError, TypeError):
            ready = False
    return {"id": model_id, "name": MODELS[model_id]["name"], "ready": ready, "present": present,
            "outdated": ready and outdated, "path": str(folder)}


def backends():
    """Catalog rows for Settings, in the same shape as every other model."""
    return [{"id": key, "name": item["name"], "provider": item["provider"], "platforms": ["darwin-arm64"],
             "memory_min": item["memory_min"], "disk_gb": item["disk_gb"], "stability": "experimental",
             "install_component": key, "media": "speech", "role": "speech_generation",
             "summary": item["summary"], "source": item["source"], "supports": item["supports"]}
            for key, item in MODELS.items()]


def environment(model_id):
    folder = home(model_id)
    return {**os.environ, "UV_CACHE_DIR": str(folder / "cache/uv"), "UV_PYTHON_INSTALL_DIR": str(folder / "python"),
            "HF_HOME": str(folder / "cache/hf"), "HF_HUB_DISABLE_TELEMETRY": "1", "PYTHONUNBUFFERED": "1"}


def install(model_id, report):
    """Install or repair one model. Returns "installed", "updated" or "current"."""
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        raise ValueError(MODELS[model_id]["name"] + " requires Apple Silicon.")
    before = state(model_id)
    if before["ready"] and not before["outdated"]:
        return "current"
    folder = managed_home(model_id)
    folder.mkdir(parents=True, exist_ok=True)
    marker = folder / ".openmagia-managed"
    if not marker.exists() and any(folder.iterdir()):
        raise ValueError("The " + MODELS[model_id]["name"] + " folder already contains unmanaged files.")
    marker.touch()

    def run(*args):
        with subprocess.Popen([str(arg) for arg in args], cwd=folder, env=environment(model_id),
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace") as process:
            detail = ""
            for line in process.stdout:
                if line.strip():
                    detail = line.strip()[-400:]
                    report(detail)
            if process.wait():
                raise RuntimeError(MODELS[model_id]["name"] + " installation failed. " + detail)

    uv = shutil.which("uv")
    if not uv:
        uv = folder / "installer/bin/uv"
        if not uv.is_file():
            report("Preparing the speech installer")
            run(sys.executable, "-m", "venv", folder / "installer")
            run(folder / "installer/bin/python", "-m", "pip", "install", "uv==0.13.5")
    if not python(model_id).is_file():
        run(uv, "venv", "--python", "3.12", folder / "runtime")
    report("Installing the speech runtime")
    run(uv, "pip", "sync", "--require-hashes", "--python", python(model_id), LOCK)
    files = {}
    for name, (repository, revision) in MODELS[model_id]["weights"].items():
        report("Downloading " + name)
        run(python(model_id), "-P", WORKER, "download", repository, revision, folder / "models" / name)
        for path in (folder / "models" / name).rglob("*"):
            relative = path.relative_to(folder / "models")
            if path.is_file() and ".cache" not in relative.parts:
                files[str(relative)] = path.stat().st_size
    if not any(name.endswith(".safetensors") for name in files):
        raise RuntimeError(MODELS[model_id]["name"] + " weights did not download.")
    # Download caches are only needed while installing.
    shutil.rmtree(folder / "cache", ignore_errors=True)
    temporary = _receipt(model_id).with_suffix(".tmp")
    temporary.write_text(json.dumps({**_receipt_value(model_id), "files": files}))
    temporary.replace(_receipt(model_id))
    return "updated" if before["ready"] else "installed"


def _number(value, low, high, default):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number)) if number == number else default


def _line(value, limit):
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


def clamp(params, active=DEFAULT):
    """Every setting is kept for both models, so a take can be repeated with the other one."""
    params = params or {}
    chosen = params.get("speech_model")
    return {"speech_model": chosen if chosen in MODELS else active,
            "voice": "description" if params.get("voice") == "description" else "recording",
            "voice_description": _line(params.get("voice_description"), 500),
            "voice_media_id": str(params.get("voice_media_id") or "")[:80],
            "reference_text": _line(params.get("reference_text"), 1000),
            "delivery": _line(params.get("delivery"), 300),
            "voice_permission": params.get("voice_permission") is True,
            "guidance": round(_number(params.get("guidance"), 1, 3, 2.0), 2),
            "steps": int(_number(params.get("steps"), 4, 30, 10)),
            "seed": int(_number(params.get("seed"), 0, 2 ** 31 - 1, 42))}


def unused_settings(params):
    """Settings the chosen model has no input for. They stay saved but are not sent."""
    unused = []
    if params["speech_model"] == "qwen3-tts":
        if params["voice"] == "recording" and params["delivery"]:
            unused.append("delivery")
        unused += ["guidance", "steps"]
    return unused


def validate(script, params, media):
    """Check a take before it is queued. ``media`` is the project's media list."""
    script = str(script or "").strip()
    if not script:
        raise ValueError("Write the words to speak first.")
    if len(script) > MAX_SCRIPT:
        raise ValueError("Use a script of at most 5,000 characters.")
    if params["voice"] == "description":
        if not params["voice_description"]:
            raise ValueError("Describe the voice first.")
        return None
    source = next((item for item in media if item.get("id") == params["voice_media_id"]), None)
    if source is None:
        raise ValueError("Choose a voice recording first.")
    if source.get("status", "ready") != "ready" or not (source.get("kind") == "audio" or source.get("hasAudio")):
        raise ValueError("Choose a finished recording that has sound.")
    if float(source.get("duration") or 0) < MIN_REFERENCE_SECONDS:
        raise ValueError("Use a recording of at least 3 seconds.")
    if not params["voice_permission"]:
        raise ValueError("Confirm that this is your voice, or that you have permission to use it.")
    return source


def reference_transcript(params, source):
    """The words inside the part of the recording that is sent, or "" when unknown."""
    if float(source.get("duration") or 0) <= MAX_REFERENCE_SECONDS:
        return params["reference_text"]
    # Only the opening is used, so a transcript of the whole recording would not match it.
    words = (source.get("transcript") or {}).get("words") or []
    return " ".join(str(word.get("word") or "").strip() for word in words
                    if float(word.get("end") or 0) <= MAX_REFERENCE_SECONDS).strip()


def prepare_reference(source_path, output):
    """Decode the opening of any audio or video file to the mono WAV both models read."""
    run = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(source_path), "-vn", "-ac", "1", "-ar", "24000",
                          "-t", str(MAX_REFERENCE_SECONDS), str(output)], capture_output=True, text=True, timeout=120)
    if run.returncode or not Path(output).is_file():
        raise ValueError("The voice recording could not be read. " + run.stderr.strip()[-300:])


def build_request(script, params, output, reference=None, transcript=""):
    """The worker's input. Models get only the settings they can use."""
    unused = unused_settings(params)
    delivery = "" if "delivery" in unused else params["delivery"]
    request = {"model": params["speech_model"], "script": str(script).strip(), "seed": params["seed"],
               "output": str(output), "delivery": delivery,
               "weights": {("design" if "VoiceDesign" in name else "base"): str(home(params["speech_model"]) / "models" / name)
                           for name in MODELS[params["speech_model"]]["weights"]}}
    if params["voice"] == "description":
        request["description"] = params["voice_description"]
    else:
        request.update(reference=str(reference), reference_text=transcript)
    if params["speech_model"] == "voxcpm2":
        request.update(guidance=params["guidance"], steps=params["steps"])
    return request


def command(model_id, request_file):
    # -P keeps OpenMagia's own modules from shadowing the runtime's packages.
    return [str(python(model_id)), "-P", str(WORKER), "generate", str(request_file)]


def parse_progress(line):
    """A worker progress line, or None for anything a library printed."""
    try:
        value = json.loads(line)
    except ValueError:
        return None
    return value if isinstance(value, dict) and value.get("phase") else None

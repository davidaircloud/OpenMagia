"""One optional MLX model in its own folder: runtime, weights and install receipt.

Speech and avatar models share this. Uninstalling a model is deleting its folder,
and the editor server never imports MLX itself.
"""
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys


def python(folder):
    return folder / "runtime" / "bin" / "python"


def receipt(folder):
    return folder / "installed.json"


def managed(folder, name):
    if folder.is_symlink() or folder.resolve() != folder:
        raise ValueError(name + " requires a non-redirected managed folder.")
    return folder


def state(folder, expected):
    """``expected`` is what an up-to-date receipt records besides its file sizes."""
    present = (folder / ".openmagia-managed").is_file() and not folder.is_symlink()
    ready = outdated = False
    if present and python(folder).is_file():
        try:
            saved = json.loads(receipt(folder).read_text())
            files = saved["files"]
            ready = bool(files) and all((folder / "models" / name).stat().st_size == size
                                        for name, size in files.items())
            outdated = any(saved.get(key) != value for key, value in expected.items())
        except (OSError, ValueError, KeyError, AttributeError, TypeError):
            ready = False
    return {"ready": ready, "present": present, "outdated": ready and outdated, "path": str(folder)}


def environment(folder):
    return {**os.environ, "UV_CACHE_DIR": str(folder / "cache/uv"), "UV_PYTHON_INSTALL_DIR": str(folder / "python"),
            "HF_HOME": str(folder / "cache/hf"), "HF_HUB_DISABLE_TELEMETRY": "1", "PYTHONUNBUFFERED": "1"}


def install(folder, name, expected, lock, worker, weights, report, prepare=None):
    """Install or repair one model. Returns "installed", "updated" or "current".

    ``prepare`` is an optional worker command that finishes the runtime and fails if it cannot load.
    """
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        raise ValueError(name + " requires Apple Silicon.")
    before = state(folder, expected)
    if before["ready"] and not before["outdated"]:
        return "current"
    managed(folder, name).mkdir(parents=True, exist_ok=True)
    marker = folder / ".openmagia-managed"
    if not marker.exists() and any(folder.iterdir()):
        raise ValueError("The " + name + " folder already contains unmanaged files.")
    marker.touch()

    def run(*args):
        with subprocess.Popen([str(arg) for arg in args], cwd=folder, env=environment(folder),
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace") as process:
            detail = ""
            for line in process.stdout:
                if line.strip():
                    detail = line.strip()[-400:]
                    report(detail)
            if process.wait():
                raise RuntimeError(name + " installation failed. " + detail)

    uv = shutil.which("uv")
    if not uv:
        uv = folder / "installer/bin/uv"
        if not uv.is_file():
            report("Preparing the installer")
            run(sys.executable, "-m", "venv", folder / "installer")
            run(folder / "installer/bin/python", "-m", "pip", "install", "uv==0.13.5")
    if not python(folder).is_file():
        run(uv, "venv", "--python", "3.12", folder / "runtime")
    report("Installing the " + name + " runtime")
    run(uv, "pip", "sync", "--require-hashes", "--python", python(folder), lock)
    if prepare:
        run(python(folder), "-P", worker, *prepare)
    files = {}
    for title, (repository, revision) in weights.items():
        report("Downloading " + title)
        run(python(folder), "-P", worker, "download", repository, revision, folder / "models" / title)
        for path in (folder / "models" / title).rglob("*"):
            relative = path.relative_to(folder / "models")
            if path.is_file() and ".cache" not in relative.parts:
                files[str(relative)] = path.stat().st_size
    if not any(title.endswith(".safetensors") for title in files):
        raise RuntimeError(name + " weights did not download.")
    # Download caches are only needed while installing.
    shutil.rmtree(folder / "cache", ignore_errors=True)
    temporary = receipt(folder).with_suffix(".tmp")
    temporary.write_text(json.dumps({**expected, "files": files}))
    temporary.replace(receipt(folder))
    return "updated" if before["ready"] else "installed"


def parse_progress(line):
    """A worker progress line, or None for anything a library printed."""
    try:
        value = json.loads(line)
    except ValueError:
        return None
    return value if isinstance(value, dict) and value.get("phase") else None

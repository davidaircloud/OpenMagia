"""Managed MiniMax H3 Image module for Apple Silicon."""
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
HOME = ROOT / "addons" / "h3-image"
PYTHON = HOME / "runtime/bin/python"
CLI = HOME / "runtime/bin/h3-image-mlx"
MODEL_ID = "MiniMaxAI/MiniMax-H3-Image"
NAME = "MiniMax H3 Images"
VERSION = "0.1.0a9"
MARKER = HOME / ".openmagia-managed"
RECEIPT = HOME / ("installed-" + VERSION)


def managed_home():
    if HOME.resolve() != HOME or HOME.is_symlink():
        raise ValueError("H3 Image requires a non-redirected managed folder.")
    return HOME


def state():
    present = not HOME.is_symlink() and HOME.resolve() == HOME and MARKER.is_file()
    ready = False
    if present and CLI.is_file():
        try:
            files = json.loads(RECEIPT.read_text())
            ready = bool(files) and all((HOME / "models" / name).stat().st_size == size
                                        for name, size in files.items())
        except (OSError, ValueError, AttributeError):
            pass
    return {"ready": ready,
            "present": present, "path": str(HOME), "model": MODEL_ID}


def environment():
    return {**os.environ, "XDG_CACHE_HOME": str(HOME / "cache"),
            "UV_CACHE_DIR": str(HOME / "cache/uv"),
            "UV_PYTHON_INSTALL_DIR": str(HOME / "python"),
            "HF_HOME": str(HOME / "cache/hf"), "HF_HUB_DISABLE_TELEMETRY": "1",
            "H3_PREFETCH": "1", "H3_ASYNC": "1"}


def install(report):
    if sys.platform != "darwin" or platform.machine() != "arm64":
        raise ValueError("MiniMax H3 Image requires Apple Silicon.")
    target = managed_home()
    target.mkdir(parents=True, exist_ok=True)
    if not MARKER.exists() and any(target.iterdir()):
        raise ValueError("The H3 Image folder already contains unmanaged files.")
    MARKER.touch()

    def run(*args):
        with subprocess.Popen([str(arg) for arg in args], cwd=HOME, env=environment(),
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) as proc:
            detail = ""
            for line in proc.stdout:
                if line.strip():
                    detail = line.strip()[-400:]
                    report(detail)
            if proc.wait():
                raise RuntimeError("H3 Image installation failed. " + detail)

    uv = shutil.which("uv")
    if not uv:
        uv = HOME / "installer/bin/uv"
        if not uv.is_file():
            run(sys.executable, "-m", "venv", HOME / "installer")
            run(HOME / "installer/bin/python", "-m", "pip", "install", "uv==0.13.5")
    if not PYTHON.is_file():
        run(uv, "venv", "--python", "3.12", HOME / "runtime")
    if not RECEIPT.is_file():
        run(uv, "pip", "sync", "--require-hashes", "--python", PYTHON, ROOT / "requirements-h3-image.lock")
    run(CLI, "fetch", "--models", HOME / "models", "--source", "huggingface")
    manifest = next((HOME / "runtime/lib").glob("python*/site-packages/h3_image_mlx/weights.json"))
    files = {item["path"]: item["bytes"] for item in json.loads(manifest.read_text())["files"]}
    temporary = RECEIPT.with_suffix(".tmp")
    temporary.write_text(json.dumps(files))
    temporary.replace(RECEIPT)


def command(request):
    args = [str(CLI), "generate", "--models", str(HOME / "models"),
            "--dit-mode", "stream", "--progress", "--prompt=" + request["prompt"],
            "--width", str(request["width"]), "--height", str(request["height"]),
            "--seed", str(request["seed"]), "--output", request["output"]]
    for ref in request["references"]:
        args.extend(["--reference", ref])
    return args

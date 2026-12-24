"""Managed ACE Music Flash release and local inference adapter."""
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import tarfile
import urllib.request

ROOT = Path(__file__).resolve().parent
HOME = ROOT / "addons" / "ace-music"
CLI = HOME / "bin" / "acemusic"
NAME = "ACE Music V1 Flash"
VERSION = "v0.4.0"
RECEIPT = HOME / "installed.json"
PORT = int(os.environ.get("OPENMAGIA_ACE_PORT", "23779"))
HOST = "http://127.0.0.1:%d" % PORT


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
            "outdated": ready and installed_version() != VERSION}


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
                subprocess.run([str(CLI), "service", "stop"], env=dict(os.environ, ACEMUSIC_HOST=HOST),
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


def generate(scene, output, cancelled, report):
    params = scene.get("params") or {}
    if params.get("lora_id") or params.get("abc"):
        raise ValueError("ACE Music does not support YuE adapters or supplied ABC in this integration.")
    duration = max(1, min(600, float(params.get("duration_seconds") or 30)))
    command = [str(CLI), "run", str(scene.get("prompt") or ""), "--duration", str(duration),
               "--seed", str(int(params.get("seed", 42))), "-o", str(output)]
    if not params.get("instrumental") and params.get("lyrics"):
        command.extend(["--lyrics", str(params["lyrics"])])
    if params.get("plan_mode") not in ("none", "off"):
        command.append("--abc")
    env = dict(os.environ, ACEMUSIC_HOST=HOST)
    report("Starting ACE Music")
    subprocess.run([str(CLI), "service", "start", "--models", str(HOME / "models"),
                    "--out", str(HOME / "library"), "--port", str(PORT)], env=env, check=True,
                   stdout=subprocess.DEVNULL)
    with output.with_suffix(".log").open("w") as log:
        proc = subprocess.Popen(command, env=env, stdout=log, stderr=subprocess.STDOUT)
        while proc.poll() is None:
            if cancelled():
                subprocess.run([str(CLI), "stop"], env=env, timeout=30, capture_output=True)
                proc.terminate()
                proc.wait(timeout=30)
                return False
            try:
                proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                pass
    if proc.returncode or not output.is_file():
        raise ValueError("ACE Music generation failed. " + output.with_suffix(".log").read_text()[-1500:])
    return True

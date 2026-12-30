"""A pretend avatar add-on for tests: same folder layout, no MLX and no weights."""
import json
from pathlib import Path
import sys

import avatar_models

RUNTIME = '''#!%s
import json, subprocess, sys, time
from pathlib import Path
request = json.loads(Path(sys.argv[-1]).read_text())
Path(request["output"]).with_suffix(".seen.json").write_text(json.dumps(request))
if "FAIL" in request["prompt"]:
    print("the stand-in avatar failed", file=sys.stderr)
    sys.exit(1)
print(json.dumps({"phase": "denoising avatar", "completed": 1, "total": 8}), flush=True)
time.sleep(%s)
subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=teal:s=%%dx%%d:r=25" %% (request["width"], request["height"]),
                "-i", request["audio"], "-t", str(request["seconds"]), "-pix_fmt", "yuv420p", request["output"]], check=True)
'''


def install(addons, delay=0):
    folder = Path(addons) / avatar_models.MODEL_ID
    (folder / "runtime/bin").mkdir(parents=True)
    executable = folder / "runtime/bin/python"
    executable.write_text(RUNTIME % (sys.executable, delay))
    executable.chmod(0o755)
    (folder / ".openmagia-managed").touch()
    name = next(iter(avatar_models.WEIGHTS)) + "/dit/model.safetensors"
    path = folder / "models" / name
    path.parent.mkdir(parents=True)
    path.write_bytes(b"test")
    (folder / "installed.json").write_text(json.dumps({**avatar_models.RECEIPT, "files": {name: 4}}))

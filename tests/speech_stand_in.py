"""A pretend speech add-on for tests: same folder layout, no MLX and no weights.

install(folder, model) writes a runtime whose "python" is a small script that
answers speech_worker's command line with a quiet tone and real progress lines.
"""
import json
from pathlib import Path
import sys

import speech_models

RUNTIME = '''#!%s
import json, math, struct, sys, time, wave
from pathlib import Path
request = json.loads(Path(sys.argv[-1]).read_text())
Path(request["output"]).with_suffix(".seen.json").write_text(json.dumps(request))
if "FAIL" in request["script"]:
    print("the stand-in model failed", file=sys.stderr)
    sys.exit(1)
print(json.dumps({"phase": "speaking", "completed": 0, "total": 2}), flush=True)
time.sleep(%s)
with wave.open(request["output"], "wb") as out:
    out.setnchannels(1); out.setsampwidth(2); out.setframerate(24000)
    out.writeframes(b"".join(struct.pack("<h", int(3000 * math.sin(i / 12))) for i in range(48000)))
'''


def install(addons, model, delay=0):
    folder = Path(addons) / model
    (folder / "runtime/bin").mkdir(parents=True)
    executable = folder / "runtime/bin/python"
    executable.write_text(RUNTIME % (sys.executable, delay))
    executable.chmod(0o755)
    (folder / ".openmagia-managed").touch()
    files = {}
    for name in speech_models.MODELS[model]["weights"]:
        path = folder / "models" / name / "model.safetensors"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"test")
        files[name + "/model.safetensors"] = 4
    (folder / "installed.json").write_text(json.dumps({**speech_models._receipt_value(model), "files": files}))

"""Optional local talking avatars: one portrait and one voice become a lip-synced video.

LongCat-Video-Avatar 1.6 runs through its MLX port on Apple Silicon. It speaks the
exact audio it is given, so it pairs with any take from Speech or any recording in Media.
"""
import math
from pathlib import Path
import re

import mlx_addon

ROOT = Path(__file__).resolve().parent
ADDONS = ROOT / "addons"
WORKER = ROOT / "avatar_worker.py"
LOCK = ROOT / "requirements-avatar.lock"
MODEL_ID = "longcat-avatar"
NAME = "LongCat Avatar"
SOURCE = "https://huggingface.co/fedeinfe/LongCat-Video-Avatar-1.6-MLX-bf16"
WEIGHTS = {"LongCat-Video-Avatar-1.6-MLX-bf16": ("fedeinfe/LongCat-Video-Avatar-1.6-MLX-bf16",
                                               "1b50a7c3da6ac14ba31c190864248fef7d692943")}
# Upstream's package metadata leaves out its avatar module, so the pinned source is used directly.
RUNTIME_SOURCE = ("https://github.com/fedeinfe/longcat-avatar-mlx/archive/2ab5b417473aea7fb9fbbb7323fdb94831132de0.tar.gz",
                  "b2c37e702b522c57f347ceee5b3fbe164fa4a4fcf91cc02979ca7157001ece58")
RECEIPT = {"runtime": "longcat-avatar-mlx 2ab5b417 source", "revisions": {key: value[1] for key, value in WEIGHTS.items()}}

FPS, SEGMENT, OVERLAP, STEPS = 25, 93, 13, 8
MIN_SECONDS, MAX_SECONDS = 1, 120
DEFAULT_PROMPT = "A person looks into the camera and talks naturally, with small head movements and relaxed gestures. The camera is still."
# The model's own frame sizes as (height, width), with the landscape ones it was trained on.
SIZES = {
    "480p": [(576, 576), (672, 576), (704, 544), (768, 512), (832, 480), (576, 672), (544, 704), (512, 768), (480, 832)],
    "720p": [(960, 960), (1056, 864), (1088, 832), (1152, 768), (1280, 720), (864, 1056), (832, 1088), (768, 1152), (720, 1280)],
}


def home():
    return ADDONS / MODEL_ID


def managed_home():
    return mlx_addon.managed(home(), NAME)


def state():
    return {"id": MODEL_ID, "name": NAME, **mlx_addon.state(home(), RECEIPT)}


def backends():
    return [{"id": MODEL_ID, "name": NAME, "provider": "Meituan LongCat", "platforms": ["darwin-arm64"],
             "memory_min": 64, "disk_gb": 55, "stability": "experimental", "install_component": MODEL_ID,
             "media": "avatar", "role": "avatar_generation", "source": SOURCE,
             "summary": "Turn a portrait and a voice into a talking video with matching lips. Allow several minutes for each 3 seconds of speech.",
             "supports": ["lip-sync", "image-reference", "audio-reference", "seed"]}]


def environment():
    return mlx_addon.environment(home())


def install(report):
    return mlx_addon.install(home(), NAME, RECEIPT, LOCK, WORKER, WEIGHTS, report,
                             prepare=("source", *RUNTIME_SOURCE, home() / "source"))


def command(request_file):
    # -P keeps OpenMagia's own modules from shadowing the runtime's packages.
    return [str(mlx_addon.python(home())), "-P", str(WORKER), "generate", str(request_file)]


def clamp(params):
    params = params or {}
    try:
        seed = max(0, min(2 ** 31 - 1, int(params.get("seed", 42))))
    except (TypeError, ValueError, OverflowError):
        seed = 42
    return {"image_media_id": str(params.get("image_media_id") or "")[:80],
            "audio_media_id": str(params.get("audio_media_id") or "")[:80],
            "resolution": "720p" if params.get("resolution") == "720p" else "480p",
            "likeness_permission": params.get("likeness_permission") is True, "seed": seed}


def validate(params, media):
    """The portrait and voice for one take, or a clear reason it cannot start."""
    def find(key):
        return next((item for item in media if item.get("id") == params[key] and item.get("status", "ready") == "ready"), None)
    image, voice = find("image_media_id"), find("audio_media_id")
    if image is None or image.get("kind") != "image":
        raise ValueError("Choose a finished portrait image first.")
    if voice is None or not (voice.get("kind") == "audio" or voice.get("hasAudio")):
        raise ValueError("Choose the speech or recording to say first.")
    if not MIN_SECONDS <= float(voice.get("duration") or 0) <= MAX_SECONDS:
        raise ValueError("Use a voice track between 1 second and 2 minutes.")
    if not params["likeness_permission"]:
        raise ValueError("Confirm that this is you or an original character, or that you have permission to use the likeness.")
    return image, voice


def segments(seconds):
    return max(1, math.ceil((seconds * FPS - SEGMENT) / (SEGMENT - OVERLAP)) + 1)


def frame_size(width, height, resolution):
    """The trained size closest to the portrait's shape, so little is cropped."""
    ratio = math.log((height or 1) / (width or 1))
    return min(SIZES[resolution], key=lambda size: abs(math.log(size[0] / size[1]) - ratio))


def build_request(prompt, params, image, image_path, audio_path, seconds, output):
    height, width = frame_size(image.get("w"), image.get("h"), params["resolution"])
    return {"source": str(home() / "source"), "weights": str(home() / "models" / next(iter(WEIGHTS))), "image": str(image_path), "audio": str(audio_path),
            "prompt": re.sub(r"\s+", " ", str(prompt or "")).strip() or DEFAULT_PROMPT, "seconds": seconds,
            "height": height, "width": width, "seed": params["seed"], "output": str(output),
            # Decoding in tiles is what makes the larger sizes fit in 64 GB.
            "vae_tile": 64 if params["resolution"] == "720p" else 0}

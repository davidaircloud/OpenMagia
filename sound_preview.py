"""Plain samples for timeline playback.

Safari plays an <audio> element late, and with leftovers from the last play, once it
passes through the volume control. The preview therefore schedules samples itself and
reads them in short pieces, so long recordings do not fill memory.
"""
from pathlib import Path
import tempfile
import threading

import editor_jobs
import nle

RATE = 48000
CACHE_LIMIT = 4 * 1024 ** 3
_guard = threading.Lock()
_locks = {}


def folder():
    path = Path(tempfile.gettempdir()) / "openmagia-sound"
    path.mkdir(parents=True, exist_ok=True)
    return path


def trim(keep, limit=CACHE_LIMIT):
    """Remove the oldest prepared sounds. They are made again when needed."""
    files = sorted((f for f in folder().glob("*.pcm") if f != keep), key=lambda f: f.stat().st_mtime, reverse=True)
    total = keep.stat().st_size if keep.exists() else 0
    for file in files:
        total += file.stat().st_size
        if total > limit:
            file.unlink(missing_ok=True)


def samples(source):
    """Path of the media's sound as 48 kHz stereo 16-bit samples."""
    key = editor_jobs.fingerprint(source)
    with _guard:
        lock = _locks.setdefault(key, threading.Lock())
    with lock:
        target = folder() / (key + ".pcm")
        if target.exists():
            target.touch()
            return target
        # Same level as the export: a mono voice plays at full strength on both sides.
        layout = "pan=stereo|c0=c0|c1=c0" if nle.audio_channels(source) == 1 else "aformat=channel_layouts=stereo"
        partial = target.with_suffix(".part")
        result = nle.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(source), "-map", "0:a:0", "-vn",
                          "-af", f"aresample={RATE}:async=1:first_pts=0,{layout}", "-f", "s16le", str(partial)])
        if result.returncode or not partial.exists():
            partial.unlink(missing_ok=True)
            raise ValueError("This file’s sound could not be read.")
        partial.replace(target)
        trim(target)
        return target

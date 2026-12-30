"""Plain samples for timeline playback.

Safari plays an <audio> element late, and with leftovers from the last play, once it
passes through the volume control. The preview therefore schedules samples itself and
reads them in short pieces, so long recordings do not fill memory.
"""
import hashlib
from pathlib import Path
import tempfile
import threading

import editor_jobs
import nle
import speed_map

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


def _prepared(key, command):
    """The finished file for this key, made once even when several requests arrive."""
    with _guard:
        lock = _locks.setdefault(key, threading.Lock())
    with lock:
        target = folder() / (key + ".pcm")
        if target.exists():
            target.touch()
            return target
        partial = target.with_suffix(".part")
        result = nle.run(["ffmpeg", "-nostdin", "-y", "-v", "error", *command(), "-f", "s16le", str(partial)])
        if result.returncode or not partial.exists():
            partial.unlink(missing_ok=True)
            raise ValueError("This file’s sound could not be read.")
        partial.replace(target)
        trim(target)
        return target


def samples(source):
    """Path of the media's sound as 48 kHz stereo 16-bit samples."""
    def command():
        # Same level as the export: a mono voice plays at full strength on both sides.
        layout = "pan=stereo|c0=c0|c1=c0" if nle.audio_channels(source) == 1 else "aformat=channel_layouts=stereo"
        return ["-i", str(source), "-map", "0:a:0", "-vn", "-af", f"aresample={RATE}:async=1:first_pts=0,{layout}"]
    return _prepared(editor_jobs.fingerprint(source), command)


def retimed(source, values):
    """One clip's sound at its changed speed with its pitch kept, exactly as exported."""
    number = lambda name: float(values[name])
    clip = {"in": number("in"), "out": number("out"), "speed": {name: number(name) for name in ("start", "end", "from", "to")}}
    parts = speed_map.segments(clip)
    key = hashlib.sha256((editor_jobs.fingerprint(source) + repr(sorted((k, v) for k, v in clip.items() if k != "speed")) + repr(sorted(clip["speed"].items()))).encode()).hexdigest()

    def command():
        graph = [f"[0:a]atrim=start={x:.12f}:end={y:.12f},asetpts=PTS-STARTPTS,{speed_map.tempo(rate)},apad,atrim=duration={length:.12f}[s{i}]"
                 for i, (x, y, rate, _, length) in enumerate(parts)]
        graph.append("".join(f"[s{i}]" for i in range(len(parts))) + f"concat=n={len(parts)}:v=0:a=1[out]")
        return ["-f", "s16le", "-ar", str(RATE), "-ac", "2", "-i", str(samples(source)), "-filter_complex", ";".join(graph), "-map", "[out]"]
    return _prepared(key, command)

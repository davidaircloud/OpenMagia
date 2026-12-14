"""Small immutable contact sheets, decoded once per source revision."""
import hashlib
from functools import lru_cache
import math
from pathlib import Path
import subprocess
import threading

_lock = threading.Lock()
_active = set()
_worker = threading.Semaphore(1)


def contact_sheet(source, cache, duration):
    source, cache = Path(source), Path(cache)
    stat = source.stat()
    duration = float(duration)
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError('Video duration is unavailable')
    key = hashlib.sha256(f'{source.resolve()}:{stat.st_size}:{stat.st_mtime_ns}:v1'.encode()).hexdigest()[:24]
    name = f'timeline-{key}.jpg'
    target = cache / name
    if target.is_file():
        return {'file': name, 'ready': True, 'count': 12, 'duration': duration}
    with _lock:
        if key not in _active and len(_active) < 4:
            _active.add(key)
            def generate():
                temporary = target.with_suffix('.tmp.jpg')
                try:
                    with _worker:
                        cache.mkdir(parents=True, exist_ok=True)
                        result = subprocess.run([
                            'ffmpeg', '-nostdin', '-v', 'error', '-threads', '1', '-i', str(source),
                            '-vf', f'fps=12/{duration:.9f},scale=144:80:force_original_aspect_ratio=increase,crop=144:80,tile=12x1',
                            '-frames:v', '1', '-q:v', '5', '-threads', '1', '-y', str(temporary)
                        ], capture_output=True, timeout=90)
                        if result.returncode == 0 and temporary.is_file():
                            temporary.replace(target)
                finally:
                    temporary.unlink(missing_ok=True)
                    with _lock:
                        _active.discard(key)
            threading.Thread(target=generate, daemon=True).start()
    return {'file': name, 'ready': False, 'count': 12, 'duration': duration}


def audio_waveform(source):
    """Decode a low-rate mono envelope from the embedded audio stream."""
    stat=source.stat()
    return _audio_waveform(str(source),stat.st_size,stat.st_mtime_ns)


@lru_cache(maxsize=64)
def _audio_waveform(source,size,modified):
    from array import array
    import sys
    with _worker:
        run=subprocess.run(['ffmpeg','-nostdin','-v','error','-i',source,'-map','0:a:0',
                            '-ac','1','-ar','2000','-f','s16le','pipe:1'],
                           capture_output=True,timeout=35)
    if run.returncode:raise ValueError('Could not decode clip audio')
    samples=array('h')
    samples.frombytes(run.stdout)
    if sys.byteorder!='little':samples.byteswap()
    stride=max(1,math.ceil(len(samples)/1200))
    peaks=[max(map(abs,samples[i:i+stride]))/32768 for i in range(0,len(samples),stride)]
    return {'duration':len(samples)/2000,'peaks':peaks}

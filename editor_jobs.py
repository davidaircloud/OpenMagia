"""Bounded background media analysis. Workers never write stale project snapshots."""
import hashlib
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import uuid

jobs={}
_guard=threading.Lock()
_worker=threading.Semaphore(1)


def fingerprint(source):
    p=Path(source);s=p.stat()
    return hashlib.sha256(f'{p.resolve()}:{s.st_size}:{s.st_mtime_ns}'.encode()).hexdigest()


def submit(kind, function):
    with _guard:
        if sum(j['status'] in ('queued','running') for j in jobs.values())>=4:raise ValueError('Analysis queue is full')
        identifier=uuid.uuid4().hex
        job={'id':identifier,'kind':kind,'status':'queued','created':time.time()};jobs[identifier]=job
        # Bound history too.
        for key in list(jobs):
            if len(jobs)<=100:break
            if jobs[key]['status'] not in ('queued','running'):jobs.pop(key)
    def work():
        with _worker:
            if job['status']=='cancelled':return
            job['status']='running'
            try:
                result=function(job)
                if job['status']!='cancelled':job.update(status='complete',result=result)
            except Exception as error:
                if job['status']!='cancelled':job.update(status='failed',error=str(error))
    threading.Thread(target=work,daemon=True).start()
    return dict(job)


def run(job, command, timeout=1800):
    with tempfile.TemporaryFile() as log:
        process=subprocess.Popen(command,stdout=log,stderr=log)
        started=time.monotonic()
        while process.poll() is None:
            if job['status']=='cancelled' or time.monotonic()-started>timeout:
                process.terminate()
                try:process.wait(5)
                except subprocess.TimeoutExpired:process.kill();process.wait()
                raise RuntimeError('Analysis cancelled or timed out')
            time.sleep(.1)
        if process.returncode:
            log.seek(0,2);size=log.tell();log.seek(max(0,size-2000))
            raise RuntimeError(log.read().decode(errors='replace'))
        log.seek(0)
        return log.read(1024*1024).decode(errors='replace')


def speech_ready(root):
    python=Path(root)/'addons'/'speech'/'bin'/'python'
    if not python.is_file():return False
    try:
        return subprocess.run([str(python),'-c','import faster_whisper, av, ctranslate2'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=10).returncode==0
    except (OSError,subprocess.TimeoutExpired):return False


def install_speech(root, job):
    target=Path(root)/'addons'/'speech'
    if not (target/'bin'/'python').exists():
        candidates=list((Path(root)/'addons'/'python').glob('*/bin/python3'))
        run(job,[str(candidates[0]) if candidates else sys.executable,'-m','venv',str(target)])
    run(job,[str(target/'bin'/'python'),'-m','pip','install','faster-whisper==1.2.1','av==15.1.0','ctranslate2==4.6.2'])
    return {'installed':True}


def transcribe(root, source, job):
    python=Path(root)/'addons'/'speech'/'bin'/'python'
    if not python.is_file():raise ValueError('Install local speech recognition in the Clip panel first')
    with tempfile.TemporaryDirectory() as temp:
        output=Path(temp)/'words.json'
        run(job,[str(python),str(Path(root)/'scripts'/'transcribe_media.py'),str(source),str(output),str(Path(root)/'addons'/'speech'/'models')],7200)
        return json.loads(output.read_text())


def visual_index(root,source,duration,job):
    if sys.platform!='darwin':raise ValueError('On-device screen search currently requires macOS Vision')
    # At most 120 samples, with real source timestamps, one FFmpeg decode pass.
    interval=max(2.,float(duration)/120)
    with tempfile.TemporaryDirectory() as temp:
        log=run(job,['ffmpeg','-nostdin','-v','info','-i',str(source),'-vf',f"select='isnan(prev_selected_t)+gte(t-prev_selected_t,{interval:.9f})',scale=640:-2,showinfo",'-fps_mode','vfr','-frames:v','120',str(Path(temp)/'%04d.jpg')])
        times=[float(value) for value in re.findall(r'pts_time:([0-9.eE+-]+)',log)]
        files=sorted(Path(temp).glob('*.jpg'))
        if not files:raise ValueError('No decodable frames')
        script=Path(root)/'scripts'/'index_frames.swift'
        binary=Path(root)/'addons'/'vision-index'
        if not binary.exists() or binary.stat().st_mtime<script.stat().st_mtime:
            run(job,['xcrun','swiftc',str(script),'-o',str(binary)])
        # swift emits JSON only; use a file so cancellation stays available.
        output=Path(temp)/'result.json'
        with output.open('wb') as handle:
            process=subprocess.Popen([str(binary),*[str(f) for f in files]],stdout=handle,stderr=subprocess.PIPE)
            started=time.monotonic()
            try:
                while process.poll() is None:
                    if job['status']=='cancelled' or time.monotonic()-started>300:process.terminate();raise ValueError('Screen analysis cancelled or timed out')
                    time.sleep(.1)
                if process.returncode:raise ValueError(process.stderr.read().decode())
            finally:
                if process.poll() is None:process.kill();process.wait()
        frames=json.loads(output.read_text())
        for i,frame in enumerate(frames):frame.update(start=times[i] if i<len(times) else min(float(duration),i*interval),kind='screen')
        return {'frames':frames,'interval':interval,'method':'Apple Vision classification and OCR'}

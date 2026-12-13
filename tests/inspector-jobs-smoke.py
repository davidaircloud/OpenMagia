"""Real speech and preview jobs through confirmed Magia proposals in the fixture."""
import json
from pathlib import Path
import subprocess
import tempfile
import time
import urllib.request

BASE='http://127.0.0.1:18730'
ROOT=Path(__file__).resolve().parents[1]

def api(action,body):
    request=urllib.request.Request(BASE+action,data=json.dumps(body).encode(),headers={'Content-Type':'application/json'})
    with urllib.request.urlopen(request,timeout=60) as response:return json.load(response)

with tempfile.TemporaryDirectory() as temp:
    source=Path(temp)/'voice.aiff';wav=Path(temp)/'voice.wav'
    subprocess.run(['say','-o',str(source),'A cold wind moves across the beach.'],check=True)
    subprocess.run([str(ROOT/'addons/ffmpeg/bin/ffmpeg'),'-v','error','-i',str(source),str(wav)],check=True)
    request=urllib.request.Request(BASE+'/api/upload',data=wav.read_bytes(),headers={'Content-Type':'application/octet-stream','X-File-Name':'Inspector-speech-fixture.wav'})
    with urllib.request.urlopen(request) as response:media=json.load(response)
    track=api('/api/tracks',{'kind':'audio','name':'Dialogue fixture'})
    clip=api('/api/clips',{'trackId':track['id'],'mediaId':media['id'],'start':0,'in':0,'out':media['duration']})
    body={'project':'test','scope':'selected','selected_clip_id':clip['id'],'message':'Generate word subtitles.'}
    proposal=api('/api/editor/chat',body)['proposal']
    applied=api('/api/editor/chat-apply',{'project':'test','id':proposal['id']})
    assert applied['edit']['jobs']
    for job in applied['edit']['jobs']:
        for _ in range(240):
            state=api('/api/editor/job',{'id':job['id']})
            if state['status']=='complete':break
            if state['status'] in ('failed','cancelled'):raise AssertionError(state)
            time.sleep(.25)
        else:raise AssertionError('Speech job timed out')
    project=api('/api/editor/inspect',{'project':'test'})
    item=next(m for m in project['media'] if m['id']==media['id'])
    words=item['transcript']['words'];assert words, item
    assert any('cold' in w['word'].casefold() for w in words)
    assert item['transcript']['job_id'] in {job['id'] for job in applied['edit']['jobs']}
    result=api('/api/editor/subtitles',{'project':'test','format':'srt'});assert '-->' in result['text'] and 'cold' in result['text'].casefold()
    api('/api/editor/chat-reset',{'project':'test','id':proposal['id']})
    project=api('/api/editor/inspect',{'project':'test'})
    item=next(m for m in project['media'] if m['id']==media['id']);assert 'transcript' not in item
    restored=next(c for t in project['tracks'] for c in t['clips'] if c['id']==clip['id']);assert not restored.get('subtitles')
    print('Confirmed local-agent transcription, actual word recognition/alignment, subtitle export and reset of generated analysis passed')

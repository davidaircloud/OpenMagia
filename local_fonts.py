"""Installed-font discovery and canonical local text rendering. No font files leave the OS."""
import functools
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading

_LOCK=threading.Lock()
ROOT=Path(__file__).resolve().parent

def binary():
    if sys.platform!='darwin':raise ValueError('Styled caption rendering currently requires macOS system fonts')
    source=ROOT/'scripts'/'caption_renderer.swift';target=ROOT/'addons'/'caption-renderer'
    with _LOCK:
        if not target.exists() or target.stat().st_mtime<source.stat().st_mtime:
            target.parent.mkdir(exist_ok=True)
            result=subprocess.run(['xcrun','swiftc',str(source),'-o',str(target)],capture_output=True,text=True,timeout=120)
            if result.returncode:raise ValueError('Cannot prepare local font renderer: '+result.stderr[-1500:])
    return target

@functools.lru_cache(maxsize=1)
def catalog():
    result=subprocess.run([str(binary()),'fonts'],capture_output=True,text=True,timeout=30)
    if result.returncode:raise ValueError('Cannot read installed fonts')
    faces=json.loads(result.stdout)
    return {'faces':faces,'default':next((f['id'] for f in faces if f['id']=='Helvetica'),'ArialMT' if any(f['id']=='ArialMT' for f in faces) else faces[0]['id']),'renderer':'macOS CoreText','local_only':True}

def resolve(style):
    style=dict(style);data=catalog();faces=data['faces'];wanted=style.get('font') or data['default']
    base=next((f for f in faces if f['id']==wanted),None);warning=None
    if base is None:warning='Font '+wanted+' is unavailable; using '+data['default'];base=next(f for f in faces if f['id']==data['default'])
    bold=style.get('bold',False);italic=style.get('italic',False)
    choices=[f for f in faces if f['family']==base['family'] and f['bold']==bold and f['italic']==italic]
    if choices:base=next((f for f in choices if 'condensed' not in f['face'].lower()),choices[0])
    elif base['bold']!=bold or base['italic']!=italic:warning='This family has no requested installed face; using '+base['face']
    style['font']=base['id'];return style,warning

def plate(root,canvas,items):
    resolved=[];warnings=[]
    if any(item.get('parent_filters') or item.get('parent_post_filters') for item in items):
        import nle
        images=[]
        for item in items:
            raw=plate(root,canvas,[{k:v for k,v in item.items() if k not in ('parent_filters','parent_post_filters')}])
            grade=item.get('parent_filters') or [];post=item.get('parent_post_filters') or [];path=raw['path']
            if grade or post:
                key=hashlib.sha256((str(path)+json.dumps([grade,post])).encode()).hexdigest()
                target=path.with_name(key+'.png')
                if not target.exists():
                    if grade:
                        graph="[0:v]format=rgba,split=2[r][a];[a]alphaextract[alpha];[r]"+','.join(grade)+",format=rgb24[rgb];[rgb][alpha]alphamerge"
                    else:graph='[0:v]format=rgba'
                    graph+=(','+','.join(post) if post else '')+'[out]'
                    temporary=target.with_name(target.stem+'-'+__import__('uuid').uuid4().hex+'.png')
                    run=nle.run(['ffmpeg','-nostdin','-v','error','-y','-i',str(path),'-filter_complex',graph,'-map','[out]','-frames:v','1','-threads','1',str(temporary)])
                    if run.returncode:raise ValueError('Linked caption effects failed: '+run.stderr[-500:])
                    temporary.replace(target)
                path=target
            warnings.extend(raw.get('warnings',[]));images.append({'image':str(path)})
        result=plate(root,canvas,images);result['warnings']=list(dict.fromkeys(warnings+result.get('warnings',[])));return result
    for item in items:
        if item.get('image'):
            resolved.append({'image':item['image']});continue
        style,warning=resolve(item['style']);resolved.append({'text':item['text'],'style':style,**({'group':item['group']} if item.get('group') else {})})
        if warning:warnings.append(warning)
    payload={'width':int(canvas['width']),'height':int(canvas['height']),'items':resolved}
    key=hashlib.sha256((json.dumps(payload,sort_keys=True,ensure_ascii=False)+str((ROOT/'scripts'/'caption_renderer.swift').stat().st_mtime_ns)).encode()).hexdigest()
    folder=Path(root)/'media'/'caption-previews';folder.mkdir(parents=True,exist_ok=True);target=folder/(key+'.png')
    if not target.exists():
        # Atomic renderer output avoids partially decoded images during concurrent requests.
        with tempfile.NamedTemporaryFile(mode='w',suffix='.json',encoding='utf-8') as request:
            json.dump(payload,request,ensure_ascii=False);request.flush()
            result=subprocess.run([str(binary()),request.name,str(target)],capture_output=True,text=True,timeout=45)
            if result.returncode:raise ValueError('Caption rendering failed: '+result.stderr[-500:])
    return {'path':target,'url':'/media/caption-previews/'+target.name,'warnings':list(dict.fromkeys(warnings))}

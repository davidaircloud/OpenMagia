"""Editable caption tracks with clip/source bindings and shared preview/export plates."""
import copy
import hashlib
import json
import math
from pathlib import Path
import re
import uuid
import speed_map

DEFAULT_STYLE={'font':'Helvetica','bold':False,'italic':False,'inherit_fades':False,'kerning':0.,'size':5.,'fill':'#ffffff','x':50.,'y':85.,'width':85.,'align':'center','line_spacing':.15,'background':'#000000','background_opacity':0.,'padding':.3,'stroke':1.,'stroke_color':'#000000','shadow_color':'#000000','shadow_opacity':.6,'shadow_x':0.,'shadow_y':0.,'shadow_blur':0.,'glow':0.,'glow_color':'#ffffff'}
RANGES={'kerning':(-10,50),'size':(1,20),'x':(0,100),'y':(0,100),'width':(10,100),'line_spacing':(0,2),'background_opacity':(0,1),'padding':(0,2),'stroke':(0,20),'shadow_opacity':(0,1),'shadow_x':(-100,100),'shadow_y':(-100,100),'shadow_blur':(0,100),'glow':(0,100)}
PROJECT_KEYS=('captionTracks','captionStyle')

def uid():return uuid.uuid4().hex[:16]

def validate_style(value):
    if not isinstance(value,dict) or set(value)-set(DEFAULT_STYLE):raise ValueError('Unknown caption style setting')
    for key,item in value.items():
        if key in RANGES:
            a,b=RANGES[key]
            if isinstance(item,bool) or not isinstance(item,(int,float)) or not math.isfinite(item) or not a<=item<=b:raise ValueError('Caption '+key+' is outside its supported range')
        elif key in ('bold','italic','inherit_fades'):
            if not isinstance(item,bool):raise ValueError(key+' must be true or false')
        elif key in ('fill','background','stroke_color','shadow_color','glow_color'):
            if not isinstance(item,str) or not re.fullmatch(r'#[0-9a-fA-F]{6}',item):raise ValueError('Use a six-digit caption color')
        elif key=='align':
            if item not in ('left','center','right'):raise ValueError('Unknown text alignment')
        elif key=='font':
            if not isinstance(item,str) or len(item)>128 or '/' in item or '\\' in item:raise ValueError('Choose an installed font name')
    return value

def validate(project):
    validate_style(project.get('captionStyle') or {})
    tracks=project.get('captionTracks',[])
    if not isinstance(tracks,list) or len(tracks)>32:raise ValueError('Use at most 32 caption tracks')
    ids=set();count=0
    for track in tracks:
        if not isinstance(track,dict) or not isinstance(track.get('cues'),list):raise ValueError('Invalid caption track')
        if not isinstance(track.get('id'),str) or track['id'] in ids:raise ValueError('Caption track IDs must be unique')
        ids.add(track['id'])
        if 'muted' in track and not isinstance(track['muted'],bool):raise ValueError('Caption track visibility must be boolean')
        for cue in track['cues']:
            count+=1
            if count>10000:raise ValueError('Too many caption cues')
            if not isinstance(cue,dict) or not isinstance(cue.get('id'),str) or cue['id'] in ids:raise ValueError('Caption IDs must be unique')
            ids.add(cue['id']);text=cue.get('text')
            if not isinstance(text,str) or (not text.strip() and cue.get('draft') is not True) or len(text)>2000:raise ValueError('Caption text must contain 1–2,000 characters')
            for key in ('start','end'):
                if isinstance(cue.get(key),bool) or not isinstance(cue.get(key),(int,float)) or not math.isfinite(cue[key]) or cue[key]<0 or cue[key]>86400:raise ValueError('Invalid caption timing')
            if cue['end']<=cue['start']:raise ValueError('Caption end must follow its start')
            validate_style(cue.get('style') or {})
            if cue.get('binding'):
                binding=cue['binding']
                if not isinstance(binding,dict) or not isinstance(binding.get('clip_id'),str):raise ValueError('Invalid caption source binding')
                if not 0<=float(binding.get('source_start',-1))<float(binding.get('source_end',-1))<=86400:raise ValueError('Invalid caption source timing')
    return project

def lookup(project):return {c['id']:(t,c) for t in project.get('tracks',[]) for c in t.get('clips',[])}

def word_id(w,index):return str(w.get('id') or hashlib.sha256((str(index)+'|'+str(w['start'])+'|'+str(w['end'])+'|'+w['word']).encode()).hexdigest()[:16])

def timeline(project,include_hidden=False):
    clips=lookup(project);media={m['id']:m for m in project.get('media',[])};out=[]
    for track in project.get('captionTracks',[]):
        if track.get('muted') and not include_hidden:continue
        for cue in track['cues']:
            if cue.get('hidden') and not include_hidden:continue
            style={**DEFAULT_STYLE,**(project.get('captionStyle') or {}),**(cue.get('style') or {})};binding=cue.get('binding')
            if not binding:
                out.append({**copy.deepcopy(cue),'style':style,'track_id':track['id'],'track_name':track.get('name','Captions')});continue
            owners=[(t,c) for t,c in clips.values() if c.get('mediaId')==binding.get('media_id',c.get('mediaId')) and (c['id']==binding['clip_id'] or c.get('captionSourceId')==binding['clip_id'])]
            for tr,c in owners:
                if tr.get('muted') and tr.get('kind')=='video' and not include_hidden:continue
                low,high=float(binding['source_start']),float(binding['source_end'])
                words=media.get(c['mediaId'],{}).get('transcript',{}).get('words',[])
                if binding.get('word_ids'):
                    selected=[w for i,w in enumerate(words) if word_id(w,i) in binding['word_ids']]
                    # A new transcript has new word IDs. The caption then keeps its saved source times.
                    if len(selected)==len(set(binding['word_ids'])):
                        word_low=min(w['start'] for w in selected);word_high=max(w['end'] for w in selected)
                        if binding.get('source_window'):low=max(low,word_low);high=min(high,word_high)
                        else:low,high=word_low,word_high
                low=max(low,c['in']);high=min(high,c['out'])
                if high<=low:continue
                out.append({**copy.deepcopy(cue),'style':style,'start':c['start']+speed_map.timeline_time(c,low),'end':c['start']+speed_map.timeline_time(c,high),'track_id':track['id'],'track_name':track.get('name','Captions'),'owner_clip_id':c['id']})
    return sorted(out,key=lambda c:(c['start'],c['track_id'],c['id']))

# Words that lean on the next one, so a line should not stop on them.
LEADING=set("a an the and or but nor so if that which who to of in on at by for from with as into than it's is are was were be this these those my your our their his her its i we you he she they not very".split())

def phrases(items,most_words=8,most_letters=42,most_seconds=3.6):
    """Split timed words into readable lines: whole sentences first, then the most
    natural and even breaks inside a long sentence."""
    def ends(word):return word.rstrip('"”’\')').endswith(('.','!','?','。','！','？'))
    def bare(word):return re.sub(r"[^\w']",'',word.casefold())
    runs=[];current=[]
    for item in items:
        if current and (ends(current[-1][1]['word']) or item[1]['start']-current[-1][1]['end']>.55):runs.append(current);current=[]
        current.append(item)
    if current:runs.append(current)
    result=[]
    for run in runs:
        words=[w['word'] for _,w in run];count=len(words)
        def fits(a,b):return b-a==1 or (b-a<=most_words and len(' '.join(words[a:b]))<=most_letters and run[b-1][1]['end']-run[a][1]['start']<=most_seconds)
        lines=1;start=0
        for end in range(1,count+1):
            if not fits(start,end):lines+=1;start=end-1
        even=len(' '.join(words))/lines
        best=[(0,0)]+[None]*count
        for end in range(1,count+1):
            for start in range(max(0,end-most_words),end):
                if not fits(start,end):continue
                cost=best[start][0]+12+((len(' '.join(words[start:end]))-even)/6)**2+(20 if end-start==1 and count>1 else 0)
                if end<count:
                    last=words[end-1]
                    if last.endswith((',',';',':','，','、')):cost-=14
                    elif bare(last) in LEADING:cost+=16
                    # "step by step" and "one by one" belong on one line.
                    if (end>1 and bare(words[end-2])==bare(words[end])) or (end+1<count and bare(last)==bare(words[end+1])):cost+=20
                if best[end] is None or cost<best[end][0]:best[end]=(cost,start)
        cuts=[];end=count
        while end:cuts.append((best[end][1],end));end=best[end][1]
        result+=[run[a:b] for a,b in reversed(cuts)]
    return result

def create(project,clip_ids,mode='transcript',text='',display='phrase',append=False,draft=False):
    if not isinstance(append,bool):raise ValueError('append must be a boolean')
    if mode not in ('transcript','lyrics','editorial') or display not in ('phrase','word'):raise ValueError('Choose transcript, lyrics or editorial captions and phrase or word display')
    clips=lookup(project);media={m['id']:m for m in project.get('media',[])};cues=[]
    if not clip_ids or set(clip_ids)-set(clips):raise ValueError('Choose existing timeline clips for captions')
    for identifier in clip_ids:
        tr,c=clips[identifier];m=media[c['mediaId']]
        layer_style={};placed=False
        if append and mode=='editorial':
            linked=[{**DEFAULT_STYLE,**(project.get('captionStyle') or {}),**(cue.get('style') or {})}
                    for track in project.get('captionTracks',[]) for cue in track['cues']
                    if (cue.get('binding') or {}).get('clip_id')==identifier]
            if linked:layer_style={'y':max(5,min(style['y'] for style in linked)-max(10,max(style['size'] for style in linked)*2))}
        groups=[]
        if mode=='editorial':
            caption_text=text.get(identifier,'') if isinstance(text,dict) else text
            if not str(caption_text).strip() and not draft:raise ValueError('Write the caption text first')
            groups=[{'text':str(caption_text).strip(),'low':c['in'],'high':c['out'],'ids':[]}]
        else:
            import lesson_layout
            placed=not layer_style
            words=m.get('transcript',{}).get('words',[])
            for i,w in enumerate(words):w.setdefault('id',word_id(w,i))
            eligible=[(i,w) for i,w in enumerate(words) if c['in']<=(w['start']+w['end'])/2<c['out']]
            if not eligible:raise ValueError('Generate or align source word timestamps first, then create editable captions')
            for chunk in ([[item] for item in eligible] if display=='word' else phrases(eligible)):
                groups.append({'text':' '.join(x['word'] for _,x in chunk),'low':chunk[0][1]['start'],'high':chunk[-1][1]['end'],'ids':[word_id(x,j) for j,x in chunk]})
        for group in groups:
            low=max(c['in'],group['low']);high=min(c['out'],group['high'])
            if high<=low:continue
            if placed:layer_style=lesson_layout.caption_style(project,c['start']+speed_map.timeline_time(c,low),c['start']+speed_map.timeline_time(c,high))
            cues.append({'id':uid(),'text':group['text'],'start':c['start']+speed_map.timeline_time(c,low),'end':c['start']+speed_map.timeline_time(c,high),'origin':mode,'draft':bool(draft),'style':dict(layer_style),'binding':{'clip_id':identifier,'media_id':c['mediaId'],'source_start':low,'source_end':high,'word_ids':group['ids']},**({'placed':dict(layer_style)} if placed else {})})
        c['subtitles']=False
    # Replace only caption groups for these source instances; keep unrelated tracks.
    if not append:
        for track in project.get('captionTracks',[]):track['cues']=[cue for cue in track['cues'] if (cue.get('binding') or {}).get('clip_id') not in clip_ids]
    project.setdefault('captionTracks',[]).append({'id':'captions-'+uid(),'name':'Captions' if mode!='editorial' else 'On-screen text','cues':cues,'muted':False})
    project['captionTracks']=[track for track in project['captionTracks'] if track['cues']]
    return validate(project)

def caption_after_transcription(project,media_id,job_id):
    """Turn new word timings into phrases, as the reviewed Magia edit promised."""
    clips=[(t,c) for t,c in lookup(project).values() if c['mediaId']==media_id and not t.get('muted') and not c.get('muted')]
    spoken=[c['id'] for t,c in clips if t['kind']=='audio'] or [c['id'] for t,c in clips]
    bound={(cue.get('binding') or {}).get('clip_id') for t in project.get('captionTracks',[]) for cue in t['cues']}
    if not spoken or bound&set(spoken):return
    before=copy.deepcopy(project.get('captionTracks'));present='captionTracks' in project
    plain=[c for t,c in clips if 'subtitles' not in c]
    create(project,spoken)
    for clip in plain:clip.pop('subtitles',None)
    # Reset must remove these captions together with the edit that asked for them.
    for record in project.get('magiaChatEdits',[]):
        if record.get('status')!='active' or job_id not in {job.get('id') for job in record.get('jobs',[])}:continue
        change=next((c for c in record['changes'] if c.get('project_field')=='captionTracks'),None)
        if change is None:
            change={'project_field':'captionTracks','before':{'present':present,'value':before}};record['changes'].append(change)
        change['after']=copy.deepcopy(project['captionTracks'])


def selected(project,scope):
    scope=scope or {}
    if not isinstance(scope,dict):raise ValueError('Choose a caption scope')
    for key in ('cue_ids','clip_ids','track_ids'):
        if key in scope and (not isinstance(scope[key],list) or len(scope[key])>10000 or any(not isinstance(x,str) for x in scope[key])):raise ValueError('Invalid caption selection')
    if scope.get('time_range'):
        value=scope['time_range']
        if not isinstance(value,list) or len(value)!=2 or any(isinstance(x,bool) or not isinstance(x,(int,float)) or not math.isfinite(x) for x in value) or not 0<=value[0]<value[1]<=86400:raise ValueError('Choose a valid caption time range')
    ids=set(scope.get('cue_ids') or []);clip_ids=set(scope.get('clip_ids') or []);track_ids=set(scope.get('track_ids') or [])
    if not scope.get('all') and not ids and not clip_ids and not track_ids and not scope.get('time_range'):raise ValueError('Choose captions, clips or the whole edit')
    clips=lookup(project)
    if clip_ids-set(clips):raise ValueError('A selected clip no longer exists')
    resolved=timeline(project,True);matched=set()
    for cue in resolved:
        if scope.get('all') or cue['id'] in ids or cue['track_id'] in track_ids or cue.get('owner_clip_id') in clip_ids or any(cue['start']<clips[i][1]['start']+speed_map.duration(clips[i][1]) and cue['end']>clips[i][1]['start'] for i in clip_ids) or (scope.get('time_range') and cue['start']<scope['time_range'][1] and cue['end']>scope['time_range'][0]):matched.add(cue['id'])
    return matched

def intervals(project,scope,cue):
    """Return selected slices in source coordinates, or sequence time for free text."""
    if scope.get('all') or cue['id'] in scope.get('cue_ids',[]):return None
    rows=[c for c in timeline(project,True) if c['id']==cue['id']];clips=lookup(project);windows=[]
    if scope.get('time_range'):
        r=scope['time_range']
        if not isinstance(r,list) or len(r)!=2 or not 0<=float(r[0])<float(r[1])<=86400:raise ValueError('Choose a valid caption time range')
        windows=[tuple(r)]
    elif scope.get('clip_ids'):
        windows=[(clips[i][1]['start'],clips[i][1]['start']+speed_map.duration(clips[i][1])) for i in scope['clip_ids']]
    else:return None
    slices=[]
    for row in rows:
        for a,b in windows:
            low=max(a,row['start']);high=min(b,row['end'])
            if high<=low:continue
            if cue.get('binding'):
                owner=clips[row['owner_clip_id']][1];slices.append((speed_map.source_time(owner,low-owner['start']),speed_map.source_time(owner,high-owner['start'])))
            else:slices.append((low,high))
    return slices

def edit(project,body):
    candidate=copy.deepcopy(project);action=body.get('action')
    if action=='create':
        create(candidate,body.get('clip_ids') or [],body.get('mode','transcript'),body.get('text',''),body.get('display','phrase'),body.get('append',False),body.get('draft',False))
    elif action=='add':
        cue={'id':uid(),'text':str(body.get('text') or ''),'start':body.get('start',0),'end':body.get('end',3),'style':dict(body.get('style') or {}),'origin':'manual'}
        candidate.setdefault('captionTracks',[]).append({'id':'captions-'+uid(),'name':'On-screen text','cues':[cue]})
    elif action=='detach':
        ids=selected(candidate,body.get('scope'))
        resolved=timeline(candidate,include_hidden=True)
        changed=False
        for track in candidate.get('captionTracks',[]):
            cues=[]
            for cue in track['cues']:
                if cue['id'] not in ids or not cue.get('binding'):
                    cues.append(cue)
                    continue
                placed=[]
                for row in (row for row in resolved if row['id']==cue['id']):
                    # A cut inside a caption shows it on both sides; it stays one caption.
                    if placed and row['start']-placed[-1]['end']<.06:placed[-1]={**placed[-1],'end':max(placed[-1]['end'],row['end'])}
                    else:placed.append(row)
                if not placed:
                    cues.append(cue)
                    continue
                for index,row in enumerate(placed):
                    independent={**cue,'id':uid() if index else cue['id'],'start':row['start'],'end':row['end']}
                    independent.pop('binding')
                    cues.append(independent)
                changed=True
            track['cues']=cues
        if not changed:raise ValueError('Choose a linked caption with visible timeline timing')
    elif action in ('style','update','delete','visibility'):
        ids=selected(candidate,body.get('scope'))
        if not ids:raise ValueError('No editable captions match this selection. Create captions first.')
        patch=body.get('style') or {};validate_style(patch)
        fields=body.get('fields') or {}
        if set(fields)-{'text','start','end','hidden'}:raise ValueError('Unknown caption control')
        if 'hidden' in fields and not isinstance(fields['hidden'],bool):raise ValueError('Caption visibility must be true or false')
        # Split only the affected span for a clip/range-scoped style edit.
        if action=='style' and (body.get('scope',{}).get('clip_ids') or body.get('scope',{}).get('time_range')):
            split_ids=set()
            for track in candidate.get('captionTracks',[]):
                expanded=[]
                for cue in track['cues']:
                    if cue['id'] not in ids:expanded.append(cue);continue
                    slices=intervals(candidate,body['scope'],cue)
                    if slices is None:expanded.append(cue);split_ids.add(cue['id']);continue
                    binding=cue.get('binding');lo=binding['source_start'] if binding else cue['start'];hi=binding['source_end'] if binding else cue['end']
                    cuts=sorted({lo,hi}|{max(lo,min(hi,x)) for pair in slices for x in pair})
                    for index,(a,b) in enumerate(zip(cuts,cuts[1:])):
                        part=copy.deepcopy(cue);part['id']=cue['id'] if index==0 else uid()
                        if binding:part['binding'].update(source_start=a,source_end=b,source_window=True)
                        else:part.update(start=a,end=b)
                        expanded.append(part)
                        if any(a>=x-1e-7 and b<=y+1e-7 for x,y in slices):split_ids.add(part['id'])
                track['cues']=expanded
            ids=split_ids
        for track in candidate.get('captionTracks',[]):
            if action=='delete':track['cues']=[cue for cue in track['cues'] if cue['id'] not in ids];continue
            for cue in track['cues']:
                if cue['id'] not in ids:continue
                if action=='visibility':cue['hidden']=bool(body.get('hidden'))
                elif action=='style':cue['style']={} if body.get('reset') else {**cue.get('style',{}),**patch}
                else:
                    cue.update(copy.deepcopy(fields))
                    if 'start' in fields or 'end' in fields:cue.pop('binding',None)
        destination=body.get('track_id')
        if action=='update' and destination:
            target=next((t for t in candidate['captionTracks'] if t['id']==destination),None)
            if target is None:raise ValueError('That caption lane no longer exists')
            for track in candidate['captionTracks']:
                if track is target:continue
                moving=[cue for cue in track['cues'] if cue['id'] in ids and not cue.get('binding')]
                track['cues']=[cue for cue in track['cues'] if cue not in moving];target['cues'].extend(moving)
        candidate['captionTracks']=[t for t in candidate['captionTracks'] if t['cues']]
    else:raise ValueError('Unknown caption action')
    return validate(candidate)

def infer(message):
    text=message.casefold();style={}
    if re.search(r'\bbold(?:er)?\b',text):style['bold']=not bool(re.search(r'(?:not|remove|no) bold',text))
    if re.search(r'\bitalic\b',text):style['italic']=not bool(re.search(r'(?:not|remove|no) italic',text))
    colors={'white':'#ffffff','black':'#000000','yellow':'#ffdd55','pink':'#ff88cc','blue':'#70b8ff','red':'#ff5555','green':'#77dd99'}
    for name,value in colors.items():
        if re.search(name+r' (?:caption|text|font)',text):style['fill']=value
        if re.search(name+r' background|background.*?'+name,text):style.update(background=value,background_opacity=.8)
    if 'background' in text and 'background' not in style:style.update(background='#000000',background_opacity=.8)
    if re.search(r'(?:no|remove) background',text):style['background_opacity']=0
    if 'glow' in text:style.update(glow=0 if re.search(r'no glow|remove glow',text) else 12,glow_color='#ffffff')
    if 'shadow' in text:style.update(shadow_blur=8,shadow_y=3)
    if 'stroke' in text or 'outline' in text:style.update(stroke=2,stroke_color='#000000')
    # Resolve each requested color by its role; never reuse a glow color as a background.
    names='|'.join(colors);token=r'(#[0-9a-f]{6}|'+names+r')'
    for role,key in [(r'(?:font|text|caption)(?: color)?','fill'),(r'background(?: color)?','background'),(r'glow(?: color)?','glow_color'),(r'stroke(?: color)?','stroke_color'),(r'shadow(?: color)?','shadow_color')]:
        match=re.search(r'\b'+role+r'\s*(?:to|is|=|:|in)?\s*'+token+r'\b',text)
        if not match:match=re.search(token+r'\s+'+role+r'\b',text)
        if match:
            value=match.group(1);style[key]=colors.get(value,value)
            if key=='background':style['background_opacity']=style.get('background_opacity',.8)
            if key=='glow_color':style['glow']=style.get('glow',12)
    if re.search(r'higher|move.*up|top of',text):style['y']=20 if 'top' in text else 65
    if re.search(r'lower|bottom of',text):style['y']=85
    for key,label in [('size','size'),('x','position x'),('y','position y')]:
        match=re.search(label+r'\s*(?:to|=|at)?\s*(\d+(?:\.\d+)?)',text)
        if match:style[key]=float(match[1])
    return style

def frame_items(project,cues,time):
    clips=lookup(project)
    result=[]
    for cue in cues:
        if not cue['start']<=time<cue['end']:continue
        opacity=1.
        owner=clips.get(cue.get('owner_clip_id'))
        if cue['style'].get('inherit_fades') and owner:
            clip=owner[1];duration=speed_map.duration(clip)
            transition=clip.get('transition') or {}
            transitions=transition.get('items',transition.get('stack',[transition])) if isinstance(transition,dict) else transition
            for effect in transitions:
                seconds=float(effect.get('dur') or 0)
                if effect.get('enabled',True) and effect.get('type') in ('fade','dissolve') and seconds>0:
                    elapsed=time-clip['start']
                    opacity*=max(0,min(1,(duration-elapsed)/seconds if effect.get('edge')=='end' else elapsed/seconds))
        item={'text':cue['text'],'style':{**cue['style'],'opacity':1 if owner else opacity}}
        # What a lesson's presenter says is read on the whole picture, not inside the corner circle.
        if owner and not (owner[1].get('lessonPresenter') and cue.get('origin') in ('transcript','lyrics')):
            import caption_group
            item['group']=caption_group.motion(owner[1],time)
            item['parent_filters']=caption_group.filters(owner[1],project['canvas'],time)
            item['parent_post_filters']=caption_group.post_filters(owner[1],project['canvas'],time)
        result.append(item)
    return result

def export_video(project,root,outdir,total):
    import local_fonts,nle
    cues=timeline(project)
    if not cues:return None
    boundaries=sorted({0.,float(total)}|{max(0,min(float(total),float(c[key]))) for c in cues for key in ('start','end')})
    if len(boundaries)>5000:raise ValueError('Export captions in smaller sequences (at most 2,500 cues)')
    if any(cue.get('owner_clip_id') or cue['style'].get('inherit_fades') for cue in cues):
        boundaries=sorted(set(boundaries)|{i/24 for i in range(math.ceil(total*24)+1)})
    paths=[]
    for a,b in zip(boundaries,boundaries[1:]):
        active=frame_items(project,cues,(a+b)/2)
        plate=local_fonts.plate(root,project['canvas'],active)['path'];paths.append((plate,b-a))
    listing=Path(outdir)/'captions.ffconcat'
    def quote(p):return str(p).replace("'","'\\''")
    listing.write_text('ffconcat version 1.0\n'+''.join("file '"+quote(p)+"'\noption framerate 24\nduration "+str(d)+'\n' for p,d in paths)+"file '"+quote(paths[-1][0])+"'\noption framerate 24\n")
    target=Path(outdir)/'caption-overlay.mov'
    result=nle.run(['ffmpeg','-nostdin','-y','-v','error','-f','concat','-safe','0','-i',str(listing),'-vf','fps=24','-t',str(total),'-c:v','qtrle','-pix_fmt','argb',str(target)])
    if result.returncode:raise ValueError('Caption overlay render failed: '+result.stderr[-500:])
    return target

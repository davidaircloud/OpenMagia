"""Project-scoped editing tools used by UI and MCP. No runtime dependencies."""
import copy
import hashlib
import json
import math
import re
from pathlib import Path
import speed_map

EDIT_FIELDS = {'start','in','out','zoom','position','motion','keyframes','transformLayers','color','blur','mask','audioFade','audioProcessing','volume','transition','muted','detached','speed','subtitles','audioClipId','captionSourceId'}
PROJECT_FIELDS = {'subtitle_burn_in','captionTracks','captionStyle','productionBoard','productionRequests','canvas'}


def check_canvas(canvas):
    if not isinstance(canvas,dict) or set(canvas)!={'width','height'} or any(type(canvas[k]) is not int or not 64<=canvas[k]<=7680 for k in ('width','height')):raise ValueError('Canvas requires integer width and height between 64 and 7680 pixels')


def revision(project):
    return hashlib.sha256(json.dumps({k:v for k,v in project.items() if k not in ('color_previews','ui_layout','storyboard_draft')},sort_keys=True,separators=(',',':')).encode()).hexdigest()


def validate_clip(clip, media):
    if clip.get('speed'):
        if not isinstance(clip['speed'],dict):raise ValueError('Invalid speed ramp')
        clip['speed'].setdefault('from',clip['in']);clip['speed'].setdefault('to',clip['out'])
    speed_map.segments(clip)
    if not math.isfinite(float(clip['start'])) or float(clip['start']) < 0:
        raise ValueError('Timeline start must be finite and nonnegative')
    if media.get('kind') != 'image' and float(clip['out']) > float(media.get('duration',0))+.05:
        raise ValueError('Trim exceeds source duration')
    for name in ('zoom','volume'):
        if name in clip and (not math.isfinite(float(clip[name])) or float(clip[name]) < 0):
            raise ValueError('Invalid '+name)
    color=clip.get('color') or {}
    for key in ('lut','input_lut'):
        if color.get(key) and not re.fullmatch(r'media/luts/[a-f0-9]{64}\.cube',str(color[key])):
            raise ValueError('Use a project-imported LUT')
    if color.get('input','auto') not in ('auto','rec709','pq','hlg','log'):
        raise ValueError('Unknown input color space')
    if color.get('input') == 'log' and not color.get('input_lut'):
        raise ValueError('Log footage requires the camera’s Log-to-Rec.709 input LUT')


def propose(project, request):
    if request.get('revision') != revision(project):
        raise ValueError('Project changed. Refresh the proposal before applying it.')
    operations=request.get('operations')
    if not isinstance(operations,list) or not 1 <= len(operations) <= 200:
        raise ValueError('Provide 1–200 editing operations')
    candidate=copy.deepcopy(project)
    media={m['id']:m for m in candidate.get('media',[])}
    for op in operations:
        kind=op.get('op')
        if kind=='media_update':
            fields=op.get('fields',{});item=media.get(op.get('media_id'))
            if not item or set(fields)!={'name'} or not isinstance(fields['name'],str) or not fields['name'].strip() or len(fields['name'])>200:raise ValueError('Provide a media label of 1–200 characters')
            item['name']=fields['name'].strip();continue
        if kind=='project':
            fields=op.get('fields',{})
            if set(fields)-PROJECT_FIELDS:raise ValueError('Unsupported project setting')
            if 'canvas' in fields:check_canvas(fields['canvas'])
            if 'subtitle_burn_in' in fields and not isinstance(fields['subtitle_burn_in'],bool):raise ValueError('Subtitle burn-in must be true or false')
            candidate.update(copy.deepcopy(fields));__import__('captions').validate(candidate);__import__('production_service').validate(candidate);continue
        track=next((t for t in candidate['tracks'] if any(c['id']==op.get('clip_id') for c in t['clips'])),None)
        clip=next((c for c in track['clips'] if c['id']==op.get('clip_id')),None) if track else None
        if kind=='add':
            track=next((t for t in candidate['tracks'] if t['id']==op.get('track_id')),None)
            if not track or op.get('media_id') not in media: raise ValueError('Unknown track or media')
            m=media[op['media_id']]
            clip={'id':hashlib.sha256((str(request.get('request_id',''))+str(len(track['clips']))+json.dumps(op,sort_keys=True)).encode()).hexdigest()[:12], 'mediaId':m['id'],'start':0.,'in':0.,'out':float(m.get('duration') or 5)}
            track['clips'].append(clip)
        elif not clip: raise ValueError('Unknown clip')
        if kind=='delete': track['clips'].remove(clip);continue
        if kind=='move':
            destination=next((t for t in candidate['tracks'] if t['id']==op.get('track_id')),None)
            if not destination or destination['kind']!=track['kind']:raise ValueError('Choose a compatible destination track')
            track['clips'].remove(clip);destination['clips'].append(clip)
            continue
        if kind not in ('add','update'): raise ValueError('Unknown operation')
        fields=op.get('fields',{})
        if not isinstance(fields,dict) or set(fields)-EDIT_FIELDS: raise ValueError('Unknown clip field')
        clip.update(copy.deepcopy(fields));validate_clip(clip,media[clip['mediaId']])
    for track in candidate['tracks']:
        clips=sorted(track['clips'],key=lambda c:c['start'])
        for previous,current in zip(clips,clips[1:]):
            if current['start'] < previous['start']+speed_map.duration(previous)-1e-6:
                raise ValueError('Clips overlap in one lane. Adjust the start or choose another track.')
    return candidate


def search(project, query):
    terms=re.findall(r'\w+',str(query).casefold())
    if not terms:return []
    results=[]
    for m in project.get('media',[]):
        entries=[{'text':m.get('name',''),'start':0,'kind':'name'}]
        entries += [{'text':w.get('word',''),'start':w['start'],'kind':'dialogue','end':w['end']} for w in m.get('transcript',{}).get('words',[])]
        # Search contiguous speech, retaining the first matched source timestamp.
        words=m.get('transcript',{}).get('words',[])
        for i,w in enumerate(words):
            if len(terms)<2 or terms[0] not in w.get('word','').casefold():continue
            entries.append({'text':' '.join(x.get('word','') for x in words[i:i+max(8,len(terms)+2)]),'start':w['start'],'end':words[min(len(words)-1,i+max(8,len(terms)+2)-1)]['end'],'kind':'dialogue'})
        entries += m.get('visual_index',{}).get('frames',[])
        seen=set()
        for entry in entries:
            text=entry.get('text','');score=sum(t in text.casefold() for t in terms)/len(terms)
            key=(entry.get('kind','screen'),round(float(entry.get('start',0)),1))
            if score<1 or key in seen:continue
            seen.add(key);results.append({'media_id':m['id'],'name':m.get('name'), 'text':text, 'start':float(entry.get('start',0)), 'end':entry.get('end'),'kind':key[0], 'score':score})
    return sorted(results,key=lambda r:(-r['score'],r['media_id'],r['start']))[:100]


def validate_words(words, duration):
    if not isinstance(words,list) or len(words)>100000:raise ValueError('Invalid word list')
    output=[];previous=0.
    for w in words:
        start,end=float(w['start']),float(w['end']);text=str(w.get('word','')).strip()
        if not text or not all(math.isfinite(x) for x in (start,end)) or start<previous or end<=start or end>duration+.05:
            raise ValueError('Words require ordered source-time boundaries inside the media')
        output.append({'word':text,'start':start,'end':end,'probability':w.get('probability'),'id':str(w.get('id') or hashlib.sha256((str(len(output))+'|'+str(start)+'|'+str(end)+'|'+text).encode()).hexdigest()[:16])});previous=start
    return output


def subtitle_cues(project):
    media={m['id']:m for m in project.get('media',[])};cues=[]
    for track in project.get('tracks',[]):
        if track.get('muted') and track['kind']=='video':continue
        for c in track['clips']:
            if not c.get('subtitles'):continue
            for w in media.get(c['mediaId'],{}).get('transcript',{}).get('words',[]):
                low,high=max(c['in'],w['start']),min(c['out'],w['end'])
                if high>low:
                    cues.append({'start':c['start']+speed_map.timeline_time(c,low),'end':c['start']+speed_map.timeline_time(c,high),'text':w['word']})
    # A title is part of the picture, not something that was said.
    cues += [{'start':c['start'],'end':c['end'],'text':c['text']} for c in __import__('captions').timeline(project) if c.get('origin') not in ('title','lesson-title')]
    return sorted(cues,key=lambda w:w['start'])


def embedded_cues(project):
    """Cues for a player's own subtitle track: only text that is not drawn into the
    picture, never overlapping, because MP4 text tracks collapse overlaps."""
    plain={key:value for key,value in project.items() if key!='captionTracks'};output=[]
    for cue in subtitle_cues(plain):
        if output and cue['start']<output[-1]['end']:
            if cue['start']-output[-1]['start']<.001:
                output[-1]['text']+=' '+cue['text'];output[-1]['end']=max(output[-1]['end'],cue['end']);continue
            output[-1]['end']=cue['start']
        output.append(dict(cue))
    return output


def subtitle_text(project, format='srt'):
    return format_cues(subtitle_cues(project),format)


def format_cues(cues, format='srt'):
    def stamp(t):
        ms=round(t*1000);h,ms=divmod(ms,3600000);m,ms=divmod(ms,60000);s,ms=divmod(ms,1000)
        return f'{h:02}:{m:02}:{s:02}{"," if format=="srt" else "."}{ms:03}'
    rows=['WEBVTT\n'] if format=='vtt' else []
    for i,cue in enumerate(cues,1):
        text=cue['text'].replace('\n',' ').replace('-->','→')
        rows.append(f'{i}\n{stamp(cue["start"])} --> {stamp(cue["end"])}\n{text}\n')
    return '\n'.join(rows)

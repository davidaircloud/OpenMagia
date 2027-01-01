"""Typed Inspector vocabulary shared by Magia, MCP and the operation service."""
import copy
import math
import re
import uuid
import editor_service
import speed_map


def number(low,high,description=''):return {'type':'number','minimum':low,'maximum':high,'description':description}
def obj(properties,required=()):return {'type':'object','properties':properties,'required':list(required),'additionalProperties':False}
def enum(*values):return {'type':'string','enum':list(values)}
def nullable(schema):return {'anyOf':[schema,{'type':'null'}]}
BOOL={'type':'boolean'}
TEXT={'type':'string','maxLength':128}
POINT=obj({'id':TEXT,'at':number(0,1,'Normalized clip position, 0=start, 1=end'),'zoom':number(.1,8),'x':number(0,1,'Normalized image center'),'y':number(0,1)},('at','zoom','x','y'))
KEYFRAMES=obj({'enabled':BOOL,'points':{'type':'array','items':POINT,'maxItems':100,'minItems':1}})
WHEEL=obj({'x':number(-1,1,'Red/cyan axis; neutral 0'),'y':number(-1,1,'Yellow/blue axis; neutral 0')})
COLOR=obj({'wheels':obj({key:WHEEL for key in ('shadows','midtones','highlights')}),'enabled':BOOL,'exposure':number(-2,2,'stops'),'contrast':number(0,2,'Multiplier: 1=unchanged, 1.1=slightly more'),'saturation':number(0,2,'Multiplier: 1=unchanged, 0=black and white'),'temperature':number(-1,1,'Negative=cool/blue, positive=warm/amber'),'tint':number(-1,1),'highlights':number(-1,1),'shadows':number(-1,1),'input':enum('auto','rec709','pq','hlg','log'),'input_lut':nullable({'type':'string','pattern':r'^media/luts/[a-f0-9]{64}\.cube$'}),'lut':nullable({'type':'string','pattern':r'^media/luts/[a-f0-9]{64}\.cube$'})})
TRANSITION_ITEM=obj({'id':TEXT,'type':enum('cut','dissolve','fade','wipe','slide','circle'),'edge':enum('start','end'),'dur':number(0,60,'timeline seconds'),'enabled':BOOL})
TRANSITION=obj({**TRANSITION_ITEM['properties'],'action':enum('append','replace','clear'),'items':{'type':'array','items':TRANSITION_ITEM,'maxItems':32}})
MASK=obj({'enabled':BOOL,'type':enum('none','split','cinematic','rounded','rectangle','ellipse','circle','diamond','heart','star'),'x':number(0,100),'y':number(0,100),'width':number(1,100),'height':number(1,100),'invert':BOOL})
FIELDS={
 'name':{'type':'string','maxLength':200,'description':'Media label shown by the Inspector; shared clips of this media use the same label. Source files are not renamed.'}, 'start':number(0,86400,'Timeline start in seconds'),'in':number(0,86400,'Source trim in, seconds'),'out':number(.001,86400,'Source trim out, seconds'),
 'zoom':number(.1,8,'Multiplier: 1=original; 1.25=25% larger'),'position':obj({'x':number(-100,100,'Percent of canvas width'),'y':number(-100,100,'Percent of canvas height')}),
 'color':nullable(COLOR),'speed':nullable(obj({'start':number(.125,8,'Speed at source anchor from'),'end':number(.125,8,'Speed at source anchor to'),'from':number(0,86400),'to':number(.001,86400)})),
 'motion':nullable(obj({'type':enum('none','push-in','pull-out','pan-left','pan-right','pan-up','pan-down')})),
 'keyframes':nullable(KEYFRAMES),'transformLayers':{'type':'array','items':obj({'id':TEXT,'name':TEXT,'keyframes':KEYFRAMES},('keyframes',)),'maxItems':20},
 'transition':nullable(TRANSITION),'blur':nullable(obj({'enabled':BOOL,'amount':number(0,40,'pixels')})), 'mask':nullable(MASK),
 'audioFade':nullable(obj({'in':number(0,86400,'timeline seconds'),'out':number(0,86400,'timeline seconds')})),
 'audioProcessing':nullable(obj({'voice':BOOL,'denoise':BOOL,'compress':BOOL,'loudness':BOOL,'target_lufs':number(-24,-9),'true_peak':number(-3,-.1)})),
 'volume':number(0,2,'Linear gain multiplier; 1=unchanged'),'muted':BOOL,'detached':BOOL,'subtitles':BOOL,
 'delete':BOOL,'subtitle_burn_in':BOOL,
}
ADJUSTMENTS=obj(FIELDS)
PANELS={'captions':['text','timing','font','bold','italic','position','background','stroke','shadow','glow'],'clip':['name','start','in','out','speed','muted','detached','volume','subtitles','subtitle_burn_in','delete'],'transform':['zoom','position'],'color':['color'],'animate':['motion','keyframes','transformLayers','audioFade'],'transitions':['transition'],'effects':['blur','mask','audioProcessing']}
NOTES={'color':'Merge individual settings; preserve input transform/LUTs. Cold weather is a cooler grade, not generated snow.', 'animate':'Keyframe at/x/y use 0–1. Position outside animation uses percent. transformLayers stack independently.', 'transitions':'Use append to retain existing edges; replace to replace the stack; clear removes it. fade is a picture fade/dip to black, dissolve blends shots.', 'clip':'in/out use source seconds. start/fades use timeline seconds. Speed anchors are source seconds. Changing speed does not ripple neighbors; collisions require an explicit timing proposal.', 'effects':'Blur/masks preview and export. Voice processing and loudness apply during export.', 'subtitles':'Enable display after transcribe_media completes; edit_subtitle_words updates source word timing. Export SRT/VTT or set_subtitle_burn_in separately.'}


def catalog():return {'panels':PANELS,'ui_groups':{'animate':['animate','transitions']},'adjustments_schema':ADJUSTMENTS,'notes':NOTES,'caption_tools':['list_local_fonts','inspect_captions','propose_captions'],'analysis_tasks':TASKS_SCHEMA,'workflow':'inspect_clip → propose_inspector_edit (or a named panel proposal) → user confirmation → apply_inspector_edit. Reset is available in Magia.'}


def validate(schema,value,path='adjustments'):
    if 'anyOf' in schema:
        for choice in schema['anyOf']:
            try:validate(choice,value,path);return
            except ValueError:pass
        raise ValueError(path+' has an invalid value')
    kind=schema.get('type')
    if kind=='null':
        if value is not None:raise ValueError(path+' must be null')
    elif kind=='boolean':
        if not isinstance(value,bool):raise ValueError(path+' must be true or false')
    elif kind=='number':
        if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or not schema.get('minimum',-math.inf)<=value<=schema.get('maximum',math.inf):raise ValueError(path+' is outside its supported range')
    elif kind=='string':
        if not isinstance(value,str) or len(value)>schema.get('maxLength',1024):raise ValueError(path+' must be text')
        if schema.get('pattern') and not re.fullmatch(schema['pattern'],value):raise ValueError(path+' must use a project-imported LUT')
    elif kind=='array':
        if not isinstance(value,list) or not schema.get('minItems',0)<=len(value)<=schema.get('maxItems',200):raise ValueError(path+' has an invalid number of items')
        for i,item in enumerate(value):validate(schema['items'],item,f'{path}[{i}]')
    elif kind=='object':
        if not isinstance(value,dict):raise ValueError(path+' must be an object')
        if schema.get('additionalProperties') is False and set(value)-set(schema.get('properties',{})):raise ValueError('Unknown '+path+' setting: '+', '.join(set(value)-set(schema['properties'])))
        if set(schema.get('required',[]))-set(value):raise ValueError(path+' is missing required settings')
        for key,item in value.items():
            if key in schema.get('properties',{}):validate(schema['properties'][key],item,path+'.'+key)
    if 'enum' in schema and value not in schema['enum']:raise ValueError(path+' is not a supported choice')


def merge(original,patch):
    if isinstance(original,dict) and isinstance(patch,dict):return {**copy.deepcopy(original),**{key:merge(original.get(key),value) for key,value in patch.items()}}
    return copy.deepcopy(patch)


def inspect(project,clip_id):
    track=next((t for t in project['tracks'] if any(c['id']==clip_id for c in t['clips'])),None)
    if not track:raise ValueError('Unknown clip')
    clip=next(c for c in track['clips'] if c['id']==clip_id);media=next(m for m in project['media'] if m['id']==clip['mediaId'])
    return {'project':project['slug'],'revision':editor_service.revision(project),'clip':clip,'media':media,'track':{'id':track['id'],'name':track.get('name'),'kind':track['kind']},'timeline_duration':speed_map.duration(clip),'panels':['clip','captions','animate','effects'] if track['kind']=='audio' else list(PANELS),'tools':catalog()}


def descriptions(fields):
    rows=[]
    for key,value in fields.items():
        if key=='color':
            if value is None:rows.append('Reset color');continue
            names={'temperature':'Temperature','exposure':'Exposure','contrast':'Contrast','saturation':'Saturation','tint':'Tint','highlights':'Highlights','shadows':'Shadows','enabled':'Color enabled','input':'Input transform','input_lut':'Camera LUT','lut':'Look LUT'}
            rows += [names.get(k,k)+': '+str(v) for k,v in value.items()]
        elif key=='transition':rows.append('Transitions: '+('clear' if value is None else ', '.join(str(value.get(k)) for k in ('type','edge','dur') if k in value) or 'updated stack'))
        elif key=='speed':rows.append('Speed: reset' if value is None else f"Speed {value.get('start',1)}× → {value.get('end',value.get('start',1))}×")
        elif key=='zoom':rows.append(f'Zoom {value:g}×')
        elif key in ('in','out','start'):rows.append({'in':'Trim in','out':'Trim out','start':'Timeline start'}[key]+f': {value:g}s')
        elif key=='delete':rows.append('Remove clip from timeline')
        elif key=='keyframes':rows.append('Animation: '+('off' if value is None or value.get('enabled') is False else str(len(value.get('points') or []))+' keyframes'))
        elif key=='transformLayers':rows.append(str(len(value))+' independent animation layers')
        elif key=='mask':rows.append('Mask: '+('off' if value is None else value.get('type','updated')))
        elif key=='blur':rows.append('Blur: '+('off' if value is None else str(value.get('amount',0))+' px'))
        elif key=='audioProcessing':rows.append('Audio processing (export): '+('off' if value is None else ', '.join(k for k,v in value.items() if v is True)))
        elif isinstance(value,dict):rows.append(key+': '+', '.join(k+' '+str(v) for k,v in value.items() if k not in ('points','items','keyframes')))
        else:rows.append(key+': '+str(value))
    return rows


def compile_operations(project,clip_ids,adjustments):
    validate(ADJUSTMENTS,adjustments)
    if not adjustments:raise ValueError('Choose at least one Inspector setting')
    if not isinstance(clip_ids,list) or not 1<=len(clip_ids)<=200 or len(set(clip_ids))!=len(clip_ids):raise ValueError('Choose 1–200 distinct clips')
    lookup={c['id']:(t,c) for t in project['tracks'] for c in t['clips']};media={m['id']:m for m in project['media']};operations=[];summary=[]
    project_fields={key:value for key,value in adjustments.items() if key=='subtitle_burn_in'}
    if project_fields:
        operations.append({'op':'project','fields':project_fields});summary.append({'clip':'Video export','changes':['Burn subtitles into video: '+str(project_fields['subtitle_burn_in'])]})
    adjustments={key:value for key,value in adjustments.items() if key!='subtitle_burn_in'}
    if not adjustments:return operations,summary
    for identifier in clip_ids:
        if identifier not in lookup:raise ValueError('Unknown clip '+str(identifier))
        track,clip=lookup[identifier];item=media[clip['mediaId']]
        if 'name' in adjustments:
            operations.append({'op':'media_update','media_id':clip['mediaId'],'fields':{'name':adjustments['name']}})
        if adjustments.get('delete'):
            if len(adjustments)!=1:raise ValueError('Removing a clip must be its own proposal')
            operations.append({'op':'delete','clip_id':identifier});summary.append({'clip':item.get('name',identifier),'changes':['Remove clip from timeline']});continue
        visual={'zoom','position','color','motion','keyframes','transformLayers','transition','blur','mask'}
        if track['kind']=='audio' and set(adjustments)&visual:raise ValueError('Picture controls cannot be applied to an audio lane')
        if set(adjustments)&{'audioFade','audioProcessing','volume','detached'} and not item.get('hasAudio') and item.get('kind')!='audio':raise ValueError('This source has no audio')
        if 'speed' in adjustments and item.get('kind')=='image':raise ValueError('Use trim duration to change a still image’s length')
        fields={key:merge(clip.get(key),value) for key,value in adjustments.items() if key not in ('delete','name')}
        if isinstance(fields.get('speed'),dict):
            fields['speed'].setdefault('start',1);fields['speed'].setdefault('end',fields['speed']['start']);fields['speed'].setdefault('from',fields.get('in',clip['in']));fields['speed'].setdefault('to',fields.get('out',clip['out']))
        if isinstance(fields.get('motion'),dict) and fields['motion'].get('type') not in (None,'none'):
            if item.get('kind')=='image':fields.setdefault('keyframes',None)
            elif 'keyframes' not in adjustments:
                kind=fields['motion']['type'];a={'at':0,'zoom':1.08,'x':.5,'y':.5};b={**a,'at':1}
                if kind=='push-in':a['zoom']=1;b['zoom']=1.15
                elif kind=='pull-out':a['zoom']=1.15;b['zoom']=1
                elif kind=='pan-left':a['x']=.54;b['x']=.46
                elif kind=='pan-right':a['x']=.46;b['x']=.54
                elif kind=='pan-up':a['y']=.54;b['y']=.46
                elif kind=='pan-down':a['y']=.46;b['y']=.54
                fields['keyframes']={'enabled':True,'points':[a,b]};fields['motion']={'type':'none'}
        if 'keyframes' in fields and fields['keyframes']:
            points=fields['keyframes'].get('points') or ([{'at':0,'zoom':1,'x':.5,'y':.5},{'at':1,'zoom':1.25,'x':.5,'y':.5}] if fields['keyframes'].get('enabled',True) else [])
            fields['keyframes']['points']=points
            if any(b['at']<=a['at'] for a,b in zip(points,points[1:])):raise ValueError('Animation points must have increasing positions')
            for point in points:point.setdefault('id','agent-kf-'+uuid.uuid4().hex[:10])
            fields['keyframes'].setdefault('enabled',True)
        for layer in fields.get('transformLayers',[]):
            layer.setdefault('id','agent-layer-'+uuid.uuid4().hex[:10]);layer.setdefault('name','Transform')
            points=layer['keyframes'].get('points') or []
            if not points:raise ValueError('A transform layer needs keyframe points')
            if any(b['at']<=a['at'] for a,b in zip(points,points[1:])):raise ValueError('Layer animation points must have increasing positions')
            for point in points:point.setdefault('id','agent-kf-'+uuid.uuid4().hex[:10])
        if isinstance(adjustments.get('transition'),dict):
            patch=copy.deepcopy(adjustments['transition']);action=patch.pop('action','append');existing=clip.get('transition') or {};items=copy.deepcopy(existing.get('items') or ([existing] if existing.get('type') not in (None,'cut') else []))
            if action=='clear':items=[]
            elif 'items' in patch:items=patch['items']
            else:
                if patch.get('type')=='cut':items=[]
                else:
                    patch.setdefault('id','agent-tr-'+uuid.uuid4().hex[:10]);patch.setdefault('edge','start');patch.setdefault('dur',.5);patch.setdefault('type','dissolve');patch.setdefault('enabled',True)
                    items=items+[patch] if action=='append' else [patch]
            for entry in items:
                entry.setdefault('id','agent-tr-'+uuid.uuid4().hex[:10])
                if float(entry.get('dur',0))>speed_map.duration({**clip,**fields}):raise ValueError('Transition duration exceeds the clip duration')
            fields['transition']={'items':items}
        for length in (fields.get('audioFade') or {}).values():
            if length>speed_map.duration({**clip,**fields}):raise ValueError('Audio fades cannot exceed the clip duration')
        if fields:operations.append({'op':'update','clip_id':identifier,'fields':fields})
        summary.append({'clip':item.get('name',identifier),'changes':descriptions(adjustments)})
    return operations,summary


def propose(app,body):
    with app.lock:
        project=app.load_project()
        if body.get('project')!=project['slug']:raise ValueError('The active project changed')
        if body.get('revision')!=editor_service.revision(project):raise ValueError('The project changed; inspect the clip again')
        operations,summary=compile_operations(project,body.get('clip_ids') or [body.get('clip_id')],body.get('adjustments') or {})
        candidate=editor_service.propose(project,{'revision':editor_service.revision(project),'operations':operations})
        import magia_chat
        previews=[{'action':'color-preview','media_id':clip['mediaId'],'clip_id':clip['id']} for track in candidate['tracks'] if track['kind']=='video' for clip in track['clips'] if clip['id'] in (body.get('clip_ids') or [body.get('clip_id')]) and ('color' in (body.get('adjustments') or {}))][:4] if hasattr(app,'ROOT') else []
        public=magia_chat.store_candidate(project,candidate,summary,body.get('label') or label_for(body.get('adjustments') or {}),body.get('instruction') or '',clip_ids=body.get('clip_ids') or [body.get('clip_id')],options=affected_categories(body.get('adjustments') or {}),adjustments=body.get('adjustments') or {},tasks=previews)
        return {'proposal':public,'reply':'Review these Inspector changes before applying them.'}


def infer_adjustments(message):
    """Conservative no-model interpretation; never invent new visual content."""
    text=message.casefold();fields={}
    if re.search(r'cold weather|cold(er)? (?:look|tone|feel)|winter|frost|icy|chilly|cool(er)? (?:look|tone|picture)|\bcold\b',text):fields['color']={'enabled':True,'temperature':-.35,'saturation':.9,'contrast':1.06}
    elif re.search(r'warm(er)?|golden|sunset|amber',text):fields['color']={'enabled':True,'temperature':.25}
    for tonal in ('shadows','midtones','highlights'):
        if re.search(r'(cool|blue|warm|amber)(?:er)? (?:the )?'+tonal,text):
            warm=bool(re.search(r'(warm|amber)(?:er)? (?:the )?'+tonal,text))
            fields['color']={'enabled':True,'wheels':{tonal:{'x':.15 if warm else -.15,'y':.2 if warm else -.2}}}
    for key in ('exposure','contrast','saturation','temperature','tint','highlights','shadows'):
        found=re.search(r'\b'+key+r'\s*(?:to|at|of|=)?\s*(-?\d+(?:\.\d+)?)\s*(%)?',text)
        if found:
            value=float(found[1]);value=value/100 if found[2] else value;fields.setdefault('color',{'enabled':True})[key]=value
    if re.search(r'bright(er|en)|lighten',text):fields.setdefault('color',{'enabled':True}).setdefault('exposure',.25)
    if re.search(r'dark(er|en)|moody',text):fields.setdefault('color',{'enabled':True}).setdefault('exposure',-.2)
    if re.search(r'black and white|monochrome|grayscale|greyscale',text):fields.setdefault('color',{'enabled':True})['saturation']=0
    found=re.search(r'zoom(?: in| out)?\s*(?:to|by|at)?\s*(\d+(?:\.\d+)?)\s*(%|x|×)?',text)
    if found:
        value=float(found[1]);value=value/100 if found[2]=='%' else value
        if 'zoom in by' in text:value=1+value
        if 'zoom out by' in text:value=1-value
        fields['zoom']=value
    elif re.search(r'zoom (in|out)|push in|pull out',text):
        inward=not re.search(r'zoom out|pull out',text)
        fields['keyframes']={'enabled':True,'points':[{'at':0,'zoom':1 if inward else 1.15,'x':.5,'y':.5},{'at':1,'zoom':1.15 if inward else 1,'x':.5,'y':.5}]}
    for axis,negative,positive in (('x','left','right'),('y','up','down')):
        found=re.search(r'(?:move|position|shift|pan)\s+(?:it\s+)?('+negative+'|'+positive+r')\s*(?:by\s*)?(\d+(?:\.\d+)?)?\s*%?',text)
        if found:fields.setdefault('position',{})[axis]=(-1 if found[1]==negative else 1)*float(found[2] or 10)
    if re.search(r'blur',text):
        amount=re.search(r'blur\s*(?:to|by|at)?\s*(\d+(?:\.\d+)?)',text)
        fields['blur']=None if re.search(r'(?:no|remove|disable) blur',text) else {'enabled':True,'amount':float(amount[1]) if amount else 6}
    if 'mask' in text or 'cinematic bars' in text:
        kind=next((word for word in MASK['properties']['type']['enum'] if word!='none' and word in text),'rectangle')
        fields['mask']=None if re.search(r'(?:no|remove|disable) (?:the )?mask',text) else {'enabled':True,'type':kind,'invert':'invert' in text}
    if re.search(r'speed|slow(?:er| down| motion)|faster|half speed|double speed',text):
        rates=re.findall(r'(\d*\.?\d+)\s*[x×]',text)
        if rates:fields['speed']={'start':float(rates[0]),'end':float(rates[-1])}
        elif re.search(r'slow|half',text):fields['speed']={'start':.5,'end':.5}
        elif re.search(r'faster|double',text):fields['speed']={'start':2,'end':2}
    if re.search(r'\bunmute\b',text):fields['muted']=False
    elif re.search(r'\bmute\b',text):fields['muted']=True
    gain=re.search(r'(?:volume|audio level)\s*(?:to|at|=)?\s*(\d+(?:\.\d+)?)\s*(%|x|×)?',text)
    if gain:fields['volume']=float(gain[1])/(100 if gain[2]=='%' else 1)
    for label,key in (('trim in','in'),('trim out','out'),('start at','start')):
        found=re.search(label+r'\s*(?:to|at|=)?\s*(\d+(?:\.\d+)?)',text)
        if found:fields[key]=float(found[1])
    if re.search(r'burn.*(?:subtitle|caption)',text):fields['subtitle_burn_in']=not bool(re.search(r'(?:don.t|do not|disable|no) burn',text))
    if re.search(r'(?:show|enable|turn on) (?:word )?subtitles',text):fields['subtitles']=True
    if re.search(r'(?:hide|disable|turn off|remove) (?:word )?subtitles',text):fields['subtitles']=False
    rename=re.search(r'(?:rename (?:this |the selected )?clip|name (?:this |the )?clip)(?: to)?[ :]+[\"\']?(.+?)[\"\']?$' ,message,re.I)
    if rename:fields['name']=rename[1].strip()
    if re.search(r'(?:delete|remove) (?:this|the selected) clip',text):fields={'delete':True}
    return fields


def affected_categories(fields):
    mapping={'color':'color','zoom':'transforms','position':'transforms','keyframes':'transforms','motion':'transforms','transformLayers':'transforms','transition':'transitions','audioFade':'audio','audioProcessing':'audio_cleanup','in':'pacing','out':'pacing','start':'pacing'}
    return {mapping[key]:True for key in fields if key in mapping}


def gentler(fields):
    fields=copy.deepcopy(fields)
    for key,value in (fields.get('color') or {}).items():
        if key in ('exposure','temperature','tint','highlights','shadows'):fields['color'][key]=value*.5
        elif key in ('contrast','saturation'):fields['color'][key]=1+(value-1)*.5
    for wheel in (fields.get('color') or {}).get('wheels',{}).values():
        for axis in ('x','y'):
            if axis in wheel:wheel[axis]*=.5
    if isinstance(fields.get('blur'),dict) and 'amount' in fields['blur']:fields['blur']['amount']*=.5
    if 'zoom' in fields:fields['zoom']=1+(fields['zoom']-1)*.5
    return fields

TASK_SCHEMA=obj({'action':enum('transcribe','align-lyrics','index-screen','color-preview'),'media_id':{'type':'string'},'clip_id':{'type':'string'},'captions':{'type':'boolean','description':'Add editable phrase captions when transcription finishes'}},('action','media_id'))
TASKS_SCHEMA={'type':'array','items':TASK_SCHEMA,'maxItems':4}


def infer_tasks(message,items):
    tasks=[];text=message.casefold();seen=set()
    action='transcribe' if re.search(r'transcrib|generat.*(?:subtitle|caption)|add (?:word )?(?:subtitle|caption)|automatic (?:subtitle|caption)',text) else 'index-screen' if re.search(r'index.*(?:screen|footage)|enable screen search',text) else 'color-preview' if re.search(r'(?:render|accurate).*colou?r preview',text) else None
    if action:
        for item in items:
            if action=='transcribe' and not item.get('has_audio'):continue
            if action=='index-screen' and item['kind']=='audio':continue
            key=item.get('media_id') if action!='color-preview' else item['id']
            if key in seen:continue
            seen.add(key);tasks.append({'action':action,'media_id':item['media_id'],'clip_id':item['id']})
    return tasks


def label_for(fields,tasks=()):
    groups={'name':'Name','color':'Color','zoom':'Framing','position':'Framing','keyframes':'Animation','transformLayers':'Animation','motion':'Animation','transition':'Transitions','blur':'Blur','mask':'Mask','speed':'Speed','audioFade':'Audio fades','volume':'Audio level','audioProcessing':'Audio processing','muted':'Mute','detached':'Clip audio','subtitles':'Subtitles','start':'Timing','in':'Trim','out':'Trim','delete':'Remove clip','subtitle_burn_in':'Subtitle export'}
    labels=list(dict.fromkeys(groups.get(key,key) for key in fields))
    labels+=list(dict.fromkeys({'align-lyrics':'Lyric captions','transcribe':'Word subtitles','index-screen':'Screen search','color-preview':'Color preview'}[task['action']] for task in tasks))
    return ' · '.join(dict.fromkeys(labels)) or 'Inspector adjustments'


def compile_scope(project,clip_ids,adjustments):
    """A whole-edit request applies each field only to appropriate source kinds."""
    visual={'zoom','position','color','motion','keyframes','transformLayers','transition','blur','mask'}
    audio={'audioFade','audioProcessing','volume','detached'}
    lookup={c['id']:(track,c) for track in project['tracks'] for c in track['clips']};media={m['id']:m for m in project['media']};operations=[];summary=[]
    if 'subtitle_burn_in' in adjustments:
        ops,rows=compile_operations(project,clip_ids,{'subtitle_burn_in':adjustments['subtitle_burn_in']});operations+=ops;summary+=rows
    adjustments={key:value for key,value in adjustments.items() if key!='subtitle_burn_in'}
    for identifier in clip_ids:
        track,clip=lookup[identifier];source=media[clip['mediaId']];fields=copy.deepcopy(adjustments)
        if track['kind']=='audio':fields={key:value for key,value in fields.items() if key not in visual}
        if not source.get('hasAudio') and source.get('kind')!='audio':fields={key:value for key,value in fields.items() if key not in audio}
        if source.get('kind')=='image':fields.pop('speed',None)
        if fields:
            ops,rows=compile_operations(project,[identifier],fields);operations+=ops;summary+=rows
    if not operations:raise ValueError('These controls are not available for the selected source types')
    return operations,summary

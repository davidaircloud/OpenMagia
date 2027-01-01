"""Revision-bound visual storyboards and candidate production on the existing model queue."""
import copy
import hashlib
import json
from pathlib import Path
import re
import threading
import time
import uuid
import captions
import editor_service
import speed_map

KEYS=('productionBoard','productionRequests')
_LAUNCHING=set()
_LAUNCH_LOCK=threading.Lock()

CONTINUITY=('continue_previous','source_media_id','source_frame')
def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def content(shot):return {k:shot.get(k) for k in ('prompt','seconds','caption','preview_style','character_ids','character_reference_ids','reference_media_ids','caption_style','video_style')}|{k:shot[k] for k in CONTINUITY if shot.get(k)}
def storyboard_canvas(project,message=''):
    match=re.search(r'\b(16\s*:\s*9|9\s*:\s*16|1\s*:\s*1|4\s*:\s*3)\b',message)
    ratio=match[1].replace(' ','') if match else None
    if not ratio:
        if re.search(r'\b(vertical|portrait)\b',message,re.I):ratio='9:16'
        elif re.search(r'\blandscape\b',message,re.I):ratio='16:9'
        elif re.search(r'\bsquare\b',message,re.I):ratio='1:1'
        else:
            c=project['canvas'];r=c['width']/c['height'];ratio=min(('16:9','9:16','1:1','4:3'),key=lambda value:abs(r-float(value.split(':')[0])/float(value.split(':')[1])))
    w,h={'16:9':(1280,720),'9:16':(720,1280),'1:1':(768,768),'4:3':(1024,768)}[ratio]
    return {'width':w,'height':h}

def preview_size(canvas):
    from fractions import Fraction
    ratio=Fraction(canvas['width'],canvas['height']);a,b=ratio.numerator,ratio.denominator
    scale=max(1,round(512/max(a,b)/32));return a*32*scale,b*32*scale

def shot_hash(shot):return digest({k:v for k,v in content(shot).items() if k!='video_style'})
def legacy_shot_hash(shot):return digest(content(shot))
def _full_hashes(shot):
    """Hashes that also counted empty continuity settings, as some saved approvals do."""
    value={**content(shot),**{k:shot.get(k) for k in CONTINUITY}}
    return digest({k:v for k,v in value.items() if k!='video_style'}),digest(value)
def approved(shot):return bool(shot.get('approved_hash')) and shot['approved_hash'] in (shot_hash(shot),legacy_shot_hash(shot),*_full_hashes(shot))
def preview_hash(shot):return shot_hash(shot)

H3='h3';MOTION='huashu-motion'
def engine_id(value):
    text=str(value or '').strip().casefold()
    if text in ('huashu-motion','huashu','motion','huashu motion','motion-graphics'):return MOTION
    if text in ('h3','video','default','video-model'):return H3
    raise ValueError('Choose the video engine: h3 (the installed video model) or huashu-motion (motion-graphics templates)')
def board_engine(board):return (board or {}).get('engine') or H3
def engine_label(engine):return 'Huashu Motion (motion-graphics templates)' if engine==MOTION else 'The installed video model'
def motion_ready(app):
    try:return bool(app.motion_engine_state()['ready'])
    except AttributeError:return False
def require_engine(app,engine):
    if engine==MOTION and not motion_ready(app):raise ValueError('Huashu Motion is not installed. Install it in Settings → Models → Skills, or use the h3 video engine.')
def preview_current(shot,preview):
    return bool(preview and preview.get('status')=='ready' and shot.get('preview_hash') in (preview_hash(shot),legacy_shot_hash(shot),*_full_hashes(shot)))

def tracks_hash(project):return digest({'tracks':project.get('tracks',[]),'captions':project.get('captionTracks',[])})

def validate(project):
    board=project.get('productionBoard')
    if board:
        if not isinstance(board,dict) or not isinstance(board.get('id'),str) or not isinstance(board.get('scenes'),list) or not 1<=len(board['scenes'])<=24:raise ValueError('Use a visual storyboard of 1–24 scenes')
        if board.get('video_style','realistic') not in ('original','realistic','sketch'):raise ValueError('Unknown final video style')
        if not isinstance(board.get('cast',[]),list) or len(board.get('cast',[]))>12:raise ValueError('Use at most 12 recurring characters')
        for c in board.get('cast',[]):
            if not isinstance(c,dict) or not isinstance(c.get('id'),str) or not isinstance(c.get('name'),str) or not 1<=len(c['name'])<=80 or not isinstance(c.get('description'),str) or len(c['description'])>2000 or not isinstance(c.get('shot_ids'),list) or set(c['shot_ids'])-{s['id'] for s in board['scenes']}:raise ValueError('Invalid storyboard character')
        ids=set()
        for shot in board['scenes']:
            if not isinstance(shot.get('id'),str) or shot['id'] in ids or not isinstance(shot.get('prompt'),str) or not 1<=len(shot['prompt'])<=6000:raise ValueError('Invalid storyboard scene')
            ids.add(shot['id'])
            if not isinstance(shot.get('seconds'),(int,float)) or not 1<=shot['seconds']<=15:raise ValueError('Each generation shot must be 1–15 seconds')
            if shot.get('video_style','realistic') not in ('original','realistic','sketch') or shot.get('preview_style','realistic') not in ('original','realistic','sketch'):raise ValueError('Choose realistic or sketch treatment')
            captions.validate_style(shot.get('caption_style') or {})
            if len(str(shot.get('caption','')))>2000:raise ValueError('Storyboard caption is too long')
    requests=project.get('productionRequests',[])
    if not isinstance(requests,list) or len(requests)>100:raise ValueError('Too many production requests')
    return project

def capabilities(app):
    images=[]
    for key,module in getattr(app,'IMAGE_MODULES',{}).items():
        try:ready=bool(module.state().get('ready'))
        except Exception:ready=False
        images.append({'id':key,'ready':ready})
    selected=app.active_image_model() if hasattr(app,'active_image_model') else 'h3'
    native=bool(Path(getattr(app,'H3_BIN','')).is_file())
    if native and hasattr(app,'partition_ready'):native=bool(app.partition_ready(app.H3_MODEL,'FL2VA'))
    if selected=='h3':images.append({'id':'h3','ready':native})
    image=next((m['id'] for m in images if m['id']==selected and m['ready']),next((m['id'] for m in images if m['ready']),None))
    try:music=app.yue_music_state();music_ready=bool(music.get('ready') or music.get('available') or music.get('worker_ready'))
    except Exception:music_ready=False
    try:speech=app.speech_engine_state()
    except Exception:speech={'ready':False,'active':None,'models':[]}
    try:
        import avatar_models;avatar_ready=bool(avatar_models.state()['ready'])
    except Exception:avatar_ready=False
    if hasattr(app,'using_fastvideo') and app.using_fastvideo():
        native=bool(app.fast_video.state().get('ready'))
    engines=[{'id':H3,'ready':native,'makes':'Moving video from a scene description: people, places, camera moves, any visual style. Needs approved scenes; image previews are optional.'},
             {'id':MOTION,'ready':motion_ready(app),'makes':'Motion graphics from templates: animated words, title cards, short lists, numbers, whiteboard and flat explainer diagrams. No people, live action or camera moves; no image previews needed.'}]
    return {'images':images,'image_model':image,'video_ready':native,'music_ready':music_ready,'speech_ready':bool(speech['ready']),'speech_model':speech['active'],'speech_models':[{'id':m['id'],'ready':m['ready']} for m in speech['models']],'avatar_ready':avatar_ready,'selected_image':selected,'engines':engines,'resource_policy':'One image, video, music, speech or avatar generation at a time (Huashu Motion films run on their own worker); original takes remain available.'}

def view(app,project):
    board=copy.deepcopy(project.get('productionBoard'));scenes={s['id']:s for s in project.get('scenes',[])};media={m['id']:m for m in project.get('media',[])}
    if board:
        if board.get('aspect_source')!='chat':board['canvas']=storyboard_canvas(project)
        for character in board.get('cast',[]):
            ref=scenes.get(character.get('preview_scene_id'));item=media.get(ref.get('mediaId')) if ref else None
            character['preview_status']=ref.get('status') if ref else 'not generated';character['preview_url']=app.media_url(item) if item else None
        for shot in board['scenes']:
            preview=scenes.get(shot.get('preview_scene_id'))
            shot['preview_status']=preview.get('status') if preview else 'not generated'
            shot['preview_current']=preview_current(shot,preview)
            shot['preview_error']=preview.get('error') if preview else None
            item=media.get(preview.get('mediaId')) if preview else None
            shot['preview_url']=app.media_url(item) if item else None
            video=scenes.get(shot.get('video_scene_id'));video_media=media.get(video.get('mediaId')) if video else None
            shot['video_status']=video.get('status') if video else None;shot['video_error']=video.get('error') if video else None;shot['video_url']=app.media_url(video_media) if video_media else None
            shot['approved']=approved(shot)
    requests=[]
    for request in project.get('productionRequests',[]):
        item=copy.deepcopy(request);jobs=[scenes.get(i) for i in request.get('scene_ids',[])];jobs=[j for j in jobs if j]
        if request.get('status')=='cancelled':status='cancelled'
        elif jobs and any(j.get('status')=='error' for j in jobs):status='failed'
        elif request.get('cancelled_scene_ids') and not any(j.get('status') in ('queued','running') for j in jobs):status='cancelled'
        elif jobs and all(j.get('status')=='ready' for j in jobs):status='used' if request.get('status')=='used' else 'awaiting review'
        elif any(j.get('status')=='running' for j in jobs):status='running'
        else:status=request.get('status','queued')
        item['status']=status;item['jobs']=[{'id':j['id'],'shot_id':j.get('production',{}).get('shot_id'),'name':j.get('name'),'status':j.get('status'),'error':j.get('error'),'media_id':j.get('mediaId'),'kind':j.get('generation_type'),'url':app.media_url(media[j['mediaId']]) if j.get('mediaId') in media else None} for j in jobs]
        requests.append(item)
    if board:board['engine']=board_engine(board)
    import explainer
    return {'board':board,'lesson':explainer.status(project),'requests':requests,'capabilities':capabilities(app),'revision':editor_service.revision(project),
            'video_style_help':'video_style is the final look: original = each scene keeps the look its own description asks for; realistic = photorealistic; sketch = animated pencil sketch. A video_style passed to produce applies to that run only; configure saves it on the board. Huashu Motion boards always use the template look.'}

def store(app,project,candidate,label,summary,spec=None):
    import magia_chat
    validate(candidate)
    proposal=magia_chat.store_candidate(project,candidate,summary,label,scope='timeline',production_action=spec,workspace='storyboard' if candidate.get('productionBoard')!=project.get('productionBoard') or (spec and any(r.get('id')==spec.get('request_id') and r.get('action') in ('previews','characters','produce') for r in candidate.get('productionRequests',[]))) or label=='Use generated storyboard sequence' else 'timeline',allow_noop=label=='Storyboard video settings' and spec is None)
    return {'proposal':proposal}

def draft(app,project,message,body):
    seconds=30.
    existing_music=None
    if re.search(r'existing music|current song|this music',message,re.I):
        songs=[c for t in project.get('tracks',[]) if t.get('kind')=='audio' for c in t.get('clips',[]) if not t.get('muted') and not c.get('muted')]
        chosen=[c for c in songs if c['id']==body.get('selected_clip_id')]
        if len(chosen or songs)==1:existing_music=(chosen or songs)[0]
        elif songs:raise ValueError('Select the song to use before planning its visuals')
    found=re.search(r'(\d+(?:\.\d+)?)\s*[-–]?\s*(?:seconds?|secs?|s\b)',message,re.I)
    if body.get('seconds'):seconds=float(body['seconds'])
    elif found:seconds=float(found[1])
    elif existing_music:seconds=min(120,max(6,speed_map.duration(existing_music)))
    words={'one':1,'two':2,'three':3,'four':4,'five':5,'six':6,'seven':7,'eight':8,'nine':9,'ten':10,'eleven':11,'twelve':12}
    counted=re.search(r'\b(\d{1,2}|'+'|'.join(words)+r')\s+(?:scenes?|shots?|cards?|beats?)\b',message,re.I)
    scene_count=int(body.get('scene_count') or 0) or (int(counted[1]) if counted and counted[1].isdigit() else words.get(counted[1].casefold(),0) if counted else 0)
    import motion_tools
    if body.get('engine'):engine=engine_id(body['engine'])
    elif re.search(r'motion[- ]graphics?|huashu|kinetic|whiteboard|motion film|title cards?|explainer',message,re.I) and motion_ready(app):engine=MOTION
    elif motion_ready(app) and not capabilities(app)['video_ready']:engine=MOTION
    else:engine=H3
    require_engine(app,engine)
    if engine==MOTION and not scene_count:scene_count=max(1,min(24,round(seconds/8)))
    if engine==MOTION:seconds=max(3*scene_count,min(120,seconds))
    else:seconds=max(scene_count or 6,min(120,seconds))
    style='sketch' if re.search(r'sketch|drawn|storyboard style',message,re.I) else 'original'
    creative_message=message
    if existing_music:
        import generation_context
        song=next(m for m in project['media'] if m['id']==existing_music['mediaId']);saved=generation_context.metadata(song,project)
        creative_message+=' Saved music direction: '+str(saved.get('original_prompt') or saved.get('prompt') or song.get('name',''))[:1600]
        lyrics=str((saved.get('params') or {}).get('lyrics') or '')
        if lyrics and not (saved.get('params') or {}).get('instrumental'):creative_message+=' Song lyrics as creative context (not a transcript): '+lyrics[:1600]
    filler={'create','plan','make','generate','a','an','the','me','my','please','second','seconds','sec','minute','minutes','video','film','story','storyboard','social','short','sketch','realistic','photorealistic','animated','with','and','some','captions','subtitles','music','ambient','soundtrack','style','in','long','for'}
    if not existing_music and not any(word not in filler for word in re.findall(r'[a-z]+',message.casefold())):return {'reply':'What should the video be about? You can also give a length, format and visual style, or I can use the project settings.','mode':'guided','suggestions':[{'label':'A quiet forest walk','message':'Plan a 20-second video about a quiet walk through a winter forest.'}]}
    result=app.make_magia_storyboard({'idea':creative_message,'detect_style':False,'duration_seconds':seconds,'optimize_five_seconds':True,'scene_count':scene_count,'engine':engine,'context':body.get('context') or {},'style':(project.get('style_profile') or {}).get('prompt','')},project,True)
    shots=[]
    for i,item in enumerate(result['scenes']):
        caption=str(item.get('caption') or '')
        if re.search(r'social|caption',message,re.I) and not caption:caption=' '.join(str(item.get('prompt','')).split()[-9:])
        shots.append({'id':uuid.uuid4().hex[:12],'name':item.get('name') or 'Scene '+str(i+1),'prompt':item['prompt'],'seconds':round(float(item.get('duration_seconds') or 5),3),'caption':caption,'preview_style':style,'character_ids':item.get('character_ids',[]),'character_reference_ids':item.get('character_reference_ids',{}),'reference_media_ids':item.get('reference_media_ids',[]),'video_style':'realistic','approved_hash':None})
    if shots[-1]['seconds']<1 and len(shots)>1:
        remainder=1-shots[-1]['seconds'];shots[-2]['seconds']-=remainder;shots[-1]['seconds']=1.
    if re.search(r'social|caption',message,re.I):
        import caption_copy
        for shot,text in zip(shots,caption_copy.suggest(app,[message+' Scene '+str(i+1)+' of '+str(len(shots))+'. '+s['prompt'][:600] for i,s in enumerate(shots)])):shot['caption']=text
    final_style='sketch' if re.search(r'(?:sketch|hand.drawn|drawn|animated sketch).*(?:video|film)|(?:video|film).*?(?:sketch|hand.drawn)',message,re.I) else 'realistic' if re.search(r'photoreal|live.action|realistic video',message,re.I) else 'original'
    if engine==MOTION:
        final_style='original'
        for shot in shots:shot['motion']={'template':motion_tools.pick_template(shot['prompt']+' '+message,project.get('canvas'))}
    for shot in shots:shot['video_style']=final_style
    candidate=copy.deepcopy(project);candidate['productionBoard']={'id':uuid.uuid4().hex[:12],'idea':message,'engine':engine,'canvas':storyboard_canvas(project,message),'aspect_source':'chat' if re.search(r'\b(?:16\s*:\s*9|9\s*:\s*16|1\s*:\s*1|4\s*:\s*3|vertical|portrait|landscape|square)\b',message,re.I) else 'project','preview_style':style,'video_style':final_style,'cast':[],'scenes':shots,'existing_music_clip_id':existing_music['id'] if existing_music else None,'music_brief':('Instrumental film underscore. '+message)[:1800] if not existing_music and re.search(r'music|soundtrack|score',message,re.I) else ''}
    if re.search(r'\b(?:16\s*:\s*9|9\s*:\s*16|1\s*:\s*1|4\s*:\s*3|vertical|portrait|landscape|square)\b',message,re.I):candidate['canvas']=copy.deepcopy(candidate['productionBoard']['canvas'])
    if engine==MOTION:
        return {'reply':'Here is the motion-graphics plan for Huashu Motion. Apply it, read each scene, approve the scene text, then produce. These scenes need no image previews.','mode':'guided','suggestions':[{'label':'Approve all scenes','message':'Approve the text of every scene.'}],**store(app,project,candidate,'Create motion storyboard',[{'clip':s['name'],'changes':[format(float(s['seconds']),'g')+' seconds · Huashu Motion '+s['motion']['template']+' template',s['prompt'][:200]]} for s in shots])}
    return {'reply':'Here is the scene plan. Apply it to review the storyboard, then generate image previews with an installed image model. Approve each scene before video production.','mode':'guided','suggestions':[{'label':'Generate previews','message':'Generate storyboard image previews.'}],**store(app,project,candidate,'Create visual storyboard',[{'clip':s['name'],'changes':[str(s['seconds'])+' seconds',s['prompt'][:200]]} for s in shots])}

def prepare(app,project,body):
    board=project.get('productionBoard');action=body.get('action');candidate=copy.deepcopy(project)
    if not board:raise ValueError('Create and apply a visual storyboard first')
    if body.get('revision') and body['revision']!=editor_service.revision(project):raise ValueError('The storyboard changed. The current revision is '+editor_service.revision(project)+'; prepare this change again with it.')
    motion_board=board_engine(board)==MOTION
    if action in ('configure','suggest-characters','add-character','approve-character','remove-character','revise-character','assign-character'):
        import production_cast
        return production_cast.edit(app,project,body)
    if action=='delete-scene':
        ids=body.get('shot_ids')
        if not isinstance(ids,list) or not ids or set(ids)-{shot['id'] for shot in board['scenes']}:
            raise ValueError('Choose existing storyboard scenes')
        busy=any(request.get('status') in ('approved','dispatching') and set(ids)&set(request.get('shot_ids',[])) for request in project.get('productionRequests',[]))
        busy=busy or any(scene.get('status') in ('running','queued') and scene.get('production',{}).get('shot_id') in ids for scene in project.get('scenes',[]))
        if busy:raise ValueError('Cancel generation for this scene before removing it')
        candidate['productionBoard']['scenes']=[shot for shot in board['scenes'] if shot['id'] not in ids]
        for character in candidate['productionBoard'].get('cast',[]):
            character['shot_ids']=[identifier for identifier in character['shot_ids'] if identifier not in ids]
        return store(app,project,candidate,'Remove storyboard scene',[{'clip':shot['name'],'changes':['Remove from the storyboard plan']} for shot in board['scenes'] if shot['id'] in ids])
    if action=='add-scene':
        scenes=candidate['productionBoard']['scenes']
        if len(scenes)>=24:raise ValueError('A storyboard can have up to 24 scenes')
        number=len(scenes)+1
        prompt=str(body.get('prompt') or '').strip()
        if len(prompt)>6000:raise ValueError('Keep the scene description under 6,000 characters')
        previous=scenes[-1] if scenes else None
        continuation=bool(body.get('continue_previous')) and previous is not None
        scenes.append({'id':uuid.uuid4().hex[:12],'name':f'Scene {number}','prompt':prompt or 'Describe the action and setting.','continue_previous':continuation,'character_ids':copy.deepcopy(previous.get('character_ids',[])) if continuation else [],'character_reference_ids':copy.deepcopy(previous.get('character_reference_ids',{})) if continuation else {},'reference_media_ids':copy.deepcopy(previous.get('reference_media_ids',[])) if continuation else [],'seconds':5.,'caption':'','preview_style':board.get('preview_style','sketch'),'video_style':board.get('video_style') or 'original','approved_hash':None})
        if motion_board:
            import motion_tools
            scenes[-1]['motion']={'template':motion_tools.pick_template(scenes[-1]['prompt'],project.get('canvas'))}
        return store(app,project,candidate,'Add storyboard scene',[{'clip':f'Scene {number}','changes':['Add a scene for review']}])
    ids=body.get('shot_ids') or [s['id'] for s in board['scenes']];shots=[s for s in board['scenes'] if s['id'] in ids]
    if set(ids)-{s['id'] for s in board['scenes']}:raise ValueError('A storyboard scene no longer exists')
    if action=='revise':
        patch=body.get('fields') or {}
        if set(patch)-{'prompt','caption','seconds','preview_style','caption_style','reference_media_ids','motion_template','say','layout','material_media_id',*CONTINUITY}:raise ValueError('Unknown storyboard setting')
        if set(patch)&{'say','layout','material_media_id'}:
            import explainer,lesson_layout
            if not board.get('lesson'):raise ValueError('Presenter words and layouts belong to an explainer plan')
            if 'say' in patch:patch={**patch,'say':explainer._text(patch['say'],600,'What the presenter says',True)}
            if 'layout' in patch and patch['layout'] not in explainer.LAYOUTS:raise ValueError('Choose a scene layout: '+', '.join(explainer.LAYOUTS))
            if patch.get('material_media_id') and not any(m['id']==patch['material_media_id'] and lesson_layout.ready(m) for m in project['media']):raise ValueError('Choose a ready video or image from Media')
        check_continuity(project,candidate['productionBoard']['scenes'],ids,patch)
        if 'motion_template' in patch:
            template=patch.pop('motion_template')
            if not motion_ready(app) or template not in {t['id'] for t in app.huashu_motion.templates()}:raise ValueError('Choose a Huashu Motion template from list_motion_templates')
            for shot in candidate['productionBoard']['scenes']:
                if shot['id'] in ids:shot['motion']={**(shot.get('motion') or {}),'template':template}
        if 'reference_media_ids' in patch:
            refs=patch['reference_media_ids']
            allowed={m['id'] for m in project['media'] if m.get('kind') in ('image','video','audio') and m.get('status','ready')=='ready'}
            if not isinstance(refs,list) or len(refs)>12 or any(not isinstance(ref,str) or ref not in allowed for ref in refs):
                raise ValueError('Choose up to 12 available reference assets')
        for shot in candidate['productionBoard']['scenes']:
            if shot['id'] in ids:shot.update(copy.deepcopy(patch));shot['approved_hash']=None
        return store(app,project,candidate,'Revise storyboard',[{'clip':s['name'],'changes':['Update '+', '.join(patch),'Review this scene again']} for s in shots])
    if action=='unapprove':
        for shot in candidate['productionBoard']['scenes']:
            if shot['id'] in ids:shot['approved_hash']=None
        return store(app,project,candidate,'Remove scene approval',[{'clip':s['name'],'changes':['Return to planning']} for s in shots])
    if action=='approve':
        scene_lookup={s['id']:s for s in project.get('scenes',[])}
        for shot in candidate['productionBoard']['scenes']:
            if shot['id'] not in ids:continue
            preview=scene_lookup.get(shot.get('preview_scene_id'))
            text_only=bool(body.get('text_only')) or motion_board
            if not text_only and not preview_current(shot,preview):raise ValueError('This scene has no current image preview. Generate one, or approve the scene text without a preview: “Approve scene text” under the scene in Storyboard, or text_only: true over MCP.')
            # A planning image may have a different aspect ratio from the final
            # video. Approval accepts its composition; generation uses the output format.
            shot['approved_hash']=shot_hash(shot)
            shot['approval_text_only']=text_only
            shot['approved_preview_media_id']=preview.get('mediaId') if preview_current(shot,preview) and not text_only else None
        return store(app,project,candidate,'Approve storyboard scenes',[{'clip':s['name'],'changes':['Approve this exact scene revision'+(' (text only)' if body.get('text_only') or motion_board else '')]} for s in shots])
    caps=capabilities(app)
    if action in ('previews','characters') and motion_board:raise ValueError('Huashu Motion scenes need no image previews or cast references. Approve the scene text, then produce.')
    if action in ('previews','characters') and not caps['image_model']:raise ValueError('Install an image model in Settings to generate storyboard previews. Text planning remains available.')
    if action=='produce' and body.get('approve_text'):
        # One review covers the scene text and its production.
        board=candidate['productionBoard'];shots=[s for s in board['scenes'] if s['id'] in ids]
        for shot in shots:
            shot['seconds']=float((body.get('seconds') or {}).get(shot['id'],shot['seconds']))
            shot.update(approved_hash=shot_hash(shot),approval_text_only=True,approved_preview_media_id=None)
    if action=='produce':
        if 'shot_ids' in body and not body['shot_ids']:raise ValueError('Select at least one approved scene')
        final_look='original' if motion_board else body.get('video_style') or board.get('video_style')
        if final_look not in ('original','realistic','sketch'):raise ValueError('Choose the final video style before producing scenes. Existing takes keep their generated look.')
        if motion_board:require_engine(app,MOTION)
        elif not caps['video_ready']:raise ValueError('Install the video generation model before producing the storyboard'+(', or switch this storyboard to the huashu-motion engine (configure, engine: huashu-motion)' if motion_ready(app) else ''))
        if any(not approved(s) for s in shots):raise ValueError('Review and approve every selected scene revision before producing video')
        scene_lookup={scene['id']:scene for scene in project.get('scenes',[])}
        for shot in shots:
            if shot.get('preview_scene_id') and not shot.get('approval_text_only'):
                preview=scene_lookup.get(shot['preview_scene_id'])
                if not preview_current(shot,preview) or not preview.get('mediaId'):
                    raise ValueError('The approved scene preview is stale or unavailable. Generate and approve a current preview before producing video, or explicitly choose text-only approval without the preview.')
                shot['approved_preview_media_id']=preview['mediaId']
        shots=[dict(shot,video_style=final_look) for shot in shots]
        if not motion_board and hasattr(app,'ref2va_available') and not app.ref2va_available() and not (hasattr(app,'using_fastvideo') and app.using_fastvideo()):
            needs_reference=any(s.get('preview_scene_id') and (s.get('preview_style','realistic')!=s.get('video_style','realistic') or s.get('preview_style')=='sketch' or s.get('character_ids') or s.get('reference_media_ids')) for s in shots)
            if needs_reference:raise ValueError('This video engine needs Ref2VA to reinterpret a sketch in a different final style. Install it, or generate previews in the chosen final style first.')
        if body.get('include_music') and not caps['music_ready']:raise ValueError('Connect or install the music model before including a soundtrack')
    render_output={}
    if action=='produce' and body.get('output') is not None:
        output=body['output']
        if not isinstance(output,dict):raise ValueError('Video output settings must be an object')
        aspect=output.get('aspect')
        dims={'1:1':(512,512),'16:9':(896,512),'9:16':(576,1024),'4:3':(1024,768)}
        if aspect not in dims:raise ValueError('Choose a supported video aspect ratio')
        width,height=dims[aspect]
        if output.get('resolution')=='native':
            width,height={'1:1':(768,768),'16:9':(1344,768),'9:16':(576,1024),'4:3':(1024,768)}[aspect]
        quality=output.get('quality','high')
        if quality not in ('balanced','high','reference'):raise ValueError('Choose a supported video quality')
        render_output={'width':width,'height':height,'steps':int(output.get('steps',30)),'seed':int(output.get('seed',42)),'quality':quality,'audio_mode':output.get('audio_mode','effects'),'audio_notes':str(output.get('audio_notes') or '')[:1500],'layers':45 if quality=='balanced' else 50,'reuse':2 if quality=='balanced' else 1}
        render_scenes=body.get('render_scenes') or []
        if len(render_scenes)!=len(shots) or {item.get('id') for item in render_scenes}!=set(ids):raise ValueError('The approved scene selection changed')
        overrides={item['id']:item for item in render_scenes}
        for shot in shots:
            item=overrides[shot['id']]
            prompt=str(item.get('prompt','')).strip()
            frames=int(item.get('frames',0))
            if not prompt or len(prompt)>12000 or not 8<=frames<=360:raise ValueError('Review scene prompts and durations')
            refs={key:copy.deepcopy(item[key]) for key in ('character_ids','character_reference_ids','reference_media_ids')}
            app.validate_references(app.scene_all_references(refs,project))
            shot['render_override']={**refs,'prompt':prompt,'seconds':frames/24}
    if action=='characters':
        shots=[dict(c,prompt='Character reference portrait, one subject, clear full-body and facial identity. '+c['description'],seconds=1,preview_style=board.get('video_style','realistic')) for c in board.get('cast',[]) if not body.get('character_id') or c['id']==body['character_id']]
        if not shots:raise ValueError('Add or suggest a recurring character first')
        ids=[c['id'] for c in shots]
    if action in ('previews','produce') and any(not c.get('character_id') and set(c.get('shot_ids',[]))&set(ids) for c in board.get('cast',[])):raise ValueError('Generate and approve assigned character references first, or reuse a character from Cast')
    if action not in ('previews','characters','produce'):raise ValueError('Unknown production action')
    active=[r for r in project.get('productionRequests',[]) if r.get('board_id')==board['id'] and r.get('action')==action and r.get('status') in ('approved','dispatching','queued')]
    scene_lookup={s['id']:s for s in project.get('scenes',[])}
    if any((not r.get('scene_ids') and set(r.get('shot_ids',[]))&set(ids)) or any(scene_lookup.get(i,{}).get('status') in ('queued','running') and scene_lookup.get(i,{}).get('production',{}).get('shot_id') in ids for i in r.get('scene_ids',[])) for r in active):raise ValueError('That production step is already queued or running')
    request={'id':uuid.uuid4().hex[:16],'board_id':board['id'],'action':action,'engine':board_engine(board) if action=='produce' else None,'shot_ids':ids,'shots':copy.deepcopy(shots),'image_model':caps['image_model'],'render_output':render_output,'mute_scene_audio':bool(body.get('mute_scene_audio')),'include_music':bool(body.get('include_music')),'music_brief':board.get('music_brief',''),'existing_music_clip_id':board.get('existing_music_clip_id'),'board_hash':digest(board),'status':'approved','created':time.time(),'destination_hash':tracks_hash(project),'scene_ids':[]}
    candidate.setdefault('productionRequests',[]).append(request)
    label='Generate character references' if action=='characters' else 'Generate storyboard image previews' if action=='previews' else 'Produce approved storyboard'
    def produce_line(s):
        if motion_board:return 'Huashu Motion film, '+format(float(s['seconds']),'g')+' s · '+str((s.get('motion') or {}).get('template') or 'kinetic-type')+' template · candidate take'
        return 'Generate '+str(s['seconds'])+' seconds of video · '+({'original':'each scene keeps the look its description asks for','realistic':'photorealistic','sketch':'animated sketch'}.get(s.get('video_style'),'each scene keeps the look its description asks for'))+(' (this run only; the board saves '+str(board.get('video_style'))+')' if body.get('video_style') and body.get('video_style')!=board.get('video_style') else '')+' · candidate take'
    summary=[{'clip':s['name'],'changes':[('Generate '+str(caps['image_model'])+' '+s.get('preview_style','realistic')+' preview') if action in ('previews','characters') else produce_line(s)]} for s in shots]
    if request['mute_scene_audio']:summary.append({'clip':'Scene audio','changes':['Mute generated scene audio in the timeline']})
    if request['include_music']:summary.append({'clip':'Soundtrack','changes':['Generate one instrumental music candidate from the saved brief']})
    return store(app,project,candidate,label,summary,{'request_id':request['id']})

def new_scene(app,project,sid,prompt,kind,production,shot=None,image_model=None,source=None):
    shot=shot or {};params={**app.default_params(project['canvas']),'frames':round(float(shot.get('seconds',5))*24),'width':project['canvas']['width'],'height':project['canvas']['height']}
    board=project.get('productionBoard') or {};target=board.get('canvas') if board.get('aspect_source')=='chat' else storyboard_canvas(project);target=target or storyboard_canvas(project)
    if kind=='image':
        width,height=preview_size(target);params.update(width=width,height=height,image_model=image_model)
    elif kind=='video':
        desired=target['width']/target['height'];width,height=min(((576,1024),(1024,576),(512,512),(896,512),(512,896),(1024,768),(768,1024)),key=lambda size:abs(size[0]/size[1]-desired));params.update(width=width,height=height)
    if kind=='image' and production.get('role')=='character':params.update(width=512,height=768)
    if kind=='music':params={'lyrics':'[Instrumental]','instrumental':True,'seed':42,'duration_seconds':min(600,sum(s['seconds'] for s in (project.get('productionBoard') or {}).get('scenes',[])) or 30)}
    image_canvas={'width':params['width'],'height':params['height']} if kind=='image' else None
    if kind=='image' and image_model not in getattr(app,'IMAGE_MODULES',{}):
        desired=params['width']/params['height'];width,height=min(((576,1024),(1024,576),(512,512),(896,512),(512,896),(1024,768),(768,1024)),key=lambda size:abs(size[0]/size[1]-desired));params.update(width=width,height=height)
    params=app.clamp_generation_params(params,kind)
    style_profile=copy.deepcopy(project.get('style_profile') or {})
    if production.get('board_id') and kind in ('image','video'):
        sketch=(shot.get('preview_style','realistic') if kind=='image' else shot.get('video_style','realistic'))=='sketch'
        look=shot.get('preview_style','original') if kind=='image' else shot.get('video_style','original')
        if look in ('sketch','realistic'):style_profile.update(name='Storyboard '+('preview' if kind=='image' else 'final video'),prompt='Monochrome pencil and ink, hand-drawn sketch treatment.' if sketch else 'Photorealistic live-action rendering, natural light and realistic materials; no sketch or cartoon treatment.')
    return {'id':sid,'name':('Preview · ' if kind=='image' else '')+shot.get('name','Soundtrack'),'prompt':prompt,'original_prompt':prompt,'refined_prompt':prompt,'generation_type':kind,'params':params,'image_canvas':image_canvas,'image_model':image_model or app.active_image_model(),'character_ids':shot.get('character_ids',[]) if kind!='music' else [],'character_reference_ids':shot.get('character_reference_ids',{}) if kind!='music' else {},'reference_media_ids':shot.get('reference_media_ids',[]) if kind!='music' else [],'source_media_id':source,'source_frame':'first','continuity_mode':('reference' if hasattr(app,'using_fastvideo') and app.using_fastvideo() else 'frame') if source else 'none','prompt_skill_id':None,'style_profile':style_profile,'use_project_style':bool(project.get('style_enabled',True)),'status':'queued','error':None,'mediaId':None,'clipId':None,'production':production,'production_candidate':True,'guide_answers':{},'chain':False,'optimize_references':True}

def check_continuity(project,scenes,ids,patch):
    """Refuse a continuation that could not be made, before anything is stored."""
    if 'continue_previous' in patch and not isinstance(patch['continue_previous'],bool):raise ValueError('continue_previous must be true or false')
    if 'source_frame' in patch and patch['source_frame'] not in ('first','last'):raise ValueError('Choose first or last source frame')
    if patch.get('source_media_id') is not None:
        source=next((m for m in project['media'] if m['id']==patch['source_media_id']),None)
        if not source or source.get('kind') not in ('image','video') or source.get('status','ready')!='ready':raise ValueError('Choose a ready image or video as the continuity source')
    for shot in scenes:
        merged={**shot,**patch}
        if shot['id'] not in ids or not merged.get('continue_previous'):continue
        if merged.get('source_media_id'):raise ValueError('Choose either continue_previous or an explicit source_media_id')
        if shot is scenes[0]:raise ValueError('The first storyboard scene has no previous scene')

def wire_storyboard_continuity(app,project,request):
    """Start each continued shot from the exact frame it was asked to follow."""
    if request.get('action')!='produce':return
    board=(project.get('productionBoard') or {}).get('scenes',[])
    scenes={s['id']:s for s in project.get('scenes',[])}
    produced={s['production'].get('shot_id'):s for s in scenes.values() if (s.get('production') or {}).get('request_id')==request['id']}
    for shot in request['shots']:
        scene=produced.get(shot['id'])
        if not scene:continue
        source=shot.get('source_media_id');dependency=None;frame=shot.get('source_frame') or 'last'
        if shot.get('continue_previous'):
            index=next((i for i,s in enumerate(board) if s['id']==shot['id']),0)
            if index==0:raise ValueError('The first storyboard scene has no previous scene')
            previous=board[index-1]
            predecessor=produced.get(previous['id']) or scenes.get(previous.get('video_scene_id'))
            if not predecessor:raise ValueError('Generate the previous storyboard scene before continuing it')
            pending=next((m for m in project['media'] if m.get('scene_id')==predecessor['id']),None)
            source=predecessor.get('mediaId') or (pending or {}).get('id');dependency=predecessor['id'];frame='last'
            if not source:raise ValueError('Previous storyboard scene has no generation media')
        if not source:continue
        if not any(m.get('id')==source for m in project.get('media',[])):raise ValueError('Continuity source is missing')
        scene.update(source_media_id=source,source_frame=frame,chain=False,depends_on_scene_id=dependency,continuity_mode='reference' if hasattr(app,'using_fastvideo') and app.using_fastvideo() else 'frame')
        scene['prompt']+=' Continuity: begin from the selected source frame; preserve the established subject identity, product geometry, wardrobe, lighting and screen direction. Advance the new action instead of repeating the previous action.'
        scene['refined_prompt']=scene['prompt']

def dispatch(app,slug,spec):
    """Runs after confirmation; persist all scene/job identities before dispatch."""
    import motion_tools
    if motion_tools.owns(app,slug,spec):return motion_tools.dispatch(app,slug,spec)
    if motion_tools.owns_board(app,slug,spec):return motion_tools.dispatch_board(app,slug,spec)
    with app.job_lock:
        with app.lock:
            p=app.load_project_slug(slug);request=next((r for r in p.get('productionRequests',[]) if r['id']==spec['request_id']),None)
            if not request or request.get('status') not in ('approved','dispatching'):return
            board=p.get('productionBoard') or {}
            take=request['action'] in ('extend','regenerate')
            if not take and request['action']!='media' and digest(board)!=request.get('board_hash'):
                request.update(status='failed',error='Storyboard changed before dispatch. Prepare a new request.');app.save_project(p);return
            request['status']='queued';request['scene_ids']=[]
            for shot in request['shots']:
                sid='prod-'+digest([request['id'],shot['id']])[:16];kind=request['kind'] if request['action']=='media' else 'image' if request['action'] in ('previews','characters') else 'video'
                if any(s['id']==sid for s in p.get('scenes',[])):request['scene_ids'].append(sid);continue
                prompt=shot['prompt']
                if kind=='image' and request['action']!='media':prompt=('A clean pencil storyboard frame, monochrome sketch. ' if shot.get('preview_style')=='sketch' else 'One finished frame in the visual style described in the scene. ')+prompt+' No captions or text baked into the picture.'
                if kind=='video' and not take and request['action']!='media':prompt=('Photorealistic live-action moving video. Use any sketch reference only for composition; render real materials and lighting. ' if shot.get('video_style','realistic')=='realistic' else 'Animated pencil-and-ink sketch film. Keep the hand-drawn monochrome treatment throughout. ' if shot.get('video_style')=='sketch' else 'Moving video in the scene and project visual style, preserving any cartoon or illustrative treatment described. Planning sketches are composition references only. ')+prompt
                source=None
                if kind=='video' and take:
                    original=captions.lookup(p).get(request['target_clip_id'])
                    if not original or original[1]!=request['target_clip']:raise ValueError('The selected clip changed before generation. Prepare a new candidate.')
                    c=original[1];m=next(m for m in p['media'] if m['id']==c['mediaId'])
                    root=app.proj_dir(slug);path=root/'media'/'thumbs'/('take-anchor-'+request['id']+'.png');path.parent.mkdir(parents=True,exist_ok=True)
                    app.nle.extract_frame(app.abs_media(p,m),path,speed_map.source_time(c,max(0,speed_map.duration(c)-1/24)) if request['action']=='extend' else c['in'])
                    reference=app.add_media(p,path,'Candidate reference','image','generated')
                    if request['action']=='extend':source=reference['id']
                    else:shot['reference_media_ids']=list(shot.get('reference_media_ids',[]))+[reference['id']]
                original_reference_ids=list(shot.get('reference_media_ids',[]))
                original_scene_prompt=shot.get('prompt','')
                if kind=='video' and not take and request['action']!='media':
                    old=next((s for s in p['scenes'] if s['id']==shot.get('preview_scene_id')),None)
                    preview_id=shot.get('approved_preview_media_id')
                    if preview_id:
                        if not old or old.get('status')!='ready' or old.get('mediaId')!=preview_id:
                            raise ValueError('The approved preview is unavailable. Generate and approve its replacement before rendering.')
                        if shot.get('preview_style','realistic')==shot.get('video_style','realistic') and shot.get('preview_style')!='sketch' and not (shot.get('render_override') or shot.get('character_ids') or shot.get('reference_media_ids')):source=preview_id
                        else:
                            shot['reference_media_ids']=list(dict.fromkeys(list(shot.get('reference_media_ids',[]))+[preview_id]))
                            prompt+=' Use the storyboard image to preserve scene composition, environment, palette and staging while animating the requested action in the final visual style. Cast references describe character identity.'
                if kind=='video' and shot.get('render_override'):
                    override=shot['render_override']
                    extra_refs=[ref for ref in shot.get('reference_media_ids',[]) if ref not in original_reference_ids]
                    shot={**shot,**override}
                    shot['reference_media_ids']=list(dict.fromkeys(shot['reference_media_ids']+extra_refs))
                    prompt=prompt.replace(original_scene_prompt,shot['prompt'],1)
                if kind=='video' and not take and request['action']!='media':
                    # The video model draws whatever is named here, so no example objects.
                    prompt+=' Continuous moving footage: carry out this scene’s action over time. Everything described moves naturally, with natural depth and parallax when the camera moves. Add nothing that is not described, and keep the requested visual style.'
                scene=new_scene(app,p,sid,prompt,kind,{'request_id':request['id'],'board_id':request.get('board_id'),'shot_id':shot['id'],'role':'character' if request['action']=='characters' else kind},shot,request.get('image_model'),source)
                if kind=='video' and request.get('render_output'):
                    settings={**request['render_output']}
                    audio_notes=settings.pop('audio_notes','').strip()
                    scene['params']=app.clamp_generation_params({**scene['params'],**settings},kind)
                    if audio_notes:
                        scene['prompt']+=' Audio direction: '+audio_notes
                        scene['refined_prompt']=scene['prompt']
                if kind=='video' and board.get('lesson') and request.get('mute_scene_audio') and not request.get('render_output'):
                    scene['params']=app.clamp_generation_params({**scene['params'],'audio_mode':'silent'},kind)
                if request['action']=='media':
                    scene['params']=copy.deepcopy(request['params']);scene['image_canvas']=copy.deepcopy(request.get('image_canvas'))
                refs=app.scene_all_references(scene,p);app.validate_reference_availability(refs);app.validate_references(refs)
                p.setdefault('scenes',[]).append(scene);p.setdefault('order',[]).append(sid);request['scene_ids'].append(sid)
                if request['action']=='characters':
                    for character in board.get('cast',[]):
                        if character['id']==shot['id']:character['preview_scene_id']=sid;character['preview_hash']=digest({k:character.get(k) for k in ('name','description')})
                for current in board.get('scenes',[]):
                    if current['id']==shot['id']:
                        current['preview_scene_id' if kind=='image' else 'video_scene_id']=sid
                        if kind=='image':current['preview_hash']=preview_hash(current);current['approved_hash']=None
            if request.get('include_music'):
                sid='prod-'+digest([request['id'],'music'])[:16]
                if not any(s['id']==sid for s in p['scenes']):p['scenes'].append(new_scene(app,p,sid,request.get('music_brief') or 'Instrumental cinematic underscore','music',{'request_id':request['id'],'board_id':board['id'],'role':'music'}));p['order'].append(sid)
                request['scene_ids'].append(sid)
            # Use the existing pending-media implementation without starting a second queue.
            app.repair_generation_placeholders(p);wire_storyboard_continuity(app,p,request);app.save_project(p)
            for sid in request['scene_ids']:
                if sid!=app.active_job and sid not in app.queue:app.queue.append(sid)
        app.pump_queue(p)

def launch(app,slug,spec):
    key=(slug,spec['request_id'])
    with _LAUNCH_LOCK:
        if key in _LAUNCHING:return
        _LAUNCHING.add(key)
    def work():
        try:dispatch(app,slug,spec)
        except Exception as e:
            with app.lock:
                p=app.load_project_slug(slug);r=next((r for r in p.get('productionRequests',[]) if r['id']==spec['request_id']),None)
                if r:r.update(status='failed',error=str(e));app.save_project(p)
        finally:
            with _LAUNCH_LOCK:_LAUNCHING.discard(key)
    threading.Thread(target=work,daemon=True).start()

def use(app,project,body):
    request=next((r for r in project.get('productionRequests',[]) if r['id']==body.get('request_id')),None)
    if not request:raise ValueError('Unknown production request')
    if request.get('action') in ('extend','regenerate'):return use_take(app,project,body,request)
    if request.get('action')!='produce':raise ValueError('Storyboard images are reviewed on their scene cards')
    if request.get('status')=='used':raise ValueError('These takes are already on the timeline')
    scenes={s['id']:s for s in project['scenes']};jobs=[scenes.get(i) for i in request.get('scene_ids',[])]
    if not jobs or any(not s or s.get('status')!='ready' for s in jobs):raise ValueError('Wait until all selected generation jobs are ready')
    candidate=copy.deepcopy(project);media={m['id']:m for m in candidate['media']};base=next((t for t in candidate['tracks'] if t['id']=='V1' and t['kind']=='video'),next((t for t in reversed(candidate['tracks']) if t['kind']=='video'),None))
    if base is None:raise ValueError('Add a picture track first')
    start=max((c['start']+speed_map.duration(c) for t in candidate['tracks'] for c in t['clips']),default=0)
    song_id=request.get('existing_music_clip_id')
    song=next((c for t in candidate['tracks'] if t['kind']=='audio' for c in t['clips'] if c['id']==song_id),None)
    music_under_picture=bool(song and not base['clips'])
    if music_under_picture:start=song['start']
    cursor=start;summary=[]
    if song:summary.append({'clip':'Existing music','changes':['Keep the current song and its settings']})
    for shot in request['shots']:
        scene=next((s for s in jobs if s.get('production',{}).get('shot_id')==shot['id']),None)
        if not scene or scene.get('mediaId') not in media:raise ValueError('Generated source is missing')
        m=media[scene['mediaId']];duration=min(float(m['duration']),shot['seconds'])
        clip={'id':uuid.uuid4().hex[:12],'mediaId':m['id'],'start':cursor,'in':0.,'out':duration,'zoom':1.,'sceneId':scene['id'],'transition':{'type':'dissolve','dur':min(.3,duration/4)}}
        if request.get('mute_scene_audio'):clip['volume']=0.
        base['clips'].append(clip)
        if shot.get('caption'):
            captions.create(candidate,[clip['id']],'editorial',shot['caption'])
            if shot.get('caption_style'):
                for track in candidate['captionTracks']:
                    for cue in track['cues']:
                        if cue.get('binding',{}).get('clip_id')==clip['id']:cue['style']=copy.deepcopy(shot['caption_style'])
        summary.append({'clip':shot['name'],'changes':['Place new take at '+str(round(cursor,2))+'s',str(round(duration,2))+'s'+(' · add editable caption' if shot.get('caption') else '')]});cursor+=duration
    if music_under_picture:
        available=speed_map.duration(song);needed=cursor-start
        if available>needed+1e-6:
            song['out']=speed_map.source_time(song,needed);summary.append({'clip':'Existing music','changes':['Trim the timeline song to the new visual sequence; keep the source file unchanged']})
        elif available<needed-1e-6:summary.append({'clip':'Existing music','changes':['Only '+str(round(available,2))+' seconds are available; the remaining '+str(round(needed-available,2))+' seconds have no soundtrack. Review timing before placing.']})
    music=next((s for s in jobs if s.get('generation_type')=='music'),None)
    if music:
        m=media[music['mediaId']];candidate['tracks'].append({'id':'A-prod-'+request['id'][:8],'name':'Storyboard soundtrack','kind':'audio','clips':[{'id':uuid.uuid4().hex[:12],'mediaId':m['id'],'start':start,'in':0.,'out':min(float(m['duration']),cursor-start),'audioFade':{'in':.3,'out':.8},'sceneId':music['id']}]});summary.append({'clip':'Soundtrack','changes':['Place underneath the new sequence; trim to available music duration']})
    for r in candidate['productionRequests']:
        if r['id']==request['id']:r['status']='used'
    return store(app,project,candidate,'Use generated storyboard sequence',summary)

def handle(app,action,body):
    with app.lock:
        project=copy.deepcopy(app.load_project())
        if body.get('project')!=project['slug']:raise ValueError('The active project changed')
    if action=='production-generate':return generate_take(app,project,body)
    if action=='production-state':return view(app,project)
    if action=='production-caption-preview':
        import local_fonts
        shot=next((s for s in (project.get('productionBoard') or {}).get('scenes',[]) if s['id']==body.get('shot_id')),None)
        if not shot:raise ValueError('Storyboard scene not found')
        result=local_fonts.plate(app.proj_dir(project['slug']),project['canvas'],[{'text':shot['caption'],'style':{**captions.DEFAULT_STYLE,**shot.get('caption_style',{})}}] if shot.get('caption') else [])
        return {k:v for k,v in result.items() if k!='path'}
    if action=='production-draft':return draft(app,project,str(body.get('message') or ''),body)
    if action=='production-use':return use(app,project,body)
    if action=='production-propose':return prepare(app,project,body)
    if action=='production-edit':
        import magia_chat
        # A direct control is already the user's command. Keep its validation
        # and commit atomic so another finishing scene cannot expire approval.
        if body.get('action')=='suggest-characters':
            result=prepare(app,project,body)
            return magia_chat.handle(app,'chat-apply',{'project':project['slug'],'id':result['proposal']['id']})
        with app.lock:
            current=copy.deepcopy(app.load_project())
            if current['slug']!=body['project']:raise ValueError('The active project changed')
            result=prepare(app,current,body)
            return magia_chat.handle(app,'chat-apply',{'project':current['slug'],'id':result['proposal']['id']})
    if action=='production-cancel':
        request=next((r for r in project.get('productionRequests',[]) if r['id']==body.get('request_id')),None)
        if not request:raise ValueError('Unknown production request')
        target=body.get('scene_id')
        if target and target not in request.get('scene_ids',[]):raise ValueError('That job does not belong to this request')
        with app.lock:
            current=app.load_project();record=next(r for r in current['productionRequests'] if r['id']==request['id'])
            if not target:record['status']='cancelled'
            else:record.setdefault('cancelled_scene_ids',[]).append(target)
            cancelled=[s for s in project['scenes'] if s['id'] in request.get('scene_ids',[]) and (not target or s['id']==target) and s.get('status') in ('queued','running')]
            for scene in cancelled:
                saved=next((s for s in request.get('shots',[]) if s['id']==scene.get('production',{}).get('shot_id')),None)
                if not saved:continue
                if request['action']=='previews':
                    shot=next((s for s in (current.get('productionBoard') or {}).get('scenes',[]) if s['id']==saved['id']),None)
                    if shot and shot_hash(shot)==shot_hash(saved):
                        for key in ('preview_scene_id','preview_hash','approved_hash'):
                            if key in saved:shot[key]=saved[key]
                            else:shot.pop(key,None)
                elif request['action']=='characters':
                    character=next((c for c in (current.get('productionBoard') or {}).get('cast',[]) if c['id']==saved['id']),None)
                    if character:
                        for key in ('preview_scene_id','preview_hash'):
                            if key in saved:character[key]=saved[key]
                            else:character.pop(key,None)
            app.save_project(current)
        for sid in request.get('scene_ids',[]):
            if target and sid!=target:continue
            scene=next((s for s in project['scenes'] if s['id']==sid),None)
            if scene and scene.get('status') in ('queued','running'):app.cancel_scene_tree(sid)
        return {'ok':True}
    if action=='production-retry':
        sid=body.get('scene_id');scene=next((s for s in project['scenes'] if s['id']==sid and s.get('production')),None)
        if not scene or scene.get('status')!='error':raise ValueError('Choose a failed production job')
        if scene.get('video_model')==MOTION:app.enqueue_motion(sid,project['slug'])
        else:app.enqueue(sid,project)
        return {'ok':True}
    raise ValueError('Unknown production action')

def model_storyboard_chat(app,project,message,body):
    board=project.get('productionBoard')
    if body.get('workspace')!='storyboard' or not board:return None
    available=getattr(app,'magia_model_available',app.formatter_available)
    if not available():return None
    context=body.get('character_context') or {}
    # The active form is authoritative for identity. The model selects scenes
    # and proposes wording, never substitutes another existing Cast member.
    character_assignment=bool(context.get('name')) and not re.search(r'^(?:what|why|how|cancel|forget)\b',message,re.I)

    history=(body.get('messages') or [])[-10:]
    prompt=('You are Magia, the storyboard assistant. Interpret every user request using the conversation and active character context. '
            'Return JSON only: {"reply":"short relevant answer","action":"answer|add-character|assign-character|revise|add-scene|approve|unapprove|previews|suggest-characters",'
            '"scene_numbers":[1],"character_id":"board cast id when assigning","name":"","description":"","direction":"","fields":{},"prompt":""}. '
            'Scene numbers start at 1. Respect exclusions exactly. All scenes except first means numbers 2 through the last. '
            'When an active character is provided and the user supplies scene numbers, always choose add-character and those scene_numbers. Do not summarize existing scenes or suggest different characters. For adding a character, preserve the active name and description, select requested scenes, and supply direction explaining how to integrate that character into the story. '
            'Do not propose production or timeline placement for character assignments. For a question use answer. If necessary details are missing, ask one relevant question using answer. '
            'For revise, fields may include prompt,caption,seconds,preview_style. Do not invent character appearance details. '
            'Board: '+json.dumps(board,ensure_ascii=False)[:24000]+' Active character: '+json.dumps(context,ensure_ascii=False)+
            ' Conversation: '+json.dumps(history,ensure_ascii=False)[-9000:]+' User: '+message)
    command=[app.FORMATTER_BIN,'-m',app.FORMATTER_MODEL,'-p',prompt,'-n','1800','--temp','.1','--no-display-prompt','--log-disable','--single-turn','--simple-io']
    run=getattr(app,'run_magia_model',app.run_formatter_command)(command,timeout=90)
    result=None;decoder=json.JSONDecoder()
    for match in re.finditer(r'\{',run.stdout):
        try:value,_=decoder.raw_decode(run.stdout[match.start():])
        except ValueError:continue
        if isinstance(value,dict) and 'action' in value and '|' not in str(value['action']):result=value
    if run.returncode or result is None:
        return {'reply':'The local model could not interpret that request. Please retry with the character name and scene numbers.','mode':'model','suggestions':[]}
    reply=str(result.get('reply') or 'Review the proposed storyboard changes.')
    action=str(result.get('action','')).strip().lower().replace('_','-').replace(' ','-')
    if action in ('apply-character','apply-character-to-scenes','add-character-to-scenes'):action='add-character'
    if character_assignment and action in ('answer','suggest-characters','assign-character','revise'):action='add-character'
    if action=='answer':return {'reply':reply,'mode':'model','suggestions':[]}
    if action not in ('add-character','assign-character','revise','add-scene','approve','unapprove','previews','suggest-characters'):
        raise ValueError('The model requested an unsupported storyboard action')
    numbers=result.get('scene_numbers')
    if not isinstance(numbers,list) or any(isinstance(n,bool) or not isinstance(n,int) or not 1<=n<=len(board['scenes']) for n in numbers):
        raise ValueError('The model did not identify valid scene numbers')
    if action in ('add-character','assign-character','revise','approve','unapprove','previews') and not numbers:
        return {'reply':'Which scenes should I apply this to?','mode':'model','suggestions':[]}
    request={'action':action,'shot_ids':[board['scenes'][n-1]['id'] for n in dict.fromkeys(numbers)]}
    for key in ('name','description','direction','fields','prompt','character_id'):
        if key in result:request[key]=result[key]
    if action=='add-character':
        request['name']=context.get('name') or request.get('name','')
        request['description']=context.get('description') or request.get('description','')
        request['direction']='Integrate '+request['name']+' into exactly the selected scenes. Character details: '+request['description']+'. User request: '+message
    if action=='add-character':reply='Review '+request['name']+' in scenes '+', '.join(str(n) for n in numbers)+', including the proposed scene text below.'
    return {'reply':reply,'mode':'model','suggestions':[],**prepare(app,project,request)}

def chat(app,project,message,body):
    lower=message.casefold();board=project.get('productionBoard')
    if body.get('workspace')!='storyboard' and not re.search(r'storyboard.*(?:preview|image|produc)|generate.*storyboard',lower):return None
    if re.search(r'^(what|how|why|can you explain)\b',lower):return {'reply':'I can plan the scenes, suggest editable on-screen copy, and generate sketch or realistic image previews using an installed image model. Approve each scene, then produce video and an optional soundtrack. Generated takes stay in Media for review before placement.','mode':'guided','suggestions':[{'label':'Plan a social story','message':'Plan a 20-second social story with short captions and ambient music.'}]}
    if board and not re.search(r'new storyboard|new film',lower) and re.search(r'(?:final|finished|video|film).*?(?:realistic|sketch)|(?:realistic|sketch).*?(?:video|film)',lower):return {'reply':'This changes the final moving video style. Review the scenes again; the preview treatment is a separate choice.','mode':'guided','suggestions':[],**prepare(app,project,{'action':'configure','video_style':'sketch' if 'sketch' in lower else 'realistic'})}
    if board and re.search(r'(suggest|find|identify).*character',lower):
        import production_cast
        return {'reply':'Review the recurring character briefs, then generate and approve their references.','mode':'guided','suggestions':[],**production_cast.edit(app,project,{'action':'suggest-characters'})}
    if board and re.search(r'generate.*character',lower):return {'reply':'Review these character reference jobs before generation.','mode':'guided','suggestions':[],**prepare(app,project,{'action':'characters'})}
    if board and re.search(r'generate.*preview|preview.*image',lower):return {'reply':'Review the image generation jobs below.','mode':'guided','suggestions':[],**prepare(app,project,{'action':'previews'})}
    if board and re.search(r'produce|generate.*(?:approved|video|film)',lower):return {'reply':'Generate the approved scenes as candidate takes. Review and place them after generation.','mode':'guided','suggestions':[],**prepare(app,project,{'action':'produce','include_music':bool(re.search(r'with music|include.*music|soundtrack',lower))})}
    if board and re.search(r'caption|on.screen text',lower):
        import caption_copy
        style=caption_copy.appearance(app,message,captions.infer(message))
        match=re.search(r'scene\s*(\d+)',lower);shots=board['scenes']
        if match:
            index=int(match[1])-1
            if not 0<=index<len(shots):raise ValueError('That storyboard scene does not exist')
            shots=[shots[index]]
        candidate=copy.deepcopy(project);ids={s['id'] for s in shots}
        quoted=re.search(r'[\"“](.+?)[\"”]',message)
        copies=iter(caption_copy.suggest(app,[s['prompt'] for s in shots])) if not style and not quoted else iter([])
        for shot in candidate['productionBoard']['scenes']:
            if shot['id'] not in ids:continue
            if style:shot['caption_style']={**shot.get('caption_style',{}),**style}
            else:
                shot['caption']=quoted[1] if quoted else next(copies)
            shot['approved_hash']=None
        return {'reply':'Review this editable on-screen copy and its appearance on the storyboard.','mode':'guided','suggestions':[],**store(app,project,candidate,'Storyboard captions',[{'clip':s['name'],'changes':['Update editable caption'+(' appearance' if style else ' copy')]} for s in shots])}
    match=re.search(r'scene\s*(\d+)',lower)
    if board and match:
        index=int(match[1])-1
        if not 0<=index<len(board['scenes']):raise ValueError('That storyboard scene does not exist')
        shot=board['scenes'][index];fields={}
        if 'caption' in lower:
            quoted=re.search(r'["“](.+?)["”]',message)
            if quoted:fields['caption']=quoted[1]
        else:fields['prompt']=shot['prompt']+'\nRequested revision: '+message
        duration=re.search(r'(\d+(?:\.\d+)?)\s*seconds?',lower)
        if duration:fields['seconds']=float(duration[1])
        return {'reply':'Revise this scene and review its image again before generation.','mode':'guided','suggestions':[],**prepare(app,project,{'action':'revise','shot_ids':[shot['id']],'fields':fields})}
    if board and not re.search(r'new storyboard|new film|(?:plan|create|make).*?(?:storyboard|film|video|story)',lower):return {'reply':'Choose a scene to revise, generate its image preview, or approve the storyboard before production. You can also ask for short captions or a soundtrack.','mode':'guided','suggestions':[{'label':'Generate previews','message':'Generate storyboard image previews.'},{'label':'Suggest captions','message':'Suggest captions for this storyboard.'}]}
    return draft(app,project,message,body)


def cancel_scenes(app,slug,request_ids):
    """Cancel only pending candidates owned by undone production requests."""
    with app.job_lock:
        with app.lock:
            project=app.load_project_slug(slug);ids={s['id'] for s in project.get('scenes',[]) if s.get('production',{}).get('request_id') in request_ids and s.get('status') in ('queued','running')}
            app.queue[:]=[sid for sid in app.queue if sid not in ids];owned=app.active_job in ids
            project['scenes']=[s for s in project['scenes'] if s['id'] not in ids]
            project['media']=[m for m in project['media'] if m.get('scene_id') not in ids];project['order']=[sid for sid in project.get('order',[]) if sid not in ids]
            app.save_project(project)
        if owned:app.terminate_process_tree(app.scene_proc)


def recover_pending(app,project):
    for request in project.get('productionRequests',[]):
        if request.get('status')=='approved' and not request.get('scene_ids'):launch(app,project['slug'],{'request_id':request['id']})


def ripple(project,edge,seconds):
    for track in project['tracks']:
        for clip in track['clips']:
            if clip['start']>=edge-1e-7:clip['start']+=seconds
    for track in project.get('captionTracks',[]):
        for cue in track['cues']:
            if not cue.get('binding') and cue['start']>=edge-1e-7:cue['start']+=seconds;cue['end']+=seconds

def generate_take(app,project,body):
    clips=captions.lookup(project);pair=clips.get(body.get('clip_id'))
    if not pair or pair[0]['kind']!='video':raise ValueError('Choose a picture clip to revise')
    clip=pair[1];media=next(m for m in project['media'] if m['id']==clip['mediaId']);kind=body.get('kind','regenerate');directive=str(body.get('direction') or '').strip()
    if kind not in ('regenerate','extend') or not directive or len(directive)>4000:raise ValueError('Describe the requested scene change')
    seconds=float(body.get('seconds') or (3 if kind=='extend' else min(15,speed_map.duration(clip))))
    if not 1<=seconds<=15:raise ValueError('Use 1–15 seconds for each continuation or candidate take')
    candidate=copy.deepcopy(project);duration=speed_map.duration(clip);target=next(c for t in candidate['tracks'] for c in t['clips'] if c['id']==clip['id'])
    if kind=='extend' and not body.get('force_generation'):
        if media.get('kind')=='image':new_out=clip['out']+seconds;available=True
        else:
            extended={**clip,'out':float(media.get('duration') or clip['out'])};available=extended['out']>clip['out'] and speed_map.duration(extended)>=duration+seconds-1e-6
            new_out=speed_map.source_time(extended,duration+seconds) if available else clip['out']
        if available:
            ripple(candidate,clip['start']+duration,seconds);target['out']=new_out
            return store(app,project,candidate,'Extend existing footage',[{'clip':media['name'],'changes':['Use available '+('still-image duration' if media.get('kind')=='image' else 'source footage')+' for '+str(seconds)+' seconds','Ripple later clip starts and independent captions; audio already spanning the boundary keeps its timing']}])
    if media.get('kind')=='image' and kind=='extend':raise ValueError('Use a longer still duration, or request a generated video take')
    if not capabilities(app)['video_ready']:raise ValueError('Install the video generation model before generating a new take')
    import generation_context
    prior=generation_context.metadata(media,project);source_scene=next((s for s in project.get('scenes',[]) if s.get('id')==media.get('scene_id')),{})
    prompt=(str(prior.get('prompt') or media.get('name',''))+'\n'+('Continue the action from the provided final frame. ' if kind=='extend' else 'Create a revised version of this scene. Preserve the subject identity and apply this scene-specific change: ')+directive)[:6000]
    shot={'id':clip['id'],'name':media['name']+' · '+('Continuation' if kind=='extend' else 'New take'),'prompt':prompt,'seconds':seconds,'caption':'','character_ids':source_scene.get('character_ids',[]),'character_reference_ids':source_scene.get('character_reference_ids',{}),'reference_media_ids':source_scene.get('reference_media_ids',[])}
    request={'id':uuid.uuid4().hex[:16],'action':kind,'board_id':None,'shot_ids':[shot['id']],'shots':[shot],'target_clip':copy.deepcopy(clip),'target_clip_id':clip['id'],'direction':directive,'status':'approved','created':time.time(),'scene_ids':[],'include_music':False}
    candidate.setdefault('productionRequests',[]).append(request)
    return store(app,project,candidate,'Generate '+('continuation' if kind=='extend' else 'revised take'),[{'clip':media['name'],'changes':['Generate '+str(seconds)+' seconds as a candidate','Keep the current take playable','Review '+('ripple placement after generation; later starts move, existing spanning audio keeps its timing' if kind=='extend' else 'the new take before replacing this clip')]}],{'request_id':request['id']})

def use_take(app,project,body,request):
    scenes={s['id']:s for s in project['scenes']};jobs=[scenes.get(i) for i in request.get('scene_ids',[])]
    if request.get('status')=='used':raise ValueError('This take is already in use')
    if len(jobs)!=1 or not jobs[0] or jobs[0].get('status')!='ready':raise ValueError('Wait until this candidate take is ready')
    candidate=copy.deepcopy(project);pair=captions.lookup(candidate).get(request['target_clip_id'])
    if not pair:raise ValueError('The original clip was removed. The candidate remains in Media.')
    track,target=pair
    if target!=request['target_clip']:raise ValueError('This clip was edited during generation. Keep the candidate in Media or prepare a new placement.')
    job=jobs[0];media=next(m for m in candidate['media'] if m['id']==job['mediaId']);duration=min(float(media['duration']),request['shots'][0]['seconds']);old_duration=speed_map.duration(target)
    if request['action']=='extend':
        edge=target['start']+old_duration;ripple(candidate,edge,duration)
        continuation={**copy.deepcopy(target),'id':uuid.uuid4().hex[:12],'mediaId':media['id'],'start':edge,'in':0.,'out':duration,'speed':None,'subtitles':False,'transition':{'type':'dissolve','dur':min(.2,duration/4)},'sceneId':job['id']}
        for frames in [continuation.get('keyframes')]+[layer.get('keyframes') for layer in continuation.get('transformLayers',[])]:
            if frames and frames.get('points'):
                point=max(frames['points'],key=lambda p:p.get('at',0));frames['points']=[{**point,'at':0},{**point,'at':1}]
        track['clips'].append(continuation)
        changes=['Insert continuation at '+str(round(edge,2))+'s','Ripple later starts by '+str(round(duration,2))+'s; spanning audio keeps its timing']
    else:
        target.update(mediaId=media['id'],**{'in':0.,'out':min(duration,old_duration),'speed':None,'subtitles':False,'sceneId':job['id']})
        for track in candidate.get('captionTracks',[]):
            for cue in track['cues']:
                if cue.get('binding',{}).get('clip_id')==target['id']:
                    if cue.get('origin') in ('manual','editorial'):cue['binding'].update(media_id=media['id'],source_start=0.,source_end=min(duration,old_duration),word_ids=[])
                    else:cue['hidden']=True
        changes=['Switch to the reviewed candidate take','Keep later clips in place','Rebuild speech/lyric captions for the new audio; keep editable editorial text']
    for r in candidate['productionRequests']:
        if r['id']==request['id']:r['status']='used'
    return store(app,project,candidate,'Use candidate take',[{'clip':request['shots'][0]['name'],'changes':changes}])

def generation_chat(app,project,message,body):
    if body.get('workspace')=='storyboard':return None
    lower=message.casefold()
    if not re.search(r'regenerat|extend|longer|larger|generate more|make scene.*(?:night|snow|rain)',lower):return None
    if re.search(r'caption|subtitle|font',lower):return None
    if re.search(r'^(what|why|how)\b',lower):return None
    clips=captions.lookup(project);identifier=body.get('selected_clip_id')
    match=re.search(r'scene\s*(\d+)',lower)
    if match:
        base=next((t for t in project['tracks'] if t['id']=='V1' and t['kind']=='video'),next((t for t in project['tracks'] if t['kind']=='video'),None));ordered=sorted(base.get('clips',[]),key=lambda c:c['start']) if base else [];i=int(match[1])-1
        if not 0<=i<len(ordered):raise ValueError('That timeline scene does not exist')
        identifier=ordered[i]['id']
    if identifier not in clips:return {'reply':'Select the picture clip you want to revise or extend.','suggestions':[],'mode':'guided'}
    if 'larger' in lower:return {'reply':'Do you mean a closer framing, a longer duration, or newly generated action?','mode':'guided','suggestions':[{'label':'Zoom in','message':'Set zoom to 1.15.'},{'label':'Hold longer','message':'Extend this clip by 3 seconds using available footage.'},{'label':'Generate more action','message':'Generate more action by extending this clip 3 seconds.'}]}
    extra=re.search(r'(\d+(?:\.\d+)?)\s*seconds?',lower);kind='extend' if re.search(r'extend|longer|more action',lower) else 'regenerate'
    request={'clip_id':identifier,'kind':kind,'direction':message,'seconds':float(extra[1]) if extra else None,'force_generation':bool(re.search(r'generat',lower))}
    return {'reply':'Review this '+('extension' if kind=='extend' else 'generation')+' plan before applying.','mode':'guided','suggestions':[],**generate_take(app,project,request)}


def normalise_generated_image(app,scene,path):
    """Deliver the requested canvas even when a native model uses nearby sizes."""
    target=scene.get('image_canvas')
    if not target:return
    info=app.nle.probe(path);width,height=int(target['width']),int(target['height'])
    if (info.get('w'),info.get('h'))==(width,height):return
    output=path.with_name(path.stem+'-canvas.png')
    result=app.nle.run(['ffmpeg','-nostdin','-y','-v','error','-i',str(path),'-vf','scale='+str(width)+':'+str(height)+':force_original_aspect_ratio=increase,crop='+str(width)+':'+str(height),'-frames:v','1',str(output)])
    if result.returncode:raise ValueError('Could not fit the preview to its canvas: '+result.stderr[-500:])
    output.replace(path)

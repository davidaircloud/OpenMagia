"""Reviewed standalone generation for MCP, using the existing serial worker queue."""
import copy,time,uuid
import editor_service

SPEECH={'speech_model','voice','voice_description','voice_media_id','reference_text','delivery','voice_permission','guidance'}
AVATAR={'image_media_id','audio_media_id','resolution','likeness_permission'}
PARAMS=SPEECH|AVATAR|{'width','height','frames','steps','layers','reuse','seed','quality','audio_mode','image_model','lyrics','instrumental','duration_seconds','bpm','keyscale','timesignature','score','hissyfilter'}
SONG={'lyrics','instrumental','duration_seconds','bpm','keyscale','timesignature','score','hissyfilter'}
ACE_ONLY={'bpm','keyscale','timesignature','score','hissyfilter'}
def propose(app,project,body):
    import production_service as production
    if body.get('revision')!=editor_service.revision(project):raise ValueError('The project changed. Inspect it before generating.')
    kind=body.get('kind');prompt=str(body.get('prompt') or '').strip()
    if kind not in ('image','video','music','speech','avatar'):raise ValueError('Choose image, video, music, speech or avatar generation')
    if not prompt and kind=='speech':return {'reply':'Ask for the exact words to speak and the voice: a Media recording the user may use, or a description of a new voice.','needs_details':['prompt']}
    if not prompt and kind!='avatar':return {'reply':'Describe the subject or music direction before generation. Include length, format and visual style when relevant.','needs_details':['prompt']}
    if len(prompt)>6000:raise ValueError('Use a prompt of at most 6,000 characters')
    params=body.get('params') or {}
    if not isinstance(params,dict) or set(params)-PARAMS:raise ValueError('Unsupported generation property')
    if kind!='image' and 'image_model' in params:raise ValueError('An image model applies only to image generation')
    if kind!='music' and set(params)&SONG:raise ValueError('Song properties apply to music generation')
    if kind=='music' and set(params)-SONG-{'seed'}:raise ValueError('Choose music properties for a song')
    if kind!='speech' and set(params)&SPEECH:raise ValueError('Voice properties apply to speech generation')
    if kind=='speech':return _speech(app,production,project,body,prompt,params)
    if kind!='avatar' and set(params)&AVATAR:raise ValueError('Portrait and speech properties apply to avatar generation')
    if kind=='avatar':return _avatar(app,production,project,body,prompt,params)
    for key,low,high in [('width',256,4096),('height',256,4096),('frames',8,360),('steps',2,60),('layers',1,50),('reuse',1,4),('seed',0,2**32-1),('duration_seconds',1,600)]:
        if key in params and (isinstance(params[key],bool) or not isinstance(params[key],(int,float)) or (key!='duration_seconds' and not isinstance(params[key],int)) or not low<=params[key]<=high):raise ValueError('Invalid generation '+key)
    if 'lyrics' in params and (not isinstance(params['lyrics'],str) or len(params['lyrics'])>12000):raise ValueError('Use lyrics of at most 12,000 characters')
    if 'instrumental' in params and not isinstance(params['instrumental'],bool):raise ValueError('Instrumental must be true or false')
    if 'score' in params and (not isinstance(params['score'],str) or len(params['score'])>20000):raise ValueError('Use an ABC score of at most 20,000 characters')
    if params.get('quality','balanced') not in ('balanced','high','reference'):raise ValueError('Unknown generation quality')
    if params.get('audio_mode','effects') not in ('effects','full','dialogue','silent'):raise ValueError('Unknown generated audio mode')
    refs=body.get('reference_media_ids') or []
    if not isinstance(refs,list) or len(refs)>9 or not all(isinstance(i,str) for i in refs) or set(refs)-{m['id'] for m in project['media']}:raise ValueError('Choose existing project references')
    for identifier in refs:
        media=next(m for m in project['media'] if m['id']==identifier)
        if media.get('status','ready')!='ready' or media.get('kind') not in (('image',) if kind=='image' else ('image','audio')):raise ValueError('Use ready image references for images, or ready image/audio references for videos. Extract a video frame first when needed.')
    if kind=='music' and refs:raise ValueError('This song model does not accept visual references')
    caps=production.capabilities(app);model=params.get('image_model') or caps['image_model']
    if kind=='image' and not any(m['id']==model and m['ready'] for m in caps['images']):raise ValueError('Choose an installed, ready image model')
    if kind=='video' and not caps['video_ready']:raise ValueError('Install the video generation model first')
    if kind=='music' and not caps['music_ready']:raise ValueError('Install or connect a music model first')
    if kind=='music':
        ace='ACE' in str(app.yue_music_state().get('model') or '')
        if set(params)&ACE_ONLY and not ace:raise ValueError('Tempo, key, time signature, score and Hissyfilter need ACE Music as the active music model')
        params=dict(params)
        if 'score' in params:params['abc']=params.pop('score')
        if ace:
            import ace_music
            ace_music.check(params)
    if kind=='video':
        width=params.get('width',project['canvas']['width']);height=params.get('height',project['canvas']['height']);w,h=min(((576,1024),(1024,576),(512,512),(896,512),(512,896),(1024,768),(768,1024)),key=lambda size:abs(size[0]/size[1]-width/height));params={**params,'width':w,'height':h}
    elif kind=='image' and 'width' not in params and 'height' not in params:
        params={**params,'width':project['canvas']['width'],'height':project['canvas']['height']}
    image_canvas={'width':params.get('width',project['canvas']['width']),'height':params.get('height',project['canvas']['height'])} if kind=='image' else None
    if kind=='image' and model not in getattr(app,'IMAGE_MODULES',{}):
        desired=image_canvas['width']/image_canvas['height'];width,height=min(((576,1024),(1024,576),(512,512),(896,512),(512,896),(1024,768),(768,1024)),key=lambda size:abs(size[0]/size[1]-desired));params={**params,'width':width,'height':height}
    params=app.clamp_generation_params({**(app.default_params(project['canvas']) if kind!='music' else {}),**params,**({'image_model':model} if kind=='image' else {})},kind)
    return _store(app,production,project,body,kind,prompt,params,params.get('duration_seconds',30) if kind=='music' else params.get('frames',120)/24,refs,image_canvas,model)


def _store(app,production,project,body,kind,prompt,params,seconds,refs=(),image_canvas=None,model=None,notes=()):
    refs=list(refs)
    shot={'id':uuid.uuid4().hex[:12],'name':str(body.get('name') or prompt[:60]),'prompt':prompt,'seconds':seconds,'reference_media_ids':refs}
    request={'id':uuid.uuid4().hex[:16],'action':'media','kind':kind,'board_id':None,'shot_ids':[shot['id']],'shots':[shot],'params':params,'image_canvas':image_canvas,'image_model':model,'status':'approved','created':time.time(),'scene_ids':[],'include_music':False}
    candidate=copy.deepcopy(project);candidate.setdefault('productionRequests',[]).append(request)
    summary=[{'clip':shot['name'],'changes':['Generate '+kind+' into Media; current timeline stays in place','Effective properties: '+str(params),*notes,'Review and place the result after generation']}]
    return production.store(app,project,candidate,'Generate '+kind,summary,{'request_id':request['id']})


def _speech(app,production,project,body,prompt,params):
    """Same validation as the Speech composer; the script is spoken exactly as written."""
    import speech_models
    if set(params)-SPEECH-{'steps','seed'}:raise ValueError('Choose voice properties for speech')
    if body.get('reference_media_ids'):raise ValueError('Set voice_media_id to the recording to clone')
    if params.get('speech_model',speech_models.DEFAULT) not in speech_models.MODELS:raise ValueError('Choose voxcpm2 or qwen3-tts')
    if params.get('voice','recording') not in ('recording','description'):raise ValueError('Voice must be recording or description')
    params=app.clamp_generation_params(params,'speech')
    name=speech_models.MODELS[params['speech_model']]['name']
    if not speech_models.state(params['speech_model'])['ready']:raise ValueError('Install '+name+' in Settings, Models first')
    speech_models.validate(prompt,params,project['media'])
    notes=[name+' follows the tone of the recording, so the delivery direction is not used'] if 'delivery' in speech_models.unused_settings(params) else []
    return _store(app,production,project,body,'speech',prompt,params,max(3,len(prompt)/14),notes=notes)


def _avatar(app,production,project,body,prompt,params):
    """One portrait speaks one voice track. The audio is used exactly as it is."""
    import avatar_models
    if set(params)-AVATAR-{'seed'}:raise ValueError('Choose avatar properties: portrait, speech, resolution and seed')
    if body.get('reference_media_ids'):raise ValueError('Set image_media_id to the portrait and audio_media_id to the speech')
    if params.get('resolution','480p') not in ('480p','720p'):raise ValueError('Avatar resolution must be 480p or 720p')
    params=app.clamp_generation_params(params,'avatar')
    if not avatar_models.state()['ready']:raise ValueError('Install '+avatar_models.NAME+' in Settings, Models first')
    _,voice=avatar_models.validate(params,project['media']);seconds=float(voice['duration'])
    notes=['Generated in '+str(avatar_models.segments(seconds))+' parts of about 3 seconds; each can take several minutes',"The video carries its speech: mute it if the same speech is already on the timeline"]
    return _store(app,production,project,{**body,'name':body.get('name') or 'Avatar'},'avatar',prompt or avatar_models.DEFAULT_PROMPT,params,seconds,notes=notes)


def propose_song_edit(app,project,body):
    """A new version of a song in Media. The original stays, and nothing is placed on the timeline."""
    import production_service as production
    if body.get('revision')!=editor_service.revision(project):raise ValueError('The project changed. Inspect it before editing the song.')
    edit={key:body[key] for key in ('action','media_id','from','to','length','strength','lyrics','description') if key in body}
    values={'song_edit':edit,'seed':body.get('seed',uuid.uuid4().int%2**31)}
    if isinstance(values['seed'],bool) or not isinstance(values['seed'],int) or not 0<=values['seed']<2**31:raise ValueError('Invalid song edit seed')
    if 'hissyfilter' in body:values['hissyfilter']=body['hissyfilter']
    params,prompt,name=app.prepare_song_edit(project,values,'',str(body.get('name') or '')[:80])
    edit=params['song_edit'];source=next(m for m in project['media'] if m['id']==edit['media_id'])
    shot={'id':uuid.uuid4().hex[:12],'name':name,'prompt':prompt,'seconds':source.get('duration') or 30,'reference_media_ids':[]}
    request={'id':uuid.uuid4().hex[:16],'action':'media','kind':'music','board_id':None,'shot_ids':[shot['id']],'shots':[shot],'params':params,'image_canvas':None,'image_model':None,'status':'approved','created':time.time(),'scene_ids':[],'include_music':False}
    candidate=copy.deepcopy(project);candidate.setdefault('productionRequests',[]).append(request)
    times=', '.join(key+' '+format(edit[key],'g')+(' s' if key!='strength' else '') for key in ('from','to','length','strength') if key in edit)
    summary=[{'clip':source.get('name') or 'Song','changes':[name+(' ('+times+')' if times else ''),'The new version goes to Media; the original song and the timeline stay as they are']}]
    return production.store(app,project,candidate,'Edit song',summary,{'request_id':request['id']})

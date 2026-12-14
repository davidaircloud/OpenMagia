"""Caption UI, Magia and MCP share these revision-checked operations."""
import copy
import captions
import editor_service
import local_fonts


def propose(app,body):
    import magia_chat
    with app.lock:
        project=app.load_project()
        if body.get('project')!=project['slug']:raise ValueError('The active project changed')
        if body.get('revision') and body['revision']!=editor_service.revision(project):raise ValueError('The edit changed. Refresh the caption proposal.')
        candidate=captions.edit(project,body)
        label={'create':'Create editable captions','add':'Add on-screen text','style':'Caption appearance','update':'Edit caption','delete':'Remove captions','visibility':'Caption visibility','detach':'Detach captions'}[body['action']]
        summary=[{'clip':'Captions','changes':[label]+[key.replace('_',' ')+': '+str(value) for key,value in (body.get('style') or body.get('fields') or {}).items()]}]
        if body.get('mode')=='editorial' and isinstance(body.get('text'),dict):
            clips=captions.lookup(project)
            media={m['id']:m for m in project['media']}
            label='Add on-screen text'
            summary=[{'clip':media[clips[identifier][1]['mediaId']]['name'],'changes':['On-screen text: “'+text+'”']} for identifier,text in body['text'].items()]
        if body.get('append'):label='Add text layer'
        public=magia_chat.store_candidate(project,candidate,summary,label,body.get('direction',''),scope='timeline',clip_ids=body.get('clip_ids') or [])
        return {'proposal':public}


def handle(app,action,body):
    if action=='fonts':
        if body.get('refresh'):local_fonts.catalog.cache_clear()
        return local_fonts.catalog()
    if action=='caption-propose':return propose(app,body)
    if action=='caption-edit':
        # Direct manipulation in the Inspector is already the user's edit command.
        result=propose(app,body)
        import magia_chat
        return magia_chat.handle(app,'chat-apply',{'project':body['project'],'id':result['proposal']['id']})
    with app.lock:
        project=copy.deepcopy(app.load_project())
        if body.get('project')!=project['slug']:raise ValueError('The active project changed')
    cues=captions.timeline(project)
    if action=='captions':return {'tracks':project.get('captionTracks',[]),'cues':cues,'revision':editor_service.revision(project),'defaults':captions.DEFAULT_STYLE,'renderer':'macOS CoreText' if __import__('sys').platform=='darwin' else 'unavailable'}
    if action=='caption-frame':
        time=float(body.get('time',0))
        # A free caption's picture does not depend on when it shows, so render it
        # even while the timeline is being dragged ahead of the saved timing.
        for cue in cues:
            if cue['id']==body.get('cue_id') and not cue.get('owner_clip_id'):time=cue['start']
        active=captions.frame_items(project,[cue for cue in cues if not body.get('cue_id') or cue['id']==body['cue_id']],time)
        if len(active)>32:raise ValueError('Too many simultaneous captions')
        result=local_fonts.plate(app.proj_dir(project['slug']),project['canvas'],active)
        return {k:v for k,v in result.items() if k!='path'}
    raise ValueError('Unknown caption operation')


def chat(app,project,message,body):
    """Caption intent entry point. Questions are answered without edits."""
    import re
    lower=message.casefold()
    if not re.search(r'caption|subtitle|on.screen text|\bfont\b',lower) and not body.get('selected_caption_id'):return None
    if re.search(r'^(what|why|how|does|can you explain)\b',lower):
        return {'reply':'Captions can use dialogue, aligned song lyrics, or your own on-screen copy. Edit the text, installed font, bold/italic, position, background, stroke, shadow and glow in the Captions Inspector. Choose one cue, selected clips, or the whole edit. SRT/VTT export preserves text and timing; styled captions are rendered into the video.','suggestions':[{'label':'Create editable captions','message':'Add editable captions to this video.'},{'label':'Suggest social captions','message':'Suggest captions for this video.'}],'mode':'guided'}
    selected=body.get('selected_clip_id');scope=body.get('scope','timeline');clips=captions.lookup(project)
    if re.search(r'all (?:of )?(?:the )?(?:videos|clips|scenes|captions|subtitles)|(?:whole|entire) (?:edit|video|timeline)',lower):scope='timeline'
    selected_caption=body.get('selected_caption_id') if scope=='selected' else None
    targets=[selected] if scope=='selected' and selected in clips else [c['id'] for t,c in clips.values() if not t.get('muted') and not c.get('muted')]
    import caption_copy
    editorial=bool(re.search(r'suggest|social|on.screen text|tell (?:the |a )?story|narrative',lower))
    style=captions.infer(message)
    if not editorial:style=caption_copy.appearance(app,message,style)
    if re.search(r'font|\buse\b',lower):
        for face in sorted(local_fonts.catalog()['faces'],key=lambda f:len(f['family']),reverse=True):
            if face['family'].casefold() in lower or face['id'].casefold() in lower:
                style['font']=face['id'];break
    pixels=re.search(r'(?:font )?size\s*(?:to|at)?\s*(\d+)\s*(?:px|pixels)',lower)
    if pixels:style['size']=float(pixels[1])*100/project['canvas']['height']
    cue_scope={'cue_ids':[selected_caption]} if selected_caption else {'clip_ids':targets} if scope=='selected' else {'all':True}
    if re.search(r'all (?:the )?captions|whole edit|entire edit',lower):cue_scope={'all':True}
    if style:
        request={'project':project['slug'],'revision':editor_service.revision(project),'action':'style','scope':cue_scope,'style':style,'direction':message}
        try:return {'reply':'Here are the caption appearance changes.','suggestions':[],'mode':'guided',**propose(app,request)}
        except ValueError as e:
            if 'No editable captions' not in str(e):raise
    # “Suggest” drafts editorial copy; it is never labeled as spoken dialogue.
    if editorial:
        picture=[c for t,c in clips.values() if c['id'] in targets and t['kind']=='video']
        if not picture:return {'reply':'Select a picture clip to draft its on-screen caption.','suggestions':[],'mode':'guided'}
        media={m['id']:m for m in project['media']}
        picture.sort(key=lambda clip:clip['start'])
        briefs=[]
        for clip in picture:
            source=media[clip['mediaId']]
            briefs.append(str((source.get('generation') or {}).get('prompt') or source.get('name','')))
        text_by_clip=dict(zip((clip['id'] for clip in picture),caption_copy.suggest(app,briefs)))
        request={'project':project['slug'],'revision':editor_service.revision(project),'action':'create','clip_ids':list(text_by_clip),'mode':'editorial','text':text_by_clip,'direction':message}
        return {'reply':f'Review the editable on-screen captions for {len(picture)} picture clips.','mode':'guided','suggestions':[{'label':'Use dialogue instead','message':'Add editable dialogue captions.'}],**propose(app,request)}
    if re.search(r'add|create|editable|generate|apply',lower):
        media={m['id']:m for m in project['media']}
        eligible=[identifier for identifier in targets if media[clips[identifier][1]['mediaId']].get('transcript',{}).get('words')]
        if not eligible:return {'reply':'Generate or align word timestamps for the source first. In the Clip panel, choose Generate word subtitles, or use the song’s saved lyrics. Then create editable captions here.','suggestions':[{'label':'Generate word timestamps','message':'Generate word subtitles.'},{'label':'Use saved lyrics','message':'Use the saved song lyrics as captions.'}],'mode':'guided'}
        request={'project':project['slug'],'revision':editor_service.revision(project),'action':'create','clip_ids':eligible,'display':'word' if re.search(r'word[ -]by[ -]word|one word',lower) else 'phrase','direction':message}
        return {'reply':'Create editable caption cues from the source word timings.','mode':'guided','suggestions':[{'label':'Readable background','message':'Give the captions a black background and make the font bold.'}],**propose(app,request)}
    return None


def preflight(project,message,body):
    """Resolve missing picture/speech prerequisites before proposing any job."""
    import re
    if body.get('workspace')=='storyboard' or not re.search(r'caption|subtitle|lyrics',message,re.I):return None
    if re.search(r'(?:audio only|audio-only)',message,re.I):return None
    media={m['id']:m for m in project.get('media',[])}
    pictures=[c for t in project.get('tracks',[]) if t.get('kind')=='video' and not t.get('muted') for c in t.get('clips',[]) if not c.get('muted') and media.get(c['mediaId'],{}).get('kind') in ('video','image') and media.get(c['mediaId'],{}).get('status','ready')=='ready']
    if pictures:return None
    audio=[c for t in project.get('tracks',[]) if t.get('kind')=='audio' and not t.get('muted') for c in t.get('clips',[]) if not c.get('muted')]
    library=any(m.get('kind') in ('video','image') and m.get('status','ready')=='ready' for m in media.values())
    if not audio:return {'reply':'There is no picture on the timeline to display captions over. '+('Add an existing image or video from Media first.' if library else 'Add an image or video, or plan a new video in Storyboard.'),'mode':'guided','suggestions':[{'label':'Plan a video','message':'Help me plan a video.','workspace':'storyboard'}]}
    sources=[media.get(c['mediaId'],{}) for c in audio]
    instrumental=all((m.get('generation',{}).get('params') or {}).get('instrumental') is True for m in sources)
    reply='This edit has audio, but no image or video to display captions over. '
    reply+=('The saved generation settings mark this music as instrumental, so there are no sung lyrics to caption. ' if instrumental else 'We can prepare lyric or dialogue timing separately, but visible captions need a picture. ')
    reply+=('Add an existing image or video from Media, or plan visuals for this music.' if library else 'Would you like to plan visuals for this music, or use an image as the background?')
    return {'reply':reply,'mode':'guided','suggestions':[{'label':'Plan visuals for this music','message':'Create a new storyboard for a 30-second video for my existing music. Keep the current song.','workspace':'storyboard'},{'label':'What can I do with audio?','message':'What audio editing tools can you use?'}]}

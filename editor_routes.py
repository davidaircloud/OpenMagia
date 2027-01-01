"""HTTP adapter for editor tools; imported lazily by the app server."""
import copy
import hashlib
import json
from pathlib import Path
import sys
import urllib.parse
import editor_jobs
import editor_service
import nle
from color_luts import parse_cube


# Proposals these tools prepare can be prepared again against a newer revision:
# Magia uses that to apply a sibling suggestion after another one changed the
# project, and refresh_magia_suggestion exposes it to agents.
REPLAYABLE=('production-propose','motion-propose','caption-propose','inspector-propose','generation-propose','song-edit-propose','place-media-propose','close-gaps','lesson-propose','explainer-propose','explainer-next')


def handle(handler, app, action, body):
    host=handler.headers.get('Host','').split(':')[0]
    origin=handler.headers.get('Origin')
    if host not in ('127.0.0.1','localhost','[::1]') or (origin and urllib.parse.urlparse(origin).netloc != handler.headers.get('Host')):
        raise ValueError('Editor tools accept only same-origin local requests')
    result=_handle(handler,app,action,body)
    if action in REPLAYABLE and isinstance(result,dict) and isinstance(result.get('proposal'),dict):
        import magia_chat
        magia_chat.remember_replay(result['proposal'].get('id'),action,body)
    return result


def _handle(handler, app, action, body):
    if action in ('project-list','export-list','project-create','project-open'):
        import project_tools
        return project_tools.handle(app,action,body)
    if action=='media-import':
        import project_tools
        return project_tools.import_media(app,body)
    if action=='place-media-propose':
        import timeline_arrange
        with app.lock:
            project=app.load_project()
            if body.get('project')!=project['slug']:raise ValueError('The active project changed')
            return timeline_arrange.place_media(app,project,body)
    if action=='skills':
        import explainer
        return explainer.skills(app,body)
    if action in ('explainer-propose','explainer-next'):
        import explainer
        with app.lock:
            project=app.load_project()
            if body.get('project')!=project['slug']:raise ValueError('The active project changed')
            return (explainer.propose if action=='explainer-propose' else explainer.next_step)(app,project,body)
    if action=='lesson-propose':
        import lesson_layout
        with app.lock:
            project=app.load_project()
            if body.get('project')!=project['slug']:raise ValueError('The active project changed')
            return lesson_layout.propose(app,project,body)
    if action in ('generation-propose','song-edit-propose'):
        import generation_tools
        with app.lock:
            project=app.load_project()
            if body.get('project')!=project['slug']:raise ValueError('The active project changed')
            return (generation_tools.propose_song_edit if action=='song-edit-propose' else generation_tools.propose)(app,project,body)
    if action in ('motion-templates','motion-propose'):
        import motion_tools
        if action=='motion-templates':return motion_tools.catalog(app)
        with app.lock:
            project=app.load_project()
            if body.get('project')!=project['slug']:raise ValueError('The active project changed')
            return motion_tools.propose(app,project,body)
    if action=='close-gaps':
        import timeline_arrange
        with app.lock:
            project=app.load_project()
            if body.get('project')!=project['slug']:raise ValueError('The active project changed')
            return timeline_arrange.propose(app,project,body)
    if action.startswith('production-'):
        import production_service
        return production_service.handle(app,action,body)
    if action in ('fonts','captions','caption-propose','caption-edit','caption-frame'):
        import caption_routes
        return caption_routes.handle(app,action,body)
    if action in ('inspector-tools','inspect-clip','inspector-propose'):
        import inspector_tools
        if action=='inspector-tools':return inspector_tools.catalog()
        if action=='inspector-propose':return inspector_tools.propose(app,body)
        with app.lock:
            project=app.load_project()
            if body.get('project')!=project['slug']:raise ValueError('The active project changed')
            return inspector_tools.inspect(project,body.get('clip_id'))
    if action in ('connection-settings','connection-save','connection-test','mcp-test','mcp-setup','guide'):
        import magia_connection, agent_connections
        if action=='guide':return {'instructions':agent_connections.AGENT_GUIDE,'operations':['update','add','delete','move','project','media_update'],'fields':sorted(editor_service.EDIT_FIELDS),'project_fields':sorted(editor_service.PROJECT_FIELDS),'canvas_contract':{'width':'integer 64..7680 pixels','height':'integer 64..7680 pixels','portrait_example':{'op':'project','fields':{'canvas':{'width':720,'height':1280}}}},'time_units':'seconds; source time for in/out and words, timeline time for start/fades','workflow':['inspect_project','propose_edit','user confirmation','apply_edit']}
        if action=='mcp-test':return agent_connections.self_test(app)
        if action=='mcp-setup':return agent_connections.setup(app)
        if action=='connection-save':return magia_connection.save(body)
        if action=='connection-test':
            config=magia_connection.validate(body)
            if config['mode']=='endpoint':
                magia_connection.complete(config,'Reply with OK.',max_tokens=32,timeout=30)
                return {'ok':True,'message':'Model connection works.'}
            if not app.formatter_available():raise ValueError('Select an existing model in Settings → Models first')
            try:run=app.run_formatter_command([app.FORMATTER_BIN,'-m',app.FORMATTER_MODEL,'-p','Reply with OK.','-n','16','--no-display-prompt','--log-disable','--single-turn','--simple-io'],timeout=30)
            except __import__('subprocess').TimeoutExpired:raise ValueError('The selected model did not respond in time') from None
            if run.returncode or not run.stdout.strip():raise ValueError('The existing model did not respond')
            return {'ok':True,'message':'Model connection works.'}
        return {'model':magia_connection.public(),'mcp':agent_connections.setup(app)}
    if action in ('chat','chat-edits','chat-apply','chat-reset','chat-refresh','chat-dismiss','chat-pending'):
        import magia_chat
        return magia_chat.handle(app,action,body)
    if action=='job':
        job=editor_jobs.jobs.get(body.get('id'))
        if not job:raise ValueError('Unknown analysis job')
        if body.get('cancel') and job['status'] in ('queued','running'):job['status']='cancelled'
        return dict(job)
    if action=='waveform':
        import timeline_previews
        with app.lock:
            project=app.load_project()
            if body.get('project')!=project['slug']:raise ValueError('The active project changed')
            media=next((m for m in project['media'] if m['id']==body.get('media_id') and m.get('hasAudio')),None)
            if not media:raise ValueError('This clip has no audio stream')
            source=app.abs_media(project,media).resolve()
            if app.proj_dir(project['slug']).resolve() not in source.parents:raise ValueError('Media must belong to this project')
        return timeline_previews.audio_waveform(source)
    if action=='speech-status':return {'installed':editor_jobs.speech_ready(app.ROOT),'model':'Whisper base','model_download':'Downloaded on first transcription'}
    if action=='install-speech':return editor_jobs.submit('Install local speech',lambda job:editor_jobs.install_speech(app.ROOT,job))
    with app.lock:
        project=app.load_project()
        root=app.proj_dir(project['slug'])
        if body.get('project') and body['project']!=project['slug']:raise ValueError('The active project changed')
        if action=='detach-audio':
            import speed_map
            import uuid
            clip_id=body.get('clip_id')
            clip=next((c for track in project['tracks'] if track['kind']=='video' for c in track['clips'] if c['id']==clip_id),None)
            if not clip or not any(m['id']==clip['mediaId'] and m.get('hasAudio') for m in project['media']):
                raise ValueError('Choose a video clip with audio')
            before=copy.deepcopy(project)
            tracks=[track for track in project['tracks'] if track['kind']=='audio']
            if body.get('detach'):
                if clip.get('detached'):return {'ok':True}
                start=clip['start'];end=start+speed_map.duration(clip)
                lane=next((track for track in tracks if not track.get('muted') and all(
                    other['start']>=end or other['start']+speed_map.duration(other)<=start for other in track['clips'])),None)
                if lane is None:
                    lane={'id':'A-'+uuid.uuid4().hex[:10],'kind':'audio','name':'Detached audio','clips':[]}
                    project['tracks'].append(lane)
                audio={key:copy.deepcopy(clip[key]) for key in ('mediaId','start','in','out','speed','volume','audioFade','audioProcessing','muted') if key in clip}
                audio['id']=uuid.uuid4().hex[:12]
                lane['clips'].append(audio)
                clip.update(detached=True,audioClipId=audio['id'])
            else:
                for lane in tracks:
                    lane['clips']=[c for c in lane['clips'] if c['id']!=clip.get('audioClipId')]
                clip.update(detached=False,audioClipId=None)
            app.push_timeline_undo(before)
            app.save_project(project)
            return {'ok':True}
        if action=='inspect':
            return {'project':project['slug'],'canvas':copy.deepcopy(project.get('canvas') or {}),'revision':editor_service.revision(project),'tracks':project.get('tracks',[]),'media':project.get('media',[]),'speech_installed':editor_jobs.speech_ready(app.ROOT)}
        if action=='search':return {'results':editor_service.search(project,body.get('query',''))}
        if action=='subtitles':
            format=body.get('format','srt')
            if format not in ('srt','vtt'):raise ValueError('Choose SRT or VTT')
            return {'text':editor_service.subtitle_text(project,format)}
        if action in ('propose','apply'):
            request_id=str(body.get('request_id',''))
            receipts=project.get('editor_receipts',{})
            digest=hashlib.sha256(json.dumps({k:body.get(k) for k in ('revision','operations','project')},sort_keys=True).encode()).hexdigest()
            if action=='apply' and request_id in receipts:
                if receipts[request_id]['digest']!=digest:raise ValueError('Request ID already used for a different edit')
                return receipts[request_id]['result']
            candidate=editor_service.propose(project,body)
            if action=='propose':return {'revision':body['revision'],'operations':body['operations'],'tracks':candidate['tracks']}
            if not request_id or len(request_id)>128:raise ValueError('An edit request ID is required')
            app.push_timeline_undo(project)
            result={'ok':True,'request_id':request_id}
            receipts=copy.deepcopy(receipts);receipts[request_id]={'digest':digest,'result':result}
            candidate['editor_receipts']=dict(list(receipts.items())[-100:])
            app.save_project(candidate)
            return result
        if action in ('burn-in','words') and body.get('revision') and body['revision']!=editor_service.revision(project):raise ValueError('The project changed; inspect it again')
        if action=='burn-in':
            app.push_timeline_undo(project)
            project['subtitle_burn_in']=bool(body.get('enabled'));app.save_project(project)
            return {'ok':True}
        media=next((m for m in project.get('media',[]) if m['id']==body.get('media_id')),None)
        if action=='lut':
            text=str(body.get('text',''));parse_cube(text)
            name=hashlib.sha256(text.encode()).hexdigest()+'.cube'
            folder=root/'media'/'luts';folder.mkdir(parents=True,exist_ok=True)
            (folder/name).write_text(text,encoding='utf-8')
            return {'path':'media/luts/'+name,'name':str(body.get('name','Look'))[:120]}
        if not media:raise ValueError('Select a source media item')
        source=app.abs_media(project,media).resolve()
        if root.resolve() not in source.parents:raise ValueError('Media must belong to this project')
        if action=='probe':
            metadata=nle.probe(source);media.update({k:v for k,v in metadata.items() if k not in ('duration','w','h','hasAudio')});app.save_project(project)
            return metadata
        if action=='words':
            words=editor_service.validate_words(body.get('words'),float(media.get('duration',0)))
            media['transcript']={**media.get('transcript',{}),'words':words,'review_required':False,'user_edited_at':__import__('time').time_ns()};app.save_project(project)
            return {'ok':True}
        if action not in ('transcribe','align-lyrics','index-screen','color-preview'):raise ValueError('Unknown editor tool')
        slug=project['slug'];identifier=media['id'];fingerprint=editor_jobs.fingerprint(source)
        if action=='color-preview':
            clip=next((c for t in project['tracks'] for c in t['clips'] if c['id']==body.get('clip_id')),None)
            if not clip or clip['mediaId']!=identifier:raise ValueError('Unknown clip')
            color=copy.deepcopy(clip.get('color') or {})
            editor_service.validate_clip(clip,media)
            for key in ('lut','input_lut'):
                if color.get(key):color[key]=str((root/color[key]).resolve())
            profile={**clip,'color':color,'_transfer':nle.probe(source).get('color_transfer')}
            key=hashlib.sha256((fingerprint+json.dumps(color,sort_keys=True)+str(profile['_transfer'])).encode()).hexdigest()
            extension='.png' if media.get('kind')=='image' else '.mp4'
            target=root/'media'/'previews'/(key+extension);target.parent.mkdir(parents=True,exist_ok=True)
            def preview(job):
                if not target.exists():
                    temporary=target.with_name(target.stem+'-'+job['id']+extension)
                    try:
                        filters=nle._color_vf(profile)+['scale=1280:720:force_original_aspect_ratio=decrease','format=yuv420p']
                        output_args=['-frames:v','1'] if extension=='.png' else ['-c:v','libx264','-preset','veryfast','-crf','20','-color_primaries','bt709','-color_trc','bt709','-colorspace','bt709','-movflags','+faststart']
                        editor_jobs.run(job,['ffmpeg','-nostdin','-y','-v','error','-i',str(source),'-vf',','.join(filters),'-an',*output_args,str(temporary)],7200)
                        if job['status']=='cancelled':raise ValueError('Cancelled')
                        temporary.replace(target)
                    finally:temporary.unlink(missing_ok=True)
                if job['status']=='cancelled':raise ValueError('Cancelled')
                url='/media/previews/'+target.name
                with app.lock:
                    if job['status']=='cancelled':raise ValueError('Cancelled')
                    current=json.loads((root/'project.json').read_text())
                    current_clip=next((c for t in current['tracks'] for c in t['clips'] if c['id']==clip['id']),None)
                    if current_clip and current_clip.get('color')==clip.get('color') and editor_jobs.fingerprint(source)==fingerprint:
                        previews=current.setdefault('color_previews',{})
                        previews[clip['id']]={'project':slug,'media_id':identifier,'color':copy.deepcopy(clip.get('color') or {}),'url':url,'fingerprint':fingerprint}
                        if len(previews)>200:previews.pop(next(iter(previews)))
                        app.save_project(current)
                return {'url':url,'color':clip.get('color'),'clip_id':clip['id']}
            return editor_jobs.submit('Color preview',preview)
        def analyze(job):
            result=(copy.deepcopy(media['transcript']) if action=='align-lyrics' and media.get('transcript',{}).get('words') else editor_jobs.transcribe(app.ROOT,source,job)) if action in ('transcribe','align-lyrics') else editor_jobs.visual_index(app.ROOT,source,media.get('duration') or 1,job)
            if action=='align-lyrics':
                import generation_context
                result=generation_context.align_lyrics(generation_context.lyrics(media,project),result)
            if action=='transcribe':
                import generation_context
                result=generation_context.align_script(generation_context.spoken_script(media,project),result)
            if action in ('transcribe','align-lyrics'):result['words']=editor_service.validate_words(result['words'],float(media['duration']))
            if action in ('transcribe','align-lyrics') and not result['words']:raise ValueError('No spoken or sung words were detected. No subtitles were generated. For a silent scene, ask Magia to suggest on-screen story captions.')
            result['fingerprint']=fingerprint
            result['job_id']=job['id']
            with app.lock:
                # Load the exact project, never whichever project is now active.
                path=root/'project.json';current=json.loads(path.read_text())
                item=next((m for m in current.get('media',[]) if m['id']==identifier),None)
                if job['status']=='cancelled':raise ValueError('Cancelled')
                if not item or editor_jobs.fingerprint(app.abs_media(current,item))!=fingerprint:raise ValueError('Source changed during analysis')
                item['transcript' if action in ('transcribe','align-lyrics') else 'visual_index']=result
                if action=='transcribe' and body.get('captions') is True:
                    import captions
                    captions.caption_after_transcription(current,identifier,job['id'])
                app.save_project(current)
            return {'media_id':identifier,'project':slug,'count':len(result.get('words',result.get('frames',[])))}
        return editor_jobs.submit('Align song lyrics' if action=='align-lyrics' else 'Transcribe' if action=='transcribe' else 'Index screen',analyze)


def manual(handler,app,kind,body,clip_id=None):
    """Translate existing manual clip endpoints into the same atomic tool call."""
    import uuid
    with app.lock:
        project=app.load_project()
        if kind=='add':
            fields={key:value for key,value in body.items() if key in editor_service.EDIT_FIELDS}
            track=next((t for t in project['tracks'] if t['id']==body.get('trackId')),None)
            media=next((m for m in project['media'] if m['id']==body.get('mediaId')),None)
            if not track or not media:raise ValueError('Unknown track or media')
            sample={'in':0,'out':media.get('duration') or 5,**fields}
            fields['start']=app.resolve_clip_start(track,fields.get('start',0),app.clip_duration(sample))
            operations=[{'op':'add','track_id':track['id'],'media_id':media['id'],'fields':fields}]
            previous={c['id'] for t in project['tracks'] for c in t['clips']}
        elif kind=='delete':operations=[{'op':'delete','clip_id':clip_id}]
        else:
            track=next((t for t in project['tracks'] if any(c['id']==clip_id for c in t['clips'])),None)
            if not track:raise ValueError('Unknown clip')
            clip=next(c for c in track['clips'] if c['id']==clip_id)
            fields={key:value for key,value in body.items() if key in editor_service.EDIT_FIELDS}
            target=next((t for t in project['tracks'] if t['id']==body.get('trackId',track['id'])),None)
            if not target:raise ValueError('Unknown destination track')
            updated={**clip,**fields};fields['start']=app.resolve_clip_start(target,updated.get('start',0),app.clip_duration(updated),clip_id)
            operations=([{'op':'move','clip_id':clip_id,'track_id':target['id']}] if target['id']!=track['id'] else [])+[{'op':'update','clip_id':clip_id,'fields':fields}]
        result=handle(handler,app,'apply',{'project':project['slug'],'revision':editor_service.revision(project),'request_id':uuid.uuid4().hex,'operations':operations})
        if kind=='delete':return result
        current=app.load_project()
        return next(c for t in current['tracks'] for c in t['clips'] if (c['id'] not in previous if kind=='add' else c['id']==clip_id))

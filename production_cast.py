"""Reviewable, reusable storyboard character references on the production queue."""
import copy,json,re,uuid
from difflib import SequenceMatcher

def validate_scene_rewrite(shot, text, scenes):
    """Reject a character edit that substitutes another shot for its own beat."""
    def similarity(a,b):
        return SequenceMatcher(None,a.casefold().split(),b.casefold().split(),autojunk=False).ratio()
    own=similarity(text,shot['prompt'])
    for other in scenes:
        if other['id']==shot['id']:continue
        copied=similarity(text,other['prompt'])
        if copied>=.65 and copied>own+.1:
            raise ValueError("The character rewrite repeated another scene. The storyboard was not changed; try again with the original scene action preserved.")


def suggest(app,board):
    scenes=board['scenes'];names={}
    ignored={'scene','cast','camera','target','end','start','cut','the','a','in','he','she','they','as','at','one','two','begin','continue','keep','january','no','use','preserve','complete','establish','show','create','plan','for','same','this','then','when','after','before','his','her','their','it','and','on','with','through','do','each','film','close','wide','int','ext'}
    for i,shot in enumerate(scenes):
        for name in dict.fromkeys(re.findall(r'\b[A-Z][a-zA-Z]{2,20}\b',shot['prompt'])):
            if name.casefold() not in ignored:names.setdefault(name.title(),[]).append(i+1)
    result=[]
    for name,numbers in names.items():
        if len(numbers)<2:continue
        identity=None
        for shot in scenes:
            match=re.search(r'\b'+re.escape(name)+r',\s*(.+?)(?=\b(?:meets|walks|says|looks|turns)\b|[.!?]|$)',shot['prompt'],re.I)
            if match:identity=match[1].strip(' ,');break
        result.append({'name':name,'description':(name+': '+identity if identity else name+' as described in the scene plan. Review and specify a stable appearance before generating.')[:2000],'scene_numbers':numbers})
    result=result[:6]
    if not getattr(app,'magia_model_available',app.formatter_available)():return result
    prompt='Extract recurring named characters from these scenes. Return only a JSON object whose characters property is an array. Each item has name (actual name from the scenes), description (short stable visual identity, hair and clothing), scene_numbers (integers starting at 1). Do not output a schema, placeholders or invented names. Return an empty array when there are no recurring characters. Maximum 6. Scenes: '+json.dumps([s['prompt'][:1200] for s in scenes])
    cmd=[app.FORMATTER_BIN,'-m',app.FORMATTER_MODEL,'-p',prompt,'-n','1000','--temp','.1','--no-display-prompt','--log-disable','--single-turn','--simple-io']
    try:
        run=getattr(app,'run_magia_model',app.run_formatter_command)(cmd,timeout=60)
        if run.returncode:return result
        decoder=json.JSONDecoder()
        for match in re.finditer(r'\{',run.stdout):
            try:value,_=decoder.raw_decode(run.stdout[match.start():])
            except ValueError:continue
            if isinstance(value,dict) and isinstance(value.get('characters'),list):
                rows=value['characters']
                if len(rows)<=6 and all(isinstance(r,dict) and isinstance(r.get('name'),str) and len(r['name'])>=2 and r['name'].casefold() in ' '.join(s['prompt'] for s in scenes).casefold() and isinstance(r.get('description'),str) and 1<=len(r['description'])<=2000 and isinstance(r.get('scene_numbers'),list) and all(isinstance(n,int) and 1<=n<=len(scenes) for n in r['scene_numbers']) for r in rows):return rows
    except (ValueError,OSError,__import__('subprocess').TimeoutExpired):pass
    return result

def edit(app,project,body):
    import production_service as production
    candidate=copy.deepcopy(project);board=candidate.get('productionBoard')
    if not board:raise ValueError('Create a storyboard first')
    action=body['action'];summary=[]
    if action=='suggest-characters':
        rows=suggest(app,board)
        if not rows:raise ValueError('No recurring named characters were found. Add a character name and visual description, or reuse one from Cast.')
        added=[]
        for row in rows:
            if any(c['name'].casefold()==row['name'].casefold() for c in board.get('cast',[])):continue
            ids=[s['id'] for i,s in enumerate(board['scenes']) if i+1 in row['scene_numbers']]
            if not ids:continue
            board.setdefault('cast',[]).append({'id':uuid.uuid4().hex[:12],'name':row['name'][:80],'description':row['description'][:2000],'shot_ids':ids})
            added.append(board['cast'][-1])
        if not added:
            raise ValueError('The recurring characters found in these scenes are already in this storyboard’s Cast. Describe a new character below, or edit an existing character’s scene assignments.')
        summary=[{'clip':c['name'],'changes':['Review character identity and assigned scenes before generating a reference']} for c in added]
    elif action=='add-character':
        name=str(body.get('name') or '').strip();description=str(body.get('description') or '').strip();character_id=body.get('reuse_character_id')
        existing=next((c for c in candidate.get('characters',[]) if c['id']==character_id),None)
        if character_id and not existing:raise ValueError('That Cast character is unavailable')
        if existing:name=existing['name'];description=existing.get('description','')
        if not name or len(name)>80 or len(description)>2000:raise ValueError('Add a name and a concise visual description')
        ids=body.get('shot_ids') or [s['id'] for s in board['scenes']]
        if set(ids)-{s['id'] for s in board['scenes']}:raise ValueError('Choose existing storyboard scenes')
        c={'id':uuid.uuid4().hex[:12],'name':name,'description':description,'shot_ids':ids}
        if existing:
            if any(c.get('character_id')==existing['id'] for c in board.get('cast',[])):raise ValueError('This character is already in the storyboard. Update its assigned scenes instead.')
            refs=existing.get('images') or ([existing['image']] if existing.get('image') else [])
            if not refs:raise ValueError('Add a reference image to this Cast character first')
            c['character_id']=existing['id'];c['reference_media_ids']=refs
            attach(board,c)
        direction=str(body.get('direction') or '').strip()
        if direction:
            if not getattr(app,'magia_model_available',app.formatter_available)():raise ValueError('Choose a Magia model to adapt scene wording, or leave story direction empty.')
            selected=[shot for shot in board['scenes'] if shot['id'] in ids]
            prompt='Adapt only these scenes to include the character '+name+' ('+description+'). Direction: '+direction+'. Preserve the story and other characters. Return JSON {"scenes":[{"id":"existing id","prompt":"revised scene"}]}. Scenes: '+json.dumps([{'id':shot['id'],'prompt':shot['prompt']} for shot in selected])
            command=[app.FORMATTER_BIN,'-m',app.FORMATTER_MODEL,'-p',prompt,'-n','1800','--temp','.2','--no-display-prompt','--log-disable','--single-turn','--simple-io']
            result=getattr(app,'run_magia_model',app.run_formatter_command)(command,timeout=90)
            rows=None
            decoder=json.JSONDecoder()
            for match in re.finditer(r'\{',result.stdout):
                try:value,_=decoder.raw_decode(result.stdout[match.start():])
                except ValueError:continue
                if isinstance(value,dict) and isinstance(value.get('scenes'),list):rows=value['scenes']
            if result.returncode or rows is None or len(rows)!=len(ids) or {row.get('id') for row in rows}!=set(ids) or any(not isinstance(row.get('prompt'),str) or not 1<=len(row['prompt'])<=6000 for row in rows):
                raise ValueError('The model could not prepare valid scene changes. Refine the character direction and try again.')
            by_id={row['id']:row['prompt'] for row in rows}
            for shot in selected:validate_scene_rewrite(shot,by_id[shot['id']],board['scenes'])
            for shot in selected:shot['prompt']=by_id[shot['id']];shot['approved_hash']=None
        board.setdefault('cast',[]).append(c);summary=[{'clip':name,'changes':['Reuse approved Cast references' if existing else 'Create a reusable character brief','Assigned to '+str(len(ids))+' scenes']+([next(shot['prompt'] for shot in board['scenes'] if shot['id']==identifier) for identifier in ids] if direction else [])}]
    elif action=='approve-character':
        c=next((c for c in board.get('cast',[]) if c['id']==body.get('character_id')),None)
        if not c:raise ValueError('Choose an existing storyboard character')
        scene=next((s for s in candidate['scenes'] if s['id']==c.get('preview_scene_id')),None)
        if not scene or scene.get('status')!='ready' or c.get('preview_hash')!=production.digest({k:c.get(k) for k in ('name','description')}):raise ValueError('Generate and review the current character reference first')
        identifier='cast-'+c['id'];character={'id':identifier,'name':c['name'],'description':c['description'],'images':[scene['mediaId']],'image':scene['mediaId']}
        candidate['characters']=[r for r in candidate.get('characters',[]) if r['id']!=identifier]+[character];c['character_id']=identifier;c['reference_media_ids']=[scene['mediaId']];attach(board,c)
        summary=[{'clip':c['name'],'changes':['Save approved reference to Cast','Reuse this identity in every assigned scene; review each result']}]
    elif action=='assign-character':
        c=next((c for c in board.get('cast',[]) if c['id']==body.get('character_id')),None);ids=body.get('shot_ids')
        if not c or not isinstance(ids,list) or not ids or set(ids)-{s['id'] for s in board['scenes']}:raise ValueError('Assign the character to at least one existing scene')
        previous_ids=set(c['shot_ids'])
        rewrites={}
        if body.get('rewrite_scenes'):
            if not getattr(app,'magia_model_available',app.formatter_available)():raise ValueError('Choose a Magia model to propose updated scene wording.')
            affected=[shot for shot in board['scenes'] if shot['id'] in previous_ids|set(ids)]
            for shot in affected:
                instruction=('Include '+c['name']+' naturally.' if shot['id'] in ids else 'Remove '+c['name']+' completely from this scene.')
                prompt=('Rewrite one storyboard scene. '+instruction+' Character description: '+c['description']+
                        '. Preserve this scene’s original actions, camera, setting, and ending exactly; change only character identity wording. Do not substitute another scene or reset the story. Return only JSON with a prompt property containing the complete revised scene. Scene: '+shot['prompt'])
                command=[app.FORMATTER_BIN,'-m',app.FORMATTER_MODEL,'-p',prompt,'-n','1000','--temp','.1','--no-display-prompt','--log-disable','--single-turn','--simple-io']
                result=getattr(app,'run_magia_model',app.run_formatter_command)(command,timeout=90)
                text=None;decoder=json.JSONDecoder()
                for match in re.finditer(r'\{',result.stdout):
                    try:value,_=decoder.raw_decode(result.stdout[match.start():])
                    except ValueError:continue
                    if isinstance(value,dict) and isinstance(value.get('prompt'),str):text=value['prompt'].strip()
                if result.returncode or not text or len(text)>6000:
                    raise ValueError('The model could not prepare valid scene revisions. Try again.')
                validate_scene_rewrite(shot,text,board['scenes'])
                rewrites[shot['id']]=text
            for shot in affected:
                shot['prompt']=rewrites[shot['id']];shot['approved_hash']=None
        old_id=c.get('character_id')
        for shot in board['scenes']:
            if old_id in shot.get('character_ids',[]):shot['character_ids'].remove(old_id);shot.get('character_reference_ids',{}).pop(old_id,None);shot['approved_hash']=None
        c['shot_ids']=ids
        if old_id:attach(board,c)
        summary=[{'clip':c['name'],'changes':['Use the same approved identity in '+str(len(ids))+' selected scenes','Review affected scene previews again']}]
        summary += [{'clip':shot['name'],'changes':[rewrites[shot['id']]]} for shot in board['scenes'] if shot['id'] in rewrites]
    elif action in ('remove-character','revise-character'):
        c=next((c for c in board.get('cast',[]) if c['id']==body.get('character_id')),None)
        if not c:raise ValueError('Choose a storyboard character')
        old_id=c.get('character_id')
        for shot in board['scenes']:
            if old_id in shot.get('character_ids',[]):shot['character_ids'].remove(old_id);shot.get('character_reference_ids',{}).pop(old_id,None);shot['approved_hash']=None
        if action=='remove-character':board['cast'].remove(c)
        else:
            name=str(body.get('name') or c['name']).strip();description=str(body.get('description') or '').strip();ids=body.get('shot_ids') or c['shot_ids']
            if not name or len(name)>80 or not description or len(description)>2000 or set(ids)-{s['id'] for s in board['scenes']}:raise ValueError('Provide a name, visual description and existing scenes')
            c.update(name=name,description=description,shot_ids=ids);c.pop('character_id',None);c.pop('reference_media_ids',None)
        summary=[{'clip':c['name'],'changes':['Remove character from storyboard' if action=='remove-character' else 'Revise character and regenerate its reference']}]
    elif action=='configure':
        # Style and engine are how the approved scenes are rendered, not what they
        # say, so approvals stay (they cover prompt, length and caption).
        style=body.get('video_style');engine=body.get('engine')
        if style is None and engine is None:raise ValueError('Choose a final video style or a video engine: configure requires top-level video_style (original, realistic, sketch) or engine (h3, huashu-motion). fields.prompt belongs to action revise, not configure. Inspect current settings first; do not retry an unchanged value.')
        if style is not None:
            if style not in ('original','realistic','sketch'):raise ValueError('Choose original, realistic or sketch video style')
            board['video_style']=style
            for s in board['scenes']:s['video_style']=style
            summary.append({'clip':'Final video style',
                            'changes':[{'original':'Each scene keeps the look its own description asks for','realistic':'Photorealistic moving video','sketch':'Animated pencil sketch'}[style],
                                       'Scene approvals stay; preview treatment is set separately']})
        if engine is not None:
            engine=production.engine_id(engine)
            production.require_engine(app,engine)
            board['engine']=engine
            if engine==production.MOTION:
                import motion_tools
                for s in board['scenes']:s.setdefault('motion',{'template':motion_tools.pick_template(s.get('prompt'),project.get('canvas'))})
            summary.append({'clip':'Video engine','changes':[production.engine_label(engine)+' makes the scene videos','Scene approvals stay']})
    else:raise ValueError('Unknown character action')
    return production.store(app,project,candidate,'Storyboard characters' if action!='configure' else 'Storyboard video settings',summary)

def attach(board,character):
    for shot in board['scenes']:
        if shot['id'] in character['shot_ids']:
            shot['character_ids']=list(dict.fromkeys(shot.get('character_ids',[])+[character['character_id']]));shot.setdefault('character_reference_ids',{})[character['character_id']]=list(character.get('reference_media_ids',[]));shot['approved_hash']=None

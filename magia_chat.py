"""Guided local editing chat with reviewed, revision-bound, reversible proposals."""
import copy
import json
import re
import time
import uuid
import editor_service
import inspector_tools
import generation_context

CATEGORIES=('transitions','transforms','color','pacing','overlays','audio','audio_cleanup','loudness')
LABELS={'transitions':'Smoother transitions','transforms':'Gentle camera movement','color':'Color adjustment','pacing':'Tighter pacing','overlays':'Cutaway blends','audio':'Audio fades','audio_cleanup':'Voice cleanup (export)','loudness':'Even audio levels (export)'}
PATTERNS={'transitions':r'blend|transition|dissolv|fade (?:in|out)|smooth.*cut|cuts?.*smooth', 'transforms':r'motion|movement|zoom|pan\b|refram', 'color':r'colou?r|warm|cool|bright|dark|contrast|saturat|cinematic|moody', 'pacing':r'pac(e|ing)|trim|tighten|shorten|gap|faster cuts', 'overlays':r'cutaway|overlay', 'audio':r'audio fade|sound fade|smooth.*audio|audio.*edge', 'audio_cleanup':r'voice|dialogue|noise|speech', 'loudness':r'loud|volume|audio level|sound level'}
DRAFTS={}
HELP='I can adjust color, framing, animation, transitions, blur, masks, speed, trims, audio and subtitles. For example, a cold-weather feel uses a cooler picture tone. Tell me the result you want, or choose an idea. I’ll show the exact changes before you apply them.'
SUGGESTIONS=[{'label':'Suggest an edit','message':'What would you suggest for this edit?'},{'label':'Smoother cuts','message':'Make the cuts smoother, without changing the color or pacing.'},{'label':'Match framing','message':'Harmonize the framing to fill the canvas.'},{'label':'Clearer dialogue','message':'Make the dialogue clearer and even out audio levels.'}]


def context(project, selected_id, scope):
    media={m['id']:m for m in project.get('media',[])}
    base=next((t['id'] for t in reversed(project.get('tracks',[])) if t['kind']=='video' and t.get('clips')),None)
    all_items=[]
    for track in project.get('tracks',[]):
        lane=sorted(track.get('clips',[]),key=lambda c:c['start'])
        for index,c in enumerate(lane):
            m=media.get(c['mediaId'],{})
            neighbors=[{'id':n['id'],'name':media.get(n['mediaId'],{}).get('name',n['id']),'source_kind':media.get(n['mediaId'],{}).get('kind'),'zoom':n.get('zoom',1),'start':n['start'],'duration':__import__('speed_map').duration(n)} for n in lane[max(0,index-1):index+2] if n['id']!=c['id']]
            all_items.append({'id':c['id'],'media_id':c['mediaId'],'name':m.get('name',c['id']),'track':track.get('name') or track['id'],'base_picture':track['id']==base,'kind':track['kind'],'start':c['start'],'duration':__import__('speed_map').duration(c),'has_audio':bool(m.get('hasAudio')),'canvas':project.get('canvas',{}),'source_kind':m.get('kind'),'source_duration':m.get('duration'),'generation':generation_context.metadata(m,project),'source_size':{'width':m.get('w'),'height':m.get('h')},'neighbors':neighbors,'settings':{key:c[key] for key in inspector_tools.FIELDS if key in c}})
    soft={c['id'] for t in project.get('tracks',[]) for c in t.get('clips',[]) if c.get('lessonBackdrop')}
    return [c for c in all_items if (c['id'] not in soft if scope!='selected' else c['id']==selected_id)]


CAPABILITIES = """Here’s the full editing toolkit I can use:
• Clip: rename media labels, move clips, close empty timeline gaps, trim source in/out, remove clips, mute or detach audio, and change volume.
• Framing: zoom and horizontal/vertical position; harmonize resized images and video to fill the canvas.
• Color: exposure, contrast, saturation, temperature, tint, shadows, highlights, and three-way color wheels. Choose Rec.709, HDR PQ/HLG or camera Log input, plus imported camera and look LUTs.
• Animation: push/pull and pans, precise zoom/position keyframes, independent animation layers, and audio fade-in/out.
• Transitions: cuts, dissolves, fades, wipes, slides and circular reveals; edit either edge or clear the transition stack.
• Effects: blur; split, cinematic, rectangle, ellipse, circle, diamond, heart and star masks, with size, position and inversion.
• Speed: constant speed or a speed ramp, with source anchors; timing changes do not automatically ripple neighboring clips.
• Sound: gain, voice processing, denoise, compression and loudness normalization. Voice processing and normalization are rendered on export.
• Lessons: place a talking avatar with the video or image it presents, full screen then in a corner, with one voice, a title and captions.
• Captions: titles and other on-screen text, editable caption tracks, installed local fonts, bold/italic, position, fill/background, stroke, shadow and glow; style selected cues, clips, tracks or the whole edit.
• Subtitles and search: transcribe with word timing, show/hide subtitles, index visible content, and render accurate color previews. MCP also exposes word timing edits, SRT/VTT export and subtitle burn-in.
• Production: plan a visual storyboard, generate sketch or realistic previews, approve scene revisions, then generate candidate videos and an optional soundtrack. Extend scenes using source handles or generate a continuation. Review placement before replacing your current edit.
Choose a tool or describe the result you want."""

def assess(items):
    picture=[c for c in items if c['kind']=='video']
    resized=[c['name'] for c in picture if float(c.get('settings',{}).get('zoom',1))<.999 or any(abs(float(v))>.01 for v in c.get('settings',{}).get('position',{}).values())]
    mixed=len({c.get('source_kind') for c in picture}|{n.get('source_kind') for c in picture for n in c.get('neighbors',[])})>1
    notes=[]
    if resized:notes.append('Framing differs on '+', '.join(resized)+'. A centered 1× cover fills the canvas; this crops edges to match the project aspect ratio.')
    if mixed:notes.append('The sequence mixes still images and video. Match framing first, then use short dissolves at adjacent shot boundaries.')
    if len(picture)>1:notes.append('Use a dissolve at internal cuts, avoiding a separate fade to black at the same boundary. Source handles keep outgoing video moving where available.')
    return notes

def question_reply(message,items):
    lower=message.casefold()
    if items and all(item.get('kind')=='audio' for item in items) and re.search(r'what.*(?:audio|sound)|audio.*tools',lower):return 'For this audio-only edit I can trim or move clips, change gain, add fades, adjust speed, and prepare voice cleanup or loudness normalization for export. I can also prepare dialogue or lyric timing. Visible captions and picture effects need an image or video; Storyboard can help plan visuals for your music.'
    if re.search(r'suggest|recommend|polish',lower) and not re.search(r'^(why|how)',lower):return None
    if re.search(r'what (?:else )?(?:can|do)|full list|(?:list|show|tell me).*?(?:tools|features|capabilities|options|everything)|what .*?(?:tools|features|options)|list (?:everything|all)|all (?:the )?(?:tools|features|options)|capabilit|what options|^help[?.! ]*$',lower):return CAPABILITIES
    if re.search(r'^(?:why|how|does|is |are |can you explain|what is|what are)',lower):
        notes=assess(items)
        if re.search(r'siz|fram|resiz|harmon',lower):return '\n'.join(notes[:2]) or 'Each picture is scaled to cover the canvas, then its zoom and position are applied. Zoom below 1× exposes the background. I can center the picture and restore 1× coverage.'
        if re.search(r'transition|smooth|dissolv|fade',lower):return 'A dissolve blends adjacent shots; a fade goes through black. A second end fade can cause a dark dip. Moving video needs unused source frames after the trim; otherwise its last frame must hold. I can replace boundary effects with short dissolves.'
        return CAPABILITIES
    return None

def parse_decision(text):
    decoder=json.JSONDecoder();objects=[]
    # Small local models often write JavaScript-style objects ({intent:"edit"}); quote bare keys too.
    lenient=re.sub(r'([{,]\s*)([A-Za-z_]\w*)\s*:',r'\1"\2":',text)
    for source in (text,lenient) if lenient!=text else (text,):
      for match in re.finditer(r'\{',source):
        try:value,_=decoder.raw_decode(source[match.start():])
        except json.JSONDecodeError:continue
        if isinstance(value,dict) and (any(key in value for key in ('intent','adjustments','options','tasks')) or any(isinstance(value.get(key),dict) for key in ('title','lesson'))):objects.append(value)
    return objects[-1] if objects else {}


def mentioned(items,message):
    """Clips the sentence names, minus those it says to leave alone."""
    import lesson_layout
    spared=[];kept=message
    for match in re.finditer(r"\b(?:leave|keep|except|but not|not|without (?:changing|touching)|don.t (?:touch|change)|do not (?:touch|change))\s+([^.;,]*)",message,re.I):
        spared.append(match[1]);kept=kept.replace(match[0],' ')
    spared_words=set(re.findall(r'\w+',' '.join(spared).casefold()))
    def called(item):
        words=lesson_layout.telling_words(item)
        if len(words)>1:return bool(lesson_layout.named([item],kept))
        # A one-word name can be an ordinary word, so it needs "clip" or similar beside it.
        return bool(words) and bool(re.search(r'\b'+re.escape(next(iter(words)))+r'\b\s+(?:clip|video|image|picture|photo|shot|scene)\b',kept,re.I))
    wanted=[item for item in items if called(item)];words={word for item in wanted for word in lesson_layout.telling_words(item)}
    left={item['id'] for item in items if (lesson_layout.telling_words(item)-words)&spared_words}
    chosen=[item for item in (wanted or items) if item['id'] not in left]
    return chosen or items


class ModelUnavailable(Exception):
    """The model never answered. The message says why, in plain words."""


def repair_decision(value,message,inferred):
    """Fix the harmless mistakes small models make before the strict checks run."""
    value=dict(value);adjustments=value.get('adjustments')
    if not isinstance(adjustments,dict):return value
    adjustments=dict(adjustments);lower=message.casefold()
    for key in list(adjustments):
        # Color settings written one level too high still belong to color.
        if key in inspector_tools.COLOR['properties']:
            item=adjustments.pop(key)
            if not isinstance(item,dict):adjustments['color']={**(adjustments.get('color') if isinstance(adjustments.get('color'),dict) else {}),key:item}
        elif key in ('midtones','wheels'):adjustments.pop(key)
    for key in ('clip_ids','tasks','options'):
        nested=adjustments.pop(key,None)
        if nested and not value.get(key):value[key]=nested
    if isinstance(value.get('tasks'),list):value['tasks']=[task for task in value['tasks'] if isinstance(task,dict)]
    # Models list every setting they know. Null means reset, so keep it only when asked.
    if not re.search(r'reset|remove|clear|disable|turn off|undo|\bno\b|without',lower):adjustments={key:item for key,item in adjustments.items() if item is not None}
    if adjustments.get('delete') is False:adjustments.pop('delete')
    if 'name' in adjustments and not re.search(r'\b(?:re)?name|\blabel|\bcall',lower):adjustments.pop('name')
    if isinstance(adjustments.get('color'),dict):adjustments['color']=sensible_color(adjustments['color'],lower,inferred.get('color') or {})
    value['adjustments']={key:item for key,item in adjustments.items() if item!={}}
    return value


def sensible_color(color,lower,expected):
    """Contrast and saturation are multipliers around 1; small models often treat 0 as neutral."""
    color=dict(color);number=lambda item:isinstance(item,(int,float)) and not isinstance(item,bool)
    plain=bool(expected) and not re.search(r'cinematic|moody|\blook\b|style|film|vintage|dramatic|grade',lower)
    if plain:
        # "Warmer and brighter" asks for those two things only.
        asked={key for key in color if key in expected or re.search(r'\b'+key[:7],lower)}|{'enabled'}
        if 'wheels' in expected or re.search(r'wheel|midtone',lower):asked.add('wheels')
        else:asked.discard('wheels')
        color={**{key:item for key,item in color.items() if key in asked},**{key:item for key,item in expected.items() if key not in color}}
    for key in ('contrast','saturation'):
        if number(color.get(key)) and color[key]<.6:
            if key in expected:color[key]=expected[key]
            elif not re.search(r'desatur|muted|mono|gr[ae]y|fade|flat|soft|less|lower|reduce|black and white',lower):color[key]=round(min(1.4,1+max(0,color[key])),3)
    for key in ('temperature','exposure'):
        if number(color.get(key)) and number(expected.get(key)) and color[key]*expected[key]<=0:color[key]=expected[key]
        if number(color.get(key)) and number(expected.get(key)) and re.search(key+r'\s*(?:to|at|of|=)?\s*-?\d',lower):color[key]=expected[key]
    if number(color.get('exposure')) and not re.search(r'exposure|stops?',lower):color['exposure']=max(-.6,min(.6,color['exposure']))
    return color


def decide(app,message,history,items,prior,playhead=None):
    lower=message.casefold()
    answer=question_reply(message,items)
    if answer is not None:return {'intent':'help','options':[],'recipe_id':'subtle','reply':answer,'used_model':False,'adjustments':{},'clip_ids':[],'tasks':[]}
    inferred=inspector_tools.infer_adjustments(message)
    if prior.get('adjustments') and re.search(r'gentler|less intense|more subtle',lower):
        inferred=inspector_tools.gentler(prior['adjustments'])
    options=[key for key,pattern in PATTERNS.items() if re.search(pattern,lower)]
    intent='edit' if options else 'clarify'
    if re.search(r'what (can|do)|options|capabilit|how (does|do)|^help[?.! ]*$',lower):intent='help'
    recommend=bool(re.search(r'\bsuggest\b|\brecommend(?:ation)?\b|not sure|don.t know|polish',lower))
    if recommend:
        options=[];intent='edit'
        if any(c['kind']=='video' for c in items):
            if any(float(c.get('settings',{}).get('zoom',1))<.999 or any(abs(float(v))>.01 for v in c.get('settings',{}).get('position',{}).values()) for c in items if c.get('base_picture')):inferred.update(zoom=1,position={'x':0,'y':0})
            if len([c for c in items if c['kind']=='video'])>1 or any(c.get('neighbors') for c in items if c['kind']=='video'):options=['transitions']
        else:options=['audio']
    if re.search(r'harmoni[sz]|match.*(?:siz|fram)|fill (?:the )?(?:canvas|frame)|consistent fram',lower):
        inferred.update(zoom=1,position={'x':0,'y':0});intent='edit'
    if re.search(r'less|gentler|more subtle|keep it simple|whole edit|entire video|this clip',lower) and not options and prior:
        options=[key for key,value in prior.get('options',{}).items() if value and key in CATEGORIES];intent='edit'
    result={'intent':intent,'options':options,'recipe_id':'subtle','reply':HELP if intent=='help' else 'What would you like to change: the picture, the cuts, or the sound?','used_model':False,'adjustments':inferred,'clip_ids':[],'tasks':inspector_tools.infer_tasks(message,items)}
    fallback=copy.deepcopy(result)
    if getattr(app,'magia_model_available',app.formatter_available)() and not re.search(r'generate word subtitles|transcribe',lower):
        prompt=("You are Magia, a concise video-editing assistant. Return one JSON object only. Reply in at most three short sentences. Say gentle movement rather than transforms, and cutaways rather than overlays. Avoid technical implementation terms. "
          'Schema, with every key in double quotes: {"intent":"help"|"clarify"|"edit","reply":string,"options":array,"recipe_id":string,"adjustments":object,"clip_ids":array,"tasks":array}. '
          'Allowed options: '+','.join(CATEGORIES)+'. Recipe: subtle,narrative,social,cinematic,audio-first. '
          'Map only requested edits; honor exclusions. Never claim to see footage or perform an edit. '
          'If the user asks what you can do, explain these supported features in simple language, not an edit. '
          'For recommendations assess framing, adjacent boundaries, existing animation, mixed still/video sources and sound. Framing diagnostics: '+json.dumps(assess(items))+'. Prefer centered cover for undersized pictures, short dissolves for compatible boundaries, avoid double fades. '
          'Unsupported requests (new generated content, face edits, merging source files, exact speech removal) require clarification. '
          'Use adjustments for specific Inspector values, speed, blur, masks, animation, trimming, gain and subtitle display. All Inspector adjustment fields and ranges are in the schema below. Select clip_ids only from the supplied timeline; leave empty to use the chosen scope. '+('Cold weather means a cooler blue grade; do not claim to generate weather. ' if re.search(r'cold|winter|snow|ic[ey]|frost',lower) else '')+'Merge only requested changes, not defaults. Keep options empty when adjustments specify the complete edit; use options only for a broader preset treatment. Use tasks to start transcribe, index-screen or color-preview jobs, with media_id and clip_id from the timeline, at most four sources per request. Enable subtitles with adjustments when transcribing. ' + 'Inspector schema: '+json.dumps(inspector_tools.ADJUSTMENTS,separators=(',',':'))+' '
          'To add words on screen, return instead "title":{"text":string,"start":number,"end":number} in timeline seconds and no adjustments. '
          'To lay out a presenter with the material they present, return instead "lesson":{"title":string,"corner":"bottom-right"|"bottom-left"|"top-right"|"top-left","captions":boolean} and no adjustments. '
          'If the message depends on prior discussion, use the conversation. '
          'Playhead (timeline seconds): '+str(playhead)+'\nTimeline: '+json.dumps(items[:30])+ '\nPrior proposal: '+json.dumps(prior or {})[:3000]+
          '\nConversation: '+json.dumps(history[-8:])[:7000]+'\nUser: '+message)
        cmd=[app.FORMATTER_BIN,'-m',app.FORMATTER_MODEL,'-p',prompt,'-n','1100','--temp','0.2','--no-display-prompt','--log-disable','--single-turn','--simple-io']
        try:
            try:run=getattr(app,'run_magia_model',app.run_formatter_command)(cmd,timeout=60)
            except ValueError as error:raise ModelUnavailable(str(error)) from None
            if run.returncode:raise ModelUnavailable('The Magia AI engine stopped before it could answer, so I can only use built-in edits. Reinstall it in Settings → Models.')
            value=repair_decision(parse_decision(run.stdout),message,inferred)
            for key in ('title','lesson'):
                if isinstance(value.get(key),dict) and value[key] and value.get('intent')!='help':
                    return {**result,'intent':key,key:value[key],'used_model':True}
            if value.get('intent') not in ('help','clarify','edit') and (value.get('adjustments') or value.get('tasks')):value['intent']='edit'
            value.setdefault('options',[])
            if value.get('intent') not in ('help','clarify','edit') or not isinstance(value['options'],list):raise ValueError('Model response did not describe an edit')
            if value.get('intent') in ('help','clarify','edit'):
                result.update(intent=value['intent'],options=[key for key in value['options'] if key in CATEGORIES],reply=str(value.get('reply') or result['reply'])[:1200],recipe_id=value.get('recipe_id') if value.get('recipe_id') in ('subtle','narrative','social','cinematic','audio-first') else 'subtle',used_model=True)
                if isinstance(value.get('adjustments'),dict):
                    inspector_tools.validate(inspector_tools.ADJUSTMENTS,value['adjustments']);result['adjustments']=value['adjustments'] or inferred
                if isinstance(value.get('tasks'),list):
                    inspector_tools.validate(inspector_tools.TASKS_SCHEMA,value['tasks']);result['tasks']=value['tasks'] or result['tasks']
                if isinstance(value.get('clip_ids'),list):result['clip_ids']=[identifier for identifier in value['clip_ids'] if isinstance(identifier,str)]
        except ModelUnavailable as error:
            result=fallback
            result['model_error']=str(error)
        except __import__('subprocess').TimeoutExpired:
            result=fallback
            result['model_error']='Your selected model took more than a minute to answer, so here are guided suggestions instead.'
        except OSError:
            result=fallback
            result['model_error']='Your selected model could not start. Check it in Settings → Models; meanwhile here are guided suggestions.'
        except (ValueError,TypeError):
            # The model answered, but not with an edit it can describe. Say so plainly.
            result=fallback
            result['model_error']='I couldn’t turn that into an edit I can make.'
    if recommend and 'zoom' in inferred:
        result['adjustments']={**result['adjustments'],'zoom':1,'position':{'x':0,'y':0}}
        result['clip_ids']=[c['id'] for c in items if c.get('base_picture')]
        result['intent']='edit'
    if recommend and 'transitions' in fallback['options'] and 'transition' not in result['adjustments'] and 'transitions' not in result['options']:result['options'].append('transitions')
    # Explicit exclusions always override model interpretation.
    for clause in re.findall(r"(?:without|don.t|do not|no|leave|keep)\b[^.;!?,]*",lower):
        for key,pattern in PATTERNS.items():
            if re.search(pattern,clause):result['options']=[x for x in result['options'] if x!=key]
    for key,pattern in PATTERNS.items():
        if re.search(r'(?:no|without|don.t (?:change|add)|leave|keep)(?:\s+\w+){0,3}\s+(?:'+pattern+r')',lower):
            result['options']=[x for x in result['options'] if x!=key]
    field_categories={'color':'color','zoom':'transforms','position':'transforms','keyframes':'transforms','transformLayers':'transforms','motion':'transforms','transition':'transitions','audioFade':'audio','audioProcessing':'audio_cleanup','in':'pacing','out':'pacing','start':'pacing'}
    for clause in re.findall(r"(?:without|don.t|do not|no|leave|keep)\b[^.;!?,]*",lower):
        for category,pattern in PATTERNS.items():
            if re.search(pattern,clause):result['adjustments']={key:value for key,value in result['adjustments'].items() if field_categories.get(key)!=category}
    if re.search(r'only (?:change )?colou?r',lower):
        result['options']=['color'];result['adjustments']={key:value for key,value in result['adjustments'].items() if key=='color'}
    if result['adjustments']:
        for key in result['adjustments']:
            category=field_categories.get(key)
            if category in result['options']:result['options'].remove(category)
        if result['intent']!='help':result['intent']='edit'

    if result['tasks']:
        if result['intent']!='help':result['intent']='edit'
        if any(task['action']=='transcribe' for task in result['tasks']):result['adjustments']['subtitles']=True
    if re.search(r'what can you do|what options|capabilit',lower):result['intent']='help'
    if not result['used_model'] and intent=='clarify' and not options:result['reply']='I can help with the picture, cuts, pacing, movement, or audio. Which would you like to work on?'
    return result


def recommend_message(message):return bool(re.search(r'suggest|recommend|polish',message,re.I))

def public_record(record):
    return {**{key:record[key] for key in ('id','label','summary','created','status')},'jobs':record.get('jobs',[]),'workspace':record.get('workspace','timeline')}


def delta(before,after):
    old={c['id']:c for t in before['tracks'] for c in t['clips']};changes=[]
    for t in after['tracks']:
        for c in t['clips']:
            previous=old.get(c['id'])
            if previous is None:changes.append({'clip_id':c['id'],'track_id':t['id'],'created':copy.deepcopy(c)});continue
            fields={key:{'before':{'present':key in previous,'value':copy.deepcopy(previous.get(key))},'after':copy.deepcopy(c.get(key))} for key in set(previous)|set(c) if previous.get(key)!=c.get(key) or (key in previous)!=(key in c)}
            if fields:changes.append({'clip_id':c['id'],'fields':fields})
    remaining={c['id'] for t in after['tracks'] for c in t['clips']}
    for track in before['tracks']:
        for index,clip in enumerate(track['clips']):
            if clip['id'] not in remaining:changes.append({'clip_id':clip['id'],'deleted':copy.deepcopy(clip),'track_id':track['id'],'index':index})
    for key in ('subtitle_burn_in','captionTracks','captionStyle','productionBoard','productionRequests','characters','canvas'):
        if before.get(key)!=after.get(key) or (key in before)!=(key in after):changes.append({'project_field':key,'before':{'present':key in before,'value':copy.deepcopy(before.get(key))},'after':copy.deepcopy(after.get(key))})
    old_media={m['id']:m for m in before.get('media',[])}
    for media in after.get('media',[]):
        old=old_media.get(media['id'])
        if old and old.get('name')!=media.get('name'):changes.append({'media_field':'name','media_id':media['id'],'before':old.get('name'),'after':media.get('name')})
        if old and old.get('transcript')!=media.get('transcript'):changes.append({'media_field':'transcript','media_id':media['id'],'before':copy.deepcopy(old.get('transcript')),'after':copy.deepcopy(media.get('transcript'))})
    return changes



def store_candidate(project,candidate,summary,label,direction='',scope='selected',clip_ids=None,options=None,adjustments=None,tasks=None,production_action=None,workspace='timeline',allow_noop=False):
    noop=not delta(project,candidate) and not tasks
    if noop and not allow_noop:raise ValueError('These settings are already in place')
    token=uuid.uuid4().hex;rev=editor_service.revision(project)
    clip_ids=clip_ids or []
    target=summary[0]['clip'] if len(clip_ids)==1 and summary else 'Whole edit' if scope=='timeline' else f'{len(clip_ids)} clips'
    public={'id':token,'revision':rev,'label':str(label)[:200],'summary':summary,'options':options or {},'direction':direction,'scope':scope,'target':target,'adjustments':adjustments or {},'tasks':tasks or [],'production':bool(production_action),'workspace':workspace}
    for key in list(DRAFTS):
        if time.time()-DRAFTS[key]['created']>3600:DRAFTS.pop(key,None)
    if len(DRAFTS)>=100:DRAFTS.pop(next(iter(DRAFTS)))
    DRAFTS[token]={'production_action':copy.deepcopy(production_action),'media_transcripts':{m['id']:copy.deepcopy(m.get('transcript')) for m in candidate.get('media',[]) if any(old['id']==m['id'] and old.get('transcript')!=m.get('transcript') for old in project.get('media',[]))},'project':project['slug'],'revision':rev,'media_names':{m['id']:m.get('name') for m in candidate.get('media',[]) if any(old['id']==m['id'] and old.get('name')!=m.get('name') for old in project.get('media',[]))},'project_settings':{key:candidate[key] for key in ('subtitle_burn_in','captionTracks','captionStyle','productionBoard','productionRequests','characters','canvas') if key in candidate},'after_tracks':copy.deepcopy(candidate['tracks']),'timelineMagia':copy.deepcopy(candidate.get('timelineMagia')),'public':public,'tasks':tasks or [],'created':time.time()}
    if noop:
        public.update(noop=True,message='These settings are already in place. Inspect the next unfinished production stage. No generation was started.')
        DRAFTS[token]['noop']=True
    return public

def remember_replay(identifier,action,body):
    """Keep how a proposal was prepared so it can be prepared again on a newer revision."""
    if identifier in DRAFTS:DRAFTS[identifier]['replay']={'action':action,'body':{k:copy.deepcopy(v) for k,v in body.items() if k!='revision'}}


def replay(app,identifier,project):
    """Prepare a suggestion again on the current revision. Returns the new public proposal."""
    draft=DRAFTS.get(identifier)
    if not draft or draft['project']!=project['slug']:raise ValueError('This suggestion expired or was dismissed. Prepare it again.')
    spec=draft.get('replay')
    if not spec:raise ValueError('The timeline changed (current revision '+editor_service.revision(project)+'). Ask Magia to refresh this suggestion, or prepare it again with that revision.')
    import editor_routes
    from types import SimpleNamespace
    try:result=editor_routes._handle(SimpleNamespace(headers={'Host':f'127.0.0.1:{getattr(app,"PORT",8730)}'}),app,spec['action'],{**copy.deepcopy(spec['body']),'revision':editor_service.revision(project)})
    except ValueError as error:raise ValueError('The project changed and this suggestion no longer fits: '+str(error)) from None
    fresh=result.get('proposal') if isinstance(result,dict) else None
    if not fresh or fresh.get('id') not in DRAFTS:raise ValueError('This suggestion could not be prepared again. Prepare it again.')
    DRAFTS[fresh['id']]['replay']=copy.deepcopy(spec)
    return fresh


def pending(project):
    return [{'id':key,'label':d['public']['label'],'target':d['public']['target'],'summary':d['public']['summary'],'revision':d['revision'],
             'stale':d['revision']!=editor_service.revision(project),'refreshable':bool(d.get('replay')),'created':d['created']}
            for key,d in DRAFTS.items() if d['project']==project['slug'] and time.time()-d['created']<=3600]


def handle(app,action,body):
    if action=='chat':
        message=str(body.get('message') or '').strip()
        if not message or len(message)>4000:raise ValueError('Write a message of up to 4,000 characters')
        with app.lock:
            project=app.load_project()
            if body.get('project')!=project['slug']:raise ValueError('The active project changed. Open Magia again.')
            snapshot=copy.deepcopy(project);rev=editor_service.revision(project)
        scope='selected' if body.get('scope')=='selected' else 'timeline';selected=str(body.get('selected_clip_id') or '')
        if re.search(r'whole (?:edit|video|timeline)|entire (?:edit|video|timeline)|all (?:of )?(?:the )?(?:clips|videos|scenes|captions|subtitles)',message,re.I):scope='timeline'
        if re.search(r'(?:only|just) (?:this|the selected) clip',message,re.I) and selected:scope='selected'
        import magia_intent
        intent_reply=magia_intent.chat(app,snapshot,message,body,context(snapshot,selected,scope))
        if intent_reply is not None:return intent_reply
        import explainer
        plan=explainer.chat(app,snapshot,message,body)
        if plan is not None:return plan
        import lesson_layout
        lesson=lesson_layout.chat(app,snapshot,message,body)
        if lesson is not None:return lesson
        import timeline_arrange
        arrangement=timeline_arrange.chat(app,snapshot,message,body)
        if arrangement is not None:return arrangement
        import caption_routes
        preflight=caption_routes.preflight(snapshot,message,body)
        if preflight is not None:return preflight
        import motion_tools
        motion_reply=motion_tools.chat(app,snapshot,message,body)
        if motion_reply is not None:return motion_reply
        title_reply=caption_routes.title_chat(app,snapshot,message,body)
        if title_reply is not None:return title_reply
        import production_service
        model_reply=production_service.model_storyboard_chat(app,snapshot,message,body)
        if model_reply is not None:return model_reply
        generation_reply=production_service.generation_chat(app,snapshot,message,body)
        if generation_reply is not None:return generation_reply
        production_reply=production_service.chat(app,snapshot,message,body)
        if production_reply is not None:return production_reply
        items=context(snapshot,selected,scope)
        if not re.search(r'(?:use|apply|align).*lyrics|generate word|transcrib',message,re.I):
            import caption_routes
            caption_reply=caption_routes.chat(app,snapshot,message,{**body,'scope':scope,'selected_clip_id':selected})
            if caption_reply is not None:return caption_reply
        if re.search(r'(suggest|recommend|draft|compose).*?(music|soundtrack|score)|music for (?:this|the)',message,re.I):return generation_context.music_suggestion(snapshot,items)
        lyric_request=bool(re.search(r'(?:use|apply|add|align).*?(?:song )?lyrics.*?(?:caption|subtitle)|lyrics (?:as|to) (?:caption|subtitle)',message,re.I))
        if lyric_request:
            audio=[item for item in context(snapshot,'','timeline') if item['kind']=='audio' and generation_context.has_lyrics(next(m for m in snapshot['media'] if m['id']==item['media_id']),snapshot)]
            selected_audio=[item for item in audio if item['id']==selected]
            if selected_audio:audio=selected_audio
            if len(audio)!=1:return {'reply':'Select one song with saved lyrics on an audio track. I’ll align its lyrics to the recorded audio, then show captions over the video.','suggestions':[],'mode':'guided'}
            items=audio;scope='selected';selected=audio[0]['id']
        if not items and question_reply(message,items) is not None:return {'reply':question_reply(message,items),'suggestions':SUGGESTIONS,'mode':'guided'}
        if not items:return {'reply':'Add a clip to the timeline first, or choose the whole edit. Then I can suggest changes.','suggestions':[],'mode':'guided'}
        if scope=='timeline':items=mentioned(items,message)
        history=[{'role':m.get('role'),'content':str(m.get('content',''))[:1500]} for m in (body.get('messages') or [])[-10:] if isinstance(m,dict) and m.get('role') in ('user','assistant')]
        decision=({'intent':'edit','options':[],'recipe_id':'subtle','reply':'Align saved lyrics to the song audio.','used_model':False,'adjustments':{'subtitles':True},'clip_ids':[selected],'tasks':[{'action':'align-lyrics','media_id':items[0]['media_id'],'clip_id':selected}]} if lyric_request else decide(app,message,history,items,body.get('prior') or {},body.get('playhead')))
        composed=caption_routes.model_composition(app,snapshot,message,body,decision)
        if composed is not None:return composed
        result={'reply':((decision.get('model_error','')+'\n\n') if decision.get('model_error') else '')+decision['reply'],'suggestions':SUGGESTIONS,'mode':'local' if decision['used_model'] else 'guided'}
        if decision['intent']!='edit' or (not decision['options'] and not decision['adjustments'] and not decision['tasks']):return result
        # Do not attach audio processing to sources without sound.
        enabled=set(decision['options'])
        if not any(c['has_audio'] for c in items):enabled-=set(('audio','audio_cleanup','loudness'))
        if not enabled and not decision['adjustments'] and not decision['tasks']:return {**result,'reply':'These clips have no audio to process. Would you like to work on the picture instead?'}
        direction=message
        if body.get('prior') and re.search(r'less|gentler|more subtle|whole edit|entire video|this clip',message,re.I):direction=str(body['prior'].get('direction',''))+'; '+message
        request={'scope':scope,'selected_clip_id':selected,'direction':direction,'recipe_id':decision['recipe_id'],'mode':'stack','seed':time.time_ns()%2147483647,'options':{key:key in enabled for key in CATEGORIES},'use_ai':False}
        plan=app.timeline_magia_plan(snapshot,request) if enabled else {'updates':[]}
        if recommend_message(message) and any(item.get('base_picture') for item in items):
            base_ids={item['id'] for item in items if item.get('base_picture')}
            plan['updates']=[update for update in plan['updates'] if update.get('clip_id') in base_ids]
        # Internal joins use one short dissolve, never a randomized wipe or double fade.
        if 'transitions' in enabled:
            lane_clips={t['id']:sorted(t.get('clips',[]),key=lambda c:c['start']) for t in snapshot['tracks'] if t['kind']=='video'}
            requested=set(decision.get('clip_ids') or [item['id'] for item in items]);present={update.get('clip_id') for update in plan.get('updates',[])}
            for lane_id,lane in lane_clips.items():
                for idx,clip in enumerate(lane):
                    if clip['id'] in requested and clip['id'] not in present and idx and abs(lane[idx-1]['start']+__import__('speed_map').duration(lane[idx-1])-clip['start'])<.05:
                        plan['updates'].append({'clip_id':clip['id'],'track_id':lane_id,'name':next((item['name'] for item in items if item['id']==clip['id']),clip['id']),'fields':{},'categories':['transitions']})
            for update in plan.get('updates',[]):
                clip=next((c for lane in lane_clips.values() for c in lane if c['id']==update.get('clip_id')),None)
                if not clip:continue
                lane=next(lane for lane in lane_clips.values() if clip in lane);idx=lane.index(clip)
                if idx and abs(lane[idx-1]['start']+__import__('speed_map').duration(lane[idx-1])-clip['start'])<.05:
                    update.setdefault('fields',{})['transition']={'type':'dissolve','edge':'start','dur':min(.4,__import__('speed_map').duration(clip)/4),'enabled':True}
                    update['changes']=['Dissolve '+str(round(min(.4,__import__('speed_map').duration(clip)/4),3))+'s at the shot boundary']
                elif recommend_message(message):
                    update.get('fields',{}).pop('transition',None)
                    update['categories']=[key for key in update.get('categories',[]) if key!='transitions']
            plan['updates']=[update for update in plan.get('updates',[]) if update.get('fields') or update.get('create')]
        # Preserve existing color management when adding a grade.
        clips={c['id']:c for t in snapshot['tracks'] for c in t['clips']}
        for update in plan.get('updates',[]):
            fields=update.get('fields',{})
            source_clip=clips.get(update.get('clip_id'))
            if source_clip and 'pacing' in update.get('categories',[]) and 'out' in fields:
                import speed_map
                timeline_trim=max(0,source_clip['out']-fields['out'])
                fields['out']=speed_map.source_time(source_clip,max(.05,speed_map.duration(source_clip)-timeline_trim))
            created=update.get('create')
            if created:
                source_clip=next((c for c in clips.values() if c.get('mediaId')==created.get('mediaId') and c['in']<=created['in']<c['out']),None)
                if source_clip and source_clip.get('speed'):
                    import speed_map
                    desired=created['out']-created['in']
                    created['out']=speed_map.source_time(source_clip,min(speed_map.duration(source_clip),desired))
                    created['speed']=copy.deepcopy(source_clip['speed'])
            if 'color' in fields:
                previous=clips.get(update.get('clip_id'),{}).get('color') or {}
                fields['color']={**previous,**fields['color']}
        candidate=copy.deepcopy(snapshot)
        if enabled:app.apply_timeline_magia_plan(candidate,plan)
        explicit_summary=[]
        targets=decision.get('clip_ids') or [item['id'] for item in items]
        if set(targets)-{item['id'] for item in items}:raise ValueError('The model selected a clip outside the current scope')
        if decision['adjustments']:
            operations,explicit_summary=inspector_tools.compile_scope(candidate,targets,decision['adjustments'])
            candidate=editor_service.propose(candidate,{'revision':editor_service.revision(candidate),'operations':operations})
        changes=delta(snapshot,candidate)
        auto_previews=set()
        if hasattr(app,'ROOT') and ('color' in decision['adjustments'] or 'color' in enabled):
            for item in items:
                if item['id'] not in targets or item['kind']=='audio' or any(task.get('clip_id')==item['id'] and task['action']=='color-preview' for task in decision['tasks']):continue
                if len(decision['tasks'])>=4:break
                decision['tasks'].append({'action':'color-preview','media_id':item['media_id'],'clip_id':item['id']});auto_previews.add(item['id'])
        if not changes and not decision['tasks']:return {**result,'reply':'There’s nothing new to apply for that request. The relevant effects may already be in place. Try a different change.'}
        summary=[{'clip':update.get('name') or 'Clip','changes':update.get('changes') or [LABELS[key] for key in update.get('categories',[]) if key in LABELS]} for update in plan['updates']]
        allowed_media={item['media_id'] for item in items}
        inspector_tools.validate(inspector_tools.TASKS_SCHEMA,decision['tasks'])
        for task in decision['tasks']:
            if task['media_id'] not in allowed_media or (task.get('clip_id') and task['clip_id'] not in {item['id'] for item in items}):raise ValueError('The requested job is outside the current selection')
            item=next(item for item in items if item['media_id']==task['media_id'])
            if task['action']=='color-preview' and task.get('clip_id') in auto_previews:continue
            explicit_summary.append({'clip':item['name'],'changes':[{'align-lyrics':'Align saved song lyrics to audio (review timing)','transcribe':'Generate word subtitles','index-screen':'Index screen content for search','color-preview':'Render accurate color preview'}[task['action']]]})
        summary+=explicit_summary
        label=', '.join(LABELS[key] for key in CATEGORIES if key in enabled)
        if decision['adjustments'] or decision['tasks']:label=(label+' · ' if label else '')+inspector_tools.label_for(decision['adjustments'],[task for task in decision['tasks'] if task.get('clip_id') not in auto_previews])
        with app.lock:
            public=store_candidate(snapshot,candidate,summary,label,direction,scope,targets,{**request['options'],**inspector_tools.affected_categories(decision['adjustments'])},decision['adjustments'],decision['tasks'])
        return {**result,'reply':((decision['model_error']+'\n\n') if decision.get('model_error') and not decision['model_error'].startswith('I couldn’t') else '')+(('\n'.join(assess(items))+'\n\n') if recommend_message(message) else '')+'Here’s a suggestion for '+public['target']+'. Review the changes below. Nothing has been applied yet.','proposal':public,'suggestions':[{'label':'Make it gentler','message':'Make this suggestion gentler.'},{'label':'Use the whole edit','message':'Use this suggestion for the whole edit.'} if scope=='selected' else {'label':'Only change color','message':'Only change color.'},{'label':'Show other ideas','message':'What else can you do?'}]}
    with app.lock:
        project=app.load_project()
        if body.get('project')!=project['slug']:raise ValueError('The active project changed. Open Magia again.')
        if action=='chat-edits':return {'edits':[public_record(r) for r in project.get('magiaChatEdits',[]) if r['status']=='active' and (not body.get('workspace') or r.get('workspace','timeline')==body['workspace'])],'local_available':getattr(app,'magia_model_available',app.formatter_available)()}
        if action=='chat-pending':return {'suggestions':pending(project),'revision':editor_service.revision(project)}
        if action=='chat-dismiss':
            ids=[key for key,d in DRAFTS.items() if d['project']==project['slug'] and (body.get('all') or key==body.get('id'))]
            if not ids and not body.get('all'):raise ValueError('That suggestion was already applied, dismissed or expired.')
            for key in ids:DRAFTS.pop(key,None)
            return {'dismissed':ids}
        if action=='chat-refresh':
            identifier=str(body.get('id') or '')
            fresh=replay(app,identifier,project);DRAFTS.pop(identifier,None)
            return {'proposal':fresh,'replaces':identifier,'revision':editor_service.revision(project)}
        if action=='chat-apply':
            identifier=str(body.get('id') or '')
            existing=next((r for r in project.get('magiaChatEdits',[]) if r['id']==identifier),None)
            if existing:return {'edit':public_record(existing)}
            draft=DRAFTS.get(identifier)
            if not draft or draft['project']!=project['slug']:raise ValueError('This suggestion expired or was dismissed. Ask Magia to prepare it again.')
            rebased=False
            if draft['revision']!=editor_service.revision(project):
                # A sibling suggestion changed the project. Prepare this one again on the
                # new revision; apply it only if it still does exactly what was reviewed.
                fresh=replay(app,identifier,project)
                if fresh['label']!=draft['public']['label'] or fresh['summary']!=draft['public']['summary']:
                    raise ValueError('The project changed, so this suggestion now does something different. Review the refreshed suggestion '+fresh['id']+' (current revision '+editor_service.revision(project)+') and apply that one instead.')
                moved=DRAFTS.pop(fresh['id']);moved['public']['id']=identifier;DRAFTS[identifier]=moved;draft=moved;rebased=True
            if draft.get('noop'):
                return {'edit':{'id':identifier,'label':draft['public']['label'],'summary':draft['public']['summary'],'created':draft['created'],'status':'unchanged','jobs':[],'workspace':draft['public'].get('workspace','storyboard')},'noop':True,'revision':editor_service.revision(project),'message':'These settings already match. Nothing was changed or generated.'}
            if draft['public'].get('workspace','timeline')!='storyboard' and len([r for r in project.get('magiaChatEdits',[]) if r.get('status')=='active' and r.get('workspace','timeline')!='storyboard'])>=100:raise ValueError('Reset an earlier timeline Magia edit before adding more. Storyboard planning and production do not use these slots.')
            candidate=copy.deepcopy(project);candidate['tracks']=copy.deepcopy(draft['after_tracks']);candidate.update(copy.deepcopy(draft.get('project_settings',{})))
            for media in candidate.get('media',[]):
                if media['id'] in draft.get('media_names',{}):media['name']=draft['media_names'][media['id']]
                if media['id'] in draft.get('media_transcripts',{}):media['transcript']=copy.deepcopy(draft['media_transcripts'][media['id']])
            if draft.get('timelineMagia') is not None:candidate['timelineMagia']=copy.deepcopy(draft['timelineMagia'])
            changes=delta(project,candidate)
            record={'workspace':draft['public'].get('workspace','timeline'),'id':identifier,'label':draft['public']['label'],'summary':draft['public']['summary'],'created':time.time(),'status':'active','changes':changes,'created_tracks':[t['id'] for t in candidate['tracks'] if t['id'] not in {t['id'] for t in project['tracks']}]}
            import editor_routes,editor_jobs
            from types import SimpleNamespace
            class CandidateApp:
                def __getattr__(self,key):return getattr(app,key)
                def load_project(self):return copy.deepcopy(candidate)
            queued=[];analysis_before=[]
            try:
                for task in draft.get('tasks',[]):
                    media=next(m for m in project['media'] if m['id']==task['media_id'])
                    key={'transcribe':'transcript','align-lyrics':'transcript','index-screen':'visual_index'}.get(task['action'])
                    if key:analysis_before.append({'media_id':media['id'],'key':key,'present':key in media,'value':copy.deepcopy(media.get(key))})
                    queued.append(editor_routes.handle(SimpleNamespace(headers={'Host':f'127.0.0.1:{app.PORT}'}),CandidateApp(),task['action'],{'project':project['slug'],**task}))
            except Exception:
                for job in queued:
                    if job['id'] in editor_jobs.jobs:editor_jobs.jobs[job['id']]['status']='cancelled'
                raise
            if draft.get('production_action'):record['production_request_id']=draft['production_action']['request_id']
            record['jobs']=queued;record['analysis_before']=analysis_before
            previous=candidate.get('magiaChatEdits',[])
            candidate['magiaChatEdits']=[r for r in previous if r.get('status')=='active']+[r for r in previous if r.get('status')!='active'][-20:]+[record]
            if analysis_before or draft.get('media_transcripts') or draft.get('media_names'):app.push_timeline_undo(project,include_analysis=bool(analysis_before or draft.get('media_transcripts')),include_names=bool(draft.get('media_names')))
            else:app.push_timeline_undo(project)
            try:app.save_project(candidate)
            except Exception:
                for job in queued:
                    if job['id'] in editor_jobs.jobs:editor_jobs.jobs[job['id']]['status']='cancelled'
                raise
            if draft.get('production_action'):
                import production_service
                production_service.launch(app,project['slug'],draft['production_action'])
            DRAFTS.pop(identifier,None)
            return {'edit':public_record(record),'rebased':rebased,'revision':editor_service.revision(candidate)}
        if action=='chat-reset':
            candidate=copy.deepcopy(project);records=candidate.get('magiaChatEdits',[])
            targets=[r for r in records if r['status']=='active' and (body.get('all') or r['id']==body.get('id')) and (not body.get('workspace') or r.get('workspace','timeline')==body['workspace'])]
            if not targets:raise ValueError('That Magia edit has already been reset or undone.')
            cancel_production=[r['production_request_id'] for r in targets if r.get('production_request_id')]
            for record in reversed(targets):
                import editor_jobs
                job_ids={job['id'] for job in record.get('jobs',[])}
                for saved in record.get('analysis_before',[]):
                    media=next((m for m in candidate['media'] if m['id']==saved['media_id']),None)
                    if not media:raise ValueError('The analyzed media was removed')
                    current=media.get(saved['key'])
                    if current!=saved['value'] and (not isinstance(current,dict) or current.get('job_id') not in job_ids or current.get('user_edited_at')):raise ValueError('These subtitle or search results were edited later. Your changes have been kept.')
                    if saved['present']:media[saved['key']]=copy.deepcopy(saved['value'])
                    else:media.pop(saved['key'],None)
                clips={c['id']:c for t in candidate['tracks'] for c in t['clips']}
                for change in record['changes']:
                    if change.get('media_field'):
                        media=next((m for m in candidate['media'] if m['id']==change['media_id']),None)
                        key=change['media_field']
                        if not media or media.get(key)!=change['after']:raise ValueError('The media '+key+' was changed later. Your changes have been kept.')
                        if change['before'] is None:media.pop(key,None)
                        else:media[key]=copy.deepcopy(change['before'])
                        continue
                    if change.get('project_field'):
                        key=change['project_field']
                        if candidate.get(key)!=change['after']:
                            normalize=lambda rows:[{k:v for k,v in r.items() if k not in ('status','scene_ids','error','cancelled_scene_ids')} for r in rows or []]
                            if key!='productionRequests' or normalize(candidate.get(key))!=normalize(change['after']):raise ValueError('These project settings were changed later. Your edit has been kept.')
                        if change['before']['present']:candidate[key]=change['before']['value']
                        else:candidate.pop(key,None)
                        continue
                    clip=clips.get(change['clip_id'])
                    if 'deleted' in change:
                        if clip is not None:raise ValueError('A clip with this ID already exists; keep your newer edits.')
                        track=next((t for t in candidate['tracks'] if t['id']==change['track_id']),None)
                        if not track:raise ValueError('The original track was removed; restore it before resetting this edit.')
                        track['clips'].insert(min(change['index'],len(track['clips'])),copy.deepcopy(change['deleted']));continue
                    if clip is None:raise ValueError('A clip was removed after this edit. Use Undo or reset its remaining effects in the Inspector.')
                    if 'created' in change:
                        if clip!=change['created']:raise ValueError('This cutaway was edited later. Reset later edits first to preserve your work.')
                        for t in candidate['tracks']:t['clips']=[c for c in t['clips'] if c['id']!=clip['id']]
                    else:
                        for key,values in change['fields'].items():
                            if clip.get(key)!=values['after']:raise ValueError('Some of these settings were changed later. Reset later changes first; your manual edits have been kept.')
                        for key,values in change['fields'].items():
                            if values['before']['present']:clip[key]=copy.deepcopy(values['before']['value'])
                            else:clip.pop(key,None)
                candidate['tracks']=[t for t in candidate['tracks'] if t['id'] not in record.get('created_tracks',[]) or t['clips']]
                record['status']='reset'
            import speed_map
            for track in candidate['tracks']:
                ordered=sorted(track['clips'],key=lambda c:c['start'])
                for a,b in zip(ordered,ordered[1:]):
                    if b['start']<a['start']+speed_map.duration(a)-1e-6:raise ValueError('Reset would overlap a newer clip. Move it first; your edits have been kept.')
            for record in targets:
                for job in record.get('jobs',[]):
                    active=editor_jobs.jobs.get(job['id'])
                    if active and active['status'] in ('queued','running'):active['status']='cancelled'
            if any(record.get('analysis_before') or any(c.get('media_field') for c in record['changes']) for record in targets):app.push_timeline_undo(project,include_analysis=True,include_names=True)
            else:app.push_timeline_undo(project)
            app.save_project(candidate)
            if cancel_production:
                import production_service,threading
                threading.Thread(target=production_service.cancel_scenes,args=(app,project['slug'],cancel_production),daemon=True).start()
            return {'ok':True,'reset':len(targets)}
    raise ValueError('Unknown Magia chat action')

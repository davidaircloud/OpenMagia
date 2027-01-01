#!/usr/bin/env python3
"""OpenMagia's dependency-free MCP stdio bridge to the running editor."""
import json
import os
import sys
import urllib.error
import urllib.request
import ace_music
import inspector_tools
import captions

BASE=os.environ.get('OPENMAGIA_URL','http://127.0.0.1:8730').rstrip('/')
PROTOCOLS=('2024-11-05','2025-03-26','2025-06-18')
SCHEMAS={
 'get_editing_guide':('guide','Read supported edit fields, timing conventions and the confirmation workflow before editing.',{}),
 'ask_magia':('chat','Prepare a guided Magia suggestion; does not apply changes.',{'project':{'type':'string'},'message':{'type':'string'},'scope':{'type':'string','enum':['timeline','selected']},'selected_clip_id':{'type':'string'},'selected_caption_id':{'type':'string'},'workspace':{'type':'string','enum':['timeline','storyboard']},'playhead':{'type':'number','minimum':0}}),
 'apply_magia_suggestion':('chat-apply','Apply a Magia suggestion after the user confirms. Changes appear with Reset controls in the editor.',{'project':{'type':'string'},'id':{'type':'string'}}),
 'reset_magia_suggestion':('chat-reset','Reset an applied Magia suggestion without overwriting later manual edits.',{'project':{'type':'string'},'id':{'type':'string'}}),
 'inspect_project':('inspect','Read active project, source metadata and revision.',{}),
 'search_footage':('search','Search dialogue, recognized screen text and classified scene labels with source timestamps.',{'query':{'type':'string'}}),
 'propose_edit':('propose','Validate an atomic edit without changing the project. Show the proposal to the user.',{'project':{'type':'string'},'revision':{'type':'string'},'operations':{'type':'array','items':{'type':'object'}}}),
 'apply_edit':('apply','Apply a reviewed edit atomically. Use the inspected revision and a unique request_id. Undo is available in the editor.',{'project':{'type':'string'},'revision':{'type':'string'},'request_id':{'type':'string'},'operations':{'type':'array','items':{'type':'object'}}}),
 'align_song_lyrics':('align-lyrics','Align saved song lyrics to recorded word timestamps. Use on a song whose generation metadata includes lyrics. Review timing before export.',{'project':{'type':'string'},'media_id':{'type':'string'}}),
 'transcribe_media':('transcribe','Start local word timestamp transcription. Requires speech runtime installed in Clip panel.',{'project':{'type':'string'},'media_id':{'type':'string'}}),
 'index_screen':('index-screen','Start on-device scene label and OCR indexing.',{'project':{'type':'string'},'media_id':{'type':'string'}}),
 'analysis_job':('job','Read or cancel a background job.',{'id':{'type':'string'},'cancel':{'type':'boolean'}}),
}


# These schemas are the same ones supplied to the model inside Magia.
INSPECTOR_TARGET={'project':{'type':'string'},'revision':{'type':'string'},'clip_ids':{'type':'array','items':{'type':'string'},'minItems':1,'maxItems':200}}
PANEL_PROPOSALS={
 'propose_clip_timing':['name','start','in','out','muted','detached','subtitles','delete'],
 'propose_clip_transform':['zoom','position'],
 'propose_color_grade':['color'],
 'propose_clip_animation':['motion','keyframes','transformLayers','audioFade'],
 'propose_clip_transitions':['transition'],
 'propose_clip_effects':['blur','mask'],
 'propose_speed_ramp':['speed'],
 'propose_audio_adjustments':['volume','muted','audioFade','audioProcessing'],
 'propose_subtitle_options':['subtitles','subtitle_burn_in'],
}
SCHEMAS.update({
 'get_inspector_tools':('inspector-tools','Read every supported Inspector control, bounds, units and editing conventions.',{}),
 'inspect_clip':('inspect-clip','Read a clip’s current Inspector values, source metadata, applicable tabs and project revision.',{'project':{'type':'string'},'clip_id':{'type':'string'}}),
 'propose_inspector_edit':('inspector-propose','Prepare exact Inspector changes across one or more clips. Nested values merge with current settings. Nothing is applied until apply_inspector_edit.',{**INSPECTOR_TARGET,'adjustments':inspector_tools.ADJUSTMENTS}),
 'apply_inspector_edit':('chat-apply','Apply the exact reviewed Inspector proposal. The edits appear in Magia with Reset controls and support timeline Undo.',{'project':{'type':'string'},'id':{'type':'string'}}),
 'reset_inspector_edit':('chat-reset','Restore settings changed by an Inspector proposal while protecting later manual edits.',{'project':{'type':'string'},'id':{'type':'string'}}),
 'import_color_lut':('lut','Validate and import a .cube LUT into the active project. Use its returned path with a color proposal.',{'project':{'type':'string'},'name':{'type':'string'},'text':{'type':'string','maxLength':16*1024*1024}}),
 'render_color_preview':('color-preview','Render an accurate color/LUT/HDR preview; poll analysis_job for its result.',{'project':{'type':'string'},'media_id':{'type':'string'},'clip_id':{'type':'string'}}),
 'edit_subtitle_words':('words','Save user-reviewed word text/timing in source seconds; inspect first and pass that revision.',{'project':{'type':'string'},'revision':{'type':'string'},'media_id':{'type':'string'},'words':{'type':'array','items':inspector_tools.obj({'word':{'type':'string'},'start':{'type':'number','minimum':0},'end':{'type':'number','minimum':0},'probability':{'type':['number','null']}},('word','start','end'))}}),
 'export_subtitles':('subtitles','Return timeline-mapped SRT or VTT captions without changing the project.',{'project':{'type':'string'},'format':{'type':'string','enum':['srt','vtt']}}),
 'set_subtitle_burn_in':('burn-in','Set whether enabled word subtitles are burned into video exports. Requires the current project revision.',{'project':{'type':'string'},'revision':{'type':'string'},'enabled':{'type':'boolean'}}),
})
for name,keys in PANEL_PROPOSALS.items():
    SCHEMAS[name]=('inspector-propose','Prepare '+name.removeprefix('propose_').replace('_',' ')+' changes using the same Inspector controls. Review, then apply_inspector_edit.',{**INSPECTOR_TARGET,'adjustments':inspector_tools.obj({key:inspector_tools.FIELDS[key] for key in keys})})


CAPTION_STYLE=inspector_tools.obj({key:({'type':'number','minimum':captions.RANGES[key][0],'maximum':captions.RANGES[key][1]} if key in captions.RANGES else {'type':'boolean'} if isinstance(value,bool) else {'type':'string','enum':['left','center','right']} if key=='align' else {'type':'string','pattern':'^#[0-9a-fA-F]{6}$'} if isinstance(value,str) and value.startswith('#') else {'type':'string','maxLength':128}) for key,value in captions.DEFAULT_STYLE.items()})
CAPTION_SCOPE=inspector_tools.obj({'time_range':{'type':'array','items':{'type':'number','minimum':0},'minItems':2,'maxItems':2},'all':{'type':'boolean'},'cue_ids':{'type':'array','items':{'type':'string'}},'clip_ids':{'type':'array','items':{'type':'string'}},'track_ids':{'type':'array','items':{'type':'string'}}})
SCHEMAS.update({
 'list_local_fonts':('fonts','List installed macOS font faces. No font files are uploaded or bundled. Use the returned IDs for caption styling.',{'refresh':{'type':'boolean'}}),
 'inspect_captions':('captions','Read editable caption tracks, resolved timeline timing, default style and project revision.',{'project':{'type':'string'}}),
 'propose_captions':('caption-propose','Prepare editable caption creation, text, timing, style, visibility or deletion. Review and apply with apply_inspector_edit. size/x/y/width use canvas percentages; stroke/shadow/glow use project pixels.',{'project':{'type':'string'},'revision':{'type':'string'},'action':{'type':'string','enum':['create','add','style','update','delete','visibility','detach']},'clip_ids':{'type':'array','items':{'type':'string'}},'mode':{'type':'string','enum':['transcript','lyrics','editorial']},'append':{'type':'boolean','description':'Create a new linked caption track without replacing existing text. Use update with cue_ids to edit existing text.'},'display':{'type':'string','enum':['word','phrase']},'text':{'type':'string','maxLength':2000},'start':{'type':'number','minimum':0},'end':{'type':'number','minimum':0},'scope':CAPTION_SCOPE,'style':CAPTION_STYLE,'reset':{'type':'boolean'},'hidden':{'type':'boolean'},'fields':inspector_tools.obj({'text':{'type':'string','maxLength':2000},'start':{'type':'number','minimum':0},'end':{'type':'number','minimum':0},'hidden':{'type':'boolean'}})}),
})

SCHEMAS.update({
 'inspect_production':('production-state','Inspect the visual storyboard, installed model capabilities, approved scene revisions and durable generation jobs.',{'project':{'type':'string'}}),
 'draft_storyboard':('production-draft','Prepare a storyboard from an idea. scene_count and seconds are kept exactly. engine h3 is the installed video model (people, places, any look; image previews optional); huashu-motion makes motion-graphics scenes from templates (animated words, titles, lists, diagrams; no live action, no previews needed). inspect_production lists which engines are installed. Review and apply it, approve scenes, then produce.',{'project':{'type':'string'},'message':{'type':'string','maxLength':4000},'engine':{'type':'string','enum':['h3','huashu-motion']},'scene_count':{'type':'integer','minimum':1,'maximum':24},'seconds':{'type':'number','minimum':3,'maximum':120}}),
 'propose_storyboard_action':('production-propose','Prepare scene revisions, explicit approval, image previews or approved video/music production. Generating models requires confirmation with apply_inspector_edit; no model is started by this proposal. Several proposals made on the same revision can each be applied in turn: a stale one is prepared again automatically and applied if it still does the same thing.',{'project':{'type':'string'},'revision':{'type':'string'},'prompt':{'type':'string','maxLength':6000},'continue_previous':{'type':'boolean'},'action':{'type':'string','enum':['add-scene','delete-scene','revise','approve','unapprove','previews','produce','characters','configure','suggest-characters','add-character','approve-character','remove-character','revise-character','assign-character']},'shot_ids':{'type':'array','items':{'type':'string'},'maxItems':24},'fields':inspector_tools.obj({'continue_previous':{'type':'boolean','description':'Continue from the previous storyboard scene final frame. Generate in storyboard order. False for a deliberate cut.'},'source_media_id':{'type':['string','null'],'description':'Explicit ready image/video anchor instead of continue_previous.'},'source_frame':{'type':'string','enum':['first','last']},'prompt':{'type':'string','maxLength':6000},'caption':{'type':'string','maxLength':2000},'seconds':{'type':'number','minimum':1,'maximum':15},'motion_template':{'type':'string','description':'Huashu Motion boards: a template id from list_motion_templates.'},'preview_style':{'type':'string','enum':['sketch','original','realistic']},'caption_style':CAPTION_STYLE,'reference_media_ids':{'type':'array','items':{'type':'string'},'maxItems':12}}),'text_only':{'type':'boolean'},'include_music':{'type':'boolean'},'mute_scene_audio':{'type':'boolean','description':'Mute generated video audio when placing scenes; keep soundtrack audio.'},'video_style':{'type':'string','enum':['original','realistic','sketch'],'description':'Final look. original = each scene keeps the look its own description asks for; realistic = photorealistic; sketch = animated pencil sketch. With configure it is saved on the board (approvals stay); with produce it applies to that run only and overrides the board. Ignored on huashu-motion boards.'},'engine':{'type':'string','enum':['h3','huashu-motion'],'description':'With configure: which engine makes the scene videos. Approvals stay.'},'character_id':{'type':'string'},'rewrite_scenes':{'type':'boolean'},'direction':{'type':'string','maxLength':6000},'reuse_character_id':{'type':'string'},'name':{'type':'string','maxLength':80},'description':{'type':'string','maxLength':2000}}),
 'propose_production_placement':('production-use','Prepare placement of completed candidate shots, editable captions and optional music as a new sequence. Confirm before applying.',{'project':{'type':'string'},'request_id':{'type':'string'}}),
 'cancel_production':('production-cancel','Cancel an explicitly selected production request while preserving original takes.',{'project':{'type':'string'},'request_id':{'type':'string'},'scene_id':{'type':'string'}}),
 'retry_production_job':('production-retry','Retry a failed production job only when the user asks. It will use the existing serial generation queue.',{'project':{'type':'string'},'scene_id':{'type':'string'}}),
})

SCHEMAS['propose_scene_generation']=('production-generate','Propose a revised candidate take or continuation for a timeline clip. Reuses available footage for extension unless force_generation is requested. Review generation and placement separately.',{'project':{'type':'string'},'clip_id':{'type':'string'},'kind':{'type':'string','enum':['regenerate','extend']},'direction':{'type':'string','maxLength':4000},'seconds':{'type':'number','minimum':1,'maximum':15},'force_generation':{'type':'boolean'}})


SCHEMAS['propose_close_gaps']=('close-gaps','Propose closing gaps without trimming sources. Defaults to the main picture track; continuous music stays in place. Review before applying.',{'project':{'type':'string'},'revision':{'type':'string'},'track_ids':{'type':'array','items':{'type':'string'}}})
SCHEMAS['propose_media_sequence']=('place-media-propose','Place ready Media library items onto the timeline in media_ids order. Appends by default; optional start chooses an empty range. Review and apply with apply_inspector_edit.',{'project':{'type':'string'},'revision':{'type':'string'},'media_ids':{'type':'array','items':{'type':'string'},'minItems':1,'maxItems':200},'track_id':{'type':'string'},'start':{'type':'number','minimum':0},'still_duration':{'type':'number','minimum':0.05,'maximum':3600}})
LESSON_SECTION={'type':'object','additionalProperties':False,'properties':{'layout':{'type':'string','enum':['presenter','together','corner','full'],'description':'presenter: large, alone. together: large in front of the material. corner: small circle. full: material only, voice continues.'},'media_id':{'type':'string'},'say':{'type':'string'},'seconds':{'type':'number','exclusiveMinimum':0,'maximum':600}}}
SCHEMAS['propose_lesson_layout']=('lesson-propose','Compose a lesson: a talking presenter opens large, moves to a corner while the material plays, then returns. The voice is heard once. Use style explainer, or sections, for a presenter in front of full-screen material, as in trendy educational videos. Without IDs it uses the avatar and videos already in the project. Asking again replaces the earlier layout. Review and apply with apply_inspector_edit.',{'project':{'type':'string'},'revision':{'type':'string'},'presenter_media_id':{'type':'string','description':'A talking video, normally made with propose_generation kind avatar.'},'material_media_ids':{'type':'array','items':{'type':'string'},'minItems':1,'maxItems':20,'description':'Videos or images to present, in order.'},'style':{'type':'string','enum':['classic','explainer'],'description':'explainer puts the presenter and the material on screen together and changes the layout every few seconds.'},'sections':{'type':'array','minItems':1,'maxItems':24,'items':LESSON_SECTION,'description':'Exact sections in order, instead of the automatic layout. With say, each section starts where its words are heard.'},'title':{'type':'string','maxLength':200},'corner':{'type':'string','enum':['bottom-right','bottom-left','top-right','top-left']},'intro_seconds':{'type':'number','minimum':0},'captions':{'type':'boolean','description':'Caption the narration.'}})

PERSON=lambda what:{'type':'object','additionalProperties':False,'properties':{'description':{'type':'string','maxLength':480,'description':what},'media_id':{'type':'string','description':'Use this Media item instead. Needs permission.'},'permission':{'type':'boolean','description':'Only after the user says it is theirs, an original character, or used with permission.'}}}
SCHEMAS['list_skills']=('skills','List the bundled production skills. Read one with read_skill before planning that kind of video; avatar-explainer covers educational videos with a talking presenter.',{})
SCHEMAS['read_skill']=('skills','Read the full instructions of one bundled skill.',{'id':{'type':'string'}})
SCHEMAS['propose_explainer']=('explainer-propose','Plan an explainer as a storyboard: what the presenter says and what is shown in each scene, and how both share the screen. Read the avatar-explainer skill first and write the whole script yourself. Review with the user, apply_inspector_edit, then call propose_next_explainer_step. It replaces the current storyboard.',{'project':{'type':'string'},'revision':{'type':'string'},'title':{'type':'string','maxLength':80},'format':{'type':'string','enum':['16:9','9:16','1:1']},'look':{'type':'string','maxLength':300,'description':'One visual style shared by every picture.'},'presenter':PERSON('An invented person: age, face, hair, clothes.'),'voice':PERSON('An original voice: age, pitch, mood, pace.'),'scenes':{'type':'array','minItems':2,'maxItems':16,'items':{'type':'object','additionalProperties':False,'required':['say'],'properties':{'name':{'type':'string','maxLength':60},'say':{'type':'string','maxLength':600,'description':'Exact spoken words, at most 37.'},'show':{'type':'string','maxLength':1500,'description':'One filmable moving picture of what is said.'},'layout':{'type':'string','enum':['presenter','together','corner','full']},'media_id':{'type':'string','description':'Use this ready video or image instead of generating one.'}}}}})
SCHEMAS['propose_next_explainer_step']=('explainer-next','Prepare the next step of the planned explainer: voice, presenter picture, scene videos, talking presenter, then the finished edit with captions. Shows progress and says when something is still being made. Show each proposal to the user and apply it with apply_inspector_edit. again makes another voice, portrait or avatar.',{'project':{'type':'string'},'revision':{'type':'string'},'again':{'type':'string','enum':['voice','portrait','avatar']},'corner':{'type':'string','enum':['bottom-right','bottom-left','top-right','top-left']},'compose_again':{'type':'boolean','description':'Build the edit again after changing the plan.'}})
REQUIRED={'list_skills':[],'read_skill':['id'],'propose_explainer':['project','revision','title','scenes'],'propose_next_explainer_step':['project']}

SONG_CONTROLS={
 'bpm':{'type':'number','minimum':20,'maximum':300,'description':'ACE Music only. Tempo; the model chooses when left out.'},
 'keyscale':{'type':'string','enum':list(ace_music.KEYS),'description':'ACE Music only. Key.'},
 'timesignature':{'type':'string','enum':list(ace_music.TIME_SIGNATURES),'description':'ACE Music only. Time signature.'},
 'hissyfilter':{'type':'number','minimum':0,'maximum':1,'description':'ACE Music only. Filter strength after the audio decoder; 0 is off. Needs the optional ACE Music audio encoder.'},
}
SPEECH_PARAMS={
 'speech_model':{'type':'string','enum':['voxcpm2','qwen3-tts'],'description':'Defaults to the active speech model. To compare, propose the same script and params with the other one.'},
 'voice':{'type':'string','enum':['recording','description']},
 'voice_media_id':{'type':'string','description':'Media item with 3 seconds or more of one clean voice. The first 30 seconds are used.'},
 'reference_text':{'type':'string','maxLength':1000,'description':'Exact words spoken in the recording. Improves the match.'},
 'voice_description':{'type':'string','maxLength':500,'description':'An original voice: age, pitch, texture, accent. Do not imitate a real person.'},
 'delivery':{'type':'string','maxLength':300,'description':'Emotion and pace. qwen3-tts ignores it for a cloned voice.'},
 'voice_permission':{'type':'boolean'},
 'guidance':{'type':'number','minimum':1,'maximum':3,'description':'voxcpm2 only.'},
}
AVATAR_PARAMS={
 'image_media_id':{'type':'string','description':'Avatar only: a Media image of one person or character facing the camera.'},
 'audio_media_id':{'type':'string','description':'Avatar only: the finished speech or recording to say, 1 second to 2 minutes.'},
 'resolution':{'type':'string','enum':['480p','720p'],'description':'Avatar only. 720p takes about five times longer.'},
 'likeness_permission':{'type':'boolean'},
}
SCHEMAS['propose_generation']=('generation-propose','Prepare image, video, music, speech or avatar generation into Media using the selected installed engine. For speech, prompt is the exact script; set params.voice to recording (voice_media_id) or description (voice_description). Set voice_permission only after the user says the voice is their own or that they have permission to use it. For a talking avatar, generate the portrait and the speech first, then use kind avatar with image_media_id and audio_media_id; the lips match that audio exactly. Set likeness_permission only after the user says the portrait is them, an original character, or someone who gave permission. Ask for missing subject/creative direction, format, style and duration before generation. Show effective properties, then apply_inspector_edit only after confirmation. No timeline placement is automatic.',{'project':{'type':'string'},'revision':{'type':'string'},'kind':{'type':'string','enum':['image','video','music','speech','avatar']},'prompt':{'type':'string','maxLength':6000},'name':{'type':'string'},'reference_media_ids':{'type':'array','items':{'type':'string'},'maxItems':9},'params':inspector_tools.obj({**SPEECH_PARAMS,**AVATAR_PARAMS,**SONG_CONTROLS,'score':{'type':'string','maxLength':20000,'description':'ACE Music only. A complete ABC score to follow, with a K: header and at least one bar.'},'width':{'type':'integer','minimum':256,'maximum':4096},'height':{'type':'integer','minimum':256,'maximum':4096},'frames':{'type':'integer','minimum':8,'maximum':360},'steps':{'type':'integer','minimum':2,'maximum':60},'layers':{'type':'integer','minimum':1,'maximum':50},'reuse':{'type':'integer','minimum':1,'maximum':4},'seed':{'type':'integer','minimum':0,'maximum':4294967295},'quality':{'type':'string','enum':['balanced','high','reference']},'audio_mode':{'type':'string','enum':['effects','full','dialogue','silent']},'image_model':{'type':'string'},'lyrics':{'type':'string','maxLength':12000},'instrumental':{'type':'boolean'},'duration_seconds':{'type':'number','minimum':1,'maximum':600}})})
SCHEMAS['propose_song_edit']=('song-edit-propose','Prepare a new version of a song in Media with the local ACE Music model: replace a section, insert music, remove a section, extend the ending, continue (keep the start and write the rest again) or rerender the audio. Times are seconds in the source song. Songs made by ACE Music work directly; imported songs need a description and the optional ACE Music audio encoder. The original stays. Confirm with the user, then apply_inspector_edit; the new version lands in Media.',{'project':{'type':'string'},'revision':{'type':'string'},'media_id':{'type':'string'},'action':{'type':'string','enum':list(ace_music.EDITS)},'from':{'type':'number','minimum':0,'maximum':600,'description':'replace, insert, remove, continue: where the change starts. New music needs some of the song before it, so only remove can start at 0.'},'to':{'type':'number','minimum':0,'maximum':600,'description':'replace, remove: where the section ends.'},'length':{'type':'number','minimum':0.08,'maximum':600,'description':'insert, extend: seconds of new music. Optional for replace, which keeps the section length without it.'},'strength':{'type':'number','minimum':0.05,'maximum':1,'description':'rerender: how far the audio may move from the original. 1 when left out.'},'lyrics':{'type':'string','maxLength':4096,'description':'All of the song’s lyrics with the changed words, not only the new lines.'},'description':{'type':'string','maxLength':4096,'description':'New description for the music to be made. Defaults to the song’s own.'},'hissyfilter':SONG_CONTROLS['hissyfilter'],'seed':{'type':'integer','minimum':0,'maximum':2147483647},'name':{'type':'string','maxLength':80}})

SCHEMAS['list_motion_templates']=('motion-templates','List the Huashu Motion templates for motion films (titles, lists, whiteboard and explainer graphics) with the on-screen word fields each one takes. Says when Huashu Motion is not installed.',{})
SCHEMAS['propose_motion_film']=('motion-propose','Prepare a Huashu Motion film: a motion-graphics clip made from a template. Pass the idea as prompt; optional words fill named fields from list_motion_templates, and empty fields are written from the prompt. Nothing is made until the user confirms and you call apply_inspector_edit; the film then lands in Media and at the end of the Video track.',{'project':{'type':'string'},'revision':{'type':'string'},'prompt':{'type':'string','maxLength':6000},'template':{'type':'string'},'words':{'type':'object','additionalProperties':{'type':'string','maxLength':200}},'seconds':{'type':'number','minimum':3,'maximum':120},'name':{'type':'string','maxLength':80}})

SCHEMAS.update({
 'list_projects':('project-list','List OpenMagia projects and which one is open in the editor.',{}),
 'list_exports':('export-list','Find finished videos and songs exported from any project, newest first, with the full file path on this Mac. Use it when the user asks for a video; it does not open or change a project. Optional slug limits it to one project.',{'slug':{'type':'string'}}),
 'create_project':('project-create','Create a new project and open it in the editor. First call without confirmed to get the description to show the user; call again with confirmed: true after they agree. Returns the new project slug and revision.',{'name':{'type':'string','maxLength':120},'aspect':{'type':'string','enum':['16:9','9:16','1:1','4:3']},'confirmed':{'type':'boolean'}}),
 'open_project':('project-open','Open another project in the editor. Call without confirmed first, show the message to the user, then call with confirmed: true.',{'slug':{'type':'string'},'confirmed':{'type':'boolean'}}),
 'import_media':('media-import','Import an image, video or sound file (such as a screenshot) into the open project’s Media. Give path, an absolute file path on this Mac, or data_base64 with name including the extension (40 MB at most). Returns the media id for placing or for storyboard references.',{'project':{'type':'string'},'path':{'type':'string'},'data_base64':{'type':'string'},'name':{'type':'string','maxLength':120}}),
 'list_magia_suggestions':('chat-pending','List suggestions prepared in the last hour that are not applied yet, with whether each is stale (made on an older revision) and whether it can be refreshed.',{'project':{'type':'string'}}),
 'refresh_magia_suggestion':('chat-refresh','Prepare a stale suggestion again on the current revision. Returns a new suggestion id to review; the old id is dropped.',{'project':{'type':'string'},'id':{'type':'string'}}),
 'dismiss_magia_suggestion':('chat-dismiss','Drop a suggestion that will not be applied, or all of them with all: true.',{'project':{'type':'string'},'id':{'type':'string'},'all':{'type':'boolean'}}),
})


def call(action,arguments):
    request=urllib.request.Request(BASE+'/api/editor/'+action,data=json.dumps(arguments).encode(),headers={'Content-Type':'application/json'},method='POST')
    try:
        with urllib.request.urlopen(request,timeout=180 if action in ('chat','production-draft') else 90) as response:return json.load(response)
    except urllib.error.HTTPError as error:
        try:detail=json.load(error).get('error',str(error))
        except Exception:detail=str(error)
        raise ValueError(detail)


def respond(message):
    identifier=message.get('id');method=message.get('method');params=message.get('params') or {}
    if identifier is None:return None
    response={'jsonrpc':'2.0','id':identifier}
    if method=='initialize':
        version=params.get('protocolVersion')
        response['result']={'protocolVersion':version if version in PROTOCOLS else PROTOCOLS[-1],'capabilities':{'tools':{'listChanged':False}},'serverInfo':{'name':'OpenMagia','version':'1.0.0'},'instructions':'Read get_editing_guide, get_inspector_tools and inspect_clip before editing. Use named Inspector proposal tools for color, transform, animation, transitions, effects, speed, timing and audio. Confirm with the user, then apply_inspector_edit. These edits have Reset controls in Magia. Operations: {op:update,clip_id,fields}, {op:add,track_id,media_id,fields}, {op:delete,clip_id}. Editable fields include start/in/out, speed:{start,end,from,to}, color, transition, audioFade, subtitles. All time values are seconds. in/out and words use source time; start and fade lengths use timeline time. Show propose_edit results before apply_edit. Use inspect_captions and list_local_fonts for editable captions; propose_captions supports local fonts, appearance and scoped timing. Use inspect_production and draft_storyboard for visual planning, approve exact scene revisions, then propose_storyboard_action to generate candidates. Generation and timeline placement require separate confirmation. Use propose_generation for standalone image, video and music properties; ask for missing creative direction before generation. With ACE Music, propose_generation also takes tempo, key, time signature and an ABC score, and propose_song_edit replaces, inserts, removes, extends or re-renders part of a song. Use list_projects, create_project and open_project to work on another project (confirm with the user first), and import_media to bring screenshots or other files into Media. If apply says a suggestion is stale, use refresh_magia_suggestion; drop unused ones with dismiss_magia_suggestion. Use list_motion_templates and propose_motion_film for Huashu Motion films (motion graphics, titles, lists, explainers); confirm before applying. Use propose_close_gaps to arrange clips without trimming source media. Never invent media IDs.'}
    elif method=='ping':response['result']={}
    elif method=='tools/list':
        response['result']={'tools':[{'name':name,'description':description,'inputSchema':{'type':'object','properties':properties,'required':REQUIRED[name] if name in REQUIRED else (['project','revision','kind','prompt'] if name=='propose_generation' else ['project','revision','prompt'] if name=='propose_motion_film' else ['project','revision','media_id','action'] if name=='propose_song_edit' else ['project','revision','media_ids'] if name=='propose_media_sequence' else ['project','revision'] if name in ('propose_close_gaps','propose_lesson_layout') else ['project','scene_id'] if name=='retry_production_job' else ['project','clip_id','kind','direction'] if name=='propose_scene_generation' else ['project','revision','action'] if name in ('propose_captions','propose_storyboard_action') else [] if name in ('list_local_fonts','list_projects','list_exports') else ['name'] if name=='create_project' else ['slug'] if name=='open_project' else ['project'] if name in ('import_media','list_magia_suggestions') else ['project','message'] if name=='draft_storyboard' else ['project'] if name=='dismiss_magia_suggestion' else [key for key in properties if key not in ('cancel','scope','selected_clip_id','selected_caption_id','workspace','playhead','refresh','scene_id')]),'additionalProperties':False}} for name,(action,description,properties) in SCHEMAS.items()]}
    elif method=='tools/call':
        name=params.get('name')
        if name not in SCHEMAS:response['error']={'code':-32602,'message':'Unknown tool'}
        else:
            try:
                value=call(SCHEMAS[name][0],params.get('arguments') or {})
                response['result']={'content':[{'type':'text','text':json.dumps(value,ensure_ascii=False)}],'isError':False}
            except Exception as error:response['result']={'content':[{'type':'text','text':str(error)}],'isError':True}
    else:response['error']={'code':-32601,'message':'Method not found'}
    return response


def main():
    for line in sys.stdin:
        try:
            message=json.loads(line)
            if not isinstance(message,dict):raise ValueError('Expected JSON-RPC object')
            response=respond(message)
        except (ValueError,TypeError) as error:response={'jsonrpc':'2.0','id':None,'error':{'code':-32700,'message':str(error)}}
        if response is not None:print(json.dumps(response,ensure_ascii=False),flush=True)

if __name__=='__main__':main()

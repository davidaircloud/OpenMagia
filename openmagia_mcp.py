#!/usr/bin/env python3
"""OpenMagia's dependency-free MCP stdio bridge to the running editor."""
import json
import os
import sys
import urllib.error
import urllib.request
import inspector_tools

BASE=os.environ.get('OPENMAGIA_URL','http://127.0.0.1:8730').rstrip('/')
PROTOCOLS=('2024-11-05','2025-03-26','2025-06-18')
SCHEMAS={
 'get_editing_guide':('guide','Read supported edit fields, timing conventions and the confirmation workflow before editing.',{}),
 'ask_magia':('chat','Prepare a guided Magia suggestion; does not apply changes.',{'project':{'type':'string'},'message':{'type':'string'},'scope':{'type':'string','enum':['timeline','selected']},'selected_clip_id':{'type':'string'},'playhead':{'type':'number','minimum':0}}),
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


def call(action,arguments):
    request=urllib.request.Request(BASE+'/api/editor/'+action,data=json.dumps(arguments).encode(),headers={'Content-Type':'application/json'},method='POST')
    try:
        with urllib.request.urlopen(request,timeout=90 if action=='chat' else 60) as response:return json.load(response)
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
        response['result']={'protocolVersion':version if version in PROTOCOLS else PROTOCOLS[-1],'capabilities':{'tools':{'listChanged':False}},'serverInfo':{'name':'OpenMagia','version':'1.0.0'},'instructions':'Read get_editing_guide, get_inspector_tools and inspect_clip before editing. Use named Inspector proposal tools for color, transform, animation, transitions, effects, speed, timing and audio. Confirm with the user, then apply_inspector_edit. These edits have Reset controls in Magia. Operations: {op:update,clip_id,fields}, {op:add,track_id,media_id,fields}, {op:delete,clip_id}. Editable fields include start/in/out, speed:{start,end,from,to}, color, transition, audioFade, subtitles. All time values are seconds. in/out and words use source time; start and fade lengths use timeline time. Show propose_edit results before apply_edit. Never invent media IDs.'}
    elif method=='ping':response['result']={}
    elif method=='tools/list':
        response['result']={'tools':[{'name':name,'description':description,'inputSchema':{'type':'object','properties':properties,'required':[key for key in properties if key not in ('cancel','scope','selected_clip_id','playhead')],'additionalProperties':False}} for name,(action,description,properties) in SCHEMAS.items()]}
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

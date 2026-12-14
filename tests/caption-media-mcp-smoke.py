"""Exercise caption colors and Media sequencing against a disposable fixture."""
import json,os,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
process=subprocess.Popen([sys.executable,str(ROOT/'openmagia_mcp.py')],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,env={**os.environ,'OPENMAGIA_URL':os.environ.get('OPENMAGIA_TEST_URL','http://127.0.0.1:18730')})
def request(method,params):
    process.stdin.write(json.dumps({'jsonrpc':'2.0','id':1,'method':method,'params':params})+'\n');process.stdin.flush()
    result=json.loads(process.stdout.readline());assert 'error' not in result,result;return result['result']
def tool(name,args=None):
    result=request('tools/call',{'name':name,'arguments':args or {}});assert not result.get('isError'),result;return json.loads(result['content'][0]['text'])
try:
    schema={item['name']:item for item in request('tools/list',{})['tools']}
    for key in ('fill','background','glow_color'):assert 'pattern' in schema['propose_captions']['inputSchema']['properties']['style']['properties'][key]
    assert schema['propose_media_sequence']['inputSchema']['required']==['project','revision','media_ids']
    revision=tool('inspect_clip',{'project':'test','clip_id':'c'})['revision']
    proposal=tool('propose_captions',{'project':'test','revision':revision,'action':'create','clip_ids':['c'],'mode':'editorial','text':'A city adventure'})['proposal']
    tool('apply_inspector_edit',{'project':'test','id':proposal['id']})
    cue=tool('inspect_captions',{'project':'test'})['cues'][0]
    proposal=tool('ask_magia',{'project':'test','scope':'selected','selected_caption_id':cue['id'],'message':'Set text color #123456, background #234567, and glow color #345678'})['proposal']
    tool('apply_inspector_edit',{'project':'test','id':proposal['id']})
    style=tool('inspect_captions',{'project':'test'})['cues'][0]['style']
    assert [style[key] for key in ('fill','background','glow_color')]==['#123456','#234567','#345678']
    revision=tool('inspect_clip',{'project':'test','clip_id':'c'})['revision']
    proposal=tool('propose_captions',{'project':'test','revision':revision,'action':'style','scope':{'cue_ids':[cue['id']]},'style':{'fill':'#ffffff','background':'#000000','background_opacity':.8,'glow_color':'#ff88cc','glow':12}})['proposal']
    tool('apply_inspector_edit',{'project':'test','id':proposal['id']})
    before=tool('inspect_project');revision=tool('inspect_clip',{'project':'test','clip_id':'c'})['revision']
    proposal=tool('propose_media_sequence',{'project':'test','revision':revision,'media_ids':['m','m']})['proposal']
    assert tool('inspect_project')['tracks']==before['tracks']
    tool('apply_inspector_edit',{'project':'test','id':proposal['id']})
    clips=tool('inspect_project')['tracks'][0]['clips'];assert [c['start'] for c in clips]==[0,4,8]
    tool('reset_inspector_edit',{'project':'test','id':proposal['id']});assert tool('inspect_project')['tracks']==before['tracks']
    print('Real MCP color schema, Magia color changes, MCP caption styling and ordered Media-to-timeline placement/apply/reset passed.')
finally:process.terminate();process.wait()

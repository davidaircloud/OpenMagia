"""Real stdio bridge acceptance, run against the isolated browser fixture."""
import json,os,subprocess,sys
from pathlib import Path
p=subprocess.Popen([sys.executable,str(Path(__file__).resolve().parents[1]/'openmagia_mcp.py')],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,env={**os.environ,'OPENMAGIA_URL':'http://127.0.0.1:18730'})
def rpc(method,params):
    p.stdin.write(json.dumps({'jsonrpc':'2.0','id':1,'method':method,'params':params})+'\n');p.stdin.flush();return json.loads(p.stdout.readline())['result']
def tool(name,args={}):
    r=rpc('tools/call',{'name':name,'arguments':args});assert not r.get('isError'),r;return json.loads(r['content'][0]['text'])
try:
    tools={t['name']:t for t in rpc('tools/list',{})['tools']}
    assert {'inspect_captions','list_local_fonts','propose_captions','inspect_production','draft_storyboard','propose_scene_generation'}<=set(tools)
    assert tools['propose_scene_generation']['inputSchema']['required']==['project','clip_id','kind','direction']
    fonts=tool('list_local_fonts');assert fonts['faces']
    before=tool('inspect_captions',{'project':'test'});assert before['cues']
    proposal=tool('propose_captions',{'project':'test','revision':before['revision'],'action':'style','scope':{'all':True},'style':{'italic':True,'background':'#112233','background_opacity':.8}})['proposal']
    assert tool('inspect_captions',{'project':'test'})['tracks']==before['tracks']
    tool('apply_inspector_edit',{'project':'test','id':proposal['id']});assert all(c['style']['italic'] for c in tool('inspect_captions',{'project':'test'})['cues'])
    tool('reset_inspector_edit',{'project':'test','id':proposal['id']});assert tool('inspect_captions',{'project':'test'})['tracks']==before['tracks']
    board=tool('inspect_production',{'project':'test'});shot=board['board']['scenes'][0]
    proposal=tool('propose_storyboard_action',{'project':'test','revision':board['revision'],'action':'revise','shot_ids':[shot['id']],'fields':{'caption':'A winter morning'}})['proposal']
    tool('apply_inspector_edit',{'project':'test','id':proposal['id']});after=tool('inspect_production',{'project':'test'});assert after['board']['scenes'][0]['caption']=='A winter morning';assert not after['board']['scenes'][0]['approved']
    tool('reset_inspector_edit',{'project':'test','id':proposal['id']});assert tool('inspect_production',{'project':'test'})['board']==board['board']
    print('MCP font catalog, caption scopes/style/apply/reset, storyboard inspection/revision/approval invalidation/reset passed.')
finally:p.terminate();p.wait()

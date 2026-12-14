"""Typed Cast and final-style operations against the isolated fixture."""
import os,json,subprocess,sys
from pathlib import Path
p=subprocess.Popen([sys.executable,str(Path(__file__).resolve().parents[1]/'openmagia_mcp.py')],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,env={**os.environ,'OPENMAGIA_URL':'http://127.0.0.1:18730'})
def tool(name,args):
 p.stdin.write(json.dumps({'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':name,'arguments':args}})+'\n');p.stdin.flush();r=json.loads(p.stdout.readline())['result'];assert not r.get('isError'),r;return json.loads(r['content'][0]['text'])
try:
 before=tool('inspect_production',{'project':'test'});assert before['board']['cast'][0]['character_id']
 proposal=tool('propose_storyboard_action',{'project':'test','revision':before['revision'],'action':'configure','video_style':'sketch'})['proposal']
 assert tool('inspect_production',{'project':'test'})['board']==before['board']
 tool('apply_inspector_edit',{'project':'test','id':proposal['id']});after=tool('inspect_production',{'project':'test'});assert after['board']['video_style']=='sketch';assert not any(s['approved'] for s in after['board']['scenes'])
 tool('reset_inspector_edit',{'project':'test','id':proposal['id']});assert tool('inspect_production',{'project':'test'})['board']==before['board']
 now=tool('inspect_production',{'project':'test'});proposal=tool('propose_storyboard_action',{'project':'test','revision':now['revision'],'action':'assign-character','character_id':before['board']['cast'][0]['id'],'shot_ids':[before['board']['scenes'][0]['id']]})['proposal']
 tool('apply_inspector_edit',{'project':'test','id':proposal['id']});assert len(tool('inspect_production',{'project':'test'})['board']['cast'][0]['shot_ids'])==1
 tool('reset_inspector_edit',{'project':'test','id':proposal['id']});assert len(tool('inspect_production',{'project':'test'})['board']['cast'])==1
 print('MCP final video style, review invalidation, reusable Cast assignment and exact apply/reset passed.')
finally:p.terminate();p.wait()

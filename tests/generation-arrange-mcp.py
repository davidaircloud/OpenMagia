"""Real stdio MCP checks for generation properties, clarification and close gaps."""
import json,os,subprocess,sys,time
from pathlib import Path
p=subprocess.Popen([sys.executable,str(Path(__file__).resolve().parents[1]/'openmagia_mcp.py')],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,env={**os.environ,'OPENMAGIA_URL':'http://127.0.0.1:18730'})
def tool(name,args={}):
 p.stdin.write(json.dumps({'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':name,'arguments':args}})+'\n');p.stdin.flush();r=json.loads(p.stdout.readline())['result'];assert not r.get('isError'),r;return json.loads(r['content'][0]['text'])
try:
 before=tool('inspect_project');tracks=before['tracks'];missing=tool('propose_generation',{'project':'test','revision':before['revision'],'kind':'video','prompt':''});assert missing['needs_details']==['prompt']
 for kind,params in [('image',{'seed':13,'width':512,'height':288}),('video',{'seed':13,'frames':24,'audio_mode':'silent'}),('music',{'seed':13,'lyrics':'[Verse]\nWinter light','instrumental':False,'duration_seconds':30})]:
  current=tool('inspect_project');proposal=tool('propose_generation',{'project':'test','revision':current['revision'],'kind':kind,'prompt':'A cartoon fox in a winter forest' if kind!='music' else 'Gentle winter piano song','params':params})['proposal'];assert tool('inspect_project')['tracks']==tracks
  tool('apply_inspector_edit',{'project':'test','id':proposal['id']})
  for _ in range(120):
   request=tool('inspect_production',{'project':'test'})['requests'][-1]
   if request.get('jobs') and all(j['status']=='ready' for j in request['jobs']):break
   assert request['status']!='failed',request;time.sleep(.1)
  else:raise AssertionError('Generation timeout')
  assert request['kind']==kind and request['params']['seed']==13;assert tool('inspect_project')['tracks']==tracks
 current=tool('inspect_project');picture=next(t for t in current['tracks'] if t['id']=='V1');assert len(picture['clips'])==2
 operations=[{'op':'update','clip_id':picture['clips'][0]['id'],'fields':{'start':3}},{'op':'update','clip_id':picture['clips'][1]['id'],'fields':{'start':10}}]
 tool('apply_edit',{'project':'test','revision':current['revision'],'request_id':'mcp-gap-test','operations':operations});current=tool('inspect_project');proposal=tool('propose_close_gaps',{'project':'test','revision':current['revision']})['proposal'];tool('apply_inspector_edit',{'project':'test','id':proposal['id']});after=tool('inspect_project');assert [c['start'] for c in next(t for t in after['tracks'] if t['id']=='V1')['clips']]==[0,4]
 print('MCP missing-detail response, image/video/music properties and serial completion without timeline insertion, and reviewed close-gaps passed.')
finally:p.terminate();p.wait()

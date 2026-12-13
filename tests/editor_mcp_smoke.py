"""Run against the isolated editor fixture, never a user project."""
import json,subprocess,os,urllib.request
from pathlib import Path
import sys,time
root=str(Path(__file__).resolve().parents[1])
env={**os.environ,'OPENMAGIA_URL':'http://127.0.0.1:18730'}
p=subprocess.Popen([sys.executable,root+'/openmagia_mcp.py'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,env=env)
def call(method,params={}):
    p.stdin.write(json.dumps({'jsonrpc':'2.0','id':1,'method':method,'params':params})+'\n');p.stdin.flush();return json.loads(p.stdout.readline())
def tool(name,args={}):
    result=call('tools/call',{'name':name,'arguments':args})['result'];assert not result.get('isError'),result;return json.loads(result['content'][0]['text'])
print('handshake',call('initialize',{'protocolVersion':'2025-03-26'})['result']['serverInfo'])
state=tool('inspect_project');original_speed=state['tracks'][0]['clips'][0].get('speed');print('search',tool('search_footage',{'query':'hello world'}))
args={'project':state['project'],'revision':state['revision'],'request_id':'mcp-real-fixture-'+str(time.time_ns()),'operations':[{'op':'update','clip_id':'c','fields':{'speed':{'start':.5,'end':2,'from':0,'to':4}}}]}
print('proposal',list(tool('propose_edit',args)))
first=tool('apply_edit',args);second=tool('apply_edit',args);assert first['request_id']==second['request_id'];print('apply idempotency OK')
stale={**args,'request_id':'stale-request'};r=call('tools/call',{'name':'apply_edit','arguments':stale});assert r['result']['isError'];print('stale revision rejected')
request=urllib.request.Request(env['OPENMAGIA_URL']+'/api/undo',data=b'{}',headers={'Content-Type':'application/json'})
with urllib.request.urlopen(request) as r:assert json.load(r)['ok']
assert tool('inspect_project')['tracks'][0]['clips'][0].get('speed')==original_speed;print('undo OK');p.terminate();p.wait()

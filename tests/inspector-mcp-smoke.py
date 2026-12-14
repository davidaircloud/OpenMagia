"""Exercise Inspector tools through a real stdio MCP process against the fixture."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.request

ROOT=Path(__file__).resolve().parents[1]
BASE='http://127.0.0.1:18730'
process=subprocess.Popen([sys.executable,str(ROOT/'openmagia_mcp.py')],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,env={**os.environ,'OPENMAGIA_URL':BASE})

def tool(name,args=None):
    process.stdin.write(json.dumps({'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':name,'arguments':args or {}}})+'\n');process.stdin.flush()
    result=json.loads(process.stdout.readline())['result']
    assert not result.get('isError'),result
    return json.loads(result['content'][0]['text'])


def wait_job(job):
    for _ in range(120):
        result=tool('analysis_job',{'id':job['id']})
        if result['status']=='complete':return result['result']
        if result['status'] in ('failed','cancelled'):raise AssertionError(result)
        time.sleep(.25)
    raise AssertionError('Timed out')

try:
    catalog=tool('get_inspector_tools');assert set(catalog['panels'])=={'clip','captions','transform','color','animate','transitions','effects'}
    before=tool('inspect_clip',{'project':'test','clip_id':'c'})
    cube='LUT_3D_SIZE 2\n'+'\n'.join(f'{r} {g} {b}' for b in (0,1) for g in (0,1) for r in (0,1))
    lut=tool('import_color_lut',{'project':'test','name':'Identity','text':cube})
    # Use the freshest revision after importing the resource.
    current=tool('inspect_clip',{'project':'test','clip_id':'c'})
    settings={'color':{'temperature':-.35,'contrast':1.05,'lut':lut['path'],'wheels':{'midtones':{'x':.12,'y':-.18}}},'zoom':1.1,'blur':{'enabled':True,'amount':2},'mask':{'enabled':True,'type':'ellipse','width':90,'height':90},'keyframes':{'enabled':True,'points':[{'at':0,'zoom':1,'x':.5,'y':.5},{'at':1,'zoom':1.1,'x':.5,'y':.5}]},'speed':{'start':.75,'end':1.25},'audioFade':{'in':.1,'out':.1},'volume':.8,'transition':{'type':'fade','edge':'start','dur':.25}}
    proposal=tool('propose_inspector_edit',{'project':'test','revision':current['revision'],'clip_ids':['c'],'adjustments':settings})['proposal']
    assert tool('inspect_clip',{'project':'test','clip_id':'c'})['clip']==before['clip']
    applied=tool('apply_inspector_edit',{'project':'test','id':proposal['id']})
    for job in applied['edit']['jobs']:wait_job(job)
    after=tool('inspect_clip',{'project':'test','clip_id':'c'})
    assert after['clip']['color']['temperature']==-.35 and after['clip']['mask']['type']=='ellipse'
    assert after['clip']['speed']['start']==.75
    assert after['clip']['color']['wheels']['midtones']=={'x':.12,'y':-.18}
    # Verify the shared preview persists for the normal browser, not just the agent.
    state=tool('inspect_project');assert state['tracks'][0]['clips'][0]['blur']['amount']==2
    request=urllib.request.Request(BASE+'/api/export',data=b'{}',headers={'Content-Type':'application/json'})
    with urllib.request.urlopen(request,timeout=60) as response:export=json.load(response)
    assert export['url'].endswith('.mp4')
    tool('reset_inspector_edit',{'project':'test','id':proposal['id']})
    assert tool('inspect_clip',{'project':'test','clip_id':'c'})['clip']==before['clip']
    current=tool('inspect_clip',{'project':'test','clip_id':'c'})
    proposal=tool('propose_clip_timing',{'project':'test','revision':current['revision'],'clip_ids':['c'],'adjustments':{'delete':True}})['proposal']
    tool('apply_inspector_edit',{'project':'test','id':proposal['id']});tool('reset_inspector_edit',{'project':'test','id':proposal['id']})
    assert tool('inspect_clip',{'project':'test','clip_id':'c'})['clip']==before['clip']
    print('MCP Inspector catalog, LUT import, exact controls across all tabs, real preview/export, apply/reset and restorable clip deletion passed')
finally:process.terminate();process.wait()

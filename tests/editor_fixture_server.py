"""Isolated real-media browser fixture. Never opens user projects."""
import sys,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import server
import os
if os.environ.get("OPENMAGIA_TEST_GUIDED")=="1":server.formatter_available=lambda:False
import tempfile
fixture_directory=tempfile.TemporaryDirectory(prefix='openmagia-editor-')
server.PROJECTS=Path(fixture_directory.name)/'projects'
server.ACTIVE_FILE=Path(fixture_directory.name)/'active.json'
server.PORT=18730
server.PROJECTS.mkdir(parents=True,exist_ok=True)
from tests.test_editor_tools import fixture
project=fixture();project.update(name='Editor verification',canvas={'width':640,'height':360},scenes=[],characters=[])
project['tracks'][0]['name']='Picture'
project['tracks'][0]['clips'][0].update(zoom=1,transition={'type':'cut','dur':0})
folder=server.PROJECTS/'test';(folder/'media').mkdir(parents=True,exist_ok=True)
project['media'][0].update(src='media/source.mp4',hasAudio=True,w=640,h=360,thumb='/media/thumbs/poster.jpg')
import subprocess
source=folder/'media/source.mp4'
if not source.exists():subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=size=640x360:rate=24:duration=4','-f','lavfi','-i','sine=duration=4','-c:v','libx264','-c:a','aac','-shortest',str(source)],check=True)
(folder/'media/thumbs').mkdir(exist_ok=True)
server.nle.make_thumb(source,folder/'media/thumbs/poster.jpg')
if os.environ.get('OPENMAGIA_TEST_GENERATION')=='1':
    project['media'][0]['generation']={'prompt':'A quiet winter forest with drifting snow','params':{'seed':42},'type':'video'}
    project['media'].append({'id':'song','name':'Winter song','kind':'audio','source':'generated','status':'ready','src':'media/source.mp4','duration':4,'hasAudio':True,'w':0,'h':0,'generation':{'type':'music','prompt':'Warm piano with a lead vocal','params':{'lyrics':'[Verse]\nHello, world!','seed':8}},'transcript':{'words':[{'word':'Hello','start':1,'end':1.4},{'word':'world','start':1.5,'end':2}]}})
    project['tracks'].append({'id':'A1','name':'Music','kind':'audio','clips':[{'id':'song-clip','mediaId':'song','start':0,'in':0,'out':4}]})
(folder/'project.json').write_text(json.dumps(project))
server.ACTIVE_FILE.write_text(json.dumps({'slug':'test'}))
print('Ready',flush=True)
server.ThreadingHTTPServer(('127.0.0.1',18730),server.Handler).serve_forever()

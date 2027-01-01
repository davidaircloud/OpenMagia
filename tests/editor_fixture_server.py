"""Isolated real-media browser fixture. Never opens user projects."""
import sys,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import tests  # keeps the real settings out of reach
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
if os.environ.get('OPENMAGIA_TEST_SPEECH')=='1':
    # Real queue and job code with a pretend speech add-on; never touches the user's models.
    import speech_models
    from tests import speech_stand_in
    root=Path(fixture_directory.name).resolve();speech_models.ADDONS=root/'addons'
    server.MODEL_SOURCE_FILE=root/'sources.json';server.MODEL_REGISTRY_FILE=root/'registry.json';server._saved_model_sources={}
    for model in os.environ.get('OPENMAGIA_TEST_SPEECH_MODELS','voxcpm2,qwen3-tts').split(','):
        if model:speech_stand_in.install(speech_models.ADDONS,model,delay=1)
    # The pitch rises steadily, so what is heard tells which moment is playing.
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i',"aevalsrc='0.3*sin(2*PI*(200*t+200*t*t))':s=48000:d=6",str(folder/'media/voice.wav')],check=True)
    project['media'].append({'id':'voice','name':'My voice memo','kind':'audio','source':'imported','status':'ready','src':'media/voice.wav','duration':6,'hasAudio':True,'w':0,'h':0,'transcript':{'words':[{'word':'Hello','start':1,'end':1.4},{'word':'there','start':1.5,'end':2}]}})
    import avatar_models
    from tests import avatar_stand_in
    avatar_models.ADDONS=root/'addons';avatar_stand_in.install(avatar_models.ADDONS,delay=1)
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=c=orange:s=640x640','-frames:v','1',str(folder/'media/portrait.png')],check=True)
    project['media'].append({'id':'portrait','name':'My presenter','kind':'image','source':'imported','status':'ready','src':'media/portrait.png','duration':0,'hasAudio':False,'w':640,'h':640})
    project.setdefault('order',[]);project['tracks'].append({'id':'S1','name':'Audio','kind':'audio','clips':[]})
if os.environ.get('OPENMAGIA_TEST_INSPECTOR')=='1':
    # A generated still and a generated clip, with every model shown as installed.
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=s=1344x768','-frames:v','1',str(folder/'media/still.png')],check=True)
    project['media'].append({'id':'still','name':'Maya portrait','kind':'image','source':'generated','status':'ready','src':'media/still.png','duration':0,'hasAudio':False,'w':1344,'h':768,'generation':{'type':'image','image_model':'h3-image','prompt':'A friendly presenter in soft window light','params':{'width':1344,'height':768,'seed':44,'steps':28}}})
    project['media'][0].update(source='generated',generation={'type':'video','backend':'h3mlx','prompt':'A paper boat crosses a puddle','params':{'width':896,'height':512,'frames':96,'seed':7,'steps':20,'quality':'balanced','audio_mode':'silent'},'reference_media_ids':['still','gone']})
    import qwen_image,h3_image,fast_video
    for module in (qwen_image,h3_image,fast_video):
        module.state=(lambda original:lambda *a,**k:{**original(*a,**k),'ready':True})(module.state)
    server.select_model_source=lambda kind,path,endpoint,model,role,token:chosen.update({kind:model}) or {'ok':True}
    chosen={};active=server.active_image_model
    server.active_image_model=lambda:chosen.get('image_backend','h3-image')
    server.using_fastvideo=lambda:chosen.get('h3_backend')=='fastvideo'
    server.using_h3mlx=lambda:chosen.get('h3_backend','h3mlx')=='h3mlx'
(folder/'project.json').write_text(json.dumps(project))
server.ACTIVE_FILE.write_text(json.dumps({'slug':'test'}))
# Deterministic adapter for production UI tests; never invokes an AI model.
if os.environ.get('OPENMAGIA_TEST_PRODUCTION')=='1':
    import production_service
    import time
    production_service.capabilities=lambda app:{'images':[{'id':'qwen-image','ready':True}],'image_model':'qwen-image','video_ready':True,'music_ready':True,'selected_image':'qwen-image'}
    server.validate_reference_availability=lambda *a:None
    server.validate_references=lambda *a:None
    def fixture_worker(sid,p):
        try:
            with server.lock:
                current=server.load_project_slug(p['slug']);scene=next(s for s in current['scenes'] if s['id']==sid);scene['status']='running';server.save_project(current)
            time.sleep(float(os.environ.get("OPENMAGIA_TEST_JOB_DELAY",".5")))
            kind=scene['generation_type'];suffix={'image':'.png','video':'.mp4','music':'.wav'}[kind];path=folder/'media'/(sid+suffix)
            if kind=='image':cmd=['ffmpeg','-v','error','-f','lavfi','-i','color=c=navy:s='+str((scene.get('image_canvas') or scene['params'])['width'])+'x'+str((scene.get('image_canvas') or scene['params'])['height']),'-frames:v','1',str(path)]
            elif kind=='music':cmd=['ffmpeg','-v','error','-f','lavfi','-i','sine=duration=10',str(path)]
            else:cmd=['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=size=640x360:rate=24:duration='+str(scene['params']['frames']/24),'-c:v','libx264',str(path)]
            subprocess.run(cmd,check=True)
            with server.lock:
                current=server.load_project_slug(p['slug']);scene=next((s for s in current['scenes'] if s['id']==sid),None)
                if scene is None:return
                media=next(m for m in current['media'] if m.get('scene_id')==sid);info=server.nle.probe(path);media.update(src='media/'+path.name,status='ready',duration=info['duration'],w=info['w'],h=info['h'],hasAudio=info['hasAudio']);scene.update(status='ready',mediaId=media['id']);server.save_project(current)
        except Exception as error:
            with server.lock:
                current=server.load_project_slug(p['slug']);scene=next(s for s in current['scenes'] if s['id']==sid);scene.update(status='error',error=str(error));server.save_project(current)
        finally:
            with server.job_lock:
                server.active_job=None;server.pump_queue(server.load_project_slug(p['slug']))
    server.run_job_guarded=fixture_worker
print('Ready',flush=True)
server.ThreadingHTTPServer(('127.0.0.1',18730),server.Handler).serve_forever()

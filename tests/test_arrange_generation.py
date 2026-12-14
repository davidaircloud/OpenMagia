import copy,json,threading,unittest
from types import SimpleNamespace
from unittest.mock import patch
import generation_tools,magia_chat,production_service,server,timeline_arrange
from tests.test_editor_tools import fixture
from tests import test_production_service as production_tests
class Arrange(unittest.TestCase):
 def test_gap_closing_preserves_sources_and_music_and_is_reversible(self):
  p=fixture();p['tracks'][0]['id']='V1';p['tracks'][0]['clips'][0]['start']=2;p['tracks'][0]['clips'].append({'id':'next','mediaId':'m','start':9,'in':0,'out':2})
  p['tracks'].append({'id':'A1','kind':'audio','clips':[{'id':'music','mediaId':'m','start':0,'in':0,'out':4}]});before=copy.deepcopy(p)
  def save(value):p.clear();p.update(copy.deepcopy(value))
  app=SimpleNamespace(lock=threading.RLock(),load_project=lambda:copy.deepcopy(p),save_project=save,push_timeline_undo=lambda *a:None,formatter_available=lambda:False)
  result=timeline_arrange.chat(app,p,'Organize just clips and remove empty spaces.',{});self.assertEqual(p,before);magia_chat.handle(app,'chat-apply',{'project':'test','id':result['proposal']['id']})
  self.assertEqual([c['start'] for c in p['tracks'][0]['clips']],[0,4]);self.assertEqual(p['tracks'][1],before['tracks'][1]);self.assertEqual(p['tracks'][0]['clips'][0]['out'],4)
  magia_chat.handle(app,'chat-reset',{'project':'test','id':result['proposal']['id']});self.assertEqual(p['tracks'],before['tracks'])
 def test_linked_audio_moves_with_its_picture(self):
  p=fixture();p['tracks'][0]['id']='V1';p['tracks'][0]['clips'][0].update(start=2,audioClipId='a');p['tracks'].append({'id':'A1','kind':'audio','clips':[{'id':'a','mediaId':'m','start':2,'in':0,'out':4}]})
  saved=[];app=SimpleNamespace(lock=threading.RLock(),load_project=lambda:p,save_project=lambda value:saved.append(value),push_timeline_undo=lambda *a:None,formatter_available=lambda:False)
  r=timeline_arrange.propose(app,p,{});candidate=magia_chat.DRAFTS[r['proposal']['id']]['after_tracks'];self.assertEqual(candidate[0]['clips'][0]['start'],0);self.assertEqual(candidate[1]['clips'][0]['start'],0)
 def test_linked_audio_prelap_is_not_pushed_before_zero(self):
  p=fixture();p['tracks'][0]['id']='V1';p['tracks'][0]['clips'][0].update(start=3,audioClipId='a');p['tracks'].append({'id':'A1','kind':'audio','clips':[{'id':'a','mediaId':'m','start':0,'in':0,'out':4}]})
  result=timeline_arrange.propose(SimpleNamespace(),p,{});self.assertNotIn('proposal',result);self.assertEqual(p['tracks'][0]['clips'][0]['start'],3)
 def test_navigation_autosave_does_not_expire_an_edit(self):
  import editor_service
  p=fixture();before=editor_service.revision(p);p['ui_layout']={'inspector_tab':'clip'};p['storyboard_draft']={'scenes':[{'prompt':'Unsaved manual draft'}]};self.assertEqual(editor_service.revision(p),before)
  p['tracks'][0]['clips'][0]['start']=1;self.assertNotEqual(editor_service.revision(p),before)
 def test_local_brain_does_not_load_during_heavy_generation(self):
  import magia_connection
  with patch.object(server,'active_job','render'),patch.object(magia_connection,'read',return_value={'mode':'builtin'}),patch.object(magia_connection,'available',return_value=True) as available:
   self.assertFalse(server.magia_model_available());available.assert_not_called()
 def test_local_runner_refuses_a_heavy_slot_race(self):
  import magia_connection
  with patch.object(server,'active_job','render'),patch.object(magia_connection,'read',return_value={'mode':'builtin'}),patch.object(magia_connection,'run') as run:
   with self.assertRaisesRegex(ValueError,'yields'):server.run_magia_model(['model'])
   run.assert_not_called()
 def test_heavy_queues_admit_one_worker(self):
  with patch.object(server,'active_job',None),patch.object(server,'sheet_active','cast'),patch.object(server,'queue',['video']),patch.object(server.threading,'Thread') as worker:
   server.pump_queue({'slug':'test'});worker.assert_not_called()

class Generation(unittest.TestCase):
 setUp=production_tests.Production.setUp
 apply=production_tests.Production.apply
 def test_all_generation_types_prepare_without_starting_and_keep_timeline(self):
  for kind,params in [('image',{'seed':8}),('video',{'frames':48,'audio_mode':'silent'}),('music',{'lyrics':'[Verse]\nWinter light','instrumental':False,'duration_seconds':30})]:
   original=copy.deepcopy(self.p);body={'revision':__import__('editor_service').revision(self.p),'kind':kind,'prompt':'Quiet winter forest','params':params}
   result=generation_tools.propose(self.app,self.p,body);self.assertEqual(self.p,original);self.apply(result['proposal']);request=self.p['productionRequests'][-1];production_service.dispatch(self.app,'test',{'request_id':request['id']});scene=self.p['scenes'][-1];self.assertEqual(scene['generation_type'],kind);self.assertEqual(self.p['tracks'],original['tracks']);self.assertTrue(scene['production_candidate'])
 def test_storyboard_format_and_style_and_missing_brief(self):
  result=production_service.draft(self.app,self.p,'Create a storyboard.',{});self.assertNotIn('proposal',result);self.assertIn('about',result['reply'])
  result=production_service.draft(self.app,self.p,'Plan a 10-second 16:9 cartoon video about a fox in a forest.',{});self.apply(result['proposal']);self.assertEqual(self.p['canvas'],{'width':1280,'height':720});self.assertEqual(self.p['productionBoard']['video_style'],'original')
  r=production_service.prepare(self.app,self.p,{'action':'previews'});self.apply(r['proposal']);request=self.p['productionRequests'][-1];production_service.dispatch(self.app,'test',{'request_id':request['id']});scene=self.p['scenes'][-1];self.assertEqual((scene['params']['width'],scene['params']['height']),(512,288));self.assertNotIn('Photorealistic',scene['style_profile'].get('prompt',''))
 def test_music_video_uses_lyrics_context_and_reviews_song_trimming(self):
  self.p['media'][0].update(kind='audio',duration=20,generation={'prompt':'Quiet piano','params':{'lyrics':'A fox beneath the winter stars'}});self.p['tracks']=[{'id':'V1','kind':'video','clips':[]},{'id':'A1','kind':'audio','clips':[{'id':'song','mediaId':'m','start':0,'in':0,'out':20}]}]
  result=production_service.draft(self.app,self.p,'Plan a 10-second video for my existing music.',{'selected_clip_id':'song'});self.apply(result['proposal']);self.assertIn('winter stars',self.p['productionBoard']['scenes'][0]['prompt'])
  result=production_service.prepare(self.app,self.p,{'action':'approve','text_only':True});self.apply(result['proposal']);result=production_service.prepare(self.app,self.p,{'action':'produce'});self.apply(result['proposal']);request=self.p['productionRequests'][-1];production_service.dispatch(self.app,'test',{'request_id':request['id']});production_tests.Production.finish(self,self.p['productionRequests'][-1])
  result=production_service.use(self.app,self.p,{'request_id':request['id']});self.assertEqual(self.p['tracks'][1]['clips'][0]['out'],20);self.apply(result['proposal']);self.assertEqual(self.p['tracks'][1]['clips'][0]['out'],10);self.assertEqual(self.p['media'][0]['duration'],20)
 def test_missing_generation_direction_does_not_queue(self):
  result=generation_tools.propose(self.app,self.p,{'revision':__import__('editor_service').revision(self.p),'kind':'video','prompt':''});self.assertIn('needs_details',result);self.assertFalse(self.queue)


class NativeCanvas(unittest.TestCase):
 @unittest.skipUnless(__import__('shutil').which('ffmpeg'),'FFmpeg required')
 def test_generated_image_is_delivered_on_exact_canvas(self):
  import tempfile,subprocess,nle
  from pathlib import Path
  with tempfile.TemporaryDirectory() as temp:
   path=Path(temp)/'preview.png';subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=size=640x640','-frames:v','1',str(path)],check=True)
   production_service.normalise_generated_image(SimpleNamespace(nle=nle),{'image_canvas':{'width':512,'height':288}},path);info=nle.probe(path);self.assertEqual((info['w'],info['h']),(512,288))

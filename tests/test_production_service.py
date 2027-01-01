import copy
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import captions
import editor_service
import magia_chat
import production_service as production
import server
from tests.test_editor_tools import fixture

class Production(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name);binary=self.root/'h3';binary.touch()
        self.p=fixture();self.p.update(canvas={'width':640,'height':360},name='Production test',scenes=[],order=[],characters=[])
        self.original=copy.deepcopy(self.p);self.queue=[];self.pumped=[]
        def save(p):self.p=copy.deepcopy(p)
        self.app=SimpleNamespace(lock=threading.RLock(),job_lock=threading.RLock(),load_project=lambda:copy.deepcopy(self.p),load_project_slug=lambda slug:copy.deepcopy(self.p),save_project=save,proj_dir=lambda slug:self.root,push_timeline_undo=lambda p,**kw:None,formatter_available=lambda:False,make_magia_storyboard=lambda body,p,use_ai:server.make_magia_storyboard(body,p,False),IMAGE_MODULES={'qwen-image':SimpleNamespace(state=lambda:{'ready':True})},active_image_model=lambda:'qwen-image',H3_BIN=str(binary),H3_MODEL=str(self.root),partition_ready=lambda *a:True,yue_music_state=lambda:{'ready':True},default_params=server.default_params,clamp_generation_params=server.clamp_generation_params,scene_all_references=lambda *a:[],validate_reference_availability=lambda *a:None,validate_references=lambda *a:None,repair_generation_placeholders=server.repair_generation_placeholders,pump_queue=lambda p:self.pumped.append(p),queue=self.queue,active_job=None,media_url=lambda m:'/media/'+Path(m.get('src','')).name)
        magia_chat.DRAFTS.clear()
    def apply(self,proposal):
        with patch.object(production,'launch'):
            return magia_chat.handle(self.app,'chat-apply',{'project':'test','id':proposal['id']})
    def plan(self):
        r=production.draft(self.app,self.p,'Plan a 10-second social story about a winter forest with captions and ambient music.',{})
        self.apply(r['proposal']);return self.p['productionBoard']
    def finish(self,request):
        for sid in request['scene_ids']:
            s=next(s for s in self.p['scenes'] if s['id']==sid);m=next(m for m in self.p['media'] if m.get('scene_id')==sid);m.update(status='ready',src='media/'+sid+('.png' if s['generation_type']=='image' else '.mp4'),duration=5 if s['generation_type']!='music' else 30);s.update(status='ready',mediaId=m['id'])
    def test_outdated_preview_exposes_text_approval_and_applies_current_revision(self):
        self.plan()
        r=production.prepare(self.app,self.p,{'action':'previews'});self.apply(r['proposal'])
        request=self.p['productionRequests'][-1];production.dispatch(self.app,'test',{'request_id':request['id']});self.finish(self.p['productionRequests'][-1])
        shot=self.p['productionBoard']['scenes'][0]
        self.assertTrue(production.view(self.app,self.p)['board']['scenes'][0]['preview_current'])
        r=production.prepare(self.app,self.p,{'action':'revise','shot_ids':[shot['id']],'fields':{'prompt':'Alberto joins the walk.'}});self.apply(r['proposal'])
        shown=production.view(self.app,self.p)['board']['scenes'][0]
        self.assertEqual(shown['preview_status'],'ready');self.assertFalse(shown['preview_current'])
        with self.assertRaisesRegex(ValueError,'current image'):production.prepare(self.app,self.p,{'action':'approve','shot_ids':[shot['id']]})
        r=production.prepare(self.app,self.p,{'action':'approve','shot_ids':[shot['id']],'text_only':not shown['preview_current']});self.apply(r['proposal'])
        self.assertTrue(production.view(self.app,self.p)['board']['scenes'][0]['approved'])

    def test_approved_preview_and_cast_survive_render_overrides_to_backend_inputs(self):
        self.plan()
        for shot in self.p['productionBoard']['scenes']:
            shot['character_ids']=['alberto']
            shot['character_reference_ids']={'alberto':['cast-image']}
        self.p['characters']=[{'id':'alberto','name':'Alberto','description':'Human-sized ant','images':['cast-image']}]
        self.p['media'].append({'id':'cast-image','kind':'image','src':'media/cast.png','status':'ready'})
        result=production.prepare(self.app,self.p,{'action':'previews'});self.apply(result['proposal'])
        production.dispatch(self.app,'test',{'request_id':self.p['productionRequests'][-1]['id']});self.finish(self.p['productionRequests'][-1])
        result=production.prepare(self.app,self.p,{'action':'approve'});self.apply(result['proposal'])
        shots=self.p['productionBoard']['scenes']
        overrides=[{'id':shot['id'],'prompt':shot['prompt'],'frames':120,'character_ids':shot['character_ids'],'character_reference_ids':shot['character_reference_ids'],'reference_media_ids':[]} for shot in shots]
        result=production.prepare(self.app,self.p,{'action':'produce','output':{'aspect':'16:9'},'render_scenes':overrides});self.apply(result['proposal'])
        production.dispatch(self.app,'test',{'request_id':self.p['productionRequests'][-1]['id']})
        for shot,scene in zip(shots,self.p['scenes'][-2:]):
            preview=shot['approved_preview_media_id']
            self.assertIn(preview,scene['reference_media_ids'])
            self.assertEqual(scene['character_reference_ids'],{'alberto':['cast-image']})
            self.assertIsNone(scene['source_media_id'])
            with patch.object(server,'abs_media',side_effect=lambda p,m:self.root/m['src']):
                refs=server.scene_all_references(scene,self.p)
            args=server.h3_reference_args(refs)
            self.assertEqual(args.count('--ref-image'),2)
            self.assertEqual(args[1],str(self.root/'media/cast.png'))
            self.assertIn('composition, environment, palette and staging',scene['prompt'])

    def test_legacy_stale_preview_cannot_silently_disappear_at_production(self):
        self.plan()
        result=production.prepare(self.app,self.p,{'action':'previews'});self.apply(result['proposal'])
        production.dispatch(self.app,'test',{'request_id':self.p['productionRequests'][-1]['id']});self.finish(self.p['productionRequests'][-1])
        result=production.prepare(self.app,self.p,{'action':'approve'});self.apply(result['proposal'])
        for shot in self.p['productionBoard']['scenes']:
            shot['prompt']='A revised action that has no current preview.'
            shot['approved_hash']=production.shot_hash(shot)
        with self.assertRaisesRegex(ValueError,'preview is stale'):
            production.prepare(self.app,self.p,{'action':'produce'})

    def test_character_rewrite_rejects_replacing_walk_with_previous_scene(self):
        import production_cast
        first={'id':'one','prompt':'The ant stops to admire the CN Tower. The camera zooms in on its face. It remains motionless, captivated by the sight.'}
        second={'id':'two','prompt':'The ant walks toward the tower entrance, joining a group of human tourists. The camera tracks its steps through the crowd.'}
        with self.assertRaisesRegex(ValueError,'repeated another scene'):
            production_cast.validate_scene_rewrite(second,first['prompt']+' Alberto twitches his antennae.',[first,second])
        production_cast.validate_scene_rewrite(second,second['prompt'].replace('The ant','Alberto, the ant'),[first,second])

    def test_video_dispatch_includes_background_motion_and_preserves_actions(self):
        self.plan()
        shots=self.p['productionBoard']['scenes']
        shots[0]['prompt']='Alberto walks along the street past human tourists.'
        shots[1]['prompt']='Alberto approaches the tower entrance and joins the queue.'
        result=production.prepare(self.app,self.p,{'action':'approve','text_only':True});self.apply(result['proposal'])
        result=production.prepare(self.app,self.p,{'action':'produce'});self.apply(result['proposal'])
        request=self.p['productionRequests'][-1]
        production.dispatch(self.app,'test',{'request_id':request['id']})
        videos=[s for s in self.p['scenes'] if s.get('generation_type')=='video']
        self.assertEqual(len(videos),2)
        for scene,shot in zip(videos,shots):
            self.assertIn(shot['prompt'],scene['prompt'])
            self.assertIn('Add nothing that is not described',scene['prompt']);self.assertNotRegex(scene['prompt'],'people, traffic|buildings')
            self.assertEqual(scene['prompt'],scene['refined_prompt'])

    def test_unapprove_does_not_validate_changed_preview_format(self):
        board=self.plan()
        result=production.prepare(self.app,self.p,{'action':'approve','text_only':True})
        self.apply(result['proposal'])
        self.p['canvas']={'width':720,'height':1280}
        shot=self.p['productionBoard']['scenes'][0]
        result=production.prepare(self.app,self.p,{'action':'unapprove','shot_ids':[shot['id']]})
        self.apply(result['proposal'])
        self.assertIsNone(self.p['productionBoard']['scenes'][0]['approved_hash'])
        self.assertTrue(self.p['productionBoard']['scenes'][1]['approved_hash'])

    def test_plan_is_reviewable_and_has_no_generation_side_effects(self):
        r=production.draft(self.app,self.p,'Plan a 10-second social story about a winter forest with captions.',{});self.assertIn('proposal',r);self.assertEqual(self.p,self.original);self.assertEqual(self.queue,[])
    def test_preview_approval_production_and_placement(self):
        board=self.plan();r=production.prepare(self.app,self.p,{'action':'previews'});self.assertFalse(self.queue);self.apply(r['proposal']);request=self.p['productionRequests'][-1]
        production.dispatch(self.app,'test',{'request_id':request['id']});request=self.p['productionRequests'][-1]
        self.assertEqual(len(request['scene_ids']),2);self.assertEqual(self.p['tracks'],self.original['tracks']);self.finish(request)
        r=production.prepare(self.app,self.p,{'action':'approve','shot_ids':[s['id'] for s in board['scenes']]});self.apply(r['proposal'])
        r=production.prepare(self.app,self.p,{'action':'produce','include_music':True});self.apply(r['proposal']);request=self.p['productionRequests'][-1];production.dispatch(self.app,'test',{'request_id':request['id']});request=self.p['productionRequests'][-1]
        self.assertEqual(len(request['scene_ids']),3);self.assertEqual(self.p['tracks'],self.original['tracks']);self.finish(request)
        r=production.use(self.app,self.p,{'request_id':request['id']});self.assertEqual(self.p['tracks'],self.original['tracks']);self.apply(r['proposal'])
        self.assertEqual(len(self.p['tracks'][0]['clips']),3);self.assertTrue(self.p['captionTracks']);self.assertTrue(any(t.get('name')=='Storyboard soundtrack' for t in self.p['tracks']))
    def test_approval_is_invalidated_by_scene_revision(self):
        board=self.plan();r=production.prepare(self.app,self.p,{'action':'approve','text_only':True});self.apply(r['proposal']);shot=self.p['productionBoard']['scenes'][0]
        r=production.prepare(self.app,self.p,{'action':'revise','shot_ids':[shot['id']],'fields':{'prompt':'A different scene'}});self.apply(r['proposal']);self.assertIsNone(self.p['productionBoard']['scenes'][0]['approved_hash'])
        with self.assertRaisesRegex(ValueError,'approve'):production.prepare(self.app,self.p,{'action':'produce'})
    def test_missing_models_are_explicit_and_do_not_queue(self):
        self.plan();self.app.IMAGE_MODULES={};self.app.H3_BIN=str(self.root/'missing')
        with self.assertRaisesRegex(ValueError,'Install an image model'):production.prepare(self.app,self.p,{'action':'previews'})
        self.assertFalse(self.queue)
    def test_repeated_dispatch_does_not_duplicate_jobs(self):
        self.plan();r=production.prepare(self.app,self.p,{'action':'previews'});self.apply(r['proposal']);identifier=self.p['productionRequests'][-1]['id']
        production.dispatch(self.app,'test',{'request_id':identifier});count=len(self.p['scenes']);production.dispatch(self.app,'test',{'request_id':identifier});self.assertEqual(len(self.p['scenes']),count)
    def test_source_handles_extend_with_reviewed_ripple_without_generation(self):
        self.p['media'][0]['duration']=8;self.p['tracks'][0]['clips'].append({'id':'next','mediaId':'m','in':0,'out':2,'start':4})
        r=production.generate_take(self.app,self.p,{'clip_id':'c','kind':'extend','direction':'Extend this clip 2 seconds','seconds':2});self.assertFalse(r['proposal']['production']);self.apply(r['proposal']);self.assertEqual(self.p['tracks'][0]['clips'][0]['out'],6);self.assertEqual(self.p['tracks'][0]['clips'][1]['start'],6);self.assertEqual(self.queue,[])
    def test_generation_is_candidate_and_rejects_stale_replacement(self):
        r=production.generate_take(self.app,self.p,{'clip_id':'c','kind':'regenerate','direction':'Make it nighttime','seconds':4});self.apply(r['proposal']);request=self.p['productionRequests'][-1]
        request['scene_ids']=['candidate'];self.p['scenes'].append({'id':'candidate','status':'ready','mediaId':'new','generation_type':'video','production':{'request_id':request['id']}});self.p['media'].append({'id':'new','kind':'video','duration':4,'src':'media/new.mp4'})
        self.p['tracks'][0]['clips'][0]['zoom']=1.5
        with self.assertRaisesRegex(ValueError,'edited during generation'):production.use_take(self.app,self.p,{},request)
        self.assertEqual(self.p['tracks'][0]['clips'][0]['mediaId'],'m')
    def test_candidate_dispatch_without_storyboard_preserves_original(self):
        self.app.nle=SimpleNamespace(extract_frame=lambda *a:True);self.app.abs_media=lambda *a:self.root/'source.mp4'
        def add(p,path,*args):
            m={'id':'anchor','kind':'image','src':'media/anchor.png'};p['media'].append(m);return m
        self.app.add_media=add
        r=production.generate_take(self.app,self.p,{'clip_id':'c','kind':'extend','force_generation':True,'direction':'Continue gently','seconds':2});self.apply(r['proposal']);request=self.p['productionRequests'][-1]
        production.dispatch(self.app,'test',{'request_id':request['id']})
        self.assertEqual(self.p['tracks'],self.original['tracks']);scene=self.p['scenes'][0];self.assertEqual(scene['source_media_id'],'anchor');self.assertTrue(scene['production_candidate'])
    def test_cancel_pending_candidates_keeps_ready_sources(self):
        self.p['scenes']=[{'id':'queued','status':'queued','production':{'request_id':'r'}},{'id':'ready','status':'ready','production':{'request_id':'r'}}]
        self.p['order']=['queued','ready'];self.p['media'].extend([{'id':'pending','scene_id':'queued'},{'id':'result','scene_id':'ready'}]);self.queue.extend(['queued','unrelated'])
        production.cancel_scenes(self.app,'test',{'r'})
        self.assertEqual(self.queue,['unrelated']);self.assertEqual([s['id'] for s in self.p['scenes']],['ready']);self.assertTrue(any(m['id']=='result' for m in self.p['media']))
    def test_music_visual_plan_keeps_saved_song_and_no_new_soundtrack(self):
        self.p['media'][0].update(kind='audio',generation={'prompt':'Quiet winter piano'});self.p['tracks'][0]['kind']='audio'
        result=production.draft(self.app,self.p,'Plan a 10-second video for my existing music. Keep the current song.',{'selected_clip_id':'c'})
        self.assertEqual(result['proposal']['workspace'],'storyboard');self.apply(result['proposal']);board=self.p['productionBoard']
        self.assertEqual(board['existing_music_clip_id'],'c');self.assertEqual(board['music_brief'],'');self.assertIn('Quiet winter piano',board['scenes'][0]['prompt'])
        edits=magia_chat.handle(self.app,'chat-edits',{'project':'test','workspace':'timeline'});self.assertEqual(edits['edits'],[])
        edits=magia_chat.handle(self.app,'chat-edits',{'project':'test','workspace':'storyboard'});self.assertEqual(len(edits['edits']),1)

    def test_reset_all_is_limited_to_its_workspace(self):
        self.plan();candidate=copy.deepcopy(self.p);candidate['tracks'][0]['clips'][0]['zoom']=1.2
        proposal=magia_chat.store_candidate(self.p,candidate,[{'clip':'Picture','changes':['Zoom']}],'Zoom');self.apply(proposal)
        magia_chat.handle(self.app,'chat-reset',{'project':'test','all':True,'workspace':'storyboard'})
        self.assertNotIn('productionBoard',self.p);self.assertEqual(self.p['tracks'][0]['clips'][0]['zoom'],1.2)

    def test_character_reference_is_reviewed_then_reused_across_scenes(self):
        self.plan();r=production.prepare(self.app,self.p,{'action':'add-character','name':'Jason','description':'Short dark hair, green coat'});self.apply(r['proposal'])
        character=self.p['productionBoard']['cast'][0]
        with self.assertRaisesRegex(ValueError,'character references'):production.prepare(self.app,self.p,{'action':'previews'})
        r=production.prepare(self.app,self.p,{'action':'characters','character_id':character['id']});self.apply(r['proposal']);request=self.p['productionRequests'][-1];production.dispatch(self.app,'test',{'request_id':request['id']});request=self.p['productionRequests'][-1];self.finish(request)
        self.assertEqual(self.p['characters'],[])
        r=production.prepare(self.app,self.p,{'action':'approve-character','character_id':character['id']});self.apply(r['proposal']);saved=self.p['characters'][0]
        for shot in self.p['productionBoard']['scenes']:
            self.assertIn(saved['id'],shot['character_ids']);self.assertEqual(shot['character_reference_ids'][saved['id']],saved['images'])
        r=production.prepare(self.app,self.p,{'action':'previews'});self.apply(r['proposal']);request=self.p['productionRequests'][-1];production.dispatch(self.app,'test',{'request_id':request['id']})
        for scene in self.p['scenes'][-2:]:
            self.assertEqual(scene['character_reference_ids'][saved['id']],saved['images'])
            reference=self.root/'character.png';reference.touch()
            with patch.object(server,'abs_media',return_value=reference):self.assertEqual(server.scene_characters(scene,self.p)[0]['name'],'Jason')
        r=production.prepare(self.app,self.p,{'action':'assign-character','character_id':character['id'],'shot_ids':[self.p['productionBoard']['scenes'][0]['id']]});self.apply(r['proposal']);self.assertEqual(self.p['productionBoard']['scenes'][1]['character_ids'],[])
    def test_sketch_preview_does_not_force_a_sketch_video(self):
        self.plan()
        for shot in self.p['productionBoard']['scenes']:shot['preview_style']='sketch'
        r=production.prepare(self.app,self.p,{'action':'previews'});self.apply(r['proposal']);request=self.p['productionRequests'][-1];production.dispatch(self.app,'test',{'request_id':request['id']});self.finish(self.p['productionRequests'][-1])
        r=production.prepare(self.app,self.p,{'action':'approve'});self.apply(r['proposal']);r=production.prepare(self.app,self.p,{'action':'produce'});self.apply(r['proposal']);request=self.p['productionRequests'][-1];production.dispatch(self.app,'test',{'request_id':request['id']})
        for scene in self.p['scenes'][-2:]:
            self.assertIsNone(scene['source_media_id']);self.assertTrue(scene['reference_media_ids']);self.assertIn('scene and project visual style',scene['prompt']);self.assertNotIn('Photorealistic live-action',scene['prompt'])
    def test_final_style_change_keeps_scene_approvals(self):
        self.plan();r=production.prepare(self.app,self.p,{'action':'approve','text_only':True});self.apply(r['proposal']);r=production.prepare(self.app,self.p,{'action':'configure','video_style':'sketch'});self.apply(r['proposal'])
        self.assertTrue(all(s['video_style']=='sketch' and production.approved(s) for s in self.p['productionBoard']['scenes']))
        production.prepare(self.app,self.p,{'action':'produce'})
        r=production.prepare(self.app,self.p,{'action':'revise','shot_ids':[self.p['productionBoard']['scenes'][0]['id']],'fields':{'prompt':'Something else'}});self.apply(r['proposal'])
        with self.assertRaisesRegex(ValueError,'approve'):production.prepare(self.app,self.p,{'action':'produce'})

    def test_approvals_made_before_the_hash_change_still_count(self):
        self.plan()
        for shot in self.p['productionBoard']['scenes']:shot['approved_hash']=production.legacy_shot_hash(shot)
        self.assertTrue(all(production.view(self.app,self.p)['board']['scenes'][i]['approved'] for i in range(2)))

    def test_sibling_suggestions_on_one_revision_all_apply(self):
        self.plan();shots=self.p['productionBoard']['scenes']
        first=production.prepare(self.app,self.p,{'action':'approve','shot_ids':[shots[0]['id']],'text_only':True})['proposal']
        second=production.prepare(self.app,self.p,{'action':'approve','shot_ids':[shots[1]['id']],'text_only':True})['proposal']
        for proposal in (first,second):magia_chat.remember_replay(proposal['id'],'production-propose',{'project':'test','action':'approve','shot_ids':[shots[(proposal is second)]['id']],'text_only':True})
        self.apply(first);result=self.apply(second)
        self.assertTrue(result['rebased']);self.assertTrue(all(production.approved(s) for s in self.p['productionBoard']['scenes']))

    def test_stale_suggestion_without_replay_names_the_current_revision(self):
        self.plan();shots=self.p['productionBoard']['scenes']
        first=production.prepare(self.app,self.p,{'action':'approve','shot_ids':[shots[0]['id']],'text_only':True})['proposal']
        second=production.prepare(self.app,self.p,{'action':'approve','shot_ids':[shots[1]['id']],'text_only':True})['proposal']
        self.apply(first)
        with self.assertRaisesRegex(ValueError,'current revision '+editor_service.revision(self.p)):self.apply(second)
        listed=magia_chat.handle(self.app,'chat-pending',{'project':'test'})['suggestions']
        self.assertEqual([(row['id'],row['stale']) for row in listed],[(second['id'],True)])
        self.assertEqual(magia_chat.handle(self.app,'chat-dismiss',{'project':'test','id':second['id']})['dismissed'],[second['id']])
        with self.assertRaisesRegex(ValueError,'dismissed'):self.apply(second)

    def test_changed_sibling_is_refreshed_for_review_not_applied(self):
        self.plan()
        first=production.prepare(self.app,self.p,{'action':'add-scene','prompt':'A fox'})['proposal']
        second=production.prepare(self.app,self.p,{'action':'add-scene','prompt':'An owl'})['proposal']
        magia_chat.remember_replay(second['id'],'production-propose',{'project':'test','action':'add-scene','prompt':'An owl'})
        self.apply(first)
        with self.assertRaisesRegex(ValueError,'refreshed suggestion'):self.apply(second)
        self.assertEqual(len(self.p['productionBoard']['scenes']),3)

    def motion_app(self):
        import huashu_motion
        templates=[{'id':key,'name':key,'width':1920,'height':1080,'duration':None,'fields':[{'id':'title'}]} for key in ('kinetic-type','whiteboard','kurzgesagt','blank')]
        self.enqueued=[]
        patcher=patch.object(huashu_motion,'templates',return_value=templates);patcher.start();self.addCleanup(patcher.stop)
        self.app.motion_engine_state=lambda:{'ready':True};self.app.huashu_motion=huashu_motion;self.app.FPS=24
        self.app.new_motion_scene=server.new_motion_scene;self.app.enqueue_motion=lambda sid,slug:self.enqueued.append(sid)

    def test_motion_storyboard_keeps_scene_budget_and_needs_no_previews(self):
        self.motion_app()
        r=production.draft(self.app,self.p,'Promo for OpenMagia, 24 seconds, 3 scenes',{'engine':'huashu-motion'});self.apply(r['proposal'])
        board=self.p['productionBoard'];self.assertEqual(board['engine'],'huashu-motion')
        self.assertEqual([s['seconds'] for s in board['scenes']],[8,8,8])
        self.assertTrue(all(s['motion']['template'] in ('kinetic-type','whiteboard','kurzgesagt','blank') for s in board['scenes']))
        with self.assertRaisesRegex(ValueError,'no image previews'):production.prepare(self.app,self.p,{'action':'previews'})
        r=production.prepare(self.app,self.p,{'action':'approve'});self.apply(r['proposal'])
        r=production.prepare(self.app,self.p,{'action':'produce'});self.assertIn('Huashu Motion',r['proposal']['summary'][0]['changes'][0]);self.apply(r['proposal'])
        production.dispatch(self.app,'test',{'request_id':self.p['productionRequests'][-1]['id']})
        films=[s for s in self.p['scenes'] if s.get('video_model')=='huashu-motion']
        self.assertEqual(len(films),3);self.assertEqual(self.enqueued,[s['id'] for s in films])
        self.assertTrue(all(s['production_candidate'] and s['production']['shot_id'] for s in films))
        self.assertEqual([s['video_scene_id'] for s in self.p['productionBoard']['scenes']],[s['id'] for s in films])
        self.assertEqual(self.queue,[])

    def test_switching_a_board_to_motion_keeps_approvals(self):
        self.motion_app();self.plan()
        r=production.prepare(self.app,self.p,{'action':'approve','text_only':True});self.apply(r['proposal'])
        r=production.prepare(self.app,self.p,{'action':'configure','engine':'huashu-motion'});self.apply(r['proposal'])
        self.assertTrue(all(production.approved(s) and s['motion'] for s in self.p['productionBoard']['scenes']))

    def test_planner_honours_a_scene_count(self):
        result=server.make_magia_storyboard({'idea':'A fox crosses a river','duration_seconds':24,'scene_count':3},self.p,False)
        self.assertEqual([s['duration_seconds'] for s in result['scenes']],[8,8,8])
        with self.assertRaisesRegex(ValueError,'at most 30 seconds'):server.make_magia_storyboard({'idea':'x','duration_seconds':40,'scene_count':2},self.p,False)

    def test_suggesting_existing_cast_explains_no_new_characters(self):
        import production_cast
        self.plan()
        self.p['productionBoard']['cast']=[{'id':'alberto','name':'Alberto','description':'An ant','shot_ids':[s['id'] for s in self.p['productionBoard']['scenes']]}]
        with patch.object(production_cast,'suggest',return_value=[{'name':'Alberto','description':'An ant','scene_numbers':[1,2]}]):
            with self.assertRaisesRegex(ValueError,'already in this storyboard'):
                production.prepare(self.app,self.p,{'action':'suggest-characters'})
        self.assertEqual(len(self.p['productionBoard']['cast']),1)

    def test_character_suggestions_reject_schema_placeholders(self):
        import production_cast,json
        board={'scenes':[{'prompt':'Jason, a man in a green coat, meets Sarah, a woman with red hair.'},{'prompt':'Jason and Sarah walk in the park.'}]}
        self.app.magia_model_available=lambda:True;self.app.FORMATTER_BIN='model';self.app.FORMATTER_MODEL='weights';self.app.run_formatter_command=lambda *a,**kw:None;self.app.run_magia_model=lambda *a,**kw:SimpleNamespace(returncode=0,stdout=json.dumps({'characters':[{'name':'...','description':'template','scene_numbers':[1,2]}]}))
        rows=production_cast.suggest(self.app,board);self.assertEqual({r['name'] for r in rows},{'Jason','Sarah'});self.assertIn('green coat',next(r for r in rows if r['name']=='Jason')['description'])
    def test_final_style_keeps_current_preview_available_for_reapproval(self):
        self.plan();r=production.prepare(self.app,self.p,{'action':'previews'});self.apply(r['proposal']);request=self.p['productionRequests'][-1];production.dispatch(self.app,'test',{'request_id':request['id']});self.finish(self.p['productionRequests'][-1])
        r=production.prepare(self.app,self.p,{'action':'configure','video_style':'sketch'});self.apply(r['proposal']);r=production.prepare(self.app,self.p,{'action':'approve'});self.apply(r['proposal']);self.assertTrue(all(s['approved_hash'] for s in self.p['productionBoard']['scenes']))

    def test_legacy_board_requires_an_explicit_final_look(self):
        self.plan();self.p['productionBoard'].pop('video_style')
        with self.assertRaisesRegex(ValueError,'final video style'):production.prepare(self.app,self.p,{'action':'produce'})

    def test_caption_style_is_carried_by_storyboard(self):
        self.plan();result=production.chat(self.app,self.p,'Make all captions bold with a black background.',{'workspace':'storyboard'});self.apply(result['proposal']);self.assertTrue(self.p['productionBoard']['scenes'][0]['caption_style']['bold'])

if __name__=='__main__':unittest.main()

import copy
import json
import math
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import inspector_tools as tools
import magia_chat
import openmagia_mcp
from tests import test_magia_chat as helpers
import editor_service


class InspectorTools(unittest.TestCase):
    setUp=helpers.ChatEdits.setUp
    chat=helpers.ChatEdits.chat
    apply=helpers.ChatEdits.apply
    reset=helpers.ChatEdits.reset
    def propose(self,adjustments):
        return tools.propose(self.app,{'project':'test','revision':editor_service.revision(self.project),'clip_ids':['c'],'adjustments':adjustments})['proposal']

    def test_all_effect_panels_propose_apply_and_reset_exact_values(self):
        original=copy.deepcopy(self.project['tracks'])
        settings={'in':.5,'out':3.5,'start':1,'zoom':1.2,'position':{'x':10,'y':-5},'color':{'temperature':-.4,'exposure':-.15,'contrast':1.1,'saturation':.8},'speed':{'start':.5,'end':1.5},'blur':{'enabled':True,'amount':6},'mask':{'enabled':True,'type':'circle','width':60,'height':60},'audioFade':{'in':.1,'out':.3},'volume':.7,'audioProcessing':{'voice':True,'denoise':True,'compress':True,'loudness':True,'target_lufs':-16,'true_peak':-1},'keyframes':{'enabled':True,'points':[{'at':0,'zoom':1,'x':.5,'y':.5},{'at':1,'zoom':1.15,'x':.6,'y':.4}]},'transition':{'type':'wipe','edge':'end','dur':.4},'subtitles':True}
        proposal=self.propose(settings);self.assertEqual(self.project['tracks'],original)
        self.apply(proposal);clip=self.project['tracks'][0]['clips'][0]
        self.assertEqual(clip['color']['temperature'],-.4);self.assertEqual(clip['mask']['type'],'circle');self.assertEqual(clip['position'],{'x':10,'y':-5});self.assertEqual(clip['speed']['from'],.5);self.assertEqual(clip['transition']['items'][0]['type'],'wipe')
        self.reset(proposal['id']);self.assertEqual(self.project['tracks'],original)

    def test_grade_merges_and_retains_input_luts(self):
        self.project['tracks'][0]['clips'][0]['color']={'input':'log','input_lut':'media/luts/'+'a'*64+'.cube','lut':'media/luts/'+'b'*64+'.cube','exposure':.4}
        proposal=self.propose({'color':{'temperature':-.3}});self.apply(proposal)
        color=self.project['tracks'][0]['clips'][0]['color'];self.assertEqual(color['exposure'],.4);self.assertEqual(color['input'],'log');self.assertEqual(color['temperature'],-.3)

    def test_bad_model_values_are_rejected_without_partial_changes(self):
        before=copy.deepcopy(self.project)
        for settings in ({'color':{'temperature':2}},{'zoom':float('nan')},{'speed':{'start':0}},{'blur':{'amount':80}},{'mask':{'type':'alien'}},{'unknown':True},{'subtitles':'yes'},{'color':{'lut':'../../outside.cube'}}):
            with self.assertRaises(ValueError):self.propose(settings)
            self.assertEqual(self.project,before)

    def test_animation_toggle_and_layers(self):
        proposal=self.propose({'keyframes':{'enabled':False}});self.apply(proposal);self.assertFalse(self.project['tracks'][0]['clips'][0]['keyframes']['enabled']);self.reset(proposal['id'])
        points=[{'at':0,'zoom':1,'x':.5,'y':.5},{'at':1,'zoom':1.2,'x':.5,'y':.5}]
        proposal=self.propose({'transformLayers':[{'name':'Push in','keyframes':{'points':points}}]});self.apply(proposal);self.assertTrue(self.project['tracks'][0]['clips'][0]['transformLayers'][0]['id'])
        with self.assertRaises(ValueError):self.propose({'keyframes':{'points':list(reversed(points))}})

    def test_transition_append_clear_and_duration_bounds(self):
        original={'items':[{'id':'manual','type':'fade','edge':'start','dur':.2}]};self.project['tracks'][0]['clips'][0]['transition']=copy.deepcopy(original)
        proposal=self.propose({'transition':{'type':'dissolve','edge':'end','dur':.4}});self.apply(proposal);self.assertEqual(len(self.project['tracks'][0]['clips'][0]['transition']['items']),2);self.reset(proposal['id'])
        proposal=self.propose({'transition':{'action':'clear'}});self.apply(proposal);self.assertEqual(self.project['tracks'][0]['clips'][0]['transition']['items'],[]);self.reset(proposal['id']);self.assertEqual(self.project['tracks'][0]['clips'][0]['transition'],original)
        with self.assertRaises(ValueError):self.propose({'transition':{'type':'fade','dur':9}})

    def test_delete_is_reviewed_and_restorable(self):
        proposal=self.propose({'delete':True});self.assertEqual(len(self.project['tracks'][0]['clips']),1);self.apply(proposal);self.assertFalse(self.project['tracks'][0]['clips']);self.reset(proposal['id']);self.assertEqual(self.project['tracks'],self.original['tracks'])

    def test_reset_deleted_clip_does_not_overwrite_new_clip(self):
        proposal=self.propose({'delete':True});self.apply(proposal)
        new=copy.deepcopy(self.original['tracks'][0]['clips'][0]);new['id']='new';self.project['tracks'][0]['clips'].append(new);before=copy.deepcopy(self.project)
        with self.assertRaisesRegex(ValueError,'overlap'):self.reset(proposal['id'])
        self.assertEqual(self.project,before)

    def test_natural_cold_weather_and_exact_numbers(self):
        proposal=self.chat('The video should reflect cold weather.')['proposal'];self.apply(proposal)
        self.assertLess(self.project['tracks'][0]['clips'][0]['color']['temperature'],0);self.reset(proposal['id'])
        proposal=self.chat('Set exposure to -0.5 and blur to 8.')['proposal'];self.apply(proposal)
        clip=self.project['tracks'][0]['clips'][0];self.assertEqual(clip['color']['exposure'],-.5);self.assertEqual(clip['blur']['amount'],8)

    def test_model_can_target_actual_inspector_values_and_clip(self):
        self.app.formatter_available=lambda:True;self.app.FORMATTER_BIN='local';self.app.FORMATTER_MODEL='model';self.app._last_json_object=json.loads
        self.app.run_formatter_command=lambda cmd,timeout:SimpleNamespace(returncode=0,stdout=json.dumps({'intent':'edit','options':[],'adjustments':{'speed':{'start':.5,'end':2},'mask':{'type':'ellipse','enabled':True}},'clip_ids':['c'],'reply':'A speed ramp with an ellipse mask.'}))
        proposal=self.chat('Make a speed ramp with an ellipse mask.')['proposal'];self.apply(proposal)
        clip=self.project['tracks'][0]['clips'][0];self.assertEqual(clip['speed']['end'],2);self.assertEqual(clip['mask']['type'],'ellipse')

    def test_transcription_job_is_confirmed_and_reset_restores_prior_words(self):
        import editor_jobs,editor_routes
        self.app.PORT=18730;self.app.push_timeline_undo=lambda project,**kwargs:self.undos.append(copy.deepcopy(project))
        job={'id':'task-1','kind':'Transcribe','status':'queued'}
        with patch.dict(editor_jobs.jobs,{'task-1':job},clear=True),patch.object(editor_routes,'handle',return_value=job):
            proposal=self.chat('Generate word subtitles.')['proposal']
            self.assertEqual(len(proposal['tasks']),1);self.assertFalse(self.saved)
            self.apply(proposal)
            self.project['media'][0]['transcript']={'job_id':'task-1','words':[{'word':'New','start':0,'end':1}]}
            self.reset(proposal['id'])
            self.assertEqual(self.project['media'][0]['transcript'],self.original['media'][0]['transcript'])
            self.assertEqual(job['status'],'cancelled')

    def test_reset_keeps_manually_corrected_subtitle_words(self):
        import editor_jobs,editor_routes
        self.app.PORT=18730;self.app.push_timeline_undo=lambda project,**kwargs:self.undos.append(copy.deepcopy(project))
        job={'id':'task-2','kind':'Transcribe','status':'complete'}
        with patch.dict(editor_jobs.jobs,{'task-2':job},clear=True),patch.object(editor_routes,'handle',return_value=job):
            proposal=self.chat('Generate word subtitles.')['proposal'];self.apply(proposal)
            self.project['media'][0]['transcript']={'job_id':'task-2','user_edited_at':1,'words':[{'word':'Corrected','start':0,'end':1}]}
            before=copy.deepcopy(self.project)
            with self.assertRaisesRegex(ValueError,'edited later'):self.reset(proposal['id'])
            self.assertEqual(self.project,before)

    def test_preview_job_uses_the_proposed_color(self):
        import editor_routes
        self.app.PORT=18730
        observed=[]
        def queue(handler,app,action,body):
            observed.append(app.load_project()['tracks'][0]['clips'][0]['color'])
            return {'id':'preview','kind':'Color preview','status':'complete'}
        with patch.object(editor_routes,'handle',side_effect=queue):
            proposal=self.chat('Give this a cold weather look and render an accurate color preview.')['proposal']
            self.apply(proposal)
            self.assertLess(observed[0]['temperature'],0)

    def test_nested_model_decision_keeps_the_outer_intent(self):
        value={'intent':'edit','adjustments':{'color':{'temperature':-.4}},'options':[]}
        parsed=magia_chat.parse_decision('Model output:\n```json\n'+json.dumps(value)+'\n```')
        self.assertEqual(parsed,value)

    def test_whole_edit_applies_visual_controls_only_to_picture(self):
        audio={'id':'audio','mediaId':'a','in':0,'out':4,'start':0}
        self.project['media'].append({'id':'a','kind':'audio','name':'Dialogue','duration':4,'hasAudio':True})
        self.project['tracks'].append({'id':'A1','kind':'audio','clips':[audio]})
        proposal=self.chat('Give the whole edit a cold weather look.')['proposal'];self.apply(proposal)
        self.assertLess(self.project['tracks'][0]['clips'][0]['color']['temperature'],0)
        self.assertNotIn('color',self.project['tracks'][1]['clips'][0])

    def test_subtitle_export_setting_is_reversible(self):
        proposal=self.propose({'subtitle_burn_in':True});self.apply(proposal);self.assertTrue(self.project['subtitle_burn_in']);self.reset(proposal['id']);self.assertNotIn('subtitle_burn_in',self.project)

    def test_media_label_changes_are_reversible_without_renaming_files(self):
        self.app.push_timeline_undo=lambda project,**kwargs:self.undos.append(copy.deepcopy(project))
        self.project['media'][0]['src']='media/original.mp4'
        proposal=self.propose({'name':'Winter morning'});self.apply(proposal)
        self.assertEqual(self.project['media'][0]['name'],'Winter morning');self.assertEqual(self.project['media'][0]['src'],'media/original.mp4')
        self.reset(proposal['id']);self.assertEqual(self.project['media'][0]['name'],'Beach')

    def test_tools_describe_every_inspector_tab(self):
        self.assertEqual(set(tools.catalog()['panels']),{'clip','captions','transform','color','animate','transitions','effects'})
        for name in ('get_inspector_tools','inspect_clip','propose_inspector_edit','propose_color_grade','propose_clip_transform','propose_clip_animation','propose_clip_transitions','propose_clip_effects','propose_speed_ramp','propose_audio_adjustments','import_color_lut','render_color_preview','edit_subtitle_words','export_subtitles'):
            self.assertIn(name,openmagia_mcp.SCHEMAS)
        self.assertEqual(openmagia_mcp.SCHEMAS['propose_color_grade'][2]['adjustments']['properties']['color'],tools.FIELDS['color'])

if __name__=='__main__':unittest.main()

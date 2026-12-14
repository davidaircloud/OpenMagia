import copy
import json
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import magia_chat
import inspector_tools
import server
from tests.test_editor_tools import fixture


class ChatEdits(unittest.TestCase):
    def setUp(self):
        self.project=fixture();self.project['tracks'][0]['name']='Picture';self.project['media'][0]['hasAudio']=True
        self.original=copy.deepcopy(self.project)
        self.saved=[];self.undos=[]
        def save(project):self.project=copy.deepcopy(project);self.saved.append(copy.deepcopy(project))
        self.app=SimpleNamespace(lock=threading.RLock(),load_project=lambda:copy.deepcopy(self.project),save_project=save,push_timeline_undo=lambda p:self.undos.append(copy.deepcopy(p)),formatter_available=lambda:False,timeline_magia_plan=server.timeline_magia_plan,apply_timeline_magia_plan=server.apply_timeline_magia_plan)
        magia_chat.DRAFTS.clear()

    def chat(self,message,**extra):return magia_chat.handle(self.app,'chat',{'project':'test','message':message,'scope':'selected','selected_clip_id':'c',**extra})
    def apply(self,proposal):return magia_chat.handle(self.app,'chat-apply',{'project':'test','id':proposal['id']})
    def reset(self,identifier=None,all=False):return magia_chat.handle(self.app,'chat-reset',{'project':'test','id':identifier,'all':all})

    def test_all_videos_caption_request_overrides_selection_and_applies_to_timeline(self):
        import captions
        self.project['canvas']={'width':320,'height':180}
        for i in range(2,5):
            self.project['tracks'][0]['clips'].append({**self.project['tracks'][0]['clips'][0],'id':'c'+str(i),'start':4*(i-1)})
        self.project['productionBoard']={'scenes':[{'id':'unrelated','prompt':'Unrelated storyboard'}]}
        before=copy.deepcopy(self.project['productionBoard'])
        with patch('caption_copy.suggest',return_value=['One.','Two.','Three.','Four.']) as model:
            result=self.chat('add suggested captions to all videos',workspace='timeline')
        self.assertEqual(len(model.call_args[0][1]),4)
        self.assertEqual(len(result['proposal']['summary']),4)
        self.assertEqual(result['proposal']['label'],'Add on-screen text')
        self.assertEqual(result['proposal']['summary'][0]['changes'],['On-screen text: “One.”'])
        self.apply(result['proposal'])
        cues=captions.timeline(self.project)
        self.assertEqual([c['text'] for c in cues],['One.','Two.','Three.','Four.'])
        self.assertEqual([c['start'] for c in cues],[0,4,8,12])
        self.assertEqual(self.project['productionBoard'],before)

    def test_add_media_in_sequence_proposes_and_applies_without_generation(self):
        self.project['media'].append({'id':'second','name':'Second video','kind':'video','duration':2})
        original=copy.deepcopy(self.project)
        result=self.chat('Add all videos from Media to the timeline in sequence',workspace='timeline')
        self.assertEqual(self.project,original)
        self.assertEqual(result['proposal']['label'],'Add media sequence')
        self.apply(result['proposal'])
        clips=self.project['tracks'][0]['clips']
        self.assertEqual([(c['mediaId'],c['start'],c['out']) for c in clips],[('m',0,4),('m',4,4),('second',8,2)])
        self.reset(result['proposal']['id'])
        self.assertEqual(self.project['tracks'],original['tracks'])

    def test_help_is_read_only_and_suggests_real_capabilities(self):
        result=self.chat('What can you do?');self.assertNotIn('proposal',result);self.assertIn('suggestions',result);self.assertEqual(self.project,self.original);self.assertFalse(self.saved)

    def test_proposal_is_read_only_then_confirmation_applies_exact_plan(self):
        result=self.chat('Make the picture warmer. Only change color.')
        proposal=result['proposal'];self.assertEqual(self.project,self.original)
        self.assertEqual([k for k,v in proposal['options'].items() if v],['color'])
        self.apply(proposal);self.assertEqual(len(self.undos),1)
        clip=self.project['tracks'][0]['clips'][0];self.assertGreater(clip['color']['temperature'],0)
        self.assertEqual(clip['in'],0);self.assertEqual(clip['out'],4)
        self.assertEqual(self.apply(proposal)['edit']['id'],proposal['id']);self.assertEqual(len(self.undos),1)
        self.reset(proposal['id']);self.assertEqual(self.project['tracks'],self.original['tracks'])

    def test_stale_revision_and_cross_project_cannot_apply(self):
        proposal=self.chat('Only change color. Make it warmer.')['proposal'];self.project['name']='Changed'
        with self.assertRaisesRegex(ValueError,'timeline changed'):self.apply(proposal)
        with self.assertRaisesRegex(ValueError,'active project'):magia_chat.handle(self.app,'chat-apply',{'project':'other','id':proposal['id']})
        self.assertFalse(self.saved)

    def test_reset_preserves_later_manual_edits_atomically(self):
        proposal=self.chat('Make the picture warm. Only change color.')['proposal'];self.apply(proposal)
        self.project['tracks'][0]['clips'][0]['color']['contrast']=1.8;before=copy.deepcopy(self.project)
        with self.assertRaisesRegex(ValueError,'changed later'):self.reset(proposal['id'])
        self.assertEqual(self.project,before)

    def test_reset_all_unwinds_multiple_layers_and_keeps_unrelated_settings(self):
        first=self.chat('Only change color. Make it warm.')['proposal'];self.apply(first)
        second=self.chat('Only change color. Make it cool.')['proposal'];self.apply(second)
        self.project['tracks'][0]['clips'][0]['volume']=.4
        self.reset(all=True);expected=copy.deepcopy(self.original['tracks']);expected[0]['clips'][0]['volume']=.4
        self.assertEqual(self.project['tracks'],expected)

    def test_explicit_exclusions_are_respected(self):
        result=self.chat('Make the cuts smoother, without changing the color or pacing.')
        self.assertTrue(result['proposal']['options']['transitions']);self.assertFalse(result['proposal']['options']['color']);self.assertFalse(result['proposal']['options']['pacing'])

    def test_silent_clip_does_not_get_fake_audio_plan(self):
        self.project['media'][0]['hasAudio']=False
        result=self.chat('Make dialogue clearer and even audio levels.');self.assertNotIn('proposal',result)

    def test_local_model_receives_context_and_returns_bounded_choices(self):
        self.app.formatter_available=lambda:True;self.app.FORMATTER_BIN='local';self.app.FORMATTER_MODEL='model';self.app._last_json_object=json.loads
        calls=[]
        def model(cmd,timeout):
            calls.append(cmd)
            return SimpleNamespace(returncode=0,stdout=json.dumps({'intent':'edit','reply':'A warm look.','options':['color','delete_everything'],'recipe_id':'subtle'}))
        self.app.run_formatter_command=model
        result=self.chat('A warm look please',messages=[{'role':'user','content':'Keep the timing unchanged.'}])
        self.assertEqual(result['mode'],'local');self.assertIn('Beach',calls[0][calls[0].index('-p')+1]);self.assertIn('Keep the timing unchanged',calls[0][calls[0].index('-p')+1]);self.assertNotIn('delete_everything',result['proposal']['options'])

    def test_scope_and_gentler_followups_keep_the_previous_effect(self):
        prior={'options':{'color':True},'direction':'Make the picture warmer.'}
        result=self.chat('Use this suggestion for the whole edit.',prior=prior)
        self.assertEqual(result['proposal']['scope'],'timeline')
        self.assertTrue(result['proposal']['options']['color'])
        self.assertFalse(result['proposal']['options']['transitions'])
        result=self.chat('Make this suggestion gentler.',prior=prior)
        self.assertTrue(result['proposal']['options']['color'])

    def test_pacing_respects_speed_mapping_and_whole_edit_scope(self):
        clip=self.project['tracks'][0]['clips'][0]
        clip['speed']={'start':2,'end':2,'from':0,'to':4}
        second={**copy.deepcopy(clip),'id':'second','start':2,'speed':None}
        self.project['tracks'][0]['clips'].append(second)
        proposal=self.chat('Tighten pacing for the whole edit.')['proposal']
        self.assertEqual(proposal['scope'],'timeline')
        self.apply(proposal)
        clips=self.project['tracks'][0]['clips']
        import speed_map
        self.assertAlmostEqual(clips[1]['start'],clips[0]['start']+speed_map.duration(clips[0]),places=5)

    def test_input_lut_is_preserved_by_chat_grade(self):
        color={'input':'log','input_lut':'media/luts/'+'a'*64+'.cube','lut':'media/luts/'+'b'*64+'.cube'}
        self.project['tracks'][0]['clips'][0]['color']=color
        proposal=self.chat('Make the picture warmer. Only change color.')['proposal'];self.apply(proposal)
        actual=self.project['tracks'][0]['clips'][0]['color'];self.assertEqual(actual['input_lut'],color['input_lut']);self.assertEqual(actual['lut'],color['lut'])

if __name__=='__main__':unittest.main()

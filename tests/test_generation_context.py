import copy
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import generation_context as context
import magia_chat
from tests import test_magia_chat

class GenerationContext(unittest.TestCase):
    def test_provenance_survives_scene_removal_and_does_not_rewrite_original(self):
        p={'scenes':[{'id':'s','prompt':'Snow over a quiet forest','generation_type':'video','params':{'seed':42}}],'media':[{'id':'m','source':'generated','scene_id':'s'}]}
        self.assertTrue(context.preserve(p));original=copy.deepcopy(p['media'][0]['generation']);p['scenes'][0]['prompt']='Changed later'
        context.preserve(p);self.assertEqual(p['media'][0]['generation']['prompt'],original['prompt']);p['scenes']=[];context.preserve(p);self.assertEqual(p['media'][0]['generation'],original)

    def test_lyric_alignment_uses_authored_words_and_measured_times(self):
        result=context.align_lyrics('[Verse]\nHello, world!',{'words':[{'word':'Hello','start':1,'end':1.3},{'word':'world','start':1.4,'end':1.8}]})
        self.assertEqual([w['word'] for w in result['words']],['Hello,','world!']);self.assertEqual(result['words'][0]['start'],1);self.assertEqual(result['lyric_coverage'],1)
        with self.assertRaisesRegex(ValueError,'does not match'):context.align_lyrics('Another completely different song',{'words':[{'word':'hello','start':0,'end':1}]})

    def test_missing_lyrics_are_reported_without_invented_timing(self):
        result=context.align_lyrics('One two three four',{'words':[{'word':w,'start':i,'end':i+.3} for i,w in enumerate(['One','two','four'])]})
        self.assertEqual(result['unaligned_lyrics'],['three']);self.assertEqual(len(result['words']),3);self.assertTrue(result['review_required'])

class IntegratedChat(test_magia_chat.ChatEdits):
    def test_music_suggestion_uses_saved_direction_without_editing(self):
        self.project['media'][0]['generation']={'prompt':'Cold winter snow in a quiet forest','params':{'seed':4}}
        before=copy.deepcopy(self.project);result=self.chat('Suggest music for this video.')
        self.assertIn('cool atmospheric',result['music_brief']['prompt']);self.assertIn('Cold winter snow',result['music_brief']['prompt'])
        self.assertEqual(result['music_brief']['source_media_ids'],['m']);self.assertEqual(result['music_brief']['target_seconds'],4);self.assertEqual(before,self.project)

    def test_audio_only_captions_offer_visual_planning_without_edits(self):
        self.project['media'][0].update(kind='audio',generation={'type':'music','params':{'instrumental':True}});self.project['tracks'][0]['kind']='audio'
        before=copy.deepcopy(self.project)
        for message in ('Add subtitles.','Use the saved song lyrics as captions.'):
            result=self.chat(message);self.assertNotIn('proposal',result);self.assertIn('instrumental',result['reply']);self.assertEqual(result['suggestions'][0]['workspace'],'storyboard')
        self.assertEqual(self.project,before)

    def test_saved_lyrics_caption_plan_and_reset_are_reviewed(self):
        self.project['media'][0].update(kind='audio',generation={'type':'music','prompt':'Warm piano','params':{'lyrics':'[Verse]\nHello world'}})
        self.project['tracks'][0]['kind']='audio'
        self.project['media'].append({'id':'picture','kind':'image','name':'Picture','duration':4})
        self.project['tracks'].append({'id':'V-picture','kind':'video','clips':[{'id':'picture-clip','mediaId':'picture','start':0,'in':0,'out':4}]})
        before=copy.deepcopy(self.project)
        result=self.chat('Use the saved song lyrics as captions.')
        proposal=result['proposal'];self.assertEqual(proposal['tasks'][0]['action'],'align-lyrics');self.assertEqual(self.project,before)
        self.app.PORT=18730
        self.app.push_timeline_undo=lambda p,**kw:self.undos.append(copy.deepcopy(p))
        with patch('editor_routes.handle',return_value={'id':'job','status':'queued'}):self.apply(proposal)
        self.reset(proposal['id']);self.assertEqual(self.project['tracks'],before['tracks'])

if __name__=='__main__':unittest.main()

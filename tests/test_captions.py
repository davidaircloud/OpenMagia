import copy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import captions
import caption_routes
import editor_service
import local_fonts
import magia_chat
import nle
import server
from tests.test_editor_tools import fixture

class CaptionData(unittest.TestCase):
    def setUp(self):self.p=fixture();self.p['canvas']={'width':320,'height':180}
    def create(self):return captions.edit(self.p,{'action':'create','clip_ids':['c']})
    def test_creation_is_source_bound_and_preserves_source_words(self):
        candidate=self.create();cue=captions.timeline(candidate)[0]
        self.assertEqual(cue['text'],'Hello world');self.assertEqual(cue['start'],1);self.assertEqual(cue['end'],2)
        self.assertFalse(candidate['tracks'][0]['clips'][0]['subtitles']);self.assertNotIn('captionTracks',self.p)
    def test_empty_text_layer_can_be_added_then_edited(self):
        original=self.create()
        result=captions.edit(original,{'action':'create','mode':'editorial','clip_ids':['c'],'text':'','append':True,'draft':True})
        cue=result['captionTracks'][-1]['cues'][0]
        self.assertEqual(cue['text'],'')
        result=captions.edit(result,{'action':'update','scope':{'cue_ids':[cue['id']]},'fields':{'text':'Second title'}})
        self.assertEqual(result['captionTracks'][-1]['cues'][0]['text'],'Second title')
        self.assertEqual(result['captionTracks'][0],original['captionTracks'][0])

    def test_detached_caption_retimes_and_changes_lane_freely(self):
        original=captions.edit(self.create(),{'action':'add','text':'Title','start':0,'end':1})
        cue=original['captionTracks'][0]['cues'][0];lane=original['captionTracks'][1]['id']
        result=captions.edit(original,{'action':'detach','scope':{'cue_ids':[cue['id']]}})
        result=captions.edit(result,{'action':'update','scope':{'cue_ids':[cue['id']]},'fields':{'start':.5,'end':30},'track_id':lane})
        self.assertEqual([t['id'] for t in result['captionTracks']],[lane])
        moved=next(c for c in captions.timeline(result) if c['id']==cue['id'])
        self.assertEqual((moved['start'],moved['end'],moved['track_id']),(.5,30,lane))
        self.assertNotIn('binding',moved)
        with self.assertRaises(ValueError):captions.edit(result,{'action':'update','scope':{'cue_ids':[cue['id']]},'fields':{},'track_id':'missing'})

    def test_append_text_layer_preserves_existing_text_style_and_binding(self):
        original=self.create();cue=original['captionTracks'][0]['cues'][0];cue['style']={'glow':12}
        saved=copy.deepcopy(cue)
        result=captions.edit(original,{'action':'create','mode':'editorial','clip_ids':['c'],'text':'A second title','append':True})
        self.assertEqual(len(result['captionTracks']),2)
        self.assertEqual(result['captionTracks'][0]['cues'][0],saved)
        added=result['captionTracks'][1]['cues'][0]
        self.assertEqual(added['binding']['clip_id'],'c')
        self.assertEqual(added['text'],'A second title')
        self.assertLess(added['style']['y'],captions.DEFAULT_STYLE['y'])
        result=captions.edit(result,{'action':'update','scope':{'cue_ids':[added['id']]},'fields':{'text':'Changed title'}})
        self.assertEqual(result['captionTracks'][0]['cues'][0],saved)
        self.assertEqual(result['captionTracks'][1]['cues'][0]['text'],'Changed title')
        detached=captions.edit(result,{'action':'detach','scope':{'cue_ids':[added['id']]}})
        self.assertFalse(next(c for t in detached['captionTracks'] for c in t['cues'] if c['id']==added['id']).get('binding'))

    def test_trim_speed_move_and_split_mapping(self):
        p=self.create();c=p['tracks'][0]['clips'][0];c.update(start=3,**{'in':1.2},speed={'start':.5,'end':.5})
        cue=captions.timeline(p)[0];self.assertAlmostEqual(cue['start'],3);self.assertAlmostEqual(cue['end'],4.6)
        c.update(start=0,**{'in':0,'out':1.5});c.pop('speed');right={**c,'id':'right','captionSourceId':'c','start':1.5,'in':1.5,'out':4};p['tracks'][0]['clips'].append(right)
        result=captions.timeline(p);self.assertEqual([(x['start'],x['end']) for x in result],[(1,1.5),(1.5,2)])
    def test_styles_are_scoped_and_validated(self):
        p=self.create();p=captions.edit(p,{'action':'add','text':'Other','start':2,'end':3});cue=p['captionTracks'][0]['cues'][0]
        q=captions.edit(p,{'action':'style','scope':{'cue_ids':[cue['id']]},'style':{'bold':True,'glow':12}})
        self.assertTrue(q['captionTracks'][0]['cues'][0]['style']['bold']);self.assertEqual(q['captionTracks'][1]['cues'][0]['style'],{})
        for style in ({'font':'/etc/passwd'},{'size':float('nan')},{'glow':101},{'fill':'url(x)'},{'oops':1}):
            with self.assertRaises(ValueError):captions.edit(p,{'action':'style','scope':{'all':True},'style':style})
    def test_range_scoped_appearance_splits_without_changing_outside_range(self):
        p=captions.edit(self.p,{'action':'add','text':'Across scenes','start':0,'end':4})
        q=captions.edit(p,{'action':'style','scope':{'time_range':[1,2]},'style':{'bold':True}})
        cues=captions.timeline(q);self.assertEqual([(c['start'],c['end']) for c in cues],[(0,1),(1,2),(2,4)])
        self.assertEqual([c['style']['bold'] for c in cues],[False,True,False])

    def test_word_ids_survive_user_word_timing_edit(self):
        p=self.create();word=p['media'][0]['transcript']['words'][0];identifier=word['id'];word['start']=1.1
        p['media'][0]['transcript']['words']=editor_service.validate_words(p['media'][0]['transcript']['words'],4)
        self.assertEqual(p['media'][0]['transcript']['words'][0]['id'],identifier)
        p['media'][0]['transcript']['words'][-1]['end']=2.2
        self.assertAlmostEqual(captions.timeline(p)[0]['end'],2.2)

    def test_editorial_text_is_not_a_transcript_and_can_export(self):
        p=captions.edit(self.p,{'action':'create','clip_ids':['c'],'mode':'editorial','text':'Hello\n世界 — café'})
        self.assertEqual(captions.timeline(p)[0]['origin'],'editorial');self.assertIn('世界',editor_service.subtitle_text(p));self.assertEqual(self.p['media'][0]['transcript']['words'][0]['word'],'Hello')
    def test_deleted_source_hides_bound_captions(self):
        p=self.create();p['tracks'][0]['clips']=[];self.assertEqual(captions.timeline(p),[])
    def test_candidate_apply_reset_and_undo_include_captions(self):
        import threading
        p=self.create();original=copy.deepcopy(p);saved=[]
        def save(x):p.clear();p.update(copy.deepcopy(x));saved.append(x)
        app=SimpleNamespace(lock=threading.RLock(),load_project=lambda:copy.deepcopy(p),save_project=save,push_timeline_undo=lambda x,**kw:None,formatter_available=lambda:False)
        proposal=caption_routes.propose(app,{'project':'test','action':'style','scope':{'all':True},'style':{'italic':True}})['proposal']
        self.assertEqual(p,original);magia_chat.handle(app,'chat-apply',{'project':'test','id':proposal['id']});self.assertTrue(p['captionTracks'][0]['cues'][0]['style']['italic'])
        magia_chat.handle(app,'chat-reset',{'project':'test','id':proposal['id']});self.assertEqual(p['captionTracks'],original['captionTracks'])
    def test_reset_protects_a_later_manual_style_change(self):
        p=self.create();after=captions.edit(p,{'action':'style','scope':{'all':True},'style':{'bold':True}});changes=magia_chat.delta(p,after)
        self.assertTrue(any(c.get('project_field')=='captionTracks' for c in changes))

@unittest.skipUnless(sys.platform=='darwin' and shutil.which('ffmpeg'),'macOS fonts and FFmpeg required')
class RealCaptionRendering(unittest.TestCase):
    def test_installed_font_catalog_and_missing_font_fallback(self):
        data=local_fonts.catalog();self.assertTrue(data['faces']);self.assertTrue(data['local_only']);self.assertTrue(all('/' not in f['id'] for f in data['faces']))
        style,warning=local_fonts.resolve({**captions.DEFAULT_STYLE,'font':'MissingFont-Abc123'});self.assertTrue(warning);self.assertNotEqual(style['font'],'MissingFont-Abc123')
    def test_native_plate_and_exported_frame_use_same_pixels(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);(root/'media').mkdir();src=root/'media/source.mp4'
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=black:s=320x180:r=24:d=2','-c:v','libx264',str(src)],check=True)
            p={'name':'Caption proof','canvas':{'width':320,'height':180},'media':[{'id':'m','src':'media/source.mp4','duration':2,'hasAudio':False}],'tracks':[{'id':'V1','kind':'video','clips':[{'id':'c','mediaId':'m','start':0,'in':0,'out':2}]}]}
            p=captions.edit(p,{'action':'create','mode':'editorial','clip_ids':['c'],'text':'Hello, café!\nSecond line'})
            p=captions.edit(p,{'action':'style','scope':{'all':True},'style':{'bold':True,'size':9,'y':65,'stroke':2,'glow':5,'background_opacity':.75,'background':'#223344','shadow_blur':4,'shadow_y':2}})
            cue=captions.timeline(p)[0];plate=local_fonts.plate(root,p['canvas'],[{'text':cue['text'],'style':cue['style']}]);url=nle.export_project(p,root)
            def frame(path,filters=None):
                cmd=['ffmpeg','-v','error','-i',str(path)]
                if filters:cmd+=['-vf',filters]
                return subprocess.run(cmd+['-frames:v','1','-f','rawvideo','-pix_fmt','rgb24','-'],capture_output=True,check=True).stdout
            # Composite the exact transparent preview plate over the same black canvas.
            expected=subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=black:s=320x180','-i',str(plate['path']),'-filter_complex','[0:v][1:v]overlay','-frames:v','1','-f','rawvideo','-pix_fmt','rgb24','-'],capture_output=True,check=True).stdout
            actual=frame(root/url.lstrip('/'));self.assertEqual(len(actual),len(expected));self.assertGreater(max(actual),180)
            self.assertLess(sum(abs(a-b) for a,b in zip(actual,expected))/len(actual),5)
            self.assertIn('Hello, café!',editor_service.subtitle_text(p));self.assertAlmostEqual(nle.probe(root/url.lstrip('/'))['duration'],2,delta=.1)

if __name__=='__main__':unittest.main()

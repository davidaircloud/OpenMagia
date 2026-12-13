import copy
import tempfile
import subprocess
import shutil
import unittest
from pathlib import Path
from unittest.mock import patch
import server
import nle
import magia_chat
import inspector_tools
from tests import test_magia_chat

class Quality(test_magia_chat.ChatEdits):
    def test_complete_catalog_questions_never_offer_edits(self):
        for message in ('List everything you can do','Why are the transitions not smooth?','How does color grading work?'):
            result=self.chat(message)
            self.assertNotIn('proposal',result)
        full=self.chat('Give me the full list of tools')['reply']
        for name in ('Framing','Color','Animation','Transitions','Effects','Speed','Sound','Subtitles','HDR','LUT'):self.assertIn(name,full)
        self.assertEqual(self.project,self.original)

    def test_mixed_sequence_framing_suggestion_applies_and_resets(self):
        self.project['media'] += [{'id':'still','kind':'image','name':'Opening','duration':0}]
        clip=self.project['tracks'][0]['clips'][0];clip.update(start=2,zoom=.84,position={'x':-6,'y':-7},transition={'items':[{'type':'dissolve','edge':'start','dur':.7,'enabled':True}]})
        self.project['tracks'][0]['clips'].insert(0,{'id':'opening','mediaId':'still','in':0,'out':2,'start':0})
        before=copy.deepcopy(self.project)
        result=self.chat('What would you suggest for the whole edit?')
        self.assertIn('Framing differs',result['reply']);self.assertIn('mixes still images and video',result['reply'])
        self.assertEqual(self.project,before)
        self.apply(result['proposal']);updated=self.project['tracks'][0]['clips'][1]
        self.assertEqual(updated['zoom'],1);self.assertEqual(updated['position'],{'x':0,'y':0})
        self.assertEqual(updated['transition']['type'],'dissolve');self.assertLessEqual(updated['transition']['dur'],.4)
        self.reset(result['proposal']['id']);self.assertEqual(self.project['tracks'],before['tracks'])

    def test_model_cannot_drop_observed_framing_and_boundary_recommendation(self):
        from types import SimpleNamespace
        self.project['tracks'][0]['clips'][0]['zoom']=.84
        self.project['tracks'][0]['clips'].append({'id':'next','mediaId':'m','in':0,'out':2,'start':4})
        self.app.formatter_available=lambda:True;self.app.FORMATTER_BIN='local';self.app.FORMATTER_MODEL='model'
        self.app.run_formatter_command=lambda *a,**k:SimpleNamespace(returncode=0,stdout='{"intent":"edit","options":[],"adjustments":{"zoom":0.9}}')
        decision=magia_chat.decide(self.app,'What would you suggest?',[],magia_chat.context(self.project,'','timeline'),{})
        self.assertEqual(decision['adjustments']['zoom'],1);self.assertIn('transitions',decision['options'])

    def test_empty_timeline_can_list_capabilities(self):
        self.project['tracks'][0]['clips']=[]
        result=self.chat('List every available feature and all options')
        self.assertIn('Framing',result['reply']);self.assertNotIn('proposal',result)

    def test_guided_wheel_language_and_gentler(self):
        grade=inspector_tools.infer_adjustments('Cool the shadows')['color']
        self.assertLess(grade['wheels']['shadows']['y'],0)
        self.assertEqual(inspector_tools.gentler({'color':grade})['color']['wheels']['shadows']['y'],-.1)

    def test_selected_clip_knows_neighbors_without_editing_them(self):
        self.project['tracks'][0]['clips'].append({'id':'next','mediaId':'m','in':0,'out':2,'start':4})
        item=magia_chat.context(self.project,'c','selected')[0]
        self.assertEqual(item['neighbors'][0]['id'],'next');self.assertEqual(len(magia_chat.context(self.project,'c','selected')),1)

    def test_wheels_merge_preserves_lut_and_exposure(self):
        self.project['tracks'][0]['clips'][0]['color']={'exposure':.5,'temperature':.2,'lut':'media/luts/'+'a'*64+'.cube'}
        operations,_=inspector_tools.compile_operations(self.project,['c'],{'color':{'wheels':{'shadows':{'x':-.3,'y':-.2}}}})
        color=operations[0]['fields']['color'];self.assertEqual(color['exposure'],.5);self.assertIn('lut',color)
        filters=nle._grade_vf({'color':color});self.assertIn('lutrgb=',filters[-1]);self.assertIn('*-25.500000',filters[-1])
        with self.assertRaises(ValueError):inspector_tools.validate(inspector_tools.ADJUSTMENTS,{'color':{'wheels':{'shadows':{'x':2}}}})

    def test_handle_respects_available_source_and_final_speed(self):
        c={'id':'v','in':0,'out':2,'speed':{'start':2,'end':2}}
        tail=nle.transition_handle(c,{'src':'a.mp4','duration':2.4},.4)
        self.assertAlmostEqual(tail['out'],2.4);self.assertAlmostEqual(nle._clip_dur(tail),.2)
        self.assertIsNone(nle.transition_handle(c,{'src':'a.mp4','duration':2},.4))

@unittest.skipUnless(shutil.which('ffmpeg'),'FFmpeg is required for real render checks')
class RenderQuality(unittest.TestCase):
    def test_moving_handle_and_color_wheels_export_real_frames(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'media').mkdir();src=root/'media/source.mp4'
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=s=160x90:r=24:d=3','-c:v','libx264',str(src)],check=True)
            p={'canvas':{'width':160,'height':90},'media':[{'id':'m','src':'media/source.mp4','duration':3,'hasAudio':False}], 'tracks':[{'id':'V1','kind':'video','clips':[{'id':'a','mediaId':'m','in':0,'out':1,'start':0,'transition':{'type':'fade','edge':'end','dur':.3}}, {'id':'b','mediaId':'m','in':1,'out':2,'start':1,'transition':{'type':'dissolve','dur':.4}}]}]}
            commands=[];run=nle.run
            def capture(cmd):commands.append(cmd);return run(cmd)
            with patch.object(nle,'run',side_effect=capture):url=nle.export_project(p,root)
            self.assertTrue((root/'media/pre/a-handle.mp4').exists())
            graph=next(cmd[cmd.index('-filter_complex')+1] for cmd in reversed(commands) if '-filter_complex' in cmd)
            self.assertIn('[handle0]',graph);self.assertIn('offset=1.000000000',graph);self.assertNotIn('fade=t=out',graph)
            output=root/url.lstrip('/');self.assertAlmostEqual(nle.probe(output)['duration'],2,delta=.09)
            frame=subprocess.run(['ffmpeg','-v','error','-ss','1.2','-i',str(output),'-frames:v','1','-f','rawvideo','-pix_fmt','rgb24','-'],capture_output=True,check=True)
            self.assertEqual(len(frame.stdout),160*90*3)
            expected=subprocess.run(['ffmpeg','-v','error','-ss','1.2','-i',str(src),'-frames:v','1','-f','rawvideo','-pix_fmt','rgb24','-'],capture_output=True,check=True).stdout
            held=subprocess.run(['ffmpeg','-v','error','-ss','0.96','-i',str(src),'-frames:v','1','-f','rawvideo','-pix_fmt','rgb24','-'],capture_output=True,check=True).stdout
            error=lambda a,b:sum((x-y)**2 for x,y in zip(a,b))/len(a)
            self.assertLess(error(frame.stdout,expected),error(frame.stdout,held))

    def test_wheel_grade_changes_exported_pixels(self):
        vf=','.join(nle._grade_vf({'color':{'wheels':{'midtones':{'x':.5,'y':0}}}}))
        frame=subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=gray:s=32x32:d=0.1','-vf',vf,'-frames:v','1','-f','rawvideo','-pix_fmt','rgb24','-'],capture_output=True,check=True).stdout
        red=sum(frame[0::3])/1024;blue=sum(frame[2::3])/1024
        self.assertGreater(red-blue,20)

if __name__=='__main__':unittest.main()

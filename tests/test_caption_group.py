import copy
from pathlib import Path
import subprocess
import shutil
import sys
import tempfile
import unittest
import captions
import server  # Configure the app-managed FFmpeg path.
import caption_group
import local_fonts
from tests.test_editor_tools import fixture

class CaptionGroup(unittest.TestCase):
    def project(self):
        p=fixture();p['canvas']={'width':320,'height':180}
        return captions.edit(p,{'action':'create','mode':'editorial','clip_ids':['c'],'text':'Linked text'})

    def test_inherits_animation_position_effects_and_detaches(self):
        p=self.project();clip=p['tracks'][0]['clips'][0]
        clip.update(zoom=2,position={'x':10,'y':5},keyframes={'enabled':True,'points':[{'at':0,'zoom':1,'x':.5,'y':.5},{'at':1,'zoom':2,'x':.5,'y':.5}]},blur={'amount':2,'enabled':True},color={'exposure':.5})
        cue=captions.timeline(p)[0];item=captions.frame_items(p,[cue],2)[0]
        self.assertAlmostEqual(item['group']['zoom'],3)
        self.assertEqual(item['group']['dx'],10)
        self.assertTrue(item['parent_filters']);self.assertTrue(item['parent_post_filters'])
        independent=captions.edit(p,{'action':'detach','scope':{'cue_ids':[cue['id']]}})
        item=captions.frame_items(independent,captions.timeline(independent),2)[0]
        self.assertNotIn('group',item);self.assertNotIn('parent_filters',item)

    @unittest.skipUnless(sys.platform=='darwin' and shutil.which('ffmpeg'),'Requires macOS system fonts and FFmpeg')
    def test_native_group_zoom_changes_rendered_text_bounds(self):
        p=self.project();p['captionTracks'][0]['cues'][0]['style']={'y':50}
        def bounds(folder):
            image=local_fonts.plate(folder,p['canvas'],captions.frame_items(p,captions.timeline(p),.5))['path']
            data=subprocess.run(['ffmpeg','-v','error','-i',str(image),'-f','rawvideo','-pix_fmt','rgba','-'],capture_output=True,check=True).stdout
            active=[i for i,a in enumerate(data[3::4]) if a>50]
            xs=[i%320 for i in active];ys=[i//320 for i in active]
            return max(xs)-min(xs),max(ys)-min(ys)
        with tempfile.TemporaryDirectory() as folder:
            normal=bounds(folder);p['tracks'][0]['clips'][0]['zoom']=2
            zoomed=bounds(folder)
            self.assertAlmostEqual(zoomed[0]/normal[0],2,delta=.15)
            self.assertAlmostEqual(zoomed[1]/normal[1],2,delta=.25)

    @unittest.skipUnless(sys.platform=='darwin' and shutil.which('ffmpeg'),'Requires macOS system fonts and FFmpeg')
    def test_linked_transition_plates_render_supported_types(self):
        p=self.project();clip=p['tracks'][0]['clips'][0]
        with tempfile.TemporaryDirectory() as folder:
            for kind in ('fade','dissolve','wipe','slide','circle'):
                with self.subTest(kind=kind):
                    clip['transition']={'type':kind,'edge':'start','dur':.5}
                    items=captions.frame_items(p,captions.timeline(p),.1)
                    result=local_fonts.plate(folder,p['canvas'],items)
                    self.assertTrue(Path(result['path']).is_file())

    @unittest.skipUnless(sys.platform=='darwin' and shutil.which('ffmpeg'),'Requires macOS system fonts and FFmpeg')
    def test_native_plate_preserves_alpha_with_linked_effects_and_export(self):
        p=self.project();clip=p['tracks'][0]['clips'][0]
        clip.update(zoom=1.2,blur={'amount':2,'enabled':True},color={'exposure':.5},mask={'enabled':True,'type':'rect','x':50,'y':50,'width':100,'height':100})
        with tempfile.TemporaryDirectory() as folder:
            cues=captions.timeline(p);items=captions.frame_items(p,cues,.5)
            rendered=local_fonts.plate(folder,p['canvas'],items)
            data=subprocess.run(['ffmpeg','-v','error','-i',str(rendered['path']),'-f','rawvideo','-pix_fmt','rgba','-'],capture_output=True,check=True).stdout
            alpha=data[3::4]
            self.assertEqual(len(alpha),320*180)
            self.assertEqual(alpha[0],0)
            self.assertGreater(max(alpha),0)
            target=captions.export_video(p,folder,folder,1)
            self.assertTrue(Path(target).is_file())

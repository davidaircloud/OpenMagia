import copy
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import editor_service as service
import editor_jobs
import nle
import openmagia_mcp
import speed_map
from color_luts import parse_cube

ROOT=Path(__file__).resolve().parents[1]
FFMPEG=ROOT/'addons/ffmpeg/bin/ffmpeg'


def fixture():
    return {'slug':'test','media':[{'id':'m','kind':'video','name':'Beach','duration':4,'transcript':{'words':[{'word':'Hello','start':1.,'end':1.4},{'word':'world','start':1.5,'end':2.}]},'visual_index':{'frames':[{'text':'dog ocean','start':2,'kind':'screen'}]}}],'tracks':[{'id':'V1','kind':'video','clips':[{'id':'c','mediaId':'m','in':0.,'out':4.,'start':0.,'subtitles':True}]}]}


class EditorData(unittest.TestCase):
    def test_proposals_are_atomic_and_revision_checked(self):
        p=fixture();before=copy.deepcopy(p)
        request={'revision':service.revision(p),'operations':[{'op':'update','clip_id':'c','fields':{'speed':{'start':.5,'end':2,'from':0,'to':4}}}]}
        candidate=service.propose(p,request)
        self.assertEqual(p,before);self.assertIn('speed',candidate['tracks'][0]['clips'][0])
        request['operations'].append({'op':'update','clip_id':'missing','fields':{'start':4}})
        with self.assertRaises(ValueError):service.propose(p,request)
        self.assertEqual(p,before)
        request['revision']='stale'
        with self.assertRaises(ValueError):service.propose(p,request)

    def test_ramp_split_preserves_source_mapping_and_duration(self):
        c={'in':0,'out':4,'speed':{'start':.25,'end':4,'from':0,'to':4}}
        duration=speed_map.duration(c);mid=duration*.37;source=speed_map.source_time(c,mid)
        left={**c,'out':source};right={**c,'in':source}
        # Splitting a sampled interval uses its original rate, not a newly
        # sampled rate at the new midpoint (must preserve audio continuity).
        self.assertAlmostEqual(speed_map.duration(left)+speed_map.duration(right),duration,places=8)
        for t in (0,.1,1,duration-.1):self.assertAlmostEqual(speed_map.timeline_time(c,speed_map.source_time(c,t)),t,places=8)
        for invalid in (0,-1,float('nan'),9):
            with self.assertRaises(ValueError):speed_map.duration({'in':0,'out':4,'speed':{'start':invalid}})

    def test_search_and_subtitles_use_source_and_timeline_times(self):
        p=fixture();c=p['tracks'][0]['clips'][0];c.update(start=3,speed={'start':2,'end':2})
        self.assertEqual(service.search(p,'hello world')[0]['start'],1)
        self.assertEqual(service.search(p,'dog')[0]['start'],2)
        self.assertIn('00:00:03,500 --> 00:00:03,700',service.subtitle_text(p))
        self.assertTrue(service.subtitle_text(p,'vtt').startswith('WEBVTT'))
        c.update({'in':1.2,'out':1.8})
        self.assertEqual(len(service.subtitle_cues(p)),2)
        for words in ([{'word':'bad','start':-1,'end':1}],[{'word':'bad','start':0,'end':float('nan')}]):
            with self.assertRaises(ValueError):service.validate_words(words,4)

    def test_lut_rejects_invalid_size_and_nonfinite_values(self):
        text='LUT_3D_SIZE 2\n'+'\n'.join(f'{r} {g} {b}' for b in (0,1) for g in (0,1) for r in (0,1))
        self.assertEqual(parse_cube(text)['size'],2)
        with self.assertRaises(ValueError):parse_cube(text.replace('0 0 0','nan 0 0'))
        with self.assertRaises(ValueError):parse_cube('LUT_3D_SIZE 2\n0 0 0')

    def test_mcp_handshake_and_tool_errors(self):
        response=openmagia_mcp.respond({'id':1,'method':'initialize','params':{'protocolVersion':'2025-03-26'}})
        self.assertEqual(response['result']['protocolVersion'],'2025-03-26')
        tools=openmagia_mcp.respond({'id':2,'method':'tools/list'})['result']['tools']
        self.assertIn('apply_edit',[t['name'] for t in tools])
        self.assertIsNone(openmagia_mcp.respond({'method':'notifications/initialized'}))
        with patch.object(openmagia_mcp,'call',side_effect=ValueError('stale')):
            result=openmagia_mcp.respond({'id':3,'method':'tools/call','params':{'name':'apply_edit'}})
            self.assertTrue(result['result']['isError'])


@unittest.skipUnless(FFMPEG.exists(),'Managed FFmpeg required')
class RealMedia(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.path=patch.dict(os.environ,{'PATH':str(FFMPEG.parent)+os.pathsep+os.environ.get('PATH','')});self.path.start()
        self.source=self.root/'source.mp4'
        result=subprocess.run([str(FFMPEG),'-v','error','-f','lavfi','-i','testsrc2=size=160x90:rate=24:duration=4','-f','lavfi','-i','sine=frequency=440:duration=4','-c:v','libx264','-c:a','aac','-shortest',str(self.source)],capture_output=True)
        self.assertEqual(result.returncode,0,result.stderr)

    def tearDown(self):self.path.stop();self.temp.cleanup()

    def test_real_speed_export_has_matching_picture_and_audio_duration(self):
        c={'id':'clip','in':.5,'out':3.5,'speed':{'start':.5,'end':2,'from':.5,'to':3.5}}
        media={'src':str(self.source),'hasAudio':True}
        video=nle.render_video_pre(c,media,{'width':160,'height':90},self.root)
        audio=nle.render_audio_pre(c,media,self.root)
        expected=speed_map.duration(c)
        self.assertAlmostEqual(nle.probe(video)['duration'],expected,delta=.1)
        self.assertAlmostEqual(nle.probe(audio)['duration'],expected,delta=.04)

    def test_full_export_retains_subtitles_and_burns_in(self):
        (self.root/'media').mkdir()
        p=fixture();p['name']='Test';p['canvas']={'width':160,'height':90};p['media'][0].update(src=str(self.source),hasAudio=True)
        p['subtitle_burn_in']=True
        url=nle.export_project(p,self.root)
        out=self.root/url.lstrip('/')
        self.assertTrue(out.is_file());self.assertIn('subtitled',url)
        self.assertAlmostEqual(nle.probe(out)['duration'],4,delta=.1)

    def test_real_hdr_tonemap_and_lut_filter(self):
        hdr=self.root/'hdr.mp4'
        result=subprocess.run([str(FFMPEG),'-v','error','-i',str(self.source),'-an','-pix_fmt','yuv420p10le','-c:v','libx265','-x265-params','log-level=error','-color_primaries','bt2020','-color_trc','smpte2084','-colorspace','bt2020nc',str(hdr)],capture_output=True)
        self.assertEqual(result.returncode,0,result.stderr)
        output=nle.render_video_pre({'id':'hdr-output','in':0,'out':1},{'src':str(hdr),'color_transfer':'smpte2084'},{'width':160,'height':90},self.root)
        self.assertTrue(output.is_file())
        lut=self.root/'test.cube';lut.write_text('LUT_3D_SIZE 2\n'+'\n'.join(f'{r} {g} {b}' for b in (0,1) for g in (0,1) for r in (0,1)))
        output=nle.render_video_pre({'id':'lut','in':0,'out':1,'color':{'lut':str(lut)}},{'src':str(self.source)},{'width':160,'height':90},self.root)
        self.assertTrue(output.is_file())

if __name__=='__main__':unittest.main()

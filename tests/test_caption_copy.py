import json,unittest
from types import SimpleNamespace
import caption_copy
class CaptionCopy(unittest.TestCase):
    def app(self,value):return SimpleNamespace(magia_model_available=lambda:True,FORMATTER_BIN='model',FORMATTER_MODEL='weights',run_formatter_command=lambda *a,**kw:None,run_magia_model=lambda *a,**kw:SimpleNamespace(returncode=0,stdout=json.dumps(value)))
    def test_configured_model_writes_reviewable_copy(self):
        self.assertEqual(caption_copy.suggest(self.app({'captions':['A quieter winter.']}),['A snowy forest']),['A quieter winter.'])
    def test_invented_style_keys_and_out_of_range_values_rejected(self):
        for style in [{'glow':999},{'unknown':True},{'font':'/private/font'}]:self.assertEqual(caption_copy.appearance(self.app({'style':style}),'glow',{'glow':12}),{'glow':12})
    def test_exact_caption_appearance_uses_same_validated_fields(self):
        style={'bold':True,'shadow_blur':8,'background_opacity':.7};self.assertEqual(caption_copy.appearance(self.app({'style':style}),'Make captions bold',{}),style)
    def test_invalid_copy_falls_back_without_exposing_instructions(self):
        app=self.app({'captions':[' '.join(['too']*100)]});self.assertEqual(caption_copy.suggest(app,['Plan a 10-second social story about a winter forest with captions and ambient music.']),['a winter forest.'])

    def test_generation_wrapper_is_not_used_as_on_screen_copy(self):
        brief='Moving video in the scene and project visual style, preserving any cartoon or illustrative treatment described. Planning sketches are composition references only. Alberto explores Toronto and walks toward the CN Tower.'
        app=SimpleNamespace(magia_model_available=lambda:False)
        result=caption_copy.suggest(app,[brief])[0]
        self.assertTrue(result.startswith('Alberto explores Toronto'))
        self.assertNotIn('Moving video',result)
        self.assertNotIn('Planning sketches',result)

    def test_magia_resolves_distinct_caption_colors_and_hex(self):
        import captions
        style=captions.infer('Make text yellow, background blue and glow pink')
        self.assertEqual(style['fill'],'#ffdd55')
        self.assertEqual(style['background'],'#70b8ff')
        self.assertEqual(style['glow_color'],'#ff88cc')
        style=captions.infer('font color #123456, background #234567, glow color #345678')
        self.assertEqual([style[key] for key in ('fill','background','glow_color')],['#123456','#234567','#345678'])
        import openmagia_mcp
        for key in ('fill','background','glow_color'):
            self.assertIn('pattern',openmagia_mcp.CAPTION_STYLE['properties'][key])

    def test_schema_echo_is_not_caption_copy(self):
        app=self.app({'captions':['...']})
        self.assertEqual(caption_copy.suggest(app,['A snowy forest']),['A snowy forest.'])
        self.assertFalse(caption_copy.valid_caption('Return only JSON'))
        self.assertFalse(caption_copy.valid_caption('{"captions":[]}'))
        self.assertEqual(caption_copy.parse_copy('{"captions":["..."]} then {"captions":["Snow falls softly."]}')['captions'],['Snow falls softly.'])

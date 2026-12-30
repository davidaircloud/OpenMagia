from pathlib import Path
import unittest


ROOT = Path(__file__).parents[1]


class PromptComposerUiTests(unittest.TestCase):
    def test_shared_style_is_collapsed_and_distinct_from_scene_prompt(self):
        html = (ROOT / "index.html").read_text(encoding="utf-8")
        self.assertIn('<section class="optionalStyle" id="sharedStyleDetails">', html)
        self.assertIn('id="sharedStyleEnabled"', html)
        self.assertLess(html.index('id="genPrompt"'), html.index('id="sharedStyleDetails"'))
        self.assertIn('<span>Prompt</span>', html)
        self.assertNotIn('SCENE PROMPT', html)
        video_composer = html[html.index('id="videoGenerationControls"'):html.index('id="musicGenerationControls"')]
        self.assertNotIn('<span class="scopeLabel">DIRECTION</span>', video_composer)
        self.assertIn('Apply to this project', html)
        self.assertNotIn('Refine shared style', html)
        self.assertNotIn('id="projectStyleToggle"', html)
        self.assertIn('id="sharedStyleBody" hidden', html)
        self.assertNotIn('saved but not applied</small>', html)

    def test_refine_saves_style_draft_before_opening_sheet(self):
        script = (ROOT / "app.js").read_text(encoding="utf-8")
        handler = script[script.index("$('#styleRefineBtn').addEventListener"):]
        save = handler.index("await api('/api/project'")
        open_sheet = handler.index("openPromptSheet('style')")
        self.assertLess(save, open_sheet)
        self.assertIn("state.style_profile=profile;state.base_prompt=prompt", handler[:open_sheet])

    def test_music_composer_reuses_prompt_card_and_outlined_lyrics(self):
        html = (ROOT / "index.html").read_text(encoding="utf-8")
        css = (ROOT / "style.css").read_text(encoding="utf-8")
        self.assertIn('class="h3Composer musicPromptCard"', html)
        self.assertIn('class="composerPromptLabel" for="musicPrompt"', html)
        self.assertIn('.h3Composer :is(#genPrompt,#musicPrompt,#speechScript,#avatarPrompt)', css)
        self.assertIn('#musicGenerationControls #musicLyrics{', css)
        # Lyrics keep the outlined field, drawn with the theme's control line.
        self.assertIn('#musicGenerationControls #musicLyrics{min-height:220px!important;margin-top:10px;padding:13px 14px!important;border:1px solid var(--control-line)!important', css)
        self.assertIn('--control-line:', css)

    def test_browser_rejects_shared_style_that_drops_authored_subject(self):
        script = (ROOT / "app.js").read_text(encoding="utf-8")
        self.assertIn("function sharedStylePreservesSource(source,candidate)", script)
        self.assertIn("if(!sharedStylePreservesSource(authored,prompt))", script)
        self.assertIn("OpenMagia kept your original shared style", script)

    def test_scene_refine_keeps_style_out_of_editable_prompt(self):
        script = (ROOT / "app.js").read_text(encoding="utf-8")
        self.assertIn("$('#genPrompt').value = result.out.expanded_idea", script)
        self.assertNotIn("guideAnswers = result.answers; $('#genPrompt').value = result.out.prompt", script)


if __name__ == "__main__":
    unittest.main()

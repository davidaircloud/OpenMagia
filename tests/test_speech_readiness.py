import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch
import editor_jobs
import magia_chat
from types import SimpleNamespace

class SpeechReadinessTests(unittest.TestCase):
    def test_missing_runtime_is_not_installed(self):
        with patch.object(Path,'is_file',return_value=False):
            self.assertFalse(editor_jobs.speech_ready('/missing'))
    def test_broken_environment_is_not_installed(self):
        with patch.object(Path,'is_file',return_value=True), patch.object(subprocess,'run',return_value=SimpleNamespace(returncode=1)):
            self.assertFalse(editor_jobs.speech_ready('/runtime'))
    def test_explicit_word_transcription_preserves_all_sources(self):
        app=SimpleNamespace(formatter_available=lambda:True)
        items=[{'id':str(i),'media_id':'m'+str(i),'kind':'video','has_audio':True} for i in range(4)]
        result=magia_chat.decide(app,'Generate word subtitles.',[],items,{})
        self.assertEqual(len(result['tasks']),4)
        self.assertFalse(result['used_model'])

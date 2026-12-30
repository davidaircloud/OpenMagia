"""The exported voice must be the recorded voice: one copy, in step, at full quality."""
import array
import copy
import math
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import captions
import editor_service
import generation_context
import nle
import speed_map

RATE = 48000


def samples(path, channels=1, rate=RATE):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:a:0", "-ac", str(channels), "-ar", str(rate), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    return array.array("f", raw)


class Speed(unittest.TestCase):
    def test_normal_speed_is_left_alone(self):
        self.assertEqual(speed_map.tempo(1), "anull")
        self.assertIn("atempo=1.5", speed_map.tempo(1.5))
        self.assertEqual(speed_map.tempo(.25).count("atempo"), 2)


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
class ExportedVoice(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(); self.addCleanup(folder.cleanup)
        self.root = Path(folder.name); (self.root / "media").mkdir()
        make = lambda *args: subprocess.run(["ffmpeg", "-v", "error", *args], check=True)
        # A wavering pitch, like a voice: a time-stretch splices it out of step even at normal speed.
        make("-f", "lavfi", "-i", "aevalsrc='0.3*sin(2*PI*(200*t+3*sin(2*PI*3*t)))+0.15*sin(4*PI*(200*t+3*sin(2*PI*3*t)))':s=48000:d=4", "-c:a", "pcm_s16le", str(self.root / "media/voice.wav"))
        make("-f", "lavfi", "-i", "color=black:s=160x90:r=24:d=4", "-f", "lavfi", "-i", "anullsrc=r=32000:cl=stereo:d=4", "-shortest", "-c:v", "libx264", "-c:a", "aac", str(self.root / "media/boat.mp4"))
        self.p = {"name": "Voice", "canvas": {"width": 160, "height": 90},
                  "media": [{"id": "boat", "src": "media/boat.mp4", "kind": "video", "duration": 4, "hasAudio": True},
                            {"id": "voice", "src": "media/voice.wav", "kind": "audio", "duration": 4, "hasAudio": True}],
                  "tracks": [{"id": "V1", "kind": "video", "clips": [{"id": "b", "mediaId": "boat", "start": 0, "in": 0, "out": 4, "volume": .1}]},
                             {"id": "A1", "kind": "audio", "clips": [{"id": "n", "mediaId": "voice", "start": 0, "in": 0, "out": 4}]}]}

    def streams(self, path, kind):
        return subprocess.run(["ffprobe", "-v", "error", "-select_streams", kind, "-show_entries", "stream=sample_rate,channels", "-of", "csv=p=0", str(path)],
                              capture_output=True, text=True, check=True).stdout.strip()

    def test_voice_stays_in_step_beside_a_low_rate_clip(self):
        out = self.root / nle.export_project(self.p, self.root).lstrip("/")
        self.assertEqual(self.streams(out, "a:0"), "48000,2")
        voice, mix = samples(self.root / "media/voice.wav"), samples(out, 2)[::2]
        lags = []
        for second in (.5, 1, 1.5, 2, 2.5, 3):
            start, size = int(second * RATE), 2400
            piece = voice[start:start + size]; scores = {}
            for lag in range(-300, 301):
                other = mix[start + lag:start + lag + size]
                scores[lag] = sum(a * b for a, b in zip(piece, other)) / math.sqrt(sum(a * a for a in piece) * sum(b * b for b in other))
            lag = max(scores, key=scores.get); lags.append(lag)
            self.assertGreater(scores[lag], .98)
        self.assertLessEqual(max(lags) - min(lags), 2, lags)
        level = lambda data: math.sqrt(sum(x * x for x in data[RATE:3 * RATE]) / (2 * RATE))
        self.assertAlmostEqual(level(mix) / level(voice), 1, delta=.03)

    def test_drawn_captions_are_not_sent_twice(self):
        words = [{"word": "Hello", "start": 0, "end": .5}, {"word": "there.", "start": .5, "end": 1}]
        self.p["media"][1]["transcript"] = {"words": words}
        self.p["tracks"][1]["clips"][0]["subtitles"] = True
        out = self.root / nle.export_project(self.p, self.root).lstrip("/")
        self.assertEqual(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "s", "-show_entries", "stream=codec_name", "-of", "csv=p=0", str(out)],
                                        capture_output=True, text=True).stdout.strip(), "mov_text")
        captions.create(self.p, ["n"])
        self.assertEqual(editor_service.embedded_cues(self.p), [])
        self.assertIn("Hello there.", editor_service.subtitle_text(self.p))


class Words(unittest.TestCase):
    SCRIPT = ("Hi, I'm Vero. Here is a video that a computer imagined, from one sentence. "
              "It starts as noise, and the model cleans it up, step by step, until a scene appears.")

    def timed(self, text):
        return [{"word": w, "start": i * .3, "end": i * .3 + .28} for i, w in enumerate(text.split())]

    def test_lines_break_where_a_reader_would(self):
        lines = [" ".join(w["word"] for _, w in line) for line in captions.phrases(list(enumerate(self.timed(self.SCRIPT))))]
        self.assertEqual(" ".join(lines), self.SCRIPT)
        self.assertEqual(lines[0], "Hi, I'm Vero.")
        self.assertTrue(any("step by step" in line for line in lines), lines)
        self.assertTrue(all(1 < len(line.split()) <= 8 and len(line) <= 42 for line in lines), lines)
        self.assertFalse(any(line.split()[-1] in ("a", "the", "and", "that", "by") for line in lines), lines)

    def test_script_spelling_with_recorded_timing(self):
        heard = self.timed(self.SCRIPT.replace("Here is", "here's"))
        words = generation_context.align_script(self.SCRIPT, {"words": heard})["words"]
        self.assertEqual(" ".join(w["word"] for w in words), self.SCRIPT)
        editor_service.validate_words(words, 60)
        self.assertEqual((words[3]["start"], words[4]["end"]), (heard[3]["start"], heard[3]["end"]))
        other = {"words": self.timed("Something else entirely was said in this recording")}
        self.assertIs(generation_context.align_script(self.SCRIPT, other), other)

    def test_captions_survive_a_new_transcript(self):
        p = {"canvas": {"width": 160, "height": 90}, "media": [{"id": "m", "kind": "audio", "duration": 20, "transcript": {"words": self.timed(self.SCRIPT)}}],
             "tracks": [{"id": "A", "kind": "audio", "clips": [{"id": "n", "mediaId": "m", "start": 2, "in": 0, "out": 15}]}]}
        captions.create(p, ["n"]); before = [(c["text"], c["start"], c["end"]) for c in captions.timeline(p)]
        p["media"][0]["transcript"] = {"words": [{"word": w["word"], "start": w["start"] + .01, "end": w["end"] + .01} for w in self.timed(self.SCRIPT)]}
        self.assertEqual([(c["text"], c["start"], c["end"]) for c in captions.timeline(p)], before)
        gone = captions.edit(p, {"action": "delete", "scope": {"cue_ids": [c["id"] for c in captions.timeline(p)]}})
        self.assertEqual(captions.timeline(gone), [])

    def test_titles_are_not_speech(self):
        p = {"media": [], "tracks": [], "captionTracks": [{"id": "t", "cues": [
            {"id": "a", "text": "How AI makes video", "start": 0, "end": 2, "origin": "lesson-title"},
            {"id": "b", "text": "Hi there", "start": 0, "end": 1, "origin": "transcript"}]}]}
        self.assertEqual([c["text"] for c in editor_service.subtitle_cues(p)], ["Hi there"])


if __name__ == "__main__":
    unittest.main()

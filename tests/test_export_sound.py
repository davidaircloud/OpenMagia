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


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
class Cuts(unittest.TestCase):
    def test_no_black_frame_at_any_cut(self):
        """Clips off the frame grid, a still, a changed speed and a 25 fps overlay."""
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder); (root / "media").mkdir()
            make = lambda *args: subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", *args], check=True)
            make("color=white:s=160x90:r=25:d=6", "-c:v", "libx264", str(root / "media/film.mp4"))
            make("color=white:s=160x90:r=30:d=6", "-c:v", "libx264", str(root / "media/fast.mp4"))
            make("color=white:s=160x90", "-frames:v", "1", str(root / "media/still.png"))
            clips, at = [], 0
            for n, (media, length, extra) in enumerate([("film", 1.13, {}), ("still", .77, {}), ("fast", 1.31, {"speed": {"start": 1.5, "end": 1.5}}),
                                                        ("film", .53, {"zoom": 1.2, "transition": {"type": "dissolve", "dur": .3}}), ("fast", .91, {"in": 1.017})]):
                low = extra.pop("in", 0); rate = extra.get("speed", {}).get("start", 1)
                clips.append({"id": f"c{n}", "mediaId": media, "start": at, "in": low, "out": low + length * rate, "zoom": 1, **extra}); at += length
            over = [{"id": "o1", "mediaId": "film", "start": .4, "in": 0, "out": .83, "zoom": 1}, {"id": "o2", "mediaId": "fast", "start": 1.23, "in": 0, "out": 1.01, "zoom": 1}]
            kinds = {"film": "mp4", "fast": "mp4", "still": "png"}
            p = {"name": "Cuts", "canvas": {"width": 160, "height": 90},
                 "media": [{"id": k, "src": f"media/{k}.{v}", "kind": "image" if v == "png" else "video", "duration": 6, "hasAudio": False} for k, v in kinds.items()],
                 "tracks": [{"id": "V2", "kind": "video", "clips": over}, {"id": "V1", "kind": "video", "clips": clips}]}
            for tracks in (p["tracks"], p["tracks"][1:]):
                out = root / nle.export_project({**p, "tracks": copy.deepcopy(tracks)}, root).lstrip("/")
                raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-vf", "scale=1:1:flags=area", "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout
                self.assertEqual(len(raw), math.ceil(at * nle.FPS))
                self.assertGreater(min(raw), 225, [n for n, level in enumerate(raw) if level < 226])

    def off_grid(self, root):
        """24 fps footage of 5.1667 s, used off the frame grid."""
        (root / "media").mkdir()
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=160x90:r=24", "-frames:v", "124", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(root / "media/film.mp4")], check=True)
        return {"name": "Grid", "canvas": {"width": 160, "height": 90}, "media": [{"id": "film", "src": "media/film.mp4", "kind": "video", "duration": 5.1667, "hasAudio": False}]}

    def count(self, path):
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vf", "scale=1:1", "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout
        return len(raw)

    def test_each_prepared_clip_has_its_own_frames(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder); p = self.off_grid(root); media = {**p["media"][0], "src": str(root / "media/film.mp4")}
            for n, (start, end) in enumerate([(0, 5.18), (5.18, 8.3), (8.3, 13.48)]):
                clip = {"id": f"c{n}", "mediaId": "film", "start": start, "in": 0, "out": end - start, "zoom": 1}
                for mode in ("cover", "contain"):
                    with self.subTest(clip=n, mode=mode):
                        self.assertEqual(self.count(nle.render_video_pre(clip, media, p["canvas"], root, mode=mode)), nle.clip_frames(clip))

    def test_dissolves_between_trimmed_clips_export(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder); p = self.off_grid(root); join = {"items": [{"type": "dissolve", "dur": .5, "edge": "start"}]}
            clips = [{"id": f"c{n}", "mediaId": "film", "start": n * 2.5, "in": .5, "out": 3, "zoom": 1, **({"transition": join} if n else {})} for n in range(4)]
            out = nle.export_project({**p, "tracks": [{"id": "V1", "kind": "video", "clips": clips}]}, root)
            self.assertEqual(self.count(root / out.lstrip("/")), 240)

    def test_clip_lengths_add_up_on_the_timeline(self):
        clips = [{"start": n * .333, "in": 0, "out": .333} for n in range(30)]
        self.assertEqual(sum(nle.clip_frames(c) for c in clips), round(30 * .333 * nle.FPS))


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

    def test_an_avatar_uses_the_script_of_its_voice(self):
        voice = {"id": "v", "generation": {"type": "speech", "prompt": self.SCRIPT}}
        avatar = {"id": "a", "generation": {"type": "avatar", "prompt": "calm", "params": {"audio_media_id": "v"}}}
        script = generation_context.spoken_script
        self.assertEqual(script(avatar, {"media": [voice, avatar]}), self.SCRIPT)
        self.assertEqual(script(avatar, {"media": [avatar]}), "")
        voice["generation"]["type"] = "video"
        self.assertEqual(script(avatar, {"media": [voice, avatar]}), "")
        heard = {"words": self.timed("step -by -step until")}
        self.assertEqual([w["word"] for w in generation_context.align_script("step by step until", heard)["words"]], ["step", "by", "step", "until"])

    def test_captions_survive_a_new_transcript(self):
        p = {"canvas": {"width": 160, "height": 90}, "media": [{"id": "m", "kind": "audio", "duration": 20, "transcript": {"words": self.timed(self.SCRIPT)}}],
             "tracks": [{"id": "A", "kind": "audio", "clips": [{"id": "n", "mediaId": "m", "start": 2, "in": 0, "out": 15}]}]}
        captions.create(p, ["n"]); before = [(c["text"], c["start"], c["end"]) for c in captions.timeline(p)]
        p["media"][0]["transcript"] = {"words": [{"word": w["word"], "start": w["start"] + .01, "end": w["end"] + .01} for w in self.timed(self.SCRIPT)]}
        self.assertEqual([(c["text"], c["start"], c["end"]) for c in captions.timeline(p)], before)
        gone = captions.edit(p, {"action": "delete", "scope": {"cue_ids": [c["id"] for c in captions.timeline(p)]}})
        self.assertEqual(captions.timeline(gone), [])

    def test_a_word_at_a_cut_is_captioned_once(self):
        words = self.timed("The computer learned from many videos. It works well.")
        clip = lambda name, low, high: {"id": name, "mediaId": "m", "start": low, "in": low, "out": high}
        p = {"canvas": {"width": 160, "height": 90}, "media": [{"id": "m", "kind": "video", "duration": 9, "transcript": {"words": words}}],
             "tracks": [{"id": "V", "kind": "video", "clips": [clip("a", 0, 1.1), clip("b", 1.1, 9)]}]}
        captions.create(p, ["a", "b"])
        self.assertEqual(" ".join(c["text"] for c in captions.timeline(p)), "The computer learned from many videos. It works well.")
        whole = {**p, "captionTracks": [], "tracks": [{"id": "V", "kind": "video", "clips": [clip("a", 0, 9)]}]}
        captions.create(whole, ["a"])
        whole["tracks"][0]["clips"] = [clip("a", 0, 1.1), {**clip("b", 1.1, 9), "captionSourceId": "a"}]
        loose = captions.edit(whole, {"action": "detach", "scope": {"all": True}})
        self.assertEqual([c["text"] for c in captions.timeline(loose)], ["The computer learned from many videos.", "It works well."])

    def test_presenter_words_stay_full_size_in_a_lesson(self):
        cue = {"text": "Hi", "start": 0, "end": 2, "style": {}, "owner_clip_id": "a", "origin": "transcript"}
        clip = {"id": "a", "mediaId": "m", "start": 0, "in": 0, "out": 2, "zoom": .3, "mask": {"enabled": True, "type": "circle"}}
        p = {"canvas": {"width": 160, "height": 90}, "tracks": [{"id": "V", "kind": "video", "clips": [clip]}]}
        self.assertIn("group", captions.frame_items(p, [cue], 1)[0])
        clip["lessonPresenter"] = True
        self.assertNotIn("group", captions.frame_items(p, [cue], 1)[0])

    def test_titles_are_not_speech(self):
        p = {"media": [], "tracks": [], "captionTracks": [{"id": "t", "cues": [
            {"id": "a", "text": "How AI makes video", "start": 0, "end": 2, "origin": "lesson-title"},
            {"id": "b", "text": "Hi there", "start": 0, "end": 1, "origin": "transcript"}]}]}
        self.assertEqual([c["text"] for c in editor_service.subtitle_cues(p)], ["Hi there"])


if __name__ == "__main__":
    unittest.main()

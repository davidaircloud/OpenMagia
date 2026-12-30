"""Samples prepared for the timeline preview."""
import array
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import sound_preview


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
class SoundPreview(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory(); self.addCleanup(holder.cleanup)
        self.root = Path(holder.name); cache = self.root / "cache"; cache.mkdir()
        patch = mock.patch.object(sound_preview, "folder", return_value=cache); patch.start(); self.addCleanup(patch.stop)

    def make(self, name, *source):
        path = self.root / name
        subprocess.run(["ffmpeg", "-v", "error", *source, str(path)], check=True)
        return path

    def test_mono_voice_plays_at_full_level_on_both_sides(self):
        voice = self.make("voice.wav", "-f", "lavfi", "-i", "sine=frequency=300:sample_rate=48000:duration=1", "-c:a", "pcm_s16le")
        ready = sound_preview.samples(voice); data = array.array("h", ready.read_bytes())
        self.assertEqual(len(data), 96000)
        self.assertEqual(data[::2], data[1::2])
        self.assertEqual(data[::2].tobytes(), voice.read_bytes()[-96000:])
        with mock.patch.object(sound_preview.nle, "run") as run:
            self.assertEqual(sound_preview.samples(voice), ready); run.assert_not_called()

    def test_video_sound_is_read_and_silent_files_are_refused(self):
        film = self.make("film.mp4", "-f", "lavfi", "-i", "color=black:s=64x64:d=1", "-f", "lavfi", "-i", "sine=duration=1:sample_rate=44100", "-shortest")
        self.assertAlmostEqual(sound_preview.samples(film).stat().st_size / 4 / 48000, 1, delta=.06)
        with self.assertRaises(ValueError):
            sound_preview.samples(self.make("quiet.mp4", "-f", "lavfi", "-i", "color=black:s=64x64:d=1"))
        self.assertEqual(list(sound_preview.folder().glob("*.part")), [])

    def test_changed_speed_keeps_the_pitch_and_the_timeline_length(self):
        voice = self.make("voice.wav", "-f", "lavfi", "-i", "sine=frequency=300:sample_rate=48000:duration=3")
        values = {"in": "0.5", "out": "2.5", "start": "1.25", "end": "1.25", "from": "0.5", "to": "2.5"}
        data = array.array("h", sound_preview.retimed(voice, values).read_bytes())[::2]
        self.assertAlmostEqual(len(data) / 48000, 1.6, delta=.01)
        middle = data[12000:60000]; crossings = sum(a < 0 <= b for a, b in zip(middle, middle[1:]))
        self.assertAlmostEqual(crossings, 300, delta=6)
        ramp = sound_preview.retimed(voice, {**values, "end": "2"})
        self.assertNotEqual(ramp, sound_preview.retimed(voice, values))
        with self.assertRaises(ValueError):
            sound_preview.retimed(voice, {**values, "start": "90"})

    def test_oldest_prepared_sounds_are_removed_first(self):
        import os
        files = [sound_preview.folder() / f"{n}.pcm" for n in range(3)]
        for n, file in enumerate(files):
            file.write_bytes(b"0" * 10); os.utime(file, (n, n))
        sound_preview.trim(files[2], limit=20)
        self.assertEqual([f.exists() for f in files], [False, True, True])


if __name__ == "__main__":
    unittest.main()

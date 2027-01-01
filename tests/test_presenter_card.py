"""The exported picture matches the preview for a moved picture and a rounded card."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import nle

CANVAS = {"width": 320, "height": 180}


@unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg is needed")
class PresenterCard(unittest.TestCase):
    def frame(self, **fields):
        """RGB rows of one exported frame of a plain green clip."""
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "green.mp4"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=0x00c000:s=320x180:r=24:d=1", "-pix_fmt", "yuv420p", str(source)], check=True)
            clip = {"id": "c", "mediaId": "m", "start": 0, "in": 0., "out": .25, **fields}
            out = nle.render_video_pre(clip, {"id": "m", "kind": "video", "src": str(source), "duration": 1}, CANVAS, Path(folder))
            path = out[0] if isinstance(out, tuple) else out
            raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], check=True, capture_output=True).stdout
        return lambda x, y: raw[(y * 320 + x) * 3 + 1]

    def test_a_zoomed_picture_can_move_without_black_edges(self):
        green = self.frame(zoom=1.2, position={"x": -10, "y": 0})
        self.assertTrue(all(green(x, 90) > 120 for x in (1, 160, 318)))

    def test_moving_too_far_shows_the_background(self):
        green = self.frame(zoom=1., position={"x": -25, "y": 0})
        self.assertGreater(green(200, 90), 120)
        self.assertLess(green(300, 90), 40)

    def test_a_rounded_card_has_round_corners_and_straight_sides(self):
        green = self.frame(mask={"enabled": True, "type": "rounded", "x": 50, "y": 50, "width": 50, "height": 80, "invert": False})
        self.assertGreater(green(160, 90), 120)
        self.assertGreater(green(84, 90), 120)
        self.assertLess(green(81, 19), 40)
        self.assertLess(green(40, 90), 40)


if __name__ == "__main__":
    unittest.main()

"""A tall project keeps its exact shape in every video engine."""
import copy
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

import editor_service
import huashu_motion
import motion_tools
import production_service as production
import server
from tests.test_editor_tools import fixture


def change(project, canvas):
    return editor_service.propose(project, {"revision": editor_service.revision(project), "operations": [
        {"op": "project", "fields": {"canvas": canvas}}]})


class PortraitCanvas(unittest.TestCase):
    def test_a_tall_canvas_can_be_set_without_touching_clips(self):
        project = fixture()
        before = copy.deepcopy(project["tracks"])
        changed = change(project, {"width": 720, "height": 1280})
        self.assertEqual(changed["canvas"], {"width": 720, "height": 1280})
        self.assertEqual(changed["tracks"], before)
        self.assertNotEqual(project.get("canvas"), changed["canvas"])

    def test_impossible_sizes_are_refused(self):
        for canvas in ({"width": 720, "height": 0}, {"width": True, "height": 1280},
                       {"width": 720, "height": 1280, "extra": 1}, {"width": 720.5, "height": 1280}):
            with self.assertRaisesRegex(ValueError, "Canvas requires"):
                change(fixture(), canvas)

    def test_exact_portrait_reaches_the_video_model(self):
        params = server.clamp_generation_params({"width": 576, "height": 1024}, "video")
        self.assertEqual((params["width"], params["height"]), (576, 1024))
        app = SimpleNamespace(default_params=server.default_params, clamp_generation_params=server.clamp_generation_params,
                              active_image_model=lambda: "h3-image")
        scene = production.new_scene(app, {"canvas": {"width": 720, "height": 1280}}, "test", "test", "video", {})
        self.assertEqual((scene["params"]["width"], scene["params"]["height"]), (576, 1024))


class PortraitFilm(unittest.TestCase):
    def resized(self, html):
        with tempfile.TemporaryDirectory() as folder:
            page = Path(folder) / "index.html"
            page.write_text(html)
            huashu_motion.set_film_canvas(folder, {"width": 720, "height": 1280})
            return page.read_text()

    def test_film_and_drawing_surface_get_the_new_size(self):
        html = self.resized('<div data-composition-id="film" data-width="1920" data-height="1080">'
                            '<canvas id="c" width="1920" height="1080"></canvas></div>')
        self.assertIn('data-width="720" data-height="1280"', html)
        self.assertIn(' width="720" height="1280"', html)
        self.assertNotIn("scale(", html)

    def test_a_film_without_one_composition_is_refused(self):
        with self.assertRaisesRegex(ValueError, "one native film"):
            self.resized("<html>no composition</html>")

    def test_tall_videos_get_the_template_that_fits_them(self):
        self.assertEqual(motion_tools.pick_template("big words", {"width": 720, "height": 1280}), "whiteboard")
        self.assertNotEqual(motion_tools.pick_template("big words", {"width": 1280, "height": 720}), "whiteboard")


if __name__ == "__main__":
    unittest.main()

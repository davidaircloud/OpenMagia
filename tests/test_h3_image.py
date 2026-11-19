import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import h3_image
import server


class H3ImageTests(unittest.TestCase):
    def test_image_selection_requires_install_and_persists_independently(self):
        with tempfile.TemporaryDirectory() as temp:
            settings = Path(temp) / "model-sources.json"
            with patch.object(server, "MODEL_SOURCE_FILE", settings), patch.object(
                server, "_saved_model_sources", {"h3_bin": "/video/engine"}
            ), patch.object(h3_image, "state", return_value={"ready": False}) as state:
                with self.assertRaises(ValueError):
                    server.select_model_source("image_backend", model_id="h3-image", role="image_generation")
                state.return_value = {"ready": True}
                server.select_model_source("image_backend", model_id="h3-image", role="image_generation")
                self.assertEqual(json.loads(settings.read_text()), {
                    "h3_bin": "/video/engine", "image_model": "h3-image",
                })
                self.assertEqual(server.active_image_model(), "h3-image")
                state.return_value = {"ready": False}
                self.assertEqual(server.active_image_model(), "h3")

    def test_render_contract_preserves_order_and_uses_native_schedule(self):
        params = server.clamp_generation_params({
            "image_model": "h3-image", "width": 4097, "height": 2304,
            "seed": 7, "steps": 30, "frames": 56,
        }, "image")
        self.assertEqual((params["width"], params["height"], params["steps"], params["frames"]),
                         (4096, 2304, 6, 1))
        cmd = h3_image.command({
            **params, "prompt": "- Edit <Picture 2>", "references": ["/a.png", "/b.png"],
            "output": "/out.png",
        })
        self.assertIn("--prompt=- Edit <Picture 2>", cmd)
        self.assertEqual(cmd[-4:], ["--reference", "/a.png", "--reference", "/b.png"])
        self.assertNotIn("--steps", cmd)
        self.assertNotIn("--progress", cmd)

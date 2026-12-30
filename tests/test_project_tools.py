import base64
import copy
import os
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

import openmagia_mcp
import project_tools


class ProjectToolsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.projects = {"demo": {"slug": "demo", "name": "Demo", "media": [], "tracks": [], "canvas": {"width": 512, "height": 512}}}
        self.active = "demo"

        def create(name):
            project = {"slug": name.lower().replace(" ", "-"), "name": name, "media": [], "tracks": [], "canvas": {}}
            self.projects[project["slug"]] = project
            self.active = project["slug"]
            return copy.deepcopy(project)

        def save(project):
            self.projects[project["slug"]] = copy.deepcopy(project)

        def add_media(project, target, name, kind, source):
            item = {"id": "m1", "name": name, "kind": kind, "src": str(target), "duration": 0, "w": 10, "h": 10, "hasAudio": False}
            project["media"].append(item)
            return item

        self.app = SimpleNamespace(
            lock=threading.RLock(), active_slug=lambda: self.active,
            list_projects=lambda: [{"slug": slug, "name": p["name"]} for slug, p in self.projects.items()],
            create_project=create, save_project=save, set_active=lambda slug: setattr(self, "active", slug),
            load_project=lambda: copy.deepcopy(self.projects[self.active]),
            proj_uploads_dir=lambda project: self.root / project["slug"] / "uploads",
            proj_media_dir=lambda project: self.root / project["slug"] / "media",
            sniff_kind=lambda head, ext: "image", add_media=add_media, nle=None)

    def test_create_project_asks_first_then_creates_and_opens(self):
        preview = project_tools.handle(self.app, "project-create", {"name": "OpenMagia promo"})
        self.assertFalse(preview["confirmed"])
        self.assertIn("in place of “demo”", preview["message"])
        self.assertNotIn("openmagia-promo", self.projects)
        made = project_tools.handle(self.app, "project-create", {"name": "OpenMagia promo", "aspect": "16:9", "confirmed": True})
        self.assertEqual(made["project"], "openmagia-promo")
        self.assertEqual(self.active, "openmagia-promo")
        self.assertEqual(self.projects["openmagia-promo"]["canvas"], {"width": 896, "height": 512})
        self.assertIn("revision", made)

    def test_exports_are_found_in_projects_that_are_not_open(self):
        self.projects["lesson"] = {"slug": "lesson", "name": "Lesson", "media": [], "tracks": []}
        self.app.proj_dir = lambda slug: self.root / slug
        for age, (slug, name) in enumerate((("lesson", "OpenMagia-Lesson-1-captioned.mp4"), ("lesson", "OpenMagia-Lesson-1.mp4"),
                                            ("lesson", "gen-1.mp4"), ("demo", "OpenMagia-Demo-1.mp4"))):
            folder = self.root / slug / "media"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / name).write_bytes(b"x")
            os.utime(folder / name, (1000 - age, 1000 - age))
        found = project_tools.handle(self.app, "export-list", {})["exports"]
        self.assertEqual([item["file"] for item in found], ["OpenMagia-Lesson-1-captioned.mp4", "OpenMagia-Demo-1.mp4"])
        self.assertTrue(Path(found[0]["path"]).is_file())
        self.assertEqual(project_tools.handle(self.app, "export-list", {"slug": "demo"})["total"], 1)
        self.assertEqual(self.active, "demo")
        with self.assertRaisesRegex(ValueError, "list_projects"):
            project_tools.handle(self.app, "export-list", {"slug": "../demo"})

    def test_open_project_is_confirmed(self):
        self.projects["other"] = {"slug": "other", "name": "Other", "media": [], "tracks": []}
        self.assertFalse(project_tools.handle(self.app, "project-open", {"slug": "other"})["confirmed"])
        self.assertEqual(self.active, "demo")
        project_tools.handle(self.app, "project-open", {"slug": "other", "confirmed": True})
        self.assertEqual(self.active, "other")
        with self.assertRaisesRegex(ValueError, "No project"):
            project_tools.handle(self.app, "project-open", {"slug": "missing"})

    def test_import_media_by_path_and_by_data(self):
        shot = self.root / "shot.png"
        shot.write_bytes(b"\x89PNG....")
        result = project_tools.import_media(self.app, {"project": "demo", "path": str(shot)})
        self.assertEqual(result["media"]["name"], "shot")
        self.assertEqual(len(list((self.root / "demo" / "uploads").iterdir())), 1)
        result = project_tools.import_media(self.app, {"project": "demo", "name": "screen.png",
                                                       "data_base64": base64.b64encode(b"\x89PNG..").decode()})
        self.assertEqual(result["media"]["name"], "screen")

    def test_import_media_refuses_other_files(self):
        notes = self.root / "notes.txt"
        notes.write_text("secret")
        with self.assertRaisesRegex(ValueError, "Only images"):
            project_tools.import_media(self.app, {"project": "demo", "path": str(notes)})
        with self.assertRaisesRegex(ValueError, "absolute"):
            project_tools.import_media(self.app, {"project": "demo", "path": "shot.png"})
        with self.assertRaisesRegex(ValueError, "either"):
            project_tools.import_media(self.app, {"project": "demo"})

    def test_mcp_lists_the_new_tools(self):
        names = {tool["name"] for tool in openmagia_mcp.respond({"id": 1, "method": "tools/list"})["result"]["tools"]}
        self.assertTrue({"list_projects", "create_project", "open_project", "import_media", "list_magia_suggestions",
                         "refresh_magia_suggestion", "dismiss_magia_suggestion"} <= names)


if __name__ == "__main__":
    unittest.main()

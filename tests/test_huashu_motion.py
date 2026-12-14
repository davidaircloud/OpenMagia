import base64
import hashlib
import io
import json
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import huashu_motion


def tarball(path, files, links=()):
    with tarfile.open(path, "w:gz") as archive:
        for name, text in files.items():
            data = text.encode()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o755 if name.endswith(".js") else 0o644
            archive.addfile(info, io.BytesIO(data))
        for name, target in links:
            info = tarfile.TarInfo(name)
            info.type = tarfile.SYMTYPE
            info.linkname = target
            archive.addfile(info)
    return path


def integrity(path):
    return "sha512-" + base64.b64encode(hashlib.sha512(Path(path).read_bytes()).digest()).decode()


class HuashuMotionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        addons = self.root / "addons"
        home = addons / "huashu-motion"
        self.patches = [mock.patch.object(huashu_motion, name, value) for name, value in {
            "ADDONS": addons, "HOME": home, "PACKAGE": home / "package", "NODE_HOME": home / "node", "BIN": home / "bin",
            "DATA_HOME": home / "home", "RECEIPT": home / "installed.json"}.items()]
        for patch in self.patches:
            patch.start()
        addons.mkdir()

    def tearDown(self):
        for patch in reversed(self.patches):
            patch.stop()
        self.tmp.cleanup()

    def package(self):
        return tarball(self.root / "pkg.tgz", {
            "package/package.json": json.dumps({"version": huashu_motion.VERSION}),
            "package/cli/om.js": "// om",
            "package/skills/huashu-motion/SKILL.md": "# huashu-motion\nrules",
            "package/studio/index.html": "studio",
            "package/LICENSE": "MIT License",
        })

    def fake_install(self, archive, node_ok=True):
        def download(url, target, report, label):
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(Path(archive).read_bytes())
            report(label, 100)
            return target
        node = {"ok": node_ok, "path": "/usr/bin/node", "version": "v22.24.0", "source": "system"}
        version = mock.Mock(returncode=0, stdout=huashu_motion.VERSION + "\n", stderr="")
        return [mock.patch.object(huashu_motion, "_download", side_effect=download),
                mock.patch.object(huashu_motion, "PACKAGE_INTEGRITY", integrity(archive)),
                mock.patch.object(huashu_motion, "find_node", return_value=node),
                mock.patch.object(huashu_motion.subprocess, "run", return_value=version),
                mock.patch.object(huashu_motion, "find_ffmpeg", return_value={"ok": True, "path": "ffmpeg", "ffprobe": "ffprobe"})]

    def run_install(self, archive, **kwargs):
        patches = self.fake_install(archive)
        for patch in patches:
            patch.start()
        try:
            messages = []
            receipt = huashu_motion.install(lambda message, progress=None: messages.append(message), **kwargs)
        finally:
            for patch in reversed(patches):
                patch.stop()
        return receipt, messages

    def test_install_verifies_unpacks_skips_studio_and_writes_receipt(self):
        receipt, messages = self.run_install(self.package())
        self.assertTrue((huashu_motion.PACKAGE / "cli" / "om.js").is_file())
        self.assertTrue(huashu_motion.skill_file().is_file())
        self.assertFalse((huashu_motion.PACKAGE / "studio").exists())
        self.assertFalse((huashu_motion.HOME / "downloads").exists())
        self.assertEqual(receipt["receipt"], [str(huashu_motion.HOME.resolve())])
        self.assertEqual(json.loads(huashu_motion.RECEIPT.read_text())["version"], huashu_motion.VERSION)
        self.assertIn("Unpacking Huashu Motion", messages)
        with mock.patch.object(huashu_motion, "find_node", return_value={"ok": True, "path": "node", "version": "v22", "source": "system"}):
            current = huashu_motion.state()
            self.assertTrue(current["installed"])
            self.assertIn("rules", huashu_motion.skill_markdown())

    def test_checksum_mismatch_installs_nothing(self):
        archive = self.package()
        patches = self.fake_install(archive)
        patches[1] = mock.patch.object(huashu_motion, "PACKAGE_INTEGRITY", "sha512-" + base64.b64encode(b"x" * 64).decode())
        for patch in patches:
            patch.start()
        try:
            with self.assertRaisesRegex(ValueError, "checksum"):
                huashu_motion.install(lambda *args: None)
        finally:
            for patch in reversed(patches):
                patch.stop()
        self.assertFalse(huashu_motion.PACKAGE.exists())
        self.assertFalse(huashu_motion.RECEIPT.exists())

    def test_extraction_rejects_path_traversal_and_links_in_the_package(self):
        bad = tarball(self.root / "bad.tgz", {"package/../../escape.txt": "x"})
        with self.assertRaisesRegex(ValueError, "Unexpected file"):
            huashu_motion._extract_tar(bad, self.root / "out", "package")
        linked = tarball(self.root / "link.tgz", {"package/a.txt": "x"}, links=[("package/b", "/etc/passwd")])
        with self.assertRaisesRegex(ValueError, "Unexpected link"):
            huashu_motion._extract_tar(linked, self.root / "out2", "package")
        self.assertFalse((self.root / "escape.txt").exists())

    def test_node_archive_links_must_stay_inside_the_archive(self):
        good = tarball(self.root / "node.tgz", {"node-v1/lib/npm-cli.js": "x"},
                       links=[("node-v1/bin/npm", "../lib/npm-cli.js")])
        huashu_motion._extract_tar(good, self.root / "ok", "node-v1")
        self.assertTrue((self.root / "ok" / "node-v1" / "bin" / "npm").is_symlink())
        bad = tarball(self.root / "node-bad.tgz", {"node-v1/a": "x"}, links=[("node-v1/bin/x", "../../../outside")])
        with self.assertRaisesRegex(ValueError, "Unsafe link"):
            huashu_motion._extract_tar(bad, self.root / "no", "node-v1")

    def test_uninstall_removes_only_the_receipted_folder(self):
        self.run_install(self.package())
        neighbour = huashu_motion.ADDONS / "ffmpeg"
        neighbour.mkdir()
        result = huashu_motion.uninstall()
        self.assertEqual(result["removed"], str(huashu_motion.HOME.resolve()))
        self.assertFalse(huashu_motion.HOME.exists())
        self.assertTrue(neighbour.exists())
        with self.assertRaisesRegex(ValueError, "not installed"):
            huashu_motion.uninstall()

    def test_uninstall_refuses_a_receipt_for_another_folder(self):
        huashu_motion.HOME.mkdir()
        huashu_motion.RECEIPT.write_text(json.dumps({"receipt": [str(self.root)]}))
        with self.assertRaisesRegex(ValueError, "safe"):
            huashu_motion.uninstall()
        self.assertTrue(huashu_motion.HOME.exists())

    def test_uninstall_cleans_a_failed_first_install(self):
        (huashu_motion.HOME / "downloads").mkdir(parents=True)
        huashu_motion.uninstall()
        self.assertFalse(huashu_motion.HOME.exists())

    def test_om_runs_with_every_cache_inside_the_addon(self):
        with mock.patch.object(huashu_motion, "find_node", return_value={"ok": True, "path": "/opt/node/bin/node", "version": "v22", "source": "private"}):
            env = huashu_motion.om_env({"PATH": "/usr/bin", "HOME": "/Users/someone"})
        for key in ("OM_HOME", "OM_MUSIC", "OM_SAMPLES", "HOME"):
            self.assertTrue(env[key].startswith(str(huashu_motion.HOME)), key)
        self.assertTrue(env["PATH"].startswith("/opt/node/bin"))

    def test_skill_entry_is_an_engine_skill_with_notices(self):
        with mock.patch.object(huashu_motion, "find_node", return_value={"ok": False}):
            entry = huashu_motion.skill_entry()
        self.assertEqual(entry["kind"], "engine")
        self.assertFalse(entry["installed"])
        names = [row["name"] for row in entry["notices"]]
        self.assertIn("Huashu Motion", names)
        self.assertTrue(any(name.startswith("GSAP") for name in names))

    def test_missing_ffprobe_is_installed_into_the_addon(self):
        archive = tarball(self.root / "ffprobe.tgz", {"package/ffprobe": "binary", "package/ffprobe.exe": "binary",
                                                       "package/README.md": "x"})
        def download(url, target, report, label):
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.read_bytes())
            return target
        key = huashu_motion.platform_key()
        build = (huashu_motion.FFPROBE_BUILDS.get(key) or ("u", "", 1))[0], integrity(archive), 1
        with mock.patch.object(huashu_motion, "_download", side_effect=download), \
             mock.patch.dict(huashu_motion.FFPROBE_BUILDS, {key: build}):
            huashu_motion.HOME.mkdir()
            huashu_motion._install_ffprobe(lambda *args: None)
        name = "ffprobe.exe" if key.startswith("win") else "ffprobe"
        self.assertTrue((huashu_motion.BIN / name).is_file())
        self.assertFalse((huashu_motion.BIN / "README.md").exists())
        env = huashu_motion.om_env({"PATH": "/usr/bin"})
        self.assertIn(str(huashu_motion.BIN), env["PATH"])

    def test_install_refuses_without_ffmpeg_and_fetches_ffprobe_when_missing(self):
        patches = self.fake_install(self.package())[:4]
        for patch in patches:
            patch.start()
        try:
            with mock.patch.object(huashu_motion, "find_ffmpeg", return_value={"ok": False, "path": "", "ffprobe": ""}):
                with self.assertRaisesRegex(ValueError, "Generation tools"):
                    huashu_motion.install(lambda *args: None)
            with mock.patch.object(huashu_motion, "find_ffmpeg", return_value={"ok": False, "path": "ffmpeg", "ffprobe": ""}), \
                 mock.patch.object(huashu_motion, "_install_ffprobe") as ffprobe:
                huashu_motion.install(lambda *args: None)
                ffprobe.assert_called_once()
        finally:
            for patch in reversed(patches):
                patch.stop()

    def test_update_message_never_moves_past_the_tested_pin(self):
        self.assertIn("up to date", huashu_motion.update_message(huashu_motion.VERSION))
        self.assertIn("after testing", huashu_motion.update_message("9.9.9"))

    def test_gsap_is_never_committed_to_openmagia(self):
        root = Path(huashu_motion.__file__).resolve().parent
        tracked = [p for p in root.rglob("*") if "gsap" in p.name.lower()
                   and not any(part in ("addons", ".git", "projects", "node_modules") for part in p.relative_to(root).parts)]
        self.assertEqual(tracked, [])


class EngineSkillRouteTests(unittest.TestCase):
    def test_install_job_reports_ready_and_errors(self):
        import server
        with mock.patch.object(server.huashu_motion, "install") as install, \
             mock.patch.object(server.huashu_motion, "find_chrome", return_value={"ok": True}):
            server.install_engine_skill()
            install.assert_called_once()
        self.assertEqual(server.model_installs["huashu-motion"]["status"], "ready")
        with mock.patch.object(server.huashu_motion, "install", side_effect=ValueError("no network")):
            server.install_engine_skill()
        self.assertEqual(server.model_installs["huashu-motion"], {"status": "error", "message": "no network"})
        server.model_installs.pop("huashu-motion", None)

    def test_ui_offers_skills_tab_engine_card_and_license_rows(self):
        root = Path(huashu_motion.__file__).resolve().parent
        app = (root / "app.js").read_text()
        self.assertIn('data-model-tab="skills"', app)
        self.assertIn("/api/skills/engines/", app)
        self.assertIn("openEngineSkillDetail", app)
        self.assertIn('data-skill-filter="engine"', (root / "index.html").read_text())
        self.assertIn("Huashu Motion", (root / "NOTICE.md").read_text())


TEMPLATE = {"id": "kinetic-type", "name": "Kinetic type", "summary": "Words are the actors.", "aspect": "16:9",
            "width": 1920, "height": 1080, "duration": 8,
            "fields": [{"id": "titleWord", "label": "Title word"}, {"id": "item1", "label": "Item 1"},
                       {"id": "item1Sub", "label": "Item 1 sub"}]}


class QuickFilmTests(unittest.TestCase):
    def test_field_names_are_readable_and_only_words_are_offered(self):
        self.assertEqual(huashu_motion.humanize("item1Sub"), "Item 1 sub")
        self.assertEqual(huashu_motion.humanize("titleWord"), "Title word")
        self.assertTrue(huashu_motion.text_field({"id": "title", "type": "string", "value": "Hello"}))
        for variable in ({"id": "palette", "type": "string", "value": "[[1]]"},
                         {"id": "shotImage", "type": "string", "value": "assets/chart.png"},
                         {"id": "duration", "type": "number", "value": 8},
                         {"id": "series", "type": "string", "value": "{}"}):
            self.assertFalse(huashu_motion.text_field(variable), variable["id"])

    def test_every_quick_field_has_an_everyday_name_example_and_group(self):
        for template_id, fields in huashu_motion.FIELD_GUIDE.items():
            self.assertIn(template_id, huashu_motion.QUICK_TEMPLATES)
            for var_id in fields:
                info = huashu_motion.field_info(template_id, var_id)
                self.assertNotIn(" sub", info["label"].lower())
                self.assertIn("Example:", info["help"])
                self.assertTrue(info["group"])
        self.assertEqual(huashu_motion.field_info("kinetic-type", "item2Key")["label"], "Word to color")
        self.assertTrue(huashu_motion.field_info("kinetic-type", "item3")["optional"])
        self.assertFalse(huashu_motion.field_info("kinetic-type", "item1")["optional"])
        self.assertEqual(huashu_motion.field_info("other", "item1Sub")["label"], "Item 1 sub")

    def test_storytime_and_image_templates_are_not_offered(self):
        for hidden in ("storytime", "talking-head", "object-3d", "ui-space", "vox-collage"):
            self.assertNotIn(hidden, huashu_motion.QUICK_TEMPLATES)

    def test_words_without_a_model_fill_in_order_and_never_keep_defaults(self):
        words = huashu_motion.plain_fill(TEMPLATE, "Meet Nova. It plans your day.")
        self.assertEqual(words, {"titleWord": "Meet Nova.", "item1": "It plans your day.", "item1Sub": ""})

    def test_model_words_keep_only_known_fields(self):
        words = huashu_motion.parse_fill({"titleWord": "  Meet   Nova ", "evil": "x", "item1": ["no"]}, TEMPLATE)
        self.assertEqual(words, {"titleWord": "Meet Nova"})
        prompt = huashu_motion.fill_instruction(TEMPLATE, "A launch film", {"titleWord": "Nova"})
        self.assertIn("item1Sub", prompt)
        self.assertNotIn("- titleWord: Title word", prompt)

    def test_make_film_runs_new_set_render_in_order(self):
        calls = []
        def fake_run(args, cwd, timeout=120, on_process=None):
            calls.append(list(args))
            if args[0] == "new":
                Path(args[1]).mkdir(parents=True)
                (Path(args[1]) / "index.html").write_text('<!doctype html>\n<html lang="en"><body></body></html>')
            if args[0] == "render":
                out = Path(args[1]) / "out"
                out.mkdir(parents=True)
                (out / "film-v1.mp4").write_bytes(b"mp4")
                return str(out / "film-v1.mp4") + "\n"
            return ""
        with tempfile.TemporaryDirectory() as folder, \
             mock.patch.object(huashu_motion, "state", return_value={"ready": True}), \
             mock.patch.object(huashu_motion, "_run", side_effect=fake_run):
            work = Path(folder) / "motion" / "abc"
            film = huashu_motion.make_film(work, "kinetic-type", {"titleWord": "Meet Nova", "bad key": "x", "item1": ""})
            self.assertEqual(film.name, "film-v1.mp4")
            self.assertIn('<html data-om-signature="off" lang="en">', (work / "index.html").read_text())
        self.assertEqual([c[0] for c in calls], ["new", "set", "render"])
        self.assertEqual(calls[0][-2:], ["--template", "kinetic-type"])
        self.assertEqual(calls[1][1:3], ["titleWord=Meet Nova", "item1="])
        self.assertIn("--silent", calls[2])

    def test_make_film_refuses_hidden_templates(self):
        with self.assertRaises(ValueError):
            huashu_motion.make_film("/tmp/x", "storytime", {})


class MotionGenerateRouteTests(unittest.TestCase):
    def test_motion_values_use_typed_words_then_the_prompt(self):
        import server
        scene = {"prompt": "Meet Nova. It plans your day.",
                 "motion": {"template": "kinetic-type", "fields": {"item1": "Plan"}, "duration": 12}}
        with mock.patch.object(server, "magia_model_available", return_value=False):
            values, used_model = server.motion_values(scene, TEMPLATE)
        self.assertFalse(used_model)
        self.assertEqual(values, {"titleWord": "Meet Nova.", "item1": "Plan", "item1Sub": "It plans your day.",
                                  "duration": 12.0})

    def test_left_out_pages_stay_empty_and_are_never_written(self):
        import server
        scene = {"prompt": "Meet Nova. It plans your day. Third line.",
                 "motion": {"template": "kinetic-type", "fields": {"item1": "Plan"}, "off": ["item1Sub"]}}
        with mock.patch.object(server, "magia_model_available", return_value=False):
            values, _ = server.motion_values(scene, TEMPLATE)
        self.assertEqual(values["item1Sub"], "")
        self.assertEqual(values["titleWord"], "Meet Nova.")

    def test_write_from_prompt_button_and_grouped_fields_are_in_the_panel(self):
        root = Path(__file__).resolve().parents[1]
        html = (root / "index.html").read_text(encoding="utf-8")
        script = (root / "app.js").read_text(encoding="utf-8")
        self.assertIn('id="motionWordsBtn" class="inlineRefine"', html)
        self.assertIn("written from your prompt when the film is made", html)
        self.assertIn("api('/api/motion/words'", script)
        self.assertIn("data-motion-remove", script)
        self.assertIn("motion:{template:template.id,fields,off,", script)

    def test_motion_scenes_stay_out_of_the_h3_queue(self):
        import copy
        import server
        persisted = {"slug": "test", "sheets": [], "media": [],
                     "scenes": [{"id": "film", "status": "queued", "video_model": "huashu-motion"},
                                {"id": "shot", "status": "queued"}]}
        with mock.patch.object(server, "active_job", None), mock.patch.object(server, "sheet_active", None), \
             mock.patch.object(server, "queue", []), mock.patch.object(server, "sheet_queue", []), \
             mock.patch.object(server, "load_project_slug", side_effect=lambda slug: copy.deepcopy(persisted)), \
             mock.patch.object(server, "save_project"), mock.patch.object(server, "pump_queue"):
            server.recover_queue({"slug": "test"})
            self.assertEqual(server.queue, ["shot"])

    def test_motion_job_adds_media_and_a_timeline_clip(self):
        import server
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            project = {"slug": "test", "media": [], "tracks": [{"id": "V1", "kind": "video", "clips": []}],
                       "scenes": [{"id": "film", "name": "Scene 1", "status": "queued", "prompt": "Meet Nova",
                                   "video_model": "huashu-motion", "params": {"width": 1920, "height": 1080},
                                   "motion": {"template": "kinetic-type", "fields": {}}}]}
            rendered = root / "render.mp4"
            rendered.write_bytes(b"mp4")
            with mock.patch.object(server, "load_project_slug", return_value=project), \
                 mock.patch.object(server, "save_project"), mock.patch.object(server, "proj_dir", return_value=root), \
                 mock.patch.object(server, "magia_model_available", return_value=False), \
                 mock.patch.object(server.huashu_motion, "templates", return_value=[TEMPLATE]), \
                 mock.patch.object(server.huashu_motion, "make_film", return_value=rendered), \
                 mock.patch.object(server.nle, "probe", return_value={"duration": 8.0, "w": 1920, "h": 1080, "hasAudio": False}), \
                 mock.patch.object(server.nle, "make_thumb", return_value=False), \
                 mock.patch.object(server.nle, "extract_frame", return_value=False), \
                 mock.patch.object(server, "pump_motion"):
                server.run_motion_job("film", "test")
            scene = project["scenes"][0]
            self.assertEqual(scene["status"], "ready", scene.get("error"))
            media = project["media"][0]
            self.assertEqual(media["generation"]["engine"], "huashu-motion")
            self.assertEqual(media["src"], "media/gen-film.mp4")
            clip = project["tracks"][0]["clips"][0]
            self.assertEqual((clip["mediaId"], clip["start"], clip["out"]), (media["id"], 0.0, 8.0))
            self.assertTrue((root / "media" / "gen-film.mp4").is_file())

    def test_generate_panel_offers_motion_and_hides_h3_only_controls(self):
        root = Path(huashu_motion.__file__).resolve().parent
        app = (root / "app.js").read_text()
        self.assertIn("id:'huashu-motion',name:'Huashu Motion',type:'Video'", app)
        self.assertIn("Make motion film", app)
        self.assertIn("option.textContent='Motion film'", app)
        for h3_only in ("#promptSkillBtn", "#guideBtn", ".composerContext", "#sharedStyleDetails"):
            self.assertIn(h3_only, app[app.index("function applyMotionMode"):app.index("async function generateMotion")])
        self.assertIn('id="motionOptions"', (root / "index.html").read_text())


class MotionAgentToolTests(unittest.TestCase):
    def fake_app(self, ready=True):
        import server
        app = mock.Mock()
        app.FPS = 24
        app.lock = mock.MagicMock()
        app.huashu_motion.templates.return_value = [TEMPLATE]
        app.motion_engine_state.return_value = {"ready": ready}
        app.new_motion_scene.side_effect = lambda project, prompt, motion, name=None, scene_id=None: \
            server.new_motion_scene(project, prompt, motion, name, scene_id)
        return app

    def test_mcp_offers_motion_tools(self):
        import openmagia_mcp
        self.assertEqual(openmagia_mcp.SCHEMAS["list_motion_templates"][0], "motion-templates")
        self.assertEqual(openmagia_mcp.SCHEMAS["propose_motion_film"][0], "motion-propose")
        listed = openmagia_mcp.respond({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]
        tool = next(t for t in listed if t["name"] == "propose_motion_film")
        self.assertEqual(tool["inputSchema"]["required"], ["project", "revision", "prompt"])

    def test_template_is_picked_from_the_request(self):
        import motion_tools
        self.assertEqual(motion_tools.pick_template("a whiteboard film about sleep"), "whiteboard")
        self.assertEqual(motion_tools.pick_template("a science explainer about stars"), "kurzgesagt")
        self.assertEqual(motion_tools.pick_template("make a motion film"), "kinetic-type")

    def test_magia_ignores_other_requests_and_explains_a_missing_install(self):
        import motion_tools
        self.assertIsNone(motion_tools.chat(self.fake_app(), {}, "Make the second clip brighter", {}))
        reply = motion_tools.chat(self.fake_app(ready=False), {}, "Make a motion film about bees", {})
        self.assertIn("Settings → Models → Skills", reply["reply"])

    def test_proposal_waits_for_apply_then_runs_on_the_motion_worker(self):
        import server
        import motion_tools
        app = self.fake_app()
        project = {"slug": "test", "scenes": [], "media": [], "tracks": [], "order": [], "productionRequests": []}
        with mock.patch.object(server.huashu_motion, "templates", return_value=[TEMPLATE]), \
             mock.patch("production_service.store", side_effect=lambda app, project, candidate, label, summary, spec: {
                 "candidate": candidate, "label": label, "summary": summary, "spec": spec}) as store:
            result = motion_tools.propose(app, project, {"prompt": "Three steps to focus", "words": {"titleWord": "Focus"},
                                                         "seconds": 9})
        self.assertEqual(result["label"], "Make motion film")
        request = result["candidate"]["productionRequests"][0]
        self.assertEqual((request["action"], request["status"], request["scene_ids"]), ("motion", "approved", []))
        self.assertEqual(request["motion_scene"]["motion"]["fields"], {"titleWord": "Focus"})
        self.assertEqual(project["scenes"], [])
        app.enqueue_motion.assert_not_called()
        app.load_project_slug.return_value = result["candidate"]
        self.assertTrue(motion_tools.owns(app, "test", result["spec"]))
        motion_tools.dispatch(app, "test", result["spec"])
        scene = result["candidate"]["scenes"][0]
        self.assertEqual(scene["video_model"], "huashu-motion")
        self.assertEqual(request["scene_ids"], [scene["id"]])
        app.enqueue_motion.assert_called_once_with(scene["id"], "test")


if __name__ == "__main__":
    unittest.main()

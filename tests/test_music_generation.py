"""Music generation: the YuE 2 request contract and how OpenMagia carries it.

These tests are the guard against the two ways this feature could lie: offering a
control YuE 2 ignores, or rewriting the artist's words on the way to the model.
"""
import unittest
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import ace_music
import server
import yue_prompts as yue
import yue_worker

LYRICS = ("# Kettle Season\n"
          "BPM: 88\n"
          "Key: D minor\n"
          "[Verse]\n"
          "Kettle on the stove again\n"
          "Rain keeps time against the glazing\n\n"
          "[Chorus]\n"
          "Stay a while, the road can wait\n"
          "Morning can have half of me")


class PinnedMusicSelection(unittest.TestCase):
    """Make YuE contract tests independent of which music backend the machine has.

    server.py loads data/model-sources.json into `_saved_model_sources` at
    import, and clamp_music_params / music_request_from_scene / yue_music_state
    branch on the saved `music_model`. A machine with ACE Music as the active
    music backend therefore used to route every YuE scene test through the ACE
    branch (reproduced: the canonical suite's 4 failures + 5 errors). Tests
    that assert YuE behaviour pin the selection explicitly instead of
    inheriting the host's; AceMusicSelection below asserts the ACE behaviour
    the same way.
    """
    def setUp(self):
        patcher = mock.patch.dict(server._saved_model_sources, {"music_model": "yue2"}, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        # A real installed runtime measures its device through a background
        # `yue2 doctor` probe; the device string is irrelevant to these
        # contracts, so stub the probe rather than depend on the install.
        device = mock.patch.object(server, "yue_local_device", return_value="")
        device.start()
        self.addCleanup(device.stop)


class PromptDuration(unittest.TestCase):
    def test_spanish_minutes_and_decimal_minutes(self):
        self.assertEqual(server.music_prompt_duration("durar 2 minutos, coro a doble voz"), 120)
        self.assertEqual(server.music_prompt_duration("1,5 minutos"), 90)

    def test_seconds_and_tempo(self):
        self.assertEqual(server.music_prompt_duration("120 BPM, 45 seconds"), 45)
        self.assertIsNone(server.music_prompt_duration("120 BPM"))

    def test_duration_stays_within_runtime_limits(self):
        self.assertEqual(server.music_prompt_duration("20 minutes"), 600)


class RequestCompiler(unittest.TestCase):
    def test_section_tags_survive_and_words_are_verbatim(self):
        compiled = yue.format_music_request(idea="piano pop", lyrics=LYRICS, song_id="kettle")
        request = compiled["request"]
        self.assertIn("[Verse]", request["lyrics"])
        self.assertIn("[Chorus]", request["lyrics"])
        self.assertIn("Kettle on the stove again", request["lyrics"])
        # A markdown heading and production notes are not singable, so they leave -
        # and the audit says so instead of losing them silently.
        self.assertNotIn("# Kettle Season", request["lyrics"])
        removed = {item["line"]: item.get("moved_to") for item in compiled["audit"]["lyric_lines_removed"]}
        self.assertIsNone(removed["# Kettle Season"])   # dropped, not moved
        self.assertEqual(removed["BPM: 88"], "style tags")

    def test_tempo_and_key_become_style_words_because_there_is_no_field_for_them(self):
        compiled = yue.format_music_request(idea="piano pop", lyrics=LYRICS, song_id="kettle")
        for fragment in ("88 BPM", "D minor"):
            self.assertIn(fragment, compiled["request"]["style"])
        self.assertNotIn("BPM:", compiled["request"]["lyrics"])

    def test_same_input_compiles_to_the_same_request(self):
        first = yue.format_music_request(idea="folk", lyrics="[Verse]\nOne two three", seed=3)["request"]
        second = yue.format_music_request(idea="folk", lyrics="[Verse]\nOne two three", seed=3)["request"]
        self.assertEqual(first, second)

    def test_request_only_carries_fields_the_cli_accepts(self):
        compiled = yue.format_music_request(idea="folk", lyrics="[Verse]\nOne two three", guidance=1.2)
        self.assertEqual(set(compiled["request"]) - {"id", "style", "tags", "lyrics", "cot", "abc",
                                                    "seed", "cfg_scale"}, set())
        for forbidden in ("duration", "seconds", "bpm", "negative_prompt", "reference_audio", "steps"):
            self.assertNotIn(forbidden, compiled["request"])

    def test_instrumental_has_no_vocal_contradiction_and_warns_about_length(self):
        compiled = yue.format_music_request(idea="solo cello", instrumental=True, plan_mode="full")
        self.assertIn("[Instrumental]", compiled["request"]["lyrics"])
        self.assertTrue(compiled["audit"]["instrumental"])
        self.assertIn("instrumental arrangement", compiled["request"]["style"])
        kinds = {warning["kind"] for warning in compiled["audit"]["warnings"]}
        self.assertIn("duration", kinds)
        self.assertFalse(compiled["audit"]["score_generated"])
        self.assertNotIn("abc", compiled["request"])
        self.assertEqual(compiled["request"]["cot"], "full")
        self.assertEqual(compiled["audit"]["sections"],
                         ["Intro", "Instrumental", "Interlude", "Breakdown", "Instrumental", "Outro"])

    def test_artist_score_is_preserved_instead_of_replaced(self):
        score = "X:1\nM:4/4\nK:Dm\nD2 F2 A4 |]"
        compiled = yue.format_music_request(idea="dark strings", instrumental=True,
                                            plan_mode="full", abc=score)
        self.assertEqual(compiled["request"]["abc"], score)
        self.assertFalse(compiled["audit"]["score_generated"])

    def test_instrumental_preserves_the_selected_symbolic_plan(self):
        score = "X:1\nM:4/4\nK:Dm\nD2 F2 A4 |]"
        compiled = yue.format_music_request(idea="solo cello", instrumental=True, plan_mode="melody", abc=score)
        self.assertEqual(compiled["request"]["cot"], "melody")
        self.assertEqual(compiled["audit"]["plan_mode_requested"], "melody")

    def test_direct_instrumental_keeps_style_instead_of_fabricating_a_score(self):
        compiled = yue.format_music_request(idea="ambient synth with bowed bass", instrumental=True, plan_mode="off")
        self.assertEqual(compiled["request"]["cot"], "off")
        self.assertIn("bowed bass", compiled["request"]["style"])
        self.assertNotIn("abc", compiled["request"])

    def test_sung_words_beat_an_instrumental_switch(self):
        compiled = yue.format_music_request(idea="anthem", lyrics="[Verse]\nwords remain", instrumental=True)
        self.assertFalse(compiled["audit"]["instrumental"])
        self.assertIn("words remain", compiled["request"]["lyrics"])

    def test_melody_planning_with_words_is_kept_and_without_a_score_is_still_honest(self):
        # `melody` with no ABC is legitimate when words are sung: the model plans the
        # score itself. It is only the words-less case that cannot end (covered by
        # test_instrumental_without_a_score_never_plans_by_melody).
        compiled = yue.format_music_request(idea="cover", lyrics="[Verse]\nla la", plan_mode="melody")
        self.assertEqual(compiled["request"]["cot"], "melody")
        self.assertEqual(compiled["audit"]["plan_mode_requested"], "melody")
        # An unparseable score is refused rather than silently ignored by the model.
        with self.assertRaises(ValueError):
            yue.format_music_request(idea="cover", lyrics="[Verse]\nla la", plan_mode="melody", abc="not abc at all")
        with self.assertRaises(ValueError):
            yue.format_music_request(idea="", lyrics="", plan_mode="full")

    def test_skill_contract_reaches_the_style_field(self):
        direction = server.compiled_skill_direction("score-underscore")
        compiled = yue.format_music_request(idea="strings", instrumental=True, skill_direction=direction,
                                            skill_id="score-underscore")
        self.assertIn("instrumental", compiled["request"]["style"].lower())

    def test_progress_uses_the_runtime_vocabulary(self):
        step = yue.parse_yue_progress("[YuE2] Running Generating song: 512/4096 tokens (12%) | "
                                      "54.0 tokens/s | elapsed 61.0s")
        self.assertEqual(step["phase"], "Generating song")
        self.assertEqual(step["completed"], 512)
        self.assertEqual(step["total"], 4096)
        done = yue.parse_yue_progress("[YuE2] Completed: 36.0s audio in 49.7s")
        self.assertEqual(done["audio_seconds"], 36.0)
        self.assertIsNone(yue.parse_yue_progress("nothing to see here"))

    def test_audio_quality_rejects_silence_and_late_clipping_collapse(self):
        silent = yue_worker.classify_audio_quality([0.0005, 0.0004], 0.01, 0.00045, 0)
        self.assertFalse(silent["accepted"])
        collapsed = yue_worker.classify_audio_quality(
            [0.07, 0.08, 0.16, 0.18, 0.25, 0.61, 0.53], 1.0, 0.32, 0.003)
        self.assertFalse(collapsed["accepted"])
        natural_decay = yue_worker.classify_audio_quality(
            [0.04, 0.08, 0.06, 0.05, 0.002, 0.0003], 0.91, 0.05, 0)
        self.assertTrue(natural_decay["accepted"])
        healthy = yue_worker.classify_audio_quality(
            [0.08, 0.1, 0.16, 0.22, 0.3], 0.97, 0.18, 0.0001)
        self.assertTrue(healthy["accepted"])
        dropouts = yue_worker.classify_audio_quality(
            [0.08] * 4 + [0.30, 0.001, 0.31, 0.0004, 0.29, 0.001,
                          0.32, 0.0005, 0.30, 0.001, 0.28] + [0.07] * 4,
            0.91, 0.16, 0)
        self.assertFalse(dropouts["accepted"])
        self.assertIn("dropouts", dropouts["reason"])

    def test_planned_score_must_pass_yues_native_inspector(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            tool = root / "skills" / "yue2-music" / "scripts" / "abc_tools.py"
            tool.parent.mkdir(parents=True)
            tool.write_text("# test tool\n")
            score = root / "score.abc"
            score.write_text("malformed")
            failed = SimpleNamespace(returncode=2, stdout="",
                                     stderr="ABC check failed: group 9, Vocal: bad barline")
            with mock.patch("yue_worker.subprocess.run", return_value=failed):
                checked = yue_worker.inspect_abc_score(score, root)
            self.assertFalse(checked["accepted"])
            self.assertIn("group 9, Vocal", checked["reason"])
            self.assertIn("discarded", checked["reason"])

    def test_planned_audio_must_cover_most_of_the_score(self):
        score = {"accepted": True, "nominal_duration_seconds": 58.9}
        cut_short = yue_worker.check_planned_audio_coverage(score, 29.8)
        self.assertFalse(cut_short["accepted"])
        self.assertIn("29.8s", cut_short["reason"])
        complete = yue_worker.check_planned_audio_coverage(score, 55.0)
        self.assertTrue(complete["accepted"])

    def test_score_inspector_preserves_nominal_duration(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            tool = root / "skills" / "yue2-music" / "scripts" / "abc_tools.py"
            tool.parent.mkdir(parents=True)
            tool.write_text("# test tool\n")
            score = root / "score.abc"
            score.write_text("X:1")
            passed = SimpleNamespace(returncode=0, stderr="", stdout='{"nominal_duration_seconds": 61.5}')
            with mock.patch("yue_worker.subprocess.run", return_value=passed):
                checked = yue_worker.inspect_abc_score(score, root)
            self.assertTrue(checked["accepted"])
            self.assertEqual(61.5, checked["nominal_duration_seconds"])


class ParamsAndScene(PinnedMusicSelection):
    def test_worker_passes_adapter_to_checked_yue_entrypoint(self):
        with tempfile.TemporaryDirectory() as td:
            args = SimpleNamespace(device="cpu", command="python checked.py", yue_cli="",
                                   backend="torch-eager", budget=24, model="base", vae="vae",
                                   extra_arg=[], workdir=Path(td))
            worker = yue_worker.Worker(args)
            song = yue_worker.Song({"id":"song", "style":"pop", "lyrics":"hello",
                                    "adapter":{"path":"/managed/adapter"}}, Path(td))
            command = worker.command(song)
        self.assertEqual("/managed/adapter", command[command.index("--adapter") + 1])

    def test_selected_lora_survives_params_and_enters_local_worker_request(self):
        params = server.clamp_music_params({"lyrics":"[Verse]\nHello", "lora_id":"lora-abc"})
        lora = {"id":"lora-abc", "name":"Warm Vocal", "path":"/managed/warm",
                "sha256":"123", "backend_id":"yue2"}
        with mock.patch.object(server, "resolve_yue_lora", return_value=lora), \
             mock.patch.object(server, "yue_selection", return_value={"mode":"local"}), \
             mock.patch.object(server, "yue_peft_available", return_value=True):
            request = server.music_request_from_scene({"id":"song", "prompt":"pop", "params":params})["request"]
        self.assertEqual("lora-abc", params["lora_id"])
        self.assertEqual("/managed/warm", request["adapter"]["path"])

    def test_selected_lora_is_rejected_for_remote_worker(self):
        params = server.clamp_music_params({"lyrics":"[Verse]\nHello", "lora_id":"lora-abc"})
        with mock.patch.object(server, "resolve_yue_lora", return_value={"id":"lora-abc"}), \
             mock.patch.object(server, "yue_selection", return_value={"mode":"endpoint"}):
            with self.assertRaisesRegex(ValueError, "local managed runtime"):
                server.music_request_from_scene({"id":"song", "prompt":"pop", "params":params})

    def test_minimum_duration_survives_scene_compilation(self):
        params = server.clamp_music_params({"lyrics": "[Verse]\nHello", "min_duration_seconds": 150})
        result = server.music_request_from_scene({"id": "test", "prompt": "piano pop", "params": params})
        self.assertEqual(result["request"]["min_duration_seconds"], 150)
        self.assertTrue(server._retryable_music_error("YuE candidate too short: 60s"))

    def test_busy_worker_waits_instead_of_failing_the_song(self):
        compiled = {"request": {"seed": 4}, "audit": {"plan_mode": "full", "estimated_seconds": 30}}
        project = {"slug": "demo"}
        busy = ValueError("Music worker said 409: The GPU is generating another song. Try again when it is free.")
        ready = {"id": "job-2"}
        terminal = {"status": "ready", "result": {}, "progress": {"phase": "done"}}
        with mock.patch.object(server, "_music_scene_gone", return_value=False), \
             mock.patch.object(server, "yue_worker_call", side_effect=[busy, ready, terminal]) as call, \
             mock.patch.object(server, "load_project_slug", return_value={"scenes": [{"id": "scene"}]}), \
             mock.patch.object(server, "save_project"), \
             mock.patch.object(server.time, "sleep"):
            worker_id, state = server._run_music_worker_attempt("scene", project, compiled, 1, 3)
        self.assertEqual("job-2", worker_id)
        self.assertEqual("ready", state["status"])
        self.assertEqual(3, call.call_count)
        self.assertGreater(server.progress["scene"]["started_at"], 0)

    def test_only_candidate_quality_failures_retry(self):
        for message in ("truncated output", "invalid score at bar 4",
                        "rendered only 29.8s of a 58.9s planned arrangement"):
            self.assertTrue(server._retryable_music_error(message))
        self.assertFalse(server._retryable_music_error("killed by the operating system"))
        self.assertFalse(server._retryable_music_error("worker unreachable"))

    def test_retry_seeds_are_distinct_and_repeatable(self):
        seeds = [server._next_music_seed(45243, attempt) for attempt in range(3)]
        self.assertEqual(seeds, [45243, 149972, 254701])
        self.assertEqual(len(seeds), len(set(seeds)))

    def test_music_params_drop_every_video_knob(self):
        clamped = server.clamp_music_params({"frames": 56, "width": 768, "steps": 20, "seed": "7",
                                             "plan_mode": "melody", "lyrics": "x" * 9000,
                                             "guidance": 9})
        self.assertNotIn("frames", clamped)
        self.assertNotIn("width", clamped)
        self.assertNotIn("steps", clamped)
        self.assertEqual(clamped["seed"], 7)
        self.assertEqual(clamped["plan_mode"], "melody")
        self.assertEqual(len(clamped["lyrics"]), yue.MAX_LYRICS_CHARS)
        self.assertEqual(clamped["guidance"], 2.0)

    def test_generation_params_route_music_separately(self):
        clamped = server.clamp_generation_params({"plan_mode": "nonsense", "seed": 4}, "music")
        self.assertEqual(clamped["plan_mode"], "full")
        self.assertNotIn("layers", clamped)

    def test_a_shot_writing_skill_cannot_be_applied_to_a_song(self):
        scene = {"id": "s2", "name": "x", "prompt": "punk", "prompt_skill_id": "h3-prompt",
                 "params": server.clamp_music_params({"lyrics": "[Verse]\nla la"})}
        with self.assertRaises(ValueError) as caught:
            server.music_request_from_scene(scene)
        self.assertIn("music skill", str(caught.exception))

    def test_length_is_a_band_because_the_model_decides_it(self):
        scene = {"id": "s3", "name": "band", "prompt": "folk", "prompt_skill_id": "",
                 "params": server.clamp_music_params({"lyrics": "[Verse]\nline one two three\n[Chorus]\nfade"})}
        audit = server.music_request_from_scene(scene)["audit"]
        low, high = audit["estimated_band"]
        self.assertLessEqual(low, high)
        self.assertLess(low, high)   # never a single confident number

    def test_scene_request_compilation_is_deterministic(self):
        scene = {"id": "s1", "name": "Kettle", "prompt": "piano pop", "prompt_skill_id": "",
                 "params": server.clamp_music_params({"lyrics": LYRICS, "seed": 42, "plan_mode": "full"})}
        first = server.music_request_from_scene(scene)["request"]
        second = server.music_request_from_scene(scene)["request"]
        self.assertEqual(first, second)
        self.assertEqual(first["cot"], "full")
        self.assertEqual(first["id"], "kettle")

    def test_explicit_instrumental_brief_repairs_missing_saved_boolean(self):
        scene = {"id": "s4", "name": "Glasshouse",
                 "prompt": "Lo-fi house, instrumental arrangement, no lead vocal, no sung words",
                 "params": server.clamp_music_params(
                     {"lyrics": "[Instrumental]", "seed": 12, "plan_mode": "full", "instrumental": False})}
        compiled = server.music_request_from_scene(scene)
        self.assertEqual(yue.INSTRUMENTAL_LYRICS, compiled["request"]["lyrics"])
        self.assertTrue(compiled["audit"]["instrumental"])
        self.assertIn(yue.INSTRUMENTAL_STYLE_TAG, compiled["request"]["style"])

    def test_long_instrumental_brief_cannot_truncate_no_vocal_direction(self):
        compiled = yue.format_music_request(
            idea="Detailed devotional piano and strings arrangement. " * 80,
            lyrics="",
            instrumental=True,
        )
        self.assertTrue(compiled["request"]["style"].startswith(yue.INSTRUMENTAL_STYLE_TAG))
        self.assertIn("no lead vocal, no sung words", compiled["request"]["style"])
        self.assertLessEqual(len(compiled["request"]["style"]), yue.MAX_STYLE_CHARS)

    def test_sung_words_override_instrumental_word_in_style(self):
        scene = {"id": "s5", "name": "Voice", "prompt": "Instrumental textures with female vocals",
                 "params": server.clamp_music_params(
                     {"lyrics": "[Verse]\nSing this line", "seed": 12, "plan_mode": "full"})}
        compiled = server.music_request_from_scene(scene)
        self.assertEqual("[Verse]\nSing this line", compiled["request"]["lyrics"])
        self.assertFalse(compiled["audit"]["instrumental"])


class Registry(PinnedMusicSelection):
    def test_music_backend_declares_its_medium(self):
        backend = next(item for item in server.MODEL_BACKENDS if item["id"] == "yue2")
        self.assertEqual(backend["media"], "music")
        self.assertEqual(backend["role"], "music_generation")
        self.assertNotIn("vram_min", backend)   # MPS has no VRAM to require
        self.assertEqual("openmagia-yue-worker/" + server.YUE_WORKER_VERSION, yue_worker.VERSION)

    def test_management_state_reports_a_music_source(self):
        state = server.model_management_state()
        self.assertIn("music", state)
        self.assertIn(state["music"]["selection"]["mode"], ("local", "endpoint", "none"))
        self.assertTrue(any(item.get("media") == "music" for item in state["catalog"]))
        if server.yue_local_runtime()["installed"]:
            installation = next(item for item in state["installations"] if item.get("backend_id") == "yue2")
            self.assertTrue(installation["managed"])
            self.assertIn(str(server.YUE_LOCAL_DIR.resolve()), installation["receipt"])

    def test_unsupported_controls_are_listed_rather_than_built(self):
        listed = " ".join(server.yue_music_state()["unsupported"]).lower()
        for truth in ("duration", "reference audio", "stems"):
            self.assertIn(truth, listed)

    def test_music_is_installable_from_the_shared_models_endpoint(self):
        source = Path(server.__file__).read_text(encoding="utf-8")
        self.assertIn('(\"h3\", \"h3mlx\", \"formatter\", \"runtime\", \"yue\", \"qwen-image\", \"fastvideo\", \"h3-image\", \"ace-music\")', source)

    def test_generate_and_cast_are_sibling_panels(self):
        html = (Path(server.__file__).parent / "index.html").read_text(encoding="utf-8")
        generate_end = html.index("<!-- cast -->")
        self.assertGreaterEqual(html[html.index('id="generate"'):generate_end].count("</div>"), 4)

    def test_music_reuses_model_and_skill_components(self):
        root = Path(server.__file__).parent
        html = (root / "index.html").read_text(encoding="utf-8")
        script = (root / "app.js").read_text(encoding="utf-8")
        self.assertIn('id="activeMusicSkill"', html)
        self.assertIn('id="musicSkillBtn"', html)
        self.assertIn('id="musicLora"', html)
        self.assertIn('id="musicLoraAdd"', html)
        self.assertIn("lora_id:musicRuntime()?.model?.includes('ACE')?'':", script)
        self.assertNotIn('class="musicSkills"', html)
        self.assertNotIn('const musicCard=', script)
        self.assertIn("musicSkillMode", script)
        self.assertIn('class="musicAdvanced"', html)
        self.assertIn('class="sheetPanel modelUninstallPanel musicLyricsPanel"', html)
        self.assertNotIn('id="musicManageBtn"', html)
        self.assertIn("m.kind==='audio'", script)
        self.assertIn("musicCompileFingerprint", script)
        self.assertIn("This saved candidate is incomplete; its ending may be damaged.", script)
        self.assertIn("generateScrollTop", script)
        self.assertNotIn('class="musicCompileHead"', script)
        self.assertNotIn('Section tags such as <code>[Verse]</code>', html)
        self.assertNotIn('timelineMagiaRemix', html + script)
        self.assertIn('id="timelineMagiaCleanup"', html)
        self.assertIn('id="zoomSlider" class="zoomSlider" min="5"', html)
        self.assertIn("isAudio?['clip','animate','effects']", script)
        self.assertIn('appendAudioFadeRail(el,c)', script)
        self.assertIn('hasAudioAutomation', script)
        self.assertLess(script.index("'/api/music/preview'", script.index('async function generateMusic')),
                        script.index("'/api/scenes'", script.index('async function generateMusic')))
        self.assertNotIn("Add a video clip to the timeline first", script)
        css = (root / "style.css").read_text(encoding="utf-8")
        self.assertIn(".mtile.sel{border-color:#8b5cf6", css)
        self.assertIn('[data-clip-panel="clip"]>.field>.btn', css)


class AceMusicSelection(unittest.TestCase):
    """ACE Music is a supported music backend, so its own contract gets explicit
    coverage instead of being an accidental environment variable of the YuE
    tests. Everything here selects the ACE backend on purpose."""
    def setUp(self):
        patcher = mock.patch.dict(server._saved_model_sources, {"music_model": "ace-music"}, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_ace_selection_clamps_its_own_params_and_still_drops_video_knobs(self):
        clamped = server.clamp_music_params({"music_model": "ace-music", "lyrics": "la la",
                                             "duration_seconds": 9999, "frames": 56, "steps": 20})
        self.assertEqual("ace-music", clamped["music_model"])
        self.assertEqual(600, clamped["duration_seconds"])   # runtime ceiling, not a dropped knob
        self.assertNotIn("frames", clamped)
        self.assertNotIn("steps", clamped)
        defaulted = server.clamp_music_params({"lyrics": "la la"})
        self.assertEqual("ace-music", defaulted["music_model"])   # saved selection drives the default
        self.assertEqual(30, defaulted["duration_seconds"])

    def test_ace_scene_compile_carries_only_the_fields_ace_accepts(self):
        scene = {"id": "ace1", "name": "Halo", "prompt": "dreamy synth ballad",
                 "params": server.clamp_music_params({"lyrics": "[Verse]\\nla la"})}
        compiled = server.music_request_from_scene(scene)
        self.assertEqual({"style": "dreamy synth ballad", "lyrics": "[Verse]\\nla la", "seed": 42},
                         compiled["request"])
        # Honest minimalism: no YuE-only fields are smuggled into an ACE request.
        self.assertNotIn("adapter", compiled["request"])
        self.assertNotIn("min_duration_seconds", compiled["request"])
        self.assertNotIn("cot", compiled["request"])

    def test_ace_rejects_a_yue_lora_or_supplied_score(self):
        lora_scene = {"id": "ace2", "name": "x", "prompt": "pop",
                      "params": server.clamp_music_params({"lyrics": "la la", "lora_id": "lora-abc"})}
        with self.assertRaisesRegex(ValueError, "Clear the supplied score and YuE adapter to use ACE Music."):
            server.music_request_from_scene(lora_scene)
        score_scene = {"id": "ace3", "name": "x", "prompt": "pop",
                       "params": server.clamp_music_params({"lyrics": "la la", "abc": "X:1\\nM:4/4"})}
        with self.assertRaisesRegex(ValueError, "Clear the supplied score and YuE adapter to use ACE Music."):
            server.music_request_from_scene(score_scene)

    def test_ace_state_reports_the_ace_backend_not_the_yue_unsupported_list(self):
        installed = {"ready": True, "present": True, "installed": True,
                     "name": ace_music.NAME, "path": "/managed/ace"}
        with mock.patch.object(ace_music, "state", return_value=dict(installed)):
            state = server.yue_music_state(force=True)
        self.assertEqual(ace_music.NAME, state["model"])
        self.assertTrue(state["ready"])
        self.assertEqual([], state["unsupported"])   # ACE does have a duration control
        with mock.patch.object(ace_music, "state",
                               return_value={**installed, "ready": False, "installed": False}):
            missing = server.yue_music_state(force=True)
        self.assertFalse(missing["ready"])


class Skills(PinnedMusicSelection):
    def test_music_skills_exist_with_contracts(self):
        music = [item for item in server.skill_catalog() if item.get("type") == "music"]
        self.assertEqual({item["id"] for item in music},
                         {"song-director", "score-underscore", "album-identity"})
        for item in music:
            self.assertEqual(item["source_short"], "OpenMagia")
            self.assertEqual(item["source_label"], "OpenMagia")
            self.assertTrue(item["source_url"].startswith("https://github.com/davidaircloud/OpenMagia"))
            self.assertTrue(item["user_prompt"])
            contract = server.compile_skill_contract(item["id"])
            self.assertTrue(contract["refinement_direction"])
            self.assertTrue(contract["music_direction"])
            self.assertFalse(contract["visual_direction"])

    def test_skill_cards_use_static_posters(self):
        script = (Path(__file__).parents[1] / "app.js").read_text(encoding="utf-8")
        self.assertIn("if(variant!=='detail')return", script)
        self.assertIn("-reels-2.jpg", script)
        self.assertNotIn("class=\"skillProvenance\"", script)

    def test_music_skill_customization_extends_instead_of_replacing_contract(self):
        base = server.compiled_skill_direction("score-underscore")
        customized = server.compiled_music_direction("score-underscore", "Leave room for dialogue and end with cello.")
        self.assertTrue(customized.startswith(base))
        self.assertIn("Artist customization: Leave room for dialogue and end with cello.", customized)

    def test_music_refiner_fallback_is_media_specific(self):
        original = server.FORMATTER_MODEL
        try:
            server.FORMATTER_MODEL = "/missing/refiner.gguf"
            result = server.refine_music_brief("warm piano pop", "[Verse]\nKeep these words", "song-director")
        finally:
            server.FORMATTER_MODEL = original
        self.assertFalse(result["used_ai"])
        self.assertEqual(result["lyrics"], "[Verse]\nKeep these words")
        self.assertIn("warm piano pop", result["style"])

    def test_music_refiner_infers_instrumental_controls_from_plain_language(self):
        with mock.patch.object(server, "formatter_available", return_value=False):
            result = server.refine_music_brief("Lo-fi piano, instrumental, no lead vocal")
        self.assertTrue(result["instrumental"])
        self.assertEqual("full", result["plan_mode"])
        self.assertEqual(yue.INSTRUMENTAL_LYRICS, result["lyrics"])

    def test_music_refiner_cannot_replace_a_rich_brief_with_generic_tags(self):
        original = "Warm Rhodes, dusty drums, upright bass, tape hiss, with a rising brass finale"
        generic = SimpleNamespace(returncode=0, stderr="", stdout=(
            '{"style":"genre: electronic, ensemble: instrumental, emotional arc: uplifting",'
            '"lyrics":"[Instrumental]","instrumental":true,"plan_mode":"full"}'))
        with mock.patch.object(server, "formatter_available", return_value=True), \
             mock.patch.object(server, "run_formatter_command", return_value=generic):
            result = server.refine_music_brief(original, instrumental=True)
        self.assertEqual(original, result["style"])
        self.assertEqual(result["plan_mode"], "full")

    def test_long_music_refinement_ends_at_a_complete_sentence(self):
        text = ("Detailed arrangement with piano, bass, drums, texture, and dynamics. " * 30).strip()
        trimmed = server.trim_music_style(text)
        self.assertLessEqual(len(trimmed), yue.MAX_STYLE_CHARS)
        self.assertTrue(trimmed.endswith("."))

    def test_explicit_lead_vocal_wins_and_repeated_prompt_is_cleaned(self):
        repeated = ("Warm lo-fi chillhop with house notes. Mellow Rhodes, dusty drums, │ soft bass. "
                    "Instrumental, some lead vocals. Warm lo-fi chillhop with house notes. "
                    "Mellow Rhodes, dusty drums, soft bass.")
        refined = SimpleNamespace(returncode=0, stderr="", stdout=(
            '{"style":"Warm lo-fi chillhop with house notes, mellow Rhodes, dusty drums, soft bass, sparse lead vocals",'
            '"instrumental":true,"plan_mode":"full"}'))
        with mock.patch.object(server, "formatter_available", return_value=True), \
             mock.patch.object(server, "run_formatter_command", return_value=refined) as formatter:
            result = server.refine_music_brief(repeated, instrumental=True)
        self.assertFalse(result["instrumental"])
        self.assertEqual(result["plan_mode"], "full")
        self.assertNotIn("│", result["style"])
        self.assertEqual(result["style"].lower().count("house notes"), 1)
        prompt = formatter.call_args.args[0]
        instruction = prompt[prompt.index("-p") + 1]
        self.assertIn("VOCALS REQUIRED", instruction)
        self.assertNotIn("LYRICS:", instruction)

    def test_lyric_editor_drafts_and_revises_for_review(self):
        drafted = SimpleNamespace(returncode=0, stderr="", stdout='{"lyrics":"[Verse]\\nRoad home\\n[Chorus]\\nCarry me"}')
        with mock.patch.object(server, "formatter_available", return_value=True), \
             mock.patch.object(server, "run_formatter_command", return_value=drafted) as formatter:
            result = server.refine_music_lyrics("warm folk journey")
        self.assertTrue(result["used_ai"])
        self.assertIn("[Chorus]", result["lyrics"])
        prompt = formatter.call_args.args[0][formatter.call_args.args[0].index("-p") + 1]
        self.assertIn("Draft concise", prompt)

        revised = SimpleNamespace(returncode=0, stderr="", stdout='{"lyrics":"[Verse]\\nA brighter line"}')
        with mock.patch.object(server, "formatter_available", return_value=True), \
             mock.patch.object(server, "run_formatter_command", return_value=revised) as formatter:
            result = server.refine_music_lyrics("bright pop", "[Verse]\nAn old line")
        self.assertIn("A brighter line", result["lyrics"])
        prompt = formatter.call_args.args[0][formatter.call_args.args[0].index("-p") + 1]
        self.assertIn("Rewrite and improve", prompt)

    def test_lyrics_refinement_receives_spanish_duration_and_vocal_requirements(self):
        drafted = SimpleNamespace(returncode=0, stderr="", stdout='{"lyrics":"[Verse]\\nMis perritos"}')
        with mock.patch.object(server, "formatter_available", return_value=True), \
             mock.patch.object(server, "run_formatter_command", return_value=drafted) as formatter:
            server.refine_music_lyrics("en español, 2 minutos, coro a doble voz", duration_seconds=30)
            cmd = formatter.call_args.args[0]
            instruction = cmd[cmd.index("-p") + 1]
            self.assertIn("120 seconds", instruction)
            self.assertIn("requested vocal harmony", instruction)
            self.assertIn("never inline between sung words", instruction)

    def test_music_title_is_generated_by_the_refinement_model(self):
        titled = SimpleNamespace(returncode=0, stderr="", stdout='{"title":"Neon Afterglow"}')
        with mock.patch.object(server, "formatter_available", return_value=True), \
             mock.patch.object(server, "run_formatter_command", return_value=titled) as formatter:
            result = server.generate_music_title("cinematic electronic demo music", "")
        self.assertEqual(result, {"title": "Neon Afterglow", "used_ai": True})
        prompt = formatter.call_args.args[0][formatter.call_args.args[0].index("-p") + 1]
        self.assertIn("two to six words", prompt)

    def test_music_title_does_not_fall_back_to_the_prompt(self):
        with mock.patch.object(server, "formatter_available", return_value=False):
            result = server.generate_music_title("This entire prompt must not become the title")
        self.assertEqual(result, {"title": "", "used_ai": False})

    def test_refined_music_style_removes_model_bookkeeping(self):
        value = ("Warm keys bloom into a restrained chorus. "
                 "The instrumental section uses upright bass. Plan_mode: full. "
                 "Instrumentals are off.")
        self.assertEqual(server.sanitize_music_refined_style(value),
                         "Warm keys bloom into a restrained chorus. The instrumental section uses upright bass.")

    def test_installed_runtime_requires_both_checkpoint_caches(self):
        runtime = server.yue_local_runtime()
        self.assertIn("installed", runtime)
        self.assertIn("ready", runtime)
        self.assertEqual(runtime["ready"], runtime["installed"] and all(runtime["weights"].values()))


if __name__ == "__main__":
    unittest.main()

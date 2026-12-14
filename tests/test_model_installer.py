import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import server


class ModelInstallerTests(unittest.TestCase):
    @staticmethod
    def process(output="done\n", returncode=0):
        process = mock.Mock()
        process.stdout = io.StringIO(output)
        process.wait.return_value = returncode
        return process

    def test_h3mlx_installer_registers_the_bf16_video_vae_pipeline(self):
        script = (server.ROOT / "install.sh").read_text() + (server.ROOT / "scripts/patch_h3mlx_registry.py").read_text()
        self.assertIn('h3_video_qkv_rope_bf16', script)
        self.assertIn('h3_scale_add_bf16', script)
        self.assertIn('h3_bias_add_bf16', script)
        self.assertIn('H3MLX_GPU_SOURCE', script)
        self.assertIn('validate_h3mlx_registry.py', script)

    def test_h3mlx_registry_validator_detects_every_missing_dispatch(self):
        import importlib.util
        path = server.ROOT / "scripts" / "validate_h3mlx_registry.py"
        spec = importlib.util.spec_from_file_location("h3mlx_registry", path)
        validator = importlib.util.module_from_spec(spec); spec.loader.exec_module(validator)
        complete = ('NSMutableArray<NSString *> *names = [@[ @"h3_one" ] mutableCopy];\n'
                    'gpu.pipelines = pipelines;\n'
                    'h3_gpu_dispatch_1d(gpu, @"h3_one", elements, nil, nil, 0);')
        self.assertEqual(validator.missing_pipelines(complete), [])
        self.assertEqual(validator.missing_pipelines(complete.replace('@"h3_one" ]', '@"h3_other" ]')),
                         ["h3_one"])

    def test_h3mlx_registry_patch_preserves_calls_and_repairs_older_installs(self):
        import importlib.util
        path = server.ROOT / "scripts" / "patch_h3mlx_registry.py"
        spec = importlib.util.spec_from_file_location("h3mlx_patch", path)
        patch = importlib.util.module_from_spec(spec); spec.loader.exec_module(patch)
        registry = ('NSMutableArray<NSString *> *names = [@[ @"h3_scale_add_f32", '
                    '@"h3_video_qkv_rope_f32" ] mutableCopy];\ngpu.pipelines = pipelines;\n')
        calls = ('return h3_gpu_dispatch_2d(gpu, @"h3_scale_add_f32", width, rows, bindings);\n'
                 'return h3_gpu_dispatch_3d(gpu, @"h3_video_qkv_rope_f32", grid, bindings);\n')
        fixed = patch.patch_source(registry + calls)
        self.assertTrue(fixed.endswith(calls))
        self.assertIn('@"h3_bias_add_bf16"', fixed)
        self.assertEqual(patch.patch_source(fixed), fixed)
        broken = calls.replace('@"h3_scale_add_f32",',
            '@"h3_scale_add_f32", @"h3_scale_add_bf16", @"h3_bias_add_bf16",')
        broken = broken.replace('@"h3_video_qkv_rope_f32",',
            '@"h3_video_qkv_rope_f32", @"h3_video_qkv_rope_bf16",')
        self.assertEqual(patch.patch_source(registry + broken), fixed)

    def test_h3_runs_immutable_bash_snapshot(self):
        original = (server.ROOT / "install.sh").read_bytes()

        def completed(args, **kwargs):
            self.assertEqual(args[0], "/bin/bash")
            self.assertNotEqual(Path(args[1]), server.ROOT / "install.sh")
            self.assertEqual(Path(args[1]).read_bytes(), original)
            self.assertEqual(args[2:], ["--no-formatter"])
            self.assertEqual(kwargs["env"]["OPENMAGIA_ROOT"], str(server.ROOT))
            self.assertEqual(kwargs["start_new_session"], True)
            return self.process("download 37%\rdownload 100%\n")

        with mock.patch.object(server.subprocess, "Popen", side_effect=completed):
            server.install_model_component("h3")
        self.assertEqual(server.model_installs["h3"]["status"], "ready")

    def test_stalled_install_becomes_retryable_error(self):
        process = self.process("")
        process.wait.side_effect = [server.subprocess.TimeoutExpired("install", 30), None]
        with mock.patch.object(server.subprocess, "Popen", return_value=process), \
             mock.patch.object(server, "MODEL_INSTALL_STALL_TIMEOUT", 60), \
             mock.patch.object(server.time, "monotonic", side_effect=[0, 61]), \
             mock.patch.object(server, "terminate_process_tree") as terminate:
            server.install_model_component("h3")
        terminate.assert_called_once_with(process)
        self.assertEqual(server.model_installs["h3"]["status"], "error")
        self.assertIn("Try again", server.model_installs["h3"]["message"])

    def test_formatter_snapshot_skips_h3_and_models(self):
        captured = {}

        def completed(args, **kwargs):
            captured["snapshot"] = args[1]
            self.assertEqual(args[2:], ["--no-models", "--no-h3"])
            return self.process()

        with mock.patch.object(server.subprocess, "Popen", side_effect=completed):
            server.install_model_component("formatter")
        self.assertFalse(Path(captured["snapshot"]).exists())
        self.assertEqual(server.model_installs["formatter"]["status"], "ready")

    def test_h3mlx_installs_only_the_optional_engine(self):
        def completed(args, **kwargs):
            self.assertEqual(args[2:], ["--no-models", "--no-h3", "--no-formatter", "--with-h3mlx"])
            return self.process("H3MLX engine ready\n")
        with mock.patch.object(server.subprocess, "Popen", side_effect=completed):
            server.install_model_component("h3mlx")
        self.assertEqual(server.model_installs["h3mlx"]["status"], "ready")

    def test_formatter_update_checks_only_its_sources(self):
        def completed(args, **kwargs):
            self.assertEqual(args[2:], ["--no-models", "--no-h3", "--update-sources"])
            return self.process("checking Qwen files\n")
        with mock.patch.object(server.subprocess, "Popen", side_effect=completed), \
             mock.patch.object(server, "model_update_fingerprint", return_value=[("revision", "same")]):
            server.install_model_component("formatter", update=True)
        self.assertEqual(server.model_installs["formatter"]["status"], "current")
        self.assertIn("latest", server.model_installs["formatter"]["message"])

    def test_fastvideo_update_reports_supported_pin_instead_of_latest(self):
        with mock.patch.object(server.fast_video, "install"), \
             mock.patch.object(server, "active_job", None), \
             mock.patch.object(server, "queue", []):
            server.install_model_component("fastvideo", update=True)
        result=server.model_installs["fastvideo"]
        self.assertEqual(result["status"], "current")
        self.assertIn(server.fast_video.REVISION[:12], result["message"])
        self.assertIn("does not track", result["message"])

    def test_update_identity_ignores_cache_timestamp_changes(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder); metadata = root / "addons/models/qwen2.5-7b/.cache/huggingface/download"
            metadata.mkdir(parents=True)
            for name in ("qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf.metadata",
                         "qwen2.5-7b-instruct-q4_k_m-00002-of-00002.gguf.metadata"):
                (metadata / name).write_text("commit\netag\n")
            with mock.patch.object(server, "ROOT", root), mock.patch.object(server, "DEFAULT_FORMATTER_MODEL", root / "addons/models/qwen2.5-7b/model.gguf"):
                before = server.model_update_fingerprint("formatter")
                for path in metadata.iterdir(): os.utime(path, None)
                after = server.model_update_fingerprint("formatter")
            self.assertEqual(before, after)

    def test_split_formatter_requires_every_shard(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            first = root / "qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf"
            second = root / "qwen2.5-7b-instruct-q4_k_m-00002-of-00002.gguf"
            first.touch()
            self.assertFalse(server.formatter_model_available(first))
            second.touch()
            self.assertTrue(server.formatter_model_available(first))

    def test_bundled_formatter_is_qwen_7b(self):
        installer = (server.ROOT / "install.sh").read_text()
        interface = (server.ROOT / "app.js").read_text()
        self.assertIn("Qwen2.5-7B-Instruct-GGUF", installer)
        self.assertIn("qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf", installer)
        self.assertIn("qwen2.5-7b-instruct-q4_k_m-00002-of-00002.gguf", installer)
        self.assertIn("Qwen2.5 7B", interface)
        self.assertNotIn("Qwen2.5 1.5B", interface)
        self.assertIn("--update-sources", installer)

    def test_refinement_model_is_visible_with_installed_models(self):
        interface = (server.ROOT / "app.js").read_text()
        self.assertIn("Qwen2.5 7B Instruct", interface)
        self.assertIn("Prompt refinement", interface)
        self.assertIn("Install Prompt refinement in Models to use Refine.", interface)

    def test_runtime_snapshot_skips_models_and_h3(self):
        def completed(args, **kwargs):
            self.assertEqual(args[2:], ["--no-models", "--no-h3", "--no-formatter"])
            return self.process("managed FFmpeg ready\n")

        with mock.patch.object(server.subprocess, "Popen", side_effect=completed):
            server.install_model_component("runtime")
        self.assertEqual(server.model_installs["runtime"]["status"], "ready")


if __name__ == "__main__":
    unittest.main()

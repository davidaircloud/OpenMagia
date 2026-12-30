import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import server


class ModelManagementTests(unittest.TestCase):
    def test_yue_lora_zip_is_validated_stored_and_registered(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); archive = root / "warm-vocal.zip"
            with zipfile.ZipFile(archive, "w") as out:
                out.writestr("adapter_config.json", json.dumps({
                    "base_model_name_or_path":"m-a-p/YuE2-3B", "peft_type":"LORA", "r":8}))
                out.writestr("adapter_model.safetensors", b"safe-test-weights")
            registry = root / "registry.json"; lora_root = root / "models" / "loras"
            with mock.patch.object(server, "MODEL_REGISTRY_FILE", registry), \
                 mock.patch.object(server, "LORA_ROOT", lora_root), mock.patch.object(server, "ROOT", root):
                item = server.import_lora(archive, "yue2")
                resolved = server.resolve_yue_lora(item["id"])
            self.assertEqual("yue2", item["backend_id"])
            self.assertEqual(item["id"], resolved["id"])
            self.assertTrue((Path(item["path"]) / "adapter_config.json").is_file())

    def test_yue_lora_rejects_wrong_base_model(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); archive = root / "wrong.zip"
            with zipfile.ZipFile(archive, "w") as out:
                out.writestr("adapter_config.json", json.dumps({"base_model_name_or_path":"Qwen/Qwen2.5"}))
                out.writestr("adapter_model.safetensors", b"weights")
            with mock.patch.object(server, "LORA_ROOT", root / "models" / "loras"), \
                 mock.patch.object(server, "ROOT", root):
                with self.assertRaisesRegex(ValueError, "YuE2-3B"):
                    server.import_lora(archive, "yue2")

    def test_empty_registry_does_not_mark_recommendation_installed(self):
        with tempfile.TemporaryDirectory() as td, \
             mock.patch.object(server, "MODEL_REGISTRY_FILE", Path(td) / "registry.json"), \
             mock.patch.object(server, "H3_MODEL", str(Path(td) / "missing-model")), \
             mock.patch.object(server, "H3MLX_BIN", Path(td) / "missing-h3mlx"), \
             mock.patch.object(server, "FORMATTER_MODEL", str(Path(td) / "missing-formatter.gguf")), \
             mock.patch.object(server.ace_music, "state", return_value={"present": False, "ready": False}), \
             mock.patch.object(server.h3_image, "state", return_value={"present": False, "ready": False}), \
             mock.patch.object(server.qwen_image, "state", return_value={"ready": False}), \
             mock.patch.object(server.fast_video, "state", return_value={"ready": False}), \
             mock.patch.object(server, "yue_local_runtime", return_value={
                 "installed": False, "present": False, "ready": False,
                 "device": "", "reason": "not installed",
                 "missing": ["runtime"], "weights": {}}), \
             mock.patch.object(server, "hardware_profile", return_value={
                 "os":"darwin", "architecture":"arm64", "platform":"darwin-arm64",
                 "memory_gb":64, "gpu":"", "vram_gb":0, "gpu_driver":"", "disk_free_gb":300}):
            state = server.model_management_state()
        self.assertEqual(state["installations"], [])
        self.assertTrue(next(item for item in state["catalog"] if item["recommended"])["installed"] is False)

    def test_only_integrated_backend_is_advertised_as_installable(self):
        self.assertEqual([item["id"] for item in server.MODEL_BACKENDS], ["h3-metal", "h3mlx", "fastvideo", "ace-music", "yue2", "h3-image", "qwen-image", "voxcpm2", "qwen3-tts", "longcat-avatar"])
        # Every advertised backend states which medium it actually produces, and
        # nothing is offered as installable without an execution path behind it.
        self.assertEqual([item.get("media") for item in server.MODEL_BACKENDS], ["video", "video", "video", "music", "music", "image", "image", "speech", "speech", "avatar"])
        self.assertTrue(all(item.get("install_component") for item in server.MODEL_BACKENDS))
        self.assertEqual(server.MODEL_BACKENDS[0]["install_component"], "h3")
        self.assertEqual(server.MODEL_BACKENDS[1]["install_component"], "h3mlx")

    def test_h3mlx_selection_changes_engine_without_changing_weights(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); stable = root / "h3.c" / "h3"; stable.parent.mkdir(); stable.touch()
            mlx = root / "addons" / "h3mlx" / "h3-lora-lab" / "h3"; mlx.parent.mkdir(parents=True); mlx.touch()
            sources = root / "sources.json"; weights = root / "models" / "MiniMax-H3"
            previous_model = server.H3_MODEL
            with mock.patch.object(server, "H3MLX_BIN", mlx), mock.patch.object(server, "DEFAULTS", dict(server.DEFAULTS, h3_bin=str(stable))), \
                 mock.patch.object(server, "MODEL_SOURCE_FILE", sources), mock.patch.object(server, "_saved_model_sources", {}):
                result = server.select_model_source("h3_backend", model_id="h3mlx", role="video_generation")
                self.assertTrue(result["ok"])
                self.assertEqual(server.H3_BIN, str(mlx.resolve()))
                self.assertEqual(server.H3_MODEL, previous_model)

    def test_h3mlx_uninstall_removes_only_engine_and_falls_back_to_stable(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); mlx_root = root / "addons" / "h3mlx"; mlx_root.mkdir(parents=True)
            mlx_bin = mlx_root / "h3-lora-lab" / "h3"; mlx_bin.parent.mkdir(); mlx_bin.touch()
            weights = root / "models" / "MiniMax-H3"; weights.mkdir(parents=True)
            stable = root / "h3.c" / "h3"; stable.parent.mkdir(parents=True); stable.touch()
            registry = root / "registry.json"; sources = root / "sources.json"
            registry.write_text(json.dumps({"installations":[{"id":"install-h3mlx-managed", "backend_id":"h3mlx",
                "path":str(mlx_root), "managed":True, "receipt":[str(mlx_root)]}], "loras":[]}))
            with mock.patch.object(server, "MODEL_REGISTRY_FILE", registry), mock.patch.object(server, "MODEL_SOURCE_FILE", sources), \
                 mock.patch.object(server, "H3MLX_ROOT", mlx_root), mock.patch.object(server, "H3MLX_BIN", mlx_bin), \
                 mock.patch.object(server, "DEFAULTS", dict(server.DEFAULTS, h3_bin=str(stable))), \
                 mock.patch.object(server, "H3_BIN", str(mlx_bin)), mock.patch.object(server, "_saved_model_sources", {"h3_bin":str(mlx_bin)}):
                result = server.uninstall_managed_model("install-h3mlx-managed")
                self.assertEqual(server.H3_BIN, str(stable))
            self.assertTrue(result["active_removed"])
            self.assertFalse(mlx_root.exists())
            self.assertTrue(weights.exists())

    def test_catalog_does_not_recommend_unintegrated_streaming_backend(self):
        with tempfile.TemporaryDirectory() as td, \
             mock.patch.object(server, "MODEL_REGISTRY_FILE", Path(td) / "registry.json"), \
             mock.patch.object(server, "hardware_profile", return_value={
                 "os":"darwin", "architecture":"arm64", "platform":"darwin-arm64",
                 "memory_gb":24, "gpu":"", "vram_gb":0, "gpu_driver":"", "disk_free_gb":200}):
            state = server.model_management_state()
        recommended = [item["id"] for item in state["catalog"] if item["recommended"]]
        self.assertEqual(recommended, [])

    def test_catalog_does_not_recommend_unintegrated_cuda_backend(self):
        with tempfile.TemporaryDirectory() as td, \
             mock.patch.object(server, "MODEL_REGISTRY_FILE", Path(td) / "registry.json"), \
             mock.patch.object(server, "hardware_profile", return_value={
                 "os":"linux", "architecture":"x86_64", "platform":"linux-x86_64",
                 "memory_gb":64, "gpu":"NVIDIA RTX 4090", "vram_gb":24,
                 "gpu_driver":"560", "disk_free_gb":300}):
            state = server.model_management_state()
        recommended = [item["id"] for item in state["catalog"] if item["recommended"]]
        self.assertEqual(recommended, [])

    def test_catalog_does_not_recommend_untested_backend_for_16gb_mac(self):
        with tempfile.TemporaryDirectory() as td, \
             mock.patch.object(server, "MODEL_REGISTRY_FILE", Path(td) / "registry.json"), \
             mock.patch.object(server, "hardware_profile", return_value={
                 "os":"darwin", "architecture":"arm64", "platform":"darwin-arm64",
                 "memory_gb":16, "gpu":"", "vram_gb":0, "gpu_driver":"", "disk_free_gb":100}):
            state = server.model_management_state()
        self.assertFalse(any(item["recommended"] for item in state["catalog"]))

    def test_h3_metal_does_not_claim_or_accept_lora_support(self):
        backend = server.MODEL_BACKENDS[0]
        self.assertNotIn("loras", backend["supports"])
        with self.assertRaisesRegex(ValueError, "does not support LoRA"):
            server.import_lora("adapter.safetensors", "h3-metal")

    def test_uninstall_can_remove_active_model_and_leave_generation_empty(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); target = root / "models" / "MiniMax-H3"; target.mkdir(parents=True)
            registry = root / "registry.json"
            registry.write_text(json.dumps({"installations":[{"id":"install-test", "path":str(target),
                "managed":True, "receipt":[str(target)]}], "loras":[]}))
            sources = root / "sources.json"
            defaults = dict(server.DEFAULTS, model_root=str(target))
            with mock.patch.object(server, "ROOT", root), mock.patch.object(server, "MODEL_REGISTRY_FILE", registry), \
                 mock.patch.object(server, "MODEL_SOURCE_FILE", sources), mock.patch.object(server, "DEFAULTS", defaults), \
                 mock.patch.object(server, "H3_MODEL", str(target)), mock.patch.object(server, "_saved_model_sources", {"h3_model":str(target)}):
                result = server.uninstall_managed_model("install-test")
            self.assertTrue(result["active_removed"])
            self.assertFalse(target.exists())

    def test_uninstall_removes_only_receipted_inactive_model(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); target = root / "models" / "old-h3"; target.mkdir(parents=True)
            active = root / "models" / "active-h3"; active.mkdir()
            registry = root / "registry.json"
            registry.write_text(json.dumps({"installations":[{"id":"install-old", "path":str(target),
                "managed":True, "receipt":[str(target)]}], "loras":[]}))
            with mock.patch.object(server, "ROOT", root), mock.patch.object(server, "MODEL_REGISTRY_FILE", registry), \
                 mock.patch.object(server, "H3_MODEL", str(active)):
                server.uninstall_managed_model("install-old")
            self.assertFalse(target.exists())

    def test_yue_uninstall_removes_runtime_and_only_its_two_model_caches(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); runtime = root / "addons" / "yue"; runtime.mkdir(parents=True)
            hub = root / "hf" / "hub"
            weights = [hub / "models--m-a-p--YuE2-3B", hub / "models--m-a-p--YuE2-Vae"]
            for path in weights: path.mkdir(parents=True)
            unrelated = hub / "models--someone--keep-me"; unrelated.mkdir(parents=True)
            registry = root / "registry.json"
            receipt = [str(runtime), *(str(path) for path in weights), str(unrelated)]
            registry.write_text(json.dumps({"installations":[{"id":"install-yue", "backend_id":"yue2",
                "path":str(runtime), "managed":True, "receipt":receipt}], "loras":[]}))
            with mock.patch.object(server, "MODEL_REGISTRY_FILE", registry), \
                 mock.patch.object(server, "YUE_LOCAL_DIR", runtime), \
                 mock.patch.dict(server.os.environ, {"HF_HOME":str(root / "hf")}), \
                 mock.patch.object(server, "stop_local_worker"):
                result = server.uninstall_managed_model("install-yue")
            self.assertTrue(result["active_removed"])
            self.assertFalse(runtime.exists())
            self.assertTrue(all(not path.exists() for path in weights))
            self.assertTrue(unrelated.exists())

    def test_qwen_uninstall_removes_only_managed_model_directory(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); target = root / "addons" / "models" / "qwen2.5-7b"
            target.mkdir(parents=True); (target / "model.gguf").touch()
            unrelated = root / "addons" / "models" / "keep"; unrelated.mkdir()
            registry = root / "registry.json"
            registry.write_text(json.dumps({"installations":[{"id":"install-qwen", "backend_id":"qwen2.5-7b",
                "path":str(target), "managed":True, "receipt":[str(target), str(unrelated)]}], "loras":[]}))
            sources = root / "sources.json"
            with mock.patch.object(server, "ROOT", root), mock.patch.object(server, "MODEL_REGISTRY_FILE", registry), \
                 mock.patch.object(server, "MODEL_SOURCE_FILE", sources), \
                 mock.patch.object(server, "DEFAULT_FORMATTER_MODEL", target / "model.gguf"), \
                 mock.patch.object(server, "FORMATTER_MODEL", str(target / "model.gguf")), \
                 mock.patch.object(server, "_saved_model_sources", {"formatter_model":str(target / "model.gguf")}):
                result = server.uninstall_managed_model("install-qwen")
            self.assertTrue(result["active_removed"])
            self.assertFalse(target.exists())
            self.assertTrue(unrelated.exists())


if __name__ == "__main__":
    unittest.main()

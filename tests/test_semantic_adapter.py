"""Tests for the BUNDLED optional local semantic adapter (M5, round-11 P1).

Everything here is deterministic and offline: a fake `onnxruntime` module is
injected into sys.modules, sockets are blocked to prove no network access,
and weights are tiny fixture files in a temp dir. No model is downloaded,
loaded from a real library, or claimed to be accurate — these tests cover
the adapter PLUMBING contract (weights validation, tokenizer, preprocessing,
explicit activation/removal, honest degradation), NOT retrieval accuracy.
"""
import os
import socket
import sys
import tempfile
import types
import unittest

import semantic_adapter
import visual_index

VOCAB_LINES = ["[PAD]", "[UNK]", "[CLS]", "[SEP]", "hello", "world", "sea",
               "##s", "##h", "##e", "##l", "beach"]


class FakeOnnxRuntime(types.ModuleType):
    """Stand-in for onnxruntime: deterministic vectors derived from inputs.

    Round-13 hardening (native-round12 P1): the fake session now behaves
    like a REAL joint dual-tower graph — it declares input names AND shapes
    plus named outputs, and ENFORCES that every run feeds exactly the
    declared inputs with a rank-4 pixel_values tensor."""

    def __init__(self):
        super().__init__("onnxruntime")
        self.sessions = []
        self.input_names = ["input_ids", "pixel_values"]
        self.input_shapes = {"input_ids": ["batch", "seq"],
                             "pixel_values": ["batch", 3, "h", "w"]}
        self.output_names = ["text_embeds", "image_embeds"]
        self.batched_outputs = False

    def InferenceSession(self, path, providers=None):
        session = _FakeSession(self, path, providers, self.input_names)
        self.sessions.append(session)
        return session


def _rank(value):
    r = 0
    while isinstance(value, list):
        r += 1
        if not value:
            break
        value = value[0]
    return r


class _FakeSession:
    def __init__(self, module, path, providers, input_names):
        self.module = module
        self.path = path
        self.providers = providers
        self.feeds = []
        self.output_calls = []
        self._inputs = [types.SimpleNamespace(
            name=n, shape=list(module.input_shapes.get(n, [])))
            for n in input_names]
        self._outputs = [types.SimpleNamespace(name=n)
                         for n in module.output_names]

    def get_inputs(self):
        return self._inputs

    def get_outputs(self):
        return self._outputs

    def _vector(self, tag, feeds):
        seed = 0
        for value in feeds.values():
            flat = list(_flatten(value))
            seed = (seed * 131 + sum(int(round(x * 1000)) for x in flat[:16])) % 1000
        base = seed + (5000 if tag == "image" else 0)
        vec = [round((base + i) / 500.0, 6) for i in range(8)]
        if self.module.batched_outputs:
            return [vec]  # batched [1, D] row like real embedding graphs
        return vec

    def run(self, output_names, feeds):
        self.feeds.append(feeds)
        # Strict declared-input contract (mirrors real onnxruntime):
        declared = {i.name for i in self._inputs}
        missing = declared - set(feeds)
        if missing:
            raise RuntimeError(
                "Required inputs missing: " + ", ".join(sorted(missing)))
        extra = set(feeds) - declared
        if extra:
            raise RuntimeError("Unexpected feed inputs: " + str(sorted(extra)))
        if _rank(feeds["pixel_values"]) != 4:
            raise RuntimeError("pixel_values must be rank-4 [1, 3, S, S]")
        valid = {o.name for o in self._outputs}
        if output_names is None:
            self.output_calls.append(None)
            return [self._vector(t, feeds)
                    for t in ("text", "image")[: max(len(self._outputs), 1)]]
        for name in output_names:
            if name not in valid:
                raise RuntimeError(f"Unexpected output name: {name}")
        self.output_calls.append(list(output_names))
        # Declaration order matches (text_embeds, image_embeds).
        order = {"text": "text", "image": "image"}
        return [self._vector(order.get(n, "text"), feeds) for n in output_names]


def _flatten(value):
    if isinstance(value, (list, tuple)):
        for item in value:
            yield from _flatten(item)
    else:
        yield value


class AdapterTestCase(unittest.TestCase):
    def setUp(self):
        visual_index.unregister_embedder()
        self.tmp = tempfile.TemporaryDirectory()
        self.weights = os.path.join(self.tmp.name, "clip-weights")
        os.makedirs(self.weights)
        self._write_weights(self.weights)
        self._saved_ort = sys.modules.get("onnxruntime")
        self.fake_ort = FakeOnnxRuntime()
        sys.modules["onnxruntime"] = self.fake_ort
        # Prove no network: any socket creation is a hard failure.
        self._saved_socket = socket.socket

        def no_socket(*a, **k):
            raise AssertionError("semantic adapter touched the network")
        socket.socket = no_socket

    def tearDown(self):
        socket.socket = self._saved_socket
        if self._saved_ort is None:
            sys.modules.pop("onnxruntime", None)
        else:
            sys.modules["onnxruntime"] = self._saved_ort
        visual_index.unregister_embedder()
        self.tmp.cleanup()

    def _write_weights(self, directory):
        with open(os.path.join(directory, "model.onnx"), "wb") as fh:
            fh.write(b"placeholder")  # existence is what the adapter checks
        with open(os.path.join(directory, "vocab.txt"), "w", encoding="utf-8") as fh:
            fh.write("\n".join(VOCAB_LINES) + "\n")


class WeightsValidationTests(AdapterTestCase):
    def test_missing_directory_raises_and_registers_nothing(self):
        with self.assertRaises(semantic_adapter.WeightsNotFoundError) as ctx:
            semantic_adapter.register_local_embedder(os.path.join(self.tmp.name, "nope"))
        self.assertIn("pip install onnxruntime", str(ctx.exception))
        self.assertIsNone(visual_index.embedder_name())

    def test_incomplete_weights_list_missing_files(self):
        os.remove(os.path.join(self.weights, "vocab.txt"))
        with self.assertRaises(semantic_adapter.WeightsNotFoundError) as ctx:
            semantic_adapter.OnnxLocalEmbedder(self.weights)
        listed = str(ctx.exception).split("missing [", 1)[1].split("]", 1)[0]
        self.assertIn("vocab.txt", listed)
        self.assertNotIn("model.onnx", listed)  # only actually-missing files

    def test_vocab_without_special_tokens_rejected(self):
        with open(os.path.join(self.weights, "vocab.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello\nworld\n")
        with self.assertRaises(semantic_adapter.WeightsNotFoundError):
            semantic_adapter.WordpieceTokenizer(os.path.join(self.weights, "vocab.txt"))

    def test_missing_library_fails_activation_with_hint(self):
        # Simulate not-installed HERMETICALLY: a None entry in sys.modules
        # makes `import onnxruntime` raise ImportError even when a real
        # package exists on disk (sys.modules.pop alone would NOT prevent
        # re-import — the round-5 review reproduced that failure on machines
        # with user-site onnxruntime installed).
        sys.modules["onnxruntime"] = None
        with self.assertRaises(semantic_adapter.EmbedderLibraryNotFoundError) as ctx:
            semantic_adapter.register_local_embedder(self.weights)
        self.assertIn("onnxruntime", str(ctx.exception))
        self.assertIsNone(visual_index.embedder_name())

    def test_corrupt_or_incompatible_model_wrapped_as_adapter_error(self):
        # A real onnxruntime raises a raw protobuf/InvalidArgument error on a
        # corrupt or incompatible model.onnx; the adapter must wrap it in the
        # declared-family AdapterError contract instead of leaking internals.
        class BrokenORT(FakeOnnxRuntime):
            def InferenceSession(self, path, providers=None):
                raise RuntimeError("No graph was found in the protobuf")
        sys.modules["onnxruntime"] = BrokenORT()
        with self.assertRaises(semantic_adapter.AdapterError) as ctx:
            semantic_adapter.register_local_embedder(self.weights)
        self.assertNotIsInstance(ctx.exception,
                                 semantic_adapter.EmbedderLibraryNotFoundError)
        self.assertIn("model.onnx", str(ctx.exception))
        self.assertNotIn("pip install", str(ctx.exception))  # tailored hint
        self.assertIn("Re-download", str(ctx.exception))
        self.assertIsNone(visual_index.embedder_name())

    def test_wrong_session_inputs_rejected_before_embedding(self):
        self.fake_ort.input_names = ["text", "image"]
        with self.assertRaises(semantic_adapter.AdapterError):
            semantic_adapter.register_local_embedder(self.weights)
        self.assertIsNone(visual_index.embedder_name())


class TokenizerTests(AdapterTestCase):
    def setUp(self):
        super().setUp()
        self.tok = semantic_adapter.WordpieceTokenizer(
            os.path.join(self.weights, "vocab.txt"))

    def test_known_words_wrap_cls_sep(self):
        ids = self.tok.encode("hello world")
        self.assertEqual(ids[0], self.tok.cls)
        self.assertEqual(ids[-1], self.tok.sep)
        self.assertEqual(ids[1:-1], [self.tok.vocab["hello"], self.tok.vocab["world"]])

    def test_unknown_word_maps_to_unk(self):
        ids = self.tok.encode("zebra")
        self.assertIn(self.tok.unk, ids)

    def test_subword_continuation_uses_hash_prefix(self):
        ids = self.tok.encode("seashell")
        self.assertEqual(ids[1:-1],
                         [self.tok.vocab[p] for p in
                          ("sea", "##s", "##h", "##e", "##l", "##l")])

    def test_max_len_clamp_keeps_sep(self):
        short = semantic_adapter.WordpieceTokenizer.__new__(semantic_adapter.WordpieceTokenizer)
        short.__dict__.update(self.tok.__dict__)
        short.max_len = 3
        ids = short.encode("hello world hello world")
        self.assertLessEqual(len(ids), 3)
        self.assertEqual(ids[-1], self.tok.sep)

    def test_normalization_nfkc_and_case(self):
        self.assertEqual(self.tok.normalize("HELLO, World!"), "hello world")
        self.assertEqual(self.tok.normalize("\uFB01ne"), "fine")  # NFKC ligature


class PreprocessTests(AdapterTestCase):
    def test_flat_nchw_shape_and_channel_order(self):
        w = h = 4
        pixels = bytes([255, 0, 0] * (w * h))  # solid red
        out = semantic_adapter.preprocess_frame(pixels, w, h, size=2)
        self.assertEqual(len(out), 3 * 2 * 2)
        r0 = (1.0 - semantic_adapter.CLIP_MEAN[0]) / semantic_adapter.CLIP_STD[0]
        g0 = (0.0 - semantic_adapter.CLIP_MEAN[1]) / semantic_adapter.CLIP_STD[1]
        for i in range(4):  # R plane constant, G/B planes constant zeros
            self.assertAlmostEqual(out[i], r0, places=6)
            self.assertAlmostEqual(out[4 + i], g0, places=6)
            self.assertAlmostEqual(out[8 + i], (0.0 - semantic_adapter.CLIP_MEAN[2]) / semantic_adapter.CLIP_STD[2], places=6)

    def test_bad_pixel_count_rejected(self):
        with self.assertRaises(semantic_adapter.AdapterError):
            semantic_adapter.preprocess_frame(b"\x00" * 5, 2, 2, size=2)


class ActivationTests(AdapterTestCase):
    def test_activation_ranking_and_removal(self):
        tag = semantic_adapter.register_local_embedder(self.weights)
        self.assertTrue(tag.startswith(semantic_adapter.ADAPTER_NAME))
        self.assertIn("clip-weights", tag)
        # the registered embedder answers queries through the fake session
        self.assertTrue(callable(visual_index._embedder["embed_text"]))
        vec = visual_index._embedder["embed_text"]("sea shell")
        self.assertEqual(len(vec), 8)
        semantic_adapter.deactivate_local_embedder()
        self.assertIsNone(visual_index.embedder_name())

    def test_embed_frame_feeds_rank4_nchw_batch(self):
        embedder = semantic_adapter.OnnxLocalEmbedder(self.weights).warmup()
        vec = embedder.embed_frame(bytes([10, 20, 30] * (8 * 8)), 8, 8)
        self.assertEqual(len(vec), 8)
        feed = self.fake_ort.sessions[0].feeds[-1]["pixel_values"]
        # True rank-4 [1, 3, S, S] nested tensor (round-13 native P1 fix).
        self.assertEqual(len(feed), 1)
        self.assertEqual(len(feed[0]), 3)  # channel-first
        self.assertEqual(len(feed[0][0]), 224)
        self.assertEqual(len(feed[0][0][0]), 224)
        self.assertEqual(_rank(feed), 4)
        self.assertTrue(all(isinstance(x, float)
                            for row in feed[0][0] for x in row))
        # Joint contract: the text tower is also fed ([PAD]=0-filled ids).
        ids = self.fake_ort.sessions[0].feeds[-1]["input_ids"]
        self.assertEqual(len(ids), 1)
        self.assertEqual(len(ids[0]), 77)
        self.assertTrue(all(i == 0 for i in ids[0]))

    def test_embed_text_feeds_token_ids_and_zero_image_tower(self):
        embedder = semantic_adapter.OnnxLocalEmbedder(self.weights).warmup()
        embedder.embed_text("hello world")
        feeds = self.fake_ort.sessions[0].feeds[-1]
        feed = feeds["input_ids"]
        self.assertEqual(len(feed), 1)
        self.assertEqual(len(feed[0]), 4)  # CLS hello world SEP
        pv = feeds["pixel_values"]
        self.assertEqual(_rank(pv), 4)
        self.assertEqual(len(pv[0][0][0]), 224)
        self.assertTrue(all(x == 0.0 for x in _flatten(pv)))

    def test_config_overrides_size(self):
        import json
        with open(os.path.join(self.weights, "adapter_config.json"), "w", encoding="utf-8") as fh:
            json.dump({"image_size": 8, "max_len": 16}, fh)
        embedder = semantic_adapter.OnnxLocalEmbedder(self.weights)
        self.assertEqual(embedder.image_size, 8)
        embedder.embed_frame(bytes([1, 2, 3] * (4 * 4)), 4, 4)
        feed = self.fake_ort.sessions[0].feeds[-1]["pixel_values"]
        self.assertEqual(len(feed[0][0]), 8)
        self.assertEqual(len(feed[0][0][0]), 8)


class JointGraphContractTests(AdapterTestCase):
    """Round-13 regressions for the native-round12 P1 findings: the strict
    fake session enforces the declared joint input contract, so these tests
    reproduce (and now prove fixed) the 'Required inputs missing' failures
    and the flat [1, 3, S*S] tensor defect without any real weights."""

    def test_text_and_frame_calls_satisfy_joint_contract(self):
        # Pre-fix this failed exactly like the native probe:
        # 'Required inputs missing: pixel_values' / '... input_ids'.
        tag = semantic_adapter.register_local_embedder(self.weights)
        self.assertTrue(tag)
        embedder = visual_index._embedder
        vec_t = embedder["embed_text"]("hello world")
        vec_f = embedder["embed_frame"](bytes([1, 2, 3] * (4 * 4)), 4, 4)
        self.assertEqual(len(vec_t), 8)
        self.assertEqual(len(vec_f), 8)
        session = self.fake_ort.sessions[0]
        for feeds in session.feeds:  # every run fed BOTH declared inputs
            self.assertEqual(set(feeds), {"input_ids", "pixel_values"})
            self.assertEqual(_rank(feeds["pixel_values"]), 4)
            self.assertEqual(_rank(feeds["input_ids"]), 2)

    def test_role_outputs_selected_by_name(self):
        embedder = semantic_adapter.OnnxLocalEmbedder(self.weights).warmup()
        vec_t = embedder.embed_text("hello")
        vec_f = embedder.embed_frame(bytes([1, 2, 3] * (4 * 4)), 4, 4)
        session = self.fake_ort.sessions[0]
        self.assertEqual(session.output_calls[0], ["text_embeds"])
        self.assertEqual(session.output_calls[1], ["image_embeds"])
        # The two roles really select different graph outputs.
        self.assertNotEqual(vec_t, vec_f)

    def test_single_output_serves_both_roles(self):
        self.fake_ort.output_names = ["embeddings"]
        embedder = semantic_adapter.OnnxLocalEmbedder(self.weights).warmup()
        embedder.embed_text("hello")
        embedder.embed_frame(bytes([1, 2, 3] * (4 * 4)), 4, 4)
        session = self.fake_ort.sessions[0]
        self.assertEqual(session.output_calls, [["embeddings"], ["embeddings"]])

    def test_batched_output_row_is_squeezed(self):
        self.fake_ort.batched_outputs = True  # graphs returning [1, D]
        embedder = semantic_adapter.OnnxLocalEmbedder(self.weights).warmup()
        vec = embedder.embed_text("hello")
        self.assertEqual(len(vec), 8)
        self.assertTrue(all(isinstance(x, float) for x in vec))

    def test_static_declared_shapes_drive_zero_fill(self):
        import json
        with open(os.path.join(self.weights, "adapter_config.json"), "w", encoding="utf-8") as fh:
            json.dump({"image_size": 32, "max_len": 16}, fh)
        self.fake_ort.input_shapes = {"input_ids": ["batch", 16],
                                      "pixel_values": ["batch", 3, 32, 32]}
        embedder = semantic_adapter.OnnxLocalEmbedder(self.weights).warmup()
        embedder.embed_frame(bytes([1, 2, 3] * (4 * 4)), 4, 4)
        ids = self.fake_ort.sessions[0].feeds[-1]["input_ids"]
        self.assertEqual(len(ids[0]), 16)  # declared static L, not default
        embedder.embed_text("hello")
        pv = self.fake_ort.sessions[0].feeds[-1]["pixel_values"]
        self.assertEqual(len(pv[0][0][0]), 32)  # declared static S

    def test_static_size_mismatch_rejected_actionably(self):
        self.fake_ort.input_shapes["pixel_values"] = ["batch", 3, 64, 64]
        embedder = semantic_adapter.OnnxLocalEmbedder(self.weights).warmup()
        with self.assertRaises(semantic_adapter.AdapterError) as ctx:
            embedder.embed_frame(bytes([1, 2, 3] * (4 * 4)), 4, 4)
        self.assertIn("image_size", str(ctx.exception))
        self.assertIn("64", str(ctx.exception))

    def test_wrong_rank_declared_inputs_rejected_before_embedding(self):
        self.fake_ort.input_shapes["pixel_values"] = ["batch", "seq", 3]
        with self.assertRaises(semantic_adapter.AdapterError) as ctx:
            semantic_adapter.register_local_embedder(self.weights)
        self.assertIn("rank-4", str(ctx.exception))
        self.assertIsNone(visual_index.embedder_name())


if __name__ == "__main__":
    unittest.main()

"""Milestone 5 (round 6) — the REAL project-scoped visual search channel.

Roadmap acceptance covered here on a labelled collection with real ffmpeg:
a spoken-only phrase retrieves via the text channels, a visible-only query
retrieves via picture content alone, fusion keeps both, the per-fingerprint
cache invalidates on a changed file, and the channel degrades honestly
without ffmpeg. No model is downloaded; the descriptor is the built-in
deterministic omhist-v1 (boundaries asserted in visual_index).
"""
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import server
import visual_index

FFMPEG = visual_index.find_ffmpeg()


def make_video(path, color, seconds=2.0, fps=8):
    import subprocess
    r = subprocess.run(
        [FFMPEG, "-y", "-hide_banner", "-loglevel", "error",
         "-f", "lavfi", "-i", f"color=c={color}:s=64x64:r={fps}:d={seconds}",
         "-pix_fmt", "yuv420p", str(path)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert r.returncode == 0, r.stderr.decode()[-300:]


def labelled_project(tmp):
    """Labelled collection: red flash clip, blue flash clip, and one clip
    whose DESCRIPTION mentions spoken words but whose picture is neutral."""
    red, blue, gray = tmp / "red.mp4", tmp / "blue.mp4", tmp / "gray.mp4"
    make_video(red, "red"); make_video(blue, "blue"); make_video(gray, "gray")
    proj = {
        "slug": "t-visual", "media": [
            {"id": "m-red", "name": "untitled 01", "kind": "video",
             "src": str(red), "duration": 2.0},
            {"id": "m-blue", "name": "untitled 02", "kind": "video",
             "src": str(blue), "duration": 2.0},
            {"id": "m-say", "name": "interview take", "kind": "video",
             "src": str(gray), "duration": 2.0,
             "description": "she says the word elephant twice"}],
        "tracks": [{"id": "V1", "name": "Video 1", "clips": [
            {"id": "c1", "mediaId": "m-red", "start": 0.0, "in": 0.0, "out": 2.0},
            {"id": "c2", "mediaId": "m-blue", "start": 2.0, "in": 0.0, "out": 2.0},
            {"id": "c3", "mediaId": "m-say", "start": 4.0, "in": 0.0, "out": 2.0}]}],
        "subtitles": {"cues": [{"id": "q1", "start": 4.2, "end": 5.0,
                                "text": "elephant"}]},
    }
    return proj, {"m-red": red, "m-blue": blue, "m-say": gray}


def entries_for(proj):
    return [{"mediaId": m["id"], "path": m["src"], "duration": m.get("duration"),
             "name": m.get("name")} for m in proj["media"]]


@unittest.skipUnless(FFMPEG, "no ffmpeg available for frame sampling")
class VisualChannelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="om-visual-"))
        cls.proj, cls.paths = labelled_project(cls.tmp)
        cls.cache = cls.tmp / "cache"
        cls.index, cls.ffmpeg = visual_index.build_index(
            entries_for(cls.proj), cls.cache)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_all_labelled_media_indexed(self):
        self.assertEqual(set(self.index), {"m-red", "m-blue", "m-say"})
        for rec in self.index.values():
            self.assertEqual(rec["model"], visual_index.MODEL_VERSION)
            self.assertTrue(rec["frames"])

    def test_visible_only_query_retrieves_from_picture(self):
        # "red" appears nowhere in names/descriptions/cues — only in pixels.
        hits = visual_index.text_hits(self.index, "red")
        self.assertEqual([h["mediaId"] for h in hits], ["m-red"])
        self.assertEqual(hits[0]["matchType"], "visual")
        self.assertEqual(hits[0]["sourceType"], "visual")
        # and "blue" the blue clip (verifies it is picture-driven, not luck)
        hits = visual_index.text_hits(self.index, "blue")
        self.assertEqual([h["mediaId"] for h in hits], ["m-blue"])

    def test_spoken_only_query_has_no_visual_hits(self):
        self.assertEqual(visual_index.text_hits(self.index, "elephant"), [])

    def test_top5_retrieval_on_labelled_collection(self):
        for query, expected in (("red", "m-red"), ("blue", "m-blue")):
            hits = visual_index.text_hits(self.index, query)[:5]
            self.assertIn(expected, [h["mediaId"] for h in hits], query)

    def test_changed_file_invalidates_its_own_cache_entry(self):
        # rebuild is cached; replace one source and the fingerprint must move
        entries = entries_for(self.proj)
        index2, _ = visual_index.build_index(entries, self.cache)
        self.assertEqual(index2["m-red"]["fingerprint"], self.index["m-red"]["fingerprint"])
        make_video(self.paths["m-red"], "blue")  # same id, new picture
        index3, _ = visual_index.build_index(entries, self.cache)
        self.assertNotEqual(index3["m-red"]["fingerprint"], self.index["m-red"]["fingerprint"])
        self.assertNotEqual(index3["m-red"]["summary"], self.index["m-red"]["summary"])

    def test_image_query_similar_to_ranks_own_colour_first(self):
        pixels = visual_index._sample_frame(FFMPEG, self.paths["m-blue"], 1.0)
        hits = visual_index.similar_to(self.index, pixels, limit=3)
        self.assertTrue(hits)
        self.assertEqual(hits[0]["mediaId"], "m-blue")
        self.assertEqual(hits[0]["matchType"], "visual-similar")

    def test_no_model_is_auto_loaded(self):
        # the built-in path never imports a model library; the plug-in point
        # exists but stays None unless something registers it explicitly.
        import visual_index as vi
        self.assertIsNone(vi._embedder)


@unittest.skipUnless(FFMPEG, "no ffmpeg available for frame sampling")
class ServerFusionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="om-visual-srv-"))
        self.proj, self.paths = labelled_project(self.tmp)
        # keep every write inside the temp dir: media paths are absolute and
        # the visual cache lives under the temp "project dir"
        patcher = mock.patch.object(server, "abs_media",
                                    lambda p, m: Path(m["src"]))
        patcher.start(); self.addCleanup(patcher.stop)
        patcher = mock.patch.object(server, "proj_dir", lambda slug: self.tmp)
        patcher.start(); self.addCleanup(patcher.stop)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_search_fuses_spoken_and_visible_channels(self):
        result = server.search_project(self.proj, "red")
        self.assertTrue(result["visualSupported"])
        self.assertEqual(result["visualModel"], visual_index.MODEL_VERSION)
        visual_ids = [r.get("mediaId") for r in result["visual"]]
        self.assertEqual(visual_ids, ["m-red"])
        # the fused ranked list carries the visual row with its own matchType
        row = next((r for r in result["results"] if r["sourceType"] == "visual"), None)
        self.assertIsNotNone(row)
        self.assertEqual(row["matchType"], "visual")
        self.assertIn("score", row)
        # spoken-only query: text channels only, no visual rows
        spoken = server.search_project(self.proj, "elephant")
        self.assertEqual(spoken["visual"], [])
        self.assertTrue(spoken["results"])
        self.assertNotIn("visual", {r["sourceType"] for r in spoken["results"]})

    def test_offline_reopening_is_cached_and_bounded(self):
        server.search_project(self.proj, "blue")  # builds + caches
        cache_files = list((self.tmp / visual_index._CACHE_NAME).glob("*.json"))
        self.assertEqual(len(cache_files), 3)
        # second query is served from the fingerprint cache (no re-sample):
        # deleting the sources must not empty the index this round
        for p in self.paths.values():
            p.unlink()
        result = server.search_project(self.proj, "blue")
        self.assertEqual([r.get("mediaId") for r in result["visual"]], ["m-blue"])


class FakeEmbedder(dict):
    """Deterministic fake embedder implementing the round-10 contract
    (a plain dict with name + callables).

    embed_frame returns the frame's normalised mean RGB; embed_text maps a
    fixed vocabulary to unit vectors, so cosine ranking is exactly
    predictable without any model, install or network.
    """
    VOCAB = {"red": [1.0, 0.0, 0.0], "blue": [0.0, 0.0, 1.0],
             "gray": [0.5, 0.5, 0.5], "green": [0.0, 1.0, 0.0]}

    def __init__(self, name="fake-embed-v1", frame_ok=True):
        super().__init__(name=name)
        self.frame_ok = frame_ok
        self.text_calls = []
        self["embed_frame"] = self._embed_frame
        self["embed_text"] = self._embed_text

    def _embed_frame(self, pixels, w, h):
        if not self.frame_ok:
            raise RuntimeError("model unavailable")
        n = max(1, len(pixels) // 3)
        return [sum(pixels[0::3]) / n / 255.0,
                sum(pixels[1::3]) / n / 255.0,
                sum(pixels[2::3]) / n / 255.0]

    def _embed_text(self, text):
        self.text_calls.append(str(text))
        return list(self.VOCAB.get(str(text).strip().lower(), [0.0, 0.0, 0.0]))


def vector_index():
    """Hand-built index (no ffmpeg needed) with one vector frame per media."""
    return {"m-red": {"name": "red clip", "summary": "red",
                      "frames": [{"t": 0.5, "vector": [1.0, 0.0, 0.0],
                                  "descriptor": [0.1]}]},
            "m-blue": {"name": "blue clip", "summary": "blue",
                       "frames": [{"t": 1.25, "vector": [0.0, 0.0, 1.0],
                                   "descriptor": [0.2]}]},
            "m-gray": {"name": "gray clip", "summary": "gray",
                       "frames": [{"t": 0.75, "vector": [0.5, 0.5, 0.5],
                                   "descriptor": [0.3]}]}}


class SemanticEmbedderTests(unittest.TestCase):
    """Round-10 M5 (native P1): the OPTIONAL semantic query channel —
    registered-embedder contract, cosine ranking, honest [] fallbacks and
    cache consistency. All fakes: no model, no install, no network. The
    histogram channel stays the offline default in every case."""

    def setUp(self):
        visual_index.unregister_embedder()
        self.addCleanup(visual_index.unregister_embedder)

    def test_no_embedder_means_no_semantic_channel(self):
        self.assertEqual(visual_index.semantic_hits(vector_index(), "red"), [])
        self.assertIsNone(visual_index.embedder_name())

    def test_embedder_without_embed_text_stays_histogram_only(self):
        visual_index.register_embedder(
            {"name": "frame-only", "embed_frame": lambda px, w, h: [0.1, 0.2]})
        self.assertEqual(visual_index.semantic_hits(vector_index(), "red"), [])
        # the histogram channel still answers from the same index
        hits = visual_index.text_hits({"m-red": {"words": ["red"], "summary": "red",
                                                 "frames": []}}, "red")
        self.assertEqual(len(hits), 1)

    def test_query_embedding_and_cosine_ranking(self):
        fake = FakeEmbedder()
        visual_index.register_embedder(fake)
        self.assertEqual(visual_index.embedder_name(), "fake-embed-v1")
        hits = visual_index.semantic_hits(vector_index(), "red", limit=5)
        self.assertEqual(fake.text_calls, ["red"])  # the raw query is embedded
        # exact match first, partial (0.577 cosine) second, orthogonal excluded
        self.assertEqual([h["mediaId"] for h in hits], ["m-red", "m-gray"])
        self.assertEqual(hits[0]["relevance"], 1.0)
        # [1,0,0] vs [0.5,0.5,0.5]: cosine = 0.5 / sqrt(0.75) ≈ 0.5774
        self.assertAlmostEqual(hits[1]["relevance"], 0.5774, places=4)
        self.assertNotIn("m-blue", [h["mediaId"] for h in hits])  # cosine 0 excluded
        for h in hits:
            self.assertEqual(h["matchType"], "visual-semantic")
            self.assertEqual(h["model"], "fake-embed-v1")  # provenance visible
            self.assertEqual(h["sourceType"], "visual")

    def test_limit_caps_top_five(self):
        visual_index.register_embedder(FakeEmbedder())
        hits = visual_index.semantic_hits(vector_index(), "gray", limit=2)
        self.assertEqual(len(hits), 2)

    def test_empty_query_blank_query_and_unknown_phrase(self):
        visual_index.register_embedder(FakeEmbedder())
        self.assertEqual(visual_index.semantic_hits(vector_index(), ""), [])
        self.assertEqual(visual_index.semantic_hits(vector_index(), "   "), [])
        # unknown phrase -> zero query vector -> no fabricated relevance
        self.assertEqual(visual_index.semantic_hits(vector_index(), "elephant"), [])

    def test_embed_text_failure_degrades_to_empty(self):
        def bad_embed(text):
            raise RuntimeError("tokenizer missing")
        visual_index.register_embedder(
            {"name": "broken", "embed_frame": lambda px, w, h: [1.0],
             "embed_text": bad_embed})
        self.assertEqual(visual_index.semantic_hits(vector_index(), "red"), [])

    def test_unregister_restores_histogram_default(self):
        visual_index.register_embedder(FakeEmbedder())
        self.assertTrue(visual_index.semantic_hits(vector_index(), "red"))
        visual_index.unregister_embedder()
        self.assertEqual(visual_index.semantic_hits(vector_index(), "red"), [])
        self.assertIsNone(visual_index.embedder_name())


@unittest.skipUnless(FFMPEG, "no ffmpeg available for frame sampling")
class SemanticIndexCacheTests(unittest.TestCase):
    """Cache records carry the embedder identity: swapping or removing the
    embedder invalidates vectors so a stale model can never rank queries."""

    def setUp(self):
        visual_index.unregister_embedder()
        self.addCleanup(visual_index.unregister_embedder)
        self.tmp = Path(tempfile.mkdtemp(prefix="om-semantic-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        red = self.tmp / "red.mp4"
        make_video(red, "red")
        self.entries = [{"mediaId": "m-red", "path": str(red), "duration": 2.0,
                         "name": "red clip"}]
        self.cache = self.tmp / "cache"

    def test_histogram_index_keeps_descriptors_and_no_vectors(self):
        index, _ = visual_index.build_index(self.entries, self.cache)
        record = index["m-red"]
        self.assertIsNone(record["embedder"])
        for f in record["frames"]:
            self.assertTrue(f.get("descriptor"))
            self.assertNotIn("vector", f)

    def test_embedded_index_keeps_both_channels(self):
        visual_index.register_embedder(FakeEmbedder())
        index, _ = visual_index.build_index(self.entries, self.cache)
        record = index["m-red"]
        self.assertEqual(record["embedder"], "fake-embed-v1")
        for f in record["frames"]:
            self.assertTrue(f.get("vector"))
            self.assertTrue(f.get("descriptor"))  # histogram fallback kept
        self.assertTrue(visual_index.semantic_hits(index, "red"))

    def test_frame_embedding_failure_keeps_histogram_entry(self):
        visual_index.register_embedder(FakeEmbedder(frame_ok=False))
        index, _ = visual_index.build_index(self.entries, self.cache)
        for f in index["m-red"]["frames"]:
            self.assertTrue(f.get("descriptor"))
            self.assertNotIn("vector", f)  # failed embed_frame adds no vector
        self.assertEqual(visual_index.semantic_hits(index, "red"), [])

    def test_removing_embedder_invalidates_vectors(self):
        visual_index.register_embedder(FakeEmbedder())
        visual_index.build_index(self.entries, self.cache)
        visual_index.unregister_embedder()
        index, _ = visual_index.build_index(self.entries, self.cache)
        # stale vectors are gone; the plain histogram channel re-serves the query
        self.assertIsNone(index["m-red"]["embedder"])
        for f in index["m-red"]["frames"]:
            self.assertNotIn("vector", f)
        self.assertEqual(visual_index.semantic_hits(index, "red"), [])
        self.assertTrue(visual_index.text_hits(index, "red"))


class DegradationTests(unittest.TestCase):
    def test_missing_ffmpeg_degrades_honestly(self):
        with mock.patch.object(visual_index, "find_ffmpeg", lambda: None):
            index, ffmpeg = visual_index.build_index(
                [{"mediaId": "m1", "path": "/nonexistent.mp4", "duration": 2}],
                "/tmp/om-visual-none")
        self.assertEqual(index, {})
        self.assertIsNone(ffmpeg)

    def test_server_reports_unsupported_without_visual_data(self):
        # no readable media files -> channel stays honestly off, text search works
        proj = {"slug": "t-noimg", "media": [
            {"id": "m1", "name": "missing file", "kind": "video",
             "src": "definitely-missing-xyz.mp4", "duration": 2.0}],
            "tracks": [], "subtitles": {"cues": []}}
        tmp = Path(tempfile.mkdtemp(prefix="om-visual-none-"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        with mock.patch.object(server, "proj_dir", lambda slug: tmp), \
                mock.patch.object(visual_index, "find_ffmpeg", lambda: None):
            result = server.search_project(proj, "missing")
        self.assertFalse(result["visualSupported"])
        self.assertEqual(result["visual"], [])


if __name__ == "__main__":
    unittest.main()
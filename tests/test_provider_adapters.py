"""Milestone 6 — opt-in provider adapters and the local assistant context.

Live provider calls are never performed here; the transport is injected.
"""
import json
import os
import unittest
from unittest import mock

import provider_adapters
import operations


def project():
    return {
        "media": [{"id": "m1", "name": "clip a", "kind": "video",
                   "src": "/secret/path/a.mp4"}],
        "tracks": [{"id": "V1", "name": "Video 1", "clips": [
            {"id": "c1", "mediaId": "m1", "start": 0, "in": 0, "out": 4}]}],
        "subtitles": {"cues": [{"id": "s1", "start": 0, "end": 2, "text": "hi"}]},
    }


class LocalContextTests(unittest.TestCase):
    def test_summary_is_compact_and_path_free(self):
        summary = provider_adapters.project_summary(project())
        self.assertEqual([m["id"] for m in summary["media"]], ["m1"])
        self.assertNotIn("src", json.dumps(summary))
        self.assertNotIn("/secret", json.dumps(summary))
        self.assertEqual(summary["subtitleCueCount"], 1)

    def test_tool_schemas_match_the_operation_registry(self):
        schema_names = {t["name"] for t in provider_adapters.TOOL_SCHEMAS}
        self.assertEqual(schema_names, set(operations.OPERATIONS))

    def test_local_context_is_valid_json(self):
        json.loads(provider_adapters.local_assistant_context(project()))


class AdapterOptInTests(unittest.TestCase):
    def _env(self, opt_in="0", cred=""):
        env = {provider_adapters.OPT_IN_ENV: opt_in,
               provider_adapters.CREDENTIAL_ENV["claude"]: cred}
        return mock.patch.dict(os.environ, env, clear=False)

    def test_disabled_by_default(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(provider_adapters.OPT_IN_ENV, None)
            with self.assertRaises(provider_adapters.ProviderDisabled):
                provider_adapters.ClaudeAdapter().send("hello")

    def test_opt_in_without_credential_is_refused(self):
        with self._env(opt_in="1", cred=""):
            with self.assertRaises(provider_adapters.ProviderDisabled):
                provider_adapters.OpenAIAdapter().send("hello")

    def test_enabled_adapter_uses_injected_transport(self):
        seen = []

        def transport(payload):
            seen.append(payload)
            return "ok"

        with self._env(opt_in="1", cred="secret"):
            result = provider_adapters.ClaudeAdapter(transport=transport).send(
                "cut the intro", context={"tracks": []})
        self.assertEqual(result, "ok")
        self.assertEqual(seen[0]["prompt"], "cut the intro")

    def test_opt_in_without_transport_is_refused_not_sent(self):
        # no transport configured -> a documented shell, never a silent call
        with self._env(opt_in="1", cred="secret"):
            with self.assertRaises(provider_adapters.ProviderDisabled):
                provider_adapters.OpenAIAdapter().send("hello")


if __name__ == "__main__":
    unittest.main()

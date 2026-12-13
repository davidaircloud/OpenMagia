"""Milestone 6 — optional assisted-editing provider adapters.

Two pieces, both strictly local by default:

* `project_summary` + `TOOL_SCHEMAS` — the compact context (media/clip IDs,
  ranges, cue counts) and operation schemas that the installed LOCAL text
  model receives when an assisted edit is requested from the UI. No raw
  file paths and no media content are included.

* `ClaudeAdapter` / `OpenAIAdapter` — OPTIONAL remote API adapters for the
  same task. They are DISABLED unless the operator explicitly opts in with
  the environment variable OPENMAGIA_REMOTE_PROVIDERS=1. Credentials come
  only from environment variables (never project files), and the opt-in
  documentation below states exactly what content would be sent: the
  compact project summary, the tool schemas and the assistant's prompt
  text. Nothing else — no media, no paths, no project JSON wholesale.

No live provider validation has been performed (no credentials, no network
in the build environment); these adapters are shipped untested against real
APIs and must not be described as verified.
"""
import json
import os

OPT_IN_ENV = "OPENMAGIA_REMOTE_PROVIDERS"
CREDENTIAL_ENV = {"claude": "OPENMAGIA_ANTHROPIC_API_KEY",
                  "openai": "OPENMAGIA_OPENAI_API_KEY"}

SENT_CONTENT_NOTE = (
    "With opt-in enabled, an assisted request sends to the remote provider: "
    "the compact project summary (IDs, names, ranges, cue counts only), the "
    "operation tool schemas and the assistant prompt text. No media files, "
    "no file paths and no full project JSON are sent.")


class ProviderDisabled(RuntimeError):
    pass


def remote_providers_enabled():
    return os.environ.get(OPT_IN_ENV, "") == "1"


# Tool schemas mirror the operations registry (operations.OPERATIONS) so an
# assistant's proposals and the inspector's edits go through one validator.
TOOL_SCHEMAS = [
    {"name": "splitClip", "description": "Split a clip at a timeline second.",
     "parameters": {"clipId": "string", "at": "number"}},
    {"name": "trimClip", "description": "Retrim a clip's source in/out.",
     "parameters": {"clipId": "string", "in": "number", "out": "number"}},
    {"name": "insertRange", "description": "Insert a media range onto a track.",
     "parameters": {"trackId": "string", "mediaId": "string",
                    "start": "number", "in": "number", "out": "number"}},
    {"name": "setGrade", "description": "Set (or clear) a clip's color grade/LUT.",
     "parameters": {"clipId": "string", "color": "object|null"}},
    {"name": "setTransition", "description": "Set a clip transition.",
     "parameters": {"clipId": "string",
                    "transition": {"type": "string", "dur": "number"}}},
]


def project_summary(proj):
    """Compact, path-free project state for a text model (Milestone 6)."""
    media = [{"id": m.get("id"), "name": m.get("name"), "kind": m.get("kind")}
             for m in (proj.get("media") or [])]
    tracks = []
    for t in (proj.get("tracks") or []):
        tracks.append({"id": t.get("id"), "name": t.get("name"),
                       "clips": [{"id": c.get("id"), "mediaId": c.get("mediaId"),
                                  "start": c.get("start"), "in": c.get("in"),
                                  "out": c.get("out")}
                                 for c in (t.get("clips") or [])]})
    cues = ((proj.get("subtitles") or {}).get("cues")) or []
    return {"media": media, "tracks": tracks, "subtitleCueCount": len(cues),
            "tools": TOOL_SCHEMAS}


def local_assistant_context(proj):
    """What the installed LOCAL model receives; stays entirely on-device."""
    return json.dumps(project_summary(proj), sort_keys=True)


class _BaseAdapter:
    provider = None

    def __init__(self, transport=None):
        # transport(callable[[dict]) -> str]; injectable for offline tests
        self._transport = transport

    @property
    def enabled(self):
        return remote_providers_enabled() and bool(os.environ.get(CREDENTIAL_ENV[self.provider]))

    def send(self, prompt, context=None):
        """Send the compact summary + prompt to the provider. Raises
        ProviderDisabled unless the operator explicitly opted in AND a
        credential is present in the environment."""
        if not remote_providers_enabled():
            raise ProviderDisabled(
                f"remote {self.provider} provider is disabled; set {OPT_IN_ENV}=1 to opt in. {SENT_CONTENT_NOTE}")
        if not os.environ.get(CREDENTIAL_ENV[self.provider]):
            raise ProviderDisabled(
                f"no {self.provider} credential in {CREDENTIAL_ENV[self.provider]}; "
                "credentials are never read from project files")
        if self._transport is None:
            raise ProviderDisabled(
                "no transport configured; this adapter is a documented shell "
                "and has not been validated against the live API")
        payload = {"prompt": prompt, "projectSummary": context or {}}
        return self._transport(payload)


class ClaudeAdapter(_BaseAdapter):
    provider = "claude"


class OpenAIAdapter(_BaseAdapter):
    provider = "openai"


ADAPTERS = {"claude": ClaudeAdapter, "openai": OpenAIAdapter}

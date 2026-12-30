"""Tell questions from requests before Magia acts.

"Can you use Huashu Motion?" asks what Magia can do and gets an answer in
words. "Can we create an audio for the clips" asks Magia to do something and
gets the matching review card. The difference is whether anything is left
once the polite question frame, the verb and the capability's own name are
taken away: a request names what to make or what to change.
"""
import re

CAPABILITIES = {
    "avatar": r"(?:talking |ai |digital )?avatars?|talking[- ]heads?|lip[- ]?sync(?:ed|ing)?|(?:talking )?presenters?",
    "speech": r"speech(?:es)?|voice[- ]?overs?|voice (?:cloning|clones?)|narrations?|text[- ]to[- ]speech|voices?",
    "motion": r"huashu(?:[- ]motion)?|motion[- ](?:films?|graphics?|videos?|clips?|cards?|titles?)|kinetic (?:type|typography)|whiteboard",
    "music": r"music|songs?|soundtracks?|(?:background|music) tracks?|scores?|jingles?|tunes?",
    "audio": r"audio|sound(?:s| ?track)?",
    "effects": r"sound ?effects?|sfx|foley",
    "storyboard": r"storyboards?",
    "captions": r"captions?|subtitles?",
    "video": r"videos?|clips?|scenes?",
    "image": r"images?|pictures?|photos?",
}
_FRAME = re.compile(
    r"^\s*(?:is\s+it\s+possible\s+to|is\s+there\s+(?:a\s+way\s+to|any\s+way\s+to)|do\s+you\s+(?:support|have))\s*"
    r"|^\s*(?:hey|hi|ok(?:ay)?|so|magia)?[,\s]*"
    r"(?:can|could|would|will|do|does|are|is|did)\s+(?:you|we|i|it|openmagia|magia|this|there)"
    r"(?:\s+(?:be\s+able\s+to|able\s+to|know\s+how\s+to|also|still|already|actually|even|really))*\s*",
    re.I)
_VERB = r"(?:use|using|do|support|handle|work\s+with|run|make|create|generate|add|compose|write|produce|have|know)"
_FILLER = {"a", "an", "the", "it", "this", "that", "with", "here", "too", "also", "now", "yet", "in", "on",
           "openmagia", "magia", "me", "us", "for", "please", "any", "some", "kind", "of", "sort", "stuff",
           "things", "thing", "yourself", "app", "editor", "already", "engine", "skill", "model", "feature", "tool"}
_EDIT_AUDIO = re.compile(r"\b(?:lower|raise|louder|quieter|softer|mute|unmute|volume|gain|fade|duck|clean(?:er|\s+up)?|"
                         r"denoise|noise|clearer|balance|level|normali[sz]e|remove|cut|trim|detach|sync)\b", re.I)
_MAKE = re.compile(r"\b(?:create|make|generate|add|compose|write|produce|need|want|give|get|put|score|suggest|draft|"
                   r"recommend|could\s+use|would\s+like)\b", re.I)


def _strip_capability(text, topic):
    # Only the asked-about capability is stripped: "audio for the clips" keeps "clips".
    return re.sub(r"\b(?:" + CAPABILITIES[topic] + r")\b", " ", text, flags=re.I)


def capability_question(message):
    """The capability a yes/no question asks about, or None when it asks for something."""
    text = str(message or "").strip()
    if not text or len(text) > 200:
        return None
    frame = _FRAME.match(text)
    if not frame and not re.match(r"^\s*(?:what|which)\b.*\b(?:can|do)\b", text, re.I):
        return None
    topic = next((name for name, pattern in CAPABILITIES.items() if re.search(r"\b(?:" + pattern + r")\b", text, re.I)), None)
    if topic is None:
        return None
    rest = text[frame.end():] if frame else re.sub(r"^\s*(?:what|which)\b", " ", text, flags=re.I)
    rest = re.sub(r"\b" + _VERB + r"\b", " ", rest, flags=re.I)
    rest = _strip_capability(rest, topic)
    words = [w for w in re.findall(r"[a-z0-9']+", rest.casefold()) if w not in _FILLER]
    words = [w for w in words if w not in ("can", "do", "you", "kinds", "types", "type", "what", "which", "make", "made")]
    return topic if not words else None


def music_request(message):
    """'music' when the person asks for new music or audio, 'effects' for sound effects, else None."""
    text = str(message or "")
    if _EDIT_AUDIO.search(text):
        return None  # changing the sound that is already there is an edit, not new music
    if re.search(r"\b(?:" + CAPABILITIES["effects"] + r")\b", text, re.I) and _MAKE.search(text):
        return "effects"
    wants = re.search(r"\b(?:" + CAPABILITIES["music"] + r"|" + CAPABILITIES["audio"] + r")\b", text, re.I)
    if wants and (_MAKE.search(text) or re.search(r"\b(?:music|soundtrack|song|score)\s+for\b", text, re.I)):
        if re.search(r"\b(?:lyrics?|captions?|subtitles?)\b", text, re.I):
            return None
        return "music"
    return None


def capability_reply(app, topic):
    motion_ready = False
    try:
        motion_ready = bool(app.motion_engine_state()["ready"])
    except Exception:
        pass
    if topic == "motion":
        if not motion_ready:
            return ("Huashu Motion isn't installed yet. Install it in Settings → Models → Skills; then I can make "
                    "motion films for you: animated titles, short lists, numbers, and whiteboard or flat explainer graphics.")
        return ("Yes. With Huashu Motion I can make motion films: animated titles, short lists and numbers, and "
                "whiteboard or flat explainer graphics, with the words written for you or typed by you. Ask, for "
                "example, “Make an 8-second motion film about why we recycle”, and I'll show it for review before "
                "anything is made. A storyboard can use Huashu Motion for every scene too.")
    if topic in ("music", "audio"):
        return ("Yes. I can draft a soundtrack for your clips from what they show, then open it in Generate → Music "
                "for you to edit and generate. Ask, for example, “Create music for the clips”. I can also adjust the "
                "sound you already have: volume, fades and clearer dialogue.")
    if topic == "speech":
        return ("Yes. Generate → Speech speaks a script you write, in a voice cloned from a recording you have "
                "permission to use or in a new voice you describe. It needs VoxCPM2 or Qwen3-TTS from Settings → Models.")
    if topic == "avatar":
        return ("Yes. Generate → Avatar makes a portrait speak a voice track with matching lips. Add an image of you or an "
                "original character and a take from Speech. It needs LongCat Avatar from Settings → Models. Then ask me to "
                "make a lesson, and I'll place the avatar with the material it presents.")
    if topic == "effects":
        return ("Separate sound effects aren't something I can generate. New video takes can include matching sound, "
                "and I can draft background music for your clips.")
    if topic == "storyboard":
        return ("Yes. Describe the film, its length and how many scenes, and I'll plan a storyboard for you to review. "
                "Scenes can use the video model or Huashu Motion.")
    if topic == "captions":
        return ("Yes. I can add editable captions from the speech, from song lyrics or from text you give me, and "
                "style them. Ask, for example, “Add captions to the whole edit”.")
    if topic == "image":
        return "Yes. Use Generate → Image to make pictures, or ask me to plan a storyboard with image previews."
    return ("Yes. I can generate new video takes, plan storyboards, make motion films, draft music, and edit the "
            "picture, cuts, pacing and sound. Tell me what you'd like to make or change.")


def chat(app, project, message, body, items):
    """Answer capability questions and route music requests. None lets the other routes run."""
    topic = capability_question(message)
    if topic:
        # One tap turns the answer into the request, without guessing it was one.
        follow = {"motion": ("Make a motion film", "Make an 8-second motion film about this project."),
                  "music": ("Create music for the clips", "Create music for the clips."),
                  "audio": ("Create music for the clips", "Create music for the clips."),
                  "captions": ("Add captions", "Add captions to the whole edit."),
                  "avatar": ("Make a lesson", "Make a lesson with my presenter and captions."),
                  "storyboard": ("Plan a storyboard", "Plan a 20-second storyboard.")}.get(topic)
        return {"reply": capability_reply(app, topic), "mode": "guided",
                "suggestions": [{"label": follow[0], "message": follow[1]}] if follow else []}
    if body.get("workspace") == "storyboard":
        return None
    kind = music_request(message)
    if kind == "effects":
        return {"reply": capability_reply(app, "effects"), "mode": "guided",
                "suggestions": [{"label": "Create music instead", "message": "Create music for the clips."}]}
    if kind == "music":
        import generation_context
        return generation_context.music_suggestion(project, items)
    return None

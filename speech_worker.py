"""Runs one speech take inside a speech add-on's own Python, then exits.

    speech_worker.py download REPOSITORY REVISION FOLDER
    speech_worker.py generate REQUEST.json

Progress is one JSON object per line on stdout. Long scripts are spoken in
parts, because both models drift when a single pass is too long, and joined
with short pauses. A described voice is designed once: later parts are cloned
from the first, so the speaker stays the same person throughout.
"""
import json
from pathlib import Path
import re
import sys
import wave

PART_CHARACTERS = 280
SHORT_PART = 60
SENTENCE_PAUSE, PARAGRAPH_PAUSE = 0.18, 0.5


def report(phase, completed=0, total=0):
    print(json.dumps({"phase": phase, "completed": completed, "total": total}), flush=True)


def _pieces(paragraph, limit):
    """Sentences, with any that are too long cut at commas, then words, then anywhere."""
    for sentence in re.split(r"(?<=[。！？])|(?<=[.!?…])\s+", paragraph):
        sentence = (sentence or "").strip()
        while len(sentence) > limit:
            window = sentence[:limit]
            cut = max(window.rfind(mark) + 1 for mark in (",", ";", ":", "，", "、", "；"))
            if cut < limit // 3:
                cut = window.rfind(" ") + 1
            if cut < limit // 3:
                cut = limit
            yield sentence[:cut].strip()
            sentence = sentence[cut:].strip()
        if sentence:
            yield sentence


def split_script(script, limit=PART_CHARACTERS):
    """[(text, pause after it in seconds)] covering the whole script in order."""
    parts = []
    for paragraph in re.split(r"\n+", script):
        first = True
        for piece in _pieces(paragraph.strip(), limit):
            previous = parts[-1][0] if parts else ""
            joined = previous + " " + piece
            # A tiny part gives the models too little context, so it joins its neighbour.
            if parts and len(joined) <= limit and (not first or len(previous) < SHORT_PART):
                parts[-1] = (joined, SENTENCE_PAUSE)
            else:
                if parts and first:
                    parts[-1] = (previous, PARAGRAPH_PAUSE)
                parts.append((piece, SENTENCE_PAUSE))
            first = False
    return [(text, pause if index < len(parts) - 1 else 0.0) for index, (text, pause) in enumerate(parts)]


def instruction(*values):
    """Plain words for a model that wraps its direction in parentheses."""
    return ", ".join(re.sub(r"\s*[()（）]\s*", " ", value).strip(" ,.") for value in values if value and value.strip())


def write_wav(path, audio, rate):
    import numpy
    audio = numpy.nan_to_num(numpy.asarray(audio, dtype="float32").reshape(-1))
    peak = float(abs(audio).max()) if audio.size else 0.0
    if peak > 0.99:
        audio = audio * (0.99 / peak)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(int(rate))
        handle.writeframes((audio * 32767).astype("<i2").tobytes())


def collect(results):
    """Join every result of one model call into a single array."""
    import numpy
    pieces, rate = [], None
    for result in results:
        pieces.append(numpy.array(result.audio, dtype="float32").reshape(-1))
        rate = result.sample_rate
    if not pieces or not sum(piece.size for piece in pieces):
        raise RuntimeError("The speech model returned no audio.")
    return numpy.concatenate(pieces), rate


def vox_part(model, request, text, reference, transcript, description):
    """One VoxCPM2 call. The transcript gives the closest match, but the model
    ignores written direction when it has one, so a delivery takes its place."""
    direction = instruction(description, request.get("delivery"))
    options = {"inference_timesteps": request["steps"], "cfg_value": request["guidance"]}
    if direction:
        options["instruct"] = direction
    if reference:
        options["ref_audio"] = reference
        if transcript and not direction:
            options.update(prompt_audio=reference, prompt_text=transcript)
    # The upstream runtime's own guard against a take that never stops.
    ceiling = min(2000, len(model._tokenize(text)) * 6 + 10)
    return collect(model.generate(text=text, max_tokens=ceiling, **options))


def token_ceiling(text):
    """Qwen3-TTS speaks 12.5 tokens a second; allow slow delivery, not a runaway."""
    return int(12.5 * (len(text) * 0.35 + 8))


def generate(request, load, seed):
    """Speak the script. ``load`` and ``seed`` come from the MLX runtime."""
    import numpy
    parts = split_script(request["script"])
    if not parts:
        raise ValueError("Write the words to speak first.")
    total = len(parts)
    vox = request["model"] == "voxcpm2"
    reference, transcript = request.get("reference"), request.get("reference_text") or ""
    design = request.get("description") or ""
    temporary = Path(request["output"]).with_suffix(".voice.wav")
    audio, rate = [], None
    model = None
    try:
        report("loading voice model")
        model = load(request["weights"]["design" if design and not vox else "base"])
        for index, (text, pause) in enumerate(parts):
            report("speaking", index, total)
            seed(request["seed"] + index)
            if vox:
                piece, rate = vox_part(model, request, text, reference, transcript,
                                       design if index == 0 else "")
            elif design and index == 0:
                piece, rate = collect(model.generate_voice_design(
                    text=text, instruct=instruction(design, request.get("delivery")), language="auto",
                    max_tokens=token_ceiling(text)))
            else:
                piece, rate = collect(model.generate(
                    text=text, ref_audio=reference, ref_text=transcript or None, lang_code="auto",
                    max_tokens=token_ceiling(text), split_pattern=None))
            audio.append(piece)
            if pause:
                audio.append(numpy.zeros(int(rate * pause), dtype="float32"))
            if design and index == 0 and total > 1:
                write_wav(temporary, piece, rate)
                reference, transcript = str(temporary), text
                if not vox:
                    model = None  # free the design model before the cloning one loads
                    report("loading voice model", 1, total)
                    model = load(request["weights"]["base"])
        report("saving speech", total, total)
        write_wav(request["output"], numpy.concatenate(audio), rate)
    finally:
        temporary.unlink(missing_ok=True)


def main(arguments):
    if arguments[0] == "download":
        from huggingface_hub import snapshot_download
        repository, revision, folder = arguments[1:4]
        snapshot_download(repository, revision=revision, local_dir=folder, ignore_patterns=["*.md", "*.wav", ".gitattributes"])
        return
    import mlx.core as mx
    from mlx_audio.tts.utils import load
    generate(json.loads(Path(arguments[1]).read_text()), lambda path: load(Path(path)), mx.random.seed)


if __name__ == "__main__":
    main(sys.argv[1:])

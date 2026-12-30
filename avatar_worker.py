"""Makes one talking video inside the avatar add-on's own Python, then exits.

    avatar_worker.py download REPOSITORY REVISION FOLDER
    avatar_worker.py generate REQUEST.json

Progress is one JSON object per line on stdout.
"""
import json
from pathlib import Path
import re
import subprocess
import sys

FPS = 25


def report(phase, completed=0, total=0):
    print(json.dumps({"phase": phase, "completed": completed, "total": total}), flush=True)


class Progress:
    """Turns the runtime's log lines into steps across every segment."""
    def __init__(self):
        self.segment, self.segments = 1, 1

    def __call__(self, line):
        print(line, file=sys.stderr, flush=True)
        segment = re.search(r"segment (\d+)/(\d+)", line)
        step = re.search(r"step (\d+)/(\d+)", line)
        if segment:
            self.segment, self.segments = int(segment[1]), int(segment[2])
        elif step:
            done, steps = int(step[1]), int(step[2])
            report("denoising avatar", (self.segment - 1) * steps + done, self.segments * steps)


def write_video(frames, audio, output, seconds):
    height, width = frames.shape[1:3]
    process = subprocess.Popen(
        ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}", "-r", str(FPS),
         "-i", "-", "-i", audio, "-map", "0:v", "-map", "1:a", "-t", f"{seconds:.3f}", "-c:v", "libx264", "-crf", "15",
         "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", output], stdin=subprocess.PIPE)
    process.communicate(frames.tobytes())
    if process.returncode:
        raise RuntimeError("FFmpeg could not write the avatar video.")


def generate(request):
    from longcat_video_avatar.generation import AvatarGenerator, ModelPaths, Settings
    report("loading avatar model")
    generator = AvatarGenerator(ModelPaths.from_variant(Path(request["weights"])), vae_tile=request["vae_tile"])
    settings = Settings(size=(request["height"], request["width"]), seed=request["seed"])
    frames, info = generator.generate(request["audio"], request["prompt"], settings, image=request["image"],
                                      duration=request["seconds"], log=Progress())
    print(json.dumps(info, default=str), file=sys.stderr)
    report("saving avatar", 1, 1)
    write_video(frames, request["audio"], request["output"], len(frames) / FPS)


def main(arguments):
    if arguments[0] == "download":
        from huggingface_hub import snapshot_download
        repository, revision, folder = arguments[1:4]
        snapshot_download(repository, revision=revision, local_dir=folder, ignore_patterns=["*.md", ".gitattributes"])
        return
    generate(json.loads(Path(arguments[1]).read_text()))


if __name__ == "__main__":
    main(sys.argv[1:])

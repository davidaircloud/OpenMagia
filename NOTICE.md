# Notices & Third-Party Licenses

OpenMagia — a local, single-view visual editor for AI video.
Copyright © 2026 David Vera (@davidaircloud)

OpenMagia itself is licensed under AGPL-3.0-only. The notices below describe
separately licensed third-party components and model dependencies.

This repository contains only OpenMagia's own code. The heavy components it
orchestrates (an inference engine, model checkpoints, a prompt-formatting
runtime) are cloned or downloaded at install time by `install.sh` and are
*not* distributed with this repository. They are credited below because
OpenMagia would not exist without them.

## Components

### h3.c — native MiniMax-H3 inference for Apple Silicon
- Upstream: <https://github.com/antirez/h3.c>
- License: MIT License — Copyright (c) 2026 Salvatore Sanfilippo
- Role: the generation engine. Prompt-to-video/audio, first/last-frame
  conditioning, and ordered reference (Ref2VA) inference on Metal.

### FastVideo — optional distilled video backend
- Upstream: <https://github.com/hao-ai-lab/FastVideo>
- Code license: Apache License 2.0 — Hao AI Lab and contributors.
- Role: optional native Apple Silicon MLX inference. Uses FastH3 Trim for
  text-to-video and FastH3 Omni for image-reference video, with a separate
  managed runtime and checkpoints under `addons/fastvideo/`.
- FastH3 weights retain the MiniMax H3 Community License; LightVAE is
  Apache-2.0. Model weights and upstream source are downloaded separately,
  not distributed in this repository. See `docs/FASTVIDEO_INTEGRATION.md`.

### llama.cpp — local prompt-formatting runtime
- Upstream: <https://github.com/ggml-org/llama.cpp>
- License: MIT License — Copyright (c) 2023–2026 The ggml authors
- Role: cloned and built by `install.sh` into `addons/llama.cpp/`; runs the
  optional local prose-expansion model.

### Qwen2.5-7B-Instruct (GGUF quantization)
- Upstream: <https://huggingface.co/Qwen/Qwen2.5-7B-Instruct-GGUF>
- License: Apache License 2.0 — Copyright the Qwen team (Alibaba Cloud)
- Role: optional ~4.7 GB local model that interprets and expands the user's prose before
  deterministic H3 formatting wraps it.

### ACE Music V1 Flash
- Upstream: <https://github.com/ACE-Music/ACE-Music-V1-Flash>
- License: code Apache License 2.0; model weights under the ACE Music v1 Flash
  Community License Agreement.
- Role: optional local song generation and song editing. The optional audio encoder,
  tokenizer and Hissyfilter use the same license, and their authors offer them for
  research, learning and personal use only. All are downloaded separately.

### YuE 2 song generation
- Upstream: <https://github.com/multimodal-art-projection/YuE>
- Models: `m-a-p/YuE2-3B` (7.3 GB) and `m-a-p/YuE2-Vae` (0.53 GB)
- License: runtime code Apache License 2.0; model weights CC BY-NC 4.0 — Copyright Multimodal Art Projection (m-a-p)
- Role: optional music backend. OpenMagia drives the upstream `yue2` CLI through
  its own worker (`yue_worker.py`) and compiles requests with `yue_prompts.py`;
  the upstream source is used unmodified as an installed package.
- Note: OpenMagia runs the documented `--backend torch-eager` path. The CUDA-only
  accelerations (`vllm`, flash/quantized kernels) are not used on Apple Silicon.

### VoxCPM2 and Qwen3-TTS speech
- Upstream: <https://github.com/OpenBMB/VoxCPM> and <https://github.com/QwenLM/Qwen3-TTS>
- Models: `mlx-community/VoxCPM2-8bit`, `mlx-community/Qwen3-TTS-12Hz-1.7B-Base-8bit` and
  `mlx-community/Qwen3-TTS-12Hz-1.7B-VoiceDesign-8bit`, downloaded at install time
- License: Apache License 2.0
- Runtime: [mlx-audio](https://github.com/Blaizzy/mlx-audio), MIT License
- Role: optional speech backends for voice cloning and designed voices, run by
  `speech_worker.py` inside each add-on's own Python environment.

### LongCat-Video-Avatar 1.6
- Upstream: <https://github.com/meituan-longcat/LongCat-Video>
- Weights: `fedeinfe/LongCat-Video-Avatar-1.6-MLX-bf16`, downloaded at install time
- Runtime: [longcat-avatar-mlx](https://github.com/fedeinfe/longcat-avatar-mlx), a fork of
  [xocialize/longcat-avatar-mlx](https://github.com/xocialize/longcat-avatar-mlx), © 2026 xocialize / MVS Collective
- License: MIT for the code and the weights
- Role: optional lip-synced avatar backend, run by `avatar_worker.py` in its own Python environment.

### MiniMax-H3 checkpoints
- Source: <https://huggingface.co/MiniMaxAI/MiniMax-H3>
- Copyright © MiniMax AI. The checkpoints are downloaded at install time and
  are governed by the license published on the model card (minimax-h3-community
  license). Review the exact terms there before any commercial use of
  generated output.
- Role: prompt-to-video (FL2VA) and ordered-reference (Ref2VA) checkpoints.

### H3 Character Sheet Generator (design inspiration)
- Source: <https://huggingface.co/PoopMan333/H3_Character_Sheet_Generator>
- Credit: PoopMan333, whose ComfyUI workflow established the technique behind
  OpenMagia's "Compose character" feature — a single frozen-subject orbit
  generation sliced into consistent multi-view references — as well as the
  keep/ignore note discipline for rough references. OpenMagia implements the
  idea natively (no ComfyUI) with its own prompt assembly; no code is
  incorporated from the upstream workflow. The upstream workflow is made
  available under the minimax-h3-community license linked from its page.
- Role: design inspiration for `format_sheet_prompt()` in `h3_prompts.py`.

### Huashu Motion — optional engine skill for motion films
- Upstream: <https://github.com/alchaincyf/huashu-motion> (npm package
  `huashu-motion`, pinned to 0.6.1)
- License: MIT License — Copyright (c) 2026 Huashu
- Role: downloaded only when the user installs it from Settings → Models →
  Skills, into `addons/huashu-motion/`, together with a private Node.js 22
  runtime (MIT, nodejs.org) and a static ffprobe (FFmpeg, LGPL/GPL, from
  the `@ffprobe-installer` npm packages) when the computer has none. Nothing from it is
  committed to or shipped with this repository. Its studio app is not
  installed. Uninstall deletes that one folder.
- Preview clips: `assets/skill-previews/huashu-motion*` are re-encoded
  excerpts of two films from Huashu Motion's README (`docs/media/hero.gif`
  and `docs/media/sixteen-cuts.gif`), MIT — Copyright (c) 2026 Huashu.
- Downloaded components that OpenMagia does not ship, each under its own
  license (see the package's `THIRD_PARTY.md`):
  - GSAP 3.14.2 — Webflow, GSAP Standard "no charge" License (not open
    source). Used inside motion films only. OpenMagia edits films through
    text, values and AI requests, not a visual keyframe editor.
  - three.js r186 — MIT, used by 3D motion templates.
  - 27 motion fonts — SIL Open Font License 1.1.
  - Huashu Motion music library — AI-generated by Huashu, public-domain-style
    dedication, no warranty.
  - The "Bean Huashu" cartoon character — © Huashu, not MIT, demonstration
    use only. OpenMagia hides the template that uses it.

### FFmpeg / FFprobe
- Upstream: <https://ffmpeg.org>
- Invoked as an external binary (probing, thumbnails, timeline export). Not
  bundled with this repository; governed by its own LGPL/GPL terms depending
  on the build installed on your machine.

## Full license texts

### MIT License (h3.c, llama.cpp)

> Permission is hereby granted, free of charge, to any person obtaining a copy
> of this software and associated documentation files (the "Software"), to deal
> in the Software without restriction, including without limitation the rights
> to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
> copies of the Software, and to permit persons to whom the Software is
> furnished to do so, subject to the following conditions:
>
> The above copyright notice and this permission notice shall be included in all
> copies or substantial portions of the Software.
>
> THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
> IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
> FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
> AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
> LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
> OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
> SOFTWARE.

### Apache License 2.0 (Qwen2.5-7B-Instruct)

The full text is published at <https://www.apache.org/licenses/LICENSE-2.0>
and in the model repository linked above.

## Trademarks & affiliation

OpenMagia is an independent open-source project. It is not affiliated with,
endorsed by, or sponsored by MiniMax, Alibaba Cloud, Apple, or GitHub. All
product names, logos, and brands are property of their respective owners.

## Demo assets

The preview clips in `assets/skill-previews/` were generated with OpenMagia
driving MiniMax-H3. They are included for demonstration and are provided
under AGPL-3.0-only with the rest of the OpenMagia repository.

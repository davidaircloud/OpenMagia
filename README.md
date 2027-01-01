<div align="center">
  <img src="logo.svg" width="88" alt="OpenMagia logo">

  # OpenMagia

  **A free, open-source multimodal storyboard and local AI video studio. Draft the story, build the cast, review the scenes, then render and edit on your own computer.**

  [![Release](https://img.shields.io/badge/release-first%20public%20pass-8B5CF6?style=for-the-badge)](#project-status)
  [![Platform](https://img.shields.io/badge/generation-Apple%20Silicon-111111?style=for-the-badge&logo=apple)](#requirements)
  [![Engine](https://img.shields.io/badge/engine-h3.c%20%C2%B7%20Metal-F97316?style=for-the-badge)](https://github.com/antirez/h3.c)
  [![License](https://img.shields.io/badge/license-AGPL--3.0-2563EB?style=for-the-badge)](LICENSE)

  [![GitHub stars](https://img.shields.io/github/stars/davidaircloud/OpenMagia?style=social)](https://github.com/davidaircloud/OpenMagia/stargazers)
  [![Issues](https://img.shields.io/github/issues/davidaircloud/OpenMagia?label=issues)](https://github.com/davidaircloud/OpenMagia/issues)

  [Website](https://openmagia.com) · [Why OpenMagia](#why-openmagia) · [What it can do](#one-studio-four-creative-systems) · [Install](#install) · [Contribute](#contributing)
</div>

---

OpenMagia brings generation, storyboarding, character continuity, and real timeline editing into one calm workspace. It runs in your browser, but the creative engine, projects, media, and exports stay on your computer.

Built on [h3.c](https://github.com/antirez/h3.c), OpenMagia runs MiniMax H3 natively on Apple Silicon. There are no accounts, no cloud upload requirement, and no maze of disconnected AI tools.

> **Free and open source.** No subscriptions, pricing tiers or paid feature unlocks. OpenMagia is AGPL-3.0; model weights have separate licenses and hardware requirements.

> **Local by default.** Your footage, references, generations, prompts, timelines, and exports live in a folder you control.

## See OpenMagia

### Plan the story

![Multimodal storyboard with editable scene drafts and visual previews](docs/screenshots/storyboard.webp)

### Build a recurring cast

![Approved character references and scene assignments for Alberto and Elena](docs/screenshots/storyboard-cast.webp)

### Finish the edit

![Editable on-screen text, the video Inspector and filmstrip timeline](docs/screenshots/editor-text.webp)

<details>
<summary>See Animate and Magia</summary>

![Unified Animate panel with editable keyframes](docs/screenshots/editor-animate.webp)

![Magia presenting a reviewable caption styling proposal](docs/screenshots/magia-chat.webp)

</details>

Screenshots show the current application with existing generated footage and prepared demonstration copy. [Screenshot notes](docs/screenshots/README.md).

## Storyboard, Cast and editing update

Develop a story in the Magia panel with recurring characters, scene drafts, image/video/audio references and visual previews. Generate and approve character references, choose scene assignments, review scene revisions, then send approved scenes to local video production. Generation and placement on the timeline remain separate review steps.

- **Attached text layers:** add and stack text directly in the video Inspector. Expand styling in place, choose installed fonts and edit text, background and glow colors. Linked text follows its clip’s transformations, animations and effects.
- **Unified Animate panel:** keyframes and transitions share an Add animation chooser, with independent enable/remove controls and centered circular delete buttons.
- **Direct canvas selection:** select picture or text in the preview as on the timeline; click the surrounding empty canvas to deselect. Connection lines identify attached timeline elements.
- **Magia edits:** one dedicated sheet lists applied changes and their reset controls. Production summaries explain missing references and use a clear purple confirmation action.
- **MCP tools:** `propose_captions` exposes text, background and glow styling; `propose_media_sequence` prepares ordered placement of existing library media. Inspect, review, apply and reset through the same editing services.

See the [latest workflow and validation notes](docs/RELEASE_2026_12_14.md).

## Why OpenMagia

AI video software is often either a model demo or an overloaded editor. OpenMagia is designed as a product: powerful underneath, quiet on the surface, and careful about the small interactions that determine whether creative work flows or fights back.

- One stage, one timeline, and one contextual inspector.
- Generation and editing share the same project and media library.
- Preview and FFmpeg export follow the same composition rules.
- AI assists decisions without taking control away from the editor.
- Useful defaults replace setup rituals and interface clutter.

## One studio, four creative systems

### ✦ Magia — a creative edit, not a random preset

Magia reads the timeline as a sequence and proposes an editable treatment across it. Ask for a mood or let it decide: it can coordinate transitions, motion, color, pacing, overlays, and audio fades, then explain the resulting edit clip by clip. Remix the proposal until the rhythm feels right, apply several effect families together, or remove only what Magia added without touching the underlying media.

### Character Creator — continuity starts before scene one

Turn rough identity references into a coherent multi-view character set. OpenMagia creates a frozen-subject orbit, extracts useful front, side, back, and face views, and lets you keep only the strongest frames. Add that character to Cast once, then allocate the right ordered references to every scene within H3's reference budget.

### Storyboard Maker — from one idea to a continuous film

Build up to 24 scenes with shared direction, cast, visual and audio references, duration, and output settings. Magia can expand a simple idea into a chronological storyboard; continuity checks catch conflicting characters, props, direction, and scene handoffs before generation. Each following scene can inherit the previous final frame so motion and composition continue instead of resetting.

### A real editor — because generation is only the first cut

Trim, split, freeze, layer, detach audio, and arrange clips on a multi-track timeline. Refine transforms, speed, opacity, color, transitions, blur, masks, and animation from a compact inspector. Preview the result, then export video timelines as MP4 or audio-only timelines as MP3.

<table>
  <tr>
    <td width="33%"><img src="assets/skill-previews/anime-cinematic.jpg" alt="Anime cinematic workflow"></td>
    <td width="33%"><img src="assets/skill-previews/brand-promo.jpg" alt="Brand promo workflow"></td>
    <td width="33%"><img src="assets/skill-previews/editorial-match-cut.jpg" alt="Editorial match-cut workflow"></td>
  </tr>
  <tr>
    <td align="center"><strong>Characters that carry across shots</strong></td>
    <td align="center"><strong>Production-ready prompt skills</strong></td>
    <td align="center"><strong>Editing with visual intent</strong></td>
  </tr>
</table>

## More than a prompt box

- **Generate video and stills** with MiniMax H3, first/last-frame conditioning, and ordered image, video, and audio references.
- **Refine safely** with guided controls for action, setting, camera, pacing, timing, text, sound, and music. OpenMagia owns the final H3 structure so vague prompts do not become malformed requests.
- **[Customer Journey Reels](skills/openmagia/journey-reels/SKILL.md)** pairs a text-free MiniMax H3 documentary with a separate Huashu choice-and-reveal edit. Use the prompt skill for H3 and the linked motion guide for Huashu.
- **Use production skills** for anime, product work, fashion, motion graphics, reels, explainers, first-person films, and more.
- **Manage assets once** across projects, including generated media, imported footage, character references, frozen frames, and audio.
- **Edit non-destructively** with clip-level transforms, color, masks, effects, transitions, overlays, and audio controls.
- **Export honestly** through FFmpeg using the same layout and transition intent shown by the preview.
- **Compose songs, not just clips** with YuE 2: a style description and your lyrics become a finished stereo song on the audio track. Its planned ABC score is saved beside the audio for inspection or an external score-editing workflow.
- **Perform live** with a persistent Loop toggle and clean program output for OBS window and browser-audio capture. [Setup guide](docs/LIVE_PERFORMANCE.md).
- **Extend locally** with permissioned plugins and reusable prompt skills.

## Editing automation

OpenMagia combines local AI video, image and music generation with a manual editor and guided editing automation. The product is human-crafted in design from the beginning, with a no-frills interface.

- Magia chat answers capability questions, inspects framing and neighboring shots, and proposes reversible color, animation, speed, transition, effect and audio edits.
- Three-way Shadows/Midtones/Highlights wheels, imported LUTs, HDR/Log input transforms, source-aware dissolves, filmstrip thumbnails, editable masks and speed ramps share the same preview/export pipeline.
- Word-timed subtitles, SRT/VTT export, optional burn-in, dialogue search and macOS Vision screen indexing.
- Generated media retain portable prompts, settings, seed and song lyrics. Preview them in the Inspector. Ask Magia to suggest a soundtrack from the video brief, or align saved song lyrics to measured audio words for reviewed captions. Unmatched lyrics are reported rather than assigned invented timestamps.
- Built-in MCP server: Settings → Magia & agents provides client configuration, setup instructions and a connection test. Use an on-device model or a compatible model endpoint. Agents can discover and operate the supported Inspector controls after confirmation.

See [the Inspector agent guide](docs/INSPECTOR_AGENTS.md) and [Magia chat](docs/MAGIA_CHAT.md). HDR/Log are normalized to Rec.709 output; camera Log requires a suitable imported input LUT. Music generation remains a separate action after reviewing the draft.

## Install

The latest editing build is on `main`; the Pinokio launcher installs the same branch. Existing projects remain local and are excluded from Git.

### Requirements

Native generation currently targets:

| | Requirement |
|---|---|
| Computer | Apple Silicon Mac |
| Memory | 64 GB unified memory minimum |
| Storage | About 278 GB for FL2VA + Ref2VA |
| Tools | Python 3.10+, `make`, and FFmpeg |

The editor launches on macOS, Linux, and Windows, but OpenMagia only advertises generation backends it can install and execute end to end. CUDA and lower-memory backends are welcome contributions; they will appear in Settings once they meet that bar.

### H3MLX video engine (optional)

Apple Silicon systems can install [H3MLX](https://github.com/robzombai/h3mlx) from **Settings → Models → Add-ons** or with `./install.sh --with-h3mlx`. OpenMagia builds it in the ignored `addons/h3mlx` directory, reuses the existing MiniMax H3 weights, applies its tested video-decoder compatibility fix automatically, and validates the repaired pipeline before completing installation. No manual source editing is required. H3MLX-specific generation presets, progress parsing, queue recovery, backend selection, updates, and complete removal are handled by OpenMagia.

### FastVideo video engine (optional)

Install FastVideo from **Settings → Models → Available**, then select **Use for video**. It uses FastH3 Trim for text and FastH3 Omni for image references in a separate MLX runtime. Apple Silicon, at least 36 GB memory, and approximately 170 GB disk space are required. Opening-frame anchors and clips under five seconds show a direct action to switch to H3. [Setup, safety review and benchmark method](docs/FASTVIDEO_INTEGRATION.md). [Measured five-second comparisons and sample videos](benchmarks/2026-10-26-fastvideo/README.md).

### Music generation (optional)

Songs come from [YuE 2](https://github.com/multimodal-art-projection/YuE) (m-a-p/YuE2-3B). Install it with `./install.sh --with-yue` or from **Settings → Music**.

| | Requirement |
|---|---|
| Computer | Apple Silicon Mac (Metal/MPS), Linux with NVIDIA, or any machine with enough RAM for CPU |
| Memory | 24 GB+ comfortable; measured on a 32 GB Apple Silicon Mac |
| Storage | 7.3 GB model + 0.53 GB VAE (CC BY-NC 4.0, no gated acceptance) |
| Measured | 43.5 s of finished audio in 140 s wall on MPS, `torch-eager` |

Upstream validates YuE 2 on Linux · NVIDIA · 24 GB. OpenMagia measured the Apple Silicon path itself rather than inheriting that claim; the numbers live in [the music design record](docs/YUE_MUSIC_INTEGRATION.md). A song has **no length, tempo, key, reference-audio, or negative-prompt control**, because the model exposes none — tempo and key belong in the style sentence, and YuE 2 decides how long the result is.

```bash
git clone https://github.com/davidaircloud/OpenMagia.git
cd OpenMagia
git clone https://github.com/antirez/h3.c
./install.sh
```

Then double-click **`OpenMagia.command`** on macOS, run **`./OpenMagia-Linux.sh`** on Linux, or open **`OpenMagia-Windows.cmd`** on Windows. The launcher verifies that the server matches the version on disk before opening the app.

Already have H3 or its checkpoints? Point `config.json` to them instead of downloading another copy. See the install options and model layout in [the release guide](docs/FIRST_RELEASE_PR.md).

## How it stays local

OpenMagia is a small Python server and a browser-based editing interface. The server coordinates native H3 generation, local song composition, local prompt refinement, media analysis, project storage, and FFmpeg export. The browser supplies the visual workspace. No hosted account or remote project database is required.

The music runtime is the one component you may move off the machine: `yue_worker.py` is the same protocol OpenMagia runs locally, so a shared GPU box can render songs while your project, timeline, and media stay local.

For continuity details, see [Continuity prompting](docs/CONTINUITY_PROMPTING.md). For reusable workflows, see [Prompt skills](docs/SKILLS.md). For extensions, see [Plugin development](docs/PLUGINS.md).

## Project status

This is OpenMagia's **first public pass**. The core creative workflow is working, but the project is young and its compatibility surface is intentionally honest. Expect active iteration, sharper performance, and more supported model backends over time.

## Contributing

Contributions are welcome—especially support for additional H3 runtimes, CUDA hardware, lower-memory systems, export reliability, accessibility, and focused creative workflows.

OpenMagia has a deliberate product language. Technical contributions are encouraged; interface and interaction changes also pass through maintainer design review so the experience remains coherent instead of accumulating software clutter.

Read [CONTRIBUTING.md](CONTRIBUTING.md), follow the [Code of Conduct](CODE_OF_CONDUCT.md), or start with an [issue](https://github.com/davidaircloud/OpenMagia/issues).

## Built with

[MiniMax H3](https://huggingface.co/MiniMaxAI/MiniMax-H3) · [YuE 2](https://github.com/multimodal-art-projection/YuE) by m-a-p · [h3.c](https://github.com/antirez/h3.c) by Salvatore Sanfilippo · [FastVideo](https://github.com/hao-ai-lab/FastVideo) by Hao AI Lab · [FFmpeg](https://ffmpeg.org/) · [llama.cpp](https://github.com/ggml-org/llama.cpp) · [Qwen2.5 7B Instruct](https://huggingface.co/Qwen/Qwen2.5-7B-Instruct-GGUF)

The Character Creator approach was inspired by [PoopMan333's H3 Character Sheet Generator](https://huggingface.co/PoopMan333/H3_Character_Sheet_Generator). OpenMagia is independent and is not affiliated with or endorsed by MiniMax or the projects above. Full attribution and component licenses are in [NOTICE.md](NOTICE.md).

## License

Copyright © 2026 David Vera. OpenMagia is released under the [GNU Affero General Public License v3.0 only](LICENSE). Modified network-accessible versions must make their corresponding source available under the same license. Third-party components retain their own licenses.

### MiniMax H3 Image (Apple Silicon)

Install **MiniMax H3 Images** under **Settings → Models → Available** after
reviewing the [model license](https://huggingface.co/MiniMaxAI/MiniMax-H3-Image/blob/main/LICENSE).
Allow roughly 52 GB of disk space. The module uses the [H3 Image MLX runtime](https://github.com/Anionex/h3-image-mlx)
and its documented INT8 model pack in `addons/h3-image`.

Choose **Use for images** after installation, or switch models in **Generate →
Image**. The selection is saved independently of the video engine. H3 Image
supports fixed six-step text generation and image editing with up to nine
ordered still-image references in OpenMagia. Refer to them as `<Picture 1>`,
`<Picture 2>`, and so on. Choose an aspect ratio, seed and output preset
from 512 px preview through 4096 px on the longest edge.

See the [local image model comparison](https://openmagia.com/image-comparison.html)
for native-resolution samples, matched prompts and seeds, and render times.

### ACE Music V1 Flash

On Apple Silicon, install ACE Music V1 Flash in Settings → Models → Available,
then choose Use in the Music group. Generate instrumental music or songs with
lyrics, a seed and a target duration of up to 600 seconds. Tempo, key, time signature
and a supplied ABC score are optional. YuE adapters are disabled for this backend.

Select a finished song and open Edit song in the inspector to replace, insert or
remove a section, extend the ending, rewrite from a point or render the audio again.
Each edit makes a new version in Media; the original and the timeline stay as they are.
The optional ACE Music audio encoder (Settings → Models → Add-ons, about 450 MB) lets
you edit imported songs and adds the Hissyfilter. Agents get the same options through
the `propose_generation` and `propose_song_edit` MCP tools.

OpenMagia pins ACE Music release v0.4.1;
an older install keeps working and Check for updates in Settings → Models upgrades it
(the new release downloads its own model files). Weights live in addons/ace-music; the
upstream installer manages its Python runtime in the user application support folder.
Code is Apache-2.0 and weights use the [ACE Music community license](https://huggingface.co/ACE-Music/ACE-Music-V1-Flash/blob/main/LICENSE).

### VoxCPM2 and Qwen3-TTS speech

On Apple Silicon with macOS 15 or later, install either speech model, or both, in
Settings → Models → Available. In Generate, choose **Speech**, write the script, then
clone a voice from a recording in Media or describe a new voice in words. Only clone
your own voice or one you have permission to use.

VoxCPM2 also follows a written delivery such as "whispering, out of breath". Qwen3-TTS
follows the tone of the recording instead. One model is active at a time: choose **Use**
in the Speech group, or open a generated take's properties and choose **Run same with**
the other model. That switches the active model and fills Generate with the same script,
voice and seed; nothing runs until you generate.

Allow roughly 5 GB of disk space for VoxCPM2 and 8 GB for Qwen3-TTS. Both run through
[mlx-audio](https://github.com/Blaizzy/mlx-audio), stay in their own folder under `addons/`,
and are Apache-2.0.

### LongCat Avatar

On Apple Silicon with macOS 15 or later and at least 64 GB of memory, install LongCat
Avatar in Settings → Models → Available. In Generate, choose **Avatar**, add a portrait
and a take from Speech or any recording up to 2 minutes, and generate. The portrait says
that audio word for word. Use a realistic portrait with a large, clearly visible mouth:
in our tests a cartoon face missed many lip closures. If the speech is already on the timeline,
the avatar is placed over it, muted, so the voice plays once.

Then ask Magia: "Make a lesson where my presenter explains the paper boat clip, with a
title that says “How AI makes video” and captions." The presenter opens large,
moves to a corner while the material plays, then returns. This layout doesn't need a
language model, and agents can use it through `propose_lesson_layout`.

For a whole video from an idea, ask Magia: "Make a 30-second vertical explainer with a
presenter about why ships float." Magia writes the script and a storyboard where the
presenter talks in front of moving pictures of the subject, then prepares each step for
your approval: voice, presenter, pictures, talking presenter and the finished edit with
captions. The same workflow is a shareable skill, [Avatar Explainer](skills/openmagia/avatar-explainer/SKILL.md),
and agents use it through `propose_explainer`.

Each 3 seconds of speech is one part and can take several minutes at Standard 480p. Use
only your own likeness, an original character, or someone who gave you permission. The
download is about 52 GB. Code and weights use the MIT license.

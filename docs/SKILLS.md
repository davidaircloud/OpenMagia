# Prompt skills

OpenMagia prompt skills are reusable production workflows. They are not model
checkpoints, persistent project styles, or installable packages.

## One source of truth

Bundled skills live in `skills/openmagia/`:

- `catalog.json` is the machine-readable catalog used by the UI and server.
- `<skill-id>/SKILL.md` is the complete human-facing workflow and reference.
- `references/h3-production-contract.md` documents the shared MiniMax H3 rules.
- `references/music-production-contract.md` documents the shared YuE 2 rules
  for the three music skills.

The server refuses to publish a catalog entry when its matching `SKILL.md`,
concise instruction, or machine contract is missing. The browser fetches this
catalog from `/api/skills`; there is no second hard-coded JavaScript catalog.

## How a skill and Refine work together

The selected skill owns the production method. Refine improves the user's
scene idea *inside* that method:

1. The server compiles the selected skill's instruction, invariants, required
   elements, and forbidden elements into a concise skill contract.
2. The local refinement model receives that contract as immutable direction.
   It may add useful scene detail, staging, camera, lighting, timing, and sound,
   but it may not summarize, replace, weaken, or contradict the contract.
3. If a prompt already uses complete H3 fields, the AI does not rewrite it.
   OpenMagia validates its authored timing and inserts the skill contract
   deterministically into the detailed description.
4. Immediately before generation, the server compiles the selected skill
   again. This execution-time check prevents stale UI state, saved drafts, or
   structured prompts from bypassing the skill.

The full `SKILL.md` is shown in the skill detail sheet for people to read. It is
never pasted wholesale into the small local model's context.

## Music skills

Three skills compose songs instead of shots. They are marked `"type": "music"` in
the catalog, so the Skill Center's ♫ filter, the Generate → Music skill row, and
`/api/scenes` validation all agree about which workflows may touch a song.

These workflows are authored for OpenMagia and grounded in the public YuE 2
request surface; they are not OpenAI skills. Each catalog entry carries its
source label, upstream URL, and a plain-language “use this when” description.
The composer shows that provenance and lets the artist add a short per-song
customization. That customization is appended to the immutable bundled
contract, so it can focus the workflow without deleting its safeguards.

| Skill | What it produces |
|---|---|
| `song-director` | A brief becomes a singable lyric with section tags, plus the style sentence that carries genre, instruments, vocal character, language and tempo. |
| `score-underscore` | An instrumental cue for a picture beat, written with an ABC motif when the length or mode has to be controlled. |
| `album-identity` | A track that keeps a shared record identity: recurring key, instrumentation and phrasing described in the style sentence. |

Music skills write words, never audio. YuE 2 accepts a style description, lyrics, a
planning mode, an optional ABC score and a seed — and nothing else. So these skills
put tempo, key and meter into prose (the model has no BPM or key argument), keep
`[Verse]`-style section tags intact, and never invent a duration. A shot-writing
skill cannot be attached to a music scene; the server refuses rather than letting a
story formula rewrite a lyric into scene directions. See
`references/music-production-contract.md` for the full contract.

## Workflow skill: Avatar Explainer

`avatar-explainer` is marked `"type": "workflow"`. It plans a whole video instead
of shaping one prompt, so it is never attached to a scene prompt or a song. "Use
Skill" opens Magia in Storyboard with a request to complete.

- `explainer.py` checks the plan and stores it as a normal storyboard. Each scene
  also keeps what the presenter says (`say`) and its `layout`; `productionBoard.lesson`
  holds the title, presenter and voice.
- The next step (voice, portrait, scene videos, talking presenter, edit) is read from
  the project each time and prepared as an ordinary reviewed proposal. Changed words
  need a new voice; a changed picture needs only that picture.
- `lesson_layout.py` cuts the edit. Sections start where their first words are heard.
- Agents use `list_skills`, `read_skill`, `propose_explainer` and
  `propose_next_explainer_step`.

`SKILL.md` is self-contained, so the folder can be shared with any agent that reads
skills: copy `skills/openmagia/avatar-explainer/` into its skills folder.

## Other reusable guidance

- **Custom prompt skills** are user-created workflows stored locally. Their
  concise instruction travels with the scene and is applied by the same prompt
  formatter.
- **Project styles** are continuity profiles attached to a project. They define
  stable visual facts. A project style and a prompt skill can be active at the
  same time: the style owns continuity; the skill owns how the new scene is
  directed.

## Engine skills

An engine skill is different from a prompt skill: it adds a new way to make
media instead of shaping an H3 prompt. The first one is
[Huashu Motion](https://github.com/alchaincyf/huashu-motion) (MIT), which
writes motion films as HTML + GSAP code and draws them frame by frame in the
user's own Chrome.

- It is optional. Nothing from it is in this repository. Settings → Models →
  Skills downloads the pinned npm package (checksum verified) into
  `addons/huashu-motion/`, plus a private Node.js 22 when the computer has none.
- `huashu_motion.py` owns install, state and uninstall. The install receipt
  lists exactly one folder, and Uninstall deletes only that folder.
- `om` runs with `OM_HOME`, `OM_MUSIC`, `OM_SAMPLES` and `HOME` pointed inside
  the add-on folder, so its caches are removed with it.
- Engine skills come from `/api/skills` as `engines` with `"kind": "engine"`;
  they are never mixed into the prompt-skill catalog.
- GSAP's free license forbids no-code visual animation builders, so films are
  edited through text, values and AI requests, never a keyframe editor.
- Once installed it appears in Generate as the "Motion film" type (and in
  Video → Models). Choosing it hides the H3-only controls (prompt skills,
  Refine, cast, references, H3 output and audio settings) and shows a
  template, a length and the template's words, grouped as the film shows them
  (Opening, Page 1, Point 2…), each with an everyday name and an example in its
  tooltip (`huashu_motion.FIELD_GUIDE`). Optional pages or points can be
  removed and added back, up to what the template draws (three pages in
  Kinetic type, three points on the Whiteboard); a removed one is left empty
  and never written. Words left empty are written from the prompt by the local
  text model, or split from the prompt when no model is free. "Write from
  prompt" (`POST /api/motion/words`) writes them into the fields first, with
  Undo, so they can be read and changed. The film runs `om new`, `om set`
  and `om render` in `projects/<slug>/motion/<scene>/` on its own worker, not
  the H3 queue, then lands in Media and at the end of the Video track.
- Agents use the MCP tools `list_motion_templates` and `propose_motion_film`;
  in the Magia side sheet, asking for a "motion film" prepares the same
  reviewable proposal (`motion_tools.py`).
- Only templates that need nothing but words are offered for now. Templates
  that want your screenshots or a talking-head video wait for the director
  phase; `storytime` stays hidden because its character is not MIT.

## Adding a bundled skill

1. Create `skills/openmagia/<skill-id>/SKILL.md`.
2. Add exactly one matching entry to `skills/openmagia/catalog.json`.
3. Keep `instruction` short and operational.
4. Put non-negotiable rules in `contract.invariants`, necessary output in
   `contract.required`, and explicit failure cases in `contract.forbidden`.
5. Add or update catalog tests. Do not add a JavaScript catalog entry.

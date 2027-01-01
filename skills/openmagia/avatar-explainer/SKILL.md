---
name: Avatar Explainer
description: Plans and makes educational videos where a talking presenter stands in front of moving pictures of the subject, with captions. Use for explainers, lessons, tutorials and trendy teaching clips in wide or vertical format.
---

# Avatar Explainer

Make a short video that teaches one thing. A presenter talks to the viewer while moving pictures of the subject play behind them. Every few seconds the layout changes, one voice runs from start to end, and captions show what is said.

This skill works inside OpenMagia, through its MCP server, or as a plan for any editor that can place a talking presenter over other video. Everything OpenMagia makes for it runs on the user's own computer.

## Before you start

Agree on these, and choose a sensible default instead of asking about everything:

- **The one idea.** What should the viewer understand or do at the end?
- **Format.** Vertical 9:16 for phones and feeds, 16:9 for YouTube and courses, 1:1 for posts.
- **Length.** 30 to 60 seconds works best. A presenter can talk for up to 2 minutes.
- **The presenter and the voice.** An invented person and a designed voice are the default. A real face or a recorded voice needs that person's permission. Ask, and do not assume it. Never imitate a public figure or a character someone else owns.

In OpenMagia the speech, image, avatar and video models must be installed. They are optional: Settings, Models.

## Write the script first

Write for the ear. About 2.5 words fit in one second, so 30 seconds is about 75 words.

1. **Hook.** The first sentence is a surprising fact, a question, or a claim the viewer wants explained. No greeting and no "in this video".
2. **One idea per scene.** One or two sentences, 8 to 28 words, at most 37. Short, concrete words. Say a number the way people say it.
3. **Takeaway.** The last scene gives the viewer something to remember, try or notice.

Check facts before writing them down. If you are not sure, leave the claim out.

## Storyboard every scene

Each scene has three parts:

- **say**: the exact spoken words.
- **show**: one filmable moving picture of what is being said. Name the subject, the place, the action and the camera move. Leave out people talking, written words, logos and diagrams; video models draw them badly. To show a real screen, product or chart, use the user's own video or image instead.
- **layout**: how the presenter and the picture share the screen.

| Layout | What the viewer sees | Use it for |
|---|---|---|
| `together` | Presenter large in a rounded card, the picture sharp and full behind them | The hook and the key ideas |
| `corner` | Picture full, presenter in a small circle | Pictures worth looking at, steps, demonstrations |
| `full` | Picture only, the voice continues | One or two striking moments |
| `presenter` | Presenter only | The closing line |

Start with `together`, so the viewer meets the person and the subject at once. Change the layout when the idea changes, never three scenes in a row with the same one. Use one visual style for all pictures.

### Example, 9:16, about 25 seconds

| say | show | layout |
|---|---|---|
| Why does a heavy steel ship float, while a tiny coin sinks? | A huge cargo ship glides past a harbour wall at golden hour, slow tracking shot | together |
| A ship is mostly air. So it pushes away far more water than a solid block of steel. | Looking down into a hollow ship hull as water parts around it, slow rise | corner |
| That water pushes back. When the push equals the weight, you float. | Underwater, a hull pressing down into clear blue water, light rays, slow drift | full |
| Crush the ship into a ball and it sinks like the coin. | A crumpled ball of foil drops into a glass tank and sinks, close up | together |
| So it isn't the weight, it's the shape. Try it with foil tonight. | | presenter |

## Make it in OpenMagia

**In the app.** Open Magia and write "Make a 30-second vertical explainer with a presenter about why ships float". Review the plan, change any line in Storyboard, then press Next step until the edit is done. To use your own words, write "Make an explainer with a presenter, script:" and paste them.

**Through MCP.**

1. `inspect_project` for the project and its revision.
2. `propose_explainer` with the title, format, look, presenter, voice and scenes. Show the plan, then `apply_inspector_edit` once the user agrees.
3. `propose_next_explainer_step`. Show the proposal, apply it after the user agrees, and call it again. It goes through the voice, the presenter's picture, the scene videos, the talking presenter and the edit. It says when something is still being made; wait, do not start it twice.
4. When it returns `done`, let the user watch it before you export.

To arrange a presenter and pictures that already exist, call `propose_lesson_layout` with `sections`.

**In another editor.** Record or generate the whole voice in one take. Make the talking presenter from that exact file. Place the voice once, keep the presenter's own sound off, and change pictures where each sentence starts.

## Choices that decide the quality

- **Voice before face.** The lips follow the audio, so finish and approve the voice first. A changed word needs a new voice and a new talking video.
- **The portrait.** One realistic person, straight on, from the chest up with a little room above the head. Whole mouth visible, lips closed, even light. Drawn faces, beards over the lips and side views follow the voice less well.
- **One performance.** Cut the presenter into pieces only on the timeline. Never shift or change the speed of a piece, or the lips leave the voice.
- **Pictures fit the sentence.** Each one is as long as its sentence. A short clip is slowed a little, at most to 60%.
- **Captions stay off the face.** They sit beside or above the presenter's card and never cover the mouth.
- **Time.** The talking presenter is the slow step, about 2 minutes of work for each second of speech on a recent Apple Silicon Mac. Say so before starting.

## Check before handing over

Watch it once with sound and once without.

- The first 3 seconds show both the presenter and the subject, and raise a question.
- One voice, heard once, with no repeats or jumps.
- Lips close on m, b and p. If not, try another portrait first.
- Every picture shows what is being said at that moment, and none repeats the one before.
- Captions match the words, break at natural places and can be read on a phone.
- No black frames between scenes, no invented writing or logos in the pictures.

Say plainly what you checked by watching and what you did not.

# Intent: A part that starts mid-scene gets an invented setting

- **Author:** Rafi Ramadhan
- **Issue:** #970
- **Type:** bug
- **Status:** draft
- **Date:** 2026-10-22

## Problem

User report: "Setting not in the source: the scene in front of Suwan's house became a gallery."

Reproduced on sandbox project `noK2wo54HnGMAfqTWnXA` (2 parts, `story_adaptation@v18`, 2026-10-16).
Part 2 job `2218d8e5-5ac0-4be0-a6fc-3c4d957d4d19`, scene 2 ('조심히 가'), clip 1:
`backgroundContext: "조용한 갤러리 혹은 전시회 공간."`

- Part 1 sets the place 18 lines before its end: Suwan walks out to `L_SUWAN_YARD`
  (수완의 집 마당). Part 1 ends inside that scene, on "내가 그린 거거든".
- Part 2 continues the same yard scene (the painting, "다시 봐서 반가웠어", "조심히 가") with no
  place named. The first location in Part 2 is line 15 ("returned to `L_TAESEOB_HOUSE`").
- With a painting, a farewell and no location, the model wrote "gallery". The word appears nowhere
  in the novel. No RAG examples were used, and global context gave only `modern_romance` /
  `monochrome`.
- StorySplitter cuts at cliffhanger sentences by design (`mithril-backend/app/core/story_splitter.py:1`),
  so a part starting mid-scene is normal, not rare.

Related wrong-setting error in the same Part 2: Taeseob's own kitchen (original line 150, "주방",
inside 태섭의 집) is tagged `L_SUWAN_KITCHEN` (수완의 집 주방). The glossary has three locations
(`L_SUWAN_KITCHEN`, `L_SUWAN_YARD`, `L_TAESEOB_HOUSE`) and none for Taeseob's kitchen, so the
tagger reused Suwan's. Downstream, that scene would be drawn in Suwan's house.

Observed: a scene's setting is invented, or named as the wrong place.
Expected: every scene's setting is one the source states or carries over from earlier text.

## Proposed outcome

- A part that starts mid-scene keeps the setting the previous part established. On the repro
  project, Part 2 scene 2 is set in Suwan's yard.
- A scene's setting (`backgroundContext`, `location`, clip environment) names a place the source
  gives for that scene. When the source gives none, the output says so instead of inventing one.
- A place in the text is tagged with that place's location ID, not another character's
  (repro: Taeseob's kitchen is not `L_SUWAN_KITCHEN`).
- An invented setting is flagged where a PD can see it, before the storyboard.

## Affected users and systems

- Users: PD, client
- Pipelines and project types: text-to-video: `text-to-video`, `text-to-video-nsfw`,
  `webnovel-trailer`, `webnovel-trailer-nsfw`
- Stages: `story-splitter` (where parts are cut), `story-adaptation` (setting fields),
  `id-converter` (location glossary and tags); `storyboard` and background sheets read the result.
- Backend: `story_adaptation`, `story_splitter`, `id_converter_glossary`, `id_converter_batch`
  job types
- Data: story splits `parts[]`, story adaptation part docs, IdConverter glossary. Existing
  projects must still load.
- Prompts: `story_adaptation` (v19) and possibly the IdConverter glossary/tag prompts; lockfile
  applies.

## Constraints

- New behavior behind a gate, default OFF.
- New projects only.
- Do not move cliffhanger split points: they are chosen on purpose.
- Story Adaptation latency is tracked (110s mean after the 2026-10-08 work); added calls need a
  reason.
- Sandbox first; client data lives there.

## Out of scope

- The Part 1 hook report from the same project: caused by label lines the PD uploaded by mistake
  (PD, 2026-10-22), not a pipeline bug.
- Background sheet generation and matching.
- Settings the source does describe but the model renders loosely (e.g. "a small yard" vs.
  "a garden").

## Measurement

No baseline. First step, read-only on sandbox: for recent adaptations, the share of scenes whose
`backgroundContext` names a place that matches no location in the part's text or glossary, split
by whether the part starts mid-scene. For tagging: the share of location tags that put a scene in
another character's place, from a hand-checked sample. Then rerun the repro project.

## Open questions

- Is "the source names no place" acceptable output, or must the model always pick one (and if
  so, from what)? (Product owner / PD)
- Should the glossary get a location for every place a scene happens (Taeseob's kitchen), or is
  a broader location (`L_TAESEOB_HOUSE`) the right tag? (PD)
- How often do PDs fix settings by hand in stage 35 today? Adaptation pair capture (#733) may
  already hold that count. (Originator)

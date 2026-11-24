# Intent: Single Chapter upload takes only one file

- **Author:** Rafi Ramadhan
- **Issue:** #1035
- **Type:** feature
- **Status:** accepted
- **Date:** 2026-11-19

## Problem
The IdConverter page offers two upload types, 전체 소설 (Full Novel) and 단일 챕터 (Single
Chapter), but the PD says the difference between them is not clearly defined, and Single
Chapter does not match how PDs work.

PD requirement (2026-11-19, Korean original paraphrased):
- **전체 소설:** the user uploads one file and the AI splits it automatically. Only one file
  is allowed; uploading another replaces the existing one.
- **단일 챕터:** the work is already split into several files. The user registers them one by
  one, sees the registered files as a list, and can change their order.

Today (code, `src/components/Mithril/IdConverter.tsx`):
- Both types accept exactly one file per project; each upload overwrites the previous one
  (`processFile`). Full Novel replacement already happens, with no confirmation.
- Single Chapter turns that one file into one story part and skips the split
  (`syncConversionOutputs`). A PD with episodes 1–10 as ten files has to either merge them
  into one file (and lose the episode boundaries) or make ten projects.
- RC3 stage 40 (`Rc3Script`) reads the single chapter text in this mode, so it always sees
  one part.

Mockup from PD: `id-converter-type.png` (shared in chat 2026-11-19; attach to #1035).

## Proposed outcome
- Both type cards stay visible and act as a toggle, as today.
- **Full Novel:** one file. A new upload replaces the old one, and the user is asked first
  when a file is already there. The AI split into episodes works as today.
- **Single Chapter:** the upload area shows a list of rows. Each row holds one file and shows
  its filename. The user can add a row (+), remove a row (−), upload into any row, and set the
  order by dragging rows; a ↕ icon on each row is the cue that order can be changed (a label,
  not a button). Dropping several files at once fills one row per file, in filename order.
- In Single Chapter, uploading files does not start the analysis. The PD fills and orders the
  rows, then presses a **작품분석** button (decided 2026-11-19), which runs it over every filled
  row. Full Novel keeps starting on upload.
- In Single Chapter, **one file = one episode**: the Story Splitter never runs, each filled
  row becomes one part (no cliffhanger), and the parts downstream appear in list order.
- Character/place IDs are consistent across all chapters of one project (one glossary).
- Changing mode never deletes uploaded files: switching back restores what was there.
- RC3 stage 40 offers each chapter as a separate part.

Checkable: upload 3 chapter files, reorder them, convert; Story Adaptation and RC3 stage 40
list 3 parts in the chosen order, a character keeps the same ID in all 3, and no
`story_splitter` job was created for the project (the 몇 화 control stays hidden and the
`story-splitter` tool page shows its skipped notice, as single-chapter projects do today).

## Affected users and systems
- Users: PD
- Pipelines and project types: text-to-video — every type whose first stage is
  `id-converter`, including `text-to-video-rc3` and `webnovel-trailer-rc3`
- Stages: `id-converter` (upload UI, conversion); split-part consumers — Story Adaptation and
  RC3 script (stage 40); Story Splitter stays skipped in chapter mode
- Backend: `id_converter_glossary` / `id_converter_batch` jobs
  (`workers/handlers/id_converter_generation.py`); chunking is a TS↔Python parity pair
  (`idConverterChunks.ts` ↔ `create_chunks`)
- Data: `idConverter` doc (today one `fileName` + `textFileUrl`), `chapter/data`,
  `storySplits`. Existing single-file chapter projects must still load and run.
- Prompts: none expected

## Constraints
- Old projects (one file, either type) load unchanged.
- TS↔Python chunk parity must hold; the existing parity test stays green.
- Size: conversions above ~190k characters fail on the Firestore doc limit (#895). Several
  chapters make large totals more likely.
- Conversion costs ~50 s per chunk (#895); converting again on every row change is expensive.
- i18n: new copy goes through `public/translations.csv`, typed `t()`.
- PD workflow (confirmed 2026-11-19): all chapter files are uploaded at the start, not added
  over time. The glossary is therefore built once for the whole set.
- Glossary IDs are not stable across runs (the glossary is one non-deterministic LLM call), so
  any re-run can rename IDs that later stages (sheets, RC3 runs, direction) already use.
- Cliffhangers: only A's Story Adaptation reads them, and only optionally
  (`story_adaptation_generation.py:288`); RC3 does not. Losing them in chapter mode is accepted.
- Originator suggests (design input, not outcome): one glossary run over all chapters joined
  in list order, as one Full Novel of the same length would be; chunk each chapter separately
  so no chunk spans two chapters; one story part per filled row; reorder after conversion only
  reorders parts; add/remove after conversion marks the result stale until 작품분석 is pressed
  again, and warns that IDs may change once any stage after `id-converter` has output.

## Out of scope
- Changing how the AI splits a Full Novel.
- Adding chapters to an existing glossary without rebuilding it (stable IDs on incremental
  add). Not needed while chapters are uploaded up front; its own issue if that changes.
- Detecting cliffhangers per chapter.
- Any change to RC3 prompts (`app/prompts/rc3/` is locked).
- Formats other than `.txt` / `.json`.
- Image-to-video and video-to-video upload.

## Measurement
No baseline needed; this is a feature. Done when the checkable outcome above passes on
sandbox for an RC3 project (A readers covered by unit tests), and an old single-chapter project still
runs.

## Open questions
- Is there a maximum number of chapters per project? (PD)
- Should the size limit apply to the total of all chapters, and what does the PD see when it
  is exceeded? (Rafi / PD)
- After a conversion, should adding or removing a chapter require pressing 작품분석 again, or
  re-run automatically? Rare given up-front upload. (PD; originator suggests manual)
- Do empty rows matter, or are they skipped silently on convert? (PD)
- Can a row's filename be edited, or is it always the uploaded file's name? (PD)

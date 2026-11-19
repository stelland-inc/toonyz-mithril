# Intent: RC3 sends an item as a character sheet

- **Author:** Rafi Ramadhan
- **Issue:** #1039 (found during #1037; sub-issue of #979)
- **Type:** bug
- **Status:** accepted
- **Date:** 2026-11-19

## Problem

An item can reach the frame model and Seedance as a **character**. In PD project
`nlfRNvVcy4gqz2V8fUke` the paper note `I_PAPER_NOTE` is sent as `ITEM:I_PAPER_NOTE` in some
shots and `CHAR:I_PAPER_NOTE` in others (#1039):

- Prod run `b9b15c6b`: `S02_SH03` uses `ITEM:I_PAPER_NOTE`; `S05_SH01` uses `CHAR:I_PAPER_NOTE`
  in direction, storyboard, video plan and clip. Sent prompt: `Image 3: 종이쪽지 (character sheet).`
- Sandbox run `9b6e09e4`, clip `S04_SH05`: same `CHAR:I_PAPER_NOTE`.
- The two IDs point at **different sheet images**: the project has two prop docs named
  `I_PAPER_NOTE`, `NOyDD0IdrfZjUITBFlBQ` (`category: object`) and `ypviFoaOdKkZCjcFpoL2`
  (`category: character`).

Effect: the note can look different from shot to shot, and labelling it a character sheet may
push the model to treat it as a person.

**Likely source (code read 2026-11-19, the run's script not yet re-read to confirm):** the
script model may put an item ID in a beat's `actor_refs` — #1037's scene-text code already
expects this (`rc3_scene_text.py:75`). Every place that reads `actor_refs` treats each entry
as a character:

- Sheets step (stage `rc3-sheets`): `scriptRefs` (`Rc3Script/utils/sheets.ts:166`) makes a
  character row for the item; "create entries" (`useRc3Sheets.ts:232`) writes a
  `category: character` prop for it, which the PD can then draw as a character sheet.
- `missing_entities` (`rc3_direction.py:446`) reports the item as a missing **character**, which
  can hold the automatic Direction start until a "character" sheet exists.
- `link_assets` (`rc3_direction.py:408`) looks the ref up only among characters.
- `build_assets` (`rc3_direction.py:77`, `_is_character_sheet`) makes a `CHAR:` asset from any
  `category: character` prop, whatever its name.

## Proposed outcome

- An `I_…` ID is only ever an item: in every shot of a run it reaches the models as the one
  `ITEM:` asset, never as `CHAR:`, whether the script lists it in `actor_refs` or not.
- The sheets step shows an item in `actor_refs` as an item row, never a character row, and
  never creates a `category: character` doc for an `I_…` ID.
- A missing item sheet is reported as a missing item, not a missing character.
- Projects that already have a `category: character` doc named `I_…` stop producing `CHAR:I_…`
  on their next Direction run, with no manual cleanup. Those docs are left in Firestore
  untouched (Q3).
- A dialogue beat whose speaker is an item gets **no voice**: no TTS, no lip-sync, the line is
  not heard (Q2). It is not treated as a known speaker.

## Affected users and systems

- Users: PD.
- Pipelines and project types: text-to-video, RC3 only (`webnovel-trailer-rc3`).
- Stages: `rc3-sheets`, `rc3-direction` and everything downstream that reads its assets
  (storyboard, video plan, clips).
- Backend: RC3 direction job (`build_assets`, `link_assets`, `missing_entities`); possibly
  RC3 storyboard missing-sheet check (`rc3_storyboard.py:192`) and dialogue speaker logic
  (`rc3_dialogue._beat_speaker`), which also read `actor_refs`.
- Data: `projects/{p}/propDesigner/settings/props` — existing `category: character` docs with
  `I_…` names must still load; the RC3 run's `script` is unchanged.
- Prompts: none. The script model may keep putting items in `actor_refs`; the code handles it
  (Q1).

## Constraints

- Old runs and old prop docs must still load.
- Glossary ID prefixes (`C_`, `I_`, `L_`) are the only signal of kind available; no new field
  on old docs.
- Sandbox verify first; prod after.

## Out of scope

- Wrong on-screen note text (#1037, closed).
- Phone screens and other non-written items.
- Changing how items are detected from source paragraphs (`sourceItemRefs`, #999).

## Measurement

- Baseline: one known project (`nlfRNvVcy4gqz2V8fUke`) with the duplicate doc; prod run
  `b9b15c6b` and sandbox run `9b6e09e4` show `CHAR:I_PAPER_NOTE`. First step: read the run's
  script and confirm `I_PAPER_NOTE` is in a beat's `actor_refs` (free, read-only).
- Free count across prod: how many RC3 projects have a `category: character` prop with an `I_`
  name, and how many runs have an `I_` ref in `actor_refs`.
- Done when: a new Direction run on the sandbox copy of that project has no `CHAR:I_…` asset,
  every shot that shows the note uses `ITEM:I_PAPER_NOTE`, and the sheets step shows no
  character row for it.

## Open questions

None. Answered by Rafi 2026-11-19:

1. Items in `actor_refs`: handle it in code; no prompt change. #1037's scene-text lookup
   relies on it.
2. Dialogue beat with an item as speaker: nothing is heard (no voice).
3. Existing `category: character` docs with `I_…` names: leave them; they are ignored from
   now on.

# Intent: RC3 shots never get an item sheet, so items drift between shots

- **Author:** Rafi Ramadhan
- **Issue:** #999 (child 6 of epic #979, follow-up to #991)
- **Type:** improvement
- **Status:** draft
- **Date:** 2026-11-02 (numbers and gap fixes 2026-11-03)

## Problem
In A, a recurring item (a sword, a letter, a ring) has an item sheet in Prop Designer
(`category == "object"`), and frames use it as a reference. In RC3 nothing does:

- **Assets skip items.** The direction job's `build_assets` keeps only props with
  `category == "character"` (`mithril-backend/app/core/rc3_direction.py:58`). Even an object
  prop whose `name` is an item ID never reaches RC3 frames or clips.
- **The RC3 sheets step lists no items.** #991's sheets step builds its rows from the script's
  beat `actor_refs` and scene `location_ref` (`Rc3Script/utils/sheets.ts`). The script has no
  item field, so it has nothing to list.
- **Scope, not a bug.** #981 left items out on purpose ("Asset kinds: characters and
  backgrounds only", `intent/981-.../intent.md:67`), and #979 left out RC3 prompt 04 (asset
  design), the package's own way to pick items (`assets.schema.json` has `kind: "prop"`).

So RC3 draws every item from the shot's text alone. The same item can look different in every
frame and clip. No visual measurement yet: the paid end-to-end run hasn't happened.

What the code shows is available without a new prompt:
- **Item IDs exist.** IdConverter's glossary gives items `I_` IDs (`I_DEMON_SWORD`,
  `app/prompts/id_converter.py:97-100`), and RC3 01 receives every glossary type, items
  included (`rc3_script.glossary_entries`).
- **The source text carries them.** RC3's source text (`source.s3Key` on the run) is the
  tag-only converted text. The tag pass writes bare IDs inline in narrative, not in dialogue,
  not in brackets (`id_converter.py:336-367`). So RC3's source paragraphs contain `I_…` IDs
  where an item is mentioned. Confirmed on all 4 sandbox runs (see below).
- **Beats point at paragraphs.** Each script beat has `source_refs` (`P0001`, …), and each
  direction shot has `primary_beat_ids`.

What the code does not give for free:
- **A Prop Designer item sheet has no item ID.** RC3 links a character sheet by prop `name` ==
  script ID, which works because the RC3 sheets step writes the ID as the name. A's Prop
  Designer names an object prop by display name ("Demon Sword"), and object props have no
  glossary-ID field (only backgrounds have `matchedLocationId`). An item sheet drawn in A's
  Prop Designer can't be matched to `I_DEMON_SWORD` without a guess.
- **Paragraphs are not stored on the run.** The run keeps `source.s3Key` and
  `paragraphCount`; the backend re-splits the S3 text on every call
  (`rc3_script_jobs.py:154`, `rc3_script_generation.py:95`). The frontend sheets step has no
  paragraph text to search.

## Proposed outcome
On an RC3 project:

1. The sheets step also lists every item the approved script's source paragraphs mention,
   next to characters and backgrounds. Items get entries (object props named by the item ID)
   and can be drawn the same way as character rows. Each glossary variant ID is its own row.
2. A shot whose beats come from a paragraph that mentions an item gets that item's sheet in
   its references, between its character and background sheets. Its video clip always carries
   it. Its storyboard first frame carries it when prompt 05 keeps it, the same as characters
   today. How often 05 keeps it is measured, not forced (spec D6).
3. Shots and items stay deterministic: the same script and sheets always give the same item
   list per shot. No model guesses which items a shot needs. The paragraph-to-item match is
   made once, on the backend, from the run's source text, and stored with the run; the
   frontend reads it and never re-splits the text.
4. A shot that would exceed a reference limit (frames 10, Seedance 8) is reported by the
   existing checks (`REFERENCE_LIMIT`), not silently trimmed. No drop order.
5. Direction's "missing sheet" list names items with no sheet, next to characters and
   locations. A missing item sheet doesn't block, same as today's missing sheets.

## Affected users and systems
- Users: PD (sees item rows and item references); admin.
- Pipelines and project types: text-to-video; `text-to-video-rc3`, `webnovel-trailer-rc3`
  (and the admin RC3 page on A projects).
- Stages: `rc3-sheets`, `rc3-direction` (where sheets are snapshotted), `rc3-storyboard`,
  `rc3-video`.
- Backend: RC3 script job (stores the paragraph-to-item match on the run); RC3 direction
  job's asset snapshot and shot linking (`rc3_direction.py` `build_assets`, `link_asset_ids`,
  `missing_entities`). Frames and clips read the snapshot unchanged.
- Data: run doc gains the stored paragraph-to-item match; direction doc `assets` /
  `assetSources` gain item entries; `missing_entities` gains an `items` list. Props under
  `propDesigner/settings/props` with `category == "object"` and `name` == item ID.
- Prompts: none. RC3 prompts are used as delivered; A's item prompt is reused unchanged.

## Constraints
- Sandbox only, behind the RC3 kill-switch; prod unchanged.
- RC3 package files in `app/prompts/rc3/` are never edited.
- Matching uses exact glossary item IDs found in the beat's source paragraphs only, never
  names, fuzzy text, or the story pack's `entities`. An ID matches only when the next
  character is not `[A-Z0-9_]` (tags are followed by Korean particles, so word boundaries
  fail).
- The match is at paragraph level: an item tagged anywhere in a beat's source paragraph counts
  for that beat. Coarse by design, since beats have no finer link to the text. A PD script
  edit that changes a beat's `source_refs` changes its items; the stored match is per
  paragraph, not per beat, so it stays valid.
- Only item sheets made through the RC3 sheets step (object prop, `name` == item ID) count.
  Object props drawn in A's Prop Designer under a display name are not matched.
- Directions made before this change keep their asset snapshot; nothing is backfilled. Runs
  made before this change have no stored match and list no items; directions and checks
  treat a missing `items` key as empty.

## Out of scope
- RC3 prompt 04 (asset design).
- Items mentioned only inside dialogue (the tag pass never tags dialogue).
- Item variants beyond the glossary's own variant IDs.
- Changing A's Prop Designer, item prompts or IdConverter, including adding an item-ID link
  field to object props.
- Backfilling the paragraph-to-item match onto existing runs.

## Measurement
Done when, on sandbox project `mJAIrIoSgLEMrrXw3yvl` (a new run, made after the change): the
sheets step lists its tagged items, the shots whose source paragraphs tag them carry the item
sheet in their clip references, and the share of those frames where 05 kept it is reported. Baseline: zero item references in any RC3 frame
or clip today (`build_assets` skips them).

Expect few item shots per run: the two existing runs on that project tag items 2–3 times
across 18–29 beats. The value is the same item looking the same on those shots, not wide
coverage.

## Checked on real data (2026-11-02, 2026-11-03)
Sandbox project `WUQoQTHugKEYKtdBKnDR` (`text-to-video-rc3`, novel upload, conversion
`completed`, 25,363-char converted text), read-only:
- **Tag format confirmed.** Bare IDs inline, e.g. `C_SUA_PRESENT는 혼잡한
  L_DANANG_AIRPORT_PRESENT를 나왔다.` 368 of 379 tags are followed directly by a Korean
  particle, so a word-boundary match would miss almost all of them.
- **Every tag in the text is a glossary ID** (none invented).
- **This glossary has no items**: 4 `CHARACTER`, 10 `LOCATION`, 0 `ITEM`. It turned out to be
  the minority.

Sandbox-wide count (2026-11-03, read-only; all 95 `idConverter` docs, 35 of them under
projects with no top-level project doc):
- **Glossaries with items:** 81 of 93 with a glossary (87%).
- **Converted text with at least one item tag:** 51 projects (38 distinct texts; many short
  test texts are copies of the same story). 30 more have items but no readable converted text
  (`NoSuchKey` in S3), so their tags are uncounted.
- **Spread:** 1 to 114 item tags per text; up to 24 distinct items in one glossary.
- **RC3 runs (4 total):** every run's `source.s3Key` text is the tagged text (180–232
  glossary tags each), not the raw novel.

  | Project | Run | Glossary items | Item tags in run source |
  |---|---|---|---|
  | `mJAIrIoSgLEMrrXw3yvl` | `9eac4edd` | 3 | `I_DRAGON_HEART_PRESENT` ×2 |
  | `mJAIrIoSgLEMrrXw3yvl` | `c49d029e` | 3 | `I_MAGIC_COMMUNICATION_ORB_PRESENT` ×2, `I_EMPERORS_CROWN_PRESENT` ×1 |
  | `4YAoUFG5M1rfoUe7hMJN` | `4c9fd3cd` | 0 | none |
  | `WUQoQTHugKEYKtdBKnDR` | `b0453a74` | 0 | none |

## Open questions
None open.

Answered 2026-11-02 (Rafi): items come from the paragraph match only (an item ID RC3 01 puts
in the story pack's `entities` doesn't count on its own); over the reference limit is report
only, no drop order; missing item sheets are listed with the other missing sheets.

Answered 2026-11-03 (Rafi): worth doing now. Items are common in sandbox glossaries (87%), and
the only RC3 project with items tags them in its run source.

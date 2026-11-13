# Intent: RC3 citations and items cover whole scenes because the source is split on blank lines

- **Author:** mizan
- **Issue:** none yet (batch 1 of the production-workflow redesign, phase R0; RC-5)
- **Type:** bug
- **Status:** draft
- **Date:** 2026-11-14

## Problem

`rc3_script.split_paragraphs` cuts the source on blank lines. Web-novel text, including every episode the client
supplied, puts one newline between paragraphs and blank lines only around scene breaks (`*`). So RC3 sees an
episode as a handful of huge "paragraphs":

| Episode | Text lines | RC3 paragraphs | Largest |
|---|---|---|---|
| 1 | 88 | 7 | 3,179 and 2,954 chars |
| 6 | 57 | 3 | one block of 5,819 chars |
| all 10 | 57–110 | 3–8 | — |

Two things depend on these IDs:

1. **Beat citations (`source_refs`).** Every beat cites one of two or three blocks, so the citation says almost
   nothing about where the beat comes from. Citation-based fidelity checks (roadmap P1-1) can't work on that.
2. **Item linking (#999).** `item_refs_by_paragraph` → `beat_items` → `link_asset_ids` attach every item mentioned
   anywhere in a block to every shot whose beats cite it. In the 2026-11-13 run:
   - the phone, mentioned once in the wake-up paragraph, was attached to all four childhood-dream shots and five
     door shots;
   - the storyboard reviewer flagged it (`INCONSISTENT_ASSET_REFERENCE`, which helped put the storyboard in
     "Needs review");
   - Seedance drew the adult heroine holding the phone inside the childhood dream.

#999 accepted paragraph linking as "coarse by design". With single-newline text it is not coarse but whole-scene.

## Proposed outcome

1. Behind a default-off gate (`RC3_LINE_PARAGRAPHS_ENABLED`), a new script run cuts its source on every line break,
   so each web-novel paragraph gets its own `P` ID.
2. The rule is recorded on the run (`source.paragraphSplit: "blank" | "line"`). The script edit route re-splits a
   stored source with the run's own rule. Runs made before this have no record and keep the blank-line rule, so their
   citations and edits are unchanged.
3. Item linking stays deterministic and unchanged in kind (#999): it simply works on the finer paragraphs. An item
   attaches to the shots whose beats cite the paragraph it's in.

## Out of scope

- **Linking items from what is visible in a shot** (the planned `ShotSpec` props with state, redesign R2). This change
  only removes the whole-scene over-attachment.
- **Splitting very long single lines into sentences.**

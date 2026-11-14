# Intent: RC3 ignores the series canon, and nothing measures a series

- **Author:** mizan
- **Issue:** none yet. Roadmap task P3.2 of the 2026-11-14 audit (`docs/audit/MITHRIL_IMPLEMENTATION_ROADMAP.md`, local).
- **Type:** feature (gated: `RC3_SERIES_CANON_ENABLED`, on in `rc3.v4`)
- **Status:** draft
- **Date:** 2026-11-15

## Problem

- **SER-06: RC3 ignores the canon.**
  - The series' master characters (`characterMasters`: fixed attributes, relationships, identity sheet) reached only Pipeline A's Stage 05, plus RC3's voice and candidate lists.
  - RC3's 01 and 02, and its sheets step, never saw them. So a recurring character could get another age, look or relationship in each episode.
- **No cross-episode measurement.**
  - Nothing reported whether a recurring character looks the same across episodes, whether a place's sheet is reused, or whether one voice speaks for a character throughout a series.

## Proposed outcome

1. **Canon in the text stages.**
   - Each master is matched to this episode's glossary IDs, by canonical ID, else by name or alias.
   - 01 and 02 receive `series_canon`: name, role, up to 8 fixed facts and 6 relationships, each with its evidence.
   - A Mithril rule, appended to both prompts as new template variants, says:
     - keep these facts unless this episode's source says they changed;
     - an `ai_proposed` fact is a suggestion, not a fact;
     - invent nothing.
   - The run records `seriesCanon`. If anything fails, the run continues without canon.
2. **Canon in the image stage.**
   - The sheets step also offers a master's identity sheet ("Use canon sheet") for an ID that has no drawn sheet and no episode offer.
   - Using it creates the character sheet doc, linked to the master (`masterCharacterId`, `identitySheetSource: series`), with no redraw.
3. **Cross-episode evaluation.** `scripts/rc3_series_eval.py` is read only and makes no paid calls. Per entity used by two or more episodes, it reports:
   - **identity similarity** between consecutive episodes' sheets: face embeddings from the local embedder with `--embed`, else identical images only;
   - **place reuse** of background sheets;
   - **voice continuity** through the Voice Bible;
   - and a summary.

## Deviations

- **Keyframes and identity cards do not read the canon yet.** The canon reaches the image side through the identity sheet only.
- **Identity similarity has no paid fallback.** It needs the local face weights staged. Without them it counts identical images only.
- **Episode overrides (`episodeOverrides`) are not merged into the canon rows.**

## Out of scope

- Writing to the canon from RC3.

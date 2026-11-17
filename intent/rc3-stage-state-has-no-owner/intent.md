# Intent: stage state has no owner

- **Author:** mizan
- **Issue:** none yet. This is roadmap task P1.7 of the 2026-11-14 audit (`docs/audit/MITHRIL_IMPLEMENTATION_ROADMAP.md`, local). Part 1 covers UX-01 (SCR-001) and UX-09.
- **Type:** fix (ungated: these are bugs, not behaviour choices)
- **Status:** draft
- **Date:** 2026-11-15

## Problem

1. **SCR-001 (UX-01): "Single Chapter" was stored as `novel`.** It was confirmed on two projects on 2026-11-14.
   - `processFile` is a callback built once per project and read the upload type from its stale closure.
   - A toggle before a file was loaded was never saved, so a reload or the conversion brought back `novel`, and the stage asked for episode splits.
2. **Unstable tab numbers (UX-09).** Direction, storyboard and plan tabs were numbered by list position, newest first, so "#1" was always the newest and every label shifted when a doc landed. The stepper pickers numbered a different, filtered list. On 2026-11-14 a storyboard was made from the wrong direction (about $0.15).

## Proposed outcome

1. **The upload type is read through a ref,** and is saved on the click whether or not a file is loaded.
2. **Tabs and pickers show the same stable number,** oldest first: `seqById`, plus `directionSeq` and `storyboardSeq` from `useRc3Upstream`.

## Out of scope (P1.7 part 2)

- **One owner for the upload type.** `idConverter.uploadType` and `chapter.uploadType` remain two docs.
- **Saving stage settings and the RC3 brief** (UX-02).
- **Mounting each stage once** (UX-03).
- **Making `exhaustive-deps` an error.**

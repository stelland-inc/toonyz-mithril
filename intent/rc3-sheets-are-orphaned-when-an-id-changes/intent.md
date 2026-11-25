# Intent: RC3 sheets are orphaned when a script renames an ID

- **Author:** mizan
- **Issue:** none yet (batch 12; WR R4 phase 1 "stable keys"; series model §1, §6; test run 2026-11-13 §3.7)
- **Type:** fix
- **Status:** draft
- **Date:** 2026-11-14

## Problem

A sheet is found only by its exact script ID: a character prop by `name`, a background by `matchedLocationId`. The sheets step (`buildRc3SheetRows`) and the direction job (`build_assets`) both match this way.

**When a later script run renames an entity, its drawn sheet is orphaned.** The 2026-11-13 run gave the dream location three IDs:
1. `L_NEW_DREAMSCAPE`;
2. none;
3. `L_NEW_DREAM_FIELD`.

Each new ID showed the place as having no sheet, although one was drawn. The only way out was to draw it again (paid) or edit the doc by hand.

## Proposed outcome

1. **Aliases.** A sheet doc may carry `rc3Aliases`: earlier or other script IDs it also stands for. Both matchers use the doc's own ID and its aliases:
   - the sheets step;
   - the direction job's `build_assets`, which lists the sheet under each of them.
2. **The PD decides.** A sheets-step row with no sheet offers "Use an existing sheet" when there are drawn sheets of the same kind that no ID of the current script uses. Picking one adds the row's ID to that sheet's `rc3Aliases`.

   Nothing is matched automatically. The series model §4 rule 4 says contradictions are surfaced, not guessed.
3. **No gate.** With no aliases, everything behaves exactly as before.

## Out of scope

- **Series-wide entity keys and the place registry mapping of `L_NEW_` IDs** (series model phase 0–1 in full).
- **Removing an alias.** It is done by editing the doc, as today.

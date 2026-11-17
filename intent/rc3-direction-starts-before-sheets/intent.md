# Intent: RC3 direction starts on script approval before any sheet is drawn

- **Author:** mizan
- **Issue:** none yet (batch 2 of the production-workflow redesign; follow-up to #1023)
- **Type:** bug
- **Status:** draft
- **Date:** 2026-11-14

## Problem

Since #1023, "Approve and start direction" approves the script and starts direction (03) at once. Direction snapshots the project's sheets when it starts and links each shot only to sheets in that snapshot (`create_rc3_direction_job`, `link_asset_ids`).

On a new project, the sheets are drawn after the script is approved, in the Character step. In the 2026-11-13 batch 1 run, direction `8edc9bbf` therefore started with an empty snapshot:
- it finished "ready" with 24 shots;
- every `asset_ids` list was empty;
- every character and place was listed as missing;
- after drawing the sheets, the PD had to run direction again: a second Gemini Pro call, about 2 minutes.

## Proposed outcome

1. **An auto-started direction is refused (`sheets_missing`, 409) when none of the script's characters or places has a sheet yet.**
   - The refusal comes before the auto-start lock, so nothing is written.
   - A manual "Run direction" still goes ahead; that is the PD's call.
   - If at least one sheet is drawn, the auto-start runs as before.
2. **The script panel says what happened**, in place of the generic red "Could not start direction (code)":
   - "Script approved. Direction did not start because no sheet is drawn yet: draw the sheets in the Character step, then run direction."

No gate. Before this, the auto-start with no sheets always produced a direction the PD had to redo.

## Out of scope

- **Starting direction automatically once all sheets are drawn.**
- **Holding direction while only some sheets are drawn.** A partly drawn set still auto-starts; the Direction panel lists what is missing.

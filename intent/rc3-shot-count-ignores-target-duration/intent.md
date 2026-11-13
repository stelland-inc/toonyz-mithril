# Intent: The RC3 shot count ignores the target duration

- **Author:** mizan
- **Issue:** none yet (batch 2 of the production-workflow redesign; RC-3, RC-8 / SRC-3, RC3-5.1)
- **Type:** bug
- **Status:** draft
- **Date:** 2026-11-14

## Problem

Nothing ties the number of RC3 shots to the episode's target duration:
- prompt 03 is told not to force a cut count (`03_direction.txt:5`);
- every shot becomes at least one 5 s clip (`REQUEST_DURATIONS_SEC = [5, 8, 10]`);
- `fill_to_target` only lengthens shots;
- `check_plan` fails only when the plan is *shorter* than the target.

In the 2026-11-13 batch 1 run, one framing per shot (`RC3_ONE_FRAMING_ENABLED`) planned 28 shots for 29 beats, 140 s for a 60 s target. As a result:
- clip time and cost doubled: 25 clips for $15.25 before the cap;
- the episode exceeded the final cut's clip limit.

Without that gate, the baseline run planned 16 shots and 80 s.

Seedance 2.0 accepts any whole number of seconds from 4 to 15 (ModelArk API reference, read 2026-11-13). Mithril snaps RC3 lengths to 5/8/10, so a 3 s reaction costs a 5 s clip.

## Proposed outcome

Behind a default-off gate (`RC3_SHOT_BUDGET_ENABLED`):

1. **Direction (03)** uses a template version that appends Mithril's shot-budget block, in Korean, after the language block. When `RC3_ONE_FRAMING_ENABLED` is also on, the block comes after the one-framing block. The block asks for:
   - about `brief.target_duration_sec / 5` shots, within 15 % (10–14 for 60 s);
   - short actions, lines and reactions that share one framing to be combined into one shot;
   - a split only when the framing must change, a contact point must be read, a witness's reaction is needed, or time skips;
   - no shot that crams several different actions.
2. **The direction records `shotBudget`** (target, low, high, shot count, over/under). The Direction panel warns when the count is outside the range (warn-only).
3. **The video plan uses any whole 4–10 s** instead of 5/8/10. The provider profile sent to 06 and checked by `check_plan` lists them. RC3 clips send their length exactly (`exact_duration`; other callers keep the provider grid).
4. **The plan records `planWarnings: ["OVER_TARGET"]`** when its total runs more than 15 % over the target. The Video panel shows it (warn-only).

## Out of scope

- **Speech-aware lengths** (ALD §4, redesign R3).
- **Shortening shots below their share to meet the target**, which could cut dialogue.
- **Fitting reaction shots into the budget automatically** (scene graph, redesign batch 3–4).

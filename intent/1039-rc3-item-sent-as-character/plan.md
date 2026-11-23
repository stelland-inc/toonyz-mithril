# Plan: RC3 sends an item as a character sheet

Source: intent/1039-rc3-item-sent-as-character/intent.md, spec.md
Issue: #1039
Status: accepted
Date: 2026-11-19

## Context

The paper note `I_PAPER_NOTE` reaches the frame model and Seedance as `CHAR:I_PAPER_NOTE` in some
shots (prod run `b9b15c6b`, sandbox run `9b6e09e4`). The script puts the item in a beat's
`actor_refs`; every RC3 reader of `actor_refs` treats it as a character, and the sheets step wrote
a `category: character` doc for it. Fix (spec D1–D8): an `I_` ID is always an item. No prompt, no
gate, no data cleanup. Old directions fix themselves on their next Direction run.

## Files that change

Backend

| File | Change | Req |
|------|--------|-----|
| `mithril-backend/app/core/rc3_direction.py` | add `ITEM_ID_PREFIX`, `is_item_ref`; `_is_character_sheet` false for `I_` name (D2, so `sheet_exists` + `sheets_appeared` follow); `link_asset_ids` looks item actor/acting refs up in the `prop` index (D3); `missing_entities` sends item actor refs to `items` (when `item_refs`) else drops them (D4) | R1 R2 R3 R6 |
| `mithril-backend/app/core/rc3_dialogue.py` | `shot_lines` skips a dialogue beat whose speaker `is_item_ref`; `spoken_line` untouched (D6) | R5 |
| `mithril-backend/app/core/rc3_scene_text.py` | `item_for` uses `rc3_direction.is_item_ref`; `ITEM_ID_PREFIX` re-exported from `rc3_direction` (no behavior change) | — |
| `mithril-backend/tests/test_rc3_direction_core.py` | R1, R2 (beat + `acting`), R3, R6 tests | R1–R3 R6 |
| `mithril-backend/tests/test_rc3_dialogue.py` | R5 tests | R5 |
| `mithril-backend/tests/fixtures/rc3_missing_sheet_cases.json` | new case: `I_PAPER_NOTE` in `actor_refs` with a drawn `character` doc of that name; expected characters omit it | R3 |

Frontend

| File | Change | Req |
|------|--------|-----|
| `src/lib/rc3/refs.ts` (new) | `ITEM_ID_PREFIX`, `isRc3ItemRef` (D1) | — |
| `src/components/Mithril/services/firestore/rc3Runs.ts` | `sheetExists` character branch false for item ref (D2); `rc3MissingSheets` skips item refs (D4) | R1 R3 |
| `src/components/Mithril/Rc3Script/utils/sheets.ts` | `scriptRefs`: item actor refs go to `items` (D5); rows, `glossaryGaps`, "create entries" follow | R4 |
| `src/components/Mithril/Rc3Script/components/DialogueFitPanel.tsx` | `shotSpeakers` skips item speakers (D6) | R5 |
| `src/lib/rc3/sceneText.ts` | import `ITEM_ID_PREFIX` / `isRc3ItemRef` from `refs.ts` (no behavior change) | — |
| `src/components/Mithril/Rc3Script/utils/sheets.test.ts` | R4 tests | R4 |
| `src/components/Mithril/services/firestore/__tests__/rc3Runs.test.ts` | runs the new shared fixture case; `sheetExists` via `rc3MissingSheets` | R3 |
| `src/components/Mithril/Rc3Script/components/DialogueFitPanel.test.ts` (new) | `shotSpeakers` skips the item | R5 |

No contract (`job.py`), prompt, i18n or Firestore field change. Project type: `webnovel-trailer-rc3`
only; stages `rc3-sheets`, `rc3-direction` and downstream.

## Order of work

0. **Baseline (free, read-only, sandbox; ask before the read).** Read run `9b6e09e4`: list beats
   with an `I_` in `actor_refs` (kind dialogue / visual), the direction's `CHAR:I_…` assets and
   which shots carry them, the `missing` lists. Record in plan.md "Progress". Done when: the beat(s)
   and shot(s) are named, and it is known whether any item speaks a dialogue beat.
1. **Backend direction core** (R1 R2 R3 R6). `is_item_ref`, `_is_character_sheet`, `link_asset_ids`,
   `missing_entities`, `rc3_scene_text` import; tests + fixture case. Done when: `pytest
   tests/test_rc3_direction_core.py tests/test_rc3_scene_text.py tests/test_rc3_direction_handler.py
   tests/test_rc3_direction_route.py` green, all pre-existing cases unchanged (R6).
2. **Backend dialogue** (R5). `shot_lines` skip. Done when: `pytest tests/test_rc3_dialogue.py
   tests/test_rc3_video_route.py` green; `spoken_line` equal-before/after test passes.
3. **Frontend refs + mirrors** (R1 R3). `refs.ts`, `sheetExists`, `rc3MissingSheets`, `sceneText.ts`
   import. Done when: `npx vitest run src/components/Mithril/services/firestore src/lib/rc3` green
   incl. the new fixture case; `npx tsc --noEmit` clean.
4. **Frontend sheets step** (R4). `scriptRefs`. Done when: `sheets.test.ts` green; tsc clean.
5. **Frontend dialogue panel** (R5). `shotSpeakers`. Done when: new test green; tsc clean.
6. **Full checks.** `npm run test`, `npm run lint` (report exit code), `npx tsc --noEmit`, backend
   `pytest`. Commit backend and frontend separately (ask). Done when: all exit 0.
7. **Sandbox proof (deploy + Direction run need go-ahead; no paid render).** On run `9b6e09e4`:
   sheets step shows `I_PAPER_NOTE` only as an item row; new Direction run (LLM cost only) has no
   `CHAR:I_PAPER_NOTE`, shots from step 0 carry `ITEM:I_PAPER_NOTE`; old `ypviFo…` doc untouched.
   Clip prompt `(item sheet)` checked only if Rafi approves a render. Done when: Rafi confirms.
8. **Prod.** Backend and frontend deploy in any order (no contract change). Close #1039, update
   memory. Done when: deployed and issue closed.

## Risks

| Risk | Why it matters | Mitigation |
|------|----------------|------------|
| **Riskiest: step 1 `link_asset_ids`** | Runs for every RC3 direction; order of `asset_ids` feeds roster numbering in frames and clips | Only the item-ref branch changes; R6 test asserts existing fixtures give identical `asset_ids` |
| Old direction listed `I_…` under `missing.characters` | Could flip stale state | After D2 `sheet_exists("character","I_…")` is false, so `sheets_appeared` reports nothing new; covered by a test |
| Step 0 finds an item speaking a dialogue beat in many shots | Those shots go silent on next render | Intended (intent Q2); recorded in Progress so Rafi sees it before prod |
| Frontend/backend drift on the rule | Sheets step and direction disagree | Shared fixture case run by both pytest and vitest |
| A `C_` character truly referenced with `I_` | Would vanish as a character | Glossary prefixes are typed; none seen; step 0 checks the run |

## Rejected alternatives

- Guard only in `build_assets`: sheets step keeps writing wrong docs and `missing` keeps holding auto start.
- Prompt rule forbidding items in `actor_refs`: rejected by Rafi (intent Q1); #1037 relies on them.
- Cleanup script for old docs: rejected (intent Q3); D2 makes them inert.
- Feature gate: keeps the bug in prod; R6 already guarantees no change for unaffected runs (spec D7).
- Changing `spoken_line` too: would stale every clip of an item-speaker shot for no visible reason (spec D6).

## Proof

- R1: `test_rc3_direction_core.py` (two `I_PAPER_NOTE` docs, one per category → only `ITEM:`); vitest `sheetExists` via fixture.
- R2: `test_rc3_direction_core.py` beat-ref and `acting`-ref cases → `ITEM:I_PAPER_NOTE` in `asset_ids`, no `CHAR:`; sandbox step 7.
- R3: shared `rc3_missing_sheet_cases.json` case (pytest + vitest); `auto_start_blockers` test.
- R4: `sheets.test.ts`; sandbox step 7 sheets step.
- R5: `test_rc3_dialogue.py` (item-only shot → mode `None`; mixed → lipsync for character only; `spoken_line` unchanged); `DialogueFitPanel.test.ts`.
- R6: all existing fixtures/tests unchanged and green.
- Lint: `npm run lint` exit 0. Baseline from step 0; no measured threshold.

## Out of scope

Prompt changes, deleting or hiding old `I_` character docs, staling existing directions, `L_` refs
in `actor_refs`, storyboard per-shot missing check (`rc3_storyboard.py:192`, correct once D2 holds),
paid renders without go-ahead.

## Progress

- Steps 1-2 committed backend `824fda9c`, steps 3-5 frontend `4bb46d00`; step 6 checks green (pytest rc3 1236, vitest 2090, tsc 0, lint 0).
- **Step 0 done 2026-11-19** (read-only, sandbox run `9b6e09e4`, project `nlfRNvVcy4gqz2V8fUke`):
  - `I_PAPER_NOTE` is in `actor_refs` of 4 beats, all `kind: action`: `S02_B06`, `S03_B04`, `S04_B04`, `S04_B05`. **No item speaks a dialogue beat**, so D6 changes nothing on this run.
  - 4 directions, all with empty `missing`. Every direction has `CHAR:I_PAPER_NOTE` on `S02_SH04` (also `ITEM:`), `S03_SH03`, and the two shots of `S04_B04`/`S04_B05` (`S04_SH03`+`S04_SH04` in three, `S04_SH04`+`S04_SH05` in `246ebf41`).
  - Only `S02_SH04` has `ITEM:I_PAPER_NOTE` today; the other three shots get it only after D3 links it (new Direction run), replacing the `CHAR:`.
  - Step 7 expected shots: `S03_SH03`, `S04_SH03/04` (or `S04_SH04/05`) now carry `ITEM:I_PAPER_NOTE`; `S02_SH04` keeps `ITEM:` only.
- **Step 7 direction check done 2026-11-19** (read-only, sandbox): new direction `1bd84c5b` (ready, `missing` empty) has only `ITEM:I_PAPER_NOTE` in assets, no `CHAR:I_PAPER_NOTE`. Shots `S02_SH04`, `S03_SH02`, `S04_SH03`, `S04_SH04` all carry `ITEM:I_PAPER_NOTE` (shot split differs from old directions; model output). Old `character` doc `ypviFoaOdKkZCjcFpoL2` still present, and the `object` doc `NOyDD0IdrfZjUITBFlBQ` is the item sheet. Sheets-step screen look and clip prompt `(item sheet)` still pending Rafi.
- **Sheets step confirmed by Rafi 2026-11-19**: `I_PAPER_NOTE` shows only as an item row. Step 7 done except the optional paid clip-prompt check (skipped). Step 8 (prod deploy, close #1039) next.
- **Step 8 done 2026-11-20**: backend and frontend deployed to prod by Rafi; plan pushed, #1039 closed.

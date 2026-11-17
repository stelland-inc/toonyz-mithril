# Spec: A sheet drawn after Direction ran makes that direction stale

- **Issue:** #1024 (bug; related to #1022, not a child; RC3 test lane, epic #979)
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** accepted
- **Date:** 2026-11-16

Sandbox only, behind the RC3 kill-switch (`isRc3Enabled` / `rc3_enabled`). Additive: directions
written before this ships load and behave as today. No prompt change, no new job type, no new
refusal code, no new field on any doc.

---

## 1. Summary

A direction already goes stale when a sheet it pinned is redrawn or re-described
(`direction_sheets_current` / `rc3DirectionSheetChanges`, #1000 D9). This spec adds the missing
half: a sheet that now exists for something the direction listed in `missing` counts as a change
too. It is derived live from the current prop and background docs, so nothing new is stored. Both
gates (backend refusal, frontend badge and button state) already go through the two check
functions, so the stale badge, the storyboard and plan refusals (`sheets_changed`) and the edit
refusals follow without further wiring.

What the code showed:

1. **The pin only covers sheets that existed.** `build_assets` pins one entry per entry in
   `assetSources` (`core/rc3_direction.py:171`). An entity with no sheet has no source and no pin,
   so `direction_sheets_current` has nothing to compare (`:237`).
2. **`missing` is the exact list.** `missing_entities` (`:299`) holds every script actor ref,
   place ref and (with `sourceItemRefs`) item ref that has no asset. It is built from the script,
   so a glossary entity the script never uses is never in it. That answers the intent's first open
   question: it needs no extra rule.
3. **"Has a sheet" has one definition,** in `build_assets`: a character prop with a name and
   `designSheetImageRef`; an object prop named like a wanted item with an image; a background
   with `matchedLocationId` and an image on any angle. The new check must use the same tests, or
   a new direction would still list the entity as missing and the PD would be told it is stale
   forever.
4. **An empty pin is treated as "no pin".** Backend `changed_sheets` returns early on
   `not direction.get("sheetPin")` (`firestore.py:328`), and the core check on `not pin`
   (`rc3_direction.py:228`). A direction run when no sheet existed at all writes `sheetPin: {}`
   and would never be checked. The frontend check (`rc3Runs.ts:225`) already tells absent from
   empty (`!pin`), so only the backend needs the distinction.
5. **Every gate shares two functions.** Backend: `changed_sheets` →
   `_refuse_stale_sheets` (storyboard, plan, clip submits), the direction and storyboard edit
   refusals, and the three route pre-checks. Frontend: `rc3DirectionSheetChanges` →
   `isRc3DirectionSheetsCurrent` (`direction.ts`, `storyboard.ts`, `video.ts`,
   `useRc3Upstream.ts`) and the badge in `DirectionSection.tsx:276`.

---

## 2. Decisions

| # | Decision | Why |
|---|---|---|
| S1 | **A sheet that appeared for a `missing` entry is a sheet change.** `direction_sheets_current` / `rc3DirectionSheetChanges` return it next to the pinned changes. | Intent outcome 1. Smallest change; every existing gate and badge follows. |
| S2 | **Derived live, not stored.** No new field, no write when a sheet is drawn. Deleting the new sheet again makes the direction current again. | Nothing to migrate or keep in sync; the pin already works this way for redraws. |
| S3 | **Same tests as `build_assets`,** shared through one helper `sheet_exists(kind, ref, props, backgrounds)` that `build_assets` also uses. A parity test fails if the two drift. | Fact 3. A mismatch loops: stale, new direction, still missing, stale. |
| S4 | **The returned id is the asset id the new direction would use:** `CHAR:{ref}`, `BG:{ref}`, `ITEM:{ref}`. The badge label for an id with no `assetSources` entry is the ref (prefix removed). | Same id space as pinned changes; the message and badge name the entity (outcome 1). |
| S5 | **Absent `sheetPin` stays current; `{}` is checked.** Backend `changed_sheets` and the core check test `is None`, not falsiness. A `{}` pin whose `missing` lists are all empty or absent is current and `changed_sheets` returns before any read, so it costs zero reads as today. | Fact 4. Outcome 3: pre-#1000 directions behave as today. |
| S6 | **`missing.items` absent is skipped.** Directions from before #999 have no `items` key. | Keeps old docs current. |
| S7 | **No new refusal code, no new gate.** The existing `sheets_changed` 409 and its message carry the new ids. | Intent constraint. |
| S8 | **Not in scope: a stronger warning on frames drawn with an entity in their `missing` list.** A stale direction is enough; the tag stays as is. | Answers intent open question 3. Staleness is what stops the next frame, and the tag is accurate. |
| S9 | **Not in scope: the extra background angle (`medium`-only stamp).** Listed in §8. | Answers intent open question 2 for now; needs PD data (§7 baseline) before widening the pin. |

---

## 3. Requirements

- R1. A direction whose `missing` names a character, place or item that now has a sheet reads as
  sheets-changed on the direction page, naming that entity.
- R2. Such a direction cannot be approved, cannot start a storyboard or plan, and its edits are
  refused with `sheets_changed`, exactly like a redrawn pinned sheet.
- R3. A storyboard built on it shows stale and cannot build a plan, through the existing upstream
  checks.
- R4. A direction with nothing in `missing`, one with no `sheetPin`, and one whose `missing` has
  no new sheet behave exactly as today.
- R5. A sheet drawn for an entity that is in no direction's `missing` (for instance one the script
  never uses) marks nothing stale.
- R6. A direction run when no sheet existed (`sheetPin: {}`) is checked (S5).
- R7. Making a new direction after drawing the sheet reads as current: for the same docs,
  `missing_entities` of the new direction and the sheets-appeared check never disagree (S3).
  Precisely: the entries that leave `missing` between a direction built before and one built
  after the sheet change, as asset ids, equal `sheets_appeared` of the old direction. (Not the
  `assetSources` keys a fresh build gains: `build_assets` also adds sheets for entities the
  script never uses, which R5 says are not stale.)
- R8. Frontend and backend return the same ids for the same inputs (shared fixture).

---

## 4. Data

None. Reads the existing `missing`, `sheetPin`, `assetSources` of the direction and the project's
prop and background docs. No migration.

---

## 5. Design

### 5.1 Backend

- `app/core/rc3_direction.py`:
  - `sheet_exists(...)` pulled out of `build_assets` (character prop, object prop, background
    tests of fact 3); `build_assets` calls it, behaviour unchanged.
  - `sheets_appeared(direction, props, backgrounds) -> list[str]`: for each ref in
    `missing.characters`, `missing.locations`, `missing.items` (S6) with a sheet now, the asset id
    (S4); order characters, items, places, then first appearance.
  - `direction_sheets_current`: `pin is None` returns `[]` (S5); otherwise pinned changes (as
    now) followed by `sheets_appeared`, no duplicates.
- `app/services/firestore.py` `changed_sheets` (`:322`): return early, with no reads, when
  `sheetPin` is `None`, or when `sheetPin` is `{}` and every `missing` list (`characters`,
  `locations`, `items`) is empty or absent (S5); otherwise the reads (character, object,
  background lists) are unchanged. Nothing else in the file
  changes; the message helper already takes any list of ids.
- Routes and refusals: no change.

### 5.2 Frontend

- `services/firestore/rc3Runs.ts` `rc3DirectionSheetChanges`: add the same appeared-sheet pass,
  after the pinned pass. It needs `missing` on the direction, `category`, `name`,
  `designSheetImageRef` on props and `matchedLocationId`, `angles[].imageRef` on backgrounds, so
  the direction `Pick<Rc3Direction, 'assetSources' | 'sheetPin'>` (in both
  `rc3DirectionSheetChanges` and `isRc3DirectionSheetsCurrent`) widens to add `'missing'`, and the
  prop and background `Pick<>` types and `Rc3SheetDocsLike` widen to those fields.
  `useRc3SheetDocs` already returns full docs. The pass walks `characters`, `items`, `locations`
  in that fixed order (S4 ordering), not `Object.keys(missing)`, and trims every tested string
  the way the backend `_text` does.
- `DirectionSection.tsx:324`: the label for an id with no `assetSources` entry is the id with its
  prefix removed (small pure helper, in `utils/direction.ts`).
- No translation change: the badge text and the "Without a sheet" list already exist.

### 5.3 Shared fixture

Extend `mithril-backend/tests/fixtures/rc3_sheet_pin_cases.json` with the cases of §6; both
pytest and vitest read it (#1000 D9), so R8 holds by construction.

---

## 6. Tests

Shared fixture cases (backend and frontend):
- missing character gets a sheet → `["CHAR:{ref}"]`; same for a place (via `matchedLocationId`)
  and an item (object prop named like the item).
- sheet doc exists but has no image → current. Background with image but no `matchedLocationId`
  → current (stays `unlinked`).
- `sheetPin: {}` with `missing.characters` filled and a sheet now → changed (S5); absent
  `sheetPin` with the same docs → current; `sheetPin: {}` with all `missing` lists empty →
  current.
- whitespace, one case per tested field: a prop `name`, `designSheetImageRef`, a background
  `matchedLocationId` or `angles[].imageRef` that is `" "` → current; a `name` or
  `matchedLocationId` with surrounding spaces around the ref → changed (trimmed like `_text`).
- `missing` absent, or `items` absent → no error, current.
- a pinned change and an appeared sheet together → both, in order, no duplicates.
- entity not in `missing` (script never uses it) with a new sheet → current (R5).

Backend (`mithril-backend/tests/`):
- `test_rc3_direction_core.py`: the fixture; `sheets_appeared`; **parity (R7):** for each doc
  set, build a direction from the docs before a sheet is added (`missing_before`) and again after
  (`missing_after`); assert `sheets_appeared(old direction, docs after)` equals the entries in
  `missing_before` but not in `missing_after`, mapped to asset ids. Include a doc set where the
  new sheet is for an entity the script never uses: the fresh build gains its asset, the parity
  side and `sheets_appeared` both stay empty.
- Routes (`test_rc3_direction_route`, `_storyboard_route`, `_video_route`): a direction with a
  newly drawn sheet is refused with `sheets_changed` and the message names the ref; direction
  edit refused the same way.

Frontend (Vitest):
- `rc3Runs.test.ts` reads the fixture. `direction.test.ts`, `storyboard.test.ts`, `video.test.ts`:
  a direction with an appeared sheet is not approvable / makes the storyboard and plan not
  startable. `DirectionSection.test.tsx`: badge shows the ref label. `useRc3Upstream.test.ts`:
  storyboard stale.

`npm run lint` (exit code), `npm run test`, backend `pytest`.

---

## 7. Risks and proof

| Risk | Mitigation / proof |
|---|---|
| The check and `build_assets` disagree, so a new direction is stale at once. | S3 shared helper + R7 parity test. |
| A PD who drew one sheet of several is blocked from using the old direction. | Intended (outcome 1). Direction is still readable; a sheet change never auto-starts (#1023 D3), so the PD finishes the sheets, then runs once. |
| Re-running Direction costs a model call, can change shots the PD reviewed, and drops the PD's shot edits (#996), although prompt 03 never sees the sheets (`direction_payload`) and only the code-built `assets`, `asset_ids`, `missing`, `sheetPin` actually change. | Accepted cost, kept consistent with a redrawn pinned sheet (#1000 D9). A no-model "relink sheets" action is rejected here (plan, Rejected alternatives) and can be its own issue. |
| Existing storyboards of runs with a non-empty `missing` flip to stale after deploy. | That is the bug. Sandbox only; the baseline below counts them first. |
| Extra reads for directions with `sheetPin: {}`. | None when `missing` is empty too (early return, S5); otherwise the same three list reads a pinned direction already costs. |
| Baseline | Read-only `mithril-backend/scripts/audit_rc3_missing_sheets.py`: per sandbox run and direction, the `missing` entries that now have a sheet, and the storyboards and frames built on that direction. Run before the code lands; run again after to see the same directions flagged. |
| Proof | Sandbox: run Direction with one character sheet missing; draw it; open `rc3-direction` and see the badge naming it; confirm the storyboard Generate button and `sheets_changed` refusal; run Direction again and see it current with the character in the frames. Repeat for a place and an item. |

---

## 8. Out of scope

As in the intent: computing `missing` live, auto-starting a direction after a sheet change
(#1023 D3), per-shot staleness (#1022 Phase 2). Also: an extra background angle other than
`medium` and prompt or reference edits (not pinned by design, #1000), a stronger warning on
frames drawn without a sheet (S8), and a glossary entity the script does not use (R5).

## 9. Open questions

- Rafi: does the baseline show directions flagged only by an extra background angle? If it does
  (S9), widen the pin in a follow-up; it does not change this spec.

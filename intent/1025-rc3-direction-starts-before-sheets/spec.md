# Spec: Script approval waits for the sheets Direction needs

- **Issue:** #1025 (child of #1022, next to #1023; cause of #1024's normal path)
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** draft
- **Date:** 2026-11-16

Sandbox only, behind the RC3 kill-switch (`isRc3Enabled` / `rc3_enabled`). No prompt change, no new
job type, no new field on any doc, no new gate. Only the `script_approval` auto-start changes; a
manual Direction start, and the storyboard and plan auto-starts, behave as today.

---

## 1. Summary

The script approval (`RunDetail.tsx` `handleApprove`) saves the approval, then POSTs to the
direction submit with `auto: {trigger: "script_approval"}` (`useRc3AutoStart`). The backend
already computes the direction's `missing` before it claims the auto-start lock
(`create_rc3_direction_job`, `services/firestore.py` ~2259 then ~2273). This spec adds one refusal
there: an auto submit whose `missing.characters` or `missing.locations` is non-empty is refused
with a new code `sheets_missing`, before the lock is claimed, so nothing starts and nothing is
used up. The page forecasts the same answer from the run's script and the live sheet docs, so the
approve control says which will happen, and the Direction step lists what to draw or link.

What the code showed:

1. **The backend has the answer before the lock.** `missing` is built at ~2259 from the same
   `build_assets` snapshot the direction would store; the lock claim follows at ~2273. A refusal
   between them leaves no lock doc, so a later manual start or a re-approval is not blocked.
2. **The page has the inputs for a forecast.** `run.script` (scenes' `location_ref`, beats'
   `actor_refs`) is on the page, and `useRc3SheetDocs` gives live props and backgrounds. The
   frontend `sheetExists` (`rc3Runs.ts:292`, #1024) is already held to the backend `sheet_exists`
   by fixture. It is module-private today.
3. **Refusal bodies.** `refusal_detail` returns an object `{code, message, jobId}` only for
   `AUTO_START_CODES` (`rc3_auto_start.py:66`); other refusals are a plain string, which the proxy
   passes through without a `code` (`autoStart.ts` `submitError`). `AUTO_START_CODES` is also used
   by the storyboard and plan routes' status mapping, so the new code must not join that tuple.
4. **The Direction step has no pre-direction view.** With no direction it shows
   `rc3_direction_none` and the run button (`DirectionSection.tsx:589`). The "Without a sheet" and
   `unlinked` lists exist only on a direction doc (`:339-348`).

---

## 2. Decisions

Intent D1-D3 carry over (characters and places only; a never-sheeted character means a manual
start; unlinked backgrounds listed apart, no name guessing). These are new.

| # | Decision | Why |
|---|---|---|
| S1 | **The backend decides; the page forecasts.** The page always sends the auto POST after a saved approval, as today. The backend refuses with `sheets_missing` when `missing.characters` or `missing.locations` is non-empty. | Fact 1. One authority; two tabs or a stale page cannot start a direction with missing sheets (intent constraint). |
| S2 | **Refuse before the lock claim.** The check sits after the existing script refusals and before `_claim_rc3_auto_start`. | Fact 1. No lock doc for a refused auto-start, so the manual start and later versions are unaffected. |
| S3 | **`sheets_missing` is 409 with an object body** `{code, message, jobId: null, missing: {characters, locations}}`, through `refusal_detail`, using its own constant (not `AUTO_START_CODES`). Manual submits never get it. | Fact 3. The page needs the code; the storyboard and plan routes must not change. |
| S4 | **To the PD it is not an error.** `useRc3AutoStart` returns `{started: false, reason: 'waiting', code: 'sheets_missing'}` and sets no `error`. `RunDetail` shows an amber status line naming the count and pointing to `rc3-sheets`. | Intent outcome 2: approval saved, nothing started, by design. |
| S5 | **Forecast = same test as the backend.** New exported `rc3MissingSheets(script, props, backgrounds) -> {characters, locations}` mirrors `missing_entities` (characters and places only, first-appearance order) on top of the existing `sheetExists`. Shared fixture, both sides. | Intent constraint; same drift risk as #1024 S3. |
| S6 | **Approve label** (`rc3ApproveLabel('script', {missingCount})`): `rc3_approve_and_start_direction` when the forecast is empty or the sheet docs are not loaded yet; otherwise `rc3_approve_needs_sheets` with `{count}`. | Intent outcome 3 (#1023 D2). Not-loaded fails open to today's label; S1 means the backend still decides. |
| S7 | **Direction step readiness block** when the run has no direction on its current `scriptDigest` and the forecast is non-empty: the missing characters and places, the project's unlinked backgrounds (image, no `matchedLocationId`) under their own heading, and a link to `rc3-sheets` (`getStageIdByKey`). The run button stays enabled. | Intent outcomes 2, 5 and D3. A direction on the current version already shows its own lists. |
| S8 | **Last sheet drawn starts nothing.** The block disappears when the forecast empties; the PD clicks the run button. | Intent outcome 4, #1023 D3. |
| S9 | **A forecast/backend mismatch is accepted.** If a sheet is drawn or deleted in another tab between render and click, the label may be wrong in either direction; the backend result stands and the page shows it (status line, or the new direction). | Rare; costs at most one cheap direction or one click. |

---

## 3. Requirements

- R1. An auto submit (`script_approval`) whose `missing.characters` or `missing.locations` would be
  non-empty is refused with `sheets_missing`; no job, no direction doc, no lock doc.
- R2. An auto submit with only `missing.items` non-empty starts a direction, as today (D1).
- R3. A manual submit with missing sheets starts a direction, as today (intent outcome 5).
- R4. After a `sheets_missing` refusal, a manual start on the same script version succeeds.
- R5. The approve control shows `rc3_approve_needs_sheets` with the count when the forecast is
  non-empty, and the #1023 label otherwise or while sheet docs load.
- R6. After an approval refused with `sheets_missing`, the approval is saved, no error shows, and
  the script page shows the waiting status.
- R7. The Direction step lists missing characters, missing places and unlinked backgrounds
  separately, with a link to `rc3-sheets`, while the run has no direction on its current version.
- R8. `rc3MissingSheets` and the backend `missing_entities` (characters, locations) agree on the
  shared fixture.
- R9. Storyboard and plan auto-starts, their routes and status codes are unchanged.
- R10. Runs, directions and lock docs made before this change load and behave as today.

---

## 4. Data

None. Reads the run's `script`, the project's prop and background docs, and the direction docs'
`scriptDigest`. No migration.

---

## 5. Design

### 5.1 Backend

- `app/core/rc3_direction.py`: `auto_start_blockers(missing) -> dict[str, list[str]]` returns
  `{characters, locations}` from a `missing_entities` result (items ignored, D1); empty lists = no
  blocker. Pure.
- `app/core/rc3_auto_start.py`: `WAITING_CODES = ("sheets_missing",)`; `refusal_detail` takes an
  optional `extra: dict` and returns an object for `AUTO_START_CODES + WAITING_CODES`.
  `AUTO_START_CODES` itself is unchanged (fact 3).
- `app/services/firestore.py` `create_rc3_direction_job`: after `missing` is built and before the
  lock claim, when `request.auto` and `auto_start_blockers(missing)` has any entry, raise
  `Rc3DirectionRefused("sheets_missing", ...)` carrying the blockers (S2). `Rc3DirectionRefused`
  gains an optional `missing` attribute.
- `app/api/routes/rc3_direction_jobs.py`: pass `refused.missing` to `refusal_detail`; status stays
  409 for every code but `run_not_found`.

### 5.2 Frontend

- `services/firestore/rc3Runs.ts`: export `rc3MissingSheets(script, props, backgrounds)` built on
  the existing `sheetExists`, and `rc3UnlinkedBackgrounds(backgrounds)` (image on any angle, no
  trimmed `matchedLocationId`, same test as `build_assets` `unlinked`).
- `src/app/api/rc3-script/orchestrator/autoStart.ts` `submitError`: pass `missing` through when
  present.
- `Rc3Script/utils/autoStart.ts`: `isWaitingAutoStartRefusal(code)`; `rc3ApproveLabel('script',
  {missingCount})` per S6.
- `Rc3Script/hooks/useRc3AutoStart.ts`: `sheets_missing` returns `reason: 'waiting'`, no `error`
  (S4); the result carries `missing`.
- `Rc3Script/components/RunDetail.tsx`: `useRc3SheetDocs(projectId)`; label from the forecast;
  after a `waiting` result, the amber status line (S4).
- `Rc3Script/components/DirectionSection.tsx`: the readiness block (S7) above the direction list.
- `public/translations.csv` (ko first) + `npm run i18n:generate`: `rc3_approve_needs_sheets`
  (`{count}`), `rc3_direction_waits_for_sheets` (`{count}`), `rc3_direction_sheets_needed`,
  `rc3_direction_link_backgrounds`, `rc3_direction_go_to_sheets`. Missing-character and
  missing-place list titles reuse `rc3_direction_missing_characters` / `_locations`.

### 5.3 Shared fixture

New `mithril-backend/tests/fixtures/rc3_missing_sheet_cases.json`: `{script, props, backgrounds,
expected: {characters, locations}}`. pytest checks `missing_entities(script, build_assets(...))`
characters and locations; vitest checks `rc3MissingSheets`. R8 holds by construction.

---

## 6. Tests

Shared fixture cases: no sheets; all sheets; a character sheet with no image; a background with an
image but no `matchedLocationId` (place missing, background unlinked); a background linked with an
image only on a non-`medium` angle (present); whitespace around a name or place id; a sheet for an
entity the script never uses (no effect); first-appearance order across scenes; an item missing
(not in the result).

Backend (`mithril-backend/tests/`):
- `test_rc3_direction_core.py`: fixture; `auto_start_blockers` ignores items.
- `test_rc3_auto_start_core.py`: `refusal_detail` object for `sheets_missing` with `missing`;
  `AUTO_START_CODES` unchanged.
- `test_rc3_direction_route.py`: auto submit with a missing character or place gets 409
  `sheets_missing` with the lists, and no job, direction or lock doc (R1); items only starts (R2);
  manual submit with missing starts (R3); manual after a refused auto starts (R4).
- `test_rc3_auto_start_stages.py` and the storyboard and plan route tests stay green unchanged (R9).

Frontend (Vitest):
- `rc3Runs.test.ts`: fixture for `rc3MissingSheets`; `rc3UnlinkedBackgrounds`.
- `autoStart.test.ts`: label cases (empty, count, not loaded); `isWaitingAutoStartRefusal`.
- `useRc3AutoStart.test.ts`: `sheets_missing` gives `waiting`, no `error`.
- proxy `routes.test.ts`: `missing` passed through.
- `RunDetail.test.tsx`: needs-sheets label; after a `waiting` result, status line and no error (R5, R6).
- `DirectionSection.test.tsx`: readiness block with three lists and link; hidden with a direction
  on the current version, and once the forecast is empty (R7, S8).

`npm run lint` (exit code), `npm run test`, `npm run i18n:generate -- --check`, backend `pytest`.

---

## 7. Risks and proof

| Risk | Mitigation / proof |
|---|---|
| Forecast and backend drift, so the label lies on every run. | S5 shared `sheetExists` + R8 fixture. |
| A project whose scripts always use an unsheeted extra never auto-starts. | Accepted (D2): one click, the button is on the Direction step. Baseline shows how often. |
| PD reads the waiting line as a failure. | Amber, not red; names the count and the next step (S4). |
| `sheets_missing` leaks into storyboard or plan handling. | Own constant (S3); R9 tests. |
| Baseline | Extend read-only `mithril-backend/scripts/audit_rc3_missing_sheets.py`: per sandbox run, directions with `autoStart.trigger == "script_approval"`, how many had non-empty `missing.characters`/`locations` at creation, and how many runs have a later direction on the same `scriptDigest`. Run before the code lands. |
| Proof | Sandbox: new run in a project missing a character sheet; approve; see the needs-sheets label before, the waiting line after, no direction job; Direction step lists the character and links to Sheets. Draw it; block disappears; nothing starts; click run; direction current with nothing missing. Repeat with all sheets present: approval starts Direction as #1023. Repeat with only an item missing: starts. |

---

## 8. Out of scope

As in the intent: auto-start on the last sheet (#1023 D3), moving the sheet snapshot to the
storyboard, a no-model relink (#1024), unlocking `rc3-sheets` before script approval. Also: a
"no sheet needed" mark or a second approve action (D2), and guessing a background's place from
its name (D3).

## 9. Open questions

- None for the product owner.

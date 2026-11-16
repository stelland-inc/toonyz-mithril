# Plan: Script approval waits for the sheets Direction needs

Source: intent/1025-rc3-direction-starts-before-sheets/intent.md, spec.md
Issue: #1025
Status: done (backend 54a3b2ae, frontend 42e9a9a4, sandbox-verified 2026-11-16)
Date: 2026-11-16

## Context

Since #1023, approving an RC3 script auto-starts Direction, but `rc3-sheets` is locked until that
approval, so every fresh run's direction has `missing` entries and (with #1024) goes stale as soon
as the PD draws them: two direction calls per run, PD shot edits lost. Fix: the backend refuses a
`script_approval` auto-start with `sheets_missing` while script characters or places have no
sheet; the page forecasts the same answer for the approve label and shows what to draw/link.
Sandbox only, RC3 kill-switch; no prompt, job type, field or gate change. Project types
`text-to-video-rc3`, `webnovel-trailer-rc3`; stages `rc3-script`, `rc3-sheets`, `rc3-direction`.

## Files that change

Backend

| File | Change | Req |
|------|--------|-----|
| `mithril-backend/scripts/audit_rc3_missing_sheets.py` | Add auto-start section: directions with `autoStart.trigger == "script_approval"`, how many had non-empty `missing.characters`/`locations`, runs with a later direction on the same `scriptDigest`. Read-only. | baseline |
| `mithril-backend/tests/fixtures/rc3_missing_sheet_cases.json` (new) | Shared cases `{script, props, backgrounds, expected: {characters, locations}}` (spec §6). | R8 |
| `mithril-backend/app/core/rc3_direction.py` | `auto_start_blockers(missing) -> {characters, locations}` (items ignored). | R1, R2 |
| `mithril-backend/app/core/rc3_auto_start.py` | `WAITING_CODES = ("sheets_missing",)`; `refusal_detail(..., extra=None)` returns object for `AUTO_START_CODES + WAITING_CODES`. `AUTO_START_CODES` unchanged. | R1, R9 |
| `mithril-backend/app/services/firestore.py` | `Rc3DirectionRefused` gains optional `missing`; `create_rc3_direction_job` raises `sheets_missing` when `request.auto` and blockers exist, after `missing` (~2259) and before `_claim_rc3_auto_start` (~2273). | R1–R4 |
| `mithril-backend/app/api/routes/rc3_direction_jobs.py` | Pass `refused.missing` as `extra` to `refusal_detail`. | R1 |
| `mithril-backend/tests/test_rc3_direction_core.py`, `test_rc3_auto_start_core.py`, `test_rc3_direction_route.py` | Fixture, blockers, detail, route cases. | R1–R4, R8, R9 |

Frontend

| File | Change | Req |
|------|--------|-----|
| `src/components/Mithril/services/firestore/rc3Runs.ts` | Export `rc3MissingSheets(script, props, backgrounds)` on the existing private `sheetExists`; parses `Rc3Run.script` (`Record<string, unknown>`) defensively. Export `rc3UnlinkedBackgrounds(backgrounds)`. | R7, R8 |
| `src/app/api/rc3-script/orchestrator/autoStart.ts` | `submitError` passes `missing` through. | R6 |
| `src/components/Mithril/Rc3Script/utils/autoStart.ts` | `isWaitingAutoStartRefusal(code)`; `rc3ApproveLabel('script', {missingCount})` (S6). | R5 |
| `src/components/Mithril/Rc3Script/hooks/useRc3AutoStart.ts` | `sheets_missing` → `{started:false, reason:'waiting', code, missing}`, no `error`. | R6 |
| `src/components/Mithril/Rc3Script/components/RunDetail.tsx` | `useRc3SheetDocs(projectId)`; forecast label; amber waiting line after a `waiting` result (text only, no link: RunDetail has no stage nav). | R5, R6 |
| `src/components/Mithril/Rc3Script/components/DirectionSection.tsx` | Readiness block (missing characters, places, unlinked backgrounds) when no direction on current `scriptDigest` and forecast non-empty; optional `onGoToSheets` prop renders the link. | R7 |
| `src/components/Mithril/Rc3Script/steps/Rc3DirectionStep.tsx` | Pass `onGoToSheets={() => step.goToStage(step.stageIdOf('rc3-sheets'))}`. | R7 |
| `public/translations.csv` + `src/lib/i18n/translations.generated.ts` | 5 keys, ko first: `rc3_approve_needs_sheets`, `rc3_direction_waits_for_sheets`, `rc3_direction_sheets_needed`, `rc3_direction_link_backgrounds`, `rc3_direction_go_to_sheets`. | R5–R7 |
| Tests: `rc3Runs.test.ts`, `autoStart.test.ts`, `useRc3AutoStart.test.ts`, `src/app/api/rc3-direction/orchestrator/routes.test.ts`, `RunDetail.test.tsx`, `DirectionSection.test.tsx`, `Rc3Steps.test.tsx` | Cases per spec §6. | R5–R8 |

Untouched: storyboard/plan routes and auto-starts, `AUTO_START_CODES`, prompts, `job.py` request models.

## Order of work

1. Baseline: extend `audit_rc3_missing_sheets.py`, run on sandbox (`--env-file sandbox/.env`), save numbers under Proof. Done when it prints the auto-start counts.
2. Shared fixture + backend pytest asserting `missing_entities(script, build_assets(...).assets)` characters/locations equal `expected` (R8, backend half). No source change. Done when pytest green.
3. Backend core: `auto_start_blockers`, `WAITING_CODES`, `refusal_detail(extra)` + unit tests (R1, R2, R9). Done when `test_rc3_direction_core.py`, `test_rc3_auto_start_core.py` green and `AUTO_START_CODES` assertion holds.
4. Backend service + route: refusal before lock claim, `missing` on the exception, route passes it (R1–R4). Done when route tests show 409 `sheets_missing` with lists and no job/direction/lock doc; items-only and manual submits start; manual after refused auto starts; full rc3 `pytest` green (R9).
5. Frontend pure: export `rc3MissingSheets`, `rc3UnlinkedBackgrounds`; vitest reads the fixture (R8). Done when `rc3Runs.test.ts` green, `npx tsc --noEmit` 0.
6. Frontend contract: proxy `submitError` `missing`; `isWaitingAutoStartRefusal`; label helper; hook `waiting` (R5, R6). Done when `autoStart.test.ts`, `useRc3AutoStart.test.ts`, proxy `routes.test.ts` green, tsc 0.
7. i18n keys in CSV (ko first) + `npm run i18n:generate`. Done when `npm run i18n:check` and `i18n:generate -- --check` pass.
8. UI: `RunDetail` label + waiting line; `DirectionSection` readiness block; `Rc3DirectionStep` link (R5–R7). Done when `RunDetail.test.tsx`, `DirectionSection.test.tsx`, `Rc3Steps.test.tsx` green, `npm run test` green, `npm run lint` exit 0.
9. Sandbox proof by Rafi (all R), see Proof. Deploy backend first (new frontend + old backend = label says "needs sheets" but Direction still auto-starts; old frontend + new backend = refusal shows as red `submit_failed`-style error, no harm).

## Risks

| Risk | Why it matters | Mitigation |
|------|----------------|------------|
| **Riskiest: step 4, refusal placement in `create_rc3_direction_job`.** | Placed after the lock claim, a refused auto-start leaves a lock doc and blocks the version's later auto path; placed before script refusals, it masks `script_not_approved`. | Insert between `missing` and `_claim_rc3_auto_start`; route test asserts no lock doc. |
| Forecast drifts from backend. | Label lies every run. | Reuse `sheetExists` (already fixture-held, #1024) + new fixture both sides. |
| `Rc3Run.script` is `Record<string, unknown>`. | Bad shape crashes the page. | Defensive parse; fixture case with malformed scenes → empty result. |
| `sheets_missing` leaks into storyboard/plan routes. | Changes their status mapping. | Own `WAITING_CODES`; `AUTO_START_CODES` assertion; untouched tests stay green. |
| Old frontend, new backend window. | PD sees an error on approval. | Backend first, frontend right after; sandbox only. |

## Rejected alternatives

- Page skips the auto POST when forecast is non-empty: two tabs / stale page could still start one; backend must hold the rule anyway (intent constraint).
- Add `sheets_missing` to `AUTO_START_CODES`: storyboard/plan routes use that tuple for status mapping.
- Pre-flight endpoint for the label: extra round trip; the page already has script and sheet docs.
- Gate the behavior: no risk to old runs (no lock or doc written on refusal); RC3 kill-switch covers it.

## Proof

- R1: `test_rc3_direction_route.py` 409 `sheets_missing` with lists, no job/direction/lock doc.
- R2: same file, items-only starts.
- R3, R4: same file, manual start with missing; manual after refused auto.
- R5: `autoStart.test.ts` label cases; `RunDetail.test.tsx` needs-sheets label, #1023 label while loading.
- R6: `useRc3AutoStart.test.ts` waiting/no error; `RunDetail.test.tsx` waiting line; proxy `routes.test.ts`.
- R7: `DirectionSection.test.tsx` three lists + link; hidden with a current-version direction and on empty forecast; `Rc3Steps.test.tsx` link target `rc3-sheets`.
- R8: one fixture, pytest + `rc3Runs.test.ts`.
- R9: `test_rc3_auto_start_core.py` `AUTO_START_CODES` unchanged; `test_rc3_auto_start_stages.py` and storyboard/plan route tests green unchanged.
- R10: old-doc fixtures (no `missing`, no `autoStart`) in route and DirectionSection tests.
- Gates: `npm run lint` (exit code), `npm run test`, `npm run i18n:generate -- --check`, `npx tsc --noEmit`, backend `pytest`.
- Baseline numbers (step 1, sandbox 2026-11-16): 32 runs, 21 directions; 4 with `autoStart.trigger == script_approval`, 3 of those with non-empty `missing.characters`/`locations`, 2 of those followed by a later direction on the same `scriptDigest` (2 runs).
- Baseline (step 1): no threshold. After deploy: re-run; no new `script_approval` direction with non-empty `missing.characters`/`locations`.
- Sandbox (step 9): project missing a character sheet → approve shows needs-sheets label, then waiting line, no direction job; Direction step lists it with Sheets link; draw it → block gone, nothing starts; click run → direction current, nothing missing. All sheets present → approval auto-starts. Only an item missing → auto-starts.

## Out of scope

As in intent and spec §8: auto-start on last sheet (#1023 D3), moving the sheet snapshot to the storyboard, no-model relink (#1024), unlocking `rc3-sheets` early, "no sheet needed" mark or second approve action (D2), guessing a background's place by name (D3). Also: a Sheets link on the script page's waiting line (RunDetail has no stage navigation; text only).

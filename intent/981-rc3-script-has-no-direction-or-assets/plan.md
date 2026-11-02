# Plan: Run RC3 direction on the approved script, link shots to the project's sheets, and approve it

Source: intent/981-rc3-script-has-no-direction-or-assets/intent.md, spec.md
Issue: #981 (child 2 of epic #979)
Status: accepted
Date: 2026-10-29
Branch: `rc3-test` (additive only)

## Context
Child 1 (#980) ends with an approved RC3 script on `projects/{id}/rc3Runs/{runId}`. This child
runs RC3 prompt 03 (direction) on it, builds an RC3 asset list from the project's character
props and backgrounds, overwrites each shot's `asset_ids` from it, checks with the package's
`direction` schema + `check_direction`, shows the shots on the RC3 Script page, and lets the PD
approve. Spec D1–D6 confirmed 2026-10-29: run's model; new job `RC3_DIRECTION`; subcollection
`directions`; asset snapshot from sheets; server-linked `asset_ids`; section on existing page.
Accepted by Rafi 2026-10-29.

## Files that change

**Backend** (`mithril-backend/`)

| File | Change | Req |
|---|---|---|
| `app/workers/handlers/rc3_calls.py` (new) | `_call_stage`, recorder and `_thinking_budget_for` moved out of `rc3_script_generation.py`; recorder takes an `update` callable + S3 prefix so it can write a run or a direction doc | R3, R5, R10 |
| `app/workers/handlers/rc3_script_generation.py` | import from `rc3_calls`; behavior unchanged | R11 |
| `app/core/rc3_direction.py` (new) | pure: `build_assets(props, backgrounds)` → `{assets, assetSources, unused, unlinked}`; `link_asset_ids(direction, script, assets)`; `missing_entities(script, assets)`; `run_check_direction(direction, script, assets)`; `direction_payload(run)` (R4 input) | R4, R6, R7 |
| `app/prompts/rc3_templates.py` | `ACTIVE_RC3_DIRECTION_PROMPT` (`rc3_direction`, `v1`, `_hash_extra=(COMMON_TEXT, DIRECTION_TEXT)`) | R3 |
| `app/prompts/registry.py`, `prompts.lock.json` | register + lock (new entry only) | R3 |
| `app/models/job.py` | `JobType.RC3_DIRECTION`; `rc3_run_id` job field; `Rc3DirectionJobSubmitRequest` (`project_id`, `run_id`) + status response | R1, R2 |
| `app/services/firestore.py` | `create_rc3_direction_job` (reads run, refuses unless `approval.scriptDigest == views.scriptDigest`, reads sheets, builds assets, creates direction doc `running`); `Rc3RunService`: `get_run`, `create_direction`, `update_direction` (refuses `approval`), `list_character_props`, `list_backgrounds` (read only) | R1, R2, R9, R11 |
| `app/api/routes/rc3_direction_jobs.py` (new) + `routes/__init__.py` + `main.py` | `/api/v1/rc3-direction-jobs/{submit,status,cancel}`, copied from `rc3_script_jobs.py`; unapproved script → 409 | R1 |
| `app/workers/tasks.py` | `process_rc3_direction_job` | R2 |
| `app/workers/handlers/rc3_direction_generation.py` (new) | orchestration only: read run + direction doc → 03 call on `run.model` → on `ready`: link, check, digest → write direction doc; `blocked`/`review` stored with issues; no credits | R2–R6, R10 |
| tests (new): `test_rc3_direction_core.py`, `test_rc3_direction_handler.py`, `test_rc3_direction_route.py`; `test_rc3_templates.py` extended | see Proof | all |

**Frontend** (`src/`)

| File | Change | Req |
|---|---|---|
| `components/Mithril/services/firestore/types.ts` | `Rc3Asset`, `Rc3AssetSource`, `Rc3Shot`, `Rc3Direction` (reuse `Rc3Issue`, `Rc3Call`, `Rc3Approval` shape with `directionDigest`) | R7–R9 |
| `components/Mithril/services/firestore/rc3Runs.ts` | `toRc3Direction`, `subscribeToRc3Directions(projectId, runId)`, `isRc3DirectionApproved`, `markRc3DirectionApproved` (same `merge: true` one-key pattern as `markRc3ScriptApproved`) | R9 |
| `components/Mithril/services/firestore/jobQueue.ts` | add `'rc3_direction'` to `JobType` | R2 |
| `app/api/rc3-direction/orchestrator/{submit,status,cancel}/route.ts` (new) | proxies reusing `app/api/rc3-script/orchestrator/adminSession.ts` (admin → else 403) | R1 |
| `components/Mithril/Rc3Script/hooks/useRc3DirectionOrchestrator.ts` (new) | standard hook: `initialSnapshotRef`, `processedJobIdsRef`, `pendingUpdates`, `clearPendingUpdates`, reset on `projectId`/`runId` | R2 |
| `components/Mithril/Rc3Script/components/DirectionSection.tsx` (new) | under an approved run: Run, direction list, status/model/issues/`checkErrors`, missing/unused/unlinked sheets, shot table, Approve, raw call links | R1, R5–R10 |
| `components/Mithril/Rc3Script/components/RunDetail.tsx` | render `DirectionSection` when `isRc3ScriptApproved(run)` | R1 |
| `public/translations.csv` + `src/lib/i18n/translations.generated.ts` | new keys, ko + en | R8 |
| tests: `rc3Runs.test.ts` (extended), `routes.test.ts` for rc3-direction, `useRc3DirectionOrchestrator.test.ts`, `DirectionSection.test.tsx` | see Proof | R1, R7–R9 |

No stage, `projectTypes.ts` or `Mithril.tsx` change (D6).

## Order of work
Each step its own commit, tree green. Backend first (additive contract).

1. **Extract shared call helper** (R3, R5, R10). Move `_call_stage`, recorder, `_thinking_budget_for`, `SUPPORTED_PROVIDERS`, `MAX_OUTPUT_TOKENS`, `GEMINI_SCHEMA_FORMAT` to `rc3_calls.py`; recorder gets `update` callable + `s3_prefix`. Done when: `pytest tests/test_rc3_script_handler.py` passes unchanged (patch targets updated only).
2. **Pure core** `app/core/rc3_direction.py` (R4, R6, R7; D4, D5). Done when: `pytest tests/test_rc3_direction_core.py` passes — character + variant asset, object skipped, prop without sheet image skipped, duplicate place → lowest `partIndex` then `name` + others in `unused`, background without `matchedLocationId` in `unlinked`; linking order beat actors → acting actors → scene background, de-duplicated, auxiliary shot (`primary_beat_ids=[]`) gets acting + background; missing lists; package `script_fixture.json` + `direction_fixture.json` pass `check_direction` after linking with a matching asset list, and an unknown asset still fails; assets validate against `assets.schema.json` payload.
3. **Template** (R3). Add `rc3_direction` v1, register, `python -m scripts.prompts lock`. Done when: `pytest tests/test_rc3_templates.py tests/test_prompt_lockfile.py tests/test_prompt_version_guard.py` passes and `python -m scripts.prompts check` is clean.
4. **Backend job** (R1, R2, R4–R6, R9–R11). Enum + models; Firestore service methods; route + registration; task; handler. Done when: `pytest tests/test_rc3_direction_handler.py tests/test_rc3_direction_route.py` passes (fake provider: ready → linked + checked + digest; review and blocked stored with issues; schema failure → `failed`, raw reply in S3; model = `run.model`; unapproved / stale approval refused at submit; `update_direction` refuses `approval`), and full `pytest` green.
5. **Frontend data layer** (R2, R9). Types, `rc3Runs.ts` additions, `JobType`. Done when: `npx tsc --noEmit` clean, `rc3Runs.test.ts` passes (approval stores digest/approver/time; stale approval not counted; new direction `approval: null`).
6. **Proxies** (R1). Done when: route test returns 403 for non-admin, forwards with `X-Internal-Secret` for admin.
7. **Hook** (R2). Done when: hook test covers initial-snapshot queueing and re-tracking an in-flight job after remount, and reset on `runId` change.
8. **Direction section + copy** (R1, R5–R10). Done when: `npx tsc --noEmit`, `npm run lint` exit code 0, `npm run test`, `npm run i18n:generate -- --check` pass; `DirectionSection.test.tsx` shows no Run button for an unapproved run, shot table renders beats + linked assets, Approve hidden once approved.
9. **Sandbox end-to-end** (intent measurement). Deploy `rc3-test` backend then frontend to sandbox; one 03 run on child 1's approved script (needs child 1 step 11 done first). **Paid; needs go-ahead.** Done when: direction ends `ready`, full schema valid, `check_direction` clean, shots + missing sheets shown, approval recorded; any `blocked` / `review` / `failed` kept and reported.

## Risks

| Risk | Why it matters | Mitigation |
|---|---|---|
| **Riskiest: 03 reply fails schema or `check_direction` (`BEAT_COVERAGE_OR_ORDER`)** on a real model | First live 03 call is step 9; no probe | Schema failure = `failed` with raw call in S3; check errors shown, not fixed; same fallback switch as child 1 (`GEMINI_SCHEMA_FORMAT`) |
| Step 9 blocked on child 1 step 11 (no approved script on sandbox yet) | Can't measure | Run child 1 step 11 first; one paid go-ahead can cover both |
| Step 1 refactor breaks child 1 | Child 1 not yet measured live | Pure move; child 1 handler test unchanged except patch paths |
| Prop `name` ≠ glossary ID (renamed, or 01 invents IDs) | Nothing links | `missing` lists it; admin fixes sheets on B |
| Backgrounds without `matchedLocationId` on the copy | No background asset | `unlinked` list; re-save in BgSheet resolves it |
| Direction doc size (30+ shots, assets) | 1 MiB limit | Raw calls in S3; doc holds payload only (~tens of KB) |
| Approval written client-side | No `firestore.rules` | Same as child 1; backend re-checks script approval; admin-only page |

## Rejected alternatives
- **Give 03 the asset list** — changes RC3's input table; intent answer: server links.
- **Third call in child 1's job** — 03 must wait for a human approval.
- **Direction fields on the run doc** — loses earlier directions on rerun, mixes two approvals in one doc.
- **New `rc3-direction` stage** — stage ID + stepper churn for one section on an admin page.
- **Copy `_call_stage` into the new handler** — two copies of the schema/fallback switch drift; extract instead (step 1).
- **Match backgrounds by `name`** — names are user-renameable; spec says don't guess.

## Proof
- R1: `test_rc3_direction_route.py` (409 unapproved/stale); proxy `routes.test.ts` (403 non-admin); `DirectionSection.test.tsx` (no Run button unapproved).
- R2: handler test — model = `run.model`, recorded on direction; hook test.
- R3: `test_rc3_templates.py` — system text = `00_common` + `03_direction` once; hash moves with file bytes; lock check clean.
- R4: core test `direction_payload` keys exactly `brief, script, story_view, StoryPack, preset_candidates` with `preset_candidates == []`.
- R5: handler test — invalid reply → `failed`, errors stored, no shots; blocked/review stored with issues.
- R6: core + handler test — model's `asset_ids` replaced; `check_direction` run with snapshot IDs.
- R7: core test — missing characters / locations.
- R8: `DirectionSection.test.tsx` — shot table fields and linked asset names.
- R9: `rc3Runs.test.ts` — approval digest/approver/time; stale not counted.
- R10: handler test — S3 key under `rc3/{projectId}/{runId}/direction/{directionId}/` recorded in `calls`.
- R11: `git diff` touches no Direction Analysis / PropDesigner / BgSheet / `copyProject` code; existing suites green; `test_rc3_script_handler.py` green after step 1.
- Lint: `npm run lint` exit code 0; `npm run i18n:generate -- --check`.
- Measurement: step 9 run recorded in this plan. No baseline (03 never ran on a real LLM).

## Out of scope
- RC3 04, making sheets from RC3, objects as assets, costume/age/injury states.
- Storyboard and video (children 3, 4); `design_origin` final value (PD, needed in child 3; `test_design` meanwhile).
- Editing shots on the page; presets; audio; production hardening; credits; OpenAI.

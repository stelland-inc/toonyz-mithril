# Plan: Run RC3 storyboard on the approved direction, draw one first frame per shot, and approve each

Source: intent/982-rc3-shots-have-no-first-frame/intent.md, spec.md
Issue: #982 (child 3 of epic #979)
Status: accepted
Date: 2026-10-29
Branch: `rc3-test` (additive only)

## Context
Child 2 (#981) ends with an approved RC3 direction (`rc3Runs/{runId}/directions/{directionId}`:
shots with server-linked `asset_ids`, `assets` snapshot, `assetSources` with sheet `imageRef`s,
`directionDigest`, page-written `approval`). This child runs RC3 prompt 05 on it, checks the
frames against the shots (the package has no storyboard check), draws one first frame per shot
with A's Gemini image path, and lets the PD approve each shot, with single-shot redraw. Spec
D1–D11 confirmed 2026-10-29. Accepted by Rafi 2026-10-29.

## Files that change

**Backend** (`mithril-backend/`)

| File | Change | Req |
|---|---|---|
| `app/core/rc3_storyboard.py` (new) | pure: `storyboard_payload(run, direction_doc, profile)`; `image_provider_profile(aspect)` (D2, from `GEMINI_IMAGE_CONSTRAINTS`); `check_frames(storyboard, direction, limit)` → `FRAME_COVERAGE_OR_ORDER` / `FRAME_ASSET_NOT_IN_SHOT` / `REFERENCE_LIMIT`; `frame_request(frame, asset_sources)` → prompt + references (D7); `resolve_image_settings(image_gen, project, brief)` (style/aspect + source, D7); `missing_for_shot(shot, script, assets)` (D8); `storyboard_digest` | R4, R6, R7, R8, R12 |
| `app/prompts/rc3_templates.py` | `ACTIVE_RC3_STORYBOARD_PROMPT` (`rc3_storyboard`, `v1`, `_hash_extra=(COMMON_TEXT, STORYBOARD_TEXT)`) | R3 |
| `app/prompts/registry.py`, `prompts.lock.json` | register + lock (new entry only) | R3 |
| `app/models/job.py` | `JobType.RC3_STORYBOARD`, `JobType.RC3_FRAME`; job fields `rc3_direction_id`, `rc3_storyboard_id`, `rc3_shot_id`; `Rc3StoryboardJobSubmitRequest` (`project_id`, `run_id`, `direction_id`), `Rc3FrameJobSubmitRequest` (+ `storyboard_id`, `shot_id`) + status responses | R1, R2, R9 |
| `app/services/firestore.py` | `create_rc3_storyboard_job` (refuses unless `approval.directionDigest == directionDigest`; reads `imageGen/settings` + project doc; creates storyboard doc `running` with `imageSettings`, `providerProfile`); `create_rc3_frame_job` (refuses unless storyboard `ready`, `checkErrors == []`, shot present, frame not `drawing`); `Rc3RunService`: `create/get/update_storyboard`, `create/get/update_frame`, `list_frames` (all writers refuse `approval`), `get_image_gen_settings`, `get_project` (read only) | R1, R7, R9, R10, R13 |
| `app/api/routes/rc3_storyboard_jobs.py`, `app/api/routes/rc3_frame_jobs.py` (new) + `routes/__init__.py` + `main.py` | `/api/v1/rc3-storyboard-jobs/{submit,status,cancel}`, `/api/v1/rc3-frame-jobs/{submit,status,cancel}`, copied from `rc3_direction_jobs.py`; refusals → 409 | R1, R9 |
| `app/workers/tasks.py` | `process_rc3_storyboard_job`, `process_rc3_frame_job` | R2, R7 |
| `app/workers/handlers/rc3_storyboard_generation.py` (new) | orchestration: read run + direction + storyboard doc → 05 via `rc3_calls.call_stage` on `run.model` → on `ready`: `check_frames`, digest, write → if clean: create frame docs `queued` (with `missing`) and `.kiq` one `RC3_FRAME` per shot; `blocked`/`review`/errors: write, enqueue nothing | R2–R7, R11 |
| `app/workers/handlers/rc3_frame_generation.py` (new) | orchestration: read storyboard + frame + direction `assetSources` → `download_image` each reference (fail frame naming the asset on fetch error) → `gemini_image_provider.generate_image` (`ImageGenerateRequest` with labels, roles only under `image_reference_roles_enabled`) → `repair_image_to_aspect_ratio` → `upload_image` to `rc3/{p}/{r}/storyboard/{s}/frames/{shot}/{jobId}.png` → write frame (`imageKey`, push old to `history`, `costUsd` from `get_credit_cost("image", "gemini")`, `latencyMs`); no credit deduction | R7, R9, R11, R12 |
| tests (new): `test_rc3_storyboard_core.py`, `test_rc3_storyboard_handler.py`, `test_rc3_frame_handler.py`, `test_rc3_storyboard_route.py` (both routes); `test_rc3_templates.py` extended | see Proof | all |

`app/services/credits.py` is not touched (it has unrelated uncommitted edits in the tree).

**Frontend** (`src/`)

| File | Change | Req |
|---|---|---|
| `components/Mithril/services/firestore/types.ts` | `Rc3Frame`, `Rc3FrameReference`, `Rc3FrameApproval`, `Rc3Storyboard`, `Rc3ImageSettings` (reuse `Rc3Issue`, `Rc3Call`) | R8–R10 |
| `components/Mithril/services/firestore/rc3Runs.ts` | `toRc3Storyboard`, `toRc3Frame`, `subscribeToRc3Storyboards(projectId, runId, directionId)`, `subscribeToRc3Frames(…, storyboardId)` (ordered by `order`), `isRc3FrameApproved` (imageKey + storyboardDigest match), `isRc3StoryboardApproved(storyboard, frames)`, `markRc3FrameApproved` (`merge: true`, one key) | R9, R10 |
| `components/Mithril/services/firestore/jobQueue.ts` | `'rc3_storyboard'`, `'rc3_frame'` in `JobType`; job subscriptions like child 2's | R2, R7 |
| `app/api/rc3-storyboard/orchestrator/{submit,status,cancel}/route.ts`, `app/api/rc3-frame/orchestrator/{submit,status,cancel}/route.ts` (new) | proxies reusing `app/api/rc3-script/orchestrator/adminSession.ts` | R1, R9 |
| `components/Mithril/Rc3Script/hooks/useRc3StoryboardOrchestrator.ts`, `useRc3FrameOrchestrator.ts` (new) | standard hook: `initialSnapshotRef`, `processedJobIdsRef`, `pendingUpdates`, `clearPendingUpdates`, reset on `projectId`/`runId`/`directionId` | R2, R9 |
| `components/Mithril/Rc3Script/components/StoryboardSection.tsx` (new) | under an approved direction: Run, storyboard list, status/model/image settings (+ source)/issues/`checkErrors`/raw call link; shot grid: image or status/error, shot ID, beats text, start state, visual instruction, sheets used, missing sheets, Redraw, Approve; "storyboard approved" | R1, R5, R6, R8–R11 |
| `components/Mithril/Rc3Script/components/DirectionSection.tsx` | render `StoryboardSection` when `isRc3DirectionApproved(direction)` | R1 |
| `public/translations.csv` + `src/lib/i18n/translations.generated.ts` | new keys, ko + en | R8 |
| tests: `rc3Runs.test.ts` (extended), `routes.test.ts` for rc3-storyboard + rc3-frame, both hook tests, `StoryboardSection.test.tsx`, `DirectionSection.test.tsx` (extended) | see Proof | R1, R8–R10 |

No stage, `projectTypes.ts`, ImageGenerator, image job or `copyProject` change (D11, R13).

## Order of work
Each step its own commit, tree green. Backend first (additive contract).

1. **Pure core** `app/core/rc3_storyboard.py` (R4, R6, R7, R8, R12; D2, D6–D8). Done when: `pytest tests/test_rc3_storyboard_core.py` passes — payload keys exactly `script, direction, assets, brief, provider_profile`, brief unchanged; profile `verified: true`, `reference_limit: 10`; check: clean on a frame per shot in order, codes on missing shot / reordered / duplicate / asset outside shot / 11 refs; prompt = `start_state\n\nvisual_instruction`, references in `asset_ids` order with `name` + role from `sheetType`; settings fallbacks imageGen → brief style, imageGen → project → `16:9`, each with source; missing-per-shot from beats' `actor_refs` + scene `location_ref`; payload validates against `storyboard.schema.json` on a ready fixture.
2. **Template** (R3). `rc3_storyboard` v1, register, `python -m scripts.prompts lock`. Done when: `pytest tests/test_rc3_templates.py tests/test_prompt_lockfile.py tests/test_prompt_version_guard.py` passes and `python -m scripts.prompts check` is clean.
3. **Storyboard job** (R1–R6, R11, R13). Enums + models; storyboard service methods; route; task; handler. Done when: `pytest tests/test_rc3_storyboard_handler.py tests/test_rc3_storyboard_route.py` passes (fake provider + fake `.kiq`: ready + clean → N frame docs `queued` + N enqueues; review / blocked / check error → none; schema failure → `failed`, raw in S3; model = `run.model`; unapproved / stale direction approval → 409; writers refuse `approval`).
4. **Frame job** (R7, R9, R12). Frame model/route/task/handler. Done when: `pytest tests/test_rc3_frame_handler.py tests/test_rc3_storyboard_route.py` passes (fake image provider + S3: draw → `done`, `imageKey`, cost, references recorded; redraw → old key in `history`, new key; reference fetch failure → `failed` naming asset; refused when storyboard not ready/clean, shot unknown, or frame `drawing`; no-sheet entity drawn without + `missing` kept), and full `pytest` green (known unrelated `test_id_converter_s3_895.py` failures noted).
5. **Frontend data layer** (R9, R10). Types, `rc3Runs.ts`, `JobType`. Done when: `npx tsc --noEmit` clean; `rc3Runs.test.ts`: approval stores imageKey/digest/approver/time; redraw (new imageKey) → not approved; storyboard approved only when every frame is.
6. **Proxies** (R1, R9). Done when: route tests 403 non-admin, forward with `X-Internal-Secret` for admin, both routes.
7. **Hooks** (R2, R9). Done when: hook tests cover initial-snapshot queueing, re-tracking in-flight jobs after remount, reset on `directionId` change.
8. **Storyboard section + copy** (R1, R5, R6, R8–R11). Done when: `npx tsc --noEmit`, `npm run lint` exit code 0, `npm run test`, `npm run i18n:generate -- --check` pass; `StoryboardSection.test.tsx`: no section under unapproved direction, issues/check errors shown without grid, grid fields + missing sheets, Redraw calls frame submit, Approve hidden once approved and back after redraw, "storyboard approved" when all approved.
9. **Sandbox end-to-end** (intent measurement). Deploy backend then frontend to sandbox; one 05 run on child 2's approved direction (needs child 1 step 11 + child 2 step 9 first). **Paid; needs go-ahead.** Done when: storyboard `ready`, schema valid, frame check clean, every shot has an image, one redraw exercised, PD approvals recorded; prompt lengths, cost and time per frame recorded; any `blocked` / `review` / `failed` kept and reported.

## Risks

| Risk | Why it matters | Mitigation |
|---|---|---|
| **Riskiest: 05 on a real model** — `blocked` on the brief's unverified profile, schema failure, or frames that miss/reorder shots | First live 05 call is step 9; no probe | Raw call in S3; `failed` / issues / check errors shown; nothing drawn; spec revisited, prompt never edited |
| Gemini image 400 on long Korean `visual_instruction` | Frames fail | Frame records prompt length + provider error; redraw one shot; no rewriting of 05 text |
| Fan-out of 15–25 frame jobs at once | Gemini rate limit | Provider's `_GEMINI_SEMAPHORE` + `distributed_rate_limit` already apply; failed frame redraws alone |
| Step 9 chained behind child 1 step 11 and child 2 step 9 | Can't measure alone | One paid go-ahead can cover all three runs |
| Redraw racing a running draw on the same shot | Two images, one key lost | Submit refuses while frame `drawing` |
| Approval written client-side | No `firestore.rules` | Same as children 1-2; backend re-checks direction approval and storyboard state; admin page |
| Doc depth `projects/…/frames/{shotId}` (8 levels) | Firestore allows 100 | None needed |
| `credits.py` has unrelated uncommitted edits | Accidental commit | Plan never edits it; stage files by path |

## Rejected alternatives
- **Reuse the image job (`ImageJobSubmitRequest`)** — it writes A's `imageGen/settings/frames` docs keyed by scene/clip; RC3 shots have neither.
- **One job draws every frame** — redraw needs a per-shot job anyway; one failure would stall the set.
- **Frames as a map on the storyboard doc** — parallel frame jobs would race on one doc.
- **Override `brief.provider_profile` in 05's payload** — user chose the separate key (D2).
- **Admin "Draw all" click** — user chose auto on clean ready (D4).
- **Backend clears approval on redraw** — breaks the "backend never writes approval" rule; pinning to `imageKey` does it instead.
- **New `rc3-storyboard` stage** — stage ID + stepper churn for one admin section.

## Proof
- R1: `test_rc3_storyboard_route.py` (409 unapproved/stale direction); proxy `routes.test.ts` (403); `StoryboardSection.test.tsx` / `DirectionSection.test.tsx` (no section unapproved).
- R2: storyboard handler test — model = `run.model`, recorded; hook test.
- R3: `test_rc3_templates.py` — system = `00_common` + `05_storyboard` once; hash follows file bytes; lock check clean.
- R4: core test — payload keys and unchanged brief.
- R5: storyboard handler test — invalid reply `failed`, no frames; blocked/review with issues, no frames.
- R6: core + handler test — check codes; errors block enqueue.
- R7: handler tests — N frame jobs on clean ready; frame doc fields recorded.
- R8: `StoryboardSection.test.tsx` — grid fields, sheets, missing sheets.
- R9: frame handler test (history, new key, refusals); `rc3Runs.test.ts` (approval stops counting after redraw).
- R10: `rc3Runs.test.ts` + section test — per-shot approve, storyboard approved when all.
- R11: handler tests — S3 keys under `rc3/{p}/{r}/storyboard/{s}/` recorded.
- R12: core test — image prompt is exactly start state + visual instruction (+ wrapper `STYLE:` line); no other text. PD checks accidental text at step 9.
- R13: `git diff` touches no ImageGenerator / image job / PropDesigner / BgSheet / `copyProject` / children 1-2 behavior; existing suites green.
- Lint: `npm run lint` exit code 0; `npm run i18n:generate -- --check`.
- Measurement: step 9 recorded in this plan. No baseline (05 never ran on a real LLM).

## Out of scope
- Video (06) and generation plan (child 4); editing 05 text; `scene_text` / overlays; new sheets (04); RC3 08; presets; audio; production hardening; credits deduction; OpenAI.
- D8 was answered by Rafi; PD to confirm before step 9.

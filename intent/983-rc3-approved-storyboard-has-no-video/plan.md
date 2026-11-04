# Plan: Build the RC3 generation plan, run RC3 06, and generate one silent Seedance clip per shot

Source: intent/983-rc3-approved-storyboard-has-no-video/intent.md, spec.md
Issue: #983 (child 4 of epic #979)
Status: accepted
Date: 2026-10-29
Branch: `rc3-test` (additive only)

## Context
Child 3 (#982) is code-complete and committed (core, handlers, routes, hooks, `StoryboardSection`). Its
output is an approved storyboard: frame docs with `imageKey`/`imageUrl`/`approval`, plus the direction's
`assetSources`. This child plans and runs the video half: RC3 06 writes a `provider_prompt` per shot
from a server-built `generation_plan`; one Seedance 2.0 Fast clip per shot, audio off. The pattern to copy
is child 3 one-to-one (job + doc + handler + route + task + proxy + hook + section).

## Findings from grounding (change the spec in step 1)
1. **Seedance has no "first frame" role.** `providers/seedance.py:117-124` sends the start image, end image
   and extras all as `role: "reference_image"`; `ordered_references` only fixes their order (start first).
   Spec D4 ("start slot fixes the opening state") is not guaranteed by the provider. Keep A's behavior
   (additive, no shared-provider edit); the paid probe (step 5) decides whether the frame opens the clip.
   If it does not, changing the shared provider to add a `first_frame` role is a separate decision for Rafi.
2. **Parallel enqueue defeats the cost cap** (D8). Decided: sequential chain. Generate starts shot 1; each
   clip job, when done or failed, starts the next shot that is still `queued`. Cap checked before every submit.
3. **Seedance cost** comes only at poll completion (`status_result.total_tokens` →
   `get_seedance_token_cost`, `credits.py:157`); history entries must keep `costUsd` so redo cost counts.
4. **`make_context(s, d, shot_ids, brief)`** (`contracts.py:70`) and `check_generation_response(response, plan)`
   (`contracts.py:186`) exist; reuse, do not rebuild. `snap_to_grid` is `core/clip_duration.py:67`.
5. **A's video aspect** = `storyboard/video.aspectRatio` (doc `projects/{id}/storyboard/video`), else project
   `aspectRatio`, else `16:9`; read through `Rc3RunService` (new read-only getter, like `get_image_gen_settings`).
6. A's `_stage_submit/_stage_complete` write A's clip docs and resolve `{ID}` → "Image N"; not reused.
   `SeedanceProvider.submit_job / check_status / download_video` are called directly, as `rc3_frame` calls Gemini.

## Files that change

**Backend** (`mithril-backend/`)

| File | Change | Req |
|---|---|---|
| `app/core/rc3_video.py` (new) | pure: `shot_lengths(script, direction)` (D3, `snap_to_grid`); `seedance_profile(budget)` + `brief_overlay(brief, budget)` (D2); `build_plan(script, direction, lengths, assets)` → `{script_hash, direction_hash, jobs[...]}` with `reference_ids = asset_ids`; `plan_errors(plan, brief, script, direction, aspect, frame_aspect)` = `check_plan` minus the waived `AUDIO_MEASUREMENT_MISSING`, plus `ASPECT_MISMATCH` (D6, D10); `video_payload(...)` using `make_context` (R4); `reply_matches_plan(reply, plan)` + `check_generation_response` (R5); `storyboard_approved(storyboard, frames)` (mirror of FE rule); `clip_request(plan_job, frame, asset_sources, prompt)` → start/reference URLs, skipped sheets (D4); `clip_is_current(clip, frame, storyboard)` (D9); `next_queued_shot(plan, clips)` (chain); `spent_usd(clips)` incl. history | R1–R6, R9 |
| `app/prompts/rc3_templates.py` | `ACTIVE_RC3_VIDEO_REQUEST_PROMPT` (`rc3_video_request`, `v1`, `_hash_extra=(COMMON_TEXT, VIDEO_REQUEST_TEXT)`) | R3 |
| `app/prompts/registry.py`, `prompts.lock.json` | register + lock (new entry only) | R3 |
| `app/models/job.py` | `JobType.RC3_VIDEO_REQUEST`, `RC3_CLIP`; job fields `rc3_plan_id`, `rc3_chain`; `Rc3VideoRequestJobSubmitRequest` (`project_id, run_id, direction_id, storyboard_id, budget_usd`), `Rc3ClipJobSubmitRequest` (+ `plan_id, shot_id, chain`) + status responses | R1, R6, R9 |
| `app/services/firestore.py` | `create_rc3_video_request_job` (refuses unless storyboard approved: every frame `done` + approval matches; reads video doc + project aspect; `budget_usd > 0`; creates plan doc `running`); `create_rc3_clip_job` (refuses unless plan `ready`, shot in plan, storyboard still approved, clip not `generating`); `Rc3RunService`: `create/get/update_video_plan`, `upsert_clip`, `get_clip`, `list_clips`, `get_video_doc` (read only); writers refuse `approval` | R1, R6, R9, R11 |
| `app/api/routes/rc3_video_request_jobs.py`, `rc3_clip_jobs.py` (new) + `routes/__init__.py` + `main.py` | `/api/v1/rc3-video-request-jobs/*`, `/api/v1/rc3-clip-jobs/*`, copied from `rc3_frame_jobs.py`; refusals → 409 | R1, R6 |
| `app/workers/tasks.py` | `process_rc3_video_request_job`, `process_rc3_clip_job` | R3, R6 |
| `app/workers/handlers/rc3_video_request_generation.py` (new) | plan build → `plan_errors` (stop on errors, write, no LLM call) → 06 via `rc3_calls.call_stage` on `run.model` → R5 checks → write plan doc | R2–R5, R10 |
| `app/workers/handlers/rc3_clip_generation.py` (new) | budget check → fetch URLs → `SeedanceProvider.submit_job` (audio off, `model_override` unset) → poll with provider polling config → `download_video` → `upload_video` to `rc3/{p}/{r}/video/{plan}/clips/{shot}/{job}.mp4` → write clip (cost, tokens, history push on redo) → if `rc3_chain`, create + kiq the next queued shot's job; no A clip docs, no credit deduction | R6, R7, R9–R11 |
| `scripts/probe_rc3_seedance_refs.py` (new) | paid one-shot probe: start image + sheet references, 5 s, audio off; saves the clip and the exact payload (modeled on `scripts/probe_seedance_reference_audio.py`) | D4 risk |
| tests (new): `test_rc3_video_core.py`, `test_rc3_video_request_handler.py`, `test_rc3_clip_handler.py`, `test_rc3_video_route.py` (both routes); `test_rc3_templates.py` extended | see Proof | all |

`app/services/credits.py` is not touched (unrelated uncommitted edits); `get_seedance_token_cost` is only imported.

**Frontend** (`src/`)

| File | Change | Req |
|---|---|---|
| `components/Mithril/services/firestore/types.ts` | `Rc3VideoPlan`, `Rc3VideoPlanJob`, `Rc3Clip`, `Rc3ClipStatus`, `Rc3ClipReference` | R6, R7 |
| `components/Mithril/services/firestore/rc3Runs.ts` | `toRc3VideoPlan`, `toRc3Clip`, `subscribeToRc3VideoPlans(projectId, runId, directionId, storyboardId)`, `subscribeToRc3Clips(…, planId)` (ordered), `isRc3ClipCurrent(clip, frame, storyboard)` | R7, R9 |
| `components/Mithril/services/firestore/jobQueue.ts` | `'rc3_video_request'`, `'rc3_clip'` in `JobType`; `rc3_plan_id`; job subscriptions + update mappers like `subscribeToRc3FrameJobs` | R3, R6 |
| `app/api/rc3-video-request/orchestrator/{submit,status,cancel}/route.ts`, `app/api/rc3-clip/orchestrator/{submit,status,cancel}/route.ts` (new) | proxies reusing `rc3-script/orchestrator/adminSession.ts` | R1, R6 |
| `components/Mithril/Rc3Script/hooks/useRc3VideoRequestOrchestrator.ts`, `useRc3ClipOrchestrator.ts` (new) | standard four refs; reset on `projectId/runId/directionId/storyboardId/planId` | R3, R6 |
| `components/Mithril/Rc3Script/components/VideoSection.tsx` (new) | cap field + Build plan; plan list; per plan: status, model, cap, aspect, total vs target, checks + waiver, issues, raw call link; shot rows (clip player or status, length, beats, frame, references, cost, stale badge); Generate, Redo, play-in-order | R1–R9 |
| `components/Mithril/Rc3Script/components/StoryboardSection.tsx` | render `VideoSection` inside `StoryboardDetail` when `allApproved` or plans exist (it already holds `frames`) | R1 |
| `public/translations.csv` + `src/lib/i18n/translations.generated.ts` | new keys, ko + en | R7 |
| tests: `rc3Runs.test.ts` (extended), `routes.test.ts` ×2, hook tests ×2, `VideoSection.test.tsx`, `StoryboardSection.test.tsx` (extended) | see Proof | R1, R7–R9 |

No stage, `projectTypes.ts`, `video-gen`, A's video job, `copyProject` or children 1–3 behavior changes (R11).

## Order of work
Each step its own commit, tree green. Backend first (additive contract).

1. **Spec corrections** (D4, D8): D4 rationale ("start slot fixes the opening state") → "reference slot 1; opening state confirmed only by the probe"; D8 → sequential chain; clip `history` gets `costUsd`; `rc3_chain` job field. Done when: spec diff reviewed by Rafi; `plan.md` and spec agree.
2. **Pure core** `app/core/rc3_video.py` (R2–R6, R9; D2, D3, D6, D9, D10). Done when: `pytest tests/test_rc3_video_core.py` passes: lengths (equal split, 5/8/10 snap ties, one-shot scene); overlay leaves stored brief untouched; plan jobs one per shot in order, `reference_ids == asset_ids`; `plan_errors` clean on fixture, only `AUDIO_MEASUREMENT_MISSING` removed, `ASPECT_MISMATCH` on 1:1 or frame/video differ; reply match (changed id, reordered, missing shot); `storyboard_approved` matches the FE rule; `clip_is_current` false after frame `imageKey` change; `next_queued_shot`; `spent_usd` counts history.
3. **Template** (R3). `rc3_video_request` v1, register, `python -m scripts.prompts lock`. Done when: `pytest tests/test_rc3_templates.py tests/test_prompt_lockfile.py tests/test_prompt_version_guard.py` pass and `python -m scripts.prompts check` is clean.
4. **Plan + 06 job** (R1–R5, R10, R11). Enums, models, service methods, route, task, handler. Done when: `pytest tests/test_rc3_video_request_handler.py tests/test_rc3_video_route.py` passes (fake provider: plan error stops before any LLM call; ready → plan `ready`; schema failure / id mismatch → `failed`; blocked/review keep issues; model = `run.model`; unapproved or stale storyboard → 409; `budget_usd <= 0` → 400/409; raw call in S3).
5. **Paid probe** (D4). **SKIPPED 2026-10-29 (Rafi): the question moves to step 11; if the frame does not open the clip there, stop and ask about a `first_frame` role.** ~~ `scripts/probe_rc3_seedance_refs.py` on one shot's frame + sheets. **Paid; needs Rafi's go-ahead.** Done when: result recorded in the plan (accepted? does the frame open the clip? did references hold identity?). If the frame does not open the clip, stop and ask Rafi (provider `first_frame` role is a shared-path change).~~
6. **Clip job** (R6, R9–R11). Models/route/task/handler incl. chain. Done when: `pytest tests/test_rc3_clip_handler.py tests/test_rc3_video_route.py` passes (fake Seedance + S3: done → clip fields, cost from tokens; redo → old in `history` with cost; `BUDGET_REACHED` stops the chain; failure still starts the next shot; refused when plan not ready / storyboard stale / clip generating; audio flag false and no reference audio in the submit; no A clip docs written) and full `pytest` green (known unrelated `test_id_converter_s3_895.py` failures noted).
7. **Frontend data layer** (R7, R9). Types, `rc3Runs.ts`, `JobType`, job subscriptions. Done when: `npx tsc --noEmit` clean; `rc3Runs.test.ts`: `isRc3ClipCurrent` false after a frame redraw.
8. **Proxies** (R1, R6). Done when: route tests 403 non-admin, forward with `X-Internal-Secret` for admin, both routes.
9. **Hooks** (R3, R6). Done when: hook tests cover initial-snapshot queueing, re-tracking in-flight jobs after remount, reset on `planId` change.
10. **Video section + copy** (R1–R9). Done when: `npx tsc --noEmit`, `npm run lint` exit code 0, `npm run test`, `npm run i18n:generate -- --check` pass; `VideoSection.test.tsx`: no section until storyboard approved; cap required; plan errors shown without Generate; shot row fields; Generate calls clip submit with `chain`; Redo; stale badge; play-in-order order.
11. **Sandbox end-to-end** (intent measurement). Deploy backend then frontend; one short scene first, then the full set. **Paid; needs go-ahead; chained behind child 1 step 11, child 2 step 9, child 3 step 9.** Done when: 06 `ready` and plan clean (or shortfall recorded), one silent clip per shot, one redo, PD plays them in order next to A; cost per clip, time, probe result recorded; any `blocked`/`review`/`failed` kept.

## Risks

| Risk | Why it matters | Mitigation |
|---|---|---|
| **Riskiest: opening state not fixed (finding 1)** | The B video could ignore the approved frame, voiding the A/B | Probe (step 5) before building the clip handler; stop and ask if the frame doesn't open the clip |
| 06 on a real model / `make_context` shape | First live call is step 11 | Raw call in S3; `failed` shown; prompt never edited |
| Equal split gives wrong lengths; grid can't reach 60 s | Shortfall changes the comparison | Plan shows total vs target and `GENERATED_DURATION_INSUFFICIENT`; PD decides rounding |
| Sequential chain is slow | ~20 clips × minutes | Accepted (Rafi): hard cap over speed; per-shot Redo still parallel |
| Chain breaks mid-run (worker crash) | Remaining shots never start | Generate/“Continue” re-enqueues the first `queued` shot; chain state lives on clip docs |
| Moderation / poll timeout | Clip fails | `failed` + provider message; chain moves on; Redo one shot |
| Seedance needs public URLs | Frame/sheet URLs must be CloudFront | Same URLs A passes; frame `imageUrl` is the CloudFront URL from `upload_image` |
| `credits.py` has unrelated uncommitted edits | Accidental commit | Plan never edits it; stage files by path |
| Approval written client-side, no rules | Same as children 1–3 | Backend re-checks approval before 06 and before every clip |

## Rejected alternatives
- **Parallel enqueue with a soft cap** — cap can't stop the first wave (decided by Rafi).
- **Reuse A's `_stage_*` / video job** — clip-keyed, writes A's docs, rewrites placeholders.
- **Add a `first_frame` role to `SeedanceProvider` now** — shared hot path; only if the probe forces it.
- **Rebuild `job_context` ourselves** — `make_context` is the package's.
- **Auto-fix the length shortfall** — hides a result the PD should see.
- **New `rc3-video` stage** — stage ID churn for one admin section.

## Proof
- R1: `test_rc3_video_route.py` (409 unapproved/stale storyboard; budget required); proxy `routes.test.ts` (403); `VideoSection.test.tsx` (hidden until approved).
- R2: core test (`plan_errors`, waiver, `ASPECT_MISMATCH`); request-handler test (error stops before LLM).
- R3: `test_rc3_templates.py` (system = `00_common` + `06_video_request` once; lock clean); handler test (model = `run.model`).
- R4: core test — payload keys exactly `script, direction, storyboard, assets, brief, job_context, generation_plan`.
- R5: request-handler test — schema failure, id mismatch, blocked/review.
- R6: clip-handler test — chain, submit fields recorded, `generate_audio=False`.
- R7: `VideoSection.test.tsx` — row fields, stale badge; `rc3Runs.test.ts` `isRc3ClipCurrent`.
- R8: `VideoSection.test.tsx` — play-in-order follows direction order.
- R9: clip-handler test — redo history + cost; stale after frame change.
- R10: handler tests — S3 keys under `rc3/{p}/{r}/video/{plan}/` recorded.
- R11: `git diff` touches no `video_generation.py`, `seedance.py`, `video-gen`, `copyProject`, children 1–3 behavior; existing suites green.
- Lint: `npm run lint` exit code 0; `npm run i18n:generate -- --check`; `python -m scripts.prompts check`.
- Measurement: step 11 recorded in plan.md. No baseline (06 and Seedance via RC3 never ran).

## Out of scope
Audio of any kind, assembly, RC3 07/08, editing 06 prompts, presets, production hardening, compare screen, credits deduction, OpenAI, a `first_frame` provider role (unless the probe forces a separate decision).

# Plan: Direction test page (#1165)

Source: intent/1165-pd-cannot-try-direction-without-pipeline/intent.md, spec.md (accepted, 92a3a8c98)
Issue: #1165
Status: accepted (2026-12-18)
Date: 2026-12-18

## Context

A PD cannot try a piece of direction without building a project through script → direction → storyboard
approvals; the stage-44 clip job only takes IDs. Spec: a standalone `/mithril/direction-test` page (start frame +
≤ 8 references + prompt + 5/8/10 s + aspect) that starts an ordinary Seedance `video` job with sound under the fixed
project id `direction-test`, spend-checked, listing the PD's own tries live.

Code facts checked for this plan (beyond spec §2):
- `jobs.router` is mounted with `pipeline_a_guard` (`main.py:107`); it keys on the project's `projectType`, so a
  project id with no project doc is never refused. The new router is mounted without it.
- `create_job` (`services/firestore.py:738`) builds `JobDocument` field by field; `generate_audio` is not among them.
- The video handler's origin-clip join (`_resolve_origin_clip`) returns nothing for a job without origin fields, so
  the intent eval skips it; no project doc is read.
- No image-resize helper exists in `src/` (only `src/utils/watermark.tsx` uses canvas).
- Backend test homes: `tests/test_credit_limit.py`, `tests/test_rc3_inflight.py`, `tests/test_rc3_spend_gate.py`.

## Files that change

Backend (`mithril-backend/`)
| File | Change | Req |
|---|---|---|
| `app/core/direction_test.py` (new) | Pure constants: `PROJECT_ID="direction-test"`, `DURATIONS=(5,8,10)`, `MAX_REFERENCES=8`, `MAX_PROMPT_CHARS=4000`. | R1–R3 |
| `app/models/job.py` | `JobSubmitRequest.generate_audio: bool = False`; new `DirectionTestSubmitRequest` (start_image_url, reference_image_urls ≤ 8, prompt stripped 1–4000, duration `Literal[5,8,10]`, aspect `Literal["16:9","9:16"]`; no project/provider fields). | R2, R3, R6 |
| `app/services/firestore.py` | `create_job` copies `generate_audio`. | R6 |
| `app/workers/handlers/video_generation.py` | Build the `VideoSubmitRequest` in a small helper; `generate_audio = job.generate_audio or False` for every job (restyle keeps the same value). | R6, R7 |
| `app/core/credit_limit.py` | `estimate_usd("direction_test", {"duration_sec"})` = `clip_estimate_usd`. | R4 |
| `app/services/rc3_inflight.py` | `committed_usd` also counts unfinished `video` jobs with `project_id == PROJECT_ID` at `clip_estimate_usd(duration)`, same stuck cut-off. | R5 |
| `app/api/routes/direction_test.py` (new) | `POST /direction-test/submit`: `enforce_spend` → `create_job(JobSubmitRequest(project_id=PROJECT_ID, provider_id="seedance", scene_index=0, clip_index=0, generate_audio=True, image_url=start, reference_image_urls=refs, …))` → `process_video_job.kiq(job.id, None)`. | R1–R4 |
| `app/api/routes/__init__.py`, `app/main.py` | Register the router under `/api/v1`, no `_PIPELINE_A`. | R1 |
| `tests/test_direction_test_route.py` (new), `tests/test_video_submit_request.py` (new), `tests/test_credit_limit.py`, `tests/test_rc3_inflight.py` | See Proof. | R1–R7 |

Frontend (`src/`)
| File | Change | Req |
|---|---|---|
| `public/translations.csv`, `src/lib/i18n/translations.generated.ts` | Spec §4 keys (+ status words if no reusable key). | R16 |
| `src/lib/s3/uploadDataUrl.ts` (new) | `resolveImageUrl` moved out of the video proxy; video proxy imports it, behavior unchanged. | R1 |
| `src/app/api/video/orchestrator/submit/route.ts` | Import the shared helper. | R7 |
| `src/app/api/direction-test/submit/route.ts` (new) + `route.test.ts` | Session required; uploads data URLs to `mithril/direction-test/<userId>/`; forwards to backend with `X-User-Id`; passes status + detail through (402 included). | R1, R13 |
| `src/components/Mithril/services/firestore/directionTest.ts` (new) + test | `subscribeToDirectionTestJobs(userId \| null, cb)`: `job_queue` where `project_id == "direction-test"` (+ `user_id == userId` unless admin passes null); newest first in the browser. | R11, R12 |
| `src/components/Mithril/DirectionTest/shrinkImage.ts` (new) + test | Long side ≤ 1280 px, WebP/JPEG data URL; pure `fitWithin(w,h,max)` tested. | R10 |
| `src/components/Mithril/DirectionTest/DirectionTestForm.tsx`, `TryList.tsx`, `TryCard.tsx`, `index.tsx` (new) + tests | Form (slots, reorder/remove, prompt, duration, aspect, submit, errors, keeps inputs) and live list. | R9–R14 |
| `src/app/mithril/direction-test/page.tsx` (new) | `MithrilAuthGate` around the page component. | R8 |

The orchestrator-hook pattern (`pendingUpdates`, `initialSnapshotRef`) is not needed: the list is the snapshot itself,
with no consumer data to wait for and no in-memory job tracking to lose on navigation.

## Order of work

Backend first (additive fields), then frontend. Each step leaves the tree green.

1. `app/core/direction_test.py` constants; `JobSubmitRequest.generate_audio`; `create_job` copies it; handler builds
   its `VideoSubmitRequest` through a helper that sets `generate_audio` from the job for every job (R6, R7).
   Done when: `tests/test_video_submit_request.py` passes — a plain job → `False`, a restyle job → same value as
   today, a job with `generate_audio=True` → `True`; full backend suite green.
2. `credit_limit.estimate_usd("direction_test")` and `committed_usd` counting `direction-test` video jobs (R4, R5).
   Done when: new cases in `test_credit_limit.py` and `test_rc3_inflight.py` pass (unfinished counted, finished not,
   other project's `video` job not, stuck one not).
3. `DirectionTestSubmitRequest` + `routes/direction_test.py` + registration (R1–R4).
   Done when: `tests/test_direction_test_route.py` passes — creates one job with the fixed fields and queues it;
   422 for each bad input in R3; 402 with no job doc when the gate is on and the balance is low; admin never refused;
   gate off → no check.
4. i18n keys in `translations.csv`, `npm run i18n:generate` (R16). Done when: `npm run i18n:check` and
   `npm run i18n:generate -- --check` pass.
5. Move `resolveImageUrl` to `src/lib/s3/uploadDataUrl.ts`; video proxy imports it (R7). Done when: `tsc` clean and
   a unit test shows a data URL → uploaded key under the given prefix, a plain URL → unchanged.
6. Next proxy `/api/direction-test/submit` (R1, R13). Done when: `route.test.ts` passes — 401 without session; uploads
   under `mithril/direction-test/<userId>/`; forwards `X-User-Id`; a backend 402 body reaches the caller unchanged.
7. `directionTest.ts` subscription (R11, R12). Done when: test with mocked Firestore shows the `user_id` condition for a
   PD, none for an admin, newest first.
8. `shrinkImage.ts` (R10). Done when: `fitWithin` test passes (landscape, portrait, already small).
9. Components + page (R8–R14). Done when: component tests pass — submit disabled with the missing-input message (R9);
   ninth reference refused, remove/reorder works (R10); a submitted try shows up from a mocked snapshot and plays when
   `video_url` arrives (R11); 402 message shown, inputs kept (R13); inputs kept after success (R14); `npx tsc --noEmit`.
10. Full checks (R15, R16). Done when: `npm run lint` exit 0, `npm run test`, `tsc`, backend `pytest` green; grep shows
    no `direction-test` link outside the page and its route.
11. Sandbox walk (R8, R11, R12). **One paid 5 s try — only with your go-ahead.** Done when: signed-out → login; a try
    finishes with a clip that has sound (ffprobe shows an audio stream); a second non-admin account sees none of it;
    an admin sees it; the ledger shows the booking under project `direction-test`.

## Risks

| Risk | Why it matters | Mitigation |
|---|---|---|
| **Riskiest: step 1 touches the shared video handler.** | Every legacy `/jobs` render and every restyle job goes through it. | Request building moves into one helper with tests for plain, restyle and sound-on; no other line of the handler changes. |
| Proxy body size with 9 data URLs. | A large body can be refused or slow. | Shrink to ≤ 1280 px before sending (step 8); ~200–400 KB each. |
| The list is a query filter, not a lock (spec Risk 1). | Someone with the console could read others' tries if Firestore rules allow it. | Accepted per intent Q1; stated in the PR. |
| `committed_usd` change affects every RC3 spend check. | A bug there could refuse RC3 work. | Only adds jobs matching `type=="video"` and `project_id=="direction-test"`; tests prove other jobs are untouched. |
| Estimate vs token price (spec Risk 2). | Balance can drift slightly. | Same as `rc3_clip` today. |

## Rejected alternatives

- **Add the spend check and sound field to `/jobs/submit` itself:** every legacy caller would go through a new check
  and the browser could choose project/provider. The dedicated route keeps them fixed server-side.
- **Server-side list with polling:** a real lock, but breaks the "frontend never polls" rule and needs a new route;
  deferred with the Firestore rules.
- **Reuse `/api/mithril/s3/image`:** requires a writable project (`canWriteProject`); there is none.
- **First-frame mode:** refuses reference images.
- **A new `JobType`:** the work is an ordinary Seedance video job; a new type would need the full 8-step checklist for
  no behavioral gain.

## Proof

- R1, R2: `tests/test_direction_test_route.py` (fixed fields, queued once; request model has no project/provider).
- R3: same file, one 422 case per rule.
- R4: same file (402 no job doc, admin, gate off) + `test_credit_limit.py` estimate case.
- R5: `test_rc3_inflight.py` new cases.
- R6, R7: `tests/test_video_submit_request.py`; existing restyle/video tests green.
- R8: page under `MithrilAuthGate`; sandbox walk.
- R9, R10, R13, R14: `DirectionTestForm.test.tsx`; `shrinkImage.test.ts`.
- R11, R12: `directionTest.test.ts`, `TryList.test.tsx`; sandbox walk with two accounts.
- R15: grep in step 10.
- R16: `npm run i18n:check`, `npm run i18n:generate -- --check`, `npm run lint` (exit code), `npm run test`,
  `npx tsc --noEmit`, backend `pytest`.

No baseline to measure: the feature does not exist today.

## Out of scope

From the intent: dialogue/reference-audio inputs, stage-44 prompt wording, saving a try into a project, sharing
between PDs, other providers, nav/links, Firestore rule changes. Also deferred: cancel/delete/retry, first-frame mode,
end frame, a server-side list.

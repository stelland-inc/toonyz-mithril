# Spec: Direction test page (images + prompt → Seedance clip with sound)

- **Issue:** #1165
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** accepted (2026-12-18)
- **Date:** 2026-12-18

A new page and one new backend route. The general video job and its handler change only so a job can carry
"generate sound"; every existing caller behaves as before. No prompt, gate or project-type change.

---

## 1. Summary

`/mithril/direction-test`: the PD drops a start frame and up to 8 reference images, writes a prompt, picks 5/8/10 s
and 16:9 or 9:16, and submits. A new route checks the spend, then starts an ordinary `video` job on Seedance 2.0 Fast
with sound on, under the fixed project id `direction-test`. The PD's own tries are listed below the form and update
live from Firestore.

## 2. Facts (from code, 2026-12-18)

1. `POST /api/v1/jobs/submit` (`routes/jobs.py:28`) takes `JobSubmitRequest` (`models/job.py:194`): `project_id`,
   `scene_index`, `clip_index`, `provider_id`, `prompt`, `image_url`, `image_end_url`, `reference_image_urls` (≤ 9),
   `duration`, `aspect_ratio`, and tracing fields. It has no `enforce_spend` and no project access check.
2. The job doc already has `generate_audio` (`models/job.py:508`), but `JobSubmitRequest` has no such field, and the
   handler copies it only inside the restyle branch (`video_generation.py:414`, under `if job.reference_video_url`).
   So a `/jobs/submit` Seedance clip is silent today.
3. Seedance has two modes (`providers/seedance.py`). Reference mode (default): start frame, end frame and references
   are all sent as `reference_image`, in that order, up to 9, numbered "Image 1..N" by `ordered_references`.
   First-frame mode (`bind_frames`) pins the start frame but refuses any reference image.
4. Stage `rc3-video` uses reference mode unless `RC3_FIRST_FRAME_MODE_ENABLED` (default OFF, `config.py:573`).
5. Without `exact_duration`, Seedance durations snap to `[5, 8, 10, 12, 15]` (`SEEDANCE_CONSTRAINTS`). 12 and 15 are
   multi-shot slots.
6. The lip-sync step (`trailer_lipsync.prepare`) runs only when the job has `revoice_voice_id`; the audio strip
   (`video_generation.py:745`) is only on that path. A job without it ships Seedance's own sound.
7. Seedance cost is booked at completion from tokens (`video_generation.py:536`, `record_credit`), which increments
   `user_credits/{uid}.total_used_usd`. So a finished try already lowers the balance.
8. `enforce_spend(user_id, job_type, ctx)` (`api/rc3_spend.py`) is a no-op while `CREDIT_LIMIT_ENABLED` is OFF,
   skips admins, and refuses with 402 `{code, message, balanceUsd, estimateUsd, committedUsd}`. A clip's estimate is
   `clip_estimate_usd(duration_sec)` = seconds × 0.121968 (`core/credit_limit.py:79`).
9. `committed_usd` (`services/rc3_inflight.py:66`) sums only unfinished jobs whose type starts with `rc3_`. A running
   `video` job is not held against the balance.
10. The Next proxy `/api/video/orchestrator/submit` turns `data:` URLs into S3 files under
    `mithril/temp/video-frames/<projectId>/` (`resolveImageUrl`). `/api/mithril/s3/image` needs a writable project
    (`canWriteProject`), so it cannot take uploads for `direction-test`.
11. The browser reads `job_queue` straight from Firestore (`subscribeToProjectJobs`, `jobQueue.ts:334`). The client
    has no Firebase Auth sign-in; Firestore rules are not in this repo (intent Q1, set aside).
12. The job doc holds `video_url` (result), `image_url`, `video_reference_image_urls`, `prompt`, `duration`,
    `aspect_ratio`, `status`, `error_message`, `user_id`, `created_at`.
13. `useMithrilAuth()` gives `user.id` and `isAdmin` (`user.role === 'admin'`).

## 3. Decisions

| # | Decision | Why |
|---|---|---|
| D1 | New backend route `POST /api/v1/direction-test/submit` (new `routes/direction_test.py`). It sets `project_id="direction-test"`, `provider_id="seedance"`, `scene_index=0`, `clip_index=0`, `generate_audio=True`, builds a `JobSubmitRequest`, and uses the existing `create_job` + `process_video_job`. `/jobs/submit` is not changed. | Intent: existing callers unchanged. The browser cannot pick the project, provider or sound. The spend check lives in one place. |
| D2 | `JobSubmitRequest` gets `generate_audio: bool = False`, stored on the job by `create_job`. The handler sets `request.generate_audio = job.generate_audio or False` for every job, not only restyle. | Fact 2. Every existing job has it `None`/`False`, so nothing else changes; restyle keeps the same value it gets today. |
| D3 | Always reference mode. The start frame is Image 1, references Image 2..9 in the order shown. No end frame. | Same as `rc3-video` by default (fact 4). First-frame mode would refuse the references (fact 3). |
| D4 | Start frame required; 0–8 references. | 9 images is Seedance's cap (fact 3). |
| D5 | Duration 5, 8 or 10 s (default 5). Aspect 16:9 or 9:16 (default 16:9). | Pass through `map_duration` unchanged (fact 5); no new duration field. 12/15 are multi-shot slots. |
| D6 | Prompt: required, trimmed, at most 4,000 characters. Sent as typed. | Intent. The cap keeps the job doc small. |
| D7 | Before creating the job the route calls `enforce_spend(uid, "direction_test", {"duration_sec": d})`. `estimate_usd("direction_test", ctx)` = `clip_estimate_usd(duration_sec)`. | Intent: counts against the account limit (#1053). Sound costs the same as silent (intent Q2). |
| D8 | `committed_usd` also counts unfinished `video` jobs with `project_id == "direction-test"`, each at `clip_estimate_usd(duration)`, with the same stuck cut-off. | Fact 9: otherwise a PD can start many tries at once past the balance. |
| D9 | Booking unchanged: the existing completion booking (fact 7) under project `direction-test`. | Already lowers the balance; no second booking. |
| D10 | New Next proxy `POST /api/direction-test/submit`: session required; takes data URLs, uploads them to `mithril/direction-test/<userId>/<uuid>.<ext>`, then calls D1 with `X-User-Id`. The upload helper is shared with the video proxy rather than copied. | Fact 10. Not under `temp/`, so the inputs shown on a try do not vanish. |
| D11 | The browser shrinks each image to at most 1,280 px on the long side before sending (JPEG or WebP, keeps PNG transparency out). Accepts PNG, JPEG, WebP. | Seedance output is 1280×720; keeps the request body small. |
| D12 | The list reads `job_queue` with `project_id == "direction-test"` and `user_id == user.id`; an admin's query drops the `user_id` condition. Newest first, sorted in the browser. | Intent: own tries only, admins all, on the read itself. Equality-only, so no new index. See Risk 1. |
| D13 | Each try shows: its images (start frame marked), prompt, duration and aspect, status, time, and when done the video with controls and sound. A failed try shows its error message. In an admin's list, a try that is not theirs shows its `user_id` (the job doc has no email). | Enough to compare tries. |
| D14 | After submit the form keeps its images and prompt. | A PD changes one sentence and tries again. |
| D15 | Several tries can run at once. The submit button is disabled only while its own request is in flight. | The spend check (D7, D8) is the limit. |
| D16 | A 402 shows the route's `message`. Any other refusal shows its message; nothing is uploaded twice on retry. | Same as RC3 spend refusals. |
| D17 | No cancel, delete, retry, provider choice, first-frame mode or end frame. | Intent out of scope. |
| D18 | The page is `src/app/mithril/direction-test/page.tsx` inside `MithrilAuthGate`; components in `src/components/Mithril/DirectionTest/`. No nav entry, no link from `rc3-video`. Text through `t()`. | Intent: direct URL only. CLAUDE.md i18n rule. |

## 4. Wording

| Key | en | ko |
|---|---|---|
| `direction_test_title` | Direction test | 연출 테스트 |
| `direction_test_intro` | Upload images and write a prompt to see how the video model reads your direction. Each try is a paid clip. | 이미지를 올리고 프롬프트를 쓰면 영상 모델이 연출을 어떻게 읽는지 볼 수 있습니다. 시도마다 비용이 듭니다. |
| `direction_test_start_frame` | Start frame (Image 1) | 시작 프레임 (Image 1) |
| `direction_test_references` | References (Image 2–9) | 참고 이미지 (Image 2–9) |
| `direction_test_prompt_hint` | Refer to images as "Image 1", "Image 2" … Write any line a character speaks into the prompt. | 이미지는 "Image 1", "Image 2"…로 부르세요. 캐릭터 대사는 프롬프트에 직접 쓰세요. |
| `direction_test_duration` | Length | 길이 |
| `direction_test_aspect` | Aspect ratio | 화면 비율 |
| `direction_test_submit` | Make clip | 클립 만들기 |
| `direction_test_my_tries` | My tries | 내 시도 |
| `direction_test_all_tries` | All tries | 전체 시도 |
| `direction_test_empty` | No tries yet. | 아직 시도가 없습니다. |
| `direction_test_need_start` | Add a start frame first. | 시작 프레임을 먼저 올려 주세요. |
| `direction_test_need_prompt` | Write a prompt first. | 프롬프트를 먼저 써 주세요. |

Status words reuse the existing job status keys if present; otherwise added here in the plan.

## 5. Requirements

Backend
- R1. `POST /api/v1/direction-test/submit` with a start image, prompt, 5 s, 16:9 creates one `video` job with
  `project_id="direction-test"`, `provider_id="seedance"`, `generate_audio=true`, the caller's `user_id`, and queues it.
- R2. The route ignores any project or provider the caller sends (the request model has no such fields).
- R3. Refused with 422: no start image, empty prompt, prompt over 4,000 chars, more than 8 references, duration not
  5/8/10, aspect not 16:9/9:16.
- R4. With `CREDIT_LIMIT_ENABLED` on and a balance below the estimate, 402 with `code` and `message`, and no job doc.
  An admin is never refused. With the gate off, no check.
- R5. `committed_usd` includes an unfinished `direction-test` video job at its estimate and ignores a finished one and
  a `video` job of any other project.
- R6. The Seedance request for such a job has `generate_audio=true`, reference mode, start image first, references
  after in order.
- R7. A `/jobs/submit` job and a restyle job build the same Seedance request as before (`generate_audio` unchanged).

Frontend
- R8. `/mithril/direction-test` signed out → the login gate. Signed in → the form and the list.
- R9. Submit stays disabled without a start frame or prompt, and says which is missing.
- R10. More than 8 references cannot be added. Images can be removed and reordered before submit.
- R11. A submitted try appears in the list without a reload and moves to done with a playable clip with sound.
- R12. A PD sees only their own tries; an admin sees everyone's.
- R13. A 402 shows the balance message; the form keeps its inputs.
- R14. After a successful submit the form keeps images and prompt.
- R15. No link to the page is added anywhere.
- R16. `npm run i18n:check`, `npm run i18n:generate -- --check`, `npm run lint`, `npm run test` and `tsc` pass;
  backend tests pass.

## 6. Risks

1. **The read is filtered, not locked.** The browser has no Firebase Auth (fact 11), so D12 is a query filter, the same
   protection every job list in the app has today. Someone with the browser console could still query other users'
   `direction-test` jobs if the rules allow it. Locking it needs Firestore rules or a server-side list, set aside by
   intent Q1.
2. **The estimate is not the price.** Seedance is booked by tokens at completion; the estimate is per second. Same gap
   as `rc3_clip`.
3. **The admin list grows unbounded.** With no index there is no server-side limit; fine for now, revisit if slow.
4. **Prompt text is not cleaned of glossary IDs.** Unlike `rc3-video`, nothing rewrites IDs a PD pastes in. Intended:
   sent as typed.

## 7. Open questions

None.

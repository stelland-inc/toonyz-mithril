# Spec: Build the RC3 generation plan, run RC3 06, and generate one silent Seedance clip per shot

- **Issue:** #983 (child 4 of epic #979)
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** draft
- **Date:** 2026-10-29

Branch `rc3-test` only. Additive: no existing stage, prompt or document changes behavior.

---

## 1. Summary

From an RC3 storyboard whose every shot frame the PD approved (#982), an admin builds the
generation plan: one job per shot, with a snapped length, the shot's sheets as references and the
approved frame as the start image. The server checks the plan with the package's `check_plan`,
then runs RC3 prompt 06 once to write each shot's `provider_prompt`. The admin presses Generate;
each shot goes to Seedance 2.0 Fast with audio off. The page shows the clips in direction order,
with a play-in-order button; the admin can redo one shot.

What the code showed:

1. **06's contract.** Inputs: script, direction, storyboard, assets, server `job_context` and
   `generation_plan`, verified `provider_profile` (`06_video_request.txt`,
   `IMPLEMENTATION.md:12,24`). Output: `jobs[{job_id, shot_ids, provider_prompt}]`, `minItems: 1`
   (`generation.schema.json`); same `anyOf` / `allOf` / `if`-`then` shape as 02-05. The prompt
   forbids the model from choosing model, resolution, length or price. `check_generation_response`
   exists in `contracts.py`.
2. **`check_plan` is the plan check** (`contracts.py:108`): `PROVIDER_UNVERIFIED`, `BUDGET_UNSET`,
   `RESOLUTION_UNSUPPORTED`, `AUDIO_UNSUPPORTED`, `STALE_PLAN` (script and direction hashes),
   `ROUTE_OUT_OF_SCOPE`, `JOB_COVERAGE`, `SINGLE_SHOT_ROUTE`, `REQUEST_DURATION_UNSUPPORTED`,
   `REFERENCE_LIMIT`, `DUPLICATE_REFERENCE`, `REQUIRED_REFERENCE_MISSING`,
   `GENERATED_DURATION_INSUFFICIENT`. With `audio_mode=external` and any spoken beat in a shot it
   adds `AUDIO_MEASUREMENT_MISSING` (line 143), the epic's waived check.
3. **Shots have no duration.** `direction.schema.json` shot fields: `shot_id, scene_id,
   primary_beat_ids, purpose, entry_state, exit_state, camera_movement, focus, composition,
   acting, audio_intent, asset_ids`. The only length is the script scene's
   `estimated_duration_sec` (`adaptation.schema.json:88`). A shot's length must be derived.
4. **A's grid snapper is reusable.** `snap_to_grid(seconds)` in `core/clip_duration.py:67` snaps to
   Seedance's single-shot grid 5/8/10, ties toward the shorter. `SEEDANCE_CONSTRAINTS.durations`
   also lists 12/15, but those are multi-shot-only slots gated by `shot_count`
   (`providers/seedance.py:25`), and an RC3 job is one shot.
5. **Seedance request.** `VideoSubmitRequest` takes `image_url` (start), `reference_image_urls`,
   `duration`, `aspect_ratio`, `generate_audio` (default `False`), `model_override`
   (`models/provider.py`). The provider sends no resolution field; its size table is 16:9 →
   1280x720, 9:16 → 720x1280 (`SEEDANCE_CONSTRAINTS.sizes`), so A runs 720p, matching the brief.
   Default model is `dreamina-seedance-2-0-fast-260128` (`SEEDANCE_MODEL`), the tier A uses. It
   accepts start, end and extra references "up to 9" images in total
   (`seedance.py:114`); `ordered_references` fixes their order.
6. **A's video aspect** = `projects/{id}/storyboard/video` doc `aspectRatio`
   (`VideoDocument`, `types.ts:1819`), initial default from the project doc's `aspectRatio`
   (`types.ts:153`), fallback `16:9`. `copyProject` copies the video doc along with the rest of
   `storyboard`, so B has A's value if A reached the video stage before the copy.
7. **A's submit path is clip-keyed and writes A's docs.** `_stage_complete` writes
   `video_clip_service.update_clip_status(scene_index, clip_index, ...)`
   (`video_generation.py:739`); it can't be reused as is. `_stage_submit` also resolves `{ID}`
   placeholders to "Image N" (#963), which RC3 prompts don't contain. Seedance cost is recorded at
   poll completion from `total_tokens` (`get_seedance_token_cost`).
8. **Child 3 left what 06 needs.** Storyboard doc: `storyboard`, `storyboardDigest`,
   `directionDigest`, `imageSettings.aspectRatio`; frame doc per shot: `imageKey`, `imageUrl`,
   `references`, `approval {imageKey, storyboardDigest}`. A frame counts as approved while both
   keys match (`isRc3FrameApproved`); the storyboard counts as approved when every frame does.

---

## 2. Decisions

Defaults proposed for Rafi; Seedance tier confirmed (2.0 Fast). Marked **ask** where the intent
left an open question the PD or PO still owns.

| # | Decision | Recommended | Why |
|---|---|---|---|
| D1 | 06 model | `run.model` via `rc3_calls.call_stage`, like 01-05. | One model for the whole B chain. |
| D2 | `provider_profile` | Server overlays the video profile onto a copy of the run's brief for this plan: `{verified: true, model_id: "dreamina-seedance-2-0-fast-260128", audio_modes: ["external"], resolutions: ["720p"], request_durations_sec: [5, 8, 10], reference_limit: 8, evidence_ref: "providers/seedance.py SEEDANCE_CONSTRAINTS"}` and `limits.budget` = the admin's cap. The stored brief stays unchanged; the overlaid copy is saved on the plan. | Facts come from the code A runs on. 9 images total minus the start frame = 8 references. 12/15 s left out: multi-shot only (fact 4). |
| D3 | Shot length | `request_duration_sec = snap_to_grid(scene.estimated_duration_sec / n)`, `n` = the scene's shots in the direction. Reuses A's function and tie rule. **Revised 2026-11-02:** when the snapped total is under `target_duration_sec`, `fill_to_target` lengthens shots one grid step at a time (5→8→10), the shot furthest below its share first, until the total reaches the target; changed shots are recorded on the plan as `lengthsFilled` (shot → snapped length before). `GENERATED_DURATION_INSUFFICIENT` now fails only when every shot is already 10 s. (The original "no fix-up" rule blocked every plan whose 10 s cap or rounding fell short, before any clip.) | Shots have no length (fact 3). Equal split is the least invented rule; filling is recorded, not hidden. |
| D4 | Images per clip | Start image = the shot's current approved frame (`imageUrl`); `reference_image_urls` = the sheets for the shot's `asset_ids` (`assetSources[id].imageRef`), in order. `reference_ids` in the plan = `asset_ids`. Sheets missing from the snapshot (child 2 `missing`) are skipped and listed. **Probe first:** confirm Seedance 2.0 Fast accepts start + references together, as A's calls do. | The 05 prompt promises the start state. Seedance has no first-frame role (`seedance.py` sends start, end and extras all as `reference_image`; order only puts the start first), so the frame is reference slot 1 and whether it opens the clip is confirmed only by the probe. Sheets keep identity as in A. |
| D5 | Prompt binding | The RC3 `provider_prompt` is sent as written; no `{ID}` → "Image N" resolution, no wrapper. | RC3 prompts carry no placeholders; adding any rewrite breaks "text as delivered". |
| D6 | Audio | `brief.audio_mode = external` stays; the server removes only `AUDIO_MEASUREMENT_MISSING` from `check_plan`'s result and records `waived: ["AUDIO_MEASUREMENT_MISSING"]` on the plan. Every submit sets `generate_audio=False`, no reference audio. | Epic decision. |
| D7 | Jobs | `RC3_VIDEO_REQUEST`: builds the plan, runs `check_plan` (stops with the errors), then 06, then `check_generation_response` plus an exact `job_id` / `shot_ids` match with the plan. `RC3_CLIP`: one shot's Seedance submit → poll → upload (= redo). Both refuse unless the storyboard is approved. | Same split as child 3: one 06 call per plan, one clip per job. |
| D8 | When clips run | Not automatic. After a clean plan and a `ready` 06, the admin presses Generate, which enqueues `RC3_CLIP` for shot 1 with `rc3_chain` set. Each clip job, when done or failed, enqueues the next shot still `queued` (sequential, so the cap can stop the run). Before each submit the handler sums recorded clip costs for the plan, history included, and stops (clip `failed`, code `BUDGET_REACHED`) when the cap is reached. | Paid step; the cap is hard (`BUDGET_UNSET` input). Cost is known only after each clip (fact 7), so the stop is between clips. |
| D9 | Staleness | A clip stores `frameImageKey` and `storyboardDigest` of the frame it used. It counts as current only while those equal the frame's current values and the frame is approved. A redraw or new 05 run in child 3 makes it stale. A plan stores `scriptHash` / `directionHash` / `storyboardDigest`; a different digest = stale plan (shown, not auto-rebuilt). | Same pinning pattern as children 1-3. |
| D10 | Aspect | Plan aspect = `storyboard/video.aspectRatio`, else project `aspectRatio`, else `16:9`. If it isn't `16:9` / `9:16`, or differs from the frames' `imageSettings.aspectRatio`, the plan stops with `ASPECT_MISMATCH` (our code; the package has none). | Seedance supports two ratios (fact 5); a start image in another ratio would be cropped or rejected. |
| D11 | Credits | None charged. Each clip records `costUsd` from `get_seedance_token_cost(total_tokens)`. | Same as children 1-3; the test needs the number. **Superseded by #1014 (credits are booked):** each completed render and fresh lip-sync TTS is now booked; the clip doc's `costUsd` and the cap are unchanged. |
| D12 | Plan approval | No new PD approval: the plan is the storyboard approval plus the admin's Generate click (recorded `createdBy`). **ask (PD):** app or test log. | RC3 pairs plan approval with storyboard approval; per-shot frame approvals already exist. |
| D13 | Page | A Video section under an approved storyboard on the RC3 Script page. No new stage. | Same as children 2-3. |

---

## 3. Requirements

- R1. Under an approved storyboard the Video section shows a cost-cap field (USD, required) and a
  Build plan button. Otherwise no button; the backend also refuses.
- R2. Build plan runs D2-D3-D4-D10 on the server and shows the plan: per shot, its length, the
  frame and the references, total length, and the `check_plan` / `ASPECT_MISMATCH` result with the
  waiver listed. Errors stop the job before any LLM call.
- R3. 06 runs on the run's recorded provider and model. Prompt = `00_common.txt` +
  `06_video_request.txt`; schema sent once as the structured-output schema; no other instruction
  text.
- R4. The user payload holds exactly: `script`, `direction`, `storyboard`, `assets`, `brief` (the
  D2 overlay), `job_context`, `generation_plan`. `job_context` = the package's own
  `make_context(script, direction, shot_ids, brief)` (`contracts.py:70`), not rebuilt by us.
- R5. The reply is validated against the full `generation` schema, `check_generation_response`,
  and exact equality of `job_id`s and `shot_ids` with the plan. A failure stores the reply and
  errors; the plan is `failed`; no clip can start. `blocked` / `review` replies show their issues.
- R6. Generate enqueues one `RC3_CLIP` per shot of a `ready` plan (D8). Each clip doc records
  the exact submit: prompt, model, length, aspect, start image, reference images, Seedance task
  ID, `generate_audio=false`.
- R7. Each shot row shows: clip player (or status / error), shot ID, length, beats covered, the
  frame, the references used, `costUsd`, stale badge (D9).
- R8. A play-in-order button plays the current clips in direction order in one player. It is a
  convenience for the PD, not an assembled video.
- R9. Redo on one shot resubmits that shot's job (new Seedance task, old clip pushed to
  `history`); other shots are untouched. Redo uses the same 06 prompt; changing it means a plan
  rerun.
- R10. 06's full request and reply, and each Seedance submit, are saved to S3 and listed on the
  page. Clips go to S3.
- R11. Nothing in the video job, `video-gen`, `webnovel-trailer`, ImageGenerator, PropDesigner,
  BgSheet, children 1-3 or `copyProject` changes. Frames, sheets and A's video doc are read only.

---

## 4. Data

`.../rc3Runs/{runId}/directions/{directionId}/storyboards/{storyboardId}/videoPlans/{planId}`
(`planId` = job ID):

| Field | Content |
|---|---|
| `status` | `running` / `blocked` / `review` / `failed` / `ready` |
| `brief` | the D2 overlay copy |
| `budgetUsd`, `aspectRatio`, `aspectSource` | cap and D10 result |
| `plan` | `generation_plan`: `script_hash, direction_hash, jobs[{job_id, shot_ids, request_duration_sec, reference_ids}]` |
| `planChecks` | `check_plan` result after the waiver, `ASPECT_MISMATCH` |
| `waived` | `["AUDIO_MEASUREMENT_MISSING"]` |
| `totalSec`, `targetSec` | shortfall visible |
| `storyboardDigest` | pinned (D9) |
| `model` | `{ provider, model }` of the 06 call |
| `generation` | 06 payload, or null |
| `issues` | 06 issues |
| `calls` | `[{ stage: '06', s3Key, promptVersion, usage, latencyMs, status }]` |
| `error`, `jobId`, `createdBy`, `createdAt` | |

`.../videoPlans/{planId}/clips/{shotId}`:

| Field | Content |
|---|---|
| `order`, `jobKey` | shot index; the plan's `job_id` for the shot |
| `status` | `queued` / `submitting` / `generating` / `done` / `failed` |
| `providerPrompt`, `durationSec`, `aspectRatio` | what was sent |
| `startImage`, `references` | frame `{imageKey, imageUrl}`; `[{ assetId, name, imageRef }]` |
| `frameImageKey`, `storyboardDigest` | pinned frame (D9) |
| `seedanceTaskId`, `videoKey`, `videoUrl` | result |
| `history` | earlier `{ videoKey, videoUrl, taskId, costUsd, drawnAt }` |
| `jobId`, `costUsd`, `totalTokens`, `latencyMs`, `error` | |

S3: `rc3/{projectId}/{runId}/video/{planId}/06_video_request.json` and
`.../clips/{shotId}/{clipJobId}.mp4`. Nothing else reads these; `copyProject` doesn't copy them.

---

## 5. Design

### 5.1 Inputs per call

| Call | Input |
|---|---|
| 06 | D2 payload (R4). System = `00_common.txt` + `06_video_request.txt`, as children 1-3. |
| Clip | One `SeedanceProvider.submit_job` with D4 images and D6 audio off, then the provider's own `check_status` / `download_video`. |

### 5.2 Prompt template

`rc3_video_request`, `version="v1"`, in `app/prompts/rc3_templates.py` like 01-05 (`_hash_extra` =
`COMMON_TEXT`, `VIDEO_REQUEST_TEXT`), registered in `ALL_PROMPT_TEMPLATES`, locked with
`python -m scripts.prompts lock`.

### 5.3 Backend

- `JobType.RC3_VIDEO_REQUEST`, route `/api/v1/rc3-video-request-jobs/{submit,status,cancel}`.
  Submit re-checks the storyboard approval (every frame approved and current), reads the video doc
  and project doc for D10, takes the cap, creates the plan doc `running`.
- Handler `rc3_video_request_generation.py`: build plan → `check_plan` → on errors write and stop
  → 06 via `call_stage` → R5 checks → write.
- `JobType.RC3_CLIP`, route `/api/v1/rc3-clip-jobs/{submit,status,cancel}` (submit = Generate and
  Redo; refused unless the plan is `ready`, the shot is in it, and the storyboard is still
  approved). Handler `rc3_clip_generation.py`: budget check (D8) → fetch images → Seedance submit
  → poll with the provider's polling config → download → `upload_video` → write the clip doc with
  cost. It does not call A's `_stage_*` functions or write A's clip documents (fact 7).
- Pure logic in `app/core/rc3_video.py`: length derivation (D3), plan build, brief overlay (D2),
  waiver filter (D6), aspect check (D10), 06 reply vs plan match, staleness (D9). Plan and clip
  writers on `Rc3RunService` that refuse `approval`-style fields.

### 5.4 Frontend

- `Rc3VideoPlan`, `Rc3Clip` types; `subscribeToRc3VideoPlans`, `subscribeToRc3Clips`,
  `isRc3ClipCurrent` in `rc3Runs.ts`.
- Proxies `/api/rc3-video-request/orchestrator/{submit,status,cancel}` and
  `/api/rc3-clip/orchestrator/{submit,status,cancel}`, copying child 3's (admin gate,
  `X-Internal-Secret`).
- `useRc3VideoRequestOrchestrator` and `useRc3ClipOrchestrator` with the four standard
  refs/state.
- `VideoSection` under an approved storyboard: cap field, Build plan, plan list; per plan: status,
  model, cap, aspect, total vs target, checks and waiver, issues, raw call link, shot rows (R7),
  Generate, Redo, play-in-order.
- Copy through `translations.csv` and typed `t()`, Korean first.

---

## 6. Security

- Same as children 1-3: admin-only proxies, `X-Internal-Secret`, session user as `createdBy`.
- The backend re-checks storyboard approval before 06 and before every clip job, so a direct API
  call can't spend on an unapproved or stale storyboard. The cap is read from the plan doc, not
  the request, at clip time.
- Image URLs come only from the frame doc and the direction's `assetSources`, never from the
  model's reply. The Seedance key is the deploy's, as A's fallback.

---

## 7. Risks and proof

| Risk | Proof |
|---|---|
| Start image + references rejected or ignored by Seedance 2.0 Fast | One paid probe on one shot before the full run; result recorded. If rejected, D4 falls back to start image only and the spec is revisited. |
| Equal split gives clips too short or long for the beat; many shots in a scene overshoot the scene estimate (5 s floor) | Plan shows total vs target; shortfall or overshoot is a result for the PD, not auto-fixed. |
| 5/8/10 grid can't reach 60 s | Filled toward the target (D3, revised); `GENERATED_DURATION_INSUFFICIENT` only when every shot is at 10 s. |
| 06 changes `job_id` / `shot_ids` | R5 equality check fails the plan before any spend. |
| Moderation or poll timeout on a clip | Clip `failed` with the provider message; Redo retries one shot (`max_retries` 1 per brief is advisory here, no auto-retry). |
| Cost overrun: 15-25 clips at 5-10 s, plus redos | Hard cap (D8) between clips; per-clip `costUsd`; first run is one short scene. |
| `make_context` output shape unknown until run | First plan run saves it with the plan; a 06 `blocked` on it is recorded, not patched. |
| Frame aspect differs from video aspect | `ASPECT_MISMATCH` before 06 runs. |
| A sheet or frame changed after the plan | Staleness badge (D9); a new plan is needed. |

Unit tests on the pure core: length derivation (equal split, snap ties, one-shot scene); brief
overlay; plan shape; waiver removes only `AUDIO_MEASUREMENT_MISSING`; aspect check; reply-vs-plan
match (changed id, reordered, missing shot); staleness. Handler tests with fake providers:
unapproved storyboard refused; plan error stops before 06; schema failure; clip done, redo
(history), budget reached, missing image. Frontend: `isRc3ClipCurrent` after a frame redraw.

Done (intent measurement): one sandbox run on child 3's approved storyboard ends with a `ready`
plan and 06 output, one silent clip per shot of one short scene, at least one redo, then the full
set; the PD plays them beside A. Probe and per-clip cost recorded.

---

## 8. Open questions

- Round up, down or `review` when a shot estimate falls between grid values (D3). (PD)
- Plan approval in the app or in the test log (D12). (PD)
- Cost cap and number of runs. (PO / test lead)
- Brief confirmation (60 s, Korean, art style) from the epic. (PD)
- Seedance accepts start image + references together: answered by the probe (D4). (Rafi)
- ~~Seedance tier~~ Answered 2026-10-29: 2.0 Fast.
- ~~A's video aspect / resolution~~ Found: `storyboard/video.aspectRatio`, else project, else 16:9; 720p implicit in the Seedance size table.
- ~~06 LLM~~ Default: `run.model` (D1).

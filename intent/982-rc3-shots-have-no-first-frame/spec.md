# Spec: Run RC3 storyboard on the approved direction, draw one first frame per shot, and approve each

- **Issue:** #982 (child 3 of epic #979)
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** draft
- **Date:** 2026-10-29

Branch `rc3-test` only. Additive: no existing stage, prompt or document changes behavior.

---

## 1. Summary

From an RC3 direction the PD approved (#981), an admin runs RC3 prompt 05 (storyboard). The
server checks 05's frames against the direction's shots and asset list, then draws one first
frame per shot with A's Gemini image model, using the shot's sheet images as references. The
page shows each shot's frame; the admin can redraw one shot; the PD approves each shot. The
storyboard counts as approved when every shot's current image is approved.

What the code showed:

1. **Child 2 left everything 05 needs.** The run doc holds `brief`, `storyPack`, `script`,
   `views`, `model`, `approval` (#980). Each direction doc
   `projects/{id}/rc3Runs/{runId}/directions/{directionId}` holds `direction` (shots with
   server-filled `asset_ids`), `assets` (snapshot), `assetSources` (`{sheetType, docId, name,
   imageRef}` per asset), `missing`, `directionDigest`, `approval` (`Rc3RunService`,
   `firestore.py:4662`). A direction counts as approved only while
   `approval.directionDigest == directionDigest` (`isRc3DirectionApproved`, `rc3Runs.ts:162`).
   The backend refuses to write either approval.
2. **05's inputs and output.** Stage table: script, approved direction, approved assets with real
   files, brief, `provider_profile` (`rc3/IMPLEMENTATION.md:11`). Output: `frames[{shot_id,
   asset_ids, start_state, visual_instruction}]`, `minItems: 1` (`storyboard.schema.json`). The
   schema has the same `anyOf` / `allOf` / `if`-`then` shape as 02 and 03.
3. **The package has no storyboard check.** `contracts.py` has `check_script`,
   `check_direction`, `check_plan`, `check_final`, `check_generation_response`; nothing reads
   05's frames.
4. **The brief's `provider_profile` is the unverified video one.** `buildBrief`
   (`Rc3Script/utils/brief.ts:38`) sends `verified: false`, `reference_limit: null`. That
   profile is for Seedance (`check_plan`, child 4).
5. **A's image path.** `GeminiImageProvider.generate_image` (`providers/image/gemini.py`) on
   `gemini-3-pro-image-preview`, wrapped by `ACTIVE_IMAGE_PROMPT` (`image_generation` v1:
   `STYLE: <style_prompt>\n<prompt>`, `prompts/image.py:14`). Constraints: aspect `16:9` /
   `9:16` / `1:1`, `max_reference_images=10` (`GEMINI_IMAGE_CONSTRAINTS`). References carry
   labels and, when `image_reference_roles_enabled`, roles (#967). The image job handler writes
   A's frame docs (`image_generation.py`), so it can't be reused for RC3 frames as is.
6. **A's style and aspect.** `projects/{id}/imageGen/settings` holds `stylePrompt` and
   `aspectRatio` (`ImageGenDocument`, `types.ts:1685`); the project doc has an optional
   `aspectRatio` (`types.ts:153`). `copyProject` copies `imageGen/settings`
   (`projects.ts:475`), so B has A's values if A reached ImageGenerator before the copy.
7. **Sheet images.** Character asset image = prop `designSheetImageRef`; background asset image =
   first angle's `imageRef` (`rc3_direction._first_angle_image`). Both are already on
   `assetSources[asset_id].imageRef`.

---

## 2. Decisions

Confirmed by Rafi 2026-10-29 (D2, D4, D7 style, D8 asked explicitly; the rest as recommended).

| # | Decision | Recommended | Why |
|---|---|---|---|
| D1 | 05 model | `run.model`, the same structured-output path as 01-03 (`rc3_calls.call_stage`). | One model for the whole B chain; answers the intent's model question. |
| D2 | `provider_profile` sent to 05 | A separate top-level `provider_profile` in the payload describing the image model: `{verified: true, model_id: "gemini-3-pro-image-preview", aspect_ratio, reference_limit: 10, evidence_ref: "providers/image/gemini.py GEMINI_IMAGE_CONSTRAINTS"}`. The brief is sent unchanged. | Intent answer: the image model's limit. The brief's profile stays the video one for child 4; editing it would change what child 4 checks. |
| D3 | Jobs | Two job types. `RC3_STORYBOARD`: one 05 call per job, from `project_id` + `run_id` + `direction_id`; refused unless the direction is approved (fact 1 rule, re-checked server side). `RC3_FRAME`: draws one shot's image, from `project_id` + `run_id` + `direction_id` + `storyboard_id` + `shot_id`. | Redraw is one shot (intent answer), so one image = one job. 05 runs once per storyboard. |
| D4 | When frames are drawn | When 05 is `ready` and the frame check (D6) is clean, the storyboard handler enqueues one `RC3_FRAME` per shot. `review` / `blocked` / check errors: nothing is drawn; the admin reads the issues and reruns 05. | No admin click per shot on the happy path; nothing paid is drawn from a reply the checks rejected. |
| D5 | Where results live | `.../directions/{directionId}/storyboards/{storyboardId}` (one doc per 05 run) and `.../storyboards/{storyboardId}/frames/{shotId}` (one doc per shot). | Parallel frame jobs each write their own doc. Reruns keep earlier storyboards. |
| D6 | Frame check | Pure function in `app/core/rc3_storyboard.py`: exactly one frame per direction shot, in the direction's order (`FRAME_COVERAGE_OR_ORDER`); each frame's `asset_ids` within its shot's `asset_ids` (`FRAME_ASSET_NOT_IN_SHOT`); at most `reference_limit` per frame (`REFERENCE_LIMIT`). Codes are ours, not the package's. | The package has no storyboard check (fact 3); the intent's checkable outcome needs one. 05 must not add characters (`05_storyboard.txt`). |
| D7 | Image request | Prompt = `start_state` + blank line + `visual_instruction`, through `ACTIVE_IMAGE_PROMPT` unchanged. `style_prompt` = B's `imageGen/settings.stylePrompt`, else `brief.style`. Aspect = `imageGen/settings.aspectRatio`, else project `aspectRatio`, else `16:9`. References = `assetSources[id].imageRef` for the frame's `asset_ids`, in order; label = sheet `name`; role `sheet` / `background` (sent only under the deploy's existing roles flag, as A). Deploy Gemini key. | Same model, wrapper, style and aspect as A (intent constraints); the A/B difference is the RC3 text. |
| D8 | Shot with a missing sheet | Draw without it; the frame shows "no sheet: `<entity id>`" for every script entity in the shot's beats that has no asset (child 2 `missing`). | Child 2 lists missing sheets as not blocking; the PD sees the gap at approval. |
| D9 | Per-shot approval and redraw | The page writes `approval: {imageKey, storyboardDigest, approvedBy, approvedAt}` on the frame doc. It counts only while `imageKey` and `storyboardDigest` match the doc. A redraw writes a new `imageKey` (old one pushed to `history`), so the old approval stops counting; the backend never writes `approval`. Storyboard approved = every frame approved. | Same digest-pinning pattern as script and direction; no backend write of approvals. |
| D10 | Credits | None. Each frame records the Gemini image cost from `get_credit_cost` for the epic's cost record. | Same as child 1 D5; the test needs a cost number, not a charge. **Superseded by #1014 (credits are booked):** the draw is now booked as `rc3_frame` / `gemini`. |
| D11 | Page | A Storyboard section under an approved direction on the RC3 Script page. No new stage. | Same as child 2 D6. |

---

## 3. Requirements

- R1. Under a direction that is approved, the Storyboard section shows a Run button. Otherwise no
  button; the backend also refuses when the direction's approval doesn't match.
- R2. 05 runs on the run's recorded provider and model, recorded on the storyboard.
- R3. The prompt is 00_common once + `05_storyboard.txt` once; the schema is sent once as the
  structured-output schema. No other instruction text.
- R4. The user payload holds exactly: `script`, `direction` (the approved one), `assets` (the
  direction's snapshot), `brief`, `provider_profile` (D2).
- R5. The reply is validated against the full `storyboard` schema. A failing reply is stored with
  its errors, the storyboard is `failed`, and no frame is drawn. `blocked` / `review` replies are
  shown with their issues and `repair_owner`.
- R6. On `ready`, the frame check (D6) runs; errors are shown and block drawing.
- R7. On `ready` with no check errors, one image is drawn per shot (D4, D7). Each frame doc
  records prompt text, style prompt, aspect, reference asset IDs and image refs, image key,
  status, cost, latency, error.
- R8. Each shot shows: frame image (or status / error), shot ID, beats covered with their text,
  start state, visual instruction, the sheets used (name + thumbnail), and missing sheets (D8).
- R9. Redraw on one shot draws a new image from the same 05 text and references; the shot's
  approval no longer counts; other shots are untouched.
- R10. The PD can approve a shot whose image is drawn (D9). The section shows "storyboard
  approved" when every shot's current image is approved.
- R11. 05's full request and reply are saved to S3 and listed on the page. Images go to S3.
- R12. No text drawn into images: brief `text_policy` is empty and nothing is added to the image
  prompt beyond D7. The PD checks for accidental text at approval.
- R13. Nothing in ImageGenerator, the image job, PropDesigner, BgSheet, children 1-2 or
  `copyProject` changes. Sheets and `imageGen/settings` are read only.

---

## 4. Data

`.../rc3Runs/{runId}/directions/{directionId}/storyboards/{storyboardId}` (`storyboardId` = job
ID):

| Field | Content |
|---|---|
| `status` | `running` / `blocked` / `review` / `failed` / `ready` |
| `directionDigest` | the approved direction's digest at submit |
| `model` | `{ provider, model }` |
| `providerProfile` | the D2 profile sent |
| `imageSettings` | `{ stylePrompt, stylePromptSource: 'imageGen' \| 'brief', aspectRatio, aspectSource }` |
| `storyboard` | 05 payload, or null |
| `issues` | 05 issues |
| `checkErrors` | D6 result |
| `storyboardDigest` | `contracts.digest(storyboard)` |
| `calls` | `[{ stage: '05', s3Key, promptVersion, usage, latencyMs, status }]` |
| `error`, `jobId`, `createdBy`, `createdAt` | |

`.../storyboards/{storyboardId}/frames/{shotId}`:

| Field | Content |
|---|---|
| `order` | shot index in the direction |
| `status` | `queued` / `drawing` / `done` / `failed` |
| `prompt`, `stylePrompt`, `aspectRatio` | what was sent (D7) |
| `references` | `[{ assetId, name, role, imageRef }]` |
| `missing` | entity IDs with no sheet (D8) |
| `imageKey`, `imageUrl` | current image; `imageKey` = S3 key |
| `history` | earlier `{ imageKey, imageUrl, drawnAt }` |
| `jobId`, `costUsd`, `latencyMs`, `error` | |
| `approval` | `{ imageKey, storyboardDigest, approvedBy, approvedAt } \| null`, page only |

S3: `rc3/{projectId}/{runId}/storyboard/{storyboardId}/05_storyboard.json` and
`.../frames/{shotId}/{frameJobId}.png`. Nothing else reads these; `copyProject` doesn't copy them.

---

## 5. Design

### 5.1 Inputs per call

| Call | Input |
|---|---|
| 05 | `script`; `direction` (the direction doc's `direction`); `assets` (its `assets`); `brief` (the run's); `provider_profile` (D2). System = `00_common.txt` + `05_storyboard.txt`, as children 1-2. |
| Image | D7. One call per frame job. |

### 5.2 Prompt template

`rc3_storyboard`, `version="v1"`, in `app/prompts/rc3_templates.py` like 01-03 (`_hash_extra` =
`COMMON_TEXT`, `STORYBOARD_TEXT`), registered in `ALL_PROMPT_TEMPLATES`, locked with
`python -m scripts.prompts lock`. The image wrapper `image_generation` v1 is reused unchanged.

### 5.3 Backend

- `JobType.RC3_STORYBOARD`, route `/api/v1/rc3-storyboard-jobs/{submit,status,cancel}`; submit
  re-checks the direction approval, reads `imageGen/settings` and the project doc for D7,
  creates the storyboard doc `running`.
- Handler `rc3_storyboard_generation.py`: 05 via `call_stage` → validate → on `ready`: D6 check,
  digest, write → if clean, create the frame docs `queued` and enqueue `RC3_FRAME` jobs.
- `JobType.RC3_FRAME`, route `/api/v1/rc3-frame-jobs/{submit,status,cancel}` (submit = redraw,
  refused unless the storyboard is `ready` and clean and the shot is in it); handler
  `rc3_frame_generation.py`: fetch reference images from `imageRef`s → `GeminiImageProvider`
  → `upload_image` → write the frame doc (`history` push on redraw). Missing reference fetch:
  frame `failed` with the asset named, not drawn without it (only D8's no-sheet case draws
  without).
- Pure logic in `app/core/rc3_storyboard.py`: payload, D6 check, image prompt / reference list,
  missing-per-shot. Frame and storyboard writers on `Rc3RunService` that refuse `approval`.

### 5.4 Frontend

- `Rc3Storyboard`, `Rc3Frame` types; `subscribeToRc3Storyboards`, `subscribeToRc3Frames`,
  `isRc3FrameApproved`, `isRc3StoryboardApproved`, `markRc3FrameApproved` in `rc3Runs.ts` (same
  `merge: true`, one-key pattern).
- Proxies `/api/rc3-storyboard/orchestrator/{submit,status,cancel}` and
  `/api/rc3-frame/orchestrator/{submit,status,cancel}`, copying child 2's (admin gate,
  `X-Internal-Secret`).
- `useRc3StoryboardOrchestrator` and `useRc3FrameOrchestrator` with the four standard
  refs/state.
- `StoryboardSection` under an approved direction: Run, storyboard list, per storyboard: status,
  model, image settings, issues, `checkErrors`, raw call link, shot grid (R8) with Redraw and
  Approve per shot, "storyboard approved" state.
- Copy through `translations.csv` and typed `t()`, Korean first.

---

## 6. Security

- Same as children 1-2: admin-only proxies, `X-Internal-Secret`, approvals written by the page
  with the session user only.
- The backend re-checks the direction approval before 05 and the storyboard state before any
  frame job, so a direct API call can't draw from an unapproved or rejected storyboard.
- Reference images are fetched only from the `imageRef`s in the direction's `assetSources`
  snapshot, never from URLs in the model's reply.

---

## 7. Risks and proof

| Risk | Proof |
|---|---|
| Gemini / Anthropic reject the storyboard schema | Same path as children 1-2; first sandbox run shows it. Rejection → `failed` with the raw request kept. |
| 05 reads the brief's unverified `provider_profile` and returns `blocked` | Recorded as a result; the separate D2 profile is the input the stage table names. If it blocks, the spec is revisited, not the prompt. |
| 05 writes long Korean `visual_instruction`; Gemini image 400s on long prompts (CLAUDE.md) | Frame records prompt length and the provider error; redraw retries one shot. No rewriting of 05 text. |
| Start frame shows later entrances or the finished action, or draws text | Not code-checkable; the PD checks at approval (README §5), redraw or rerun 05. |
| B never reached ImageGenerator, so no `stylePrompt` / `aspectRatio` | Fallbacks (D7) recorded in `imageSettings.*Source`; the admin sees which was used. |
| A sheet changed after the direction snapshot | Frames use the snapshot `imageRef`; a new sheet needs a new direction (child 2). |
| Cost: 60 s ≈ 15-25 shots, plus redraws | Per-frame `costUsd` recorded; the epic's cost cap is applied by the admin before the full run. |

Unit tests on the pure core: payload shape; D6 check (missing shot, reordered, duplicate, foreign
asset, over limit); image prompt and reference order; D7 fallbacks; missing-per-shot. Handler
tests with fake providers: ready → frames enqueued; review / blocked / check error → none
enqueued; schema failure; unapproved direction refused; frame draw, redraw (history, new key),
reference fetch failure. Frontend: approval pinning (approved → redraw → not approved),
storyboard-approved when all shots approved.

Done (intent measurement): one sandbox run on child 2's approved direction ends `ready` with a
clean frame check, every shot has an image, at least one redraw is exercised, and the PD records
per-shot approvals.

---

## 8. Open questions

- ~~D1-D11~~ Confirmed 2026-10-29.
- ~~Missing-sheet shot~~ Answered 2026-10-29: draw without, flag it (D8).
- ~~05 LLM~~ Answered: `run.model` (D1). ~~A's aspect / reference limit~~ Found: `imageGen/settings.aspectRatio`, `max_reference_images=10`.

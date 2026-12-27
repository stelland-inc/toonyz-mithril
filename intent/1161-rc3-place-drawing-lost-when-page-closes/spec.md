# Spec: A place drawing runs as a job, so it finishes after the page is closed

- **Issue:** #1161
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Isakh
- **Status:** accepted (2026-12-21)
- **Date:** 2026-12-21

Backend and frontend, `rc3-sheets` stage only. No prompt text change and no new UI text. The place document gets one
field props already have, `sheetDrawPending`.

---

## 1. Summary

The page stops drawing places itself. `drawBackground` submits a `background` job marked as RC3, and the worker
draws the same picture the page route draws today. The worker does not write the picture to the place; the page
applies a finished job once, in one transaction, as it does for characters and props.

## 2. Facts (from code, 2026-12-21)

1. `drawBackground` (`useRc3Sheets.ts:1142`) posts to `/api/generate_bg_sheet/generate-image`, uploads the returned
   base64 with `uploadBackgroundImage(..., nanoid(10))` (a new S3 key per draw, #1020 S8), then calls
   `applyBackgroundSheetDraw` (`rc3Sheets.ts:218`): one transaction writes the medium angle, `referenceImageRef`,
   `sheetDraw`, and the replaced picture into `sheetHistory`.
2. The route (`generate_bg_sheet/generate-image/route.ts`) draws with OpenAI when the page sends the text-to-video
   flow header and the `location_image` setting picks OpenAI. The text sent is: prompt, a line naming the connected
   places (each name passed through the person guard, refused ones left out), and "Do not include any of these:"
   with the style negative and the base negative. With a home picture it adds the "same home" or "next door" line
   and the picture. Otherwise it falls back to ModelsLab `z-image-turbo`.
3. The route checks a session, project owner or admin (`canWriteProject`) and the spend check (`/credits/spend-check`,
   `rc3_image_draw`) before drawing, and rejects a prompt with a person in it with 400 (`assertNoPersonAssoc`).
4. On 400 the page drops the person sentences and retries once, or shows them (edited prompt, or nothing left).
5. The route returns `promptProvenance` (`bgGenerateImageNegativeV1`, `bg-generate-image`), which the page records,
   and books the credit with `recordImageCredit` under the provider that drew.
6. `BgJobSubmitRequest` (`models/job.py:816`) has project, bg id, angle, name, prompt, aspect ratio, one
   `reference_url` and an API key. `create_bg_job` (`firestore.py:918`) stores `provider_id="gemini"` always.
7. `bg-jobs/submit` (`bg_jobs.py:34`) has no project access check, running guard or spend check.
   `prop-design-jobs/submit` has all three: `require_project_access`, `refuse_if_running`, `enforce_spend`
   (`rc3_image_draw`, count 1).
8. The worker (`bg_generation.py`) draws through `draw_provider(..., task="background_image")`: OpenAI, else Gemini
   (`gemini-3-pro-image`). It runs the person guard on the prompt and fails the job on a hit. It books the credit
   under the provider that drew (`drawn_by`). It names the S3 file `backgrounds/<project>/<bg>/<angle>_<ms>.png`, so
   each draw has its own key.
9. On success the worker writes `imageRef` into the place's `angles` (`bg_angle_service.update_angle_status`) as
   well as onto the job (`image_url`, `completed_at`).
10. `model_routing.py` already has a `location_image` task: `gpt-image-2.6-sunburst`, else `gemini-3-pro-image`.
11. The person guard rules are one file read by both sides (`person_exclusion_rules.json`).
12. Characters and props: `draw` resolves at submit, `markPropSheetDrawPending` records what the draw started from,
    and an effect applies the latest completed job per prop with `applyPropSheetDraw`. That transaction re-checks
    `shouldApplyCompletion` (the job's `completed_at` is newer than the sheet's `sheetDrawnAt`) and stamps
    `sheetDrawnAt` with `completed_at`, so a reload or second tab writes nothing twice.
13. Draw all (`useDrawAll.ts`) awaits `sheets.draw(row)` and then treats the row as running while its state is
    `generating`. It already works this way for props, whose `draw` returns at submit.
14. `subscribeToProjectBgJobs` returns every `background` job of the project. Its other listeners are stage 6 and the
    standalone bg tool; none opens on an RC3 project (intent).
15. The paid guard (`paidActions.ts`) lists `/api/bg/orchestrator/submit` as `sheet_draw` with no estimate, and
    `/api/generate_bg_sheet/generate-image` with the sheet estimate.

## 3. Decisions

| # | Decision | Why |
|---|---|---|
| D1 | When the `location_image` setting does not pick OpenAI, the job draws with Nano Banana Pro (`gemini-3-pro-image`), not z-image. | Intent D1. |
| D2 | `drawBackground` submits one job to `/api/bg/orchestrator/submit` (single, not batch). New optional fields: `source: "rc3"`, `task: "location_image"`, `negatives`, `connected_places`, `home` (`url`, `name`, `relation`: `home` / `connected`). Without them a job is as today. | Fact 6. Existing callers do not change. |
| D3 | An RC3 job draws through `task="location_image"`. On completion the job's `provider_id` is set to the provider that drew. | Facts 6, 8, 10. Credits and provenance name the real provider. |
| D4 | The worker builds the same text as the route (fact 2): connected line, "Do not include" line, home or next-door line, and the home picture as a reference image. Gemini gets the same text. The route's sentences are copied to Python, and one test checks both sides give the same text for the same input. | Places look the same as today. Gemini has no negative field either. |
| D5 | For `source: "rc3"` the worker does not call `update_angle_status` or write the place record. The picture stays on the job. | Fact 9: otherwise the replaced picture never enters `sheetHistory`. |
| D6 | The S3 key stays the worker's own (`<angle>_<ms>.png`). | Fact 8: already a new key per draw. |
| D7 | `bg-jobs/submit`, for `source: "rc3"` only, in this order: person guard on the prompt (400, the route's message); connected names the guard refuses are dropped, not refused; `require_project_access` (403); `refuse_if_running(project, "background", {bg_id, bg_angle})` (409 `already_running`); `enforce_spend(user, "rc3_image_draw", {count: 1})` (402). Then the job is created. | Facts 3, 4, 7. Nothing is charged or queued for a refused prompt. |
| D8 | `TARGET_FIELDS` gets `"background": ("bg_id", "bg_angle")`. | Fact 7: one drawing of a place at a time. |
| D9 | The paid guard entry for `/api/bg/orchestrator/submit` gets the sheet estimate and the same item key (`bgId`) as the place route, and `draw` asks ahead with that URL. | Fact 15: the confirmation shows a price and Draw all's ask-together still covers places. |
| D10 | After submit the page records what the draw started from on the place: a new `sheetDrawPending` field on `BackgroundDocument` (props have it, places do not) with `jobId`, `description`, `descriptionEn` and the prompt sent. A failure is only logged. | Fact 12. An edit saved while it draws does not change what the history says it was drawn from. |
| D11 | The page subscribes to the project's `background` jobs, keeps only `source: "rc3"`, and takes the latest per `bg_id`. A running job shows the row as drawing, a failed one shows its error (`sheetJobState`), a completed one is applied once. | Facts 12, 13, 14. Draw all needs no change. |
| D12 | `applyBackgroundSheetDraw` takes the job: it re-checks `shouldApplyCompletion` against the medium angle's `sheetDrawnAt` (where a place keeps it), uses `completed_at` as `drawnAt`, reads `sheetDrawPending` for the job (the row's text otherwise), clears it, and keeps an edited prompt as today. It returns null for a replay. | Fact 12. One apply even with a reload or second tab. |
| D13 | The page records prompt provenance when it applies a job (not on a replay), built as the route builds it, with the model from the job's provider. The worker books the credit; the page books nothing. | Fact 5. One provenance record and one credit per draw. |
| D14 | The page route keeps working for its other callers, and RC3 no longer calls it. | Intent: other callers out of scope. |

## 4. Requirements

Job and worker
- R1. With `source: "rc3"`, the request sent to the provider has the same text and home picture as the route sends
  for the same place today (OpenAI). With Gemini, the same text goes to `gemini-3-pro-image`.
- R2. An RC3 job never writes to `bgSheet/backgrounds/<bg>`. A job without `source` writes there as today.
- R3. A completed RC3 job holds `image_url`, `completed_at` and the provider that drew it, and its credit is booked
  once under that provider on the project.
- R4. Existing bg job callers send the same request and get the same result as before.

Submit
- R5. A prompt with a person in it gets 400 with the route's message, and no job, running record or charge.
- R6. A connected place name with a person in it is left out of the job, and the job is created.
- R7. A non-owner gets 403, a second drawing of the same place 409, an empty balance 402, in that order of checks.

Page
- R8. Close the tab while a place draws, reopen the step: the picture is there once, with the description and
  prompt the draw started from, and the replaced picture is in the history and can be restored.
- R9. Reload while a place draws: the row shows drawing until the job ends.
- R10. Two tabs open: a finished job is applied once.
- R11. A prompt edited while the place draws is kept.
- R12. The person guard flow behaves as today: automatic retry without the person sentences, the edited prompt
    error, and "nothing left".
- R13. A failed job shows its error on the card, and Draw all continues with the next place.
- R14. Draw all draws at most 3 at once, places included, with no change to `useDrawAll.ts`.
- R15. One provenance record per applied draw.

## 5. Risks

- **The two copies of the place text drift.** A later change to the route's lines does not reach the worker. The
  test in D4 fails when they differ.
- **The pending record is lost** (the `updateDoc` fails after submit). The history then uses the row's text at
  apply time, as props do.
- **A place drawn on Gemini looks different** from the ones drawn on OpenAI. Only when the setting picks Gemini (D1).
- **Queue wait.** Places now share the `openai_image` limit (4 at a time) with other picture jobs, so one can wait
  behind them. The card shows drawing meanwhile.
- **A job submitted before deploy.** Old page code still calls the route; it works as before.

## 6. Open questions

1. Production's provider setting (intent open question 1). D1 only changes places where it is `gemini`.
2. Under `auto`, is the provider fixed at submit or when the job runs? This spec decides at run time, as other
   picture jobs do. Fixing it at submit would mean storing it on the job and passing it to `draw_provider`.

# Intent: A place drawing is lost if the page is closed, because it does not run as a job

- **Author:** Rafi Isakh
- **Issue:** #1161 (follows #1158 D16; related #1001, #1020, #1053)
- **Type:** bug
- **Status:** accepted (2026-12-21)
- **Date:** 2026-12-21

## Problem

On the RC3 Sheets step (stage 41, `rc3-sheets`), characters and props are drawn as backend jobs: close the tab, and
the picture is there on the next visit. Places are not. `drawBackground` (`Rc3Script/hooks/useRc3Sheets.ts`) calls
`/api/generate_bg_sheet/generate-image`, waits for the picture, uploads it and saves it in one transaction. If the tab
is closed or reloaded before that ends, the picture is lost and the place still reads as not drawn.

1. **It is easier to hit now.** "Draw all remaining" (#1158) can have up to three places drawing at once. #1158 D16
   says "started jobs finish", which does not hold for places.
2. **A lost draw costs money.** Since 12-17 (#1164), RC3 places are drawn by OpenAI (`gpt-image-2.6-sunburst`,
   `location_image` task) when the setting picks OpenAI. Those draws are charged and pass the spend check (#1053)
   before they start. A picture lost to a closed tab has been paid for and never saved. ModelsLab `z-image-turbo`
   is no longer used for places.

## Proposed outcome

- A place drawing that has been submitted finishes after the tab is closed or reloaded, and its picture shows on the
  next visit.
- A reload while a place is drawing still shows it as drawing.
- Places drawn by OpenAI look the same as today: same model, prompt, home picture, connected places, negatives and
  size.
- The person guard, edited prompts, earlier pictures (`sheetHistory`) and restore work as today.
- Access and spend checks match today's route: owner or admin, and the balance checked before the draw.
- Draw and Draw all both get this, with no change to the Draw all queue.

## Affected users and systems

- Users: PD.
- Pipelines and project types: every project type whose stage list includes `rc3-sheets`.
- Stages: Sheets (41) only. No RC3 project has stage 6 (`bg-sheet`): `RC3_STAGES` in `config/projectTypes.ts` is
  1, 2, 40-45. The three listeners on a project's `background` jobs (stage 6 in text-to-video and webnovel trailer,
  and the standalone bg tool on its own session project) never open on an RC3 project.
- Frontend: `useRc3Sheets.ts` (`drawBackground`, applying a finished job), the bg job submit route.
- Backend: the bg job model and `create_bg_job`, `bg_jobs.py` submit, `bg_generation.py` worker.
- Data: new optional fields on `background` job documents. The place document gets `sheetDrawPending`, as props
  have, to record what a draw started from.
- Prompts: none. The place prompt text moves from the page route to the worker unchanged.

## Constraints

- Every draw is paid: a job is created only after the access and spend checks pass, and a finished job is applied
  exactly once, even with a reload or a second tab open.
- A job draws exactly what the page route draws today for the same place and provider.
- The picture a draw replaces must enter `sheetHistory` (#1020), so the worker must not write the place's `imageRef`
  for RC3 jobs.
- The person guard answers at submit (400), so the page's drop-and-retry and its error display keep working.
- Existing bg job callers (Gemini or OpenAI through `background_image`, picture written by the worker) do not change.
- RC3 jobs carry a marker (for example `source: "rc3"`), so a `background` job listener can tell them apart if a
  project ever has both stage 41 and stage 6.

## Out of scope

- A server-side Draw all that starts new sheets after the page is closed.
- Changing the provider or model for places, beyond the Nano Banana Pro fallback (D1).
- Moving other users of `generate_bg_sheet/generate-image`.
- Removing that route's unused ModelsLab branch (a follow-up).
- Cancelling a drawing that has already started.

## Measurement

No metric. Check on sandbox: start a place drawing, close the tab, reopen the step, and the picture is there once,
with the right description and prompt. Redraw it, and the replaced picture can be restored.

## Decisions (2026-12-21)

- **D1.** When the `location_image` setting does not pick OpenAI, a place job draws with Nano Banana Pro
  (`gemini-3-pro-image`), the backend's fallback for every picture task. It does not fall back to ModelsLab
  `z-image-turbo`, as the page route does today. Places drawn this way look different and are charged per draw.

## Open questions

1. Is production's `AI_DEFAULT_PROVIDER` (or `LOCATION_IMAGE_PROVIDER` / `IMAGE_DRAW_PROVIDER`) `auto`/`openai`, or
   still `gemini`? With `gemini`, D1 changes places in production from z-image to Nano Banana Pro.
2. Under `auto`, is the provider fixed when the job is submitted or when it runs?

# Plan: A place drawing runs as a job, so it finishes after the page is closed

Source: intent/1161-rc3-place-drawing-lost-when-page-closes/intent.md, spec.md
Issue: #1161
Status: accepted (2026-12-21)
Date: 2026-12-21

Two pull requests. Part 1 (backend) changes nothing for anyone until a request carries `source: "rc3"`, so it can
merge and deploy first. Part 2 (frontend) switches the page over and must not deploy before Part 1.

## Files that change

| File | Change | Req |
|------|--------|-----|
| `mithril-backend/app/models/job.py` | `BgJobSubmitRequest` and `JobDocument`: optional `source`, `task`, `negatives`, `connected_places`, `home` (D2) | R1, R4 |
| `mithril-backend/app/services/firestore.py` | `create_bg_job` stores the new fields | R1, R4 |
| `mithril-backend/app/api/routes/bg_jobs.py` | `submit`: for `source: "rc3"`, the checks of D7 in order | R5–R7 |
| `mithril-backend/app/services/rc3_running_guard.py` | `TARGET_FIELDS["background"] = ("bg_id", "bg_angle")` (D8) | R7 |
| `mithril-backend/app/workers/handlers/bg_generation.py` | RC3 jobs: `location_image` task, place text, home picture, no place write, real `provider_id` (D3–D5) | R1–R3 |
| `mithril-backend/app/workers/handlers/place_text.py` (new) | the route's lines in Python: connected, "Do not include", home, next door (D4) | R1 |
| `mithril-backend/tests/fixtures/place_text_cases.json` (new) | inputs and the exact text expected, read by both sides' tests | R1 |
| `mithril-backend/tests/test_bg_rc3_jobs.py` (new) | submit checks, worker request, no place write, credit, existing callers | R1–R7 |
| `mithril-backend/tests/test_rc3_running_guard.py` | the `background` target | R7 |
| `src/lib/ai/placeLines.ts` (new) | the route's line helpers moved out of `route.ts`, unchanged | R1 |
| `src/app/api/generate_bg_sheet/generate-image/route.ts` | imports the helpers from `placeLines.ts`; no behaviour change | R1 |
| `src/app/api/bg/orchestrator/submit/route.ts` | passes the new fields through; passes 400/402/403/409 bodies through as they are | R5–R7 |
| `src/lib/paid/paidActions.ts` | sheet estimate and `bgId` item key on the bg submit entry (D9) | R14 |
| `src/components/Mithril/services/firestore/types.ts`, `jobQueue.ts` | `sheetDrawPending` on `BackgroundDocument`; new job fields on `JobQueueDocument` | R8 |
| `src/components/Mithril/services/firestore/rc3Sheets.ts` | `markBackgroundSheetDrawPending` (new); `applyBackgroundSheetDraw` takes the job (D10, D12) | R8, R10, R11 |
| `src/components/Mithril/Rc3Script/utils/sheetJobs.ts` | `latestRc3PlaceJob` by `bg_id`, `source: "rc3"` only | R9 |
| `src/components/Mithril/Rc3Script/hooks/useRc3Sheets.ts` | `drawBackground` submits; bg job subscription and apply effect; provenance on apply (D11, D13) | R8–R15 |
| tests next to each changed frontend file, `src/lib/ai/placeLines.test.ts` (new) | as below | all |

## Part 1: backend (one PR)

1. **Job fields.** Add the optional fields to the request, the job document and `create_bg_job`.
   Done when: an existing bg submit stores the same document as before (test on the stored dict).
2. **Place text.** Write `place_text.py` from the route's helpers. Add `place_text_cases.json`: no extras, connected
   only, home, next door, a refused connected name, a style negative. Python test asserts each case.
   Done when: every case matches.
3. **Worker.** For `source: "rc3"`: draw with `task="location_image"`, build the text with `place_text.py`, send the
   home picture as the reference with its label, skip `update_angle_status` and the place record, set `provider_id`
   to `drawn_by` on completion. Without `source`, nothing changes.
   Done when: R1–R4 tests pass with a faked provider, for OpenAI and for Gemini (`gemini-3-pro-image`).
4. **Submit.** Person guard on the prompt (400, the route's message), drop refused connected names,
   `require_project_access`, `refuse_if_running("background", {bg_id, bg_angle})`, `enforce_spend`. Add the
   `background` target to `TARGET_FIELDS`.
   Done when: R5–R7 pass, including "no job created and no charge" for each refusal, and a submit without `source`
   runs none of them.
5. **Checks.** `pytest` for the touched tests, then the full backend suite.
   Done when: green, apart from failures that also fail on `main`.

## Part 2: frontend (one PR, after Part 1 is deployed)

6. **Shared lines.** Move `connectedLine`, `homeLine`, `nextDoorLine` and the "Do not include" line from `route.ts`
   into `placeLines.ts`. `placeLines.test.ts` reads `place_text_cases.json` and asserts the same text.
   Done when: the route's existing tests and the new one pass, with no change to what the route sends.
7. **Submit route and paid guard.** Pass the new fields through `/api/bg/orchestrator/submit`, and the backend's
   error bodies with their status. Give the paid entry the sheet estimate and the `bgId` key.
   Done when: route test for each status, and `paidActions.test.ts` shows one confirmation for one place.
8. **Firestore.** `markBackgroundSheetDrawPending`, and `applyBackgroundSheetDraw` taking the job: re-check
   `shouldApplyCompletion` against the medium angle's `sheetDrawnAt`, stamp `completed_at`, read and clear the
   pending record, keep an edit. Return null for a replay.
   Done when: `rc3Sheets.test.ts` covers apply, replay (null), pending for another job (row text used), and an edit
   saved while drawing.
9. **Hook.** `drawBackground` keeps its prompt building and person guard retry, then submits and records the pending
   record. Subscribe to the project's bg jobs, keep `source: "rc3"`, latest per `bg_id`, set row state with
   `sheetJobState`, apply completed jobs once (processed set plus the transaction), record provenance on a real apply.
   Done when: `useRc3Sheets.test.ts` covers R8–R13 and R15 with faked jobs, and `useDrawAll.test.ts` passes
   unchanged with places that finish later (R14).
10. **Checks and sandbox.** Lint, `npx tsc --noEmit`, `npm run test`. On sandbox this draws real, paid pictures, so
    ask before running it. Draw one place and close the tab; reopen. Redraw it and restore the old picture. Run Draw
    all with three places and reload in the middle.
    Done when: each picture lands once, the history holds the replaced one, and the cards show drawing after reload.

## Risks

| Risk | Mitigation |
|------|------------|
| **Riskiest: step 3.** A missed branch lets the worker write an RC3 picture to the place, and the history loses the replaced one | Test that an RC3 job makes no write under `bgSheet/backgrounds`, and that a job without `source` still does |
| The place text drifts between the two sides | One fixture file, asserted by both test suites (steps 2 and 6) |
| Part 2 deploys before Part 1 | The backend ignores unknown fields, so places would draw and write as stage 6 does, and the replaced picture would be lost. The Part 2 PR says "deploy after Part 1" and is merged only then |
| `useRc3Sheets.ts` is large and changed often | Draw and apply code stay in their own blocks; the prop effect is not touched |
| A Gemini draw differs in look | Only where the setting picks Gemini (spec D1); the sandbox check runs on OpenAI |

## Rejected alternatives

- **Add a z-image text-to-image call to the backend:** z-image is no longer used for places (spec D1).
- **Let the worker write the picture and the history:** moves #1020's history and restore rules into Python, two
  copies of the same rules.
- **Keep the page route and retry on reload:** a picture already paid for is still lost, and a retry pays again.
- **A new job type for RC3 places:** a new worker and queue for what the bg job already does; the `source` marker is
  enough to keep them apart.

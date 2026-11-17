# Plan: Let the PD read and edit an RC3 clip's prompt in the page

Source: intent/998-rc3-clip-prompt-cannot-be-fixed/intent.md, spec.md
Issue: #998 (child 4 of #994)
Status: done (sandbox-verified by Rafi 2026-11-16)
Date: 2026-11-03

## Context
The video step sends 06's `provider_prompt` to Seedance as written, and the page doesn't show it
until a clip exists. This plan:

- adds a checked, synchronous prompt edit route on the video plan, modelled on #997's storyboard
  edit;
- shows each shot's prompt before any clip is sent, with an editor;
- adds one condition to the clip-current rule in TS and Python: the clip's recorded
  `providerPrompt` must equal the plan's current prompt (spec D3);
- leaves the handlers unchanged (D7).

**Requirement IDs.** Spec decisions D1-D9; intent outcomes O1-O9.

**Tree.** No uncommitted code under `mithril-backend/app` or `src/`, so no step 0 is needed. The
`.env.sandbox.example` deletion stays out of these commits.

**Deviation from the spec.** The plan adds a separate `isRc3ClipPromptCurrent(clip, plan)`
helper, so the page can tell "made from an older prompt" apart from today's frame/storyboard
stale label. The spec has only the combined rule.

## Files that change

**Backend** (`mithril-backend/`)
| File | Change | Req |
|---|---|---|
| `app/core/rc3_video.py` | `Rc3PromptEditError`; `current_prompt(plan_doc, shot_id)`; `apply_prompt_edit`, `reset_prompt`, `reset_prompts` (pure, modelled on `rc3_storyboard.apply_frame_edit` / `reset_frame` / `reset_storyboard`); `clip_is_current(clip, frame, storyboard_doc, plan_doc)` per D3 | D2 D3 D5 O2 O5 O7 O9 |
| `app/models/job.py` | `Rc3PromptEditRequest` / `Rc3PromptEditResponse` next to `Rc3VideoRequestJobSubmitRequest` (:1919): `base_revision: int`, `shot_id`, `prompt`, `reset`, `reason`, `editor` | D2 D4 |
| `app/services/firestore.py` | `Rc3RunService.apply_prompt_edit`, a transaction copied from `apply_storyboard_edit` (:5387). It re-reads the plan, checks D1 status and the `promptRevision` lock (missing = 0), sets `modelGeneration` once, writes `generation`, `promptRevision + 1` and `edited`, and appends to `edits` with `ArrayUnion` (cap 500, `edit_limit`). It never touches clip docs. | D1 D4 D5 D9 |
| `app/api/routes/rc3_video_request_jobs.py` | `POST /edit`: reads run, direction, storyboard and plan; D1 checks (`_refuse_stale_direction` / `_refuse_stale_storyboard` codes, plan `storyboardDigest` vs storyboard); D6 via `list_clips` (`plan_busy` on queued / submitting / generating); core edit; `check_generation_response(contracts.wrap(new), plan_doc["plan"])`; service write. Error map like `rc3_storyboard_jobs.py:108`. | D1 D2 D6 O3 O6 O8 |
| `tests/test_rc3_video_core.py` | Edit core cases; new `clip_is_current` cases; existing ones move to the 4-argument signature | D2 D3 D5 |
| `tests/test_rc3_video_route.py` | Edit route and service cases | D1 D4 D6 |
| `tests/test_rc3_clip_handler.py` | Redo after an edit sends and records the edited prompt | O4 |

**Frontend** (`src/`)
| File | Change | Req |
|---|---|---|
| `components/Mithril/services/firestore/types.ts` | `Rc3PromptEdit`; `Rc3VideoPlan` gains optional `promptRevision`, `modelGeneration`, `edited`, `edits` | O7 O9 |
| `components/Mithril/services/firestore/rc3Runs.ts` | `toRc3VideoPlan` defaults (`promptRevision` 0); `rc3CurrentPrompt(plan, shotId)`; `isRc3ClipPromptCurrent(clip, plan)`; `isRc3ClipCurrent(clip, frame, storyboard, plan)` per D3 | D3 O5 O9 |
| `.../firestore/__tests__/rc3Runs.test.ts` | Helper, default and current-rule cases, matching step 2's cases | D3 |
| `components/Mithril/Rc3Script/utils/video.ts` (new) + test | `isRc3PlanPromptEditable(plan, storyboard, clips)` (D1 + D6 on the page); `promptDiffersFromModel(plan, shotId)` | D1 D6 |
| `app/api/rc3-video-request/orchestrator/edit/route.ts` (new) + `routes.test.ts` | Proxy, a copy of `rc3-storyboard/orchestrator/edit`; editor taken from the session only | D2 |
| `components/Mithril/Rc3Script/hooks/useRc3PromptEdit.ts` (new) + test | Copy of `useRc3StoryboardEdit`: `save(shotId, prompt, reason)`, `reset(shotId?)`, `pending`, `errorCodes`, `conflict` | D2 D4 |
| `components/Mithril/Rc3Script/components/ClipPromptEditor.tsx` (new) + test | Textarea, reason, Save / Cancel, edited badge, original disclosure, reset prompt / reset all (with confirm), error codes, 409 notice, edit log | O1 O2 O7 |
| `components/Mithril/Rc3Script/components/VideoSection.tsx` (+ test) | `ShotRow` shows `rc3CurrentPrompt` before any clip exists. "Sent with" shows only when it differs. Mounts the editor when editable. "Made from an older prompt — redo" label. Callers at :122 and :337 pass `plan`. | O1 O4 O5 D3 D8 |
| `public/translations.csv` + `src/lib/i18n/translations.generated.ts` | `rc3_video_prompt_*` keys (ko + en), regenerated | — |

## Order of work
Backend first, then frontend. Each step leaves the tree green.

1. **Edit core** (D2, D5). Done when `test_rc3_video_core.py` covers:
   - an edit changes only that shot's prompt, and job IDs and order stay as they were;
   - whitespace returns `empty_text`, an unknown shot returns `shot_not_found`, and an unchanged
     prompt returns `nothing_to_change`;
   - the resets restore `modelGeneration`, and a missing copy returns `no_model_generation`;
   - `current_prompt` returns `None` for an unknown shot.
2. **Clip-current rule, Python** (D3). Done when tests show:
   - the existing frame and storyboard cases pass on the new signature (unedited plan);
   - editing A makes A's clip stale and keeps B's current;
   - editing A back to its original makes it current again;
   - a clip with no `providerPrompt` is not current.
3. **Models + `apply_prompt_edit`** (D1, D4, D5, D9). Done when service tests on fake Firestore
   show:
   - `modelGeneration` is set once and `promptRevision` goes 0 → 1 → 2 on a doc that had no
     revision field;
   - clip docs are untouched;
   - a stale `base_revision` returns `plan_changed`;
   - the 501st record returns `edit_limit`.
4. **`POST /rc3-video-request-jobs/edit`** (D1, D2, D6, O3, O8). Done when
   `test_rc3_video_route.py` shows:
   - 200 with the new revision;
   - 409 `plan_not_editable` for a `review`, `blocked`, `failed` or `running` plan;
   - 409 `storyboard_changed` for a plan pinned to an old digest, and `direction_changed` /
     `script_changed` for a stale storyboard;
   - 409 `plan_busy` for each of queued, submitting and generating;
   - 422 `check_failed` with nothing written, forced by a malformed generation fixture;
   - 404 `plan_not_found` / `shot_not_found`.
5. **Clip path after an edit** (O4, D7). Done when `test_rc3_clip_handler.py` shows a Redo after
   an edit sends the edited prompt in the Seedance submit and records it as `providerPrompt`,
   and the full `pytest` passes. **The backend can go up as a PR here.**
6. **Frontend types + helpers** (D1, D3, D6, O9). Done when `npx tsc --noEmit` passes and tests
   show:
   - an old plan doc loads, with `promptRevision` 0;
   - `isRc3ClipCurrent` mirrors step 2's cases;
   - `isRc3PlanPromptEditable` is false for a non-ready, stale or busy plan.
7. **Edit proxy** (D2). Done when the `routes.test.ts` edit cases pass: kill-switch off returns
   404, no session returns 401, the body is forwarded, and the editor comes from the session
   even if the client sends one.
8. **`useRc3PromptEdit`** (D2, D4). Done when the hook test covers success, 422, 409 and a
   network error.
9. **Copy** (i18n). Done when `npm run i18n:check` and `npm run i18n:generate -- --check` pass.
10. **`ClipPromptEditor` + `VideoSection` wiring** (O1, O2, O4, O5, O7, D8). Done when component
    tests cover:
    - the prompt shows with no clip;
    - "Sent with" shows only when the prompts differ;
    - a save sends `baseRevision`, `shotId` and `prompt`;
    - length and references are read-only;
    - error codes show on the row, and a 409 shows a notice;
    - the badge and original show only when the prompt differs from `modelGeneration`;
    - reset all needs a confirm;
    - the editor is absent when not editable;
    - the "older prompt" label shows, Redo is still enabled, and play-all skips the stale clip.

    Also done when `npm run lint` exits 0 and `npm run test` passes.
11. **Sandbox check** (intent Measurement 1-6). Deploy the backend, then the frontend, to
    sandbox. Use one `ready` plan with at least two shots, and read one old clip doc first to
    confirm it has `providerPrompt`.
    - Edit one prompt before any clip exists.
    - Confirm an empty prompt is blocked with its code.
    - Generate or Redo one shot (a paid Seedance call, about $0.61 per 5s; **confirm before
      running**). Its clip doc should record the edited prompt.
    - Edit a shot that has a done clip. That clip should show stale and the other shot's clip
      stay current. Redo it.
    - Confirm the editor is hidden and the proxy returns 409 `plan_busy` while a clip is
      generating.
    - Confirm the original prompt and the edit log are visible.

    Done when all six results are recorded here with the plan ID.

## Risks
| Risk | Why it matters | Mitigation |
|---|---|---|
| **Riskiest: the clip-current rule change (steps 2, 6)** | It decides stale labels and play-all. A wrong rule hides good clips or plays stale ones. | It only adds a condition that every unedited plan meets. Existing tests run unchanged on old-shape docs. TS and Python compare stored strings, with no builder to port. |
| An old clip doc with no `providerPrompt` | It would show stale | The handler writes it at `submitting` (`rc3_clip_generation.py:269`), so every clip since #983 has it. Step 11 reads one old clip doc first. If one is missing, it fails closed and the fix is a Redo. |
| Race: an edit lands between the busy check and a new clip queueing | Mixed prompts in one chain | D7: each clip records the prompt it sent, so it shows stale at worst. The window is narrow, and that is accepted. |
| `promptRevision` lock on concurrent PDs | Lost update | The increment happens inside the transaction, and the lock is checked there too. |
| Callers miss the new `plan` argument | Compile error or silent stale | TypeScript makes it a required argument (tsc fails). Python has no non-test caller. |

## Rejected alternatives
- **Lock on a `generationDigest`.** The page would need a port of `contracts.digest`, the
  canonical JSON hash. The counter does the job with no port and no migration.
- **Per-shot `base_prompt` as the lock.** It doesn't cover reset-all, and two different locks is
  worse than one.
- **A fail-closed prompt guard in the clip handler.** It would throw away a paid clip, and the
  recorded prompt already makes it honest (D7).
- **Allow edits on queued shots mid-chain.** Rejected by the intent decision.
- **Let an edit lift a `review` plan to ready.** Rejected by the intent decision.
- **A Taskiq job for the edit.** There is no model call.

## Proof
- D1 (ready + current only): route 409 tests; `isRc3PlanPromptEditable` test; editor-absent test
- D2 (one shot, prompt only): core, route, proxy and hook tests
- D3 (clip current needs the prompt to match): `test_rc3_video_core.py`, `rc3Runs.test.ts`,
  `VideoSection.test.tsx`
- D4 (revision lock): service and route tests, hook 409 test
- D5 (`modelGeneration` once, resets): core and service tests
- D6 (`plan_busy`): route test for each of the three in-flight statuses
- D7 (no handler guard): `test_rc3_clip_handler.py` unchanged except the Redo case
- D8 (Generate skips stale done clips): existing clip creator tests green, plus a `VideoSection`
  case
- D9 (`edited` tag): service test
- O1-O9: sandbox step 11. O9 is also covered by the old-shape doc tests in steps 2 and 6.
- Gates: `npx tsc --noEmit`, `npm run lint` exit code 0, `npm run test`,
  `npm run i18n:generate -- --check`, backend `pytest`

## Out of scope
As in the intent and spec §8: durations, references, the job list and the cost cap; accepting a
`review` plan; storyboard edits; the 06 template; auto-redo; prod.

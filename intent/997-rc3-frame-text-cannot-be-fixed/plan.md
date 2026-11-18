# Plan: Let the PD edit an RC3 frame's text in the page

Source: intent/997-rc3-frame-text-cannot-be-fixed/intent.md, spec.md
Issue: #997 (child 3 of #994)
Status: accepted
Date: 2026-11-03

## Context
RC3's storyboard step shows 05 frame text read-only, so fixing one start state means a paid 05
rerun that redraws and unapproves every frame. Frame approval today pins the whole
`storyboardDigest`, so a hand edit (once the digest is recomputed) would clear every shot.

This plan adds a synchronous, checked storyboard edit route and a frame editor (mirroring #996),
and changes the frame approval rule (TS + Python) from "storyboard digest matches" to "image
matches and was drawn from the current text" (spec D3). Video-request and clip handlers get a
fail-closed storyboard-digest guard (D8).

**Requirement IDs.** Spec decisions D1-D10; intent outcomes O1-O10.

**Pre-step: dirty tree.** `app/core/rc3_video.py`, `handlers/rc3_video_request_generation.py`
and their tests carry uncommitted #983 work (`fill_to_target`). This plan edits the same files.
Commit or stash that work first, so child 3's diff stays its own.

## Files that change

**Backend** (`mithril-backend/`)
| File | Change | Req |
|---|---|---|
| `app/core/rc3_storyboard.py` | `Rc3StoryboardEditError`; `frame_prompt(frame)` (used by `frame_request`, no output change); `apply_frame_edit`, `reset_frame`, `reset_storyboard`. Pure. Modelled on `rc3_direction.apply_shot_edit` / `reset_shot` / `reset_all` (`rc3_direction.py:236-351`). | D2 D5 O1 O2 O8 |
| `app/core/rc3_video.py` | `frame_approved` per D3 (drop storyboard-digest compare; require `frame.prompt == frame_prompt(storyboard frame for frame.shotId)`); new `frame_image_current` (D4). `storyboard_approved` / `clip_is_current` unchanged callers. | D3 D4 O5 O6 O10 |
| `app/models/job.py` | `Rc3StoryboardEditRequest` / `Rc3StoryboardEditResponse` beside `Rc3DirectionEditRequest` (:1787); `fields: dict` like #996 | D2 |
| `app/services/firestore.py` | `Rc3RunService.list_video_plans(project_id, run_id, direction_id, storyboard_id)` (none exists); `apply_storyboard_edit` transaction copied from `apply_direction_edit` (:5178): re-read run + direction + storyboard, D1 (ready/clean, `direction_is_current`, `storyboard_is_current`), lock on `storyboardDigest`, `modelStoryboard` once, write `storyboard`/`storyboardDigest`/`checkErrors`/`edited`, `ArrayUnion` `edits`, cap 500 (`edit_limit`), never `approval` or frame docs. | D1 D5 O4 O8 O9 |
| `app/api/routes/rc3_storyboard_jobs.py` | `POST /edit`: read docs, D1, D7 via `list_video_plans` (`storyboard_busy`), core edit, `validate("storyboard", contracts.wrap(...))` + `check_frames(new, direction.direction, providerProfile.reference_limit)`, `storyboard_digest`, service write. `_edit_error` map like `rc3_direction_jobs.py:95`. | D1 D2 D7 O3 O4 |
| `app/workers/handlers/rc3_calls.py` | `storyboard_changed_since(...)` + `STORYBOARD_CHANGED_MESSAGE`, beside `direction_changed_since` (:105), same fail-open rule | D8 |
| `app/workers/handlers/rc3_{video_request,clip}_generation.py` | Call it next to `direction_changed_since` (:166, :301) with `plan.storyboardDigest`; fail `storyboard_changed`, write nothing | D8 O7 |
| `tests/test_rc3_storyboard_core.py` | Core + `frame_prompt` cases | D2 D5 |
| `tests/test_rc3_video_core.py` | New approval rule cases | D3 D4 |
| `tests/test_rc3_storyboard_route.py` | Edit route + service cases | D1 D2 D7 |
| `tests/test_rc3_{video_request,clip}_handler.py` | Storyboard digest moves mid-job → fail, nothing written | D8 |

**Frontend** (`src/`)
| File | Change | Req |
|---|---|---|
| `components/Mithril/services/firestore/types.ts` | `Rc3FrameTextField`, `Rc3StoryboardEdit`; `Rc3Storyboard` (:3105) gets optional `modelStoryboard`, `edited`, `edits` | O8 O10 |
| `components/Mithril/services/firestore/rc3Runs.ts` | `toRc3Storyboard` (:265) defaults; `rc3FramePrompt`; `isRc3FrameImageCurrent`; `isRc3FrameApproved` (:366) per D3. `isRc3StoryboardApproved` / `isRc3ClipCurrent` untouched. | D3 D4 O5 O6 O10 |
| `components/Mithril/Rc3Script/utils/storyboard.ts` (new) + test | `isRc3StoryboardEditable(storyboard, direction, run, plans)` (D1 + D7 on the page); `frameDiffersFromModel` | D1 D7 |
| `.../firestore/__tests__/rc3Runs.test.ts` | Helper + default + approval cases; shared prompt fixture with the Python test | D3 D4 |
| `app/api/rc3-storyboard/orchestrator/edit/route.ts` (new) + `routes.test.ts` | Proxy, copy of `rc3-direction/orchestrator/edit`; editor from session only | D2 |
| `components/Mithril/Rc3Script/hooks/useRc3StoryboardEdit.ts` (new) + test | Copy of `useRc3DirectionEdit`: `save(shotId, fields, reason)`, `reset(shotId?)`, `pending`, `errorCodes`, `conflict` | D1 D2 |
| `components/Mithril/Rc3Script/components/StoryboardFrameEditor.tsx` (new) + test | Two textareas, reason, Save/Cancel, edited badge, original disclosure, reset frame / reset all (confirm), codes, 409 notice, edit log. Sends only changed fields. | O1 O2 O8 |
| `components/Mithril/Rc3Script/components/StoryboardSection.tsx` (+ test) | Mount editor when editable; frame card: "drawn from older text — redraw" hides Approve keeps Redraw; "approved an earlier version" | O5 O6 D4 |
| `components/Mithril/Rc3Script/components/VideoSection.test.tsx`, `hooks/useRc3Upstream.test.ts` | Tests only: edited storyboard → plan shows `plan-stale`; storyboard not passed until re-approved | O7 D9 |
| `public/translations.csv` + `src/lib/i18n/translations.generated.ts` | `rc3_storyboard_edit_*` keys (ko + en), regenerated | — |

## Order of work
Backend first, then frontend. Each step leaves the tree green.

0. **Clean tree.** #983 `fill_to_target` work committed or stashed (ask Rafi which). Done when
   `git status` shows no changes under `mithril-backend/app/core/rc3_video.py` /
   `rc3_video_request_generation.py`.
1. **Storyboard core** (D2, D5). Done when `pytest tests/test_rc3_storyboard_core.py` covers:
   each field alone and both; whitespace → `empty_text`; `shot_id` / `asset_ids` / other key →
   `unknown_field`; unknown shot → `shot_not_found`; no change → `nothing_to_change`; resets
   restore `modelStoryboard`, missing copy → `no_model_storyboard`; `frame_prompt` equals the
   prompt `frame_request` returned before the change (fixture).
2. **Approval rule, Python** (D3, D4). Done when `test_rc3_video_core.py` shows: unedited
   storyboard's approved frames stay approved (old-shape docs, existing tests unchanged); edit A
   clears A keeps B; A edited back restores A; stale `prompt` on a done frame → not approved and
   `frame_image_current` false; redraw with new `imageKey` → old approval doesn't count;
   `storyboard_approved` / `clip_is_current` follow.
3. **Models + `list_video_plans` + `apply_storyboard_edit`** (D1, D5). Done when service tests
   (fake Firestore) show: `modelStoryboard` set once; `approval` and frame docs untouched; stale
   `base_digest` → `storyboard_changed`; `review` / `failed` / `checkErrors` →
   `storyboard_not_editable`; stale direction → `script_changed`; stale storyboard →
   `direction_changed`; 501st record → `edit_limit`.
4. **`POST /rc3-storyboard-jobs/edit`** (D1, D2, D7, O3, O4). Done when route tests show: 200
   with new digest, `checkErrors: []`; empty string → 422 `check_failed` (schema `minLength`),
   nothing written; 409 for each D1 case and `storyboard_busy` with a running plan; 404
   `storyboard_not_found` / `shot_not_found`.
5. **Handler guards** (D8). Done when the video-request and clip handler tests show a storyboard
   digest changed mid-job fails `storyboard_changed` with no output; clip creator still refuses
   a plan pinned to the old digest; full `pytest` passes. **Backend PR-able here.**
6. **Frontend types + helpers** (D1, D3, D4, D7, O10). Done when `npx tsc --noEmit` passes and
   tests cover: old storyboard loads; `rc3FramePrompt` matches the Python fixture;
   `isRc3FrameApproved` / `isRc3FrameImageCurrent` mirror step 2's cases;
   `isRc3StoryboardEditable` false for non-ready, failing, stale, running-plan.
7. **Edit proxy** (D2). Done when `routes.test.ts` edit cases pass (kill-switch 404, no session
   401, forwarding, editor from session even if client sends one).
8. **`useRc3StoryboardEdit`** (D1, D2). Done when hook test covers success, 422, 409, network
   error.
9. **Copy** (i18n). Done when `npm run i18n:check` and `npm run i18n:generate -- --check` pass.
10. **`StoryboardFrameEditor` + `StoryboardSection` wiring** (O1, O2, O5, O6, O8, D4). Done when
    component tests cover: save sends `baseDigest` and only changed fields; `shot_id` / sheets
    read-only; codes on the frame; 409 notice; badge + original only when differing from
    `modelStoryboard`; reset all needs confirm; editor absent when not editable; "drawn from
    older text" hides Approve, keeps Redraw; "approved an earlier version" renders.
11. **Video step tests** (O7, D9). Done when `VideoSection.test.tsx` shows `plan-stale` after an
    edit and `useRc3Upstream.test.ts` drops the storyboard until every frame is re-approved;
    `npm run lint` exits 0; `npm run test` passes.
12. **Sandbox check** (intent Measurement 1-7). Deploy backend then frontend to sandbox. On one
    storyboard with every frame approved and a video plan: edit one `start_state`; digest moves,
    that shot unapproved, others approved; old image marked, Approve hidden; empty
    `visual_instruction` blocked with its code; redraw (one Gemini image call, ~$0.13 — confirm
    before running), new `prompt` matches, approve; plan shows stale and a video request via
    `curl` to the proxy is refused; original + edit log visible. Done when all 7 recorded here
    with the storyboard ID.

## Risks
| Risk | Why it matters | Mitigation |
|---|---|---|
| **Riskiest: approval rule change (steps 2, 6)** | Gates video submit on both sides; a wrong rule either blocks approved storyboards or lets a stale frame through | Only drops the digest compare and adds the prompt compare. Step 2 runs every existing `frame_approved` / `storyboard_approved` / `clip_is_current` test unchanged on old-shape docs. Shared prompt fixture keeps TS and Python identical. |
| A frame doc with no `prompt` (failed before drawing, or hand-made) | Would never count as approved | Only `status == "done"` frames can be approved, and the handler writes `prompt` before `done` since #982. Step 2 covers a done frame without `prompt` → not approved (fail closed). Sandbox step 12 reads one old frame doc first. |
| Dirty #983 work in the same files | Mixed diffs, accidental commit of unreviewed work | Step 0. |
| Video-request/clip guard false-positive | Wastes a paid 06 or Seedance call | Fail open when either digest is missing, like `direction_changed_since`; plans always pin `storyboardDigest` (`firestore.py:2402`). |
| D7 race: plan submit lands between busy check and transaction | Its 06 call fails closed via D8 | Accepted, narrow window. |
| `check_frames` reference limit read from `providerProfile` | Old storyboards without it would get limit 0 and fail `REFERENCE_LIMIT` | Every RC3 storyboard since #982 stores `providerProfile` (`firestore.py:2246`); if missing, refuse with 409 `storyboard_not_editable` rather than check with 0. Route test covers it. |

## Rejected alternatives
- **Per-frame digest on the storyboard doc (`frameDigests`) pinned by the approval.** Needs a
  pin migration for old approvals, which the backend may not write. The recorded `prompt`
  already says what the image was drawn from.
- **Keep the whole-storyboard pin.** Rejected by the intent decision (only the edited shot loses
  approval).
- **Refuse edits while a frame draws.** D6: the stale badge handles it, and blocking a typo fix
  behind an image call adds nothing.
- **Re-pin plans per shot so a frame edit doesn't stale the plan.** 06 reads every frame; the
  old plan is the old storyboard's plan (D9).
- **Port `check_frames` / digest to TS and write from the page.** Same reasons as #995 / #996:
  server-computed digest, package as delivered.
- **Taskiq job for the edit.** No model call.

## Proof
- D1 (editable only when ready/clean/current): service + route 409 tests; `isRc3StoryboardEditable` test; editor-absent test
- D2 (text fields only, lock, session editor): core, route, hook, proxy tests
- D3 (approval = image + current prompt): `test_rc3_video_core.py`; `rc3Runs.test.ts`; shared fixture
- D4 (drawn from older text): `frame_image_current` + `isRc3FrameImageCurrent` + `StoryboardSection.test.tsx`
- D5 (`modelStoryboard` once, resets): core + service tests
- D6 (edit while drawing allowed): route test with a `drawing` frame → 200
- D7 (`storyboard_busy`): route test
- D8 (in-flight guard): two handler tests
- D9 (plan/clip stale): `VideoSection.test.tsx`, `useRc3Upstream.test.ts`, existing clip creator test
- D10 (frame creator unchanged): existing frame route tests green
- O1-O10: sandbox step 12; O10 also old-shape doc tests in steps 2 and 6
- Gates: `npx tsc --noEmit`, `npm run lint` exit code 0, `npm run test`, `npm run i18n:generate -- --check`, backend `pytest`

## Out of scope
As in the intent and spec §8: frame `asset_ids`, adding / removing / reordering frames, editing
the image, `imageSettings`, rebasing a stale storyboard, child 4 (clip prompts), prod.

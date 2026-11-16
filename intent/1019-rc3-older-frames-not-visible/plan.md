# Plan: Show an RC3 shot's earlier first frames and let the PD go back to one

Source: intent/1019-rc3-older-frames-not-visible/intent.md, spec.md (committed 2033133b)
Issue: #1019
Status: done (backend cff9f8c6, frontend 65738fec, resubmit fix 41244996)
Date: 2026-11-12

## Context
On the RC3 storyboard step, a redraw hides the earlier first frame. The frame doc already
keeps it in `history` (`rc3_frame_generation.py:168-184`), but nothing reads it, so the PD
pays to redraw when a better image is still in S3. The spec adds `imagePrompt` (the text the
current image was drawn from), richer history entries, a synchronous restore route that swaps
an entry back in one transaction, and a history list on the frame card. Approval, clips and
staleness already key on `frame.imageKey` / `frame.prompt`, so nothing downstream changes.
Sandbox only, behind the RC3 kill-switch; the new route sits under `/rc3-frame-jobs`, which
`include_rc3_routers` (`app/api/rc3_gate.py`) already gates by prefix
(`tests/test_rc3_gate.py:19`). No feature gate: additive and RC3-only, as #997.

## Files that change

Backend
| File | Change | Req |
|------|--------|-----|
| `mithril-backend/app/core/rc3_storyboard.py` | pure `image_prompt_snapshot(previous)` (S2), `history_entry(previous)` (S3), `restore_frame(frame, image_key, current_prompt)` + `Rc3FrameRestoreError(code)` (S4–S6) | R6, R3, R4 |
| `mithril-backend/app/workers/handlers/rc3_frame_generation.py` | read frame before the drawing-start write, set `imagePrompt` snapshot there; final write sets `imagePrompt`; history append uses `history_entry` | R6, R7 |
| `mithril-backend/app/models/job.py` | `Rc3FrameRestoreRequest`, `Rc3FrameRestoreResponse` | R4 |
| `mithril-backend/app/services/firestore.py` | pull `create_rc3_frame_job`'s refusals into `_refuse_frame_change(...)` (behaviour unchanged); new `Rc3RunService.restore_frame(...)` transaction, modelled on `apply_storyboard_edit` (`:5707`) | R4 |
| `mithril-backend/app/api/routes/rc3_frame_jobs.py` | `POST /restore`, `_RESTORE_STATUS` code map like `_EDIT_STATUS` (`rc3_storyboard_jobs.py:90`) | R4 |
| `mithril-backend/tests/test_rc3_storyboard_core.py` | helper + `restore_frame` cases; S4 parity cases | R3, R6 |
| `mithril-backend/tests/test_rc3_frame_handler.py` | `imagePrompt` / history-entry cases | R6, R7 |
| `mithril-backend/tests/test_rc3_frame_restore_route.py` (new) | each S6 code, success, approval untouched, queued-in-transaction refusal | R4 |
| `mithril-backend/tests/fixtures/rc3_frame_restore_cases.json` (new) | shared S4 cases (entry prompt vs storyboard frame → restorable) | R3 |

Frontend
| File | Change | Req |
|------|--------|-----|
| `src/components/Mithril/services/firestore/types.ts` | `Rc3Frame.imagePrompt?`; history entry `prompt?`, `costUsd?` | R7 |
| `src/components/Mithril/services/firestore/rc3Runs.ts` | `toRc3Frame` default `imagePrompt: null`; `rc3FrameDraws(frame)` (S8); `isRc3FrameEntryRestorable(entry, storyboard, shotId)` (S4) beside `isRc3FrameImageCurrent` (`:466`) | R2, R3, R7 |
| `src/components/Mithril/services/firestore/__tests__/rc3Runs.test.ts` | cases for the above + fixture parity; `isRc3ClipCurrent` after a swap | R2, R3, R5 |
| `src/app/api/rc3-frame/orchestrator/restore/route.ts` (new) | thin proxy like `rc3-storyboard/orchestrator/edit` | R4 |
| `src/app/api/rc3-frame/orchestrator/routes.test.ts` | restore proxy cases | R4 |
| `src/components/Mithril/Rc3Script/hooks/useRc3FrameRestore.ts` (+ `.test.ts`) (new) | calls proxy, `saving`, error code; no Firestore write | R4 |
| `src/components/Mithril/Rc3Script/components/StoryboardFrameHistory.tsx` (+ `.test.tsx`) (new) | the list: current label, entries, button vs reason, disabled rules, error by code | R1–R4 |
| `src/components/Mithril/Rc3Script/components/StoryboardSection.tsx` | render `StoryboardFrameHistory` in `FrameCard` under the image; pass `busy`, `stale` | R1, R4 |
| `src/components/Mithril/Rc3Script/components/StoryboardSection.test.tsx` | card shows/hides history | R1 |
| `public/translations.csv`, `src/lib/i18n/translations.generated.ts` | KO first: title `{n}`, current, use, two reasons, one per S6 code | R2–R4 |

## Order of work
Backend first (additive fields; old frontend ignores them), then frontend bottom-up.
`npx tsc --noEmit` after each frontend step.

1. **Core helpers** in `rc3_storyboard.py`: `image_prompt_snapshot`, `history_entry`,
   `restore_frame`, error codes; tests + new fixture (R3, R6). Done when: `pytest
   tests/test_rc3_storyboard_core.py` green, including done/failed/queued/already-set/no-image
   snapshot cases and every restore error.
2. **Handler** uses them (R6, R7). Done when: `pytest tests/test_rc3_frame_handler.py` green
   with new cases — pre-ship `done` frame's `prompt` lands in the history entry; after a failed
   draw the entry has `prompt: null`; final write sets `imagePrompt`; existing cases unchanged.
3. **Refusal extraction** `_refuse_frame_change` in `firestore.py`, submit calls it (no
   behaviour change). Done when: existing `test_rc3_storyboard_route.py` /
   `test_rc3_storyboard_handler.py` / `test_rc3_gate.py` green untouched.
4. **Model + service + route** `POST /rc3-frame-jobs/restore` (R4). Done when:
   `pytest tests/test_rc3_frame_restore_route.py` green (each S6 code incl. `frame_busy` on
   `queued` and `drawing`, `frame_changed`, success swaps and leaves `approval`) and
   `test_rc3_gate.py` still green; full backend `pytest` green.
5. **Types + rc3Runs helpers** (R2, R3, R7). Done when: `rc3Runs.test.ts` green incl. the
   shared fixture and the clip-after-swap case (R5).
6. **Proxy route** (R4). Done when: `routes.test.ts` green.
7. **i18n keys** (R2–R4). Done when: `npm run i18n:check` and
   `npm run i18n:generate -- --check` pass.
8. **Hook** `useRc3FrameRestore` (R4). Done when: its test green.
9. **`StoryboardFrameHistory` + wire into `FrameCard`** (R1–R4). Done when: component and
   `StoryboardSection.test.tsx` green; `npm run lint` exit 0; `npm run test` green.
10. **Sandbox proof** (R1–R7, below). Done when: every check passes; plan/spec updated if
    anything departed.

## Risks
| Risk | Why it matters | Mitigation |
|------|----------------|------------|
| **Riskiest: step 2, handler write order.** Moving the frame read before the drawing-start write touches the hot path of every RC3 draw. | A wrong snapshot marks a wrong image restorable, or a crash fails every draw. | Pure helper with status-by-status tests; handler change is two field additions + one moved read; existing handler tests must stay green unchanged. |
| Restore races a submit. | An image could fall out of history. | Transaction re-reads and refuses `queued`/`drawing`; route test simulates the doc turning `queued` inside the transaction. |
| Refusal extraction changes submit behaviour. | Breaks redraws. | Step 3 is a pure move, proven by untouched existing tests before the route lands. |
| Python/TS S4 drift. | Page shows a button the route refuses. | One shared fixture run by both sides (as `rc3_frame_prompt_cases.json`). |
| `references`/`stylePrompt` describe the outgoing draw after a swap. | Card may show a mismatched reference list. | Display-only; spec §8 out of scope. |

## Rejected alternatives
- **Client-side Firestore write for the swap** (like `markRc3FrameApproved`): no staleness
  refusals, and the client would write backend-owned fields; loses the transaction guarantee.
- **"Used draw" pick instead of a swap** (clip model): every reader of `frame.imageKey` would
  have to change (intent D2).
- **Reuse `prompt` for the image's text**: breaks while a draw runs (spec §1.2).
- **Backfill `imagePrompt` on all frames with a script**: S2 does it lazily on the next redraw
  for every frame that is `done`; a script adds a migration for no extra coverage.

## Proof
- R1: `StoryboardFrameHistory.test.tsx`, `StoryboardSection.test.tsx` (hidden with no entries).
- R2: `StoryboardFrameHistory.test.tsx` (order, current label, cost when known); `rc3Runs.test.ts` (`rc3FrameDraws`).
- R3: `rc3Runs.test.ts` + `test_rc3_storyboard_core.py` on `rc3_frame_restore_cases.json`; component shows reason vs button.
- R4: `test_rc3_frame_restore_route.py`, `routes.test.ts`, `useRc3FrameRestore.test.ts`, component disabled/error cases.
- R5: `rc3Runs.test.ts` (approval with matching `imageKey` counts; old `frameImageKey` clip not current).
- R6: `test_rc3_frame_handler.py` (restored image goes to history with `prompt` on next redraw).
- R7: `test_rc3_frame_handler.py` + `rc3Runs.test.ts` (`toRc3Frame` on a pre-ship doc).
- All: `npm run lint` exit 0, `npm run test`, `npm run i18n:generate -- --check`, backend `pytest`.
- Sandbox (no baseline needed; functional): on one RC3 run, a shot with a pre-ship image is
  redrawn twice; the pre-ship image shows **Use this image** (S2), an older-text entry shows
  its reason; restore → Approve → draw clip → clip `frameImageKey` is the restored key and the
  earlier clip shows stale. Costs 2 frame draws + 1 clip in sandbox; ask before running.

## Out of scope
As in the intent and spec §8: stage 41 sheets (#1020), A-pipeline images, S3 cleanup, history
trimming, clip draw list changes, per-entry `references`/`stylePrompt`, restoring text with an
image, approval rule changes, prod.

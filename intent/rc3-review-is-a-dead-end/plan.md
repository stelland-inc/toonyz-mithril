# Plan: Let the PD continue an RC3 "review" document with a recorded reason

Source: intent/rc3-review-is-a-dead-end/intent.md
Issue: none yet
Status: draft (implemented on `fix/rc3-batch1`; needs acceptance; revisits #982)
Date: 2026-11-14

## Files that change

Backend (`mithril-backend/`)

| File | Change |
|------|--------|
| app/core/rc3_review.py (new) | pure rules: `refusal(kind, doc)` (`not_in_review`, `no_result`, `has_check_errors`), `clean_reason`, `override_fields` |
| app/services/firestore.py | `Rc3ReviewRefused`; `Rc3RunService.continue_review` (transactional re-read, refuse, write `status` + `reviewOverride`) |
| app/models/job.py | `Rc3ReviewContinueRequest` / `Response` |
| app/api/routes/rc3_review.py (new) | `POST /api/v1/rc3-review/continue`: gate, reason, ids, refusal → 404/409, storyboard → queue frames |
| app/api/rc3_gate.py | register the router behind the RC3 kill switch |
| app/workers/handlers/rc3_storyboard_generation.py | extract `queue_storyboard_frames` (no behaviour change) |
| app/config.py | `rc3_review_override_enabled: bool = False` |
| tests/test_rc3_review.py (new), tests/test_rc3_gate.py | rules, route, gate off, refusals, frames queued as the PD |

Frontend

| File | Change |
|------|--------|
| src/app/api/rc3-review/orchestrator/continue/route.ts (new) | session-checked proxy; the editor comes from the session |
| src/lib/rc3/rc3ReviewOverride.ts (new) | `NEXT_PUBLIC_RC3_REVIEW_OVERRIDE_ENABLED` |
| Rc3Script/components/ReviewContinue.tsx (new) + test | button, reason form, refusal message, recorded decision |
| DirectionSection / StoryboardSection / VideoSection | show `ReviewContinue` under the issues |
| services/firestore/types.ts | `Rc3ReviewOverride`; `reviewOverride?` on direction, storyboard and plan |
| public/translations.csv (+ generated) | 9 `rc3_review_*` strings |

## Verification

- **Backend:** tests in the sandbox image (review, storyboard handler, gate); the only failure is the known FastAPI-version
  one in `test_every_rc3_route_is_gated` (see `rc3-run-breaks-on-provider-setup`).
- **Frontend:** vitest on ReviewContinue and the three sections (141 passed); `tsc` clean; ESLint clean with the worktree
  config.
- **Sandbox measurement with the gate on:** how often PDs continue vs rerun, and whether continued plans show the flagged
  defects in their clips.

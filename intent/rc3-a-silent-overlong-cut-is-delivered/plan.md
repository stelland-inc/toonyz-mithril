# Plan: the export contract

Source: intent/rc3-a-silent-overlong-cut-is-delivered/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`)
Date: 2026-11-14

## Settings

| Setting | Default | Effect |
|---|---|---|
| `RC3_EXPORT_CONTRACT_ENABLED` | off (on in `rc3.v1`) | The manifest. A cut is final only when deliverable. |

## Changes

| File | Change |
|---|---|
| `mithril-backend/app/core/rc3_export_check.py` (new) | `timeline` (frames for `check_final`), `manifest`, `is_deliverable`, `tolerance_sec`. |
| `mithril-backend/app/workers/handlers/rc3_cut_generation.py` | `_measure_export` (ffprobe), `_span_volume` (volumedetect), `_export_manifest`. The manifest goes on the cut doc. The final video is set only when deliverable. `durationSec` is measured. |
| `mithril-backend/app/services/firestore.py` | `get_cut`. |
| `mithril-backend/app/api/routes/rc3_cut_jobs.py`, `app/models/job.py` | `POST /{job_id}/accept`, `Rc3CutAcceptRequest`. |
| `mithril-backend/app/config.py`, `app/core/rc3_profiles.py` | The setting, on in `rc3.v1`. |
| `src/app/api/rc3-cut/orchestrator/accept/route.ts` (new) | The proxy. |
| `src/components/Mithril/Rc3Script/hooks/useRc3CutOrchestrator.ts` | `acceptCut`. |
| `src/components/Mithril/Rc3Script/steps/Rc3FinalCutStep.tsx` | `ExportVerdict`, `isRc3CutDeliverable`. No automatic download for a cut that is not deliverable. |
| `src/components/Mithril/services/firestore/types.ts` | `Rc3ExportManifest`, `Rc3ExportLine`. |
| `public/translations.csv` | 13 texts. |
| Tests | `tests/test_rc3_export_check.py` (19): VOX-T05, the 11-13 cut, truncation, rate, left-out, tolerance, draft, stale, handler and accept. Frontend: the verdict, accepting, and the draft, plus the proxy. |

## Verification

- **Backend:** export check 19 passed. Cut tests: 130 passed.
- **Frontend:** final cut step 17, cut proxy 16. `tsc` is clean.
- **No paid calls.** The check can run on the stored 2026-11-13 cut without generating anything (QA E2E-01 / VOX-T07).

## Sandbox check (2026-11-15, rc3.v1 on, free)

- **The client-run cut of 2026-11-13** (`434f71bb`, 16 clips): `blocked` for `DIALOGUE_NOT_AUDIBLE` (9 lines) and `LENGTH_OUT_OF_TOLERANCE` (80 s against 60 s, +20 s with a 6 s tolerance).
- **The batch-1 cut** (`e174c8b1`, 25 clips, 125 s): blocked for the same two reasons.
- **What the check found.** A line voiced without lip-sync has no line timing. It would have been reported as silent, and `FINAL_DIALOGUE_ORDER` would have blocked the cut.
- **The fix:**
  - such a line is measured over its clip's span in the export;
  - `FINAL_DIALOGUE_ORDER` is recorded, not blocking. Left-out and inaudible lines are blocked by their own codes.


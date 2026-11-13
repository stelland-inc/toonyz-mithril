# Plan: Parallel RC3 clip lanes with budget reservation, behind a setting

Source: intent/rc3-clips-render-one-at-a-time/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`; needs acceptance)
Date: 2026-11-14

The spec is folded into this plan.

## Setting

- `RC3_CLIP_LANES` (default 1). The value 1 is today's one-at-a-time chain, unchanged.
- `RC3_CLIP_RESERVE_USD_PER_SEC` (default 0.121, Seedance 2.0 fast at 720p).

## Flow with N > 1 lanes

1. **Start.** Generate creates the first chained job as today. That marks the first shot queued with its job and every later not-done shot queued.
2. **Fill at start.** A chained job calls `_start_next` before it renders. When it ends, done or failed, it calls `_start_next` again.
3. **Fill.** `_start_next` reads the plan and the direction, then `runs.claim_clips(..., pick, claimer)`:
   - **One transaction:** it reads every clip doc of the plan and runs `pick`.
   - **What `pick` returns** (`rc3_video.startable_shots`): queued shots with no `jobId`, in plan order, up to the free lanes. Free lanes are N minus the busy clips: submitting, generating, or queued with a `jobId`.
   - **Chained shots:** a shot in `depends_on` is skipped while the shot it continues from is queued or in flight.
   - **Claiming:** each picked shot gets `jobId = "claim:{claimer}"` in the same transaction.
4. **Start a claimed shot.** `_start_shot(..., lane=True)` creates the job with `lane=True`. The job service then queues only that shot (now with its job id) and re-queues nothing else, so a lane never silently retries a shot that failed elsewhere.
5. **Dependencies.** `_chain_dependencies` applies only with the transitions, scene graph and first-frame gates all on. It maps each continuous shot at chain depth 1–3 to the shot before it, the same rule the clip handler chains by (batch 5).
6. **Budget.** After the existing `spent >= cap` check, `reserved_usd` (other busy clips' planned seconds times the rate) is added. `spent + reserved >= cap` fails the clip with `BUDGET_REACHED`, which fails the queued shots as today. Clips in flight finish.

## Files that change

**Backend (`mithril-backend/`)**

| File | Change |
|------|--------|
| app/core/rc3_video.py | `IN_FLIGHT`, `busy`, `startable_shots`, `reserved_usd` |
| app/services/firestore.py | `claim_clips` (transaction over the plan's clips); `create_rc3_clip_job` re-queues nothing for a lane job, and a shot it queues without a job gets `jobId: null`. Without that, a re-queued shot would keep its earlier job's id, look claimed, and hold a lane. |
| app/models/job.py | `Rc3ClipJobSubmitRequest.lane` |
| app/workers/handlers/rc3_clip_generation.py | `_lanes`, `_chain_dependencies`, `_start_next` with lanes, `_start_shot`; the fill at start; the reservation in the cap |
| app/config.py | the two settings |
| tests/test_rc3_lanes.py (new) | startable shots (free lanes, claims, a waiting chained shot); reserved cost; dependencies with and without the gates; fill at start and end with `lane=True`; one lane unchanged; the cap with reservation; a lane job queues nothing else |

**Frontend:** no change. Clip cards already show each clip's state.

## Known limits

- **A claim left behind.** If a worker dies between the claim and the job's creation, the shot stays queued with a claim and holds a lane. Generate after a Stop clears it, because the chain start re-queues the shot.
- **Stop cancels one clip.** It ends the chain and fails the queued shots, but the other lanes finish their current clip.
- **The reservation is an estimate.** A lip-sync regeneration can cost more than the planned seconds.
- **No unit test for `claim_clips` itself.** The Firestore transaction is not exercised here. The QA run checks it with 3 lanes on a real plan.

## Measurement (paid; in the end-of-work QA run)

Generate the batch 1 episode (25 clips) with 3 lanes and the same cap. Compare:
- the wall-clock time against the 49 min one-lane baseline for 16 clips;
- the spend against the cap;
- whether any shot ran twice.

The clips cost the same as one lane; parallelism adds no spend.

## Verification

**Backend:** lanes tests 7 passed; full suite 3,845 passed; 8 failures, the same known environment failures as before.

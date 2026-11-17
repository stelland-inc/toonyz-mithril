# Plan: bounded concurrency and throughput

Source: intent/rc3-renders-have-no-shared-limit/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`)
Date: 2026-11-15

## Settings

| Setting | Default | Effect |
|---|---|---|
| `RC3_THROUGHPUT_ENABLED` | off (on in `rc3.v3`) | Everything in the intent. |
| `RC3_SEEDANCE_INFLIGHT` | 3 | Seedance renders in flight across all projects. |
| `RC3_CLIP_LANES` | 1 (3 in `rc3.v3`) | Clips per plan at once. |

## Data

| Where | What |
|---|---|
| Redis `mithril:rc3:limit:{name}:{holders,waiters,seen,served}` | The limiter's state. Holder scores are expiries; the served counter is kept for an hour. |
| Clip doc `status` | `queued_for_provider` while waiting for a slot. |

## Changes

| File | Change |
|---|---|
| `mithril-backend/app/runtime/limits.py` (new) | The acquire, release and heartbeat Lua scripts; `slot()`. |
| `app/workers/handlers/rc3_clip_generation.py` | `_seedance_slot` around each render (lip-sync `render_once`, the plain path, a resumed task); the reservation call; the archived raw render reused. |
| `app/core/rc3_video.py` | `IN_FLIGHT` includes `queued_for_provider`; `reserved_usd(renders, include_own)`; `lipsync_renders`. |
| `app/workers/handlers/rc3_frame_generation.py`, `rc3_cut_generation.py` | Parallel fetches. |
| `app/config.py`, `rc3_profiles.py` | Settings and `rc3.v3`. |
| `src/components/Mithril/services/firestore/types.ts`, `Rc3Script/components/VideoSection.tsx`, `utils/video.ts`, `public/translations.csv` | The new status. |

## Verification

- **Backend:**
  - `tests/test_rc3_throughput.py`: 5 unit tests.
  - 4 limiter tests against a real Redis (the sandbox's, database 15): 20 concurrent acquires on a limit of 3 get 3; projects take turns; a dead holder expires and a heartbeated one stays; a stale waiter is dropped.
  - Clip, cut, frame, video, lip-sync, audio and voice suites: 514 passed.
- **Frontend:** RC3 suite (782) passes; `tsc` is clean.
- **Pending (paid):**
  - The Ark probe: 4–6 tiny clips, about $3, to measure the account's in-flight limit.
  - Then one full render, to check wall time ≤ 0.4 × one lane, never more than the limit in flight, and spend ≤ cap (PERF-T01..T02, T17, T21..T22, T25..T31).

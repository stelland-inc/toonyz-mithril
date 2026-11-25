# Intent: a lost worker loses the job

- **Author:** mizan
- **Issue:** none yet. This is roadmap task P0.2 of the 2026-11-14 audit (`docs/audit/MITHRIL_IMPLEMENTATION_ROADMAP.md`, local). It covers PERF-03, PERF-04, PERF-05, PERF-06, PERF-07, PERF-11 and UX-10, and blocker 2.
- **Type:** fix
- **Status:** draft
- **Date:** 2026-11-14
- **Approval:** the PD approved Phase 0 ("Mulai Phase 0"). Everything here sits behind `RC3_DURABLE_RUNTIME_ENABLED`, in the `rc3.v1` profile.

## Problem

1. **A job dies with its worker.** The broker is a Redis list with no acknowledgement. A worker that restarts or dies takes the only copy of the job message, and the job and its stage doc stay "generating". The page loads forever, as stage 1 did on 2026-11-13. `cleanup_stale_jobs` logged "cleaned 0" and queried nothing.
2. **Transient errors became PD work.** On 2026-11-14, R8 lost SH008, SH011 and SH012 to a Gemini disconnect, a 504 and S3 being unreachable. Each failed for the PD to redraw.
3. **A poll blip lost a paid render.** A failed Seedance poll failed the clip while Seedance kept rendering, and a redo paid again.
4. **Any submit error looked like audio moderation.** A Seedance submit error with reference audio was always read as "the audio was refused", which bought a silent re-render.
5. **The download guard refused our own sheets.** The sandbox resolver answered our CloudFront host with a public address plus an IPv6 ULA (`fd00::`), and the guard refused any private address.

## Proposed outcome

With `RC3_DURABLE_RUNTIME_ENABLED`:

1. **Leases.** Every RC3 job holds a lease (`lease_until`, `lease_worker`) that it refreshes every 45 s. A dead worker's lease expires after 3 minutes.
2. **The reaper** (`cleanup_stale_jobs`, now every 60 s):
   - re-enqueues an expired lease, or a job that never got one and has not moved for 15 minutes;
   - does so at most 3 times, then fails the job as `lost_worker`, together with its stage doc, so the page stops loading and says why;
   - re-checks each action in a transaction, so a worker that moves the job first wins.
3. **Stored retries.** A transient error (classified by `app/runtime/errors.py`) is stored as a retry: `pending`, `next_attempt_at`, `retry_count`, with delays of 30 s, 2 min and 5 min and at most 3 retries. The reaper runs it when due, and nothing sleeps in a worker.
   - **Frames:** applies to the sheet fetch, the image call and the S3 upload. The frame shows "queued".
   - **Clips:** applies to a poll that fails or times out.
4. **A re-run clip resumes its task.** A clip re-run by the reaper polls the Seedance task its job already submitted, and never pays twice. This holds on the path without lip-sync. The lip-sync loop is unchanged: re-running it could pay for renders twice.
5. **Only a moderation refusal means "the audio was refused".** Any other submit error is raised.
6. **The download guard accepts a first-party host with a public address.** A host whose addresses are all internal is still refused.

## Out of scope

- **An acknowledged broker** (Redis streams), and splitting the queues by kind.
- **Graceful deploys** (`stop_grace_period`, draining).
- **Persisted retries for the LLM stages** (script, direction, storyboard, plan). They keep their own single retry. STY-14's changed-request retry is not done yet.
- **Circuit breakers per provider,** apart from the ElevenLabs breaker of P0.1.
- **Async S3 uploads** (PERF-10).
- **Releasing lane claims of lost clip jobs** (PERF-02).
- **Pipeline A job types.**
- **A "stuck" state with a retry button.** A lost job now fails visibly instead.

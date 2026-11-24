# Plan: leases, a reaper, stored retries, resumed renders

Source: intent/rc3-a-lost-worker-loses-the-job/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`)
Date: 2026-11-14

## Settings

| Setting | Default | Effect |
|---|---|---|
| `RC3_DURABLE_RUNTIME_ENABLED` | off (on in `rc3.v1`) | Everything in the intent. |
| `RC3_REAPER_INTERVAL_SECONDS` | 60 | How often the cleanup loop runs while the runtime is on. Otherwise the old 1,800 s no-op. |

## Changes

| File | Change |
|---|---|
| `mithril-backend/app/runtime/__init__.py`, `errors.py`, `lease.py`, `reaper.py` (new) | `classify`, `retryable`; `job_lease`, `schedule_retry`; `decide`, `reap`, `enqueue`, `fail_stage_doc`. |
| `mithril-backend/app/services/firestore.py` | `list_active_jobs`, `reclaim_rc3_job` (transactional, modelled on the GPU lane's reclaim). |
| `mithril-backend/app/workers/tasks.py` | The seven RC3 tasks run inside `job_lease`. `cleanup_stale_jobs` runs the reaper. |
| `mithril-backend/app/services/scheduler.py` | The reaper interval. |
| `mithril-backend/app/workers/handlers/rc3_clip_generation.py` | Resume the job's own Seedance task. A poll blip or timeout becomes a retry (`RetryScheduled`). Only `policy` submit errors re-render without audio. |
| `mithril-backend/app/workers/handlers/rc3_frame_generation.py` | `retry_or_fail` for the sheet fetch, the image call and the S3 upload. |
| `mithril-backend/app/services/s3.py` | `assert_allowed_url` accepts a first-party host with a public address. |
| `mithril-backend/app/config.py`, `app/core/rc3_profiles.py` | The settings, on in `rc3.v1`. |
| `mithril-backend/tests/test_rc3_durable_runtime.py` (new) | Classification, reaper decisions and a pass, lease and heartbeat, stored retry, clip resume (PERF-T07), poll blip, frame 504 and permanent error, the guard. |

## Verification

- **Runtime tests:** 24 passed.
- **Full backend suite:** see the commit. The known environment failures are unchanged.
- **No paid calls.** A live check is a worker kill during a sandbox render: the render must resume with one Seedance task (QA E2E-03).

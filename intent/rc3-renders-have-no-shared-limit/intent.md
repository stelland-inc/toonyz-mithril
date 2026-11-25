# Intent: renders have no shared limit

- **Author:** mizan
- **Issue:** none yet. Roadmap task P2.1 of the 2026-11-14 audit (`docs/audit/MITHRIL_IMPLEMENTATION_ROADMAP.md`, local).
- **Type:** feature (gated: `RC3_THROUGHPUT_ENABLED`, on in `rc3.v3`)
- **Status:** draft
- **Date:** 2026-11-15

## Problem

- **PERF-18: no shared limit.** Nothing limited Seedance renders across projects. Lanes counted only within one plan. The existing `distributed_rate_limit` has three problems:
  - its count-then-add is not atomic, so two workers can both take the last slot;
  - it evicts a slot after five minutes, which a long render outlives;
  - it serves whoever polls first.
- **PERF-09: the reservation under-counts.** The budget reservation ignored this clip's own cost and the extra renders a lip-synced line can pay for. It also ran only with more than one lane.
- **PERF-12: serial reference fetches.** A keyframe fetched its references one after another.
- **PERF-15: serial clip downloads.** The cut downloaded clips one after another.
- **PERF-16: double upload.** A lip-sync raw render was uploaded twice, once archived and once as the shipped raw.

## Proposed outcome

1. **A shared Seedance limit.**
   - Every Seedance render holds a slot of `seedance.inflight` (`RC3_SEEDANCE_INFLIGHT`, default 3), across all projects.
   - One Lua script acquires atomically. Holders expire unless heartbeated.
   - Waiters are ranked by how often their project was served this hour, so projects take turns.
   - A waiter that stopped asking for 30 s is dropped.
   - A clip waiting for a slot shows `queued_for_provider` and holds its lane. A resumed render takes a slot too.
2. **A correct reservation.** The budget check reserves this clip and every clip in flight or waiting. Dialogue shots count for all their possible lip-sync renders; when the plan cannot tell which shots have dialogue, every shot does, so the reservation never under-counts.
3. **Parallel fetches.**
   - A keyframe fetches its references together.
   - The cut fetches its clips four at a time.
4. **One upload.** A lip-sync raw render that was already archived is pointed to, not uploaded again.
5. **Lanes.** `rc3.v3` sets three lanes per plan, within the account-wide limit.

## Deviations

- **Frame scenes still run one chain per scene.** The PD starts them. The Gemini image limit (6, existing) is unchanged, and is not yet made atomic.
- **The default lanes and in-flight limit are 3 until measured.** The roadmap's Ark probe (a paid run of 4–6 tiny clips) sets the real values.
- **The cut's upload is unchanged.**

## Out of scope

- Reuse digests for frames and the cut.
- Per-project job limits beyond the fair queue.

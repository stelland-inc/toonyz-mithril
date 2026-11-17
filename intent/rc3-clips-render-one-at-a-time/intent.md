# Intent: RC3 clips render one at a time

- **Author:** mizan
- **Issue:** none yet (batch 9 of the production-workflow redesign; WR R5 "bounded parallel clips with budget reservation", P1-4)
- **Type:** feature
- **Status:** draft
- **Date:** 2026-11-14

## Problem

**Generate runs the plan as one chain.** Each clip job starts the next queued shot only when it ends, so an episode's clips render strictly one after another.

**Time:** a Seedance clip takes 2–4 minutes, so 16 clips took 49 minutes in the 2026-11-13 run, and a 25-clip episode takes over an hour.

**Why it is serial:** nothing in the clips depends on the clip before, except shots that batch 5 chains from the previous clip's last frame.

The budget cap counts only recorded costs. Starting clips side by side without reserving their cost would let them run past the cap together.

## Proposed outcome

Behind a setting that keeps today's behaviour by default (`RC3_CLIP_LANES=1`):

1. **Lanes.** With N lanes, a chained clip job fills the free lanes when it starts and when it ends.
   - A lane is a clip that is submitting, generating, or claimed and about to start.
   - Shots are taken in plan order.
2. **Atomic claims.** Shots are claimed in one Firestore transaction that reads every clip of the plan. Two jobs filling lanes at the same moment never start the same shot or more than N clips.
3. **Chained shots wait.** With the batch 5 gates on, a continuous shot that starts from the previous clip's last frame waits until that clip is done or failed.
4. **Budget reservation.** With more than one lane, a clip's cap check adds the estimated cost of every other clip in flight. The estimate is its planned seconds times `RC3_CLIP_RESERVE_USD_PER_SEC`, $0.121/s at 720p fast by default.

   A clip that would pass the cap stops the chain as today (`BUDGET_REACHED`). Clips already in flight finish.
5. **Stop.** Stop cancels the clip it targets and fails the queued shots, as today. Other lanes finish their current clip and start nothing more.

## Out of scope

- **A content-addressed artifact store and `affected_nodes` invalidation** (the rest of R5).
- **A per-provider concurrency limit across projects.** Seedance's account limit applies; lanes are per plan.

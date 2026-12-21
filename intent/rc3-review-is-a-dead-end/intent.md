# Intent: An RC3 stage the model marks "review" is a dead end, decided at random

- **Author:** mizan
- **Issue:** none yet (batch 1 of the production-workflow redesign, phase R0; RC-9)
- **Type:** improvement (revisits #982)
- **Status:** draft
- **Date:** 2026-11-14

## Problem

Stages 03 (direction), 05 (storyboard) and 06 (video request) store the model's own `status`: ready, review or
blocked. A `review` document stops the pipeline:
- **Direction:** approve and edit need `ready`.
- **Storyboard:** frames aren't queued, the grid is hidden, frame jobs are refused.
- **Video plan:** clip submit is refused (`plan_not_ready`) and Generate is disabled.

There is no override. #982 decided "the admin reads the issues and reruns 05". The RC3 package says `review` should lead
to an editing step and that the server must not run on the model's `ready` alone (`IMPLEMENTATION.md` step 1).

The status is not a stable property of the input. No temperature or seed is set, so it varies between runs. In the
2026-11-13 run:
- the storyboard came back `review`, then `ready` on identical input;
- three video plans came back failed / review / review;
- the third reviewer contradicted the second about the same assets.

The only way to finish the video was to set the plan to `ready` by hand in Firestore. Rerunning to change a model's
opinion costs time and money and fixes nothing: the flagged issues are the same.

## Proposed outcome

Behind a default-off gate (`RC3_REVIEW_OVERRIDE_ENABLED` / `NEXT_PUBLIC_RC3_REVIEW_OVERRIDE_ENABLED`):

1. A direction, storyboard or video plan in `review` shows "Continue anyway". The PD gives a reason of at least 5
   characters.
2. The backend re-checks in a transaction that the document is in `review`, holds a result and has **no deterministic
   check errors**. Check errors are never overridable. It then sets `status: "ready"` and records `reviewOverride`:
   who, when, the reason, and the issues accepted.
3. Every downstream gate works unchanged, because the status is `ready`. A continued storyboard queues its frames
   exactly as one that landed `ready` (shared `queue_storyboard_frames`). (Superseded 2026-12-17: neither queues any
   frame; a person starts the keyframes, see `app/services/rc3_keyframe_start.py`.)
4. The stage shows the recorded decision ("Continued past review by … : …").

With the gate off, nothing changes: #982's rerun path stays the only path.

## Decision needed

This changes #982's decision, so the gate stays off until the team agrees. The audit roadmap (P0-7, "keep `review` as a
distinct status, run 07 as an advisory check") points the same way. Turning it on in sandbox is the measurement step.

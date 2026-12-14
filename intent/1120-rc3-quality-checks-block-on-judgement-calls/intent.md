# Intent: RC3 quality checks block the video plan on judgement calls, with no way through

- **Author:** rafiisakh-io
- **Issue:** #1120
- **Type:** bug / UX
- **Status:** draft
- **Date:** 2026-12-14
- **Related:** #1121 (fewer flagged pictures; this intent decides what a flag does)

## Problem

The CD-109 keyframe acceptance gate (`mithril-backend/app/core/rc3_keyframe_acceptance.py`) sorts each reason into
one of two groups:

- **failed:** blocks Step 6 (video plan, video request, clips), and no approval admits the frame;
- **review:** reported, and not blocking while `REVIEW_BLOCKS_STEP6 = False`.

`FAILED_CODES` mixes two kinds of reason:

- **Facts:** `KEYFRAME_NOT_DRAWN` and `KEYFRAME_DRAW_ERROR`. No video can be made from such a frame.
- **Model judgements:** `VISUAL_QA_HARD_FINDING`, `VISUAL_QA_UNANSWERED`, `SPEC_PERSON_ADDED`,
  `SPEC_PERSON_DROPPED`, `REFERENCE_SHEETS_MISSING` and `BACKGROUND_PEOPLE_CHECK_FAILED`. These are a vision model's
  reading of a picture, or a record's reading of a plan. The module's own docstring says "no kind is calibrated to
  act".

A judgement in the failed group is a dead end: the director cannot approve past it, and cannot redraw past it either
when the check is wrong.

**Sandbox project `H4hKO0TN2a3sPHknxfpW` (2026-12-14):** the director pressed "generate video" and got

> Every frame must be approved before a video plan. Not ready: S01_SH01 (failed: BACKGROUND_PEOPLE_CHECK_FAILED);
> S01_SH02 (failed: BACKGROUND_PEOPLE_CHECK_FAILED); S02_SH01 (failed: VISUAL_QA_HARD_FINDING,
> BACKGROUND_PEOPLE_CHECK_FAILED); … To review (not blocking): …

Three things went wrong.

1. **The cause was not what the code said.** `BACKGROUND_PEOPLE_CHECK_FAILED` is written whenever the background's
   people check returns `fail`. That check also fails on **duplicate fixed elements** (`rc3_places.people_result`:
   `status = PASS if count == 0 and not doubled else FAIL`). The cafe background was redrawn clean. It had 0 people,
   but it still failed twice:
   - at 01:28:59: door 2 against 1, window 4 against 1, lamp 4 against 2;
   - at 01:32:24: door 2 against 1, window 12 against 2.
   The place record lists kinds of item (one "double glass door", two window groups). The checker counts every
   instance it sees, including the upper floors and the building next door. The record was re-read from that same
   picture at 01:32:19 and failed against it five seconds later. **No street-front picture can pass**, and the
   director is told it has people in it.
2. **The same problem is blocked twice.** The background check stands for a risk ("people in the set may be drawn as
   extra people"). The keyframe's own visual QA `crowd` question already checks that outcome on the frame itself.
3. **The message is internal codes.** It names neither what is wrong in plain words nor what to do. A director who
   cannot read `VISUAL_QA_HARD_FINDING` has no next step, and may leave Mithril.

The way through is already built and switched off:

- `acknowledgedReasons` on a frame's approval;
- `unacknowledged()`, which drops acknowledged review codes;
- `REVIEW_BLOCKS_STEP6`.

It is off only because nothing writes the acknowledgement (see the comment at `REVIEW_BLOCKS_STEP6`).

## Proposed outcome

1. **Only facts block.** `FAILED_CODES` keeps `KEYFRAME_NOT_DRAWN` and `KEYFRAME_DRAW_ERROR`. Every judgement code
   moves to `REVIEW_CODES`, including `VISUAL_QA_HARD_FINDING` and `BACKGROUND_PEOPLE_CHECK_FAILED`.
2. **A flagged frame goes through once the director says so.**
   - Approving a frame with review reasons records them in `approval.acknowledgedReasons`. The director sees the
     reasons first and approves anyway ("Use anyway"), or redraws.
   - `REVIEW_BLOCKS_STEP6` turns on in the same change, as its comment requires. A frame nobody has looked at is
     held; a frame the director accepted goes through.
   - Frames approved before this change hold no acknowledgement. They show their reasons on the Storyboard step
     and in the Video step's refusal (the gate refuses at the video plan, before the #1105 final approval panel),
     and one "Use these frames anyway" action acknowledges them all.
3. **People and duplicates are reported apart.**
   - The background check writes people (`peopleCheck`) and duplicates as two results.
   - Only people drawn into the set raise `BACKGROUND_PEOPLE_CHECK_FAILED`, and it is now a review code.
   - Duplicates get their own informational warning. It shows on the Background Bible, never on the frame and never
     in Step 6.
   - `pick_plate` and the R0.4 fallback skip a plate only for people, not for duplicates.
4. **The director reads sentences, not codes.**
   - Each frame shows one line per reason: what was seen, and the actions **[Redraw]** and **[Use anyway]**.
   - Example: "S02_SH01: about 10 people in the picture, the shot has 2."
   - The frame card and the Video step's refusal use the same copy. Codes stay in `reasons` for logs
     and tests.
   - Where it applies, one line states the cost of going on: "Video from this frame may show extra people."
5. **Acknowledgements are counted.** Per code, how often directors use a frame anyway compared with redrawing it.
   A code that is mostly overridden is a check to tune. The data comes from `acknowledgedReasons` on approvals, so
   nothing new is stored.

The whole change ships behind one switch, off by default, on in sandbox first.

## Measurement

- **Blocked refusals:** the number of `storyboard_not_approved` refusals with a non-empty `not_ready`, per project
  that reaches Step 6, before and after. Target: only `KEYFRAME_NOT_DRAWN` and `KEYFRAME_DRAW_ERROR` remain.
- **False positives:** on the background checks in `rc3PeopleChecks`, the share of `fail` results with `people == 0`
  (duplicates only). In `H4hKO0TN2a3sPHknxfpW` it was 2 of 4 checks. After the change, none of them can mark a frame.
- **Override rate per code:** taken after two weeks on sandbox, and used to choose which checks to calibrate first.

## Out of scope

- Making the duplicate count compare like with like: elements on the set's own walls only, a double door as one item.
  Once it no longer blocks, it can be tuned on its own.
- Making the background pictures empty in the first place. That is #1121.
- Calibrating visual QA thresholds. This intent decides what a finding does, not when one is raised.
- Gates before Step 5 (the Step 3 and Step 4 consistency gates).

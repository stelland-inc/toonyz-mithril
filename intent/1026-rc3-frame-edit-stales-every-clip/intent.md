# Intent: One frame text edit makes the video plan and every clip stale

- **Author:** Rafi Ramadhan
- **Issue:** #1026 (separate bug, related to #1022 but not a child; #1022 Phase 2 builds on it; RC3 test lane epic #979)
- **Type:** bug
- **Status:** accepted
- **Date:** 2026-11-16

## Problem
On RC3, the PD can fix one frame's text in place on `rc3-storyboard` (#997). That edit should
only affect its own shot. Today it makes the video plan and every clip on `rc3-video` stale. To
get back to a current cut the PD makes a new plan, which starts empty, so every clip is
rendered again.

Sample, in the shape of prod run `e0b77176` (19 shots, clips $13.42, about $0.71 each). The PD
changes shot 7's frame text:

- Expected: redraw frame 7 (about $0.04), approve it, re-render clip 7 (about $0.71). Total about $0.75.
- Observed: frame 7 goes stale (correct), frames 1–6 and 8–19 stay approved (correct). The plan
  shows "stale", all 19 clips show "stale", and the final cut marks every clip stale. Full
  rework is about $13.46.

Cause, from the code:
- The edit writes a new `storyboardDigest`, a fingerprint of the whole storyboard.
- #997 already moved frame approval to a per-shot check: the approval's `storyboardDigest` is
  recorded but no longer compared (`core/rc3_video.py` `frame_approved`).
- The plan and clips were not moved over. `isRc3VideoPlanCurrent` and the plan routes compare
  `plan.storyboardDigest`, and `isRc3ClipCurrent` / `clip_is_current` compare
  `clip.storyboardDigest`, both against the whole fingerprint.
- Side effect with #1023: the plan auto-start lock key is (storyboard id, `storyboardDigest`).
  Once the PD re-approves the redrawn frame 7, the storyboard is complete under a new
  fingerprint, so a run with `lastBudgetUsd` auto-starts a second, empty plan.

What the plan actually reads:
- Its job list comes only from the script and direction (`build_plan`: one job per shot,
  duration, reference sheets). A #997 edit changes only `start_state` / `visual_instruction`
  and cannot add, remove or reorder shots, so the job list always still fits.
- Prompt 06 receives the whole storyboard, but its instructions point at `job_context` (built
  from the script and direction). Whether a shot's `provider_prompt` repeats its frame text is
  not known.

Repro: on a run with an approved storyboard, a ready plan and rendered clips, edit one frame's
text on `rc3-storyboard`. Open `rc3-video`: the plan and every clip show "stale".

## Proposed outcome
1. After a frame text edit on shot N, only shot N's frame and clip need redoing. Every other
   shot's frame, clip and approval stay current on `rc3-video` and `rc3-final-cut`.
2. The plan stays current after a frame text edit. Shot N shows a per-shot note that its frame
   text changed after its prompt was written, so the PD can check that prompt (#998 edit)
   before re-rendering. No other shot shows the note. Whether it warns or blocks is set by D2.
3. A clip is current while its frame is approved, the clip was rendered from that frame's
   image, and its prompt is the shot's current prompt. A redrawn frame N still makes clip N
   stale, as today.
4. Re-approving a redrawn frame never starts a second plan while a current plan already exists
   for that storyboard.
5. The plan prompt-edit route, clip submit and the prompt 06 handler accept the plan in the
   same cases the page shows it current. Frontend and backend agree, case for case.
6. In the sample, rework after the edit is one frame and one clip (about $0.75), not 19 clips.

## Affected users and systems
- Users: PD.
- Pipelines and project types: RC3 test lane only (#979).
- Stages: `rc3-storyboard` (where the edit happens), `rc3-video` (plan and clip state),
  `rc3-final-cut` (stale notes).
- Backend: RC3 video request (prompt 06) route and handler, clip submit, plan auto-start
  (#1023), `core/rc3_video.py`.
- Data: video plan and clip docs under `rc3Runs/{runId}/directions/.../storyboards/...`.
  Plans and clips made before this fix must still load and keep their current state.
- Prompts: none.

## Constraints
- Existing plans and clips have only the whole `storyboardDigest`. An unedited storyboard must
  not flip them to stale, and an old plan must not wrongly look current after an edit.
- No new user setting (ease of use, no knobs). The per-shot note is information, not a toggle.
- Clip renders stay manual; nothing re-renders on its own (Phase 3 of #1022 is separate).
- Sandbox first; prod RC3 runs exist (2), so the fix ships to both.

## Out of scope
- Per-shot staleness from script, direction or sheet changes, and carry-over of frames and
  clips into a new storyboard or plan (#1022 Phase 2a).
- Having the model rewrite only shot N's provider prompt (#1022 Phase 2b).
- Auto redraw or re-render (#1022 Phase 3).

## Measurement
- Baseline: in the sample, a one-frame edit turns 19 of 19 clips stale. After the fix, 1 of 19.
- Before the fix: on sandbox plans, check how often a shot's `provider_prompt` repeats words
  from its frame text. The share of shots decides the note's rule (D2).
- Sandbox check: edit one frame on a run with a ready plan and clips; confirm the plan and the
  other clips stay current, only that shot shows the note, and no second plan auto-starts after
  re-approval.

## Decisions (Rafi, 2026-11-16)
- D1: shot N's note warns only. Its render stays available, like the existing "older prompt"
  note on `rc3-video`. The PD already passes shot N once to redraw and approve the frame.
- D2: the measurement above decides the note's weight by a fixed rule. If shot prompts repeat
  their frame text in 30% of shots or fewer, the note stays a warning. Above 30%, shot N's
  re-render is refused until the PD saves or keeps its prompt. The design is the same either
  way; only the note's rule changes.

## Open questions
None.

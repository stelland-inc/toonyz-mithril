# Intent: One upstream change makes every RC3 shot stale

- **Author:** Rafi Ramadhan
- **Issue:** #1027 (#1022 Phase 2a; RC3 test lane epic #979)
- **Type:** improvement
- **Status:** accepted
- **Date:** 2026-11-16

## Problem
On RC3, staleness is checked against a fingerprint of the whole upstream doc. A change that
touches one shot therefore makes every shot after it stale, and a new storyboard or plan starts
empty, so no frame or clip carries over (#1022 "Problem"). #1026 fixed this for frame text
edits only. These changes still redo every shot:

- **Script line edit** (#995, beat text or speaker). The run's `scriptDigest` changes, so
  `isRc3DirectionCurrent` / `direction_is_current` fail and the whole direction is stale. Each
  direction shot names the beats it shows in `primary_beat_ids`, so the shots that read the
  edited beat are known.
- **Direction shot edit** (#996). The `directionDigest` changes, so `isRc3StoryboardCurrent` /
  `storyboard_is_current` fail. The whole storyboard is stale, and a re-run means every frame.
- **Sheet redraw, same description.** The direction's `sheetPin` records the draw stamp, so
  `rc3DirectionSheetChanges` reports the sheet and the whole direction is stale. Only the frames
  of the shots that use the sheet (`asset_ids`) drew it as a reference.
- **Any re-run.** A new storyboard or plan gets no frames or clips, even for shots whose inputs
  did not change.

Measured (#1022, prod run `e0b77176`, 19 shots): one upstream change costs about $12.50 to bring
fully current today, against $0.76 to $5.42 when only the touched shots are redone. A $0.04
sheet redraw sets off about $12.56 of rework.

The direction and storyboard models rewrite every shot on a re-run, so a re-run cannot be
limited to a few shots without a prompt change. That is #1022 Phase 2b. This intent covers what
can be done without changing any prompt.

## Proposed outcome
1. **Script line edit on beat B:** the direction stays current. Only shots whose
   `primary_beat_ids` include B show a note that the script changed after the shot was written.
   The PD edits the shot (#996) or keeps it, and that clears the note. No other shot shows it.
2. **Direction shot edit on shot N:** the storyboard stays current. Only frame N shows a note
   that its direction shot changed after the frame text was written. The PD edits the frame
   text (#997) or keeps it, and that clears the note. Every other frame, clip and approval stays
   current.
3. **Sheet redraw with an unchanged description:** the direction stays current. Only the frames
   of shots whose `asset_ids` include that sheet go stale. Their clips follow through the
   existing rule (a redrawn frame stales its clip).
4. **Sheet description change:** no change from today. The whole direction is stale.
5. **Carry-over:** when the PD makes a new storyboard or plan, each shot whose inputs are
   byte-identical to the previous one keeps its frame or clip and its approval. A shot with any
   difference starts empty. Shots added, removed or reordered, or a change to style or aspect
   ratio, carry nothing over.
6. **Preview:** before a re-run or redraw that costs money, the page shows how many frames and
   clips will be redone (for example "3 frames, 3 clips").
7. The frontend and backend agree, case for case, on what is current, what carries over and what
   shows a note. Each pair is held to a shared fixture, as with the sheet pins.

## Affected users and systems
- Users: PD.
- Pipelines and project types: RC3 test lane only (#979).
- Stages: `rc3-script` (script edit), direction and storyboard sections, `rc3-sheets` (redraw),
  `rc3-video`, `rc3-final-cut`.
- Backend: the RC3 direction, storyboard, frame, plan and clip routes and handlers, plus the
  #1023 auto-start locks. Each one checks currency, and must agree with the page.
- Data: direction, storyboard, frame, plan and clip docs under `rc3Runs/{runId}`. Docs made
  before this change hold only whole-doc digests and must still load, with their current state
  unchanged.
- Prompts: none.

## Constraints
- No prompt or model change. That belongs to Phase 2b.
- Old docs must not change state just from loading. An unedited run must not flip anything to
  stale, and an edited old run must not wrongly look current.
- No new user setting (ease of use, no knobs). The notes give information, they do not add a
  toggle. Their reasons go to logs.
- Nothing redraws or re-renders on its own. That is Phase 3. Auto-start (#1023) keeps its
  approval gate.
- Replaced frames and clips go to history, never deleted (#1019).
- Sandbox first. Prod has RC3 runs, so the change ships to both.

## Out of scope
- Rewriting only the touched shots with the model (#1022 Phase 2b).
- Auto redraw or re-render of affected shots (#1022 Phase 3).
- Per-shot handling of a sheet description change. Today's whole-direction stale is kept.
- Full script re-runs. Beat IDs are written by the model and are not stable, so a re-run touches
  every shot (#1022 Q2).

## Measurement
- Baseline from #1022: one change on `e0b77176` costs about $12.50 to bring current. There is no
  per-change-type baseline yet. First step: count, on sandbox and prod runs, how many shots each
  script edit, direction edit and sheet redraw actually touched (by `primary_beat_ids` and
  `asset_ids`), and how often a re-run left a shot byte-identical. Same audit: the two text-echo
  shares that set D4.
- Sandbox check: edit one script beat, one direction shot and redraw one sheet on a finished
  run. Confirm that only the touched shots show a note or go stale, and that the preview count
  matches what is redone.

## Decisions (Rafi, 2026-11-16)
- Q1: a sheet redraw with the same description stales only the frames of shots that use it. The
  direction stays current.
- Q2: only in-page script edits (#995) are per-shot. A full script re-run touches every shot.
- Q3: the clip's whole-storyboard pin was fixed first as #1026. This change builds on its
  per-shot clip rule and its note-plus-Keep pattern.
- D1: a script line edit leaves the direction current and puts a note on the touched shots.
- D2: a direction shot edit leaves the storyboard current and puts a note on that shot's frame.
- D3: a sheet description change keeps today's rule: the whole direction is stale.
- D4: measurement sets each note's weight, using the #1026 rule. The audit measures how often a
  frame's text repeats its direction shot's text (D2 note) and how often a direction shot's text
  repeats its beats' text (D1 note). If 30% of shots or fewer repeat, that note warns only. Above
  30%, the next paid step for that shot is refused until the PD edits or keeps it. Each note is
  decided on its own measurement.

## Open questions
None.

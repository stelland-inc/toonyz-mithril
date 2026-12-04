# Intent: RC3 script is read, edited and approved on separate screens

- **Author:** Rafi Ramadhan (from PD feedback)
- **Issue:** #1070
- **Type:** improvement
- **Status:** accepted
- **Date:** 2026-11-27

## Problem

On the RC3 Script step (`rc3-script`) the PD has to move between three tabs to review a script:
`줄거리` (summary), `대본 보기` (read-only screenplay) and `대사·장면 수정` (line editor)
(`RunDetail.tsx`, the `views` tabs). The PD reads lines on one tab and fixes them on another.
The editor shows each line as a large card with its edit controls (`ScriptBeatEditor`), so only a few
lines fit on the screen and the script is hard to scan. The PD's mockup asks for one screen with one
row per line: beat, kind, speaker, text, and a `수정` button.

The approve button is in the Approval panel in the right column, and that panel shows on every tab.
That includes `줄거리`, so a PD can approve from the summary without opening the script at all.

`다음` (Next) on the Script step is never held for approval. The only Next gate is Story setup
(`Mithril.tsx`, `nextBlockedReason`), and no RC3 step sets `setNextStageBlockedReason`. A PD can
move on with an unapproved script, and the following steps then show only approved scripts, with no
clear message about why.

## Proposed outcome

- The Script step has two views: `줄거리` and `대본확인 및 수정`. The separate `대본 보기` and
  `대사·장면 수정` tabs are gone.
- `대본확인 및 수정` shows the whole script with one row per line: scene and line number, kind,
  speaker name and text.
  Each scene starts with a header row that keeps the scene's place, time and purpose (what
  `대본 보기` shows today). A line is edited in place from its row. Everything the line editor
  does today still works there: edit the text or the speaker, give a reason, reset a line, reset all.
- `줄거리` has no approve button.
- The approve button sits under the last line of `대본확인 및 수정`. Any errors that block approval
  are listed next to it. Approval does not depend on scrolling or on anything else being tracked.
- The checks and the review list stay in the right column. "Go to line" from the review list opens
  `대본확인 및 수정` at that line.
- `다음` stays off on the Script step until the current script is approved, and the reason is shown
  in the usual Next-blocked note. Editing an approved script withdraws the approval (as it does
  today), so `다음` turns off again until the PD re-approves.
- When the script cannot be edited (run not `ready`), `대본확인 및 수정` still shows the rows, read-only.
- The same holds on phone widths of the Script step.

## Affected users and systems

- Users: PD.
- Pipelines and project types: text-to-video, RC3 project types only.
- Stages: `rc3-script`, the stepper step only (D1). The tool stage of the same key (`Rc3Script`) is
  unchanged.
- Backend: none expected. Approval and line edits use the existing calls.
- Data: none. No new fields; old runs must still load.
- Prompts: none.

## Constraints

- No change to what approval means, to the server's approval checks, or to "approve anyway with a
  reason" (`ApproveAnyway`).
- What happens after approval stays the same: Direction still starts automatically (#1023), and the
  "waiting for sheets" and outdated-script messages still show.
- New UI text goes through `t()` and `public/translations.csv` (KO and EN).
- `focusBeatId` from the video step ("Shorten the line", #1030 R8) must still open that line.
- Pipeline A is retired. Do not change its footer or its Next behavior.

## Out of scope

- Changes to the checks, the review list, or the `SourceChecks` / `SemanticReview` contents.
- Changes to the Direction, Storyboard, Video or Final Cut steps.
- Making the PD scroll to the end (or anything else) before approval is allowed.
- Editing the summary (`줄거리`).

## Measurement

None needed. This is a layout change, checked by the PD on sandbox: one screen to read and edit, no
approve button on `줄거리`, and `다음` off until approval (and off again after an edit).

## Decisions (2026-11-27)

- **D1:** Only the stepper step (`Rc3ScriptStep`) changes. The tool stage (`Rc3Script`, stacked
  layout) keeps its tabs, as it is not in the stepper and has no Next. A follow-up issue is opened
  only if the PD asks.
- **D2:** Each row is labeled with its scene and line number (e.g. "장면 1 · 3"), not the beat ID.
  The scene ID stays on the scene header row.
- **D3:** Speakers show as names only, never IDs (as `ScreenplayView` and the line editor do today).
- **D4:** The step opens on `줄거리`, as it does today. The PD moves from there to `대본확인 및 수정`.

## Open questions

None.

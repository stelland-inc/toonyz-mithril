# Spec: RC3 script read, edited and approved on one screen

- **Issue:** #1070
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** accepted (Rafi, 2026-11-27)
- **Date:** 2026-11-27

This is a frontend-only change to the RC3 stepper Script step (`rc3-script`, `Rc3ScriptStep`). It
changes no backend, Firestore field, prompt or feature gate. The tool stage with the same key
(`Rc3Script`, stacked layout) is not changed (intent D1).

---

## 1. Summary

In the workspace layout, `RunDetail` gets two tabs: `줄거리` and `대본확인 및 수정`. The second tab
is a new row view built from `ScriptBeatEditor`: one compact row per line, a header row per scene
(with place, time and purpose taken from `ScreenplayView`), and a line edited in place from its row.

The approve button, the list of errors that block approval, and a `다음` button move to a footer
pinned under the row list. The Approval panel leaves the right column.

`다음` on the Script step is held until the project has a usable approved script. The header button,
the phone bottom bar and the new footer all read the same reason.

## 2. Facts (from code, 2026-11-27)

1. `Rc3ScriptStep` renders `<Rc3Script nested={false} />`, and that path renders
   `RunDetail layout="workspace"` (`Rc3Script/index.tsx:583-618`). The tool stage renders
   `RunDetail` with the default `stacked` layout (`:639-652`). So `layout === "workspace"` means the
   stepper step and nothing else.
2. `RunDetail` tabs are `story | screenplay | edit`. `edit` is offered only when `canEdit`, which is
   run `ready`, a `projectId`, and a script present (`RunDetail.tsx:163, 219-221`). The workspace
   renders the tab bar in the document header (`:361-365`) and the body in its own scroll (`:374-411`).
3. In the workspace, the right column holds the Checks panel (review list, `SourceChecks`,
   `SemanticReview`). It also holds the Approval panel, pinned to the column foot, with the blocking
   checks list and `approvalBody` (`:416-471`). `approvalBody` holds: the approved-by line, the
   outdated notice, the approve button, "approve again", the approve error, `ApproveAnyway`, the
   waiting-for-sheets line and the auto-start error (`:231-283`).
4. "Go to line" (`goToBeat`) switches to `edit` and sets a focus nonce. It exists only when
   `canEdit` (`:323-328`), and a test asserts that (`RunDetail.workspace.test.tsx:100`).
5. `ScriptBeatEditor` (`ScriptBeatEditor.tsx`) already covers edit text, edit speaker (dialogue
   only), reason, reset line, reset all with confirm, the "edited" badge, the original text, the
   edit log, the conflict notice, scroll-and-mark focus (`focusBeatId` and `focusNonce`),
   `openBeatId` (#1030 R8) and sticky edit actions. Each line is a padded card with a header row and
   the text below it (`:272-414`). Speakers show as names through `entityLabels` (`:131-132`).
6. `ScreenplayView` builds a scene heading from `location_ref` (glossary name via `placeNames`,
   else `spellId`), `time_context`, `purpose` and `estimated_duration_sec`
   (`ScreenplayView.tsx:53-63, 117-137`). It is used only by the workspace `screenplay` tab.
7. Next is blocked only by `nextBlockedReason`. For RC3 that is the Story setup reason, else
   `nextStageBlockedReason` (`Mithril.tsx:382`). No RC3 step sets the latter, and it is cleared on
   every stage change (`MithrilContext.tsx:631-634`). `goToNextStage` guards only Story setup
   (`:2939-2941`). The header nav, the desktop footer and the phone bar all take the same
   `nextBlockedReason` (`Mithril.tsx:403, 412, 529, 605, 616`).
8. `MithrilContext` already computes `rc3ScriptDone`, which means the project has an approved run
   that is not outdated (`useRc3ScriptDone` → `hasUsableApprovedScript`). The step bar uses it for
   the Script ✓ (`MithrilContext.tsx:2927-2936`). It is not exposed on the context value.
9. Editing a line of an approved run withdraws that run's approval (`isRc3ScriptApprovedEarlier`,
   `rc3_script_edit_approve_again`).

## 3. Decisions

| # | Decision | Why |
|---|---|---|
| D1 | All changes are gated on `layout === "workspace"`. The `stacked` branch of `RunDetail` and its tabs do not change. | Intent D1, fact 1. |
| D2 | Workspace tabs become `story` (`줄거리`) and `review` (new key `rc3_script_review_tab`, KO `대본확인 및 수정`, EN `Review and edit`). The step opens on `story` unless `focusBeatId` is set, in which case it opens on `review`. | Intent D4. #1030 R8 keeps working. |
| D3 | `review` renders `ScriptBeatEditor` with a new `variant="rows"` prop and a `readOnly` prop. `readOnly` is `!canEdit` and hides every edit control. The workspace shows the `review` tab whenever `run.views` exists, not only when `canEdit`. A script with no scenes falls back to `DocumentView` of `views.screenplay`. | One editor keeps every behavior in fact 5. Intent: read-only rows when the run is not `ready`. |
| D4 | Row layout (`rows`). From `md` up, one grid row per line: label `장면 {s} · {n}` (new key `rc3_script_row_label`; `n` counts lines within the scene, starting at 1), kind pill, speaker names, text (wraps), then actions (`수정`, `이 줄 되돌리기` when changed). The edited badge sits by the label. Below `md` the row stacks as meta line, text, actions. Rows are separated by dividers, not padded cards. | Intent D2 and D3, mock. |
| D5 | Editing expands the same row in place, with the existing fields and sticky actions. The original text and the error list stay under the row. | Fact 5. Nothing is lost. |
| D6 | Each scene opens with a header row: `장면 {n}`, scene ID (mono, subtle), place — time, purpose, `약 {n}초`. Move `placeNames` and the scene parsing from `ScreenplayView` into `Rc3Script/utils/screenplay.ts` so the rows can use them. Delete `ScreenplayView` and its test, since nothing else uses it (fact 6). The edit log moves into a collapsed `Disclosure` after the last scene. | Intent outcome. The scene info is kept, and no code is left unused. |
| D7 | Remove the Approval panel from the workspace right column. The Checks panel and the model-calls disclosure stay. | Intent: checks stay on the right, approval moves. |
| D8 | New footer, pinned to the bottom of the document cell outside its scroll (`data-testid="script-approval-footer"`), shown only on `review`. It holds the blocking-checks list (today's `approval-attention`, unchanged), all of `approvalBody` unchanged, a `다음` button, and the Next-blocked note (D10). `다음` calls the context's `goToNextStage` and is disabled while `nextBlockedReason` is set. | Mock: approve, Next and the note sit together under the script. The header Next stays as well (fact 7). |
| D9 | On `story`, the same pinned footer shows a status line instead of the approve controls. When unapproved, it shows the note "대본확인 및 수정에서 대본을 승인하세요" (new key `rc3_script_story_go_review`) and a button to open `review`. When approved, it shows the approved-by line. No approve button appears on `story`. | Intent: no approve on Summary, flow Summary → review. |
| D10 | Next gate: expose `rc3ScriptDone` on the context. In `Mithril.tsx`, when the current stage's component is `Rc3ScriptStep` and `!rc3ScriptDone`, `nextBlockedReason` = `t("rc3_script_next_needs_approval")` (KO `대본 승인 후 다음 단계로 이동할 수 있습니다.`, EN `Approve the script to go to the next step.`). `goToNextStage` returns early under the same condition. Story setup keeps priority. | Fact 7: one value drives every Next button. The guard in `goToNextStage` matches the Story setup pattern. |
| D11 | The gate tests the project-level `rc3ScriptDone` (any part, not outdated), not the run that is selected. Editing the only approved run turns `다음` off again (fact 9). If another part's run is still approved, `다음` stays on. | It is the same fact as the step bar's Script ✓, and later steps already pick among approved runs. It avoids a second "done" rule. |
| D12 | The rail is unchanged. A PD can still click a later step, which shows its own "approve a script first" state. | Intent asks for Next only. Locking the rail is a separate change. |
| D13 | "Go to line" works on read-only rows too (it scrolls and marks). It is offered whenever the run has scenes, not only when `canEdit`. | Rows are always present now, so the action is real. The test at fact 4 changes. |

## 4. Requirements

- R1. On the stepper Script step, the tab bar shows exactly `줄거리` and `대본확인 및 수정`. The tool
  stage still shows `줄거리 / 대본 보기 / 대사·장면 수정`.
- R2. `줄거리` has no approve button. With an unapproved run its footer shows the go-to-review note
  and button, and the button opens `대본확인 및 수정`.
- R3. `대본확인 및 수정` shows one row per line, labeled `장면 s · n`, with kind, speaker name (never
  an ID) and text. Each scene starts with a header row showing place — time, purpose and length.
- R4. On a `ready` run, `수정` on a row opens the editor in that row. Save, cancel, reset line, reset
  all and the edit log behave as before (the existing `ScriptBeatEditor` tests still pass under
  `rows`).
- R5. On a run that is not `ready`, the rows render with no `수정`, reset or reset-all controls.
- R6. The approve button, the blocking-checks list, `ApproveAnyway`, the approved-by line and the
  waiting/auto-start lines render in the footer under the rows. The right column has no Approval
  panel.
- R7. With no usable approved script, `다음` is disabled in the header, in the footer and on the
  phone bar, and each shows `rc3_script_next_needs_approval`. `goToNextStage()` does nothing.
- R8. After approval (`rc3ScriptDone` true), `다음` is enabled and moves to `rc3-sheets`. After a line
  edit withdraws the only approval, `다음` is disabled again.
- R9. "Go to line" in the review list opens `대본확인 및 수정`, scrolls to that row and marks it. This
  works on a read-only run too.
- R10. A `focusBeatId` from the video step opens `대본확인 및 수정` with that line's editor open (#1030 R8).
- R11. New keys `rc3_script_review_tab`, `rc3_script_row_label`, `rc3_script_story_go_review` and
  `rc3_script_next_needs_approval` exist with ko and en. `npm run i18n:check` and
  `npm run i18n:generate -- --check` pass. No raw Hangul in components.
- R12. Story setup's Next block still wins over the script gate on the Story setup step, and the
  pipeline A footer behavior is unchanged.

## 5. Risks and proof

- **The footer takes height from the row list on short screens.** It holds one line plus the
  buttons. The blocking list and `ApproveAnyway` only grow it when they apply. The rows keep their
  own scroll.
- **Making `ScriptBeatEditor` compact may break its tests.** The `rows` variant changes layout
  only. Handlers and data attributes (`data-beat-id`, `data-marked`) stay, so the 22 existing tests
  should pass with the variant set.
- **`rc3ScriptDone` is false while runs load,** so `다음` is off for a moment on entry. This is
  acceptable, and the step bar ✓ has the same lag.
- **#1054 and #1069 touch other steps,** not these files. There is no conflict expected.

Proof:

1. Unit: the moved screenplay helpers (place name fallback, scene slug), and the `Mithril.tsx`
   `nextBlockedReason` choice (setup > script gate > stage reason).
2. Component: `RunDetail.workspace.test.tsx` updated for R1, R2, R5, R6, R9 and R10.
   `ScriptBeatEditor.test.tsx` runs under `rows` (R3, R4), plus read-only (R5). A stage nav test
   covers R7, R8 and R12.
3. `npm run lint` (exit code), `npx tsc --noEmit`, `npm run test`, and the i18n checks (R11).
4. Sandbox, RC3 project, desktop and a phone width:
   1. Open Script. It lands on `줄거리` with no approve button, and `다음` is off with the note.
   2. Go to `대본확인 및 수정` and edit a line.
   3. Approve from the footer. `다음` turns on.
   4. Edit a line again. `다음` turns off.
   5. Re-approve and press `다음`. It moves to Sheets.

## 6. Open questions

None.

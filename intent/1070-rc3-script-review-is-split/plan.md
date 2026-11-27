# Plan: RC3 script read, edited and approved on one screen

Source: intent/1070-rc3-script-review-is-split/intent.md, spec.md
Issue: #1070
Status: accepted (Rafi, 2026-11-27)
Date: 2026-11-27

## Context

PD feedback on the RC3 stepper Script step (`rc3-script`). Today reading and editing are separate tabs
(`줄거리 / 대본 보기 / 대사·장면 수정`). The approve button shows on every tab, including the
summary. `다음` is never held for approval. The accepted spec (D1–D13) merges reading and editing
into `대본확인 및 수정` (one row per line), moves approval into a footer under the rows, and holds
`다음` until `rc3ScriptDone` is true. This is frontend only, and only the workspace layout (the
stepper step) changes.

## Files that change (frontend only; backend none)

| File | Change | Req |
|------|--------|-----|
| `public/translations.csv`, `src/lib/i18n/translations.generated.ts` | 4 keys: `rc3_script_review_tab`, `rc3_script_row_label`, `rc3_script_story_go_review`, `rc3_script_next_needs_approval` | R11 |
| `src/components/Mithril/Rc3Script/utils/screenplay.ts` (new) + `.test.ts` (new) | `scenesOf`, `placeNames` and `sceneSlug` moved out of `ScreenplayView.tsx` | R3 |
| `src/components/Mithril/storySetup/stageCompletion.ts` + `.test.ts` | pure `rc3NextBlock({ setupText, onRc3ScriptStep, scriptDone, stageReason })` → reason or null (setup > script gate > stage reason) | R7, R8, R12 |
| `src/components/Mithril/MithrilContext.tsx` | expose `rc3ScriptDone`; `goToNextStage` returns early on the `Rc3ScriptStep` component while `!rc3ScriptDone` | R7, R8 |
| `src/components/Mithril/Mithril.tsx` | `nextBlockedReason` from `rc3NextBlock` (header, footer, phone bar share it) | R7, R12 |
| `src/components/Mithril/Rc3Script/components/ScriptBeatEditor.tsx` + `.test.tsx` | `variant?: "cards" \| "rows"` (default `cards`) and `readOnly?`; rows layout, scene header row, `장면 s · n` label, edit log in a collapsed `Disclosure` | R3, R4, R5 |
| `src/components/Mithril/Rc3Script/components/RunDetail.tsx` + `RunDetail.workspace.test.tsx` | workspace only: tabs `story \| review`; footer pinned under the document; Approval panel removed from the right column; `goToBeat` whenever scenes exist; new props `onNext`, `nextBlockedReason` | R1, R2, R6, R9, R10 |
| `src/components/Mithril/Rc3Script/index.tsx` | pass `goToNextStage` and the script-gate reason (via `rc3NextBlock`) to `RunDetail` on the `!nested` path | R7, R8 |
| `ScreenplayView.tsx`, `ScreenplayView.test.tsx` | deleted, since nothing else uses them | spec D6 |

The `stacked` branch of `RunDetail` (tool stage, `Rc3Script` nested) is not touched (R1).

## Order of work

Each step leaves the tree green. Run `npx tsc --noEmit` and the touched tests after each step.

1. **i18n keys** (R11). KO from the spec: `대본확인 및 수정`, `장면 {s} · {n}`,
   `대본확인 및 수정에서 대본을 승인하세요`, `대본 승인 후 다음 단계로 이동할 수 있습니다.` EN with them.
   Then `npm run i18n:generate`. Done when: `npm run i18n:check` and
   `npm run i18n:generate -- --check` pass.
2. **Screenplay helpers** (R3). Move `scenesOf`, `placeNames` and the slug building into
   `utils/screenplay.ts`. `ScreenplayView` imports them for now. Done when: the new unit test
   (glossary name, `spellId` fallback, slug with and without time) passes and
   `ScreenplayView.test.tsx` is still green.
3. **Next gate, pure** (R7, R12). Add `rc3NextBlock` to `stageCompletion.ts`. Done when: the unit test
   covers setup wins, script gate on with `!scriptDone`, off when done, off on other steps, and stage
   reason passthrough.
4. **Next gate, wired** (R7, R8, R12). Expose `rc3ScriptDone` on the context. Guard `goToNextStage`.
   `Mithril.tsx` uses `rc3NextBlock`, with `onRc3ScriptStep` = `currentStageConfig?.component ===
   "Rc3ScriptStep"`. Done when: tsc is green, and on the sandbox `다음` is off on an unapproved Script
   step with the note, and on once approved.
5. **Rows variant** (R3, R4, R5). Add `variant="rows"` and `readOnly` to `ScriptBeatEditor`. Rows are
   a grid from `md` (label · kind · speaker · text · actions) and stack below `md`. Rows are separated
   by dividers. The scene header row uses the step 2 helpers. Editing expands in the row, with the
   same handlers, `data-beat-id`, `data-marked` and sticky actions. The edit log goes in a
   `Disclosure`. `readOnly` hides `수정`, reset line and reset all. The `cards` default is unchanged.
   Done when: the 22 existing tests pass, and new tests cover rows (label `장면 1 · 2`, names,
   slug/purpose header), read-only (no edit controls) and the log under the disclosure.
6. **Workspace screen** (R1, R2, R6, R9, R10). In `RunDetail`, when `layout === "workspace"`:
   - The tabs are `story` and `review`. `review` shows whenever `run.views` exists. With no scenes
     it falls back to `DocumentView(views.screenplay)`.
   - `review` renders `ScriptBeatEditor variant="rows" readOnly={!canEdit}`.
   - The footer is pinned outside the scroll (`script-approval-footer`):
     - On `review`: `approval-attention`, then `approvalBody`, then `다음` (`onNext`, disabled while
       `nextBlockedReason`), then the note.
     - On `story`: the approved-by line, or `rc3_script_story_go_review` with a button that opens
       `review`.
   - The right column keeps the Checks panel and the calls disclosure, and the Approval panel is
     removed.
   - `goToBeat` is offered when the script has scenes.

   `index.tsx` passes `onNext={goToNextStage}` and the reason. Update
   `RunDetail.workspace.test.tsx`: the "no Go to line" test flips (spec D13), the Screenplay tab test
   becomes a rows test, and the approve tests look in the footer. Done when: the workspace tests and
   `RunDetail.test.tsx` (stacked) are green.
7. **Remove `ScreenplayView`** (spec D6). Delete it and its test. Done when: `grep ScreenplayView src`
   finds nothing, and tsc and the tests are green.
8. **Full checks and sandbox** (all). Run `npm run lint` (exit code), `npx tsc --noEmit`,
   `npm run test` and the i18n checks. Then run the spec §5 sandbox walk on desktop and at a phone
   width. Done when: all pass and the walk matches R1–R12.

## Risks

| Risk | Why it matters | Mitigation |
|------|----------------|------------|
| **Riskiest: step 6.** `RunDetail` workspace rewrite across tabs, footer and approval. | The approval flow carries auto-start (#1023), waiting-for-sheets (#1025), `ApproveAnyway` and outdated refusal. Dropping any of them breaks paid Direction start. | `approvalBody` moves whole, with no logic edits. The existing approve/outdated/blocking tests are kept and only re-pointed at the footer. |
| The rows variant breaks the cards editor used by the tool stage. | It is a shared component. | `cards` stays the default and the tool stage passes nothing. The existing 22 tests run on the default. |
| `goToNextStage` guard keys on the component name. | A rename would silently drop the guard. | `rc3NextBlock` is unit tested, and step 4's sandbox check confirms it. The same string is already matched in `projectTypes.ts`. |
| The footer eats row-list height on short screens. | Long scripts become harder to scan. | The footer is one line in the normal case. Blocking and `ApproveAnyway` content appears only when it applies. |
| `rc3ScriptDone` is false while runs load. | `다음` is off for a moment. | Accepted in the spec. Same lag as the step bar ✓. |

## Rejected alternatives

- **`useMithril()` inside `RunDetail` for Next.** It would couple the component to the context and
  break its provider-less tests. Props from `index.tsx`, which already uses the context, win.
- **Setting `setNextStageBlockedReason` from the Script step on mount.** It is cleared on stage
  change and set late, so `다음` would flash on and a race is possible. A derived value in
  `Mithril.tsx` is always current.
- **A new row component beside `ScriptBeatEditor`.** Two editors would drift (save, reset, focus,
  conflict). A variant keeps one behavior.
- **Keeping `ScreenplayView` for a read mode.** The rows plus the scene header replace it, and dead
  code goes.

## Proof

- R1: `RunDetail.workspace.test.tsx` (two tabs); `RunDetail.test.tsx` (stacked keeps three).
- R2: workspace test, where `story` has no approve button and the go-to-review button opens `review`.
- R3: `ScriptBeatEditor.test.tsx` rows tests; `utils/screenplay.test.ts`.
- R4: existing `ScriptBeatEditor.test.tsx` suite, plus a rows save/reset test.
- R5: `ScriptBeatEditor` read-only test; workspace test with a run that is not `ready`.
- R6: workspace test, where approve, blocking, `ApproveAnyway` and waiting are in
  `script-approval-footer` and the right column has no Approval panel.
- R7, R8, R12: `stageCompletion.test.ts` (`rc3NextBlock`); workspace footer `다음` disabled or enabled
  by prop; sandbox walk.
- R9: workspace "Go to line" test, both editable and read-only.
- R10: workspace test with `focusBeatId`, which opens `review` with the editor open.
- R11: `npm run i18n:check`, `npm run i18n:generate -- --check`, `npm run lint` (no-raw-hangul).
- Sandbox (spec §5.4), RC3 project, desktop and phone width. No paid calls beyond one script
  approval auto-starting Direction, which is already normal use.

## Out of scope

From the intent: the checks contents, other RC3 steps, scroll-gated approval, editing the summary,
and the tool stage. Also deferred by the plan: locking the step rail (spec D12).

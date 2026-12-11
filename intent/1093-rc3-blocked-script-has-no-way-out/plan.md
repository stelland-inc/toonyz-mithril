# Plan: A blocked RC3 script run says why and offers the way forward

Source: intent/1093-rc3-blocked-script-has-no-way-out/intent.md, spec.md
Issue: #1093
Status: draft
Date: 2026-12-07

## Context

When either RC3 script prompt answers `blocked`, the Script step (stage 40) shows an empty document and a
"Needs a look" pill. The model's reason appears only as grey notes in the checks panel, and there is no action.

The spec (D1–D12) adds a "No script was written" panel in the document area of both layouts. It names the step
that stopped (01 when `storyPack` is `null`, else 02), lists that step's issues as the reason, shows the story
reading's `unknowns` and one general help sentence, and offers "Write the script again" through #1091's
`CheckActionButtons`. The reason issues leave the checks panel, the summary says no script was written, and the
pill text changes.

This is frontend only. #1091's `onRunAgain` / `runAgainDisabled` props already exist; the stacked mount now passes
them too.

## Files that change (frontend only; backend none)

| File | Change | Req |
|------|--------|-----|
| `public/translations.csv`, `src/lib/i18n/translations.generated.ts` | 8 new keys and 1 changed text from spec §4 | R12 |
| `src/components/Mithril/Rc3Script/utils/blockedRun.ts` (new) + `.test.ts` (new) | `blockedReason(run)` → `{ step: "story" \| "script", issues, unknowns } \| null` | R1–R3 |
| `src/components/Mithril/Rc3Script/utils/reviewItems.ts` (+ `.test.ts`) | `buildReviewItems` skips the issues `blockedReason` names as the reason; `run` pick gains `storyPack` | R4–R6 |
| `src/components/Mithril/Rc3Script/components/BlockedRunPanel.tsx` (new) | The panel: title, body, reason list, unknowns (max 5), help sentence, action row | R4, R5, R7, R9, R10 |
| `src/components/Mithril/Rc3Script/components/ReviewPanel.tsx` | `ReviewSummary` takes `noScript?: boolean` | R4, R5 |
| `src/components/Mithril/Rc3Script/components/RunDetail.tsx` | Both layouts render `BlockedRunPanel`; workspace passes `noScript`; stacked hides the stopped step's `IssueList`; prop comments drop "workspace only" | R4–R8 |
| `src/components/Mithril/Rc3Script/index.tsx` | Stacked mount passes `onRunAgain={handleRun}` and `runAgainDisabled={!canRun}` | R8 |
| `RunDetail.workspace.test.tsx`, `RunDetail.test.tsx` | New cases (§Proof) | R4–R11 |

`ReviewList`, the check cards, `scriptRepairs.ts` and the approval footer are not changed (R11).

## Order of work

Each step leaves the tree green. After each step run `npx tsc --noEmit` and the touched tests. On local Node 26,
run vitest with `NODE_OPTIONS=--no-experimental-webstorage`.

1. **i18n** (R12). Add the 8 new keys from spec §4 and change the KO and EN text of `rc3_script_status_blocked`.
   Run `npm run i18n:generate`.
   Check first: `grep -rn "rc3_script_status_blocked\|Needs a look\|확인 필요" src` finds only `RunDetail.tsx:44`
   and the CSV/generated file (spec fact 8). If a test asserts the old text, update it in this step.
   Done when: both i18n checks pass.

2. **`blockedReason`, pure** (R1–R3). New `utils/blockedRun.ts`:
   - `null` unless `run.status === "blocked"` and `run.views` is `null` (spec D1).
   - `step` is `"story"` when `run.storyPack` is `null`, else `"script"`.
   - `issues`: `storyIssues` or `scriptIssues` by step.
   - `unknowns`: for `"script"`, `storyPack.unknowns` when it is an array, strings only, trimmed, blanks dropped;
     `[]` otherwise.

   Input type: `Pick<Rc3Run, "status" | "views" | "storyPack" | "storyIssues" | "scriptIssues">`.
   Done when: unit tests cover ready / running / failed (null), blocked with views (null), 01 blocked, 02 blocked
   after a 01 `review` (story notes not in `issues`), `unknowns` missing, not an array, and with blanks and
   non-strings.

3. **Review items** (R4–R6). In `buildReviewItems`, compute `blockedReason(run)` once and skip the
   `storyNote` loop when `step === "story"`, the `scriptNote` loop when `step === "script"`. Add `storyPack` to the
   `run` pick (`RunDetail` already passes the whole run).
   Existing test to change: "a run without views reports only its notes" (`reviewItems.test.ts:104`) is a 01-blocked
   run (default `storyPack: null`), so its story issue is now the reason and the expectation becomes `[]`. Rename it
   to say the reason is not a note, and add a 02-blocked case where the story note stays and the script issue goes.
   Done when: `reviewItems.test.ts` passes.

4. **Summary** (R4, R5). `ReviewSummary({ counts, noScript })`: when `noScript`, push a first part
   `{ tone: "blocking", text: t("rc3_review_summary_no_script") }` before the counts, so the "clear" branch never
   runs. The existing tests pass `counts` only and stay unchanged.
   Done when: tsc is green.

5. **Panel** (R4, R5, R7, R9, R10). New `components/BlockedRunPanel.tsx`, props
   `{ reason: NonNullable<ReturnType<typeof blockedReason>>; onRunAgain?: () => void; runAgainDisabled?: boolean }`,
   root `data-testid="rc3-blocked-panel"` and `data-step={reason.step}`:
   - Title (`rc3_blocked_title_story` / `_script`) and body (`rc3_blocked_body_story` / `_script`), in the
     blocked tone used by the pill.
   - `rc3_blocked_reason`, then one `li` per issue (`data-testid="rc3-blocked-issue"`): `message` as text, then
     `code` and, when non-empty, `· path` in mono. An empty `message` shows the code alone.
   - When `unknowns` is non-empty: `rc3_blocked_unknowns_title` and the first 5, then `rc3_review_more` with the
     rest (`data-testid="rc3-blocked-unknowns"`).
   - `rc3_blocked_help`.
   - `<CheckActionButtons approveWithReason={false} runAgain actions={{ reasonCanApprove: false, everyErrorAllowsReason: true, onRunAgain, runAgainDisabled }} />`.
     It renders nothing without `onRunAgain`, which gives R7's second half for free.

   Tokens and `cn` from `@/ui` only, no hex, no Korean literals.
   Done when: tsc and lint pass on the file.

6. **Workspace wiring** (R4–R7). In `RunDetail`, compute `const blocked = blockedReason(run)` once, above both
   layouts. Workspace:
   - Under the header, when `blocked`, render a scroll body with the same classes as `script-editor-scroll`
     (`data-testid="script-blocked-scroll"`) holding `BlockedRunPanel` with `onRunAgain` and `runAgainDisabled`.
     `run.views` is `null` there, so tabs, document and footer already stay hidden.
   - `<ReviewSummary counts={counts} noScript={Boolean(blocked)} />`.

   `checkCardsActions` is not used for the panel: the run is never approved or outdated-actionable, and the panel
   always offers the run (spec D5).
   Done when: the new workspace tests (§Proof) and all existing ones pass. The fixtures that set
   `status: "blocked"` on a run with views (`RunDetail.workspace.test.tsx:115`, `RunDetail.test.tsx:424`) are
   unaffected because of D1's `views` rule.

7. **Stacked wiring** (R8). In the stacked document section, render `BlockedRunPanel` under the pill and error
   box when `blocked`. In the aside, render the `IssueList` for story issues only when `blocked?.step !== "story"`,
   and for script issues only when `blocked?.step !== "script"`. In `index.tsx`, pass `onRunAgain={handleRun}` and
   `runAgainDisabled={!canRun}` to the stacked mount, and update both props' comments.
   `RunDetail.test.tsx:304` ("never offers approval…", 01-blocked with `MISSING`) still finds `MISSING`, now in the
   panel. Leave it as is and add the R8 cases beside it.
   Done when: `RunDetail.test.tsx` passes.

8. **Full checks and sandbox** (all). Run `npm run lint` (check the exit code, including
   `mithril/no-raw-hangul`), `npx tsc --noEmit`, `npm test` and both i18n checks. Then the walk below.
   Done when: all pass and the walk matches R4–R10.

## Sandbox walk

`npm run dev:sandbox`. No Firestore edits: the six blocked runs from the intent's scan are real data.

1. Project `SszdM3ii…`, part 0, run `499b65de…` (02 blocked, `MISSING_LOCATION_DATA`), workspace layout:
   - pill "No script written";
   - panel with the script-writer title, the Korean message, code and path, the unknowns naming the place, the
     help sentence and "Write the script again";
   - checks panel: "No script was written", no grey "Notes on the script" card.
2. The five blocked runs in `Ti6STiVF…`, part 0: each shows the panel with its own codes (`MISSING_LOCATION`,
   `LOCATION_NOT_FOUND`, `MISSING_LOCATIONS`, and the second reasons such as `CANNOT_ADAPT_SOURCE`). This is the
   intent's measurement: six of six.
3. Run `38819b90…` (ready) in the same project: unchanged from today.
4. Open one blocked run on the tool page (stacked layout, an old-workflow project): the panel and the button show,
   and the aside does not repeat the reason.
5. Press "Write the script again" on one blocked run, once. A new run starts and is selected, as with the toolbar.
   This is the only paid call in the walk.

Check one case at a phone width as well. None of the six is a 01 block (all have a story reading with zero
places), so R5 is covered by tests only.

## Risks

| Risk | Why it matters | Mitigation |
|------|----------------|------------|
| **Riskiest: step 3.** The reason issues leave `buildReviewItems`. | If `blockedReason` picks the wrong step, the reason disappears from both places, or a 01 note is hidden. | One helper decides for the panel and the list, so they cannot disagree; step 2's tests cover the 01-`review`-then-02-blocked case, and the panel always shows what the list skipped. |
| `storyPack` is `null` on a 02-blocked run for some other reason (an old run, a failed write). | It would be labelled a story-reading stop and show `storyIssues` (01 notes, perhaps none) as the reason. | The 01 write happens before 02 runs (`rc3_script_step.py:164`, handler `:371`). An empty `issues` list still shows the title, help and action, so the PD is never left without a way out. |
| "Write the script again" now also on the tool page. | One more place to start a paid run. | Same handler and disabled state as the toolbar right above it (spec D5, D6). |
| The pill text change reads oddly elsewhere later. | A future use of the key for a different "blocked". | The key is used only here today (spec fact 8); step 1 rechecks with grep. |
| `unknowns` are free text and may be long or noisy. | Clutter in the panel. | Capped at 5 with "+N more"; shown only as what the reading itself recorded. |

## Rejected alternatives

- **Decide the step by which issue list is non-empty** (the intent's wording). Wrong after a 01 `review`, when both
  lists have entries (spec fact 3).
- **Keep the reason issues as cards in the checks panel, recoloured as blocking.** The document area would stay
  empty, and the summary would count them as checks to resolve before approval, which they are not.
- **A new `ReviewItem` kind `blocked`.** It would flow into counts and `blockingItems` (the approval footer), which a
  run without views never renders. A separate panel keeps `ReviewItem` as it is.
- **Matching codes like `MISSING_LOCATION*` to a specific hint.** The codes are free text and differ on every run
  (intent constraint).

## Proof

- R1–R3: `blockedRun.test.ts`.
- R4: a workspace test with the sandbox shape (02 blocked, `storyPack: { locations: [], unknowns: [...] }`,
  `MISSING_LOCATION_DATA`): `rc3-blocked-panel` with `data-step="script"`, the message, code and path, the
  unknowns, `rc3_blocked_help`, `rc3-review-run-again`; no `rc3-review-scriptNote`; summary text contains
  `rc3_review_summary_no_script`; pill shows the new `rc3_script_status_blocked` text.
- R5: a workspace test, 01 blocked: `data-step="story"`, no `rc3-blocked-unknowns`, summary never equals
  `rc3_review_summary_clear`.
- R6: a workspace test, 02 blocked after a 01 note: one `rc3-review-storyNote`, the script issue only in the panel.
  Also `reviewItems.test.ts` (step 3).
- R7: a workspace test where a click calls `onRunAgain` once and `runAgainDisabled` disables the button; without
  `onRunAgain` the panel has no button.
- R8: `RunDetail.test.tsx` cases for 01 and 02 blocked in the stacked layout (panel, button, aside without the
  reason).
- R9: R4's test plus a second issue `CANNOT_ADAPT_SOURCE` with an empty path: rendered the same way, no ` · `.
- R10: a workspace test with 7 unknowns: 5 shown and `rc3_review_more` with 2.
- R11: the existing `RunDetail.workspace.test.tsx` and `RunDetail.test.tsx` suites pass unchanged.
- R12: `npm run i18n:check`, `npm run i18n:generate -- --check`, `npm run lint`.
- Sandbox walk above.

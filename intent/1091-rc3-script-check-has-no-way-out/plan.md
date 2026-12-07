# Plan: Each Script check card offers the way past it that the server allows

Source: intent/1091-rc3-script-check-has-no-way-out/intent.md, spec.md
Issue: #1091
Status: draft
Date: 2026-12-07

## Context

On the RC3 Script step (stage 40), a check that editing cannot fix (`UNKNOWN_LOCATION` and seven others) points
the PD at "Fix the line". Its only button is "Go to line", which opens a line that cannot fix the problem, or
there is no button at all when the scene cannot be located.

The spec (D1–D13) adds a frontend copy of the Script part of `rc3_workflow.REPAIRS`, kept equal by a parity test.
From it, each card and the footer list show only actions the server would accept: "Go to line", "Approve with a
reason", "Write the script again". The `check_errors` refusal is also translated.

This is frontend only. Only the workspace layout changes, apart from the translated refusal, which both layouts
share.

## Files that change (frontend only; backend none)

| File | Change | Req |
|------|--------|-----|
| `public/translations.csv`, `src/lib/i18n/translations.generated.ts` | 10 keys from spec §4 | R12 |
| `src/components/Mithril/Rc3Script/utils/scriptRepairs.ts` (new) + `.test.ts` (new) | `SCRIPT_REPAIRS` table, `scriptRepairs(code)`, `reasonCanApprove(checkErrors, workflowContract)`, `checkActions(item, ctx)` → `{ whyKey, goToLine, approveWithReason, afterOthers, runAgain }`; parity test against `rc3_workflow.py` | R1, R2, R5, R6, R7, R9 |
| `src/components/Mithril/Rc3Script/components/ReviewPanel.tsx` | `ReviewList` gains an optional `actions` prop (`reasonCanApprove`, `onApproveWithReason`, `onRunAgain`, `runAgainDisabled`). The check card uses `checkActions` for its `why` line and buttons. Locations become plain text when `goToLine` is false. `"?"` renders as `rc3_review_unplaced_no_id`. | R2, R4–R7, R9 |
| `src/components/Mithril/Rc3Script/components/ApproveAnyway.tsx` | optional `focusNonce?: number`: when it changes, scroll the box into view and focus the input | R3 |
| `src/components/Mithril/Rc3Script/components/RunDetail.tsx` | new props `onRunAgain?`, `runAgainDisabled?`; workspace: builds `actions`, opens `ApproveAnyway` with a nonce, footer rows show the line button only for `edit` codes, one action row under the list; both layouts: `check_errors` → `rc3_script_approve_refused_check_errors` | R2–R11 |
| `src/components/Mithril/Rc3Script/index.tsx` | workspace path passes `onRunAgain={handleRun}` and `runAgainDisabled={!canRun}` | R8 |
| `RunDetail.workspace.test.tsx`, `RunDetail.test.tsx` | new cases (§Proof). Two existing tests change: see step 5 and step 6 | R2–R11 |

`reviewItems.ts` is not changed: the check item already carries `code`, `locations` and `unplaced`, which is
all `checkActions` needs. The stacked layout's chips are not touched (spec D12).

## Order of work

Each step leaves the tree green. After each step run `npx tsc --noEmit` and the touched tests. On local
Node 26, run vitest with `NODE_OPTIONS=--no-experimental-webstorage`.

1. **i18n keys** (R12). Add the 10 keys from spec §4 to `public/translations.csv` (KO and EN), then run
   `npm run i18n:generate`.
   Done when: `npm run i18n:check` and `npm run i18n:generate -- --check` pass.

2. **Repair table and parity** (R1). Write `utils/scriptRepairs.ts` with the Script rows of `REPAIRS` as
   `{ edit, override, rerun }`. `auto` is dropped. Lookup uses the prefix before `:`, and an unknown code is
   rerun only.
   The test reuses the slice from `directionReview.test.ts:19-26`, bounded by `# --- check_script ---` and
   `# --- check_direction ---`, and compares all three flags for every row. It asserts more than 15 rows. It
   also checks that `SCHEMA:x` maps to `SCHEMA` and that `SOMETHING_NEW` is rerun only.
   Done when: the test passes. Flipping one flag in a local copy of the table makes it fail.

3. **Card decisions, pure** (R2, R5–R7, R9). In the same file, add:
   - `reasonCanApprove(checkErrors, workflowContract)`: contract on, at least one error, and every code has
     `override` (spec D3; it does not look at `canApprove`, which `RunDetail` adds).
   - `checkActions(item, { workflowContract, reasonCanApprove, canRunAgain })`: returns
     - `whyKey`, from the spec §4 table;
     - `goToLine`: `edit` and a placed location (D7);
     - `approveWithReason`: the code has `override` and `reasonCanApprove`;
     - `afterOthers`: the code has `override`, the contract is on, and not `reasonCanApprove`;
     - `runAgain`: (`rerun`, or `edit` with no placed location) and `canRunAgain` (D5).

   Done when: table-driven unit tests cover:
   - `UNKNOWN_LOCATION` alone, placed and unplaced;
   - `UNKNOWN_LOCATION` + `DUPLICATE_SCENE`;
   - `DUPLICATE_SCENE` alone;
   - `DUPLICATE_ACTOR` placed and unplaced;
   - contract off;
   - an unknown code.

4. **Cards** (R2, R4–R7, R9). Change `ReviewList`'s `check` case:
   - The `why` line comes from `checkActions`. Add `rc3_review_reason_after_others` when `afterOthers`.
   - `Locations` takes a `clickable` flag: buttons only when `goToLine`, plain text otherwise.
   - Render `"?"` as `rc3_review_unplaced_no_id`.
   - The card's button row:
     - "Go to line" when `goToLine`;
     - "Approve with a reason" when `approveWithReason` and `actions.onApproveWithReason`;
     - "Write the script again" when `runAgain` and `actions.onRunAgain`. It is disabled by
       `runAgainDisabled`, with `title` set to `rc3_review_run_again_hint`.

   With no `actions` prop, the cards keep today's buttons apart from the `edit` rule, so every caller still
   type-checks.
   Done when: tsc is green and the existing workspace tests still pass.

5. **Workspace wiring** (R2–R11). In `RunDetail`, layout `workspace`:
   - Compute `reasonCanApprove(run.checkErrors, workflowContract) && canApprove`.
   - Hide every new action when `approved || outdated` (R11).
   - `onApproveWithReason` sets `needsReason` to true, bumps a `reasonFocus` nonce and switches to the `review`
     view. `ApproveAnyway` receives `focusNonce`. In `ApproveAnyway`, guard `scrollIntoView` with `?.`, since
     jsdom has no `scrollIntoView`.
   - Footer rows: the location button only when `checkActions(...).goToLine`, plain text otherwise. Below the
     list, one action row with at most one "Approve with a reason" and one "Write the script again" (D10).
   - Pass `onRunAgain` and `runAgainDisabled` from `index.tsx` (workspace path only).

   Existing test to change: "check errors with the workflow contract…" (`RunDetail.workspace.test.tsx:152`)
   clicks `within(attention).getByRole("button")`. `SCHEMA:x` now adds a "Write the script again" button to the
   footer, so the test should target the `S01_B02` location button by name.
   Done when: the new workspace tests (§Proof) and the existing ones pass.

6. **Translated refusal** (R10). In `handleApprove`, map `check_errors` to
   `rc3_script_approve_refused_check_errors`, next to the two "outdated" codes.
   Existing test to change: "shows a plain refusal without offering a reason" (`RunDetail.test.tsx:93`)
   expects the raw `/Fix 1 check error/`. Change it to the new key, and assert that the raw text is gone (the
   same shape as the N4 test below it).
   Done when: `RunDetail.test.tsx` and the workspace tests pass.

7. **Full checks and sandbox** (all). Run:
   - `npm run lint` (check the exit code, including `mithril/no-raw-hangul`)
   - `npx tsc --noEmit`
   - `npm test`
   - both i18n checks

   Then do the sandbox walk below.
   Done when: all pass and the walk matches R2–R11.

## Sandbox walk

Use `npm run dev:sandbox` and an RC3 project with a ready, unapproved script run. Edit a **copy** of a run, not
one a PD is using: duplicate the run doc in the sandbox Firestore, then edit the copy. Each case sets the copy's
`checkErrors` and `checkErrorRefs` as listed. For cases 1 and 2, also clear one scene's `location_ref` so the
script matches the error.

1. **`UNKNOWN_LOCATION` on a scene with lines.**
   - The card shows "Scene n" as text, with no "Go to line", and offers both actions.
   - "Approve with a reason" focuses the footer's reason box.
   - A 10+ character reason approves the run, and Direction auto-start behaves as today.
2. **`UNKNOWN_LOCATION` with ref `"?"`.** The card says "a scene with no id" and offers the same actions.
3. **`UNKNOWN_LOCATION` + `DUPLICATE_SCENE`.**
   - No "Approve with a reason" anywhere, and the "after the others" line shows.
   - Pressing Approve shows the translated refusal.
   - "Write the script again" starts a run, as the toolbar does. This is one paid script call, and the only one
     in the walk.
Check one case at a phone width as well.

The contract-off case (R9) is not walked. The server has always sent `workflowContract: true` since
intent/1080-rc3-switches-are-too-many-to-set (`rc3_approvals.py:348`), and it always approves with
`strict=True`. R9 is covered by unit and component tests only, for an older page or a test config.

## Risks

| Risk | Why it matters | Mitigation |
|------|----------------|------------|
| **Riskiest: step 5.** Opening `ApproveAnyway` before any refusal. | The PD could approve with a reason when the server would not accept one. The server still refuses, but it looks broken. | `reasonCanApprove` uses the same rule as `_override` (every error overridable), and the parity test pins the flags. The server stays the judge (spec constraint), so a mismatch fails closed. |
| The parity test's text slice breaks if `REPAIRS` is reformatted. | A false failure, or a silent pass if the regex finds nothing. | The test asserts more than 15 rows, so an empty match fails. The slice markers are the same comments the Direction test already relies on. |
| "Write the script again" is a paid call that is now easier to reach. | An accidental click costs a run. | Same handler and disabled state as the toolbar button, which has no confirmation either (spec, out of scope). Shown only where nothing else can fix the check. |
| The footer action row adds height. | #1070 kept the footer to one line in the usual case. | It renders only while blocking checks exist, in place of the dead rows it replaces. |
| `Rc3ApprovalError.repairs` (sent with a refusal) could be used instead of a frontend table. | Two sources for the same rule. | It only arrives after a refusal, and the point is to show actions before one (spec D3, D4). The table stays the source for the cards; the refusal payload is not read. |

## Rejected alternatives

- **The backend sends repairs on the run doc.** This needs a backend change and leaves old runs without it.
  The parity test gives the same guarantee for free (spec D1).
- **The card approves straight from its own reason box.** That gives two reason states and two places to
  approve. #1070 put the decision in the footer (spec D4).
- **A per-card "Approve with a reason" based only on that card's code.** The server refuses unless every
  error allows a reason, so the button would lie on mixed runs (spec D3).
- **Adding repairs to `ReviewItem` in `reviewItems.ts`.** It would widen a type used by counts and the
  blocking list for no benefit. `checkActions` reads the code it already has.

## Proof

- R1: `scriptRepairs.test.ts` (parity, prefix, unknown code).
- R2, R5–R7, R9: `scriptRepairs.test.ts` (`checkActions` table), plus workspace tests for:
  - `UNKNOWN_LOCATION` placed: no `rc3-review-go-to-line`, both actions shown;
  - mixed with `DUPLICATE_SCENE`;
  - `DUPLICATE_SCENE` alone;
  - `DUPLICATE_ACTOR`: unchanged;
  - contract off.
- R3: a workspace test where the card's "Approve with a reason" renders `script-approve-anyway` in the footer
  without calling `onApprove`. Entering a reason calls `onApprove(run, reason)`.
- R4: a workspace test with `checkErrorRefs: { UNKNOWN_LOCATION: ["?"] }`: the label shows, and the card
  and footer each have an action.
- R8: a workspace test where `runAgainDisabled` disables the button and a click calls `onRunAgain` once.
- R10: `RunDetail.test.tsx` refusal test (changed in step 6).
- R11: workspace tests with an approved run and an outdated run: none of the new buttons.
- R12: `npm run i18n:check`, `npm run i18n:generate -- --check`, `npm run lint`.
- Sandbox walk above.

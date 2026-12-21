# Spec: Each Script check card offers the way past it that the server allows

- **Issue:** #1091
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Isakh
- **Status:** draft
- **Date:** 2026-12-07

Frontend only, RC3 Script step (stage 40, workspace layout). No backend logic, check, prompt, schema or gate
changes. Behind the existing RC3 switches (`RC3_ENABLED`, `NEXT_PUBLIC_RC3_ENABLED`).

---

## 1. Summary

A new frontend table, `scriptRepairs(code)`, says for each Script check code whether the PD can clear it by
editing, by approving with a reason, or by writing the script again. A parity test keeps it equal to the
`# --- check_script ---` part of `rc3_workflow.REPAIRS`.

Each check card and the footer's "Resolve these before approving" list then show only actions that can work:
- "Go to line" only for codes editing can fix.
- "Approve with a reason", which opens the footer's reason box directly. Shown only when the server would accept
  a reason for every error on the run.
- "Write the script again", the toolbar's run action.

The card text explains which of these applies. The server stays the only judge of approval.

## 2. Facts (from code, 2026-12-07)

1. `check_script` adds `UNKNOWN_LOCATION` with the scene id as its ref when a scene's `location_ref` is not in
   the story reading's place ids; a missing `scene_id` is recorded as `"?"` (`rc3_script.py:252-263`).
2. `REPAIRS` (`rc3_workflow.py:27-96`) gives each code a tuple of `auto`, `edit`, `override`, `rerun`.
   `repairs_for` falls back to `(RERUN,)` for an unknown code and maps `SCHEMA:…` to `SCHEMA` (`:102-105`).
   The Script codes sit between `# --- check_script ---` and `# --- check_direction ---`, including the
   fidelity codes.
3. `_override` (`rc3_workflow.py:130-145`) refuses with `check_errors` when **any** error on the run is not
   overridable. Otherwise, without a reason of at least `MIN_REASON = 10` characters, it refuses with
   `override_reason_required`. A reason is accepted only when every error allows it.
4. `approve_script` applies the errors only when `strict` (`:167`). The approval route always passes
   `strict=True`, and `/rc3/config` always sends `workflowContract: true`, since
   intent/1080-rc3-switches-are-too-many-to-set (`rc3_approvals.py:117`, `:348`). The frontend still reads it
   (default `true`, `RunDetail.tsx:352`): `true` makes check items `blocking`, `false` makes them `warning`
   (`reviewItems.ts:144`). So `false` happens only on an older page or in tests.
5. `RunDetail.handleApprove` shows `error.message` raw for every refusal except the two "outdated" codes. It
   opens `ApproveAnyway` only on `override_reason_required` (`RunDetail.tsx:206-219`). So a `check_errors`
   refusal shows the server's English message ("Fix 1 check error(s) first: DUPLICATE_SCENE") to a Korean PD.
6. `ApproveAnyway` holds its own reason state and has no focus or scroll behaviour (`ApproveAnyway.tsx`).
7. `goToBeat` exists only in the workspace layout and only when the script has lines; it switches to the
   `review` view and focuses the beat (`RunDetail.tsx:339-346`). `ScriptBeatEditor` has no control for a
   scene's `location_ref`.
8. `locate()` maps a scene id to its first beat with `line: null`. A scene with no beats, or a `"?"` ref, is
   unplaced (`reviewItems.ts:87-104`). `ReviewPanel` prints unplaced refs as raw mono ids and shows no button
   (`ReviewPanel.tsx:136-140`, `:145-147`).
9. The footer list renders a row's location button only when `goToBeat && item.locations[0]`
   (`RunDetail.tsx:453`). It sits in the `review` view only.
10. The run action is `handleRun` in `Rc3Script/index.tsx:322`, enabled by
    `canRun = !submitting && sourceText.trim().length > 0` (`:320`). It writes a new run from the settings panel
    as they are now, not from the selected run's brief. It has no confirmation. `RunDetail` does not receive it
    today.
11. The Direction step already mirrors `REPAIRS` for its own codes (`OVERRIDABLE`, `utils/directionReview.ts:31`)
    with a parity test that slices `rc3_workflow.py` from `# --- check_direction ---`
    (`directionReview.test.ts:19-26`).
12. The stacked layout (`layout="stacked"`, the tool page) has no `ReviewList`. It shows check codes as red chips
    (`RunDetail.tsx` stacked aside) and shares only `approvalBody` with the workspace.

## 3. Decisions

| # | Decision | Chosen | Why |
|---|---|---|---|
| D1 | Where the table lives | New `utils/scriptRepairs.ts`: `scriptRepairs(code) -> { edit, override, rerun }`, a hand-kept copy of the Script part of `REPAIRS`. `auto` is ignored. An unknown code gives `{ edit: false, override: false, rerun: true }`. The prefix before `:` is used for lookup. | Fact 11: the same pattern already works for Direction. Same fallback as `repairs_for` (fact 2). Sending the table on the run doc would touch the backend and every old run for no gain. |
| D2 | Keeping it in step | `scriptRepairs.test.ts` slices `rc3_workflow.py` from `# --- check_script ---` to `# --- check_direction ---` and compares all three flags for every row. It also asserts that the row count is above 15. | Fact 11. Comparing all three flags (not only `override`) also catches a reclassified `edit`. Answers the intent's first open question. |
| D3 | When "Approve with a reason" shows | Only when all of these hold: `workflowContract` is on, the run can be approved (`canApprove`), it has at least one check error, and **every** code in `run.checkErrors` has `override`. Computed once per run as `reasonCanApprove`. | Fact 3: the server accepts a reason only when every error allows it, so a per-card rule would offer a button the server refuses. With the contract off, plain Approve already works (fact 4). |
| D4 | What it does | It sets `needsReason = true` in `RunDetail`. The footer's `ApproveAnyway` then renders, scrolls into view and focuses its input. The card does not approve by itself. | Intent open question 2: #1070 keeps the decision in the footer, and the reason box already exists there. One place to approve, one reason state. |
| D5 | When "Write the script again" shows | On any check item whose code has `rerun`, and on any item that has `edit` but no placed location (fact 8, so there is no line to go to). Not shown when the run is already approved or outdated (the outdated card already says to write again). Disabled while `!canRun`. | Writing again always produces a new run. This is the only way out for a malformed scene that cannot be located. |
| D6 | What it does | It calls `handleRun` from `Rc3Script/index.tsx`, passed down as a new optional prop `onRunAgain?: () => void` with `runAgainDisabled: boolean`. No new confirmation. The button's `title` says it uses the settings on the left. | Fact 10. The same action as the toolbar, with no new behaviour to test. The hint matters because the settings may differ from the selected run's brief. |
| D7 | When "Go to line" shows | Only when the code has `edit` and the item has a placed location. For other codes, a placed location is shown as plain text (`Scene 3` / `Scene 3, line 2`), not as a button. | Intent: never send the PD to a line that cannot fix the problem (fact 7). The PD still sees where it is. |
| D8 | Unplaced refs | `"?"` is shown as `rc3_review_unplaced_no_id` ("a scene with no id"). Other unplaced ids stay raw mono text, as today. | Intent open question 3: no separate check message; one readable label is enough, and the card's action (D5) is what matters. |
| D9 | Card wording (`why` line) | Picked from the code's repairs and severity (table in §4). `rc3_review_check_why_blocking` / `_warning` stay for codes with `edit`. | "Fix the line" is said only where editing can help. |
| D10 | Footer list | Each row shows: title, then either the line button (D7 rule) or the location as plain text. Below the list there is one action row: "Approve with a reason" (D3) and/or "Write the script again" (D5, if any row qualifies). These are not repeated per row. | Keeps the footer to one line in the usual case (#1070 plan risk: footer height). No row is left without a way forward. |
| D11 | `check_errors` refusal | `handleApprove` maps `check_errors` to `rc3_script_approve_refused_check_errors` instead of the raw message. | Fact 5: the PD can still press Approve on a run that has only rerun codes; the refusal must be in their language. Shared `approvalBody`, so the stacked layout gets it too. |
| D12 | Stacked layout | Unchanged apart from D11. | Fact 12: it has no cards. This corrects the intent's "the tool page gets the same cards". |
| D13 | `workflowContract` off (fact 4: not reachable from today's server; kept because the frontend still reads the flag) | Cards stay `warning`. Codes without `edit` use `rc3_review_check_why_noedit_warning`. "Write the script again" still shows (D5). "Approve with a reason" never shows (D3). | Intent constraint: do not tell the PD they are blocked when they are not. |

## 4. Card wording

`why` key by code repairs (`e`, `o`, `r` = edit, override, rerun) and severity:

| Repairs | `blocking` (contract on) | `warning` (contract off) |
|---|---|---|
| has `e` | `rc3_review_check_why_blocking` (unchanged) | `rc3_review_check_why_warning` (unchanged) |
| `o` and `r`, no `e` | `rc3_review_check_why_override` | `rc3_review_check_why_noedit_warning` |
| `o` only | `rc3_review_check_why_override_only` | `rc3_review_check_why_noedit_warning` |
| `r` only | `rc3_review_check_why_rerun` | `rc3_review_check_why_noedit_warning` |

When D3 is false only because **another** error on the run is not overridable, the `o` cards add
`rc3_review_reason_after_others`.

New keys (KO / EN; the Korean is a draft for the PD to check):

| Key | KO | EN |
|---|---|---|
| `rc3_review_check_why_override` | 대본 작성 AI가 정한 내용이라 줄 편집으로는 바꿀 수 없습니다. 사유를 적고 승인하거나 대본을 다시 쓰세요. | The script writer chose this, and editing lines can't change it. Approve with a reason, or write the script again. |
| `rc3_review_check_why_override_only` | 줄 편집으로는 바꿀 수 없습니다. 사유를 적고 승인하세요. | Editing lines can't change this. Approve with a reason. |
| `rc3_review_check_why_rerun` | 대본을 다시 써야만 해결됩니다. 이 문제는 사유를 적어도 승인할 수 없습니다. | Only writing the script again fixes this. A reason can't approve past it. |
| `rc3_review_check_why_noedit_warning` | 승인을 막지는 않지만 줄 편집으로는 바꿀 수 없습니다. 중요하다면 대본을 다시 쓰세요. | This doesn't stop approval, but editing lines can't change it. Write the script again if it matters. |
| `rc3_review_reason_after_others` | 다른 검사 항목을 먼저 해결하면 사유를 적고 승인할 수 있습니다. | Once the other checks are fixed, you can approve this with a reason. |
| `rc3_review_approve_with_reason` | 사유를 적고 승인 | Approve with a reason |
| `rc3_review_run_again` | 대본 다시 쓰기 | Write the script again |
| `rc3_review_run_again_hint` | 왼쪽의 현재 설정으로 새 대본을 씁니다. | Writes a new script with the settings on the left. |
| `rc3_review_unplaced_no_id` | ID가 없는 장면 | a scene with no id |
| `rc3_script_approve_refused_check_errors` | 승인할 수 없습니다. 대본을 다시 써야 하는 검사 항목이 있습니다. | Can't approve: some checks need the script written again. |

## 5. Requirements

- R1. `scriptRepairs` agrees with every row of the `check_script` part of `REPAIRS` on `edit`, `override` and
  `rerun` (parity test, D2). An unknown code and `SCHEMA:x` behave as `repairs_for` does.
- R2. A ready, unapproved run whose only check error is `UNKNOWN_LOCATION` (contract on):
  - its card has no "Go to line", shows the scene as text and uses `rc3_review_check_why_override`;
  - it offers "Approve with a reason" and "Write the script again";
  - the footer row shows the scene as text, and the footer offers the same two actions.
- R3. Pressing the card's "Approve with a reason" shows `ApproveAnyway` in the footer with its input focused,
  without an approve request being sent. Approving there sends the reason, as today.
- R4. The same run with the scene's `scene_id` missing (ref `"?"`, unplaced) shows `rc3_review_unplaced_no_id`
  and the same actions as R2. No card or footer row is left without an action.
- R5. A run with `UNKNOWN_LOCATION` and `DUPLICATE_SCENE`: no "Approve with a reason" anywhere. The
  `UNKNOWN_LOCATION` card adds `rc3_review_reason_after_others`. Both cards offer "Write the script again".
- R6. A run with only `DUPLICATE_SCENE`: its card uses `rc3_review_check_why_rerun`, does not mention a reason,
  and offers only "Write the script again".
- R7. A run with only an `edit` code that is placed (`DUPLICATE_ACTOR` on `S01_B02`): unchanged from today,
  with "Go to line" and `rc3_review_check_why_blocking`.
- R8. "Write the script again" calls the same handler as the toolbar button, and is disabled exactly when that
  button is.
- R9. With `workflowContract` false, an `UNKNOWN_LOCATION` card is a warning, uses
  `rc3_review_check_why_noedit_warning`, offers "Write the script again", and never offers "Approve with a
  reason".
- R10. An approval refused with `check_errors` shows `rc3_script_approve_refused_check_errors`, in both layouts.
- R11. An approved or outdated run shows none of the new actions.
- R12. Every new key has non-empty KO and EN text; `npm run i18n:check` and `i18n:generate -- --check` pass.

## 6. Out of scope

As in the intent. Also:
- The stacked layout's chips (D12).
- A confirmation for paid runs; the toolbar has none today.
- Direction cards, which already decide per code.

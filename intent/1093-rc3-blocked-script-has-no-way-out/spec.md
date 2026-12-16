# Spec: A blocked RC3 script run says why and offers the way forward

- **Issue:** #1093 (follow-up to #1091)
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Isakh
- **Status:** draft
- **Date:** 2026-12-07

Frontend only, RC3 Script step (stage 40). No change to the backend, the prompts, the `app/prompts/rc3` package, the
schemas or how the handler decides `blocked`. Behind the existing RC3 switches (`RC3_ENABLED`,
`NEXT_PUBLIC_RC3_ENABLED`).

---

## 1. Summary

A run with `status: "blocked"` gets a "No script was written" panel in place of the empty document, in both layouts.
The panel names the step that stopped, lists that step's issues as the reason (the model's message first, code and
path as a detail), shows what the story reading could not tell (its `unknowns`, when there is a story reading), says
in one general sentence what may help, and offers "Write the script again" (the toolbar's run action).

Those issues are no longer listed a second time as grey notes in the checks panel. The checks summary of a blocked
run says that no script was written, never "No issues found". The status pill reads "No script written".

## 2. Facts (from code, 2026-12-07)

1. Prompt 01 blocked: `understand` writes only `{status: "blocked", storyIssues}` and stops
   (`rc3_script_step.py:160-161`). `storyPack` stays `null`, the value the run doc is created with
   (`firestore.py:2562`). `script`, `views` and `scriptIssues` stay empty.
2. Prompt 02 blocked: `adapt` writes `{status: "blocked", scriptIssues, …sourceChecks}` (`rc3_script_step.py:244-252`).
   `storyPack` and `storyIssues` are already saved from 01 (`:164`). `script` and `views` stay `null`.
3. Both schemas allow 01 to answer `review`: a payload **and** at least one issue. `ready` has zero issues, `blocked`
   has a `null` payload and at least one issue (`story.schema.json`, `adaptation.schema.json`, `allOf`). So when 02
   blocks, `storyIssues` may be non-empty: they are 01's notes, not the reason. "Which step stopped" therefore
   cannot be read from which list has issues; it follows from `storyPack`: `null` means 01 stopped.
4. `storyPack.unknowns` is an array of free-text strings, possibly empty (`story.schema.json`, `$defs/payload`).
5. `buildReviewItems` adds every `storyIssues` and `scriptIssues` entry as an `info` note (`reviewItems.ts:165-166`),
   whatever the run's status. `ReviewSummary` shows "No issues found" (`rc3_review_summary_clear`) when there are no
   counts (`ReviewPanel.tsx:86-92`).
6. Workspace layout: the tabs, the document scroll and the approval footer all render only when `run.views` is set
   (`RunDetail.tsx:410`, `:430`, `:468`). The document cell of a blocked run is the header row alone. The checks
   panel renders when `hasChecks` (`:242-247`), which is true for a blocked run with issues.
7. Stacked layout: the document section shows the pill and, with `views`, the tabs (`RunDetail.tsx:588`). The aside
   lists `storyIssues` and `scriptIssues` as amber `IssueList`s titled "Notes…" (`:645-646`). The approval panel
   needs `views` (`:676`).
8. `rc3_script_status_blocked` ("확인 필요" / "Needs a look") is used only by `STATUS_KEYS` in `RunDetail.tsx:44`.
   The runs list shows a coloured dot (`StatusDot`, `index.tsx:535`) and no status text.
9. `handleRun` / `canRun` (`index.tsx:320-345`) write a new run from the settings panel as it is now. The workspace
   mount passes them as `onRunAgain` / `runAgainDisabled` since #1091 (`index.tsx:633-634`). The stacked mount does
   not (`:659-671`). On success the new run is selected.
10. #1091's `CheckActionButtons` renders "Write the script again" (`rc3_review_run_again`, `RotateCcw`, hint as
    `title`) from `actions.onRunAgain` / `runAgainDisabled` (`ReviewPanel.tsx:197-233`).
11. The brief sent to both prompts carries the PD's "Notes for the writer" (`rc3_script_conditions`,
    `production_conditions`, `brief.ts:173`). The story text itself is set in story setup, not on this page.
12. A `failed` run shows `run.error` in a red box (`RunDetail.tsx:423-428`, `:581-586`) and is out of scope.

## 3. Decisions

| # | Decision | Chosen | Why |
|---|---|---|---|
| D1 | Which step stopped | New pure helper `blockedReason(run)` in `utils/blockedRun.ts`. It returns `null` unless `status === "blocked"` and `views` is `null`. Otherwise `step` is `"story"` when `storyPack` is `null`, else `"script"`. `issues` is `storyIssues` for `"story"` and `scriptIssues` for `"script"`. `unknowns` is `storyPack.unknowns` as strings (non-strings and blanks dropped), `[]` for `"story"`. | Facts 1-3. A blocked run with `views` does not occur in real data, but test fixtures build one; such a run keeps its document. This corrects the intent's "follows from where the issues are": after a 01 `review`, both lists have issues. |
| D2 | Where the panel shows | New `BlockedRunPanel` component, rendered in the document area of **both** layouts when `blockedReason(run)` is set. Workspace: a scroll body under the header (same classes as the document scroll), no tabs, no footer. Stacked: inside the document section, under the pill. | Intent open question 2: the stacked page is still used by the old workflow's projects and shows the same empty document today (fact 7). One component costs little. |
| D3 | Panel content, in order | 1. Title by step: `rc3_blocked_title_story` / `rc3_blocked_title_script`. 2. One sentence by step: `rc3_blocked_body_story` / `rc3_blocked_body_script`. 3. "Reason" list: each issue's `message` as text, with `code` and `path` (when set) in mono below. 4. When `unknowns` is not empty: `rc3_blocked_unknowns_title` and the strings as a list, at most 5, then `rc3_review_more`. 5. `rc3_blocked_help` (the general sentence). 6. The action row (D5). | Intent outcomes. Messages are the model's own words; codes are free text, so no wording depends on a code (intent constraint). |
| D4 | `unknowns` | Shown as-is, labelled as what the story reading could not tell; no matching against issue text or codes. Only for `step: "script"` (fact 1: 01 blocked has no story reading). | Intent open question 1. In the observed run they say exactly what is missing ("the specific place name…"), and showing them needs no rule over free text. |
| D5 | Action | "Write the script again" via `CheckActionButtons` with `runAgain` true, `approveWithReason` false and `{ onRunAgain, runAgainDisabled }`. Shown whenever `onRunAgain` is passed; disabled when `runAgainDisabled`. A blocked run cannot be approved, so no other action. | Intent constraint: same handler and disabled state as the toolbar (fact 9, 10). No new confirmation, as #1091 D6. |
| D6 | Stacked layout gets the action | `index.tsx`'s stacked `RunDetail` mount passes `onRunAgain={handleRun}` and `runAgainDisabled={!canRun}`. The props' "workspace only" comments are updated. Elsewhere in the stacked layout `onRunAgain` is not used. | Without it, D5's "at least one action that works" would fail on the tool page (fact 9). #1091's cards are not added there (#1091 D12 stays). |
| D7 | Checks panel, workspace | `buildReviewItems` skips the issues `blockedReason` returns as the reason. 01's notes on a 02-blocked run stay as `storyNote` items. | Intent: the reason is not a grey note. Each issue is shown once. |
| D8 | Checks panel, stacked | The `IssueList` for the stopped step's issues is not rendered; the other list stays (01 notes on a 02-blocked run). | Same as D7 for the stacked aside. |
| D9 | Summary of a blocked run | `ReviewSummary` takes `noScript?: boolean`. When set, its first line is `rc3_review_summary_no_script` in blocking tone (`OctagonAlert`), followed by any other counts; it never shows `rc3_review_summary_clear`. `RunDetail` passes `noScript={Boolean(blocked)}`. | Fact 5: after D7 a 01-blocked run has no items and would read "No issues found". |
| D10 | `hasChecks` | Unchanged. For a 01-blocked run with no other findings the checks panel then shows only D9's line. | Keeps the right column in place; the line points the PD at the document. |
| D11 | Status pill | Change the text of `rc3_script_status_blocked` to "대본 없음" / "No script written". Key, tone and other uses unchanged. | Intent open question 3. Fact 8: the key is used only for this pill, so the change touches nothing else. |
| D12 | Help sentence | One general sentence: if the story text doesn't clearly name a place, a person or an event, naming it in "Notes for the writer" on the left, or in the story text, gives the model something to work with. | Fact 11: the settings field the PD can change here is "Notes for the writer". Covers any code (intent constraint). |

## 4. New and changed strings

KO is a draft for the PD to check.

| Key | KO | EN |
|---|---|---|
| `rc3_script_status_blocked` (changed) | 대본 없음 | No script written |
| `rc3_blocked_title_story` | 원작 읽기에서 멈춰 대본을 쓰지 않았습니다 | Reading the story stopped, so no script was written |
| `rc3_blocked_title_script` | 대본 작성 AI가 대본을 쓰지 않고 멈췄습니다 | The script writer stopped without writing a script |
| `rc3_blocked_body_story` | AI가 원작에서 대본에 필요한 내용을 찾지 못했습니다. 아래는 AI가 남긴 이유입니다. | The model couldn't find what a script needs in the story text. Its reasons are below. |
| `rc3_blocked_body_script` | 원작은 읽었지만, AI가 이 내용으로는 대본을 쓸 수 없다고 판단했습니다. 아래는 AI가 남긴 이유입니다. | The story was read, but the model decided it couldn't write a script from it. Its reasons are below. |
| `rc3_blocked_reason` | 이유 | Reason |
| `rc3_blocked_unknowns_title` | 원작 읽기에서 알 수 없었던 것 | What the story reading couldn't tell |
| `rc3_blocked_help` | 원작에 장소, 인물, 사건이 분명히 나오지 않으면 왼쪽 ‘작성 지침’이나 원작 글에 적어 주세요. AI가 그 내용을 쓸 수 있습니다. 그다음 대본을 다시 쓰세요. | If the story text doesn't clearly name a place, a person or an event, add it to "Notes for the writer" on the left or to the story text, so the model has something to use. Then write the script again. |
| `rc3_review_summary_no_script` | 대본이 작성되지 않았습니다 | No script was written |

Reused: `rc3_review_run_again`, `rc3_review_run_again_hint`, `rc3_review_more`.

## 5. Requirements

- R1. `blockedReason` returns `null` for `ready`, `running` and `failed` runs, and for a blocked run that has `views`.
- R2. A blocked run with `storyPack: null` and one story issue gives `step: "story"`, that issue and no unknowns.
- R3. A blocked run with a story reading, one story note (01 answered `review`) and one script issue gives
  `step: "script"` and only the script issue; `unknowns` holds the reading's strings, blanks dropped.
- R4. Workspace, the sandbox shape (02 blocked, `MISSING_LOCATION_DATA` on `StoryPack.locations`, `locations: []`,
  `unknowns` naming the place):
  - the pill reads `rc3_script_status_blocked`'s new text;
  - the document area shows `rc3_blocked_title_script`, the issue's message, `MISSING_LOCATION_DATA` and its path,
    the unknowns, `rc3_blocked_help` and "Write the script again";
  - the checks panel has no `rc3-review-scriptNote` card and its summary shows `rc3_review_summary_no_script`.
- R5. Workspace, 01 blocked: the panel shows `rc3_blocked_title_story` and the story issues, no unknowns section;
  the checks summary shows `rc3_review_summary_no_script` and never `rc3_review_summary_clear`.
- R6. Workspace, 02 blocked after a 01 `review`: the 01 note is still a `rc3-review-storyNote` card; the script issue
  appears only in the panel.
- R7. "Write the script again" calls `onRunAgain` once per press, and is disabled exactly when `runAgainDisabled`.
  Without `onRunAgain` the panel shows no button but everything else.
- R8. Stacked layout, same runs as R4 and R5: the panel shows in the document section with "Write the script again";
  the aside does not list the reason issues; `index.tsx` passes `onRunAgain` and `runAgainDisabled` to it.
- R9. A blocked issue whose code is unknown to the page (for example `CANNOT_ADAPT_SOURCE`) renders the same way:
  message, code, path. No text or behaviour depends on the code.
- R10. More than 5 unknowns show 5 and `rc3_review_more` with the rest.
- R11. Ready runs are unchanged: #1070's layout, #1091's cards and the summary behave as before (existing
  `RunDetail.test.tsx` and `RunDetail.workspace.test.tsx` pass unchanged except where they assert the blocked pill
  text).
- R12. Every new or changed key has non-empty KO and EN; `npm run i18n:check` and `i18n:generate -- --check` pass;
  no Korean literals in components (`mithril/no-raw-hangul`).

## 6. Out of scope

As in the intent. Also:
- Matching `unknowns` or issue text to a specific suggestion (D4).
- Moving the PD to "Notes for the writer" or story setup from the panel; the help sentence names them.
- A confirmation for the paid run; the toolbar has none (#1091 D6).
- The runs list's dot colour for blocked runs.

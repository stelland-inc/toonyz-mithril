# Intent: A Script check the line editor cannot fix leaves the PD with no way out

- **Author:** Rafi Isakh
- **Issue:** #1091
- **Type:** bug
- **Status:** draft
- **Date:** 2026-12-07

## Problem

On the RC3 Script step (stage 40, `rc3-script`), a scene whose place is missing, or is not in the story reading,
fails `check_script` with `UNKNOWN_LOCATION` (`mithril-backend/app/core/rc3_script.py:262`). The ref recorded
for it is the scene id.

The backend already decided how the PD gets past this code. `rc3_workflow.REPAIRS` has
`"UNKNOWN_LOCATION": (OVERRIDE, RERUN)` (`app/core/rc3_workflow.py:38`): approve with a written reason, or
write the script again. Editing does not fix it.

The screen says otherwise and offers neither of those:

1. The footer says "Resolve these before approving:" (`RunDetail.tsx:443`). The check card says "Approval is
   refused as it stands. Fix the line, or approve with a reason where the check allows it."
   (`rc3_review_check_why_blocking`, `ReviewPanel.tsx:209`).
2. The card's only action is "Go to line". It opens the scene's first line in the line editor, and
   `ScriptBeatEditor` has no control for a scene's place: the place appears only in the read-only scene
   heading. The PD arrives at a line that cannot fix the problem.
3. When the scene has no lines, or the model left out `scene_id` (the ref is then `"?"`), `locate()` returns
   null (`reviewItems.ts:87-93`). The ref goes into `unplaced`, "Go to line" does not render, and neither the
   card nor the footer list shows any action. This is the case the PD reported on 2026-12-07: the screen asks
   them to check something and gives them nothing to press.
4. The real ways out are hidden:
   - **Approve with a reason.** `ApproveAnyway` appears only after the PD presses Approve and the server
     refuses with `override_reason_required` (`RunDetail.tsx:218`, `:278`). Nothing on the card says
     Approve is the way forward; the card and footer tell them to resolve the problem first.
   - **Write the script again.** This is the toolbar's "Write script" button (`Rc3Script/index.tsx:386`).
     The card does not point to it.

The same mismatch affects every Script check code that cannot be fixed by editing:

| Code | `REPAIRS` | What the card offers today |
|---|---|---|
| `UNKNOWN_LOCATION`, `UNKNOWN_SOURCE`, `UNKNOWN_EVENT`, `UNKNOWN_CHANGE_SOURCE`, `REQUIRED_MOMENT_MISSING` | override, rerun | "Fix the line" and "Go to line" |
| `DUPLICATE_BEAT`, `DUPLICATE_SCENE`, `SCHEMA` | rerun only | "Fix the line, or approve with a reason", but approving with a reason is refused and the line cannot be fixed |

The Direction step does not have this problem: it decides per code with `canOverride`
(`utils/directionReview.ts:31-91`), and a parity test keeps that copy equal to `REPAIRS`
(`directionReview.test.ts:19`). The Script step has no such table.

## Proposed outcome

Each Script check card offers the way past it that `REPAIRS` allows for its code, and says what that is.

- **Codes editing can fix** (`edit` in `REPAIRS`): unchanged. "Go to line" and the current wording.
- **Codes a reason can clear** (`override`): the card says the script writer chose this and the line editor
  cannot change it. It offers "Approve with a reason" right there, without the PD first pressing Approve to be
  refused. The approval still goes through the same server rule, so the server still decides.
- **Codes a re-run can clear** (`rerun`): the card offers "Write the script again", the same action as the
  toolbar button. A code that also allows `override` shows both actions.
- **Codes only a re-run can clear** (`DUPLICATE_BEAT`, `DUPLICATE_SCENE`, `SCHEMA`): the card does not mention
  approving with a reason. It offers only "Write the script again".
- **Where it happened**: "Go to line" is shown only when editing can help. Otherwise the card names the scene
  ("Scene 3", or the raw scene id when it cannot be placed) as plain text, so the PD still knows where the problem
  is.
- The footer's "Resolve these before approving" list uses the same decision. A row with no line to go to shows
  the action that applies, never a blank row.

Outcomes:
- No Script check card or footer row is left with no action while approval is blocked.
- No card tells the PD to "fix the line" for a code that editing cannot fix.
- The frontend copy of the repair table cannot drift from `REPAIRS`: a test fails when the backend gains or
  reclassifies a Script code and the frontend has not followed.

## Affected users and systems

- Users: PD.
- Pipelines and project types: RC3 only.
- Stages: Script (40), workspace layout. The tool-page (stacked) layout has no check cards, only code chips;
  it gets only the translated refusal (spec D11, D12).
- Frontend: `Rc3Script/components/ReviewPanel.tsx`, `RunDetail.tsx` (footer list, opening `ApproveAnyway`),
  `Rc3Script/index.tsx` (passing the run action to `RunDetail`), a new Script repair table beside
  `utils/directionReview.ts`, and `public/translations.csv` (new strings, KO and EN).
- Backend: none, apart from a possible parity test or an exported copy of `REPAIRS` (spec decides).
- Data: none. Old runs load unchanged.
- Prompts: none.

## Constraints

- No change to the checks, to `REPAIRS`, or to what the server accepts at approval. The server stays the only
  judge; the card only offers what the server would accept.
- `ApproveAnyway` keeps its 10-character minimum and its recorded `override`.
- "Write the script again" starts a paid run. It calls the toolbar button's own handler (`handleRun`) and is
  disabled whenever that button is (`canRun`, submitting).
- With `workflowContract` off, the cards are warnings and approval is not blocked. The wording must not tell
  the PD they are blocked. The action may still be shown.
- #1070's one-screen layout stays: footer outside the document scroll, cards in the right column.
- New UI text goes through `t()` and `public/translations.csv`; no Korean literals in components.

## Out of scope

- Editing a scene's place in the line editor. That would add `edit` to `UNKNOWN_LOCATION` in `REPAIRS`; it is a
  separate decision, probably on the PD's request.
- Why the model writes a scene with no place, or with a place the story reading lacks (prompt 02, a delivered
  package).
- Direction (stage 41) and later stages, which already decide per code.
- `SourceChecks` and `SemanticReview` findings, which are advisory and never block approval.

## Measurement

On sandbox, a run with a scene whose `location_ref` is empty (made by hand in Firestore, or found with a
read-only scan of `rc3Runs` for `UNKNOWN_LOCATION`):
- before: the card has no action (no lines) or "Go to line" to a line that cannot fix it;
- after: the card offers "Approve with a reason" and "Write the script again", and approving with a reason
  succeeds without first being refused.

Then the same for one code that only a re-run can clear (`DUPLICATE_SCENE`): the card offers only the re-run.

## Open questions

- ~~How does the frontend get the table?~~ Spec D1, D2: a hand-kept copy with a parity test, as Direction does.
- ~~Does "Approve with a reason" on a card approve straight away?~~ Spec D4: it opens the footer's reason box.
- ~~Does an unplaced scene (`"?"` ref) get its own message?~~ Spec D8: no, only a readable label.

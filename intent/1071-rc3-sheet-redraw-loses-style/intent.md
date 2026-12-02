# Intent: RC3 sheet redraw after an edit loses the original art style

- **Author:** Rafi Ramadhan (from PD feedback)
- **Issue:** #1071
- **Type:** bug
- **Status:** accepted
- **Date:** 2026-11-30

## Problem

On the RC3 Sheets step (`rc3-sheets`, stage 41) a PD edits a sheet's text and draws it again, either
from their edited drawing instructions or after `설명으로 다시 만들기` (Rebuild from the description).
The new picture sometimes comes out as a realistic photo even though the sheet it replaces was drawn
in the project's style. PD example: a character in a black outfit, drawn in a Western cartoon style,
should only change to a white hanbok. The redraw comes back photoreal.

The PD expects the redraw to apply the requested change to the existing picture, with everything
else, the art style above all, staying as it was.

Today's code works like this (checked on `sandbox`, d334deae5):

- **Every draw starts from text only. The current picture is never sent.** Characters and items go
  to `/api/prop-design/orchestrator/submit` with the prompt, plus the PD's references and identity
  anchors when there are any (`useRc3Sheets.ts`, `submitSheetJob`). Backgrounds go to
  `/api/generate_bg_sheet/generate-image` with only a prompt and a negative prompt
  (`drawBackground`). Nothing ties the redraw to the picture being replaced, so the style, pose,
  colours and framing can all drift.
- **The style travels only as prompt text.** `stylePrompt()` takes the project's chosen style, else
  the run brief's style. When both are empty, character and item prompts carry no style
  (`sheetPrompt.ts`, `rc3PropSheetPrompt`). Style anchor images are attached only if the PD saved a
  style profile on this step (`useRc3StyleProfile`), which is optional.
- **An edited prompt goes exactly as typed** (`nextDrawing.ts`, `rc3NextDrawing`). If the PD's
  rewrite leaves out the `Style: …` part, the draw has no style at all.
- **Characters and items have no guard against photorealism.** The "photorealistic, photograph, …"
  negative prompt (`buildBgNegativePrompt`) is used only for backgrounds.
- `설명으로 다시 만들기` throws away the edited instructions and rebuilds the default prompt from the
  description (`rebuildPromptImpl`). It does not edit the existing picture either.

## Proposed outcome

- When a sheet already has a picture and the PD draws again after changing its description or its
  drawing instructions, the redraw is an edit of the current picture: the current picture is sent as
  the base and the model is told to change only what was asked and keep everything else (art style,
  line and colour treatment, pose, framing, layout of the sheet, the parts of the design that were not
  mentioned).
- In the PD example, the result is the same cartoon character, in the same style, in a white hanbok.
- Every draw carries the project's style, including a draw from edited instructions. A PD's edit can
  no longer silently drop it. (A guard against a photo look on fresh draws is out of scope, D6.)
- A sheet with no picture yet is drawn as it is today.
- The PD can still ask for a completely new drawing instead of an edit (D1).
- The sheet's history shows the redraw as a new version, and the replaced picture stays restorable
  (as #1020 does today).

## Affected users and systems

- Users: PD.
- Pipelines and project types: RC3 project types only.
- Stages: `rc3-sheets` (`Rc3SheetsStep`, `useRc3Sheets`, `SheetEditArea`, `nextDrawing`,
  `sheetPrompt`).
- Frontend routes: `/api/prop-design/orchestrator/submit`; `/api/generate_bg_sheet/generate-image`
  in a follow-up only (D3).
- Backend: `prop_design_jobs.py` (new request field for the base picture),
  `handlers/prop_design_sheet_generation.py` (send the base picture to the provider, labelled as the
  picture to edit, not as a style or identity anchor), `JobDocument` and the request models on both
  sides.
- Prompts: the edit instruction is new prompt text, so it goes into a registered template with its
  own version and a relock (`guides/prompt-management.md`). The default character, item and
  background prompts change if the style or negative-prompt fixes touch them. `app/prompts/rc3/` is
  not touched.
- Data: the job records which picture it edited. Old sheets and jobs must still load.

## Constraints

- Identity anchors for variants (audit P1.3), the PD's own references (#1000, #1001) and style
  anchors (#1002) keep working, and keep their order and labels. The base picture is a separate
  input and must not displace them.
- The person guard on backgrounds (D11: an edited prompt with a person in it is never sent unseen)
  still applies.
- Style scoring and its retries (`_stage_score`) still run. A retry edits the same base picture.
- Nothing changes for Pipeline A or the Prop Designer stage outside RC3.
- New UI text goes through `t()` and `public/translations.csv` (KO and EN).
- New behaviour sits behind a backend switch in `app/config.py`, default off, until the PD signs it
  off on sandbox.

## Out of scope

- Masked or region edits (painting the part to change).
- Changing how the default sheet prompts describe a character.
- Editing scene pictures on the Storyboard step.
- Choosing a different image provider.

## Measurement

On sandbox, with the PD: a fixed set of sheets (at least the hanbok example, one item, one
background if included), each redrawn with a one-detail change, in both a cartoon and an anime
project. Pass when the requested detail changed, the style matches the replaced picture, and the
style score does not drop below the first draw's. Compare against the same redraws with the switch
off.

## Decisions (2026-11-30)

- **D1:** Once a sheet has a picture, Draw after a text change edits that picture. A separate,
  clearly labelled "draw new" button starts from scratch.
- **D2:** `설명으로 다시 만들기` keeps its meaning: it only drops the edited drawing instructions and goes
  back to the ones built from the description, and never draws. Its label or hint may be made
  clearer; the edit happens on the next Draw (D1).
- **D3:** Characters and items only. Backgrounds keep today's draw and get the edit mode in a
  follow-up issue.
- **D4:** With no project style, an edit takes its look from the current picture. A first draw with
  no style shows a suggestion to choose one, without blocking the draw.
- **D5:** No separate spike. The edit sends a short change instruction (not the whole sheet prompt)
  with the current picture labelled as the picture to edit, apart from style, identity and PD
  references. Style holding is checked on sandbox behind the switch, by the Measurement above.
- **D6 (from the spec, 2026-11-30):** No separate "not a photograph" wording for fresh draws. The
  edit carries the base picture's style, and every draw carries the style text; a fresh draw that
  still comes back photoreal is a follow-up issue, decided from the sandbox measurement.

## Open questions

None.

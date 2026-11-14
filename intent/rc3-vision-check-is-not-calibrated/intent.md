# Intent: the vision check is not calibrated

- **Author:** mizan
- **Issue:** none yet. Roadmap task P2.3 of the 2026-11-14 audit (`docs/audit/MITHRIL_IMPLEMENTATION_ROADMAP.md`, local).
- **Type:** fix (gated: `RC3_QA_CALIBRATION_ENABLED`, on in `rc3.v3`)
- **Status:** draft
- **Date:** 2026-11-15

## Problem

VIS-19: the vision check is not reliable enough to act on.

- **The check took most answers at face value.** It asked a small model free-form yes/no questions and took the answers as given. Only the head count and the hair were held against the words the model wrote. A "yes" on a costume was believed.
- **Unanswered hard questions passed.** "Unsure" and a missing answer never became a finding, even on a hard question.
- **The crowd correction ignored the direction.** It always said "nobody else in the frame". On 2026-11-14 SH003 a person was missing, and the correction pushed the redraw the wrong way.
- **No second opinion.** The same Flash model that checks also decides. Nothing confirms a hard finding before it can act.
- **Calibration was never enforced.** The calibration script (κ per kind) exists, but nothing in code required a kind to be calibrated before it could trigger a redraw.

## Proposed outcome

1. **Structured answers, compared in code.**
   - The head count question asks for `count`, an integer.
   - The hair question asks for `hair_colour` and `hair_length`, from fixed lists.
   - The costume question asks for the three most visible `garments`.
   - Code compares these with the plan and the card:
     - The count decides the head count question either way.
     - Hair and garments only turn a "yes" into a "no" when they contradict the card. They never turn a "no" into a "yes".
2. **Direction-aware crowd corrections.**
   - Too many people: "only A, B in the frame; remove the extra person".
   - Too few: "all of A, B in the frame, each as on their sheet".
   - An empty frame that has someone in it: "remove every person".
3. **Unsure is soft.** An unsure or missing answer to a hard question is a soft finding: shown, never acted on. The door question is the exception, since unsure is its answer when no door is in view.
4. **Escalation.** The questions behind hard findings are asked again of `RC3_VISUAL_QA_ESCALATION_MODEL` (Gemini 2.5 Pro by default). A finding that model does not confirm becomes soft (`overruledBy`). If the escalation call fails, the findings stand.
5. **A κ gate.**
   - A redraw kind in `RC3_VISUAL_QA_REDRAW_KINDS` acts only when the stored calibration marks it ready (κ ≥ 0.6 on at least 50 PD labels).
   - The calibration lives in `rc3Calibration/visualQa`.
   - `scripts/rc3_visual_qa_calibrate.py`:
     - `score --save` writes the record.
     - `export --append` builds one sheet across storyboards.
     - An `image` column links each frame or clip.

## Deviations

- **No labelled set yet.** The roadmap's set of about 50 frames per hard kind needs the PD to label it, so no kind acts on `rc3.v3` until it is done. `rc3.v3` keeps `RC3_VISUAL_QA_REDRAW_KINDS` empty.
- **The labelling view is the CSV sheet.** It has a link per row. There is no page yet.
- **Clip questions are unchanged.** They get the soft-unsure rule and escalation, but no structured fields.

## Out of scope

- The style check (VIS-07) and the redraw chain (PERF-13): `intent/rc3-redraws-carry-stale-corrections`.

# Intent: RC3 scripts are approved without a check of their meaning against the source

- **Author:** mizan
- **Issue:** #1059 (follows #979 and #983, which left RC3 prompt 07 out of scope)
- **Type:** improvement
- **Status:** draft
- **Date:** 2026-11-25

## Problem

Nothing compares what an RC3 script *means* with the source before the PD approves it. The checks that exist are
deterministic:

- `check_script` (`app/core/rc3_script.py:206`) checks IDs, references and structure.
- `rc3_fidelity` checks locked lines and required moments, when a contract applies.
- `rc3_source_checks` (behind a gate) compares references, names, places, order and quoted lines. It is warn-only and
  calls no model.

None can tell that a promise is mentioned but its terms are lost, that a reaction lost the action it answers, that a
dream's observer and its younger self are mixed up, that a character learns something too early, or that comic
annoyance became fear. Today the PD has to find these by eye. A defect found after approval is costlier: direction,
sheets, frames and clips are built on the script.

The RC3 package has a prompt for this, `app/prompts/rc3/prompts/07_semantic_review.txt`. Nothing calls it:
`rc3_templates.py` loads 00, 01, 02, 03, 05 and 06 only. The package authors updated 07 on 2026-11-20, and the update
changes nothing a PD sees.

`IMPLEMENTATION.md` (execution order, step 3) puts 07 after `check_script` and before direction, with the PD.

## Proposed outcome

Behind a default-off gate (proposed `RC3_SEMANTIC_REVIEW_ENABLED`):

1. When a script run becomes `ready`, a 07 review **starts automatically as its own job**, before the PD approves it.
   The PD can read and approve the script while it runs. A review that could not start (for example, too little
   balance) or failed shows why, with a button to try again.
2. 07 reads the source paragraphs, StoryPack, brief, `editorial_contract` (the same fidelity inputs 02 reads), script
   and story view. Direction and the assembled requests don't exist yet and are not sent. Previous findings are sent
   only when they exist for an earlier version of this run's script.
3. The reply is checked against the package's `review.schema.json` and stored with the `scriptDigest` it reviewed, the
   prompt version and the model.
4. The script step shows the findings beside the approval: severity, location, what differs from the source, the
   stage to repair and the suggested fix. `unverified_items` are listed separately.
5. "No findings" reads as "none reported", never as "passed".
6. After a script edit, the stored review is marked out of date. It is never shown as a review of the new script. The
   PD starts the next review with a button: edits come in bursts, and each would otherwise pay for a review.
   One review per `scriptDigest`, unless the PD asks for another.
7. The review is **advisory**. It does not change the script, `checkErrors`, the run's status or its approval.

With the gate off, requests, stored fields, pages and cost are unchanged.

## Affected users and systems

- Users: PD.
- Pipelines and project types: text-to-video; `text-to-video-rc3`, `webnovel-trailer-rc3`.
- Stages: `rc3-script` only.
- Backend: RC3 templates and the language block, one structured model call, credit estimate, result storage.
- Frontend: the script step; new copy through `public/translations.csv` and typed `t()`.
- Data: a review record tied to a run under `projects/{projectId}/rc3Runs/{runId}`. No migration; a run without one
  shows "not reviewed".
- Prompts: 07 becomes a registered, locked template. Package files are not edited.

## Constraints

- **Package text as delivered.** `00_common` once, then 07, then Mithril's language block, like the other stages. A
  wording change comes from the package authors (`guides/prompt-management.md`, #979 exception).
- **A failed review must not fail the script.** `call_stage` marks its run document `failed` and raises on any provider
  or schema error. The review must not write that status to the script's run.
- **Not in `checkErrors`.** Those block approval under `rc3_workflow_contract_enabled`.
- **Paid call.** It goes through the #1053 spend gate and ledger, and its usage is booked like the other stages,
  including when the reply fails the schema (#1014).
- **No new gate on the PD.** `rc3_review.py` records that model verdicts vary on identical input.
- **`review_gate` stays separate.** It validates a PD's approval record; a model reply is never passed to it as one.
- The reply's `status` (`ready`, `review`, `blocked`) describes the review reply. It is not copied onto the run.
- A finding whose scene or beat cannot be found in the script is still shown, without a link.

## Out of scope

- Checkpoint B (script against direction) and C (script and direction against assembled video requests).
- RC3 08 (media review) and RC3 04 (asset design).
- Blocking approval, or requiring a reason to approve, on `critical` findings. Decide after measuring.
- Applying a suggested fix, re-running 02 with the findings, or any automatic repair loop.
- Reviewing scripts made before the gate in bulk.
- Dismissing or answering single findings.
- Replacing `rc3_fidelity` or `rc3_source_checks`.

## Measurement

No baseline exists: no review has run. Before enabling it for PDs:

1. Pick at least 5 existing RC3 scripts, including one with a dream or flashback. The PD lists their meaning defects
   by eye, without seeing the review. Add copies with known defects planted: a lost promise, a wrong speaker, a removed
   triggering action, an early reveal.
2. Run 07 three times on each, with identical input.
3. Report: PD-listed and planted defects found; findings the PD rejects as false; how much the three runs agree on
   `critical` and `major` findings; cost and time per review.

Accepted bar: every planted `critical` defect found in at least 2 of 3 runs, and at most 1 in 4
`critical`/`major` findings rejected. Separately, a test shows the gate-off path is unchanged, a failed review leaves the
script `ready`, and an edit makes the review out of date.

## Open questions

1. ~~When does it run?~~ Answered 2026-11-25 (user): automatically. After a PD edit: a button, not an automatic
   re-run.
2. ~~Which model?~~ Answered 2026-11-25 (user): Gemini first (`gemini-3.8-flash`), changeable later. The provider and
   model are their own settings, separate from the script writer's, so a change is configuration only (among the
   providers RC3 supports, Gemini and Anthropic). Accepted: by default the reviewer is the same model as the writer
   and may share its blind spots. The measurement shows whether that matters.
3. ~~Findings language?~~ Answered 2026-11-25 (user): Korean, like the other RC3 stages (spec D2).
4. ~~`rc3_source_checks` candidates?~~ Not in the first version; 07 doesn't name them as input.
5. ~~Cost, and who may start one by hand?~~ Answered 2026-11-25 (user): all users. The user who starts it pays. An
   automatic review has its own estimate and ledger entry, not part of the script submit's; a low balance leaves the
   script ready and the review "not run".
6. ~~The measurement bar?~~ Accepted 2026-11-25 (user). The PDs are the users.

None open.

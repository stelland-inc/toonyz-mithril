# Intent: RC3 repeats the mistakes PDs have already corrected, because corrections are never learned from

- **Author:** Rafi Ramadhan
- **Issue:** #1072
- **Type:** improvement
- **Status:** draft
- **Date:** 2026-11-30

## Problem

PDs correct RC3 scripts every day, and the next story's draft makes the same mistakes again. Nothing reads the
corrections, compares them across works, or feeds what they show back into generation or checking.

The raw material is already stored (checked on `sandbox`, 16a41f4cf):

- **The model's draft and the edited script, side by side.** The first edit copies the draft to `run.modelScript`
  (`app/services/firestore.py`, `apply_script_edit`).
- **One record per change.** Each edit to a beat's text or speaker is appended to `run.edits` as
  `{kind, beatId, field, before, after, reason, baseDigest, newDigest, by, at}`. Resets (`reset_beat` /
  `reset_all`, `app/core/rc3_script.py`) put the model's text back,
  so they undo a PD's edit and are not corrections. Direction and storyboard keep `edits` the same way.
- **Approval tied to an exact version.** Approval stores the `script_digest` and the approver
  (`app/api/routes/rc3_approvals.py`, `approve_rc3_script`).
- **Review findings.** The 07 semantic review (#1059, `rc3_semantic_review_enabled`) stores findings against the
  `scriptDigest` it read.

What's missing:

1. **No one looks across runs.** Each record is read only by the run it belongs to.
2. **Records say what changed, not why.** `reason` is optional free text and mostly empty. Two edits that fix the same
   kind of error can't be recognised as the same.
3. **The costliest errors leave no diff.** Edits can only change a beat's text or speaker. A wrong central event, a lost
   cause, or a dropped promise is fixed by re-running or abandoning the run, or in a written comment to the
   team. None of these is recorded as an error with a type.
4. **Lessons have been learned by hand, from one story.** `02_adaptation_script.txt` and `07_semantic_review.txt` hold
   rules written for a single test story (a dream of a younger self, a pinky promise to marry, the dream field vs. the
   room, a hug before a push, an "ordinary" reaction rather than fear). For that story they belong in its `brief` and
   `editorial_contract`. Written as rules for every story, they pull other genres toward problems they don't have.
   There was no way to tell a recurring error from one story's needs.
5. **No proof a fix helped.** No eval runs RC3 (`eval/` covers Gate 0/1 only, and nothing in it calls RC3; see #1073), so no
   change to a rule or check can be measured on other stories.

## Proposed outcome

A loop **beside** the pipeline, not a new stage in it. Per-story runs keep their shape. With no approved rules, they
behave exactly as today.

1. **Record more signals.** Besides beat edits: re-runs of the script, abandoned runs, 07 findings the PD acted
   on or dismissed, and written review comments on a run.
2. **Give every signal a type.** The edit box offers one-tap reason chips from a fixed error list (for example
   `speech_level_wrong`, `tone_escalated`, `promise_terms_missing`, `cause_missing`, `dream_reality_merged`,
   `ending_missing`, `spoken_line_in_action`). An offline job labels signals with no chip against the same list, with
   its evidence (the source paragraphs) and a confidence. A chip overrides a label.
3. **Count across works.** A periodic job (not part of any run) groups typed signals by category and counts works, PDs
   and projects. A category becomes a **candidate** only when it appears in at least 2 works by at least 2 PDs (D1).
   Anything below that stays a note on its own project and never becomes a general rule.
4. **Draft a rule, and a person decides.** For each candidate, the job drafts one general rule that doesn't name the
   original characters, with the cases it came from and the exceptions it saw. A person (the quality owner) accepts,
   edits or rejects it on a report page. Nothing reaches a run without that decision.
5. **Use an accepted rule in two places:**
   - **Checking:** a new check in `check_script` where the error can be checked deterministically, otherwise a new item
     for 07. It shows on the script step like other check errors. A run whose check fails may get one repair pass for
     the affected beats, sharing the existing retry budget.
   - **Generation:** wording for the `rc3/` package authors, with its evidence, to add to 02 as a general rule or as a
     curated failure list passed in as data (D3). It ships like any prompt change: version bump, relock, `SHA256SUMS.txt`.
6. **Prove it.** Every corrected case behind an accepted rule becomes an RC3 eval case. The report shows each
   category's rate in PD corrections and in the eval, before and after. A rule that doesn't lower its own rate, or
   that raises another category's, is withdrawn.

## Affected users and systems

- Users: PD (reason chips); quality owner (report, rule decisions); `rc3/` package authors (rule wording).
- Pipelines and project types: RC3 only (`text-to-video-rc3`, `webnovel-trailer-rc3`). Script stage first; direction
  and storyboard edits are recorded the same way but are out of scope for rules (see Out of scope).
- Frontend: reason chips in the script edit box (`Rc3Script`); a report and rule-decision page. New copy through
  `public/translations.csv`.
- Backend: a typed `category` on edit records; new records for re-runs, abandoned runs, comments and finding
  outcomes; an offline labeling and counting job (Taskiq, scheduled); rule storage with status
  (candidate / accepted / rejected / withdrawn); new checks in `app/core/rc3_script.py` or 07 inputs.
- Prompts: a new backend template for labeling signals and one for drafting rules (registered, versioned, locked).
  `app/prompts/rc3/` changes only through its authors.
- Eval: an RC3 runner over saved cases (depends on the RC3 eval, #1073).
- Data: new collections for typed signals and rules. Old runs keep loading; their edits are labeled by the offline job.

## Constraints

- No rule, check or prompt change reaches a run without a person's decision.
- `app/prompts/rc3/` wording comes only from its authors (`guides/prompt-management.md`). Rules go to them as proposals,
  not as edits to the package.
- Source text and dialogue from one client's work never appear in another project's prompts, checks or reports. Rules
  and cross-project reports carry abstracted patterns only; quoted cases are visible only inside their own project.
- The labeling and counting job never blocks or slows a run. If it fails, runs are unaffected.
- A new check is warn-only until its rule is measured, like `rc3_source_checks`.
- Each new behaviour sits behind its own backend switch in `app/config.py`, default off.
- Existing records keep their shape. `category` is added beside `reason`, not in place of it.

## Out of scope

- Training or fine-tuning any model.
- Changing any prompt automatically.
- Rules from direction, sheet, storyboard or video edits (recorded, but rules for them come in a follow-up).
- Moving the existing story-specific rules out of 02 and 07. That is a proposal for the package authors, and this work
  supplies its evidence.

## Measurement

**Trial on the dream and pinky-promise story.** Move its specifics (the "자격" echo, turning twenty, the silver-gray
hair, the 112 call and the ending there) into its own `brief` / `editorial_contract`, and enter its known past failures
as typed signals. Expected: about five candidates from one work, none promoted. With the second work that has signals,
check which candidates repeat. The ones that do are the first real rules.

**After that**, per accepted rule, on sandbox:

- Its category's rate in PD corrections, per month, before and after.
- Its category's rate on its eval cases, before and after.
- Other categories' eval rates do not get worse.
- Labeling quality: on a hand-labeled sample of at least 50 signals, the offline label matches the person's label in at
  least 80% (D4).

## Decisions

- **P1 (2026-11-30): Phase 1 scope, about 2 days of a 6-day plan shared with #1073.**
  - **In:** the fixed category list on both sides; an optional `category` on script edits; reason chips in the script
    edit box; a labeling script with a one-time backfill of existing `run.edits`; counting with the 2 works / 2 PDs
    threshold and only abstract patterns across projects; rule drafts written into the report; accepted rules kept in
    a versioned `rules.yaml`; export of a rule's cases into #1073 cases.
  - **Rules are decided through a PR, not a page.** Accepting a rule means adding it to `rules.yaml` in a reviewed PR.
    A person still decides, and the PR keeps the history.
  - **Scripts run by hand, not on a schedule.** Labeling and counting are offline scripts, not a Taskiq job.
  - **Tests:** registering and locking the new templates (CI enforces it), and one test for `category` on the script
    edit route, the only change to a production route. The offline scripts are not unit-tested in phase 1.
  - **Postponed:** signals from re-runs, abandoned runs, acted-on or dismissed 07 findings and written comments (D5);
    the report and decision page; the scheduled job; the repair pass; rules passed into 02 as data (D3). Each comes
    back when the data shows it's needed.
  - **Schedule:** day 1 specs for both issues, the category list, `category` on edits, reason chips; day 5 labeling,
    backfill and counting; day 6 rule drafts, `rules.yaml` and export to the eval.
- **D2 (2026-11-30):** An admin is the quality owner: an admin signs off rules and approves `rules.yaml` PRs.
- **D4 (2026-11-30):** Model labels count from confidence 0.6. Labels below that are reported but don't count toward
  a candidate.
- **Sandbox data only (2026-11-30):** Phase 1 reads sandbox only, because production data is out of date. This also
  narrows D6: the volume that matters is sandbox's.

## Open questions

- **D1:** Is "2 works, 2 PDs" the right promotion threshold, or should it scale with volume?
- **D3:** Do accepted rules reach 02 as package wording (written by the authors), or as a separate, versioned failure
  list passed in as data and picked by genre? This needs the package authors' agreement either way.
- **D5:** Where do written comments come from today (chat, a document, the app)? If not from the app, is a comment box
  on the run part of this issue?
- **D6:** How many approved RC3 runs with edits exist on sandbox? If too few, the first step is only
  recording and chips, and counting starts later.

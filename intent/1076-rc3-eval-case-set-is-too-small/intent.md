# Intent: The RC3 eval has 14 hand-picked cases and no held-out set, so a tuned prompt can't be told apart from an overfitted one

- **Author:** Rafi Ramadhan
- **Issue:** #1076 (follows #1073 and #1075, needed by the prompt optimizer)
- **Type:** improvement
- **Status:** draft
- **Date:** 2026-11-30

## Problem

#1073 phase 1 ends with a first set of 14 chapter-1 cases (#1073 spec S9). That is enough to see where RC3 is weak, but
not enough to tune prompts against:

- **Too few cases to generalise from.** A change tuned while watching 14 stories will fit those stories. This is
  the failure #1072 describes in `02_adaptation_script.txt` and `07_semantic_review.txt`: rules written for one test
  story pulled other genres off course. An automated optimizer would do the same thing faster.
- **No held-out set.** Every case is visible to whoever changes a prompt, and every case is in the baseline. There is
  no set that a change was not tuned on, so a gain can't be shown to carry over to stories nobody looked at.
- **Narrow coverage.** All 14 are chapter 1 of a webnovel, mostly romance and martial arts, cut by blank lines, with
  one brief (60-second trailer, no voiceover). Nothing covers later chapters that rely on series context, the
  `line` split mode (#1073 S11), other brief settings, or very short or very long episodes.
- **The set-level noise is too high to see small changes.** How many cases are needed depends on the per-case noise
  measured in intent/1075-rc3-eval-score-is-not-trusted. With 14 cases, only large changes will rise above it.
- **Review doesn't scale.** Each case costs a PD about 15–20 minutes (#1073 D6) and is edited as YAML. At 3–4 times
  the size, PD time is the bottleneck.
- **#1072 adds cases from the projects its rules came from** (#1072 spec O5). If one of those projects is also in a
  set used to show the rule works, the rule is graded on its own source.

## Proposed outcome

A case set large and varied enough to tune against, split so that one part is never tuned on.

1. **Size from noise.** The target size is set from the per-case noise in intent/1075-rc3-eval-score-is-not-trusted, so
   that the smallest detectable change on the objective **on the held-out side** is small enough to matter (Q1).
   Held-out is the smaller side (about a third) and it decides whether a change is kept, so it sets the size, not the
   total. Expected range: 40–60 cases, more if the held-out side can't reach the target at that size.
2. **Coverage, not just count.** A written coverage matrix, and cases chosen to fill it:
   - genre and sub-genre, weighted toward the genres expected at launch;
   - what each case stresses (dream vs. reality, flashbacks and time jumps, speech levels, tone that must not
     shift, many characters, dialogue-heavy vs. narration-heavy);
   - episode position: chapter 1 and later chapters;
   - length: short, typical and long episodes;
   - paragraph split: `blank` and `line`;
   - brief: the briefs RC3 is used with in production (purpose, target duration, voiceover).
   Each case records the cells it covers in `case.yaml`.

   "Required" is set per dimension, not per combination: each required value of each dimension (for example
   "later chapter", or "`line` split") needs the agreed number of cases on each side. A combination of two dimensions
   is required only if it is listed by name in the matrix. A full cross product of these dimensions can't be filled
   at 40–60 cases.
3. **Train / held-out split.**
   - About two thirds train, one third held-out, balanced across the coverage matrix.
   - **Split by series, not by episode.** All episodes of a series go to the same side, so a held-out case never
     shares characters, places or style with a train case.
   - **Projects whose corrections fed a #1072 rule go to train.** Held-out cases stay free of the errors any rule was
     written from.
   - The split is recorded in the repo and changed only on purpose, with a reason.
4. **Held-out stays unseen.**
   - The eval report shows held-out results only as set-level scores, never per case or with judge reasons, unless
     asked for explicitly.
   - Tools that propose prompt changes (#1072 drafting, the future optimizer) never load held-out cases.
   - A change counts as an improvement only if it also improves on held-out, within the measured noise.
   - **One budget for held-out uses.** Every run on held-out counts against one budget for the current held-out
     version, whoever runs it: a #1072 trial decision (intent/1077-rc3-accepted-rules-are-never-tried), an optimizer
     promotion (intent/1079-rc3-prompt-changes-are-proposed-by-hand), or an explicit look at per-case results. Each use is
     recorded in the experiment log with its reason. Repeated decisions against the same cases slowly tune to them,
     so when the budget is used up, held-out is refreshed: new cases are added on the held-out side, and the old
     held-out cases move to train (and never move back). The held-out version is recorded with every result.
5. **Cheaper review.**
   - **Two drafts per case** from two models, or two runs of the drafter. Where they agree (same refs, same locked
     lines, matching answers), the item is marked as agreed; the reviewer checks disagreements first. Agreement only
     sets the order of review, it doesn't replace it: two drafts from the same model tend to make the same mistakes,
     so agreed items are still read.
   - **A written review guideline:** what makes a good question, required moment, locked line, ending and wrong
     reading, with worked examples from approved cases.
   - **A review page** that shows the source with names in place of IDs, and each item next to the paragraph it cites,
     so the reviewer doesn't count paragraphs or read IDs.
   - **Trained reviewers, PD spot checks.** A trained labeler approves cases following the guideline; a PD checks a
     sample. Two reviewers approve the same sample independently, so reviewer agreement is known.
6. **Cases are versioned.** Each case has a digest of `case.yaml`, `source.txt` and `glossary.json`, and the baseline
   records the digest it was scored on. The report flags a case whose digest changed since the baseline instead of
   showing a diff, and the baseline for that case is set again.

## Affected users and systems

- Users: PDs (guideline, spot checks, coverage choices); trained reviewers (approve cases); whoever changes RC3
  prompts (sees held-out only as totals); #1072 (exports land on the train side).
- Code: `mithril-backend/scripts/rc3_eval/` (coverage fields, split file, two-draft comparison, review page, case
  digests, held-out reporting). No production code.
- Prompts: possibly a new version of `rc3_eval_case_draft`, if the drafter is changed to help the two-draft check.
  `app/prompts/rc3/` is not touched.
- Data: about 30–45 new cases in `eval/data/rc3/` (or `eval/data/rc3-private/` without consent to commit), the
  coverage matrix, the split file, and a new baseline.
- Studio time: each new case still needs story setup, ID conversion and one RC3 run in a sandbox project (#1073 S10).

## Constraints

- **Consent per case.** Only content the team owns, has licensed, or has a client's agreement for (#1073 S2). User
  content from a public launch is never used without explicit opt-in, and then only in `eval/data/rc3-private/`.
- **Same case format.** New fields are additions; the #1073 loader keeps reading existing cases.
- **Held-out must not leak.** Splitting by series and keeping #1072 source projects on train are the minimum. A case
  moved from held-out to train never moves back.
- **Fixed once set.** Adding cases is fine. Editing an approved case resets its baseline (versioning, above).
- **Review quality doesn't drop.** Cheaper review is accepted only if reviewer agreement on the shared sample stays
  at or above the threshold set in advance (Q4).
- **Cost.** Story setup and ID conversion in the studio are manual per case; RC3 runs use sandbox credits.

## Out of scope

- Changing RC3 prompts or checks.
- The noise study, blind PD comparison and objective (intent/1075-rc3-eval-score-is-not-trusted).
- A faster runner and the optimizer.
- Inputs RC3 doesn't accept today (webtoon pages, video). If RC3 gains them, cases for them come in a later issue.
- Scoring ID conversion quality (#1073 S10 scope limit still holds).
- Production monitoring, though it may later suggest which coverage cells to add.

## Measurement

- **Size:** the set reaches the size chosen in Q1, and the smallest detectable change on the objective on the held-out
  side is at or below the target set with it.
- **Coverage:** every cell of the coverage matrix marked as required has at least the agreed number of cases, on both
  sides of the split.
- **Split:** no series appears on both sides, and no #1072 source project is on the held-out side.
- **Review cost:** median reviewer time per case, measured and compared with the #1073 baseline of 15–20 minutes.
- **Review quality:** reviewer agreement on the shared sample at or above the threshold set in advance; PD spot checks
  find no case that should not have been approved, or the guideline is fixed and the sample redone.
- **Baseline:** one baseline on the full set, reported separately for train and held-out.

## Dependencies

- #1073 finished (case format, loader, drafter, runner, report).
- intent/1075-rc3-eval-score-is-not-trusted: per-case noise (sets the size) and the objective (held-out is judged on it).
  The coverage matrix, guideline and review page can start before it finishes.
- Source text and consent for the new series.
- Reviewer and PD time.

## Open questions

Settled on 2026-12-01 in [spec.md](spec.md) §6: Q2 per-value coverage; Q3 context snapshot in the case; Q4
80% on 6 shared cases; Q5 internal reviewers with PD spot checks; Q6 a sandbox S3 prefix; Q7 phase-1 cases on
train; Q8 weighted points, 10 per version. Q1 waits for #1075's noise table. The original questions follow.

- **Q1:** The target smallest detectable change on the held-out side, which fixes the size. Decided once the noise is
  known.
- **Q2:** The coverage matrix: which genres and stresses are required at launch, and how many cases per cell?
- **Q3:** Where do later-chapter cases come from, and does RC3 need earlier chapters' context (series canon) in the
  case for them to be fair?
- **Q4:** Reviewer agreement threshold, and the size of the shared sample.
- **Q5:** Who are the reviewers (PDs, trained labelers, contractors), and who writes and owns the guideline?
- **Q6:** Should held-out cases live in `eval/data/rc3-private/`, or another place the optimizer can't read, rather
  than relying on tools not loading them? Suggested: stored apart. The optimizer's reflector runs from the same repo,
  so "tools don't load it" holds only as long as nobody makes a mistake.
- **Q7:** Should the 14 phase 1 cases be split too, or all stay on train because they've already been read closely
  while building the eval?
- **Q8:** The size of the held-out budget: how many decisions may use one held-out version before it is refreshed,
  and does a look at per-case results cost more than a set-level decision?

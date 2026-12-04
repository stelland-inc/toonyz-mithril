# Intent: Every RC3 prompt change is proposed by a person, one at a time, so few variants are ever tried

- **Author:** Rafi Ramadhan
- **Issue:** #1079 (follows #1075, #1076, #1077 and #1078)
- **Type:** improvement
- **Status:** draft
- **Date:** 2026-11-30

## Problem

Once the earlier stages are done, the team has a trusted score, a held-out set, a trial path, an experiment log and a
fast runner. Changes to 02 are still proposed by hand:

- **Each trial needs a person to write the change.** A rule from #1072 is turned into wording, the package authors
  write it, and one trial runs. A cycle takes days, mostly waiting for people (measured in
  intent/1077-rc3-accepted-rules-are-never-tried).
- **Few variants are tried.** Each accepted rule is usually tried in one wording. A better wording, or a different
  rule that fixes the same failures, is never tried.
- **The eval already explains its failures.** Judge reasons ("Q2 partial: the script never says 자격"), missed
  moments and locked lines, check and fidelity codes and PD correction categories all say why a script lost points.
  A person reads them for one trial at a time.

What makes 02 suitable for a first automated attempt:

- **02 is the stage PDs correct most** (#1072).
- **The fast runner can cache 01** and run 02 alone (intent/1078-rc3-eval-runs-take-minutes-each).
- **There's a precedent for Mithril-owned additions.** 02's system text is the package's `02_adaptation_script.txt`
  (about 11 KB) plus Mithril's own blocks, appended in Python (`RC3_PURPOSE_RULES`, `CANON_RULE`, in
  `app/prompts/rc3_templates.py`). So there's a way to change 02's behaviour without editing package text.

## Proposed outcome

An offline optimizer that proposes, tests and ranks changes to 02, and hands the best one to people to decide.

1. **What it may change (v1).** A Mithril-owned block appended to 02, like `RC3_PURPOSE_RULES`. It starts from the
   current block plus any rules kept by hand (intent/1077-rc3-accepted-rules-are-never-tried). Package text is not changed
   by the optimizer unless the package authors agree to it (Q1). Both 02 variants (with and without series canon)
   get the same block.
2. **A candidate store.** Candidates live outside the prompt registry. Each has:
   - an ID, its parent or parents, its generation, the full block text and a diff against the seed;
   - the hypothesis it was written to test;
   - its scores.

   The worker never loads them. They reach the runner only as template arguments
   (intent/1078-rc3-eval-runs-take-minutes-each).
3. **Reflective proposals, not random mutation.** Each generation:
   - **Pick parents** from the candidates that are best on at least one train case (a Pareto front across cases),
     not only the best average, so a candidate that fixes one genre isn't lost to one that is slightly better
     everywhere. "Best on a case" uses the mean over that case's repeats and must beat the others by more than the
     case's measured noise; otherwise every candidate that got lucky on one run joins the front.
   - **Reflect.** A model reads a parent's failures on a small batch of train cases (judge reasons, missed questions,
     moments and locked lines, check and fidelity codes) and the experiment log's summary of what has and hasn't
     worked. It proposes one edit to the block, with its hypothesis.
   - **Merge** two parents' edits now and then, when they fixed different cases.
   - **Evaluate in stages.** A candidate first runs on the small batch. Only if it beats its parent there does it run
     on the full train set, with the repeats measured in intent/1075-rc3-eval-score-is-not-trusted. The small batch is a
     cheap filter, not a verdict: at its size most differences are within noise, so some good candidates are dropped
     there. How often is measured, by sending a sample of rejected candidates to the full set anyway.
4. **Guards against gaming.**
   - **Generic text only.** A candidate that names any character, place or work from the cases is thrown away. This
     reuses #1072's name filter (#1072 spec O4). The filter checks names from every case, held-out included. It runs
     as a separate step from the reflector, so the reflector still never sees held-out names.
   - **No contradiction with the package.** The block is appended after 02's package text. A candidate that
     contradicts an instruction there (for example a different length rule or speaker format) is thrown away, or at
     least flagged for the review in the promotion gate, since the model then follows one of the two unpredictably.
   - **No reference to the eval.** A candidate may not mention the judge, the questions or the scoring.
   - **A size limit** on the block, so it can't grow into a list of case-specific fixes.
   - **The reflector sees train only.** It never sees held-out cases, the answer keys' text of held-out cases, or the
     judge's prompts.
5. **Budget and stopping.** Every run has a cap on generations, evaluations and cost. It stops at the cap, or when
   the best candidate hasn't improved by more than the noise for a set number of generations. Every run is
   reproducible: the seed, the case set version, the objective version, the models and every candidate are kept.
6. **Promotion gate.** At the end of a run, the best candidate goes through, in order:
   1. **Held-out:** one full, uncached run on the held-out set through the sandbox reference path. It must improve
      the objective there beyond noise and cross no guardrail.
   2. **Blind PD check:** PDs compare its scripts with the current 02's on held-out cases, as in
      intent/1075-rc3-eval-score-is-not-trusted, and prefer it at the agreed threshold.
   3. **Human review of the text:** the quality owner and the package authors read the block, including whether it
      contradicts the package text. They may edit it, which sends it back to step 1.
   4. **Ship:** through the normal route, with a version bump and relock (and `SHA256SUMS.txt` if package text
      changes), like any prompt change.
   5. **Watch:** PD correction rates after shipping, as in intent/1077-rc3-accepted-rules-are-never-tried.
7. **Every candidate is logged** in the experiment log, with its lineage, so people can see how the winner came
   about and which ideas failed.

## Affected users and systems

- Users: the quality owner (runs the optimizer, reviews winners); the package authors (review, and agree to the search
  space); PDs (blind check, then corrections after shipping).
- Scripts: a new optimizer under `mithril-backend/scripts/` (candidate store, reflection, selection, budget,
  promotion report). It drives the runner from intent/1078-rc3-eval-runs-take-minutes-each.
- Prompts: a new registered, versioned, locked template for the reflector. 02's Mithril-owned block changes only when
  a winner ships, through its own PR. `app/prompts/rc3/` changes only with the package authors (Q1).
- Data: the candidate store and experiment log entries; nothing new in production.
- Production: unchanged until a winner ships through review.

## Constraints

- **Nothing ships automatically.** The optimizer ends with a report and a candidate; people decide.
- **Held-out is used once per optimizer run**, for the promotion decision. That use counts against the same held-out
  budget as manual trials (intent/1076-rc3-eval-case-set-is-too-small), and is logged there. A run doesn't start its
  promotion step if the budget is used up; held-out is refreshed first.
- **Fixed inputs during a run.** The case set version, the objective, the judge and the models don't change while
  an optimizer run is in progress.
- **Package governance holds.** The package authors decide whether the optimizer may touch package text, and they
  review every winner that changes 02's behaviour.
- **Prompt rules hold.** A winner that ships follows `guides/prompt-management.md`: version bump, relock, never relock
  only to pass.
- **Client text stays in its project.** Candidates are generic (the name filter), and the reflector's inputs from one
  client's case never appear in a candidate shown outside the team.
- **Budget is enforced, not advisory.**

## Out of scope

- 01, 07 and other prompts, and changing several prompts together (later stage).
- Changing package text, unless the authors agree (Q1).
- Optimizing on production traffic or live users.
- Fine-tuning any model.
- Changing the judge, the objective or the case set as part of an optimizer run.

## Measurement

- **It runs:** one optimizer run completes within its budget, with every candidate logged.
- **It wins on held-out:** the promoted candidate improves the objective on held-out beyond noise, and crosses no
  guardrail.
- **PDs agree:** the blind PD check prefers it at or above the agreed threshold.
- **It ships and holds:** after shipping, the categories it targeted fall in PD corrections over two months, and no
  other category rises beyond its normal variation.
- **If it doesn't win:** the three measures above apply only to a candidate that reaches them. If the run's best
  candidate fails a promotion step, the run still counts as complete: the step it failed and why are logged, and that
  decides whether the next run changes the search space, the budget or the reflector.
- **It beats doing it by hand:** compared with the manual trials of intent/1077-rc3-accepted-rules-are-never-tried, the
  optimizer finds kept changes at a lower cost in people's time per kept change. If it doesn't after two runs, that
  is recorded and the manual loop stays the main path.

## Dependencies

- intent/1075-rc3-eval-score-is-not-trusted: a validated judge, measured noise and the objective. Without these the
  optimizer climbs the judge's bias.
- intent/1076-rc3-eval-case-set-is-too-small: at least 40 cases with a held-out set.
- intent/1077-rc3-accepted-rules-are-never-tried: the experiment log, at least two manual wins (proof that the eval detects
  real gains), and the package authors' agreement on trials.
- intent/1078-rc3-eval-runs-take-minutes-each: the local runner, templates as arguments, the 01 cache, budgets and parity.

## Open questions

Settled on 2026-12-01 in [spec.md](spec.md) §6: Q1 the learned-rules block only; Q2 a stronger Gemini model on the
eval's key; Q3 a 5-generation pilot first; Q4 by #1076 (a promotion costs 2 points); Q5 each line reviewed as a rule
with its evidence; Q6 no second judge, the blind PD check is the guard. The original questions follow.

- **Q1:** The search space: only the Mithril-owned block, or 02's package text too? Needs the package authors.
- **Q2:** Which model reflects? The same Gemini model as the writer, a stronger one, or another provider if one is
  configured on sandbox (#1073 D5)?
- **Q3:** Run size: candidates per generation, batch size, generations, and the budget per run.
- **Q4:** Should optimizer promotions cost more of the held-out budget than a manual trial, since the optimizer has
  tried far more variants before reaching held-out? (The budget's size is intent/1076-rc3-eval-case-set-is-too-small Q8.)
- **Q5:** Is a winner's block reviewed for wording quality only, or also for whether it reads as a sensible general
  rule (the #1072 standard)?
- **Q6:** Should a second judge (another model or prompt) score the winner before promotion, to check it hasn't
  tuned to one judge's habits?

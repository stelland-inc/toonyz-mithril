# Intent: The RC3 eval's score is not yet shown to match PD judgment or to rise above noise, so nothing can be decided or optimized on it

- **Author:** Rafi Ramadhan
- **Issue:** #1075 (follows #1073, needed by #1072 decisions and the prompt optimizer)
- **Type:** improvement
- **Status:** draft
- **Date:** 2026-11-30

## Problem

#1073 phase 1 produces scores (K1–K7) per case and a baseline, but it leaves open whether those scores can be trusted:

- **Noise is unknown.** Phase 1 runs each case once (#1073 S6) and treats any change under 10% as noise. That 10% is
  a placeholder, not a measurement. Some metrics may swing more than that on unchanged RC3, so a real regression
  can't be told apart from a bad run, and small real gains are discarded.
- **Two sources of noise are mixed.** A score moves when RC3 writes a different script, and also when the judge
  answers or grades the same script differently. Phase 1 can't tell which one moved it.
- **Agreement with PDs is untested.** The judge is Gemini, like the writer (#1073 S4), and its bias toward Gemini's
  own style was accepted for phase 1. The blind PD comparison in #1073's Measurement ("Agrees with PDs") was postponed
  (#1073 P1). Until it runs, a higher score is only known to mean "the judge liked it more".
- **There is no single objective.** The report shows seven scores side by side. A change that raises locked lines and
  lowers question accuracy has no agreed verdict, so every decision is argued case by case.

This matters now for #1072: a rule from PD corrections is kept or dropped by its eval result, and those decisions are
only as good as the score. It matters most for the end goal, an automated prompt optimizer, which climbs whatever the
score rewards, including its noise and the judge's bias.

## Proposed outcome

A measured, written answer to "how far can this score be trusted", and a report that uses it.

1. **Noise study.** On unchanged RC3, run each approved case R times (R ≥ 5).
   - Per metric: the spread per case and across the set.
   - **Generator vs. judge noise.** Re-judge a sample of the same scripts several times. The spread of those re-judges
     is judge noise; what's left of the total is generator noise.
   - **Smallest detectable change** per metric for a given number of repeats, and the default repeats the eval should
     use from then on.
2. **Blind PD comparison.**
   - Pairs of scripts for the same case, taken from the noise study runs and picked to cover small and large score
     gaps.
   - Some pairs set a noise-study script against one from a different 02 version (the previous template version, or a
     deliberately weakened variant). Pairs from unchanged RC3 only show whether the score ranks single scripts like a
     PD does; these show whether it catches a change across a whole prompt version, which is what #1072 and the
     optimizer depend on. Their share is fixed in advance with the other thresholds.
   - A PD picks the better script of each pair, or "no real difference", and tags the reason (a lost event, a wrong
     speaker, a wrong tone, too long…). The PD never sees scores, and the order within each pair is random.
   - A spot check of the question grading: for a sample of questions, the PD says whether the script lets a viewer
     answer it, and that is compared with the judge's grade.
   - Agreement is reported overall, per metric and per genre.
3. **An objective.** Agreed with PDs, written down, and versioned:
   - how the metrics combine into one verdict (for example a weighted score, or "questions and ending must not drop;
     then locked lines and moments count"), and
   - guardrails: no metric may drop by more than its measured noise.
   - The objective is checked against the PD pairs: it must agree with PDs at least as often as the best single
     metric does.
   - **Not fitted to the pairs it is tested on.** The objective's form and weights are fixed before PD verdicts are
     collected. If the form needs fitting to PD verdicts after all, the pairs are split at random before any verdict is
     seen into a fitting part and a test part, and agreement is reported on the test part only. The 30-pair minimum
     (Constraints) then applies to the test part.
4. **Report uses the measurements.** The 10% rule is replaced by each metric's measured noise. A change is shown as
   "better", "worse" or "within noise", and the objective's verdict is shown first.
5. **If the judge fails the comparison**, the judge is fixed before anything else: the answer and grade templates are
   revised (version bumped and relocked), or the questions are rewritten, and the comparison is repeated on new pairs.

## Affected users and systems

- Users: PDs (blind comparison, objective); whoever changes RC3 prompts or checks (reads the report); #1072 (keeps or
  drops rules by the objective).
- Code: `mithril-backend/scripts/rc3_eval/` (noise study mode, re-judging, pair export and import, objective, report).
  No production code.
- Prompts: possibly new versions of `rc3_eval_answer` and `rc3_eval_grade`, if the judge has to be fixed.
  `app/prompts/rc3/` is not touched.
- Data: the noise study results and PD verdicts, committed as scores and choices only (no script text), next to
  `eval/data/rc3/baseline.json`.
- A way for PDs to compare pairs without YAML or git: a generated page or sheet showing two scripts side by side, with
  the source.

## Constraints

- **Blind.** The PD sees neither scores nor which script is older, newer, or from which prompt.
- **Thresholds fixed before measuring.** The agreement threshold, the number of pairs, the cap per case and the
  objective's form and weights are written down before PD verdicts are collected, so the result can't be fitted
  afterwards.
- **Enough pairs to rule out chance.** With 30 pairs where the PD picked a side, at least 20 agreements (67%) is
  needed before "agrees with PDs" is distinguishable from a coin flip (one-sided, 5% level). Fewer pairs need a higher
  rate.
  - "No real difference" verdicts don't count toward the 30. Pairs with small score gaps will often get one, so more
    pairs are prepared than 30 (about 40), and more are added if needed.
  - Pairs from the same case aren't independent. No case gives more than a set number of the counted pairs (for
    example 5), and agreement is also reported per case, so one case can't carry the result.
- **Same RC3 as production.** Runs go through the sandbox backend as in #1073; nothing about RC3 changes during the
  study, or the noise measured is not noise.
- **PD time is limited.** Roughly 5 minutes per pair, so about 40 pairs is about 3.5 hours, split across PDs where
  possible.
- **Cost.** R repeats of every case, plus re-judges. Sandbox credits only.

## Out of scope

- Growing the case set and the train/held-out split (next stage).
- Changing any RC3 prompt or check.
- A faster runner or moving handler logic into `app/core/`.
- The prompt optimizer itself.
- Production monitoring.
- A judge on a non-Gemini model. It is optional and only possible if another provider is configured on sandbox.

## Measurement

- **Noise known:** a committed table of spread and smallest detectable change per metric, with the default repeats
  chosen from it.
- **Judge and generator noise separated:** for each metric, the share of its spread that comes from the judge.
- **Agrees with PDs:** on at least 30 pairs where the PD picked a side, across at least 8 cases and within the cap per
  case, the objective's preferred script matches the PD's choice at or above the threshold set in advance (Q2; never
  below 20 of 30, see Constraints). "No real difference" verdicts are reported separately. If the objective was
  fitted to PD verdicts, this is measured on the test part only.
- **Question grading checked:** the judge's grades match the PD's on the sampled questions at or above the threshold
  set in advance.
- **Used:** the next #1072 rule is kept or dropped by the objective's verdict, with noise-aware comparisons, in its
  PR.

## Dependencies

- #1073 finished: at least 10 approved cases and a first baseline. As of 2026-12-01, `eval/data/rc3/` holds one case
  (`narin_ep01`); the rest of the first set (#1073 S9) is still to be exported and approved.
- `--repeats` in the #1073 runner.
- PD time agreed for the blind comparison and the objective.

## Open questions

All settled on 2026-12-01 in [spec.md](spec.md) §6: Q1 5 repeats; Q2 75% (23 of 30); Q3 ties left out
and reported by band; Q4 one PD judges every pair; Q5 guardrails then a weighted score; Q6 the quality owner. The
original questions follow.

- **Q1:** How many repeats per case in the noise study (5, or more for the noisiest metrics)?
- **Q2:** The agreement threshold: 20 of 30 (67%) only rules out chance. Should the bar be higher (for example 75%)
  before an optimizer relies on the score?
- **Q3:** How are "no real difference" verdicts counted: left out, or counted against the score when it shows a large
  gap?
- **Q4:** Which PDs take part, and should two PDs judge the same pairs, to measure how often PDs agree with each
  other? That rate is the realistic ceiling for the judge. Suggested: yes, on at least a shared sample, so the Q2
  threshold can be read against that ceiling.
- **Q5:** Form of the objective: weighted sum, or ordered guardrails then a score? Decided with PDs, before their
  verdicts on the pairs are collected.
- **Q6:** Who owns the objective's later changes, and how is a change versioned, so old and new results aren't mixed?

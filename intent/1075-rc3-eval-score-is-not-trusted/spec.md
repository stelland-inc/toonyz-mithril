# Spec: RC3 eval score is not trusted

- **Issue:** #1075
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** draft
- **Date:** 2026-12-01

No production code changes. Everything here is in `mithril-backend/scripts/rc3_eval/` and committed data under
`eval/data/rc3/`. The coding is about 5 days, spread over three weeks of the timeline (S16).

---

## 1. Summary

Four parts, each usable as soon as it lands:

1. **Noise.** The existing runner runs every case 5 times on unchanged RC3. A new `noise.py` turns those runs into a
   committed table: how much each metric moves by chance, and the smallest change the eval can detect.
2. **Judge noise.** A new `rejudge.py` re-scores the same scripts several times without new RC3 runs. The spread of
   those re-scores is judge noise; the rest is the writer's.
3. **PD agreement.** Pairs of scripts go to PDs on a generated page, with no scores shown. PDs pick the better one.
   A spot check also compares the judge's question grades with a PD's. All thresholds are written down and committed
   before any verdict comes in.
4. **One verdict.** A versioned objective combines the metrics. The report shows "better", "worse" or "within noise"
   from the measured noise, with the objective's verdict first, instead of the 10% rule.

## 2. Facts (from code, `sandbox` at `ff638b4b1`)

1. **Repeats already exist.** `run.py --repeats N` primes each case once, then submits N scored jobs
   (`run.py:120-138`). Each record keeps `project_id`, `run_id`, `script_digest` and the run's `inputs` (script model,
   prompt versions). Output goes to `mithril-backend/.rc3_eval/runs/<timestamp>/`, which git ignores.
2. **Scripts can be read back.** Run docs stay in sandbox, and `SandboxClient.get_run(project_id, run_id)`
   (`sandbox_client.py:147`) reads one again. A script can be re-judged later without a new RC3 run.
3. **What the judge does.** `score_questions` (`score.py`) makes one answer call (every question, plus a yes/no claim
   for each `must_not` item) and one grade call per answered question. Both run at temperature 0. An answer of
   "not in the script" is graded `wrong` without a call.
4. **Only two metrics use a model.** K1 (questions) and K2 (must-not) come from the judge. K3–K7 (moments, locked
   lines, ending, length, error codes) are computed from the run doc, so the same script always gets the same K3–K7.
   Judge noise can only be in K1 and K2.
5. **Report today.** `report.METRICS` has 7 columns: four 0–1 scores (questions, moments, locked lines, ending), one
   ratio (length, best at 1) and two counts (must-not violations, error codes; lower is better). `summarise` gives
   mean, min and max per case. A change is marked when it is over 10% (`THRESHOLD`, `_marked`).
6. **Baseline.** `eval/data/rc3/baseline.json` holds means per case, per genre and overall, with the run's inputs and
   the number of scored runs per case. No text.
7. **Inputs recorded.** Each results file records the runner's SHA, a `/config` snapshot, script models, prompt
   versions, the judge model and the eval prompt versions. `report.inputs_changed` lists which ones differ between
   two runs. The backend's own SHA is unknown.
8. **No way to run another 02 version today.** The submit request takes `text`, `brief` and `llm_provider` only
   (`app/models/job.py:1847`). Sandbox serves one active 02 template (`rc3_templates.py`: v8, canon variant v4), and
   earlier versions aren't kept in code. A script from a different 02 version needs a deploy, or the sandbox-only
   switch of intent/1077-rc3-accepted-rules-are-never-tried (D1).
9. **02's Mithril-owned part.** 02's system text is the package's `02_adaptation_script.txt` plus `RC3_PURPOSE_RULES`,
   appended in Python (`rc3_templates.py:72`).
10. **Correction categories exist.** `app/core/rc3_corrections.CATEGORIES` (#1072 S2) lists PD correction reasons
    (`event_missing`, `speaker_wrong`, `tone_shifted`, `too_long`…).
11. **Cases today.** `eval/data/rc3/` holds one case, `narin_ep01`, still `draft: true`. The rest of #1073 S9 is being
    exported and approved.

## 3. Decisions

From the intent: blind PD comparison, thresholds fixed before verdicts, at least 30 decisive pairs across at least 8
cases with a cap per case, objective not fitted to its own test pairs, judge fixed first if it fails.

New here:

- **S1: Where it lives.** New modules in `scripts/rc3_eval/`: `stats.py` (pure functions, unit-tested), `noise.py`,
  `rejudge.py`, `pairs.py`, `objective.py`. Committed results go in `eval/data/rc3/study/`, and objective versions in
  `eval/data/rc3/objective/`. Anything holding script or source text (pages, PD notes) stays under the git-ignored
  `mithril-backend/.rc3_eval/`.
- **S2: The protocol is committed before any verdict.** `eval/data/rc3/study/protocol.yaml` (T1) holds every
  threshold and the objective version. It's agreed in one PD session and committed on its own.
  - The verdict importer records the protocol's digest with each verdict, and refuses a verdict when the protocol has
    uncommitted changes, or when its digest differs from the one the first verdict was imported under.
  - Changing the protocol after verdicts exist means a new protocol version, and new pairs.
- **S3: Noise is measured on the runner that exists (settles Q1).** No new runner. The study is `run.py --repeats 5`,
  and `noise.py` reads one or more results files. Each case can be run when it is approved, so the table grows with
  the case set instead of waiting for one big run. 5 repeats per case; a case can be topped up later with another run.
- **S4: A frozen study.** `noise.py` uses only runs whose inputs match (Fact 7: script models, prompt versions,
  config, judge model, eval prompt versions). Runs with other inputs are listed and left out, naming what differs. The
  first accepted run's inputs define the study.
- **S5: Judge noise is K1 and K2 only (Fact 4).** `rejudge.py` re-scores every scored study run 3 more times, giving 4
  judgings of each script. K3–K7 are recorded as zero judge noise, by construction. Re-judging needs no RC3 runs, only
  answer and grade calls.
- **S6: How noise is computed.** For each metric (length as `|ratio − 1|`):
  - **Per case:** the sample variance across that case's repeats, using the first judging of each run.
  - **Pooled:** the per-case variances averaged with each case weighted by its degrees of freedom (scored repeats
    − 1), `σ²`. With the same number of repeats on every case this is the plain mean; when a run fails, a case with
    fewer repeats counts for less. A case with under 2 scored repeats has no variance and is left out. Per-case
    variances from 5 repeats are too rough to use alone, so comparisons use the pooled value.
  - **Comparing two runs over the same `n` cases**, with `r_a` and `r_b` repeats per case:
    `SE = sqrt(σ² × (1/r_a + 1/r_b) / n)`. A change is **within noise** when `|Δ| ≤ 1.96 × SE`. For one case, `n` is 1.
  - **Smallest detectable change** (5% level, 80% power): `2.8 × SE`, tabled for `r` = 1, 3, 5 and 10 on both sides.
  - **Judge share:** the mean variance across a script's 4 judgings, over the pooled variance, capped at 1.
  - Counts (must-not, error codes) are treated as numbers. That's rough for small integers, and the table says so.
- **S7: Default repeats.** The default `--repeats` becomes the smallest `r` whose detectable change on the objective
  is at or below the target in the protocol. `run.py`'s default changes only after the table is committed.
- **S8: Pairs come from the study (settles part of Q3).** For each case, pairs of study scripts are drawn by their
  gap on the protocol's objective, measured in per-case noise SDs:
  - **small:** under 1 SD; **medium:** 1–2 SD; **large:** over 2 SD. About a third each.
  - At least 8 cases, no case over the cap, about 40 pairs in all (protocol). The draw is seeded, and the seed is in
    `pairs.json`.
  - Left and right are randomised per pair. Which side is which is kept in `pairs.json`, never in the page.
- **S9: Cross-version pairs.** The intent asks for some pairs from a different 02 version. Today there's no way to
  run one for eval projects only (Fact 8).
  - The variant is **02 without `RC3_PURPOSE_RULES`** (Fact 9): a real, weaker version that doesn't touch package
    text. It runs through the sandbox-only switch of intent/1077-rc3-accepted-rules-are-never-tried, due in the same
    timeline before the PD sessions (S16).
  - Their share (protocol, suggested a quarter) is fixed in advance like every other threshold.
  - If the switch isn't on sandbox for batch 2, cross-version pairs move to a later batch, and "agrees with PDs" is
    reported as "single-version pairs only" until then. The optimizer doesn't rely on the score before that batch.
  - Rejected alternative: a run without the fidelity contract. It differs only in a per-project input, so it tests
    whether the contract applies, not how the score treats a different prompt.
- **S10: A static page per batch, no studio code.** `pairs.py page` writes one self-contained HTML file per batch
  (B2). The PD opens it in a browser, picks for each pair, and downloads a verdicts file that comes back to the
  engineer. No login, server, git or YAML. The page holds client text, so it's shared only inside the team.
  - **Delivery (Q7, 2026-12-01):** pages and verdicts files move through a shared Drive folder that only the team
    can open. Not by message or email, so client text stays in one place the team controls.
- **S11: "No real difference" (settles Q3).** It's left out of the agreement count. It's reported separately by gap
  band: many of them among large-gap pairs means the score exaggerates differences PDs don't see.
- **S12: One PD judges every pair (Q4, 2026-12-01).** One PD, named in the protocol, judges all pairs and the
  grading sample: about 40 pairs at 5 minutes and 30 questions at about 1 minute, so about 4 hours over two sessions.
  - **Cost of this choice:** there is no PD–PD agreement rate, so the realistic ceiling isn't known, and the result
    reflects one PD's taste. Agreement is still reported by reason tag, so a taste that differs only on, say, tone is
    visible.
  - A second PD can be added later, judging some of the same pairs, as a new protocol version. Verdicts already in
    stay valid.
- **S13: Question grading spot check.** About 30 questions (protocol), sampled from study runs across cases and
  grades. The PD sees what the answerer saw (beats only), the question and the key answer, and grades it correct,
  partial or wrong. Agreement with the judge is reported as exact match, and as match on "correct vs. not".
- **S14: The objective is a file, versioned.** `eval/data/rc3/objective/v<N>.yaml` (O1). Results record the
  objective version, and the report refuses to compare objective values across versions.
  - **Form (Q5, 2026-12-01): guardrails, then a weighted score.** A change must not make questions or the ending
    worse beyond noise. Among changes that pass, the weighted score decides.
  - **Weights** are agreed in the protocol session, before any verdict. Proposal to start from: questions 0.4,
    moments 0.2, locked lines 0.2, ending 0.2, with must-not violations and length outside its band as penalties.
  - **Owner (Q6, 2026-12-01):** the quality owner (the admin who signs off #1072 rules) decides and signs off every
    new version. A new version is a new file and never edits an old one.
- **S15: Report falls back safely.** With no committed noise table, or one measured on other inputs, the report keeps
  the 10% rule and says why. With one on other inputs, it names which inputs differ.
- **S16: Order of work** (the timeline's weeks):
  - **Week 1:** `stats.py`, `noise.py`, `rejudge.py`, and the noise section of the report (M1–M4, J1–J4, E1).
  - **Weeks 4–5:** protocol file, objective, pair selection, comparison page, verdict import, grading spot check
    (T1–T2, O1–O3, M5, B1–B4, G1–G2). The objective comes before the pair draw, because pairs are drawn by their gap
    on it (S8).
  - **Week 6:** agreement report and the objective's verdict in the report (A1–A3, E2–E3).

## 4. Requirements

### 4.1 Noise (week 1)

- **M1.** `stats.py` holds the formulas of S6 as pure functions: per-case variance, pooled variance, `SE`,
  within-noise test, smallest detectable change, judge share. No I/O and no `app` imports.
- **M2.** `python -m scripts.rc3_eval.noise <results.json>… [--write]` reads results files, keeps runs per S4, and
  prints per metric: pooled SD, per-case SD (min, median, max), judge share (when re-judges exist), and the smallest
  detectable change for `r` = 1, 3, 5, 10.
- **M3.** It refuses to write when fewer than 5 approved cases have at least 5 scored repeats each. Draft cases are
  never used.
- **M4.** `--write` writes `eval/data/rc3/study/noise.json`: the table, the study inputs (S4), the cases and repeats
  used, and the results files read. Scores and counts only, no text.
- **M5.** It recommends the default repeats per S7, when the protocol and objective exist.

### 4.2 Judge noise (week 1)

- **J1.** `python -m scripts.rc3_eval.rejudge <run dir> [--times 3]` reads each scored run in the run dir's
  `results.json` back with `get_run`. It refuses the whole run dir when the judge prompts' versions
  (`rc3_eval_answer`, `rc3_eval_grade`) differ from the `eval_prompt_versions` the run recorded, naming each: other
  judge prompts would measure the prompt change, not the judge's noise (S4).
- **J2.** It skips a run whose `views.scriptDigest` no longer matches the recorded `script_digest`, or whose case
  files changed since the run (J4), and lists it. A case that is missing or no longer loads skips only its own runs,
  with the reason.
- **J3.** It calls `score_questions` `--times` times per run, with the recorded judge model, and writes the extra
  judgings next to the original in a `rejudge.json` beside the results file. `noise.py` reads it for the judge share.

- **J4.** `run.py` records a `case_digest` per run: a SHA-256 over the case's `case.yaml`, `source.txt` and
  `glossary.json`. Without it, a re-judge after the PD edits the answer key would measure the edit, not the judge.

### 4.3 Protocol (weeks 4–5)

- **T1.** `protocol.yaml`, as a Pydantic model:

  ```yaml
  version: 1
  agreed_on: 2026-12-14
  agreed_with: [pd1]                 # label only; the name is kept outside the repo (S12)
  objective: v1                      # eval/data/rc3/objective/v1.yaml (S14)
  objective_fitted: false            # true only with a fit/test split (T2)
  pairs:
    total: 40
    min_decisive: 30                 # "no real difference" doesn't count (S11)
    min_cases: 8
    cap_per_case: 5
    bands: { small: 0.34, medium: 0.33, large: 0.33 }
    cross_version_share: 0.25        # S9
    seed: 20261214
  thresholds:
    agreement: 0.75                  # Q2: 23 of 30
    grading_exact: 0.70
    detectable_change_target: 0.05   # on the objective, for S7
  grading_sample: 30
  ```

- **T2.** With `objective_fitted: true`, the protocol also holds the fit/test split's seed and share. The split is
  drawn before any verdict, and agreement is computed on the test part only, which must reach `min_decisive` on its
  own.
  - The split is drawn per batch, so a pair's side is fixed when its batch is drawn and a later batch never moves it.
  - The cap per case applies to the test part, after the fitting pairs are taken out.

### 4.4 Pairs and the comparison page (weeks 4–5)

- **B1.** `pairs.py draw` picks pairs per S8 and S9 from the study's runs and writes `study/pairs.json`: pair ID,
  case, the two run IDs, band, kind (`single` or `cross_version`), which side is left, and whether it's shared (S12).
  Run IDs only, no text.
- **B2.** `pairs.py page --batch <n>` writes `.rc3_eval/pairs/batch-<n>.html`. Per pair:
  - the source, as paragraphs, with names in place of entity IDs (from the case glossary);
  - scripts A and B as scenes and beats, with speaker names, read back with `get_run`;
  - choice buttons A, B, "no real difference", reason tags from `CATEGORIES` (Fact 10), and an optional note.

  No scores, run IDs, versions or dates appear anywhere in the page. The source rendering is shared with the case
  review page of intent/1076-rc3-eval-case-set-is-too-small.
- **B3.** The page keeps choices in the browser while the PD works, and has a "Download verdicts" button that saves
  `verdicts-batch-<n>.json` with the page's token (the PD label comes in at import). Closing the page doesn't lose work.
- **B4.** `pairs.py import <file> --pd <label>` validates pair IDs, records choice, tags, PD label and protocol digest
  in `study/verdicts.json` (S2). Notes go to `.rc3_eval/notes/` only, because they may quote text.

### 4.5 Question grading spot check (weeks 4–5)

- **G1.** `pairs.py grading` samples questions per S13 and writes a page like B2: beats only, the question, the key
  answer, and correct, partial or wrong. The judge's grade is not shown.
- **G2.** Its import writes `study/grading.json` (question ID, run ID, PD grade, judge grade).

### 4.6 Objective (weeks 4–5) and agreement (week 6)

- **O1.** `objective/v1.yaml` holds the form (`weighted` or `guardrails_then_weighted`), the weight per metric, the
  metrics with guardrails, and each metric's direction (higher, lower, or closer to 1 for length).
- **O2.** `objective.py` computes the objective per run, and a verdict between two sets of runs: better, worse or
  within noise per S6, plus each guardrail crossed. A guardrail is crossed when its metric is worse beyond noise.
- **O3.** A metric that's `None` for a case (nothing to check) is left out of that case's objective, and the weights
  of the rest are rescaled.
- **A1.** `pairs.py agreement` computes, on decisive pairs within the cap (first by pair order):
  - agreement of the objective and of each single metric, with the one-sided binomial p-value;
  - by kind (single, cross-version), by band, by genre and by case;
  - "no real difference" counts by band (S11);
  - agreement by reason tag (S12);
  - grading agreement (S13).
- **A2.** It writes `study/agreement.json` and `study/agreement.md`, with pass or fail against each protocol threshold.
  Ties in the objective are left out and counted.
- **A3.** The objective passes when its agreement meets the protocol threshold, and is at least the best single
  metric's.
  - The threshold reads the objective's agreement with ties left out (A2).
  - The comparison with the single metrics counts every decisive pair for every scorer, a tie or a missing value
    as half (a scorer that can't choose is a coin flip). Settled 2026-12-04, before any verdict: with ties left out,
    a metric that ties on most pairs (must-not and error counts, 0 against 0) could reach 100% on two pairs and block
    the objective.

### 4.7 Report (weeks 1 and 6)

- **E1.** With a committed `noise.json` on the same inputs (S15), the report's diff against the baseline shows
  "better", "worse" or "within noise" per metric, from S6, using the baseline's and this run's repeats. The 10% rule
  and `NOISE_NOTE` are used only in the fallback.
- **E2.** With an objective, the report starts with the objective's verdict and any guardrail crossed, then the
  per-metric table. Results and the baseline record the objective version.
- **E3.** The report header states whether the objective has passed PD agreement, from `agreement.json`: passed, not
  yet measured, or failed. A failed or unmeasured objective is labelled "not yet trusted".

### 4.8 If the judge fails

- **F1.** If the objective fails A3, or grading fails its threshold, nothing in the report says "trusted". The answer
  or grade template is revised with a version bump and relock (or the questions are rewritten), the study is
  re-judged (J1), and the comparison is repeated on newly drawn pairs. Old verdicts stay in the file, marked with
  their protocol version, and are never reused.

## 5. Risks and proof

| Risk | Proof |
|---|---|
| Thresholds or the objective tuned after seeing verdicts | S2: the protocol is committed first; the importer refuses verdicts under a changed protocol |
| Noise measured across a change in RC3 | S4: runs with other inputs are left out and named |
| Per-case noise from 5 repeats is too rough | S6: comparisons use the pooled variance; per-case spread is shown, not relied on |
| A re-judge scores a different script | J2: the script digest must match |
| PDs see which script is newer or better scored | B2: no scores, IDs, versions or dates in the page; sides are randomised |
| One case carries the agreement result | Cap per case, at least 8 cases, agreement per case (A1) |
| The score is tuned to one PD's taste | S12: agreement by reason tag; a second PD can be added as a new protocol version |
| Ties inflate or hide disagreement | S11: left out of the count, reported by band |
| The score only ranks scripts within one version | S9: cross-version pairs, reported apart; the result is labelled until they're in |
| Client text ends up in git | Pages and notes stay in `.rc3_eval/`; committed files hold IDs, scores and choices only |
| A judge failure is read as a trusted score | E3 labels the report; F1 blocks "trusted" until a new comparison passes |
| Statistics wrong in a way nobody notices | M1: pure functions with unit tests |

Tests: `tests/test_rc3_eval_stats.py` covers `stats.py` and `objective.py` (variance, `SE`, within-noise, detectable
change, judge share, guardrails, rescaled weights) and pair drawing (bands, cap, seed). The CI guards
(`test_prompt_lockfile.py`, `test_prompt_version_guard.py`) run if F1 changes a template. The rest is checked by hand
on the first study run.

## 6. Open questions

None. Settled on 2026-12-01:

- **Q1:** 5 repeats per case (S3).
- **Q2:** The objective must agree with the PD on at least 75% of decisive pairs, 23 of 30 (T1).
- **Q3:** "No real difference" is left out of the count and reported by band (S11).
- **Q4:** One PD judges every pair (S12).
- **Q5:** Guardrails, then a weighted score (S14).
- **Q6:** The quality owner owns new objective versions (S14).
- **Q7:** Pages go through a shared Drive folder (S10).

Set in the protocol session, not open questions: which PD, the weights, and the session date.

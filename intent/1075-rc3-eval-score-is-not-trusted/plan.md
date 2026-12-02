# Plan: RC3 eval score is not trusted

Source: intent/1075-rc3-eval-score-is-not-trusted/intent.md, spec.md
Issue: #1075
Status: draft
Date: 2026-12-01

## Context

The #1073 eval scores RC3 scripts, but nobody knows how much those scores move by chance, how much of that is the
judge, or whether a higher score means a script a PD prefers. This plan adds, in `mithril-backend/scripts/rc3_eval/`:

1. A noise table from repeated runs of unchanged RC3, split into judge and writer noise (spec S3–S7).
2. A committed protocol, then blind script pairs and a question-grading sample for one PD, on static pages that go
   through a shared Drive folder (S2, S8–S13).
3. A versioned objective (guardrails, then a weighted score) and its agreement with the PD (S14, A1–A3).
4. A report that says "better", "worse" or "within noise", with the objective's verdict first (E1–E3).

No production code changes. Coding is about 5 days, in weeks 1, 4–5 and 6 of the timeline. The data work (study runs,
the protocol session, PD batches) runs alongside and sets the end date.

Starts after #1073 day 4: the runner and report committed, and approved cases arriving.

## Files that change

| File | Change | Req |
|------|--------|-----|
| `mithril-backend/scripts/rc3_eval/stats.py` (new) | Variance, pooled variance, `SE`, within-noise, detectable change, judge share; pure | M1, S6 |
| `mithril-backend/scripts/rc3_eval/run.py` | Record `case_digest` per run; later, the default repeats | J4, S7 |
| `mithril-backend/scripts/rc3_eval/case.py` | `case_digest(case_dir)` | J4 |
| `mithril-backend/scripts/rc3_eval/rejudge.py` (new) | Re-score K1/K2 of scored runs `--times` times | J1–J3, S5 |
| `mithril-backend/scripts/rc3_eval/noise.py` (new) | Read results and re-judges, keep matching inputs, print and write the table | M2–M5, S3, S4 |
| `mithril-backend/scripts/rc3_eval/report.py` | Noise-based diff with fallback; objective verdict first; trust label | E1–E3, S15 |
| `mithril-backend/scripts/rc3_eval/study.py` (new) | `Protocol` and `Objective` Pydantic models, loaders, protocol digest and committed check | T1, T2, O1, S2 |
| `mithril-backend/scripts/rc3_eval/objective.py` (new) | Objective per run, verdict between two sets, guardrails; pure | O1–O3 |
| `mithril-backend/scripts/rc3_eval/render.py` | Add `script_html`; the module comes from the case-set plan | B2, G1 |
| `mithril-backend/scripts/rc3_eval/pairs.py` (new) | `draw`, `page`, `import`, `grading`, `grading-import`, `agreement` | B1–B4, G1–G2, A1–A3 |
| `mithril-backend/tests/test_rc3_eval_stats.py` (new) | `stats.py`, `objective.py`, pair drawing, report verdicts | — |
| `eval/data/rc3/study/protocol.yaml` (new) | Agreed in the protocol session, committed before any verdict | T1, S2 |
| `eval/data/rc3/objective/v1.yaml` (new) | Form and weights from the protocol session | O1, S14 |
| `eval/data/rc3/study/noise.json`, `pairs.json`, `verdicts.json`, `grading.json`, `agreement.json`, `agreement.md` (new) | IDs, scores and choices only | M4, B1, B4, G2, A2 |
| `eval/README.md` | Short section: the noise study, the PD comparison and how to read the report's verdicts | — |

Nothing new is git-ignored: pages, PD notes and re-judge files go under `mithril-backend/.rc3_eval/`, which already is.

## Order of work

Each step leaves the tree green. After every step, run `.venv/bin/ruff check app scripts tests` and
`.venv/bin/python -m pytest tests/test_rc3_eval_stats.py -q`. Unlike #1073 phase 1, the pure functions get unit tests
(spec §5), because a wrong formula would show nowhere else. Scripts that call sandbox are checked by a manual run.

### Week 1 (Dec 7–11): noise

1. **Statistics** (M1, S6). `stats.py`:
   - `case_variance(values)` (sample variance, `ddof=1`; `None` under 2 values), `pooled_variance(per_case)`.
   - `standard_error(var, r_a, r_b, n)` = `sqrt(var × (1/r_a + 1/r_b) / n)`.
   - `within_noise(delta, se)` = `abs(delta) <= 1.96 × se`; `detectable_change(se)` = `2.8 × se`.
   - `judge_share(judge_var, total_var)`, capped at 1, `None` when `total_var` is 0.
   - `metric_value(key, value)`: length as `abs(ratio - 1)`, everything else as is; and `DIRECTION` per metric
     (higher, lower).

   Done when: tests pass on hand-computed examples, including one case with a single repeat (variance `None`, left out
   of the pool) and a metric with zero spread.

2. **Case digest** (J4). `case.case_digest(dir)`: SHA-256 over `case.yaml`, `source.txt` and `glossary.json`, in
   that order, each prefixed by its name. `run.py` stores it in every run record.

   Done when: two runs of `narin_ep01` with no edits record the same digest, and a whitespace edit to `case.yaml`
   changes it.

3. **Re-judge** (J1–J3, S5). `python -m scripts.rc3_eval.rejudge <run dir> [--times 3]`:
   - For each scored run in `results.json`: `get_run(project_id, run_id)`, then check `views.scriptDigest` and the
     current `case_digest` against the record. Mismatches are listed and skipped, and so is a case that is missing
     or no longer loads. Judge prompt versions that differ from the run's `eval_prompt_versions` refuse the run dir.
   - Calls `score.score_questions(case, run, judge_model)` `--times` times, with the recorded judge model, at most 3
     at a time.
   - Writes `rejudge.json` in the same run dir: per run, the K1 score and must-not count of each judging, and the
     judge prompt versions.

   Done when: on `narin_ep01` with 2 repeats, `rejudge.json` holds 3 judgings per run, and editing the case first
   makes both runs skipped with "case changed".

4. **Noise table** (M2–M4, S3, S4). `python -m scripts.rc3_eval.noise <run dir>… [--include-drafts] [--write]`:
   - Reads each `results.json` and, when present, its `rejudge.json`.
   - The first run dir's inputs (`script_models`, `prompt_versions`, `config`, `judge_model`, `eval_prompt_versions`)
     define the study. Runs with other inputs are left out, naming what differs (`report.inputs_changed`).
   - Per metric: pooled SD, per-case SD (min, median, max), judge share (K1/K2 from re-judges, 0 for K3–K7), and the
     detectable change for `r` = 1, 3, 5, 10 on both sides, at the number of cases used.
   - `--include-drafts` prints only. `--write` refuses drafts, and refuses fewer than 5 approved cases with 5 scored
     repeats each (M3). It writes `eval/data/rc3/study/noise.json`.

   Done when: `--include-drafts` prints a table for `narin_ep01`'s repeats; `--write` on the same refuses, naming the
   rule; a run dir from another prompt version is left out by name.

5. **Report uses the noise** (E1, S15). `report.py`:
   - Loads `study/noise.json` when it exists. If its inputs match this run's, each diff cell gets a verdict from
     `stats`: better, worse or within noise, using the baseline's runs per case and this run's repeats.
   - Otherwise it keeps the 10% rule, with one line saying why (no table, or which inputs differ).

   Done when: tests cover a better, a worse and a within-noise cell from a small fake summary, and the fallback line
   for each reason; a real report with no `noise.json` reads as today.

**Data, from week 1:** as each case is approved, `run.py --case <id> --repeats 5`, then `rejudge.py` on that run dir.
Keep the run dirs: `noise.py` reads all of them. Once 5 approved cases have 5 repeats, write and commit `noise.json`,
and rewrite it as cases arrive. Sandbox's prompts and config must not change in the meantime (S4); if they do, the
study restarts from that point.

### Weeks 4–5 (Dec 28–Jan 8): protocol, objective, pairs and pages

6. **Protocol and objective files** (T1, T2, O1, S2, S14). `study.py`:
   - `Protocol` matching spec T1; `Objective` with `version`, `form` (`guardrails_then_weighted`), `weights`,
     `guardrails`, `penalties`.
   - `load_protocol()` returns it with its digest. `protocol_committed()` uses `git status --porcelain` and
     `git log -1 -- <file>` to say whether the file is committed and unchanged.
   - Write `objective/v1.yaml` with the proposed weights (spec S14), marked as a proposal until the protocol session.

   Done when: both load; a bad weight (negative, or not summing to 1) is refused; `protocol_committed()` is false with
   a local edit.

7. **Objective** (O1–O3). `objective.py`:
   - `value(objective, metrics)`: weighted score over the run's metrics, using `stats.metric_value` and direction,
     with weights rescaled over metrics that aren't `None` (O3), minus penalties.
   - `verdict(objective, noise, a, b)`: per guardrail, crossed when worse beyond noise; then better, worse or within
     noise on the value.

   Done when: tests cover a missing metric (rescaled), a guardrail crossing that overrides a better value, and a
   within-noise value.

8. **Objective noise and default repeats** (M5, S7). `noise.py` adds the objective as a row, using `objective.value`
   per run, and prints the smallest `r` meeting `thresholds.detectable_change_target`.

   Done when: the table has an objective row, and the recommendation changes as expected when the target is halved.

9. **Pair draw** (B1, S8). `pairs.py draw --batch <n>`:
   - Candidates are pairs of scored study runs of the same approved case. The gap is `|value(a) − value(b)|` over the
     case's objective SD from `noise.json`, banded small, medium and large.
   - It fills the band shares, keeps each case within the cap and covers at least `min_cases` cases, using the
     protocol's seed. Sides are randomised by the same seed.
   - It refuses when the protocol isn't committed, or when there aren't enough cases.
   - Appends to `study/pairs.json`: pair ID, batch, case, both run IDs, band, kind, left side.

   Done when: tests show the same seed gives the same pairs, no case over the cap, and the band shares within one
   pair of the target.

10. **Readable rendering** (B2, G1). `render.py` already exists from the case-set plan (step 4, week 2), with
    `source_html(case)`. Add:
    - `script_html(run)`: scenes and beats with speaker names, from the run's StoryPack, as `score.beat_lines` reads
      them.
    - Everything escaped; no run IDs, versions, dates or scores.

    Done when: one narin script renders with names and no entity IDs left in text.

11. **Comparison page** (B2, B3, S10). `pairs.py page --batch <n>` writes `.rc3_eval/pairs/batch-<n>.html`, one
    self-contained file:
    - Per pair: source, then scripts A and B side by side; buttons A, B, no real difference; reason tags from
      `CATEGORIES`; a note.
    - Choices are kept in `localStorage` under the batch ID; a counter shows how many are done; "Download verdicts"
      saves `verdicts-batch-<n>.json` with pair IDs, choices, tags and notes.

    Done when: opened in a browser, choices survive a reload and download as JSON; `grep` finds no run ID, `score`,
    prompt version or date in the HTML.

12. **Verdict import** (B4, S2). `pairs.py import <file> --pd <label>`:
    - Refuses unknown pair IDs, an uncommitted or changed protocol, and a protocol digest different from the first
      imported verdict's.
    - Writes choice, tags, PD label and protocol digest to `study/verdicts.json`; notes to `.rc3_eval/notes/`.

    Done when: a sample file imports; importing after editing `protocol.yaml` is refused with the reason.

13. **Grading spot check** (G1, G2, S13). `pairs.py grading` samples `grading_sample` questions across cases and
    judge grades (seeded), and writes `.rc3_eval/pairs/grading.html`: beats only, the question, the key answer, and
    correct, partial, wrong. `pairs.py grading-import <file>` writes `study/grading.json`.

    Done when: the page shows no judge grade, and an import round-trips.

**Data, weeks 4–5:**
- **Protocol session** (about Dec 14, before step 9 runs for real): the quality owner and the PD fix the weights,
  thresholds and the PD's label. Commit `protocol.yaml` and `objective/v1.yaml` on their own, before any verdict.
- **Cross-version runs** (S9): blocked on the sandbox-only switch of intent/1077-rc3-accepted-rules-are-never-tried. When
  it's on sandbox, run each case 5 times with 02 without `RC3_PURPOSE_RULES`; `pairs.py draw` then adds
  `cross_version` pairs at the protocol's share. If it isn't on sandbox by batch 2, batch 2 is single-version only.
- **Drive folder** (Q7): create it, readable only by the team.

### Week 6 (Jan 11–15): agreement and the report's verdict

14. **Agreement** (A1–A3, S11, S12). `pairs.py agreement`:
    - Decisive pairs only, cap per case applied in pair order. For the objective and each metric: agreement and the
      one-sided binomial p-value (exact, no `scipy` needed).
    - By kind, band, genre, case and reason tag; "no real difference" by band; grading agreement, exact and
      correct-vs-not.
    - Pass or fail against each threshold. The objective passes when it meets `agreement` and is at least the best
      single metric (A3). With `objective_fitted: true`, test pairs only.
    - Writes `study/agreement.json` and `study/agreement.md`.

    Done when: tests on a fake set of verdicts give the expected counts, p-values and cap behaviour.

15. **Objective in the report** (E2, E3). `report.py` puts the objective's verdict and any guardrail crossed above the
    per-metric table, records the objective version in `results.json` and `baseline.json`, and labels the report
    "trusted" only when `agreement.json` says passed; otherwise "not yet trusted" or "not yet measured".

    Done when: a report with a fake failed agreement says "not yet trusted"; a baseline from another objective version
    shows "objective changed" instead of a verdict.

16. **Default repeats** (S7). After `noise.json` and the objective are committed, change `run.py`'s `--repeats`
    default to the recommended `r`, with the reason in the help text.

**Data, weeks 6–8 (Jan 11–29):** PD batches 1 and 2 through the Drive folder, imported as they come back; the grading
sample with batch 1. Then `pairs.py agreement`, committed with its report.

### If the judge fails (F1)

Not a planned step. If A3 or grading fails: revise `rc3_eval_answer` or `rc3_eval_grade` with a version bump and
`python -m scripts.prompts lock` (or rewrite the questions with the PD), re-judge the study, write a new protocol
version, draw new pairs, and repeat the PD batches. About 3 weeks.

## Risks

- **Too few approved cases.** `noise.py --write` needs 5 approved cases, and the pair draw needs 8. Steps 1–5 can be
  built and checked on `narin_ep01` with `--include-drafts`; the committed table waits for cases.
- **Sandbox changes during the study.** A deploy or profile change mid-study splits it (S4). Agree a freeze window
  with whoever deploys to sandbox, and let `noise.py` name the change if it happens.
- **The draft key inflates noise.** #1073's check 3 saw questions move 0.1–0.2 between repeats on the draft key,
  partly because some questions ask for things a trailer can't show. Measure noise on approved cases only (M3).
- **Re-judging costs more than expected.** 14 cases × 5 repeats × 3 re-judges is about 210 answer calls and up to
  about 1,200 grade calls. Use the existing concurrency limit, and `--times 2` if the budget is tight.
- **The cross-version switch is late.** Batch 2 goes ahead single-version, and the result is labelled (S9).
- **One PD's taste.** Accepted (Q4). Agreement by reason tag shows where the score and the PD differ.
- **The page loses work.** `localStorage` keeps choices across reloads, but not across browsers. The PD downloads
  the file at the end of each sitting.

## Rejected alternatives

- **Per-case noise only.** 5 repeats give 4 degrees of freedom per case; too rough to call changes. Pooled across
  cases instead (S6).
- **Bootstrap intervals.** More honest for small integer counts, but harder to explain in a report and to check by
  hand. Revisit if the count metrics misbehave.
- **Verdicts in a Google Sheet.** Needs Sheets credentials in the scripts and puts client text in another service.
  The Drive folder only moves files.
- **A comparison page in the studio.** Best for PDs, but it's production code; the spec keeps this work to scripts.
- **A new noise runner.** `run.py --repeats` already does what's needed; `noise.py` only reads its output (S3).

# Mithril Evaluation Harness

## Overview

This package (`mithril-eval`) is the **3-gate evaluation harness** for the Mithril story-adaptation pipeline. It measures output quality at three levels:

- **Gate 0** — Dataset/schema QA: validates that labeled episode JSON files conform to the expected schema, and runs faithfulness/inter-annotator-agreement checks.
- **Gate 1** — Model text quality: semantic similarity metrics (BERTScore) against human references.
- **Gate 2** — Image/video quality: visual fidelity checks (stubs, TBD).

**This is NOT:**
- The TypeScript `evals/` prompt regression suite (separate package in the repo root).
- Part of `mithril-backend/` (the FastAPI job orchestrator). This package is standalone Python.

**CPU-only.** No GPU required. Heavy metrics (AlignScore, BERTScore) are CPU-runnable but slow; see notes below.

---

## Requirements

- Python 3.11+

---

## Setup

```bash
cd eval
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
```

This installs the `mithril-eval` package in editable mode along with `pytest`, `ruff`, and `mypy`.

---

## Language Anchoring (Gate 0 — #308)

The pipeline source is Korean; the English-backed metrics (AlignScore, SummaC, BERTScore) require English input. This section defines the authoritative translation path.

### Decision

| Scope | Language | Rationale |
|---|---|---|
| Automatic metrics (AlignScore, SummaC, BERTScore) | **English** | Models trained on English corpora; Korean input degrades scores |
| Human rubric evaluation (#312) | **Korean original** | Korean reviewers use the source as ground truth; translation errors must not penalise human scores |

### Translation path

**Translator:** `gemini-2.0-flash-001` (single model, pinned version)

All `source_text_ko` fields are translated to `source_text_en` by `eval/eval/translation.py`.
**Never mix translators** — every episode must use this path so that translation errors are a consistent, measurable confounder rather than noise.

### Setup

```bash
pip install google-generativeai
export GEMINI_API_KEY=<your key>
```

### Running translation

```bash
cd eval

# Translate all episodes that have source_text_ko (skips episodes with no Korean text)
python -m eval translate

# Force re-translation even if source_text_en already exists
python -m eval translate --overwrite

# Use a specific API key inline
python -m eval translate --api-key sk-...
```

### Bilingual spot-check

After translation, a Korean-reading reviewer must validate quality before any metric score is trusted:

```bash
# Generate a spot-check report (samples 20 KO/EN pairs by default)
python -m eval spotcheck

# Sample more pairs
python -m eval spotcheck --n 40

# Report is written to results/spotcheck-YYYYMMDDTHHMMSS.json
```

The reviewer reads the JSON report and:
1. Validates translation accuracy, name/honorific preservation, and naturalness.
2. Sets `reviewer_sign_off.status` to `"passed"` or `"issues_filed"`.
3. Files a GitHub issue for each translation problem found, records issue numbers in `reviewer_notes`.
4. Updates `translation_meta.spot_check_status` in the affected episode JSON files.

**No metric scores should be trusted until spot-check status is `passed` or `issues_filed`.**

---

## Faithfulness Metrics (Gate 0 — #309)

AlignScore and SummaC run on the English source/adaptation pairs produced by the translation step (#308). Both are required; each catches different failure modes.

| Metric | Measures | Threshold (provisional) | Install |
|---|---|---|---|
| AlignScore | Factual alignment / hallucination | >= 0.80 | Manual (see below) |
| SummaC (SummaCConv) | NLI entailment / contradiction | >= 0.50 | `pip install ".[faithfulness]"` |

**Thresholds are provisional.** Recalibrate on your labeled data before trusting pass/fail counts. The `note` field in the report JSON records this.

**Faithfulness is a floor, not a quality score.** Low score → human review queue (#311). High score may indicate under-adaptation (near-verbatim copy), not excellence.

### Running faithfulness checks

```bash
pip install -e ".[faithfulness]"   # installs SummaC

# SummaC only (no AlignScore checkpoint):
python -m eval faithfulness

# Both metrics:
python -m eval faithfulness --alignscore-ckpt /path/to/AlignScore-large.ckpt

# Custom thresholds:
python -m eval faithfulness --align-threshold 0.75 --summac-threshold 0.45

# Report written to results/faithfulness-YYYYMMDDTHHMMSS.json
```

The command runs whichever metric libraries are installed and skips the rest with a warning. If neither is available it exits 1.

---

## Coverage / Omission Check (Gate 0 — #310)

Measures *recall* of source beats in the adaptation — the complement of faithfulness (#309).

**Method:** sentence-level NLI recall via SummaCConv (reverse direction).
Each source sentence is scored as a "claim" against the adaptation as "document". Sentences below the threshold surface as likely-omitted beats.

**Why not QA-based (Gemini)?** Equally valid and more semantic, but requires an API key and adds latency. The SummaC-based approach reuses an existing dep and runs fully offline. Upgrade path: swap `SummaCCoverageRunner` with a Gemini-based implementation keeping the same output contract.

**Important nuance:** low coverage ≠ bad adaptation. Good adaptation intentionally compresses and reorders. Low coverage surfaces beats for human judgement. Pair with the faithfulness report:
- Low coverage + high faithfulness = deliberate compression (often fine)
- Low coverage + low faithfulness = problematic free-form rewrite

### Running the coverage check

```bash
pip install -e ".[faithfulness]"   # same dep as faithfulness (summac)

python -m eval coverage

# Custom threshold (provisional default: 0.50):
python -m eval coverage --threshold 0.45

# Report written to results/coverage-YYYYMMDDTHHMMSS.json
```

---

## Human-Review Queue (Gate 0 — #311)

Combines the flags from the faithfulness (#309) and coverage (#310) reports into a single
prioritised queue for human reviewers. The automatic metrics are a *triage layer*, not
a verdict — low scores route scenes to people who make the final call.

### Priority tiers

| Priority | Condition | Meaning |
|---|---|---|
| P1-both | Both faithfulness AND coverage flagged | Highest urgency — review first |
| P2-faithfulness | Faithfulness flagged only | Hallucination / contradiction risk |
| P3-coverage | Coverage flagged only | Possible deliberate compression; confirm intent |

### Running the review-queue command

```bash
# Auto-discovers the latest faithfulness-*.json and coverage-*.json in results/
python -m eval review-queue

# Explicit report paths (useful when reports are in non-default locations)
python -m eval review-queue \
  --faithfulness-report results/faithfulness-20260618T120000.json \
  --coverage-report     results/coverage-20260618T120500.json

# JSON only (skip CSV)
python -m eval review-queue --no-csv
```

This produces two output files in `results/`:

- `review-queue-YYYYMMDDTHHMMSS.json` — structured report consumed by dashboards (#315)
- `review-queue-YYYYMMDDTHHMMSS.csv` — tabular, for reviewers working in spreadsheets

**One command, all 20 episodes.** The command prints a summary of flagged scenes and
the top items directly to stdout so reviewers get an instant triage view.

### Thresholds

Thresholds are applied by the upstream faithfulness and coverage reports, not here.
To change them, re-run those commands with different `--align-threshold` /
`--summac-threshold` / `--threshold` values, then re-run `review-queue`.

All thresholds are **provisional** — recalibrate on your labeled data before trusting
pass/fail counts. The `threshold_note` field in every output file records this.

---

## Per-Episode Results Dashboard (Gate 0 — #315)

Aggregates every Gate 0 metric output into a single per-episode view, re-runnable
at any time from the latest metric reports.

### What it produces

| File | Format | Purpose |
|---|---|---|
| `results/dashboard-YYYYMMDDTHHMMSS.json` | JSON | Versioned snapshot — machine-readable, consumed by downstream tools |
| `results/dashboard-YYYYMMDDTHHMMSS.csv` | CSV | Tabular — for reviewers working in spreadsheets |
| `results/dashboard-YYYYMMDDTHHMMSS.html` | HTML | Colour-coded static page with a sortable table, no server required |
| `results/dashboard-manifest.json` | JSON | Running index of all past dashboard snapshots for historical comparison |

### Columns per episode

`episode_no`, `episode_id`, `title`, `project_id`, `genre`, `media_type`,
`schema_valid`, `spot_check_status`, `n_scenes`, `n_scored_faith`,
`alignscore_mean`, `summac_mean`, `n_scored_cov`, `coverage_mean`,
`flagged_p1`, `flagged_p2`, `flagged_p3`, `total_flagged`

### Running the dashboard

```bash
# Auto-discovers the latest schema, faithfulness, coverage, review-queue reports:
python -m eval dashboard

# Explicit report paths (useful after running on a non-default results dir):
python -m eval dashboard \
  --schema-report        results/schema-20260618T120000.json \
  --faithfulness-report  results/faithfulness-20260618T120100.json \
  --coverage-report      results/coverage-20260618T120200.json \
  --review-queue-report  results/review-queue-20260618T120300.json

# JSON only:
python -m eval dashboard --no-csv --no-html
```

The command prints a dataset-level summary to stdout immediately so you get
a quick read without opening any file.

### Versioning and historical comparison

Every run writes its own timestamped snapshot — nothing is overwritten.
`dashboard-manifest.json` accumulates one entry per run, recording the source
reports used and the top-level summary numbers, so you can track how scores
change across dataset revisions or model updates.

---

## AlignScore Setup (Gate 0 Faithfulness — Manual Install)

> **Only needed for issue #309.** The package installs and runs Gate 0 schema validation without AlignScore.

AlignScore is **not available via pip**. You must clone and install it manually:

```bash
git clone https://github.com/yuh-zha/AlignScore
cd AlignScore
pip install -e .
```

Then download the AlignScore checkpoint (~900 MB) from the project's release page. **Do NOT commit the checkpoint to this repo** — add it to `.gitignore` or store it outside the repo directory.

**Version compatibility notes:**
- AlignScore pins `transformers 4.x`, which may conflict with newer packages.
- Pin `spaCy 3.x` and `transformers 4.x` per the AlignScore repo README.
- If you hit version conflicts, create a **separate conda environment** for AlignScore work.

**CPU inference speed:** approximately 5–15 seconds per episode pair, depending on hardware.

---

## Dataset Input Contract

Episode label files live in `eval/data/episodes/`, one JSON file per episode:

```
eval/data/episodes/
  ep001.json
  ep002.json
  ...
```

**Naming convention:** `{episode_id}.json`

**Current schema (placeholder — full definition in #307):**

```json
{
  "episode_id": "ep001"
}
```

The placeholder schema requires only `episode_id: str`. All additional fields are permitted (`extra: allow`). The full schema with faithfulness labels, annotator metadata, and scene-level breakdowns is defined in issue #307.

**Important:** Run all CLI commands from the `eval/` directory so that relative default paths (`data/episodes`, `results`) resolve correctly.

---

## Results Output

Results are written to `eval/results/schema-<YYYYMMDDTHHMMSS>.json`. The `results/` directory is gitignored.

**Result file format:**

```json
{
  "run_at": "2026-06-18T10:00:00+00:00",
  "dataset_dir": "/absolute/path/to/data/episodes",
  "total": 10,
  "passed": 9,
  "failed": 1,
  "pass_rate": 0.9,
  "errors": [
    {
      "file": "ep003.json",
      "error": "validation error detail..."
    }
  ]
}
```

---

## CLI Reference

```bash
# Show top-level help
python -m eval --help

# Run Gate 0 schema validation (default paths)
python -m eval schema

# Run Gate 0 schema validation with explicit paths
python -m eval schema --dataset-dir /path/to/episodes --results-dir /path/to/output

# Translate source_text_ko to source_text_en (requires GEMINI_API_KEY)
python -m eval translate

# Generate bilingual spot-check report
python -m eval spotcheck --n 20

# Run AlignScore + SummaC faithfulness metrics
python -m eval faithfulness
python -m eval faithfulness --alignscore-ckpt /path/to/checkpoint.ckpt

# Run coverage / omission check
python -m eval coverage

# Build the human-review queue from faithfulness + coverage reports
python -m eval review-queue
python -m eval review-queue --faithfulness-report results/faith.json --coverage-report results/cov.json
python -m eval review-queue --no-csv

# Generate the per-episode results dashboard (JSON + CSV + HTML)
python -m eval dashboard
python -m eval dashboard --no-csv --no-html
```

Exit codes: `0` = all passed (or no files found), `1` = one or more validation failures.
Translation exit codes: `0` = all succeeded, `1` = one or more episodes failed.

---

## CI

Gate 0 schema validation runs automatically on every push or pull request to `main` when any file under `eval/**` changes. See `.github/workflows/eval-gate0.yml`.

**Heavy metrics (AlignScore, BERTScore) are NOT run in CI** — they require large model checkpoints and take minutes per episode. They are intended for offline evaluation runs only.

## RC3 eval (#1073)

Scores RC3 scripts across stories. Cases live in `eval/data/rc3/<case_id>/` (`source.txt`, `glossary.json` and `case.yaml`); cases
without client consent go in `eval/data/rc3-private/` (git-ignored). The runner is
`mithril-backend/scripts/rc3_eval/` and works only against the sandbox (`sandbox/.env`, guarded).

Private cases have one shared copy in the sandbox bucket (`rc3-eval/private/<case_id>/`, #1086 S6), moved only on
request; a run downloads nothing:

```bash
cd mithril-backend
python -m scripts.rc3_eval.store push-private <case_id>... [--replace]   # refuses another version unless --replace
python -m scripts.rc3_eval.store pull-private [<case_id>...]             # default: every case in the store
python -m scripts.rc3_eval.store status                                  # local only, remote only, same or differs
```

A pull checks the fetched case's digest against the one pushed, and never overwrites a local case that differs (it is
reported, and the command exits with 1). Committed cases in `eval/data/rc3/` stay in git and are refused.

Draft a case from a sandbox RC3 run (or `--source` with `--glossary`), then have a PD correct it and set `draft: false`:

```bash
cd mithril-backend
python -m scripts.rc3_eval.draft_case --from-run <projectId>/<runId> --case-id narin_ep01 --genre romance-fantasy \
  [--force] [--labels ../eval/data/episodes/<series>.json]
```

The script refuses to replace an existing `case.yaml`, which may hold a PD's corrections; pass `--force` to do it
anyway. With `--labels`, only chapter 1's scenes are used. Locked lines store the speaker's variant ID (`speaker_id`),
which scoring matches; `speaker` is a readable name for the PD.

### Two drafts and the review page (#1076)

Draft each new case twice, with the script model and a second Gemini model, then merge the drafts and review the result
on a page:

```bash
cd mithril-backend
python -m scripts.rc3_eval.draft_case --from-run <projectId>/<runId> --case-id <id> --genre <genre> --out-name draft-a.yaml
python -m scripts.rc3_eval.draft_case --from-run <projectId>/<runId> --case-id <id> --genre <genre> --out-name draft-b.yaml \
  --model <second model>
python -m scripts.rc3_eval.compare_drafts <id>        # case.yaml (draft) + compare.json
python -m scripts.rc3_eval.review page <id>           # .rc3_eval/review/<id>.html
python -m scripts.rc3_eval.review apply review-<id>-<reviewer>.json
```

- `compare_drafts` writes the union of both drafts' items to `case.yaml` and marks each item `agreed`, `only_a` or
  `only_b` in `compare.json`. The marks only order the review: agreed items are reviewed too. It won't replace an
  existing `case.yaml` without `--force`.
- The page shows the source with paragraph numbers and names, and each item with links to its paragraphs,
  disagreements first. Keep, edit or drop every item, enter your reviewer label and press "Download review". Choices
  stay in the browser until then. The page counts time only while its tab is visible. Share pages and review files
  only through the team's Drive folder.
- `apply` refuses a review of a case that changed after its page was made, and any edit the loader refuses (an unknown
  paragraph, a locked line that isn't word for word). Otherwise it approves the case (`draft: false`, `labeled_by`,
  `checked_by`), deletes `compare.json` and both drafts, and logs the review time and counts in `review_log.jsonl`.
- A private case (in `eval/data/rc3-private/`) is pushed once `apply` has approved it: `store.py push-private <id>`.
  Until then it exists on one laptop only. After a later edit the store holds the old version, so a plain push refuses;
  check `store.py status` first (so a teammate's edit isn't lost), then `push-private <id> --replace`.
- After every 5 approvals, `review spot [--seed N]` draws 1 in 5 approved cases for a PD to check; record the result
  with `review spot-result <id> ok|sent-back --by <PD> [--reason ...]`. A case sent back is a draft again.
- Two reviewers first review the same 6 cases independently: `review agreement <files>...` must report at least 80%
  of items with the same decision. Below that, fix the guideline and review 6 new cases by both.
- Checklists on the page come from `eval/data/rc3/GUIDELINE.md`: `- [ ]` lines under `## Moments`, `## Locked lines`,
  `## Questions`, `## Must not` or `## Ending`.

Run the eval (real RC3 script jobs on the sandbox backend, a few minutes per run):

```bash
cd mithril-backend
python -m scripts.rc3_eval.run [--case narin_ep01 ...] [--repeats N] [--include-drafts] [--set-baseline] \
  [--judge-model <gemini model>] [--concurrency 3] [--steal-lease]
```

It needs `RC3_EVAL_USER_ID` (the sandbox admin the eval runs as) in `.env.sandbox`, and `MITHRIL_BACKEND_URL` to reach
the sandbox backend. Each case gets its own sandbox project (`eval-<case_id>`, marked with `rc3EvalCase` and owned
by `RC3_EVAL_USER_ID`; its priming state is in the project's `rc3Eval` field, #1086). Every machine must use the same
`RC3_EVAL_USER_ID`, or it finds no projects and makes new ones. The first run of a case makes one extra, unscored run
so its contract can be saved. `.rc3_eval/projects.json` is no longer read: move an old one onto the projects once with
`python -m scripts.rc3_eval.store migrate-projects` (a dry run), then `--yes`.

Only one run works on a case at a time (#1086 S5). Before priming, a run takes a lease on the case's project
(`rc3Eval.lease`: who, which run, until when; the run's timeout × (repeats + 1)) and releases it when the case's repeats
end. A case whose lease another run holds is skipped and listed as not scored, with the holder in the reason. A lease
left by a crashed run expires by itself, and `--steal-lease` takes a live one anyway, with a warning naming the holder.

Output goes to `mithril-backend/.rc3_eval/runs/<run ID>/` (git-ignored; the ID is the UTC timestamp and 4 hex
characters, #1086): `report.md`, `results.json` with every score and the judges' reasons, and `beats/` with the lines
the judge read. The run is then uploaded to the shared store (`rc3-eval/runs/<run ID>/`). The report compares the
run with `eval/data/rc3/baseline.json` (scores only) and marks changes over 10%.

- Draft cases run only with `--include-drafts`, and are never in the means or the baseline.
- A run that failed, timed out, was skipped for a lease or was made with another glossary or paragraph split is listed
  as not scored, never as zero. The command then exits with 1.
- `--set-baseline` rewrites the baseline from this run. It refuses when any run was not scored, and with `--case`,
  since the baseline must cover every case.
- The scores describe RC3 given a correct ID conversion. They say nothing about the ID converter.

### Shared store (#1086)

Eval outputs aren't tied to one laptop. What goes where:

| What | On this machine | Shared copy |
|---|---|---|
| Run folders (`results.json`, `report.md`, `beats/`, `rejudge.json`) | `mithril-backend/.rc3_eval/runs/<run ID>/`, a cache | `rc3-eval/runs/<run ID>/` in the sandbox bucket |
| Private cases | `eval/data/rc3-private/<case_id>/` | `rc3-eval/private/<case_id>/`, moved only by `push-private` / `pull-private` |
| A case's sandbox project, priming state and lease | nothing | the project doc in sandbox Firestore (`rc3EvalCase`, `rc3Eval`) |
| Held-out cases and held-out run results | nothing; a run uses a temporary directory | `rc3-eval/held-out/v<N>/`, through `heldout.py` only |
| Held-out totals reports, held-out uploads that failed | `.rc3_eval/held-out-reports/`, `.rc3_eval/held-out-pending/` | the held-out prefix (after `heldout.py upload-pending`) |
| The local 01 cache (`run.py --local`) | `.rc3_eval/cache/01/` | not shared |

```bash
cd mithril-backend
python -m scripts.rc3_eval.store push <run ID or dir>... | --pending | --all-local
python -m scripts.rc3_eval.store pull <run ID>...
python -m scripts.rc3_eval.store list [--local] [--remote]    # with sizes; "remote incomplete" = a push was cut off
```

- `run.py` (sandbox and `--local`) pushes its run folder after writing the report. A push uploads every file and
  writes `manifest.json` (each file's SHA-256, who, when) last; it never overwrites a stored run, except
  `rejudge.json`, which `rejudge.py` replaces. A pull checks every digest before the folder appears.
- Every command that reads a run takes a run dir or a run ID: `rejudge.py`, `noise.py`,
  `pairs.py draw|grading|agreement` (and `--cross-version`), and `--switches-from` on `run.py --local` and
  `rc3_optimizer run`. An ID that isn't in `.rc3_eval/runs/` is pulled first. Without `--switches-from`, `run.py --local` looks in local runs, then pulls up to
  5 of the newest stored runs, then reads the case's sandbox project.
- Offline, or without credentials, a run still finishes: its folder gets a `NOT_UPLOADED` marker and the command says
  so, with the same exit code. Send such runs later with `store.py push --pending`. `noise.py` and `pairs.py` given
  local folders need no sandbox env at all.
- The sandbox IAM user needs `s3:GetObject`, `s3:PutObject` and `s3:ListBucket` on `rc3-eval/`. Without
  `ListBucket`, S3 answers a missing manifest with `AccessDenied`, and the store says which permission is missing.

**A second machine.** Clone the repo, create the backend venv, and copy `mithril-backend/sandbox/.env` and the root
`.env.sandbox`, with the same `RC3_EVAL_USER_ID` as everyone else (otherwise the runner finds no projects and makes new
ones). Then:

```bash
cd mithril-backend
python -m scripts.rc3_eval.store list --remote          # every shared run
python -m scripts.rc3_eval.store pull-private           # the private cases
python -m scripts.rc3_eval.rejudge <run ID>             # pulls the run first
python -m scripts.rc3_eval.run --case narin_ep01        # "already primed": no new project, no priming run
```

### Held-out cases (#1076)

A third of the series are held out (`eval/data/rc3/split.yaml`, made with `split.py propose` and checked with
`split.py check`). Their cases are kept only in the sandbox bucket, under the current `held_out_version`, and never in
git or on a laptop:

```bash
cd mithril-backend
python -m scripts.rc3_eval.heldout put <case_dir>...    # quality owner only: upload, verify, delete the local folder
python -m scripts.rc3_eval.heldout list                 # case IDs and digests of the current version
python -m scripts.rc3_eval.heldout budget               # points left
python -m scripts.rc3_eval.run --held-out --use decision --reason "first held-out baseline"
python -m scripts.rc3_eval.heldout upload-pending       # held-out results whose upload failed
python -m scripts.rc3_eval.heldout refresh [--yes]      # quality owner only: v<N> to train, start v<N+1>
python -m scripts.rc3_eval.heldout names                # names and entity IDs for the optimizer's name guard
```

- `names` (#1079 G3) writes the current version's glossary names and entity IDs, and nothing else, to
  `.rc3_eval/heldout_names.json`. The cases go through a temporary directory that is deleted. It produces no scores,
  so it is recorded in the uses file at 0 points (kind `names`) and runs even when the budget is spent. Run it after
  every `refresh`: the optimizer refuses a names file older than the current version.

- `put` takes an approved case whose series is held-out and whose coverage is recorded under the series' `cases` in
  `split.yaml`. It refuses a case git tracks.
- Every held-out run is a use, recorded in `eval/data/rc3/held_out_uses.jsonl` before the cases are fetched (so a run
  that fails still counts). Each version has 10 points: `decision` (a #1072 trial, a baseline) costs 1, `promotion`
  (an optimizer promotion) 2, and `per_case` (a look at per-case results, with `--show-held-out-cases`) 3. A run that
  costs more than is left is refused. Commit the uses file.
- The cases and the run folder live in a temporary directory that is deleted when the run ends, even on error. Results
  go under the held-out prefix, never to `.rc3_eval/runs/` or the shared store. This machine keeps only a totals
  report (overall and per-genre means), in `.rc3_eval/held-out-reports/<run ID>.md`, and `results.json` keeps
  per-case scores without answers or reasons. Held-out runs aren't compared with `baseline.json`, which holds train
  cases.
- A `per_case` run with `--show-held-out-cases` prints the per-case report once when it ends; it is stored under the
  held-out prefix only, and the kept copy still has totals only. Looking at per-case results again is another
  `per_case` use (#1086 S8).
- Only `run.py` and `heldout.py` may import `heldout`, and only `heldout.py` names the prefix; a unit test checks both.
- When the budget is spent, `refresh` starts the next version (H7). Without `--yes` it is a dry run: it lists each
  held-out series' move to train and the new version from `split.yaml` and the store's manifests, and fetches no case.
  With `--yes` it fetches the current version's cases (digest-checked), copies each into `eval/data/rc3/` when the
  client agreed (`consent.client_agreed`) or into `eval/data/rc3-private/` and the shared store otherwise, records
  each series in `split.yaml`'s `moves`, and sets `held_out_version` to N+1, which has the full 10 points. It refuses,
  writing nothing, when a recorded case isn't in the store (or the other way round), a put was interrupted, or a case
  ID is already in a case root. The store keeps version N for its runs. Commit `split.yaml` and the new cases, then
  `split.py propose` for new series and `put` the new held-out cases into N+1. Until those series are proposed,
  `split.py check` reports the empty held-out side below `min_per_side`; that is expected.

### Can the score be trusted? Noise, the PD comparison and the report's verdicts (#1075)

**Noise.** Run each approved case 5 times on unchanged RC3, re-judge the same scripts, then build the table:

```bash
cd mithril-backend
python -m scripts.rc3_eval.run --case <id> --repeats 5
python -m scripts.rc3_eval.rejudge .rc3_eval/runs/<timestamp> [--times 3]   # K1/K2 again, no new RC3 runs
python -m scripts.rc3_eval.noise .rc3_eval/runs/<timestamp>... [--include-drafts] [--write]
```

- `noise` keeps only runs whose inputs match the first run dir's (script models, prompt versions, config, judge model,
  eval prompt versions) and names the rest. Per metric it prints the pooled SD, per-case spread, the judge's share and
  the smallest detectable change for 1, 3, 5 and 10 repeats, plus an objective row.
- `--write` needs 5 approved cases with 5 scored repeats each and writes `eval/data/rc3/study/noise.json`.

**PD comparison.** The quality owner and the PD agree `eval/data/rc3/study/protocol.yaml` and
`eval/data/rc3/objective/v<N>.yaml`, committed on their own before any verdict. Then:

```bash
python -m scripts.rc3_eval.pairs draw --batch 1 <run dir>... [--cross-version <run dir>...]
python -m scripts.rc3_eval.pairs page --batch 1               # .rc3_eval/pairs/batch-1.html
python -m scripts.rc3_eval.pairs import verdicts-batch-1.json --pd <label>
python -m scripts.rc3_eval.pairs grading <run dir>...         # .rc3_eval/pairs/grading.html
python -m scripts.rc3_eval.pairs grading-import <file> --pd <label>
python -m scripts.rc3_eval.pairs agreement <run dir>... [--cross-version <run dir>...]
```

- Pages and verdict files move only through the team's Drive folder; they hold client text. Committed files
  (`pairs.json`, `verdicts.json`, `grading.json`, `agreement.json`, `agreement.md`) hold IDs, scores and choices only.
- The importer refuses verdicts under an uncommitted or changed protocol. A changed protocol means a new version and
  new pairs; old verdicts stay, marked with their protocol, and are never reused.
- `agreement` counts decisive pairs (A or B) within the cap per case. The objective passes when it agrees with the PD
  on at least the protocol's share (ties left out) **and**, with ties counted as half over every decisive pair, at
  least matches the best single metric. Question grading must also meet its threshold.

**Reading the report.**

- With a committed `noise.json` on the same inputs, each metric against the baseline reads **better**, **worse** or
  **within noise**. Otherwise the report keeps the 10% rule and says why.
- The objective's verdict comes first. A guardrail (questions, ending) worse beyond noise makes it **worse** whatever
  the weighted score says. A baseline from another objective version shows "objective changed" and no verdict.
- The header says **trusted** only when `agreement.json` passed on this exact objective; otherwise "not yet trusted"
  with the reason.

## Running the eval locally (#1078)

`run.py --local` runs the script step in the runner's own process, from the worker's code
(`app/core/rc3_script_step.py`: `prepare`, `understand`, `adapt`), instead of as sandbox jobs. No sandbox project,
priming, Firestore write or polling; 07 doesn't run.

```bash
cd mithril-backend
python -m scripts.rc3_eval.run --local [--case narin_ep01 ...] [--repeats N] \
  [--profile rc3.v4 | --switches-from .rc3_eval/runs/<sandbox run id>] [--candidate NAME] [--no-cache] \
  [--model ...] [--budget-usd 5] [--budget-calls 500] [--concurrency 8] [--max-concurrency 16]
python -m scripts.rc3_eval.local cache count|clear
```

- **Key.** `RC3_EVAL_GEMINI_API_KEY` in `.env.sandbox`, a key in its own Google Cloud project. Local mode refuses to
  start without it. Judge calls use it in both modes when it is set, so the eval stops spending the sandbox's quota.
- **Inputs** come from the case: `source.txt`, `glossary.json`, the full brief, and the contract, stamped for the case's
  text and applied directly. A later chapter's `context/inputs.json` (#1076) gives 01's `previous_state` and
  `series_canon`; canon rows pick the canon templates, as the handler does.
- **Switches.** By default the case's latest sandbox run: sandbox results now record each run's `envConfig` switches
  (`env_config` in `results.json`), and local mode takes the newest sandbox results that have them, then the case's
  sandbox project. Or name a profile, or a sandbox results folder. The script model follows the same reference run
  unless `--model` is given.
- **01 cache.** 01 replies are kept per machine in `mithril-backend/.rc3_eval/cache/01/` (git-ignored), keyed on the
  exact 01 request (template ID, version and text, model, brief, source bundle, context), the case digest and the
  `line_paragraphs`, `span_tagging` and `series_assets` switches. Blocked replies aren't kept. `--no-cache` asks 01
  again. The report won't compare cached results with fresh ones (the baseline is fresh): confirm a kept change
  uncached, and on sandbox.
- **Throughput.** `--concurrency` model calls at a time to start with; halved on each rate-limit error, plus one after
  20 calls without one, up to `--max-concurrency` (default twice the start). Rate-limit and transient errors are retried
  up to 5 times with backoff.
- **Budget.** `--budget-usd` and `--budget-calls` are estimates from token usage. Once one run has finished, a run
  starts only if the mean per run says it won't cross the budget. Finished runs are reported, and the report says the
  budget stopped it.
- **Report.** Marked local, with time and cost per run and in total, retries and rate-limit errors. Until
  `eval/data/rc3/study/parity.json` records a passed local-against-sandbox check (#1078 L6), it says local scores are
  provisional. `--set-baseline` is refused in local mode: sandbox stays the reference.
- **For the optimizer.** `scripts.rc3_eval.local.run_local(cases, templates, switches, repeats, budget, cache)` is the
  same code path. Templates are passed in (`Templates(script={False: t, True: t_canon})`) and never registered or
  written.

## Trying an accepted correction rule (#1077)

One file per trial in `eval/experiments/E<NNN>.yaml`: counts, scores and IDs only, no text. Kept whatever the outcome.

```bash
cd mithril-backend
python -m scripts.rc3_eval.trial start --rule R001 --kind check --change <check name>   # kind: check | review_item | rule_02
python -m scripts.rc3_eval.trial run E004 [--yes]     # check and review_item only
python -m scripts.rc3_eval.trial verdict E004         # keep | drop | too_few
python -m scripts.rc3_eval.trial check [--fix]        # run before each PR that changes a trial file or ships a line
```

- `run` reads `.rc3_corrections/corrections.jsonl` and `labels.jsonl` (run `scripts.rc3_corrections.collect` and `label`
  first), then each stored run (read only) and its source from the sandbox. A **check** (`app/core/rc3_candidate_checks.py`)
  is run on each run's `modelScript`. A **07 item** (`REVIEW_CANDIDATES` in `app/prompts/rc3_candidates.py`, registered and
  locked: adding one needs a relock) is tried by one 07 call per run, so it prints the number of calls and asks before making them (`--yes` skips the question).
- **catch:** of the beats corrected in the rule's category, how many fired. **false alarm:** of beats nobody corrected, in
  runs of other projects than the rule's corrections and in the latest scored train run of each approved case, how many
  fired. Runs without a `modelScript` or source, and runs whose 07 call failed, are skipped and counted under
  `inputs.skipped`. 07 sees the line added to `REVIEW_ITEMS` under the shipped block's heading, which asks it to start
  `observation` with the item's rule ID in brackets, so a kept line ships as tried; a catch is a finding that names the ID
  and cites the beat.
- `run` refuses a trial that is already decided (start a new one) and clears an earlier `verdict`, so run `verdict`
  again after it.
- `verdict` is `too_few` below the minimums, else `keep` when catch is at least 70% and false alarms at most 5% (a rule
  may set its own in `trial_thresholds`, before its first trial), else `drop`.
- The quality owner signs off by editing `decision` and `decided_by` in a PR. A `decision` that differs from `verdict`
  needs `override_reason`. `check` refuses an unsigned decision, an unexplained override and thresholds changed after the
  trial started; `check --fix` sets the rule of a signed `drop` to `withdrawn` with the trial ID as `withdrawn_reason`.
- `rule_02` trials run on the sandbox switch and arrive in weeks 4-5 and 9.

## The 02 optimizer (#1079)

An offline search over new versions of 02's `LEARNED_RULES` block. It proposes, tests and ranks; it never ships
anything. Spec: `intent/1079-rc3-prompt-changes-are-proposed-by-hand/`.

```bash
cd mithril-backend
python -m scripts.rc3_optimizer run --budget-usd 40 --reflector-model <gemini model> [--generations 5] [--seed N] \
    [--exploratory] [--run-cost-usd X] [--profile NAME | --switches-from RUN_DIR] [--case ID ...]
python -m scripts.rc3_optimizer report O001 [--out PATH]
python -m scripts.rc3_optimizer promote O001
```

- **Before a run:** #1075's objective and `noise.json`, `split.yaml` and a current `.rc3_eval/heldout_names.json`
  (`heldout.py names`), and a passed parity check (`eval/data/rc3/study/parity.json`). Without parity the run is refused
  unless `--exploratory`: train only, logged, never promoted. All model calls use `RC3_EVAL_GEMINI_API_KEY`.
- **What it does:** the seed (the deployed block) runs on all train cases × 3. Each generation draws 10 train cases
  (seeded, balanced by genre), asks the reflector for 10 edits on parents from the noise-aware front (every third
  generation one is a merge), drops any that fail the guards (size, names, eval words, contradiction with 02), runs
  the rest on the batch × 1, and the 2 that gained most over their parent on all train × 3. Every third generation one
  of those 2 slots goes to a random batch failure, to measure the batch filter.
- **Stops:** at `--generations`, before a step the budget can't cover (estimated from `--run-cost-usd`, else the newest
  local results' mean, then the run's own), or when a fixed input (cases, objective, noise, models, templates,
  switches) changed.
- **The log:** `eval/experiments/O<NNN>.yaml`, rewritten after every generation, so a stopped or killed run keeps what
  finished. Every candidate with its parents, edit, block, hypothesis, guard result, batch and full scores (per-case
  means) and front membership; the budget; the best candidate and the winner (best only if it beats the seed beyond
  noise). Text that holds a case name is withheld. Reflector prompts and run records (train text) stay in
  `mithril-backend/.rc3_eval/optimizer/O<NNN>/`. Commit the O-file.
- **`report`:** the winner's block as a diff against the seed and its lineage, train scores per case with the noise
  margin, the front by generation, guard rejections by reason, the batch filter's miss rate, cost and time.
- **`promote`:** prints the five promotion steps with what's done, and writes draft `rules.yaml` entries for each new or
  reworded line to `.rc3_eval/optimizer/O<NNN>/rules.draft.yaml` (`source: optimizer`, a proposed category, the
  hypothesis as `reasoning`, failure counts as evidence, `trials: [O<NNN>]`), plus the `rc3_candidates.py` entry to
  paste. It runs no held-out and registers nothing. The steps, each by a person:
  1. Register the winner as a #1077 candidate (provisional `O<NNN>-<n>` line IDs are allowed there) and deploy it to
     sandbox; one held-out run, `run.py --held-out --use promotion --candidate … --reason "O<NNN>"` (2 points). Record
     the result under `promotion.held_out` in the O-file.
  2. A blind PD check through #1075's pairs page: at least 75% on at least 20 decisive pairs (`promotion.pd_check`).
  3. The quality owner and the package authors review each draft rule; accepted ones go into `rules.yaml`. An edited
     line goes back to step 1.
  4. Ship through #1077: lines into `LEARNED_RULES`, version bump, relock, new baseline. Set `decision: keep` and
     `decided_by` in the O-file; `trial check` accepts a shipped line whose rule lists a kept O-file.
  5. Watch #1077's monthly rates.

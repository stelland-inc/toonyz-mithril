# Intent: The RC3 eval keeps its run results, sandbox project map and private cases on one laptop

- **Author:** Rafi Ramadhan
- **Issue:** #1086 (revisits a #1073 decision; needed by #1075, #1076 week 9 and #1077)
- **Type:** improvement
- **Status:** draft
- **Date:** 2026-12-03

## Problem

#1073 decided that the eval's outputs stay on the machine that ran them: results go to
`mithril-backend/.rc3_eval/runs/<timestamp>/` and the case-to-project map to `.rc3_eval/projects.json`, both git-ignored
(#1073 spec, "Results go to"; plan step for `projects.json`). `eval/data/rc3-private/` is git-ignored too. With one
person running the eval that was fine. Later issues now build on those files:

- **Run results exist only where the run was made.** A run folder holds `results.json` (every score and the judges'
  reasons), `report.md` and `beats/` (the lines each judge read, which is client text). `eval/data/rc3/baseline.json`
  keeps only means. Everything that needs per-case results takes a run folder:
  - `rejudge.py <run dir>` (#1075 J1–J3) re-judges a run and writes `rejudge.json` beside it;
  - `noise.py <run dirs>` (#1075 M4) builds the noise table from them;
  - reading why a baseline case scored as it did means opening that run's `results.json`.
  Someone other than the person who ran the baseline can't do any of these.
- **A second person duplicates sandbox projects.** `SandboxClient.ensure_project` finds a case's project only through
  `projects.json`. Without the file it creates a new `eval-<case_id>` project, and `prime` makes a new unscored run for
  it. Two people running the eval means two projects per case and two priming runs, and their results come from
  different projects.
- **Private cases have no second copy.** `eval/data/rc3-private/` holds cases without consent to commit (#1073 S2,
  #1076 intent Constraints). It can't go in git, so the only copy is on one laptop. #1076 expects some of its 30–45 new
  cases to land there.
- **Held-out results would land on laptops.** #1076 S12 keeps held-out cases in a sandbox S3 prefix and fetches them
  into a temporary folder that is deleted after the run. Its `results.json` still keeps per-case held-out scores
  (#1076 S14), in the local run folder, outside the held-out store and its budget record (#1076 S13).
- **Client text is copied to every machine that runs the eval.** `beats/` and the review pages hold it. Fewer, known
  copies are easier to account for than one per laptop.

## Proposed outcome

1. **Run results are shared.** After every run, `run.py` uploads the run folder (`results.json`, `report.md`,
   `beats/`, and later `rejudge.json`) to a sandbox S3 prefix under its run ID. `rejudge.py`, `noise.py` and the report
   accept a run ID and fetch the folder when it isn't on disk. The local folder stays as a cache.
2. **Any team member reaches the same sandbox projects.** A case's project and its priming are found without a local
   file, so a second machine reuses them instead of creating new ones.
3. **Private cases have one shared copy outside git.** Stored in a private sandbox S3 prefix, fetched by the loader on
   request, and never committed.
4. **Held-out results stay with held-out.** A held-out run's results are stored under the held-out prefix, not with
   train runs, and are read only by the modules #1076 H5 allows to import the held-out loader.
5. **Offline still works.** Without S3 access the eval runs from local files as today, and says what it couldn't
   upload.

## Affected users and systems

- Users: whoever runs the eval, re-judges or builds the noise table; the quality owner (private cases, held-out).
- Code: `mithril-backend/scripts/rc3_eval/` (`run.py`, `rejudge.py`, `noise.py`, `report.py`, `sandbox_client.py`,
  `case.py`, and #1076's `heldout.py` once it exists). No production code.
- Data: a sandbox S3 prefix for runs, one for private cases; the sandbox projects named `eval-<case_id>`.
- Uses the existing sandbox S3 helpers in `app/services/s3.py` and the sandbox guard (`scripts/_sandbox.py`).

## Constraints

- **Sandbox only.** Every upload and download goes through the sandbox guard; nothing reaches production buckets.
- **Client text stays inside the team.** Run folders and private cases go only where the sandbox's source texts
  already are; no new service sees them.
- **Held-out separation doesn't get weaker.** #1076 S12–S14 still hold: held-out results are under the held-out prefix,
  read only through the allowed modules, and every held-out read is a recorded use.
- **Existing run folders keep working.** Local paths stay valid arguments; old runs can be uploaded once.
- **Git keeps what it keeps.** Cases, `baseline.json`, the noise table, `coverage.yaml`, `review_log.jsonl` and the
  experiment log stay in the repo.

## Out of scope

- A results dashboard or database; files in S3 are enough.
- Moving review pages: they are rebuilt with one command, and review files already go through the team's Drive folder
  (#1075 Q7, #1076 S8).
- Changing what a run records, or the report's content.
- Two people running the same case at the same moment (see Q6).

## Measurement

- A second machine with only the repo and sandbox credentials can re-judge the current baseline run by its run ID.
- A second machine running the eval creates no new `eval-<case_id>` project and no new priming run for a case that is
  already primed.
- Every private case has a copy in the shared store; deleting the local folder and fetching it gives the same case
  digest.
- No held-out run's results are found outside the held-out prefix.

## Dependencies

- #1073 finished (runner, report, sandbox client).
- #1076 week 9 (held-out store) should land with or after this, so held-out results go to the right place from the
  first held-out run.

## Open questions

Q1–Q6 settled in [spec.md](spec.md) §6 on 2026-12-07.

- **Q1: Where run results go.** Options: (A) a prefix in the sandbox S3 bucket, `rc3-eval/runs/<run_id>/`;
  (B) the team's Drive folder; (C) a separate bucket. Suggested: A. The sandbox bucket already holds the source texts
  and #1076's held-out cases, the helpers exist, and the scripts already hold its credentials.
- **Q2: Whether `beats/` is uploaded.** It is client text. Suggested: yes, to the same bucket that already stores each
  run's source text; without it a judge's score can't be checked later.
- **Q3: How a case's project is found without `projects.json`.** Options: (A) keep `projects.json` in S3 and read it at
  start; (B) look the project up in sandbox Firestore by name (`eval-<case_id>`, owned by the eval user) and keep the
  priming record in S3. Suggested: B for the project, since the project itself is the truth; A only if B's lookup
  can't be made unambiguous.
- **Q4: Who may fetch private cases.** Everyone with sandbox credentials, or only on an explicit flag like
  `--include-private`? Suggested: a flag, so a normal run doesn't download them.
- **Q5: Retention.** Keep every run, or delete runs that are not a baseline, a noise run or cited in the experiment log
  after some time? Suggested: keep everything until storage is a measured problem.
- **Q6: Two runs at once on the same case.** Out of scope here, but if it happens, both would prime the same project.
  Is a simple lock (an S3 object per case with an expiry) needed now, or only a warning?

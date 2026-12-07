# Spec: RC3 eval outputs live on one laptop

- **Issue:** #1086
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** draft (intent Q1–Q6 settled 2026-12-07, see §6)
- **Date:** 2026-12-07

No production code changes. Code goes in `mithril-backend/scripts/rc3_eval/` (a new `store.py`, changes to
`sandbox_client.py`, `run.py`, `rejudge.py`, `noise.py`, `pairs.py`, `local.py`), and `heldout.py` when #1076 week 9
adds it. Data goes to a prefix in the sandbox bucket and to fields on the eval's own sandbox projects.

---

## 1. Summary

1. **Run folders are shared.** `run.py` uploads each run folder to `rc3-eval/runs/<run_id>/` in the sandbox bucket
   when the run ends. Every tool that takes a run folder also takes a run ID and fetches the folder into
   `.rc3_eval/runs/<run_id>/` when it isn't already there.
2. **Projects are found in Firestore.** A case's sandbox project is the one marked with that case ID. Its priming
   and contract digest are stored on the project itself, and `projects.json` is no longer used.
3. **Private cases have one shared copy** under `rc3-eval/private/<case_id>/`, pushed and pulled with explicit
   commands. A normal run downloads nothing.
4. **Held-out results go to the held-out prefix**, never to `.rc3_eval/runs/` or `rc3-eval/runs/`.
5. **Offline still works.** A failed upload is reported and marked, and `store.py push --pending` sends it later.

## 2. Facts (from code, `sandbox` at `66052922a`)

1. **Run folders.** `run.py` writes `.rc3_eval/runs/<UTC %Y%m%dT%H%M%SZ>/` (sandbox) or `…Z-local/` (`--local`)
   containing `results.json`, `report.md` and `beats/<case_id>-<repeat>.txt`. `rejudge.py` adds `rejudge.json`
   beside them. The run ID is the folder name and is to the second, with no part that differs between machines.
2. **Readers of run folders.** All of them take paths:
   - `rejudge.py <run dir>` (one), `noise.py <run dirs>` (`load_run_dir`), `pairs.py draw|grading|agreement <run dirs>`;
   - `run.py --local --switches-from <run dir>`;
   - `local.resolve_setups` without arguments scans `.rc3_eval/runs/` newest first for a run that recorded the case's
     switches;
   - `rc3_optimizer.__main__.measured_run_cost` scans `.rc3_eval/runs/` for the newest local run.
3. **The project map.** `.rc3_eval/projects.json` maps `case_id` to `{project_id, priming: {text_digest,
   glossary_digest, run_id}, contract_digest}`. Readers:
   - `SandboxClient.ensure_project`, which creates `eval-<case_id>` (owner `RC3_EVAL_USER_ID`, type
     `text-to-video-rc3`) when the map has no entry or the project is gone;
   - `SandboxClient.prime`, which skips the priming run and the contract PUT when the stored digests match;
   - `SandboxClient.set_candidate`, which refuses any project that isn't in the map (#1077 P5: only the runner's own
     projects get `rc3Candidate`);
   - `run.py` `one_case` (clearing the candidate before priming) and `local.setup_from_sandbox`.

   The projects carry no field that says which case they belong to. Only their `name` does.
4. **One project per case, one candidate field per project.** `rc3Candidate` is set on the project before the scored
   repeats. Two runners with different `--candidate` values on the same case would overwrite each other's field. N7
   (`input_mismatch`, which compares the run's recorded `candidate`) would then report those runs as `input_mismatch`
   instead of scoring them, so the harm is wasted credits and not wrong scores.
5. **Private cases.** `case.CASE_ROOTS` is `(eval/data/rc3, eval/data/rc3-private)`. `load_cases` reads both, and
   the second root is git-ignored. Nothing else knows about private cases. The folder doesn't exist on this machine
   today.
6. **S3 helpers.** `app/services/s3.py` has `upload_text_object`, `upload_json_object`, `download_text_object` and
   `download_binary_object`, all defaulting to `settings.videos_bucket`. None of them lists keys. The sandbox guard
   checks that `VIDEOS_BUCKET` and `PICTURES_BUCKET` are not production's and that AWS credentials belong to the
   `mithril-sandbox` IAM user.
7. **CloudFront fronts the videos bucket.** `upload_binary_object` returns a CloudFront URL for keys in the videos
   bucket. Whether the sandbox distribution serves any key under `rc3-eval/` is not known from the code (see Q7).
8. **Held-out (#1076, not built yet).** S12 puts held-out cases under `rc3-eval/held-out/v<N>/<case_id>/`. H5 allows
   only `run.py` and `heldout.py` to import `heldout`. S14 keeps per-case scores but no reasons, answers or beats in a
   held-out run's `results.json`. `split.py` exists, and `heldout.py` does not.
9. **Not run outputs.** `.rc3_eval/` also holds `cache/01/` (#1078 S10, per machine by design), `review/` and
   `pairs/` (rebuilt pages), `notes/` (#1075, may quote text), `optimizer/` (#1079) and `heldout_names.json`.

## 3. Decisions

From the intent: sandbox bucket only; client text goes nowhere new; held-out separation is not weakened; local paths
keep working; git keeps what it keeps; no dashboard.

New here:

- **S1: One prefix in the sandbox videos bucket (Q1 → A).**

  ```
  rc3-eval/runs/<run_id>/            results.json, report.md, beats/…, rejudge.json, manifest.json
  rc3-eval/private/<case_id>/        the case folder as on disk
  rc3-eval/held-out/v<N>/<case_id>/  #1076 S12, unchanged
  rc3-eval/held-out/v<N>/runs/<run_id>/
  ```

  All access goes through `store.py` or `heldout.py`, both of which call `_sandbox.prepare()` first. Q7 is checked
  before the first upload.

- **S2: Everything in a run folder is uploaded, `beats/` included (Q2 → yes).** Without the beats, a judge's score
  can't be checked later. Each upload ends with `manifest.json`, which lists every file with its SHA-256 and size, the
  uploader's `git config user.name` and the time. A run without a manifest is incomplete: `pull` refuses it, and
  `list` shows it as `incomplete`.
  - Uploads never overwrite. If the prefix already has a manifest with different digests, `push` refuses and names
    the files that differ. The one exception is `rejudge.json`, which `rejudge.py` replaces, after which the manifest
    is rewritten.
  - Run IDs get a 4-hex random suffix (`20261207T101500Z-3fa2`, `…-3fa2-local`) so that two machines can't produce
    the same ID. Old IDs stay valid. Sorting by name still sorts by time.

- **S3: A run is named by path or by ID.** Wherever a tool takes a run folder, an argument that is an existing
  directory is used as it is today. Anything else is read as a run ID, which resolves to `.rc3_eval/runs/<id>/` if
  that folder exists and is otherwise pulled into it. A pulled folder is a cache and is never edited, except that
  `rejudge.py` writes `rejudge.json` and pushes it back.

- **S4: The project is the truth (Q3 → B, with the priming record on the project, not in S3).**
  - `ensure_project` writes `rc3EvalCase: <case_id>` on the projects it creates. It finds a case's project by
    querying `projects` where `rc3EvalCase == case_id` and `ownerId == RC3_EVAL_USER_ID`.
  - If that finds nothing, it looks for `name == "eval-<case_id>"` and the same owner. A single match is adopted by
    writing `rc3EvalCase` on it. This is a one-time migration for today's projects.
  - More than one match is an error that lists the project IDs. A person resolves it, and the runner never picks one.
  - Priming and contract state move to an `rc3Eval` map on the project doc: `{priming: {text_digest,
    glossary_digest, run_id}, contract_digest}`. This is the same shape the map file holds today. A project and its
    priming can't disagree when they are one doc.
  - `set_candidate` accepts any project that has `rc3EvalCase` set and is owned by the eval user. This is the same
    rule as #1077 P5, checked on the doc instead of the file.
  - The eval user must be the same on every machine. It already comes from `.env.sandbox`, so this is a setup note.
  - `projects.json` is read once to migrate its `priming` and `contract_digest` to the project, and is not read or
    written after that.

- **S5: One runner per case at a time (Q6 → a lease).** Fact 4 shows that the harm is credits and not wrong scores.
  The lease is cheap because the state is now in Firestore.
  - Before it primes a case, the runner takes `rc3Eval.lease = {by, run_id, until}` in a transaction, with `until` =
    now + the run's timeout × (repeats + 1).
  - A live lease held by another run makes that case `skipped` with reason `leased by <by> (<run_id>) until <time>`.
  - The lease is released when the case's repeats end, in a `finally` block.
  - `--steal-lease` takes it anyway and prints a warning.

- **S6: Private cases are pushed and pulled on request (Q4 → explicit commands, not a flag on `run.py`).**
  - `store.py push-private <case_id>` uploads `eval/data/rc3-private/<case_id>/` with a manifest that holds its case
    digest (`case.case_digest`). If the remote copy has a different digest, the command refuses unless `--replace` is
    passed, and it prints both digests.
  - `store.py pull-private [<case_id>…]` fetches into `eval/data/rc3-private/`. Without IDs it fetches all. A local
    case whose digest differs from the remote copy is left alone and reported.
  - `load_cases` is unchanged and reads whatever is on disk, as today. `run.py` makes no S3 call for cases.
  - `store.py status` lists private cases as `local only`, `remote only`, `same` or `differs`.

- **S7: Keep everything (Q5).** No retention rule until storage is a measured problem. `store.py list` shows the
  size of each run.

- **S8: Held-out run results stay under the held-out prefix.** This extends #1076 S12–S14.
  - `run.py --held-out` writes its run folder into the same temporary directory as the fetched cases, and never under
    `.rc3_eval/runs/`.
  - At the end, `heldout.upload_run()` puts it under `rc3-eval/held-out/v<N>/runs/<run_id>/` with the S2 manifest.
    The temporary directory is then deleted, as it is for the cases.
  - Only `report.md` is copied to `.rc3_eval/held-out-reports/<run_id>.md`. Under S14 it holds totals only.
  - `store.py` never lists or fetches held-out runs. The H5 scan is widened: no module other than `heldout.py` may
    contain the string `rc3-eval/held-out`.
  - Reading a held-out run's per-case scores again is #1076's `--show-held-out-cases` use and costs its points. This
    spec adds no free path to them.

- **S9: Offline.** If an upload fails (no credentials, no network, the guard refuses), the run still finishes
  locally, and a `NOT_UPLOADED` file holding the error is written into the run folder.
  - `run.py` prints one line, `not uploaded: <reason>; push later with store.py push <run_id>`, and keeps its exit
    code.
  - `store.py push --pending` sends every folder that has the marker and removes the marker on success.
  - Held-out runs are the exception. If their upload fails, the folder is kept in `.rc3_eval/held-out-pending/` (not
    `runs/`) until `heldout.py upload-pending` succeeds. Deleting held-out results is worse than keeping them on one
    laptop for a while.

## 4. Requirements

### 4.1 Store (`scripts/rc3_eval/store.py`)

- **T1.** Library functions: `push_run(run_dir)`, `pull_run(run_id) -> Path`, `resolve_run(arg) -> Path` (S3) and
  `list_runs()`. They use the `app/services/s3.py` helpers with the default (videos) bucket, plus one new
  `list_prefixes(prefix)` helper in `s3.py` (paginated `ListObjectsV2` with `Delimiter="/"`).
- **T2.** CLI: `store.py push <run_id|dir>… | --pending | --all-local`, `pull <run_id>…`, `list [--local] [--remote]`,
  `push-private`, `pull-private`, `status`. `--all-local` is the one-time upload of existing folders. Old run IDs keep
  their names.
- **T3.** `manifest.json` per S2. `pull` checks every digest and deletes a partial folder if any digest fails.
- **T4.** `run.py` (sandbox and `--local`, but not `--held-out`) calls `push_run` after `report.write`, then S9 on
  failure.

### 4.2 Readers take run IDs

- **R1.** `rejudge.py`, `noise.py`, `pairs.py draw|grading|agreement`, and `--switches-from` on `run.py` and `rc3_optimizer run` resolve every run
  argument with `resolve_run`. `rejudge.py` pushes `rejudge.json` and rewrites the manifest after it writes.
- **R2.** `local.resolve_setups` without arguments: when no local folder has a run of the case, it lists remote runs
  newest first and pulls them until one records the case's switches, at most 5 pulls. It then falls back to
  `setup_from_sandbox` as today. The 5 pulls are shared by all the cases of one call, not given to each case, and
  every run pulled is searched for the cases after it.
- **R3.** `measured_run_cost` (#1079) stays local-only. A machine with no local runs passes `--run-cost-usd` or runs one,
  as today.

### 4.3 Projects (`sandbox_client.py`)

- **P1.** `ensure_project` finds, adopts or creates per S4, and writes `rc3EvalCase` on create.
- **P2.** `prime` reads and writes `rc3Eval.priming` and `rc3Eval.contract_digest` on the project doc. The flow and
  N7 checks don't change.
- **P3.** `set_candidate` checks `rc3EvalCase` and `ownerId` on the doc.
- **P4.** `SandboxClient.state`, `_load_state` and `_save_state` are removed. `run.py` and `local.setup_from_sandbox`
  use a new `find_project(case_id)` (read-only, no adopt) instead.
- **P5.** `store.py migrate-projects` reads `.rc3_eval/projects.json` and, for each entry whose project exists and is
  owned by the eval user, writes `rc3EvalCase` and `rc3Eval` unless they are already set. It prints what it wrote.
- **P6.** Lease per S5, with `--steal-lease` on `run.py`. A skipped case is a record with `status: "skipped"` and
  counts as not scored.

### 4.4 Private cases

- **C1.** `push-private`, `pull-private` and `status` per S6. The manifest holds the case digest, and pull verifies
  that the digest of the fetched folder equals it.

### 4.5 Held-out (with #1076 week 9)

- **H1.** `run.py --held-out` writes its run folder in the held-out temporary directory (S8).
- **H2.** `heldout.upload_run(run_dir, version)` and `heldout.py upload-pending` per S8 and S9.
- **H3.** The #1076 H5 test also fails when a module other than `heldout.py` contains `rc3-eval/held-out`, and when
  `store.py` lists or reads any prefix other than `rc3-eval/runs/` and `rc3-eval/private/`.

## 5. Risks and proof

| Risk | Proof |
|---|---|
| Client text reachable through the sandbox CloudFront domain | Q7 checked before the first upload; if reachable, S1 moves to the pictures bucket or a new prefix rule |
| A partial upload read as a whole run | S2 manifest written last; T3 digest check on pull |
| Two people overwrite one run | S2 random suffix and no-overwrite |
| A stray `eval-*` project adopted by mistake | S4: owner must be the eval user; more than one match refuses |
| `set_candidate` reaches a PD's project | P3: `rc3EvalCase` and eval-user owner, both on the doc |
| Two runners on one case burn credits | S5 lease; N7 still catches a clash if the lease is stolen |
| Held-out per-case scores on a laptop or in the train prefix | S8, H1–H3; failure path S9 keeps them in a separate pending folder |
| A private case edited in two places | S6: push refuses on a digest mismatch; `status` shows it |
| Offline runs lost | S9 marker and `push --pending` |

Tests go in `tests/test_rc3_eval_store.py`, with S3 faked by an in-memory dict behind the `s3.py` helpers and
Firestore faked as in the existing eval tests:

- `resolve_run` with a path, a cached ID and a remote ID;
- manifest written last, the digest check on pull, and refusing to overwrite;
- project lookup: found, adopted by name, created, and refused with two matches;
- `migrate-projects`;
- `set_candidate` refusing a project without `rc3EvalCase`;
- taking, refusing, expiring and stealing a lease;
- the private push and pull digest rules;
- the widened H5 scan.

Sandbox and real S3 are checked by a manual run on a second machine, as in the intent's Measurement section.

## 6. Open questions

Settled on 2026-12-07, each on the recommended option:

| Question | Decision | Options not taken |
|---|---|---|
| Q1: where run results go | S1: a prefix in the sandbox videos bucket | pictures bucket; a new bucket; the team's Drive folder |
| Q2: whether `beats/` is uploaded | S2: yes, all of it | results and report only; rebuild beats from the sandbox run doc on pull (no help for `--local` runs) |
| Q3: finding a case's project | S4: `rc3EvalCase` on the project, found by query; priming on the project doc | `projects.json` in S3; lookup by name with priming in S3; fixed doc IDs `eval-<case_id>` (one new priming run per case) |
| Q4: fetching private cases | S6: explicit `push-private` / `pull-private` | `run.py --include-private` into a temp folder; sync on every run; a separate prefix with its own IAM user |
| Q5: retention | S7: keep everything | delete unreferenced runs after N days; a lifecycle rule that expires only `beats/` |
| Q6: two runs on one case | S5: a lease with an expiry on the project doc | nothing (N7 already catches a clash); a warning only; one project per run |
| Q9: `.rc3_eval/notes/` and `optimizer/` | Out of scope; a follow-up issue if wanted | include optimizer runs; include notes too |

Results of the two pre-upload checks:

- **Q7: CloudFront. Settled (checked and fixed 2026-12-07).** At first a probe under `rc3-eval/` came back 200
  through the sandbox CDN domain with no credentials, while the direct S3 URL gave 403.
  - The pictures bucket was no fallback: in the sandbox it is the same bucket as the videos bucket.
  - The distribution reads the bucket through an origin access control. The bucket policy of
    `toonyz-mithril-sandbox-media` now has an explicit Deny (`Sid` `DenyCdnRc3Eval`) of `s3:GetObject` on
    `rc3-eval/*` for the `cloudfront.amazonaws.com` principal, with no `AWS:SourceArn` condition, so it covers every
    distribution. `/rc3-eval/*` was invalidated.
  - Re-check:
    - a new probe and the earlier cached one both give 403 through the CDN;
    - the direct S3 URL gives 403;
    - the eval user still reads and deletes the key;
    - other media in the bucket is still served (200).
  - This also covers #1076 S12's held-out cases. If the bucket policy is ever rewritten, this statement must be kept.
- **Q8: IAM. Settled (checked 2026-12-07).** `mithril-sandbox` can list `rc3-eval/`, and a missing key comes back
  as `NoSuchKey`, so push can tell "not stored yet" from "refused".

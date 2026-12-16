# Plan: RC3 eval outputs live on one laptop

Source: intent/1086-rc3-eval-outputs-are-local-only/intent.md, spec.md
Issue: #1086
Status: draft
Date: 2026-12-07

## Context

The eval's run folders, the case-to-project map and the private cases exist only on the machine that made them. This
plan, in `mithril-backend/scripts/rc3_eval/`, adds the following:

1. A shared store in the sandbox bucket under `rc3-eval/`. Run folders are uploaded with a manifest, and every tool
   that reads a run folder also takes a run ID (spec S1–S3, S7, S9).
2. Sandbox projects found through a field on the project, with their priming state on the project doc, instead of
   through `.rc3_eval/projects.json` (S4).
3. A lease so that two runners don't prime the same case at once (S5).
4. Push and pull commands for private cases (S6).
5. Held-out run results that go to the held-out prefix only (S8). This part lands with #1076 week 9.

No production code changes, apart from one listing helper in `app/services/s3.py`. Coding is about 3–4 days. Steps
1–8 can land at any time before #1076 week 9, and step 9 lands in that week, together with `heldout.py`.

## Files that change

| File | Change | Req |
|------|--------|-----|
| `mithril-backend/app/services/s3.py` | `list_prefixes(prefix, bucket=None)`: paginated `ListObjectsV2` with `Delimiter="/"` | T1 |
| `mithril-backend/scripts/rc3_eval/store.py` (new) | Manifest, `push_run`, `pull_run`, `resolve_run`, `list_runs`, private cases, `migrate-projects`; CLI | T1–T3, C1, P5 |
| `mithril-backend/scripts/rc3_eval/ids.py` | `new_run_id(suffix="")`: UTC timestamp plus 4 hex characters | S2 |
| `mithril-backend/scripts/rc3_eval/run.py` | New run IDs; push after the report; `NOT_UPLOADED`; `--steal-lease`; `skipped` records; `--switches-from` takes an ID | T4, S9, P6, R1 |
| `mithril-backend/scripts/rc3_eval/sandbox_client.py` | `find_project`, `ensure_project` (find, adopt, create), `rc3Eval` on the doc, `set_candidate` check, lease; state file removed | P1–P4, P6 |
| `mithril-backend/scripts/rc3_eval/local.py` | `setup_from_sandbox` through `find_project`; `resolve_setups` falls back to remote runs | R2, P4 |
| `mithril-backend/scripts/rc3_eval/rejudge.py` | Run argument through `resolve_run`; pushes `rejudge.json` | R1 |
| `mithril-backend/scripts/rc3_eval/noise.py` | Run arguments through `resolve_run` | R1 |
| `mithril-backend/scripts/rc3_eval/pairs.py` | `draw`, `grading` and `agreement` run arguments (and `--cross-version`) through `resolve_run` | R1 |
| `mithril-backend/scripts/rc3_optimizer/__main__.py` | `--switches-from` takes an ID | R1 |
| `mithril-backend/scripts/rc3_eval/heldout.py` (#1076) | `upload_run`, `upload-pending` | H2 |
| `mithril-backend/tests/test_rc3_eval_store.py` (new) | Store, manifest, resolve, projects, migration, lease, private cases | spec §5 |
| `mithril-backend/tests/test_rc3_eval_cases.py` | Widened H5 scan | H3 |
| `eval/README.md` | "Shared store" section: what goes where, `store.py` commands, offline, the second-machine setup | — |

`.rc3_eval/` (git-ignored) keeps run folders as a cache. Two new local folders appear in it, `held-out-reports/` and
`held-out-pending/`, and nothing new needs ignoring. `projects.json` is left on disk after migration and no longer
read.

## Order of work

Each step leaves the tree green. After every step, run:

```bash
.venv/bin/ruff check app scripts tests
.venv/bin/python -m pytest tests/test_rc3_eval_store.py tests/test_rc3_eval_cases.py tests/test_rc3_eval_local.py -q
```

(per memory, run them in Docker if local sqlite blocks the suite). Pure logic gets unit tests. Sandbox and S3 are
checked by the manual runs named in each step.

S3 in tests is a dict behind monkeypatched `upload_text_object`, `download_binary_object` and `list_prefixes`.
Firestore in tests is `tests/rc4_ledger_firestore.py`, which supports `where ==`, transactions and `NotFound`.

### 0. Pre-checks (manual, before step 3's first real upload)

1. **Q7, CloudFront.** With the sandbox env, upload `rc3-eval/_probe.txt` and request
   `https://<sandbox CLOUDFRONT_DOMAIN>/rc3-eval/_probe.txt`. The expected answer is 403 or 404. Delete the probe and
   record the answer in the spec's §6.
   - If the object is served, stop. Steps 1–2 can still be built, but step 3 waits for the pictures-bucket move or the
     CloudFront rule, and #1076 S12 is told.
2. **Q8, listing.** Call `list_prefixes("rc3-eval/")` from a Python shell after `_sandbox.prepare()`.
   - `AccessDenied` means asking for `s3:ListBucket` on the `rc3-eval/` prefix for `mithril-sandbox`. Steps 1–2 can
     be built without it, because their tests use the fake, but nothing can be pushed until it is granted: S3
     answers a missing key with `AccessDenied` when the caller can't list.

### 1. Store library (T1, T3, S2, S3)

1. **`s3.list_prefixes`.** Add it next to the other helpers, using `asyncio.to_thread` with the existing client
   pattern. It returns the common prefixes and the keys under them. It is the only change outside `scripts/`.
2. **`ids.new_run_id(suffix="")`**, which returns `%Y%m%dT%H%M%SZ-<4 hex>[-suffix]`. It stays free of `app`
   imports, like the rest of `ids.py`.
3. **`store.py` library.**
   - `RUNS = "rc3-eval/runs/"` and `PRIVATE = "rc3-eval/private/"`.
   - `manifest(dir)` returns `{files: {relpath: {sha256, size}}, by, at}`, where `by` is `git config user.name`.
   - `push_run(run_dir)` does the following:
     - reads the remote `manifest.json`;
     - if the remote has one and any shared file differs, raises `StoreConflict` naming the files;
     - if a file differs only in `rejudge.json`, it is allowed, and `manifest.json` is written last.
   - `pull_run(run_id)` does the following:
     - downloads into `.rc3_eval/runs/.<id>.partial/`;
     - checks every digest;
     - renames the folder to `<id>/`;
     - deletes the partial folder on any failure;
     - refuses a run without a manifest (`incomplete`).
   - `resolve_run(arg)`: an existing directory is returned as it is; otherwise the local `runs/<arg>`; otherwise
     `pull_run(arg)`.
   - `list_runs()` returns `[(id, local: bool, remote: "complete"|"incomplete"|None)]`.
   - The module calls no S3 on import. Every function takes the sandbox as already prepared, and the CLI calls
     `_sandbox.prepare(require_user=False, require_backend=False)`.
4. **Tests:**
   - `resolve_run` from a path, a cached ID and a remote ID;
   - the manifest written last, so that an interrupted push leaves the run `incomplete`;
   - a digest failure on pull leaves no folder behind;
   - the conflict on a differing file;
   - `rejudge.json` replaced;
   - `new_run_id` sorts by time.

### 2. Store CLI (T2)

1. `store.py push <id|dir>… | --pending | --all-local`, `pull <id>…`, and `list [--local] [--remote]` with sizes (S7).
   - `--pending` finds folders that contain `NOT_UPLOADED`.
   - `--all-local` pushes every folder without a remote manifest. Old IDs keep their names (spec constraint).
2. Exit codes: 0 when everything was done, 1 when anything was refused or failed, with one line per run.
3. Manual: run `push --all-local` for this machine's 6 existing runs, then `list --remote`.

### 3. `run.py` uploads (T4, S9)

1. Both modes use `new_run_id()` (with `"local"` for `--local`).
2. After `report.write`, call `push_run(out_dir)`.
   - On any exception, write `NOT_UPLOADED` (`{"error": …, "at": …}`) and print
     `not uploaded: <reason>; push later with store.py push <run_id>`.
   - The exit code doesn't change.
3. Tests: a fake S3 that raises leads to the marker and a message, `push --pending` clears the marker, and the exit
   code is unchanged.
4. Manual: run one sandbox run of `narin_ep01` and check `list --remote`.

### 4. Readers take run IDs (R1–R3)

1. `rejudge.py`: `run_dir = resolve_run(args.run_dir)`. After writing `rejudge.json`, call `push_run(run_dir)`, and
   handle a failure as in S9.
2. `noise.py`: `load_run_dir(resolve_run(d))`. The display name stays the folder name, which is the run ID.
3. `pairs.py`: `draw`, `grading` and `agreement` resolve `run_dirs` and `--cross-version`.
4. `run.py --switches-from` and `rc3_optimizer run --switches-from` resolve their argument.
5. `local.resolve_setups`, when no local folder recorded the case's switches:
   - list remote runs newest first, skipping IDs that are already local;
   - pull them one at a time until one has the case, with at most 5 pulls;
   - then fall back to `setup_from_sandbox`.
6. `measured_run_cost` is unchanged (R3).
7. Help texts: "run dir under `.rc3_eval/runs/`" becomes "run dir or run ID".
8. Tests: `resolve_setups` finds a case in a remote run and stops after 5 pulls. `noise` and `rejudge` arguments are
   covered by the step-1 `resolve_run` tests.

### 5. Projects in Firestore (P1–P5, S4)

Steps 5 and 6 land in one commit, because after it `projects.json` is no longer read.

1. **`sandbox_client.py`:**
   - `find_project(case_id)` queries `projects` where `rc3EvalCase == case_id` and `ownerId == user_id`. It returns
     `None` or the single ID, and raises `AmbiguousProjectError(ids)` when there is more than one.
   - `ensure_project(case)` returns `find_project` if it finds one. Otherwise it queries `name == "eval-<case_id>"`
     with the same owner: one match is adopted (`update({"rc3EvalCase": case_id})`), and more than one raises. With no
     match it creates the project as today, plus `rc3EvalCase`.
   - `prime(case, project_id)` reads `rc3Eval` from the project snapshot and writes `rc3Eval.priming` and
     `rc3Eval.contract_digest` with `update` by field path, instead of `entry` and `_save_state`. Writing the whole
     map would drop the step-7 lease, so the tests' fake (a subclass in `test_rc3_eval_store.py`) applies dotted
     paths as Firestore does. `prime` no longer calls `ensure_project` (done here rather than in step 7).
   - `set_candidate(project_id, name)` reads the doc and refuses unless it has `rc3EvalCase` and the eval owner. A
     missing doc keeps today's `NotFound` behaviour.
   - Remove `STATE_DIR` use for state (the constant stays for run folders), `PROJECTS_FILE`, `_load_state`,
     `_save_state` and `self.state`.
2. **`run.py` `one_case`:** `ensure_project`, then clear the candidate on that project, then `prime(case,
   project_id)`. The priming failure record takes its `project_id` from `ensure_project` (None if that failed).
3. **`local.setup_from_sandbox`:** this module runs without a backend and has no `SandboxClient`, so it uses a module
   function `find_project(db, user_id, case_id)` that the client method wraps.
   - `local` mode now needs `RC3_EVAL_USER_ID` to look up a project. When it isn't set, `setup_from_sandbox` returns
     `None` (today's behaviour without a map entry) and logs why.
4. **`store.py migrate-projects`** reads `.rc3_eval/projects.json`. For each entry whose project exists, is owned by
   the eval user and has no `rc3EvalCase`, it writes `rc3EvalCase` and `rc3Eval` from the entry. It prints
   `written`, `already set`, `missing` or `not ours` per case. Without `--yes` it only prints what it would do.
5. **Tests:**
   - find, adopt by name, create and refuse on two matches;
   - `prime` skips when `rc3Eval` matches and primes again when the text digest changed;
   - `set_candidate` refuses a project without `rc3EvalCase` or with another owner;
   - migration of every status, and a dry run that writes nothing.

### 6. Migrate this machine's projects (manual)

1. `store.py migrate-projects`, then `--yes`.
2. Run the eval on `narin_ep01` again and expect `already primed`, with no new priming run and no new project.
3. Rename `projects.json` to `projects.json.migrated`, so a stale reader would fail loudly.

### 7. Lease (P6, S5)

1. In `sandbox_client.py`, `take_lease(project_id, run_id, until)` runs in a Firestore transaction:
   - it reads `rc3Eval.lease`;
   - if the lease is live and its `run_id` differs, it raises `LeasedError(by, run_id, until)` unless `steal`;
   - otherwise it writes `{by, run_id, until}`.
   - `release_lease(project_id, run_id)` deletes the field only if the `run_id` still matches.
2. In `run.py` `one_case`, take the lease after `ensure_project` and before priming, and release it in a `finally`.
   The lease is taken inside the same job slot as priming, so a case queued for a slot doesn't use up its lease.
   - `until` = now + `TIMEOUT_SECONDS` × (repeats + 1).
   - `LeasedError` gives one record with `status: "skipped"`, `stage: "lease"` and the reason from S5.
   - `--steal-lease` passes `steal=True` and prints a warning naming the holder.
3. `report.summarise` already counts `skipped` as not scored, because it counts every status other than `scored`
   (`report.py:114`). Only the report's per-case table needs `skipped` shown with its reason.
4. `ensure_project` has to run before the lease, and priming after it. `prime` already takes a `project_id` (step 5),
   so the lease goes between the two calls in `one_case`.
5. Tests: take a lease; refuse a live lease; take over an expired one; steal; release only your own; a commit
   conflict in the fake, retried and then refused.

### 8. Private cases (C1, S6)

1. In `store.py`:
   - `push-private <case_id> [--replace]` uploads `eval/data/rc3-private/<case_id>/` with a manifest that includes
     `case_digest`. If the remote copy has a different digest, it refuses and prints both, unless `--replace`.
   - `pull-private [<case_id>…]` downloads into a partial folder, checks the file digests and the case digest, then
     renames. A local case with a different digest is left alone and reported.
   - `status` lists `local only`, `remote only`, `same` and `differs`.
   - It refuses to push a case from `eval/data/rc3/`, because committed cases stay in git.
2. Tests: push and pull keep the same digest (the intent's measurement); refuse on a mismatch; `--replace`; a pull
   that would overwrite a different local case is skipped; a committed case is refused.
3. Manual: there are no private cases yet. The first case #1076 places in `rc3-private/` is pushed as part of its
   intake. Add the step to #1076's intake checklist in `eval/README.md`.

### 9. Held-out results (H1–H3, S8; with #1076 week 9)

1. **`run.py --held-out`** (from #1076 H3):
   - `out_dir` is `<held-out tmpdir>/runs/<new_run_id("heldout")>/`;
   - after `report.write`, call `heldout.upload_run(out_dir, version)`;
   - write the totals-only report (`report.render_held_out`) to `.rc3_eval/held-out-reports/<run_id>.md`, even
     after `--show-held-out-cases`: a paid per-case report is printed once and kept under the held-out prefix only;
   - make no `push_run` call.
2. **`heldout.upload_run`** writes under `rc3-eval/held-out/v<N>/runs/<run_id>/`, using `store.manifest` (`heldout`
   imports `store`, never the other way round).
   - On failure it moves the folder to `.rc3_eval/held-out-pending/<run_id>/` before the tmpdir is removed, and prints
     how to retry.
   - `heldout.py upload-pending` retries and deletes each folder on success.
3. **H3 scan** in `test_rc3_eval_cases.py`, next to the H5 import scan:
   - no file under `scripts/` other than `heldout.py` contains `rc3-eval/held-out`;
   - `store.py`'s prefix constants are exactly `rc3-eval/runs/` and `rc3-eval/private/`.
4. Manual: in a held-out run with a fake failure, the folder appears in `held-out-pending/`; after `upload-pending` it
   appears under the held-out prefix, and nothing appears in `.rc3_eval/runs/` or `rc3-eval/runs/`.

### 10. Second machine (the intent's Measurement)

On a machine with only the repo and `.env.sandbox`:

1. `rejudge.py <baseline run ID>` works.
2. A run of a primed case creates no project and no priming run.
3. `pull-private` gives the same case digests.
4. `store.py list --remote` shows no `heldout` ID.

Record the result in the PR description, and add the "Shared store" section to `eval/README.md`.

## Risks

| Risk | Mitigation |
|---|---|
| Client text served through CloudFront | Step 0.1 before any real upload; step 3 waits on it |
| `ListBucket` missing | Step 0.2 early, and before step 3. Push needs it too: without it S3 answers a missing manifest with `AccessDenied`, so a first push can't be told from a refused one. `remote_manifest` turns that into a `StoreError` naming the permission |
| A run on the new code before migration primes every case again | Steps 5 and 6 together; adoption by name keeps the project, so the cost is at most one priming run per case |
| A teammate uses another `RC3_EVAL_USER_ID` | `find_project` matches the owner, so they would get new projects. The README names the one eval user, and `ensure_project` logs the owner it searched for when it creates a project |
| The lease outlives a crashed run | `until` expires; `--steal-lease` for the impatient |
| `rejudge.json` pushed over a teammate's | Allowed by S2. The last re-judge wins, and its manifest records who wrote it |
| `heldout.py` slips past week 9 | Steps 1–8 don't depend on it; step 9 lands with whichever comes later |

## Rejected alternatives

See the spec's §6 table: `projects.json` in S3, lookup by name with priming in S3, fixed project IDs, beats rebuilt
from run docs, `--include-private` on `run.py`, retention rules, warning-only concurrency, and `index.json` or a
Firestore collection for listing.

# The shared mutation tool: Python engine (X-E, stage 1)

The owner's decision X-E (2026-11-27) replaces about 20 one-off mutation scripts with one guarded tool. Stage 1 is the
Python engine. The TypeScript engine (stage 2) and the Firestore rules engine (stage 3) come later, each on the owner's
own authorization.

**Version:** 1.3.0 (`__init__.py`): 1.3.0 narrows the diff scope to class members and counts an import-breaking
mutant as killed (above). **Status:** built, with its own tests and acceptance evidence. The first independent review (2026-11-28) was NOT
READY; version 1.1.0 remediates its findings and waits for re-review. Until a review passes (assurance A), the tool
must not be used as phase-gate evidence.

## What it guarantees

| X-E safety requirement | How |
|---|---|
| 1. Always mutate a `git archive` copy, never the worktree | `sandbox.make_copy`: `git archive <commit> -- mithril-backend` into a scratch folder that must be outside every checkout; overlay files are copied in only when named |
| 2. SHA-256 before and after | The archive's member hashes must equal the extracted copy, and every file's git blob id must equal the commit's; a mismatch refuses the copy. The module is restored and hash-checked after every run. After every run, a quick snapshot (size, mtime) of the whole copy must be unchanged, or the campaign aborts at once. At the end: the full copy manifest, and the worktree (HEAD, status, every tracked and untracked file, and all of `app/`, `tests/`, `scripts/` including ignored files). **A changed copy or worktree makes the result `unverified` (exit 4), never `complete`** |
| 3. Process-group isolation, memory caps, timeouts | `guard.run_guarded`:<br>• a new session for every run; the group's RSS is polled every 0.1 s; SIGKILL to the group past 1,536 MB or 60 s (defaults); processes left in the group are killed and reported;<br>• **the group is killed on every way out**, an interrupt included;<br>• the test runs under a launcher that kills its group when the tool dies (parent-death watch, 0.2 s), after `2 × timeout + 10` s whatever happens, and under a kernel `RLIMIT_CPU` |
| 4. A guard termination records its reason | `by: guard:timeout` or `guard:memory cap` on the mutant; `guard.kills` in the evidence |
| 5. The heavy-test lock and concurrency policy | `machine.wait_until_quiet` **without** the lock, then `machine.HeavyLock` (`~/.mithril/heavy-test.lock`, flock), then one recheck; if busy, the lock is released and the tool queues again. Lock waiters, shells and small utilities are not counted as heavy. The whole wait is bounded (`--max-wait`, default 3600 s). At most 4 copies (`--jobs`). A non-default lock path or gate setting is marked NON-STANDARD in the evidence |
| 6. The critical-module inventory stays explicit | The tool reads a target spec. It never decides what is critical. Acceptance specs are not inventory entries |
| 7. Never classify a survivor as equivalent automatically | Survivors are `unclassified` unless a person's register entry covers them. The tool never writes or proposes an entry. A run is killed only by exit 1 (tests), by exit 2 whose output shows a collection error, by exit 4 whose output shows pytest's `ImportError while loading conftest` (an **import error**, below), or by the guard. Any other exit is an infrastructure result: a signal from outside (SIGKILL included), a launcher backstop, the launcher's own error (125), an interrupted pytest (exit 2 without a collection error), pytest 3/5, or exit 4 without that line (a usage error). It is re-run once, a second one aborts the campaign, and it is never cached. Each mutant's pytest summary line is kept |
| 8. Every survivor fixed or explained; the reviewer checks new entries | `register.py` reads entries that have a reason and a checker. An entry goes stale when its scope's code changes. The evidence pins the register (SHA-256, committed / modified / untracked) and lists the survivors it covers |
| 9. Existing critical coverage unchanged | The tool changes no test and no module. It only reads them in a copy |
| 10. D3 can consume the evidence | `evidence.json`, schema `mithril-mutation-evidence/v1` |

**A mutant that breaks the import (1.3.0).** When a conftest imports the mutated module (`tests/conftest.py` imports
`app.models.job`), a mutant that makes the module fail at import (target `pd6-job-model`: a renamed pydantic validator
field) makes pytest exit 4 with `ImportError while loading conftest`. Every mutant runs only after the unparsed original
passed the same command in the same copy, so the mutant caused it: it is **killed**, `by: import error`, counted in
`killed_by_import_error`, listed in `summary.txt` as `killed: import error`, and marked `(by import error)` in
`run-output.txt`. Like a collection error, it shows nothing about the tests. A baseline that fails (an import error
included) still aborts the campaign (exit 3). Up to 1.2.0 such a mutant was an infrastructure result and aborted the
whole campaign.

**Diff scope (1.3.0).** `--scope diff` mutates only the sites whose part of the module changed since `--since`. The
target's `diff_granularity` sets the parts (`scope.py`):

- `member` (the default): a site inside a function body goes with its function (the whole function, as before); any
  other site goes with the class member or module statement that holds it: a field (`Job.status`), a method's
  decorators and defaults (with the method), a class header (`class Job`), a compound statement (`Job.<If 0>`), a
  module constant (`MAX_RETRIES`). One changed field annotation selects that field only.
- `module` (tool 1.2.0 and before): each function, plus one `<module>` scope holding every class body, decorator,
  default and module-level line. One changed line there selects every site outside a function body (on
  `app/models/job.py`, 884 of 1,030 sites for a four-line change). A target that wants this sets
  `diff_granularity = "module"`.

The evidence records `mode.diff.granularity`, the changed parts, and each diff mutant's `block`. The cache and the
equivalence register still key on each site's `scope`, so neither changes.

**Cache policy (i):**
- The cache is used only with `--cache-dir`, and only for `--scope diff`, or for `--scope full --rerun-after-remediation`.
- `--phase-end` refuses a cache: phase-end campaigns always run fresh.
- The key covers everything listed in `cache.py`.
- Guard kills are never cached.

## Use

From `mithril-backend`, with the shared test venv, and always with `-B`, so the tool writes no bytecode into the
worktree:

```bash
python -B -m scripts.mutation run --target <spec.toml> --commit <sha> --out <evidence dir> --work-dir <scratch dir> [--phase-end | --scope diff --since <base> [--cache-dir <dir>] | --rerun-after-remediation --cache-dir <dir>] [--jobs 1-4] [--overlay-root <worktree> --overlay <path> ...]
```

```bash
python -B -m scripts.mutation sites <file.py> [--target <spec.toml>] [--labels]
```

```bash
python -B -m scripts.mutation compare --evidence <evidence.json> --historical <results.json> [--historical-output <run-output.txt>]
```

- The evidence folder must be outside the checkout, or git-ignored in it, and not under `app/`, `tests/` or `scripts/`.
- `--work-dir` must be outside every checkout.
- Exit 0: `complete`, and every integrity check held. Survivors are a result, read them.
- Exit 2: a usage or policy error; nothing ran.
- Exit 3: `aborted`, with `abort_reason` in the evidence.
- Exit 4: `unverified`: a copy or a checked worktree changed. **Not usable as evidence.**

Mutants run in the environment profile `hermetic-v2`. It is an allowlist: `HOME`, `PATH`, `USER`, `LOGNAME`, `SHELL`,
`LANG`, `TZ`, `LC_*`, plus the tool's own settings. Its SHA-256 is part of the cache key.

A target spec is shown in `target.py` (its optional `diff_granularity` is `member` or `module`). The acceptance target
`acceptance/m1_5_import.toml` is an example.

## Operators (`py-ast-v1`)

These are the operators of M1-5's `full_undo_m15.py`, mutant for mutant (`operators.py`). Acceptance A0 checks this
on M1-5's module: the same 1,075 sites in the same order, and identical mutated source for every one.

## The TypeScript engine (X-E stage 2)

`ts_campaign.py` and `ts_target.py` run TypeScript (vitest) campaigns with the same guarantees, in place of the
one-off scripts that changed files **in place** in a live worktree (for example R-1's `r1_mutation_guarded.py`).

| Requirement | How |
|---|---|
| A `git archive` copy, checked by SHA-256 | `sandbox.make_copy` of the target's `paths` (archive hashes, then git blob ids). The mutated files are restored and SHA-256 checked after every run; every other file of the copy must keep its size and mtime; the full manifest is checked at the end |
| Packages without touching anyone's checkout | The copy gets its own `node_modules` **folder** with one symlink per entry of a source `node_modules` (default: the checkout's), except `.vite`, `.vitest`, `.cache` and a nested `node_modules` self-link. Vitest's cache is therefore created inside the copy. The source's versions must equal the copy's `package-lock.json` (only `optional` entries may be missing). The source's top-level entries and caches are snapshotted before and after: a change makes the result `unverified` |
| Guarded runs | `guard.run_guarded`, the same as the Python engine: own process group, memory cap, timeout, launcher backstops, the reason recorded |
| Lock and workers | The shared lock tool, in the stage-1 classes: `--phase-end` is exclusive, anything else shared. One worker limit, in any form (`--maxWorkers=N`, `--maxWorkers N`, `--max-workers…`), a whole number: at most 4 in the exclusive class (`--maxWorkers=4` is added when the target gives none) and at most 2 in the shared class (which must give it). Other pool options are refused |
| Survivors never classified | Mutants are **declared** in the target (exact text replacements; each `old` text must occur once in the commit, or its `occurrence` is named). A surviving mutant is `unclassified`. Nothing is generated, cached or called equivalent |
| Outcomes | exit 1 with a failing test: killed by the tests; exit 1 where a test file failed to load (`FAIL <file> [ <file> ]`), no test failed, or fewer tests ran than in the baseline: killed by a **load error** (`collection`), counted apart and named in `summary.txt`, because it shows nothing about the tests; exit 0: survived; a guard termination: killed with its reason; anything else: an infrastructure result, run once more, and a second one aborts |
| Evidence | `mithril-mutation-evidence/v1` with `engine: typescript`, the same files as the Python engine, so D3's `mutation` step reads it |

```bash
python -B -m scripts.mutation run-ts --target <spec.toml> --commit <sha> --out <evidence dir> --work-dir <scratch dir> [--phase-end] [--node-modules <dir>] [--max-wait 21600]
```

```bash
python -B -m scripts.mutation compare-ts --evidence <evidence.json> --historical <results.json>
```

The exit codes are those of `run`. A target spec is shown in `ts_target.py`; the acceptance target
`acceptance/r1_video_routes.toml` holds R-1's 32 historical mutants word for word.

## Tests

The tool's own tests are not part of the backend suite (`testpaths = ["tests"]`):

```bash
python -B -m pytest scripts/mutation/tests -q -p no:cacheprovider -m "not slow"
```

```bash
python -B -m pytest scripts/mutation/tests -q -p no:cacheprovider -m slow
```

The slow tests run toy campaigns, a few seconds each.

## Acceptance (assurance A)

`acceptance/run.py` runs A0–A4 through the command line. Its docstring lists what each step proves. The evidence of
the first run is in `docs/audit/test-tooling-2026-11-27/` of the worktree where it ran (git-ignored).

## Known limits

- Memory is sampled, not capped by the kernel: macOS does not enforce `RLIMIT_AS`. A run that allocates faster than
  the free memory allows within one 0.1 s poll can overshoot the cap before it is killed. RSS also misses compressed
  and swapped memory. A test process that calls `setsid` leaves the group (only `RLIMIT_CPU` still bounds it).
- The quiet gate checks only before a campaign. A heavy run that another session starts later is not seen. The lock
  file only helps between sessions that take it. TH-1 condition 2 (count only locked jobs, plus the load) replaces
  the process scan once the shared lock tool exists (D3).
- TypeScript engine: one copy at a time (no `--jobs`); mutants are declared by hand, no operator generates them;
  the outcome rule reads vitest's `FAIL` lines; the source `node_modules` is trusted once its versions match the
  lockfile (its files are not hashed).
- The import closure that keys the cache is static: a dynamic import (`importlib.import_module(name)`) is not followed.
  The tests' whole helper and fixture tree is keyed anyway.

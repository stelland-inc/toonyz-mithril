# The local phase-gate runner, the failing-ID comparator, and the shared lock tool (X-D D3, TH-1, TH-2)

The owner approved X-D D3 on 2026-11-27, TH-1 (b) and TH-2 (b) as design on 2026-11-28, and building them on
2026-11-28 ("Ya, mulai D3"). **Status:** built, with its own tests. Its acceptance and independent review come
before it is used as phase-gate evidence. D1 (CI after a push) is separate and not built here.

**D3 is the local pre-push phase gate. D1 is independent confirmation after a push.** D1 never replaces this gate,
an independent review or the owner's approval.

## Pieces

| File | What it is |
|---|---|
| `failing_ids.py` | **The comparator.** Standard library only and Python 3.11+, so CI's `backend-heavy.yml` (D1) can run the same file. JUnit XML (`-o junit_family=xunit1`) plus the exit code, against the known-failure list and, optionally, the base. A new failure fails. A known failure that passes again is reported for the owner. **It never edits the list.** Exit 0 needs a passed test and no failure; exit 1 needs failures that match the report's counts; any other exit is an infrastructure error |
| `known_failures.txt` | The known-failure list (D3-a: the three IDs of `integration`). Only a person changes it |
| `lock.py` | **The shared lock tool (TH-1 (b)):** classes free, shared and exclusive; writer priority; compatible with the older tools' `flock` on `~/.mithril/heavy-test.lock`; the quiet check counts the load plus unlocked exclusive-class jobs (D3-b, transitional), never a process that holds or waits for any file of the lock folder (review H-1); `heavy-test.lock` is never held while waiting for quiet, but a waiting exclusive job keeps `heavy-test.intent`, so no new shared job starts meanwhile (TH-1 (b); D3-F2). Command line: `python -B -m scripts.phase_gate.lock run --class shared --purpose "…" --log out.txt -- <command>`, and `… lock status` |
| `runner.py` | **The phase-gate runner.** Steps:<br>• `full`: 3.12, `-n 4`, seeds 0, 1 and 12345;<br>• `py311`: the container, **sharded**. One process of the whole suite does not fit in 2 GB, so `--py311-shards` parts (default 4) each run in a fresh container under the same cap, one after another, and every file of `py311_solo_files.txt` then runs as a part of its own, always in one process; their reports are merged and judged once, and each part's peak memory and heaviest files are in the evidence. TH-2's `--py311-measure` compares one process with `-n 2` per part;<br>• `emulator`: JDK 21, one process; a skip fails the step;<br>• `mutation`: checks the phase-end campaigns' evidence and lists the survivors.<br>Every heavy step is one exclusive lock. It stops on infrastructure errors and records every failing ID |
| `py311_solo_files.txt` | Test files the 3.11 step runs **alone**, each in a fresh container of its own under the same 2 CPU / 2 GB cap (coordinator decision CD-1, 2026-11-29: keep the cap, fit by smaller parts). Each line names its measurement. Only a person changes it. A file that cannot fit in 2 GB even alone is never listed: the gate stops and the owner decides |
| `py311_rss_plugin.py` | A standard-library pytest plugin mounted read-only into every 3.11 part. It records each test file's memory (resident size and high-water mark) as JSON lines, flushed at once, so a part killed by the cap names the file that was running. It changes no test or result. The lines are kept as `<run>-shard<k>.rss.jsonl` in the evidence |
| `py311_packages.sha256` | The test packages mounted read-only into the 3.11 container, checked before every run. With TH-2, xdist and execnet are included |

## Use

From `mithril-backend` of a worktree, with the shared test venv:

```bash
python -B -m scripts.phase_gate.runner --head <phase tip> --base <base commit> --out <evidence dir> --work-dir ~/.cache/mithril-gate/<name> --base-store ~/.cache/mithril-gate/base-store [--steps full,py311,emulator,mutation] [--mutation-evidence <evidence.json> ...] [--py311-measure]
```

- `--work-dir` must be outside every worktree. With the `py311` step it must also be under the home folder: Colima's
  Docker VM sees only the home folder.
- The gate tests **committed** code only (`git archive` of the head, the whole repository, because some tests read
  `../src`). Uncommitted work is not a phase result.
- Exit codes (review XD-D3 M-1, M-2):
  - 0 **PASS: a complete phase gate passed**: seeds 0, 1 and 12345; every step (`full`, `py311`, `emulator`,
    `mutation`) ran; the emulator step found its test files; mutation evidence was given, or
    `--no-critical-module-changed "<reason>"` was declared (recorded); the 3.11 parts held as many testcases as the
    3.12 run; and the gate's rules (`known_failures.txt`, `py311_solo_files.txt`, `py311_packages.sha256`) and its
    own code (`scripts/phase_gate`, `scripts/mutation`) are committed, unchanged at the tool checkout's `HEAD`;
  - 1 fail (a new failure, a skipped emulator test, or rejected mutation evidence);
  - 2 an infrastructure error, bad input, a crash, or the gate stopped;
  - 4 **PARTIAL:** every step that ran passed, but the run is not a complete phase gate. `summary.txt` lists each
    reason (`NOT COMPLETE: …`) and so does `evidence.json` (`incomplete_reasons`). A partial run is never phase-gate
    evidence.
- The comparator (`failing_ids.py`) exits 0, 1 or 2; every bad input or crash is 2, never 1.
- Evidence: `evidence.json` (`phase-gate-evidence/v2`: `verdict` is the gate result; `steps_verdict` is the steps'
  own result; `rules` records the committed state of the gate's rules and code), `summary.txt`, and per run its log,
  JUnit XML and comparison.
- The runner never touches the live Docker stack:
  - only `docker run --rm --pull never` of the existing image, under the name `mithril-gate-…`;
  - containers left by an earlier gate stop the next one until a person removes them;
  - it never pulls, builds, installs or downloads anything.

## Known limits

- A heavy run that a session starts without the lock, after the quiet check, is not seen.
- If the runner is killed with SIGKILL during the 3.11 step, its container runs on until its suite ends. The next gate
  refuses to start until it is removed.
- The Python 3.11 container's own environment comes from the image; it is recorded, not controlled.
- Whether the emulator tests must also run under 3.11 is open (DP-4).
- Open review Lows (XD-D3 round 1, for the phase-end assessment): one head copy serves every step and is checked only
  when made (L-2); the base-store key leaves out the venv's distributions hash (L-3); the lock CLI caps a shared job's
  memory but not its process count (L-4); the lock CLI's exit 3 means both a lock timeout and a child's exit 3, and
  `--evidence` is not written when the guard raises (L-5); older lock scripts take no intent lock, so overlapping
  shared jobs can delay their exclusive requests (L-7); a known-failure ID with a space cannot be listed (L-8).
  L-1 (3.11 testcase total against 3.12's) and L-6 (`lock status` shows the intent lock's users) are fixed.
- Re-review Lows (round 2, for the phase-end assessment): no unit test drives `Gate.run()` to a real `pass`; the first
  complete real gate covers it (N-1); `--no-critical-module-changed` accepts any text: it is a recorded human
  declaration, which each phase's independent reviewer checks against the diff (N-2); an explicit
  `--emulator-tests` subset counts as complete, only an empty set is caught, and the evidence lists the files (N-3).

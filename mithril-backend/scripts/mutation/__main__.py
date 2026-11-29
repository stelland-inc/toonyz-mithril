"""Command line of the mutation tool. Run from ``mithril-backend`` with ``python -B -m scripts.mutation <command>``.

Commands:

- ``run``: one guarded campaign in a ``git archive`` copy. It always waits for a quiet machine and takes the heavy-test
  lock; no option skips either. Options can change their settings (lock path, gate samples, interval and load), and
  the evidence and summary then mark the run NON-STANDARD (review L-1);
- ``sites``: list the mutants of a Python file (nothing runs);
- ``compare``: compare a campaign's evidence with a historical ``full_undo_m15.py`` result, mutant by mutant;
- ``run-ts``: one guarded TypeScript campaign (X-E stage 2, ``ts_campaign.py``): declared mutants, vitest, a
  ``git archive`` copy with its own package links; the same lock, guard, integrity checks and exit codes as ``run``;
- ``compare-ts``: compare a TypeScript campaign with a historical one-off script's results JSON, by label.

Exit codes:
- 0: the campaign completed and every integrity check held. Survivors are a result, not an error.
- 2: a usage or cache-policy error; nothing ran.
- 3: the campaign was aborted (guard, copy, integrity or infrastructure error, a timeout waiting for the machine, or an
  interruption); the evidence says why.
- 4: the results were computed but a copy or a checked worktree changed: ``unverified``, not usable as evidence.
"""

from __future__ import annotations

import argparse
import ast
import json
import subprocess
import sys
from pathlib import Path

from .cache import CachePolicyError
from .campaign import CampaignError, Options, run_campaign
from .evidence import compare_historical
from .machine import DEFAULT_LOCK, QuietConfig
from .operators import sites
from .target import TargetError, load_target


def _toplevel() -> Path:
    out = subprocess.run(["git", "--no-optional-locks", "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=True)
    return Path(out.stdout.strip())


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    p = argparse.ArgumentParser(prog="python -B -m scripts.mutation", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)

    r = sub.add_parser("run", help="run one guarded campaign")
    r.add_argument("--target", required=True, help="target spec (TOML)")
    r.add_argument("--commit", required=True, help="the commit to archive and mutate")
    r.add_argument("--repo", type=Path, default=None, help="a checkout holding the commit (default: this one)")
    r.add_argument("--out", type=Path, required=True, help="evidence folder (outside the tree, or git-ignored)")
    r.add_argument("--work-dir", type=Path, required=True, help="scratch folder for the copies, outside every worktree")
    r.add_argument("--scope", choices=("full", "diff"), default="full")
    r.add_argument("--since", help="base commit of a diff-scoped campaign")
    r.add_argument("--phase-end", action="store_true", help="a phase-end full campaign: always fresh, never cached")
    r.add_argument("--rerun-after-remediation", action="store_true",
                   help="a re-run after remediation (allows the cache for a full campaign)")
    r.add_argument("--cache-dir", type=Path, help="use and fill this cache (cache policy (i) applies)")
    r.add_argument("--jobs", type=int, default=1, help="parallel copies, 1 to 4 (default 1)")
    r.add_argument("--python", default=sys.executable, help="the interpreter that runs the tests (default: this one)")
    r.add_argument("--overlay-root", type=Path, help="where overlay files are read from")
    r.add_argument("--overlay", action="append", default=[], help="a file (from the repository root) laid over the "
                                                                  "archive, SHA-256 checked; repeatable")
    r.add_argument("--worktree-check", type=Path, action="append", default=None,
                   help="a worktree proven unchanged (default: this checkout); repeatable")
    r.add_argument("--keep-copies", action="store_true", help="keep the copies after the campaign")
    r.add_argument("--lock-path", type=Path, default=DEFAULT_LOCK)
    r.add_argument("--quiet-samples", type=int, default=6)
    r.add_argument("--quiet-interval", type=float, default=10.0)
    r.add_argument("--quiet-max-load", type=float, default=4.0)
    r.add_argument("--max-wait", type=float, default=3600.0,
                   help="give up (exit 3) when the machine is not quiet with the lock free within this many seconds")

    s = sub.add_parser("sites", help="list the mutants of a file")
    s.add_argument("file", type=Path)
    s.add_argument("--target", help="target spec, for its message calls")
    s.add_argument("--labels", action="store_true", help="print only 'kind: detail' lines")

    c = sub.add_parser("compare", help="compare a campaign with a historical full_undo_m15.py result")
    c.add_argument("--evidence", type=Path, required=True)
    c.add_argument("--historical", type=Path, required=True, help="the historical results.json")
    c.add_argument("--historical-output", type=Path, help="the historical run-output.txt")
    c.add_argument("--out", type=Path, help="write the comparison here (JSON)")

    rt = sub.add_parser("run-ts", help="run one guarded TypeScript (vitest) campaign")
    rt.add_argument("--target", required=True, help="TypeScript target spec (TOML, engine = \"typescript\")")
    rt.add_argument("--commit", required=True)
    rt.add_argument("--repo", type=Path, default=None, help="a checkout holding the commit (default: this one)")
    rt.add_argument("--out", type=Path, required=True, help="evidence folder (outside the tree, or git-ignored)")
    rt.add_argument("--work-dir", type=Path, required=True, help="scratch folder for the copy, outside every worktree")
    rt.add_argument("--node-modules", type=Path, help="the installed packages to link (default: <checkout>/node_modules)")
    rt.add_argument("--node", help="the node executable (default: node on PATH)")
    rt.add_argument("--phase-end", action="store_true", help="a phase-end campaign: exclusive class")
    rt.add_argument("--worktree-check", type=Path, action="append", default=None)
    rt.add_argument("--keep-copies", action="store_true")
    rt.add_argument("--lock-path", type=Path, default=DEFAULT_LOCK)
    rt.add_argument("--quiet-samples", type=int, default=6)
    rt.add_argument("--quiet-interval", type=float, default=10.0)
    rt.add_argument("--quiet-max-load", type=float, default=4.0)
    rt.add_argument("--max-wait", type=float, default=3600.0)

    ct = sub.add_parser("compare-ts", help="compare a TypeScript campaign with a historical results JSON")
    ct.add_argument("--evidence", type=Path, required=True)
    ct.add_argument("--historical", type=Path, required=True)
    ct.add_argument("--out", type=Path)

    a = p.parse_args(argv)
    if a.command == "compare-ts":
        from .ts_campaign import compare_ts_historical
        result = compare_ts_historical(json.loads(a.evidence.read_text(encoding="utf-8")), a.historical)
        text = json.dumps(result, indent=1)
        if a.out:
            a.out.write_text(text + "\n", encoding="utf-8")
        print(text)
        return 0 if result["identical"] else 1
    if a.command == "run-ts":
        from .ts_campaign import TsOptions, run_ts_campaign
        from .ts_target import load_ts_target
        try:
            try:
                here = _toplevel()
            except subprocess.CalledProcessError:
                if a.repo is None:
                    raise CampaignError("run this from inside a git checkout, or give --repo") from None
                here = a.repo
            repo = a.repo or here
            evidence = run_ts_campaign(TsOptions(
                repo=repo, commit=a.commit, target=load_ts_target(a.target), out_dir=a.out, work_dir=a.work_dir,
                node_modules=a.node_modules, node=a.node, phase_end=a.phase_end,
                worktree_checks=tuple(a.worktree_check or [here]), lock_path=a.lock_path,
                quiet=QuietConfig(samples=a.quiet_samples, interval_s=a.quiet_interval,
                                  max_load=a.quiet_max_load, lock_path=a.lock_path),
                max_wait_s=a.max_wait, keep_copies=a.keep_copies, argv=("python", "-m", "scripts.mutation", *argv)))
        except (CampaignError, TargetError) as err:
            print(f"error: {err}", file=sys.stderr)
            return 2
        return {"complete": 0, "unverified": 4}.get(evidence["result"], 3)
    if a.command == "sites":
        calls = load_target(a.target).message_calls if a.target else ()
        for site in sites(ast.parse(a.file.read_text(encoding="utf-8")), calls):
            print(site.label if a.labels else json.dumps(site.__dict__))
        return 0
    if a.command == "compare":
        result = compare_historical(json.loads(a.evidence.read_text(encoding="utf-8")), a.historical,
                                    a.historical_output)
        text = json.dumps(result, indent=1)
        if a.out:
            a.out.write_text(text + "\n", encoding="utf-8")
        print(text)
        return 0 if result["identical"] else 1

    try:
        try:
            here = _toplevel()
        except subprocess.CalledProcessError:
            raise CampaignError("run this from inside a git checkout (mithril-backend of a worktree)") from None
        opts = Options(
            repo=a.repo or here, commit=a.commit, target=load_target(a.target), out_dir=a.out, work_dir=a.work_dir,
            scope=a.scope, since=a.since, phase_end=a.phase_end, rerun_after_remediation=a.rerun_after_remediation,
            cache_dir=a.cache_dir, jobs=a.jobs, python=a.python, overlay_root=a.overlay_root,
            overlays=tuple(a.overlay), worktree_checks=tuple(a.worktree_check or [here]), lock_path=a.lock_path,
            quiet=QuietConfig(samples=a.quiet_samples, interval_s=a.quiet_interval, max_load=a.quiet_max_load,
                              lock_path=a.lock_path),
            max_wait_s=a.max_wait, keep_copies=a.keep_copies, argv=("python", "-m", "scripts.mutation", *argv))
        evidence = run_campaign(opts)
    except (CachePolicyError, CampaignError, TargetError) as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    return {"complete": 0, "unverified": 4}.get(evidence["result"], 3)


if __name__ == "__main__":
    raise SystemExit(main())

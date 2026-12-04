"""X-E stage 1 acceptance (assurance A, 2026-11-27): the Python engine's acceptance tests, through its command line.

- **A0** the operators are M1-5's: ``full_undo_m15.py``'s ``sites`` and ``mutate`` and this tool's give the same 1,075
  sites and the same mutated source for every one, on ``git show f0004be8:.../rc3_step3_import.py``. Nothing runs.
- **A1** reproduce M1-5's recorded campaign: ``run --phase-end`` (fresh) on ``git archive f0004be8``, one copy; the
  result must equal the historical ``results.json`` and ``run-output.txt`` mutant by mutant (1,039 of 1,075 killed,
  36 survived, 0 not written). **A1b** the same with four copies. Heavy: about 15 and 5 minutes.
- **A2** the guard terminates an endless-loop mutant (timeout) and a memory-growing mutant (memory cap), with the reason
  recorded and no process left, on a toy repository.
- **A3** the cache: on a toy repository, a cached diff-scoped campaign hits only while nothing relevant changed;
  changing the selected test file, a fixture, a helper, ``conftest.py``, an imported module, a dependency file or the
  module itself makes every affected entry miss; an unselected test file does not; guard kills are never cached; the
  policy refuses a cache for a phase-end campaign and for a full campaign that is not a re-run after remediation.
- **A4** the worktree (and the main checkout, read only) are unchanged: before and after the whole acceptance, and in
  every campaign's own check.

Every campaign takes the heavy-test lock and passes the quiet gate (the toy campaigns with a short gate: they are
light). Run from ``mithril-backend``::

    python -B -m scripts.mutation.acceptance.run --evidence-dir DIR --work-dir SCRATCH \\
        --legacy-operators .../full_undo_m15.py --historical-results .../results.json \\
        --historical-output .../run-output.txt [--main-checkout PATH] [--steps a0,a1,a1b,a2,a3]
"""

from __future__ import annotations

import argparse
import ast
import importlib.util
import json
import subprocess
import sys
import time
from pathlib import Path

from scripts.mutation.campaign import DEEP_PATHS
from scripts.mutation.evidence import compare_historical
from scripts.mutation.operators import MessageCall, mutate, sites
from scripts.mutation.sandbox import same_state, sha256_bytes, sha256_file, show_file, worktree_state
from scripts.mutation.tests import toyrepo

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parents[2]
WORKTREE = BACKEND.parent
M15_COMMIT = "f0004be8"
M15_MODULE = "mithril-backend/app/core/rc3_step3_import.py"
M15_MODULE_SHA = "c002fc8b322ba26e637dd93a0b5284b3e40a51e0c14b120e880418f80519f67c"
M15_TESTS_SHA = "75f3b3cd5e4f624882f63d3e8218c47cdfd3a319088968470553c9125f4f4c2f"
EXPECTED = {"mutants": 1075, "killed": 1039, "survived": 36, "not_written": 0}
TOY_GATE = ["--quiet-samples", "1", "--quiet-interval", "1"]


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def cli(args: list[str], log_path: Path) -> dict:
    cmd = [sys.executable, "-B", "-m", "scripts.mutation", *map(str, args)]
    started = time.monotonic()
    with open(log_path, "w", encoding="utf-8") as fh:
        code = subprocess.run(cmd, cwd=BACKEND, stdout=fh, stderr=subprocess.STDOUT, check=False).returncode
    return {"command": cmd, "exit": code, "seconds": round(time.monotonic() - started, 1), "log": str(log_path)}


def load(out: Path) -> dict:
    return json.loads((out / "evidence.json").read_text(encoding="utf-8"))


def a0(ev: Path, legacy: Path) -> dict:
    spec = importlib.util.spec_from_file_location("legacy_full_undo_m15", legacy)
    U = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(U)
    src = show_file(WORKTREE, M15_COMMIT, M15_MODULE)
    tree = ast.parse(src.decode("utf-8"))
    old = U.sites(tree)
    new = sites(tree, [MessageCall("ImportRefused", 2, 1)])
    same_sites = [(k, i, d) for k, i, d in old] == [(s.kind, s.index, s.detail) for s in new]
    same_sources = sum(U.mutate(tree, k, i, d) == mutate(tree, s) for (k, i, d), s in zip(old, new))
    r = {"legacy_operators": str(legacy), "legacy_sha256": sha256_file(legacy), "module_sha256": sha256_bytes(src),
         "legacy_sites": len(old), "new_sites": len(new), "same_sites_in_order": same_sites,
         "identical_mutated_sources": same_sources}
    r["pass"] = (r["module_sha256"] == M15_MODULE_SHA and same_sites and len(new) == EXPECTED["mutants"]
                 and same_sources == len(new))
    (ev / "a0").mkdir(parents=True, exist_ok=True)
    (ev / "a0" / "parity.json").write_text(json.dumps(r, indent=1) + "\n", encoding="utf-8")
    return r


def a1(ev: Path, work: Path, name: str, jobs: int, results: Path, output: Path, checks: list[Path]) -> dict:
    out = ev / name
    args = ["run", "--target", HERE / "m1_5_import.toml", "--commit", M15_COMMIT, "--out", out, "--work-dir", work,
            "--phase-end", "--jobs", jobs]
    for c in checks:
        args += ["--worktree-check", c]
    run = cli(args, ev / f"{name}.cli.txt")
    e = load(out)
    cmp = compare_historical(e, results, output)
    (out / "compare-historical.json").write_text(json.dumps(cmp, indent=1) + "\n", encoding="utf-8")
    c = e.get("counts", {})
    r = {"cli": run, "result": e["result"], "abort_reason": e.get("abort_reason"), "counts": c,
         "tests_sha256": e["target"].get("tests_sha256"), "module_sha256": e["target"].get("module_sha256"),
         "guard_kills": len(e["guard"].get("kills", [])), "baseline": e["guard"].get("baseline_run"),
         "copies_unchanged": e["source"].get("copies_unchanged"),
         "worktrees_unchanged": [w["unchanged"] for w in e["worktrees"]], "comparison": cmp,
         "seconds": e["seconds"], "lock": e["machine"].get("lock"), "quiet_gate": e["machine"].get("quiet_gate")}
    r["pass"] = (run["exit"] == 0 and e["result"] == "complete" and cmp["identical"]
                 and r["module_sha256"] == M15_MODULE_SHA
                 and (r["tests_sha256"] or {}).get("tests/test_rc3_step3_import.py") == M15_TESTS_SHA
                 and {"mutants": c.get("sites"), "killed": c.get("killed"), "survived": c.get("survived"),
                      "not_written": c.get("not_written")} == EXPECTED
                 and r["copies_unchanged"] is True and all(r["worktrees_unchanged"]))
    return r


def _toy(work: Path, name: str) -> tuple[Path, Path, str]:
    root = work / name
    root.mkdir(parents=True)
    repo, head = toyrepo.make_repo(root)
    return root, repo, head


def a2(ev: Path, work: Path) -> dict:
    root, repo, head = _toy(work, "a2-toy")
    specs = {"calc": toyrepo.target_file(root, timeout=8, name="calc"),
             "grow": toyrepo.target_file(root, mem=150, timeout=20, module="app/grow.py", tests="tests/test_grow.py",
                                         name="grow")}
    out: dict = {}
    (ev / "a2").mkdir(parents=True, exist_ok=True)
    for name, spec in specs.items():
        o = ev / "a2" / name
        run = cli(["run", "--target", spec, "--repo", repo, "--commit", head, "--out", o, "--work-dir",
                   work / "a2-copies", "--worktree-check", repo, "--worktree-check", WORKTREE, *TOY_GATE],
                  ev / "a2" / f"{name}.cli.txt")
        e = load(o)
        loops = [m for m in e["mutants"] if m["label"].endswith("While test -> True")]
        out[name] = {"cli": run, "result": e["result"], "kills": e["guard"].get("kills"),
                     "loop_mutant": loops[0] if loops else None, "counts": e.get("counts"),
                     "leftover_processes_killed": e["guard"].get("leftover_processes_killed"),
                     "worktrees_unchanged": [w["unchanged"] for w in e["worktrees"]]}
    ps = subprocess.run(["ps", "-A", "-ww", "-o", "command="], capture_output=True, text=True).stdout
    left = [line for line in ps.splitlines() if "tests/test_calc.py" in line or "tests/test_grow.py" in line]
    calc, grow = out["calc"], out["grow"]
    r = {"campaigns": out, "processes_left_after": left}
    r["pass"] = (calc["result"] == grow["result"] == "complete" and not left
                 and calc["loop_mutant"] and calc["loop_mutant"]["by"] == "guard:timeout"
                 and calc["loop_mutant"]["seconds"] >= 8
                 and grow["loop_mutant"] and grow["loop_mutant"]["by"] == "guard:memory cap"
                 and all(k["reason"] in ("timeout", "memory cap") for x in out.values() for k in x["kills"])
                 and all(all(x["worktrees_unchanged"]) for x in out.values()))
    return r


CHANGES = [
    ("04-selected-test-file", "mithril-backend/tests/test_calc.py", lambda s: s + "\n# changed\n"),
    ("05-fixture", "mithril-backend/tests/fixtures/data.json", lambda s: s.replace("}", ', "note": 1}')),
    ("06-helper", "mithril-backend/tests/helpers.py", lambda s: s + "\n# changed\n"),
    ("07-conftest", "mithril-backend/tests/conftest.py", lambda s: s + "\n# changed\n"),
    ("08-imported-module", "mithril-backend/app/limits.py", lambda s: s + "# changed\n"),
    ("09-dependency-file", "mithril-backend/requirements.txt", lambda s: s + "pytest-xdist\n"),
    ("10-module-source", "mithril-backend/app/calc.py", lambda s: s.replace("return name", "return name  # c\n")),
]


def a3(ev: Path, work: Path) -> dict:
    root, repo, base = _toy(work, "a3-toy")
    calc = repo / "mithril-backend/app/calc.py"
    calc.write_text(calc.read_text().replace("return a + b", "return b + a"))
    head = toyrepo.commit(repo, "change add")
    spec = toyrepo.target_file(root, timeout=8, name="calc")
    cache = work / "a3-cache"
    (ev / "a3").mkdir(parents=True, exist_ok=True)
    steps: list[dict] = []

    def run(sha: str, name: str, *extra: str, scope: str = "diff") -> dict:
        o = ev / "a3" / name
        args = ["run", "--target", spec, "--repo", repo, "--commit", sha, "--out", o, "--work-dir", work / "a3-copies",
                "--scope", scope, "--cache-dir", cache, "--worktree-check", repo, *TOY_GATE, *extra]
        if scope == "diff":
            args += ["--since", base]
        c = cli(args, ev / "a3" / f"{name}.cli.txt")
        step = {"step": name, "commit": sha, "exit": c["exit"], "seconds": c["seconds"]}
        if (o / "evidence.json").is_file():
            e = load(o)
            step.update({"result": e["result"], "ran": e["counts"].get("ran"), "cached": e["counts"].get("cached"),
                         "guard_kills": len(e["guard"].get("kills", [])), "cache": e["mode"]["cache"]})
        steps.append(step)
        return step

    first = run(head, "01-first")
    again = run(head, "02-same-again")
    other = repo / "mithril-backend/tests/test_other.py"
    other.write_text("def test_other():\n    assert 1 == 1\n")
    unrelated = run(toyrepo.commit(repo, "unselected test changed"), "03-unselected-test-file")
    changed = []
    for name, rel, change in CHANGES:
        p = repo / rel
        p.write_text(change(p.read_text()))
        changed.append(run(toyrepo.commit(repo, name), name))
    tip = toyrepo.git(repo, "rev-parse", "HEAD")
    rerun1 = run(tip, "11-full-rerun-after-remediation", "--rerun-after-remediation", scope="full")
    rerun2 = run(tip, "12-full-rerun-again", "--rerun-after-remediation", scope="full")
    refusals = {}
    for name, extra in {"phase-end-with-cache": ["--phase-end"], "full-without-rerun-with-cache": []}.items():
        o = ev / "a3" / f"refused-{name}"
        args = ["run", "--target", spec, "--repo", repo, "--commit", tip, "--out", o, "--work-dir", work / "a3-copies",
                "--cache-dir", cache, *extra]
        c = cli(args, ev / "a3" / f"refused-{name}.cli.txt")
        refusals[name] = {"exit": c["exit"], "message": Path(c["log"]).read_text().strip()[-300:],
                          "evidence_written": (o / "evidence.json").exists()}
    entry = next(cache.rglob("*.json"))
    material_keys = sorted(json.loads(entry.read_text())["material"])
    r = {"steps": steps, "refusals": refusals, "cache_entry_material_keys": material_keys}
    r["pass"] = (
        all(s["exit"] == 0 and s.get("result") == "complete" for s in steps)
        and first["cached"] == 0 and first["ran"] > 0
        and again["cached"] == again["ran"] > 0
        and unrelated["cached"] == unrelated["ran"]
        and all(s["cached"] == 0 and s["ran"] > 0 for s in changed)
        and rerun2["cached"] == rerun2["ran"] - rerun2["guard_kills"] and rerun2["guard_kills"] >= 1
        and all(v["exit"] == 2 and not v["evidence_written"] for v in refusals.values())
        and {"python", "distributions_sha256", "deps", "tests", "support", "module_sha256", "scope_sha256",
             "mutant_sha256", "site", "operator_set"} <= set(material_keys))
    return r


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--evidence-dir", type=Path, required=True)
    p.add_argument("--work-dir", type=Path, required=True)
    p.add_argument("--legacy-operators", type=Path, required=True)
    p.add_argument("--historical-results", type=Path, required=True)
    p.add_argument("--historical-output", type=Path, required=True)
    p.add_argument("--main-checkout", type=Path)
    p.add_argument("--steps", default="a0,a1,a1b,a2,a3")
    a = p.parse_args(argv)
    ev, work = a.evidence_dir.resolve(), a.work_dir.resolve()
    ev.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    steps = a.steps.split(",")
    checks = [WORKTREE] + ([a.main_checkout] if a.main_checkout else [])
    summary: dict = {"started": now(), "steps": {}, "oracle": {
        "legacy_operators": {"path": str(a.legacy_operators), "sha256": sha256_file(a.legacy_operators)},
        "historical_results": {"path": str(a.historical_results), "sha256": sha256_file(a.historical_results)},
        "historical_output": {"path": str(a.historical_output), "sha256": sha256_file(a.historical_output)}}}
    before = [worktree_state(c, DEEP_PATHS) for c in checks]
    t0 = time.monotonic()
    for step in steps:
        started = time.monotonic()
        print(f"{now()} {step} start", flush=True)
        if step == "a0":
            r = a0(ev, a.legacy_operators)
        elif step == "a1":
            r = a1(ev, work, "a1", 1, a.historical_results, a.historical_output, checks)
        elif step == "a1b":
            r = a1(ev, work, "a1b", 4, a.historical_results, a.historical_output, checks)
        elif step == "a2":
            r = a2(ev, work)
        elif step == "a3":
            r = a3(ev, work)
        else:
            raise SystemExit(f"unknown step {step}")
        r["step_seconds"] = round(time.monotonic() - started, 1)
        summary["steps"][step] = r
        print(f"{now()} {step} {'PASS' if r['pass'] else 'FAIL'} ({r['step_seconds']} s)", flush=True)
        (ev / "ACCEPTANCE_SUMMARY.json").write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8")
    after = [worktree_state(c, DEEP_PATHS) for c in checks]
    summary["steps"]["a4"] = {
        "checks": [{"path": str(c), "before": b, "after": x, "unchanged": same_state(b, x)}
                   for c, b, x in zip(checks, before, after)],
        "campaign_checks_all_unchanged": all(
            all(r.get("worktrees_unchanged", [True])) for r in summary["steps"].values()
            if isinstance(r, dict) and "worktrees_unchanged" in r),
    }
    a4 = summary["steps"]["a4"]
    a4["pass"] = all(x["unchanged"] for x in a4["checks"]) and a4["campaign_checks_all_unchanged"]
    summary["finished"] = now()
    summary["seconds"] = round(time.monotonic() - t0, 1)
    summary["pass"] = all(r["pass"] for r in summary["steps"].values())
    (ev / "ACCEPTANCE_SUMMARY.json").write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8")
    for name, r in summary["steps"].items():
        print(f"{name}: {'PASS' if r['pass'] else 'FAIL'}")
    print(f"acceptance: {'PASS' if summary['pass'] else 'FAIL'} in {summary['seconds']} s")
    return 0 if summary["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

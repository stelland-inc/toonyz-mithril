"""The standardized evidence of a campaign (schema ``mithril-mutation-evidence/v1``), for reports, reviewers and the
D3 phase-gate runner (X-E safety requirement 10).

Files written into the evidence folder:

- ``evidence.json``: everything: command, tool version and source hashes, commit, copy checks, worktree checks, lock
  and quiet gate, interpreter and dependency hashes, cache use, guard limits and kills, counts, every mutant, survivors;
- ``summary.txt``: the counts and checks in a few lines;
- ``results.txt``: one ``KILLED`` / ``SURVIVED`` / ``NOT WRITTEN`` line per mutant in site order, the format of M1-5's
  ``run-output.txt``, so two campaigns compare line by line;
- ``survivors.txt``: every survivor with its scope, line and register status (``unclassified`` unless a person's
  register entry covers it);
- ``run-output.txt`` (written as the campaign runs) and ``baseline-output.txt`` (the original's pytest output).

``compare_historical`` checks a campaign against a historical result file of ``full_undo_m15.py``.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from . import EVIDENCE_SCHEMA, TOOL_VERSION
from .operators import OPERATOR_SET

HERE = Path(__file__).resolve().parent


def tool_record() -> dict:
    files = sorted(p for p in HERE.glob("*.py"))
    return {"version": TOOL_VERSION, "operator_set": OPERATOR_SET,
            "sources_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files}}


def result_lines(evidence: dict) -> list[str]:
    out = []
    for m in evidence.get("mutants", []):
        tag = {"killed": "KILLED  ", "survived": "SURVIVED", "not_written": "NOT WRITTEN"}[m["outcome"]]
        out.append(f"{tag} {m['label']}")
    return out


def summary_text(e: dict) -> str:
    c = e.get("counts", {})
    t = e.get("target", {})
    src = e.get("source", {})
    lines = [
        f"mithril mutation tool {e['tool']['version']} ({e['tool']['operator_set']}), campaign {e['campaign']}: "
        f"{e['result'].upper()}" + (f" ({e['abort_reason']})" if e.get("abort_reason") else "")
        + (f" (NOT usable as evidence: {'; '.join(e['unverified_reasons'])})" if e.get("unverified_reasons") else ""),
        f"target {t.get('name')}: {t.get('module')} at {src.get('commit', src.get('commit_requested'))} "
        f"(module sha256 {t.get('module_sha256')})",
        f"scope {e['mode']['scope']}" + (f" since {e['mode']['since']}" if e["mode"].get("since") else "")
        + (f" (by {e['mode']['diff']['granularity']})" if (e["mode"].get("diff") or {}).get("granularity") else "")
        + f"; phase-end {'yes' if e['mode']['phase_end'] else 'no'}; jobs {e['mode']['jobs']}; "
        + e["mode"]["cache"]["policy"],
    ]
    if c:
        lines.append(f"{c['killed']} of {c['ran']} mutants killed (tests {c['killed_by_tests']}, collection error "
                     f"{c.get('killed_by_collection_error', 0)}, "
                     + (f"import error {c['killed_by_import_error']}, " if c.get("killed_by_import_error") else "")
                     + f"guard timeout {c['killed_by_guard_timeout']}, guard "
                     f"memory {c['killed_by_guard_memory']}); {c['survived']} survived ({c['survived_unclassified']} "
                     f"unclassified, {c['survived_register']} with a register entry); {c['not_written']} not written; "
                     f"{c['cached']} from the cache; {c.get('infrastructure_reruns', 0)} infrastructure re-runs; "
                     f"{c['in_scope']} of {c['sites']} sites in scope; exit codes {c.get('exit_codes')}")
    loaders = [m["label"] for m in e.get("mutants", []) if m.get("by") == "collection"]
    if loaders:  # review XE-stage2 M-1: a mutant that broke loading is not evidence that a test catches the change
        lines.append(f"killed by a load or collection error, not by a test ({len(loaders)}): " + "; ".join(loaders))
    importers = [m["label"] for m in e.get("mutants", []) if m.get("by") == "import error"]
    if importers:  # the mutated module failed to import while a conftest loaded it (pytest exit 4); not a test
        lines.append(f"killed: import error (a conftest could not import the mutated module; not by a test) "
                     f"({len(importers)}): " + "; ".join(importers))
    reg = e.get("register") or {}
    if reg.get("path"):
        matched = [s["id"] for s in e.get("survivors", []) if s.get("register_entry")]
        lines.append(f"equivalence register {reg['path']} (sha256 {reg.get('sha256')}, {reg.get('git_state')}, "
                     f"{reg.get('entries')} entries); survivors it covers: {matched or 'none'}")
    g = e.get("guard", {})
    if g.get("baseline_run"):
        b = g["baseline_run"]
        what = "unmutated copy" if e.get("engine") == "typescript" else "unparsed original"
        lines.append(f"baseline ({what}): exit {b['code']}, {b['seconds']} s, peak {b['peak_mb']} MB; "
                     f"guard {g['mem_cap_mb']} MB / {g['timeout_s']} s: {len(g.get('kills', []))} kills; completed "
                     f"runs at most {g.get('peak_mb_max_of_completed')} MB, {g.get('seconds_max_of_completed')} s")
    if "copy" in src:
        lines.append(f"copy: {src['copy']['files']} files, blob ids {src['copy']['blob_check']['matching']}/"
                     f"{src['copy']['blob_check']['checked']}; after the campaign: "
                     f"{'unchanged' if src.get('copies_unchanged') else 'CHANGED or not checked'}")
    for w in e.get("worktrees", []):
        lines.append(f"worktree {w['before']['path']}: {'unchanged' if w['unchanged'] else 'CHANGED'} "
                     f"(HEAD {w['before']['head'][:12]}, {w['before']['files']} files + {w['before']['deep_files']} "
                     f"deep)")
    m = e.get("machine", {})
    lock = "taken" if m.get("lock") else ("not taken (stopped before it was free)" if m.get("lock_used") else "NOT used")
    if m.get("lock_used") and not m.get("lock_standard", True):
        lock += f" (NON-STANDARD path {m.get('lock_path')})"
    if m.get("quiet_gate"):
        q = m["quiet_gate"]
        gate = f"passed after {q.get('waited_s_total', q.get('waited_s'))} s"
        if q.get("attempts", 1) > 1:
            gate += f" ({q['attempts']} attempts; the lock was released between them)"
    else:
        gate = "not passed (stopped while waiting)" if m.get("quiet_gate_used") else "NOT used"
    if m.get("quiet_gate_used") and not m.get("quiet_gate_standard", True):
        gate += f" (NON-STANDARD settings {m.get('quiet_gate_config')})"
    lines.append(f"heavy-test lock: {lock}; quiet gate: {gate}; load {m.get('load_at_start')} -> {m.get('load_at_end')}")
    env = e.get("environment", {})
    if env.get("python"):
        lines.append(f"python {env['python']['version'].split()[0]} ({env['python']['executable']}); environment "
                     f"{env['profile']} (sha256 {env.get('env_sha256')}; passed {env.get('passed')}), seed "
                     f"{env.get('seed')}")
    lines.append(f"started {e['started']}, finished {e['finished']} ({e['seconds']} s)")
    return "\n".join(lines) + "\n"


def write_evidence(evidence: dict, out_dir: Path, log=print) -> None:
    out_dir = Path(out_dir)
    assert evidence["schema"] == EVIDENCE_SCHEMA
    (out_dir / "evidence.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=1), encoding="utf-8")
    (out_dir / "results.txt").write_text("\n".join(result_lines(evidence)) + "\n", encoding="utf-8")
    surv = [f"{s['status']:<34} {s['label']}  [scope {s['scope']}, line {s['line']}, local {s['local']}]"
            for s in evidence.get("survivors", [])]
    (out_dir / "survivors.txt").write_text("\n".join(surv) + ("\n" if surv else ""), encoding="utf-8")
    text = summary_text(evidence)
    (out_dir / "summary.txt").write_text(text, encoding="utf-8")
    for line in text.splitlines():
        log(line)


def compare_historical(evidence: dict, results_json: Path, run_output: Path | None = None) -> dict:
    """Per-mutant comparison with a ``full_undo_m15.py`` result: the module hash, the counts, the killed and survived
    lists in order, and (with its ``run-output.txt``) the whole ordered KILLED/SURVIVED sequence."""
    old = json.loads(Path(results_json).read_text(encoding="utf-8"))
    new = evidence["mutants"]
    killed = [m["label"] for m in new if m["outcome"] == "killed"]
    survived = [m["label"] for m in new if m["outcome"] == "survived"]
    not_written = [m["label"] for m in new if m["outcome"] == "not_written"]
    out = {
        "historical": str(results_json),
        "historical_sha256": hashlib.sha256(Path(results_json).read_bytes()).hexdigest(),
        "module_sha256_same": old.get("module_sha256") == evidence["target"].get("module_sha256"),
        "mutants_same": old.get("mutants") == evidence["counts"].get("sites"),
        "killed_same": old.get("killed") == killed,
        "survived_same": old.get("survived") == survived,
        "not_written_same": old.get("not_written", []) == not_written,
        "historical_counts": {"mutants": old.get("mutants"), "killed": len(old.get("killed", [])),
                              "survived": len(old.get("survived", [])), "not_written": len(old.get("not_written", []))},
        "new_counts": {"mutants": evidence["counts"].get("sites"), "killed": len(killed), "survived": len(survived),
                       "not_written": len(not_written)},
    }
    if run_output is not None:
        hist = [line.rstrip("\n") for line in Path(run_output).read_text(encoding="utf-8").splitlines()
                if line.startswith(("KILLED", "SURVIVED"))]
        mine = [("KILLED   " if m["outcome"] == "killed" else "SURVIVED ") + m["label"] for m in new
                if m["outcome"] in ("killed", "survived")]
        first = next((i for i, (a, b) in enumerate(zip(hist, mine)) if a != b), None)
        out["ordered_sequence_same"] = hist == mine
        out["ordered_sequence_lengths"] = [len(hist), len(mine)]
        out["first_difference"] = None if first is None else {"at": first, "historical": hist[first],
                                                              "new": mine[first]}
        out["historical_run_output_sha256"] = hashlib.sha256(Path(run_output).read_bytes()).hexdigest()
    differences = [mine for mine, ok in out.items() if mine.endswith("_same") and ok is False]
    out["identical"] = not differences
    out["differences"] = differences
    return out

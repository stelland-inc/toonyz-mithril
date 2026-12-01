"""Step 3 M1-6, phase 2 step 2.6: the measurement script (``scripts/rc3_step3_store_bench.py``). That it runs where the
backend runs (it imports only the application and the standard library), that a report off the backend's machine says it
is not representative, and that its workloads have the shapes the reviewers found (``f7``: lists filled by a machine;
``f16b``: a person choosing back and forth). Its numbers are this machine's and decide nothing (decision B)."""

from __future__ import annotations

import ast
import importlib.util
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "rc3_step3_store_bench.py"


def bench():
    spec = importlib.util.spec_from_file_location("rc3_step3_store_bench", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # so that a process it starts can find its functions again
    spec.loader.exec_module(module)
    return module


def test_the_script_imports_only_the_application_and_the_standard_library_and_reaches_no_firestore():
    tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported |= {f"{node.module}.{alias.name}" if node.module in ("app.core", "app.services") else node.module.split(".")[0]
                         for alias in node.names}
    application = {name for name in imported if name.startswith("app.")}
    assert application == {"app.core.rc3_step3_facts", "app.core.rc3_step3_records", "app.core.rc3_step3_resolver",
                           "app.core.rc3_step3_store_plan", "app.core.rc3_step3_versions", "app.services.rc3_step3_store"}
    assert all(name in sys.stdlib_module_names for name in imported - application), imported - application  # the image has these
    assert not any(name.startswith("tests") for name in imported)  # the image holds no tests (Dockerfile: app/ and scripts/)
    calls = {node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
             for node in ast.walk(tree) if isinstance(node, ast.Call)}
    assert not calls & {"get_db", "AsyncClient", "Client", "initialize_app", "Rc3Step3Store", "submit_job", "urlopen"}
    assert [c for c in ("write_text", "open") if c in calls] == ["write_text"]  # it writes the report it is told to, no more


def test_the_percentile_is_the_nearest_rank():
    b = bench()
    values = [float(n) for n in range(1, 21)]
    assert (b.percentile(values, 0.5), b.percentile(values, 0.95), b.percentile(values, 1.0)) == (10.0, 19.0, 20.0)
    assert b.percentile([3.0], 0.95) == 3.0 and b.spread_of([2.0, 1.0, 3.0]) == {"n": 3, "p50": 2.0, "p95": 3.0, "max": 3.0}


@pytest.mark.slow
def test_a_report_off_the_backends_machine_says_it_is_not_representative(tmp_path):
    b = bench()
    out = tmp_path / "bench.json"
    report = b.main(["--smoke", "--runs", "1", "--budget", "0", "--only", "W9", "--out", str(out)])
    assert report["meta"]["representative"] is False and report["meta"]["note"] == b.NOT_REPRESENTATIVE
    assert [r["workload"] for r in report["workloads"]] == ["W2", "W2", "W9"]  # W2 first: the ordinary cost (T2)
    assert out.read_text(encoding="utf-8").count("not representative") == 1
    named = b.main(["--smoke", "--runs", "1", "--budget", "0", "--only", "W9", "--machine", "this Mac"])
    assert named["meta"]["representative"] is False  # a smoke run never is, wherever it runs
    w9 = report["workloads"][-1]
    assert w9["outcome"] == "refused OPERATION" and w9["plan_wall_s"]["max"] < 1.0  # the crafted request stays fast


@pytest.mark.slow
def test_the_workloads_have_the_shapes_the_reviewers_found():
    """By processor time per counted unit against the ordinary workload (a full character, W2): lists filled by a machine
    (W3, ``f7``: about 8 times at full size) and choices back and forth (W4, ``f16b``: about 200 times at full size, 58
    changes) cost far more than the ordinary; at the smoke run's smaller sizes, still several times more."""
    b = bench()
    ordinary, lists, choices = (b.measure(c, runs=1, budget_s=0) for c in (b.w2(True)[0], *b.w3(True), *b.w4(True)))
    ratio = lambda row: row["cost_per_unit_us"] / ordinary["cost_per_unit_us"]  # noqa: E731
    print(f"\n[bench] per unit: ordinary {ordinary['cost_per_unit_us']} us; lists x{ratio(lists):.1f}; choices x{ratio(choices):.1f} "
          f"(this machine; smoke sizes)")
    assert ordinary["outcome"].startswith("write") and lists["outcome"] == "write" and choices["outcome"] == "write"
    assert ratio(lists) > 4 and ratio(choices) > 10 and ratio(choices) > ratio(lists)

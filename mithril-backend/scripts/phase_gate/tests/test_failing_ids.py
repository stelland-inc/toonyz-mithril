"""The failing-ID comparator (D3 requirement 5)."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.phase_gate import failing_ids as F

KNOWN = "tests/test_a.py::test_known\ntests/test_a.py::test_known_fixed\n"


def junit(tmp: Path, cases: list[tuple[str, str]], name: str = "j.xml") -> Path:
    """cases: (node id, outcome) with outcome passed/failed/error/skipped."""
    rows, failures, errors, skipped = [], 0, 0, 0
    for nid, outcome in cases:
        file, *rest = nid.split("::")
        module = file[:-3].replace("/", ".")
        classname = ".".join([module, *rest[:-1]])
        body = {"passed": "", "failed": '<failure message="x"/>', "error": '<error message="x"/>',
                "skipped": '<skipped message="x"/>'}[outcome]
        failures += outcome == "failed"
        errors += outcome == "error"
        skipped += outcome == "skipped"
        rows.append(f'<testcase classname="{classname}" name="{rest[-1]}" file="{file}" line="1">{body}</testcase>')
    xml = (f'<?xml version="1.0"?><testsuites><testsuite name="pytest" tests="{len(cases)}" failures="{failures}" '
           f'errors="{errors}" skipped="{skipped}">{"".join(rows)}</testsuite></testsuites>')
    p = tmp / name
    p.write_text(xml)
    return p


@pytest.fixture
def known(tmp_path):
    p = tmp_path / "known.txt"
    p.write_text("# comment\n" + KNOWN)
    return p


def test_only_known_failures_pass(tmp_path, known):
    j = junit(tmp_path, [("tests/test_a.py::test_known", "failed"), ("tests/test_a.py::test_known_fixed", "failed"),
                         ("tests/test_a.py::test_ok", "passed")])
    r = F.compare(j, 1, known)
    assert r["verdict"] == "pass" and r["new"] == [] and len(r["known_still_failing"]) == 2


def test_a_new_failure_fails_and_a_fixed_known_failure_is_reported_not_removed(tmp_path, known):
    before = hashlib.sha256(known.read_bytes()).hexdigest()
    j = junit(tmp_path, [("tests/test_a.py::test_known", "failed"), ("tests/test_a.py::test_known_fixed", "passed"),
                         ("tests/test_b.py::TestX::test_new[p 1]", "error")])
    r = F.compare(j, 1, known)
    assert r["verdict"] == "fail"
    assert r["new"] == ["tests/test_b.py::TestX::test_new[p 1]"]
    assert r["known_now_passing"] == ["tests/test_a.py::test_known_fixed"]
    assert hashlib.sha256(known.read_bytes()).hexdigest() == before  # never edited


def test_a_known_failure_not_run_is_listed(tmp_path, known):
    j = junit(tmp_path, [("tests/test_a.py::test_known", "skipped"), ("tests/test_a.py::test_ok", "passed")])
    r = F.compare(j, 0, known)
    assert r["verdict"] == "pass"
    assert set(r["known_not_run"]) == {"tests/test_a.py::test_known", "tests/test_a.py::test_known_fixed"}


def test_the_base_absorbs_its_own_failures_but_names_them(tmp_path, known):
    base = junit(tmp_path, [("tests/test_c.py::test_flaky_env", "failed"), ("tests/test_c.py::test_was_broken",
                                                                            "failed")], "base.xml")
    head = junit(tmp_path, [("tests/test_c.py::test_flaky_env", "failed"), ("tests/test_c.py::test_was_broken",
                                                                            "passed")])
    r = F.compare(head, 1, known, base)
    assert r["verdict"] == "pass" and r["new"] == []
    assert r["failing_in_base_but_not_known"] == ["tests/test_c.py::test_flaky_env"]
    assert r["fixed_against_base"] == ["tests/test_c.py::test_was_broken"]


@pytest.mark.parametrize("code,cases,why", [
    (0, [], "no test passed"),
    (0, [("tests/t.py::test_x", "failed"), ("tests/t.py::test_y", "passed")], "failing tests"),
    (1, [("tests/t.py::test_x", "passed")], "no failing test"),
    (2, [("tests/t.py::test_x", "passed")], "exit 2"),
    (-9, [("tests/t.py::test_x", "passed")], "exit -9"),
    (5, [], "exit 5"),
])
def test_a_run_that_disagrees_with_its_exit_code_is_an_infrastructure_error(tmp_path, known, code, cases, why):
    r = F.compare(junit(tmp_path, cases), code, known)
    assert r["verdict"] == "error" and why in r["run_error"]


def test_a_report_whose_totals_disagree_is_refused(tmp_path, known):
    j = junit(tmp_path, [("tests/t.py::test_x", "failed")])
    j.write_text(j.read_text().replace('failures="1"', 'failures="2"'))
    with pytest.raises(F.InputError, match="disagree"):
        F.compare(j, 1, known)


def test_a_malformed_known_list_is_refused(tmp_path):
    bad = tmp_path / "k.txt"
    bad.write_text("not a node id\n")
    with pytest.raises(F.InputError):
        F.read_known(bad)
    bad.write_text("tests/a.py::t\ntests/a.py::t\n")
    with pytest.raises(F.InputError, match="duplicate"):
        F.read_known(bad)


def test_the_cli_runs_as_a_plain_file_with_the_standard_library_only(tmp_path, known):
    j = junit(tmp_path, [("tests/test_b.py::test_new", "failed")])
    script = Path(F.__file__)
    proc = subprocess.run([sys.executable, "-I", str(script), "--junit", str(j), "--exit-code", "1", "--known",
                           str(known), "--out", str(tmp_path / "r.json")], capture_output=True, text=True)
    assert proc.returncode == 1 and "NEW tests/test_b.py::test_new" in proc.stdout
    assert json.loads((tmp_path / "r.json").read_text())["schema"] == F.SCHEMA
    proc = subprocess.run([sys.executable, "-I", str(script), "--junit", str(tmp_path / "missing.xml"),
                           "--exit-code", "0", "--known", str(known)], capture_output=True, text=True)
    assert proc.returncode == 2


def test_node_ids_from_a_real_pytest_report(tmp_path):
    (tmp_path / "tests" / "sub").mkdir(parents=True)
    (tmp_path / "pyproject.toml").write_text('[tool.pytest.ini_options]\ntestpaths = ["tests"]\n')
    for d in ("tests", "tests/sub"):
        (tmp_path / d / "__init__.py").write_text("")
    (tmp_path / "tests/sub/test_x.py").write_text(
        "import pytest\n\n\nclass TestC:\n    @pytest.mark.parametrize('v', ['a-b', 'c d'])\n"
        "    def test_p(self, v):\n        assert v != 'c d'\n\n\ndef test_ok():\n    pass\n")
    j = tmp_path / "j.xml"
    subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--junitxml={j}",
                    "-o", "junit_family=xunit1"], cwd=tmp_path, capture_output=True)
    ids = F.parse_junit(j)["ids"]
    assert ids == {"tests/sub/test_x.py::TestC::test_p[a-b]": "passed",
                   "tests/sub/test_x.py::TestC::test_p[c d]": "failed", "tests/sub/test_x.py::test_ok": "passed"}


@pytest.mark.parametrize("case", ["missing known list", "known list not UTF-8", "base JSON malformed",
                                  "unexpected crash"])
def test_every_bad_input_and_crash_exits_2_never_1(tmp_path, known, case, monkeypatch, capsys):
    """M-2: exit 1 means "a new failure"; no bad input or crash may produce it."""
    j = junit(tmp_path, [("tests/test_a.py::test_known", "failed"), ("tests/test_a.py::test_ok", "passed")])
    args = ["--junit", str(j), "--exit-code", "1", "--known", str(known)]
    if case == "missing known list":
        args[-1] = str(tmp_path / "nope.txt")
    elif case == "known list not UTF-8":
        bad = tmp_path / "bad.txt"
        bad.write_bytes(b"tests/test_a.py::test_\xff\n")
        args[-1] = str(bad)
    elif case == "base JSON malformed":
        base = tmp_path / "base.json"
        base.write_text("{not json")
        args += ["--base", str(base)]
    else:
        monkeypatch.setattr(F, "compare", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    assert F.main(args) == 2
    assert "error" in capsys.readouterr().err

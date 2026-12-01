"""The failing-ID comparator (X-D D3 requirement 5; the same file is meant for CI's ``backend-heavy.yml``, D1).

Standard library only, Python 3.11 or newer, no imports from the repository. It runs as a file
(``python scripts/phase_gate/failing_ids.py …``) or as a module.

**Input:**
- the JUnit XML of a pytest run, written with ``--junitxml=… -o junit_family=xunit1`` (xunit1 keeps each test's file,
  so node IDs are rebuilt exactly);
- the run's pytest exit code;
- the known-failure list;
- optionally, the base commit's result (a JUnit XML or a comparator JSON) from the same seed and environment.

**The run itself (D3 lessons, 2026-11-28):**
- exit 0 needs at least one test and no failure;
- exit 1 needs at least one failure or error, and the failing IDs must match the report's own counts;
- any other exit code (2 interrupted or collection error, 3 internal, 4 usage, 5 nothing collected, a signal) is an
  **infrastructure error**: no verdict.

**Output, a JSON ``mithril-failing-ids/v1``:**
- ``new``: failing now, in neither the known list nor the base. **The gate fails.**
- ``known_still_failing``.
- ``known_now_passing``: reported for the owner's decision. **The list is never edited by this tool.**
- ``known_not_run``: deselected, skipped or absent.
- ``fixed_against_base``: failed in the base, passes now.
- ``failing_in_base_but_not_known``: named for attention. Not a gate failure, because the base fails the same way.

**Exit codes:** 0 pass, 1 a new failure, 2 bad input or an infrastructure error.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

SCHEMA = "mithril-failing-ids/v1"


class InputError(ValueError):
    """The input cannot be trusted: no verdict."""


def node_id(tc: ET.Element) -> str:
    """The pytest node ID of a JUnit testcase (xunit1 keeps ``file``; without it, ``classname::name``)."""
    file, classname, name = tc.get("file"), tc.get("classname", ""), tc.get("name", "")
    if file:
        file = file.replace("\\", "/")
        module = (file[:-3] if file.endswith(".py") else file).replace("/", ".")
        rest = classname[len(module):].lstrip(".") if classname == module or classname.startswith(module + ".") \
            else ""
        return "::".join([file, *([p for p in rest.split(".") if p] if rest else []), name])
    return f"{classname}::{name}" if classname else name


def _outcome(tc: ET.Element) -> str:
    tags = {child.tag for child in tc}
    if "error" in tags:
        return "error"
    if "failure" in tags:
        return "failed"
    if "skipped" in tags:
        skipped = tc.find("skipped")
        return "xfailed" if skipped is not None and skipped.get("type") == "pytest.xfail" else "skipped"
    return "passed"


def parse_junit(path: str | Path) -> dict:
    """{"ids": {node id: outcome}, "counts": {...}} of one JUnit file. Raises ``InputError`` when the file's own totals
    disagree with its testcases."""
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, OSError) as err:
        raise InputError(f"{path}: not a readable JUnit XML file: {err}") from None
    suites = [root] if root.tag == "testsuite" else root.findall("testsuite")
    if not suites:
        raise InputError(f"{path}: no testsuite element")
    ids: dict[str, str] = {}
    declared = {"tests": 0, "failures": 0, "errors": 0, "skipped": 0}
    elements = {"failures": 0, "errors": 0}
    rank = {"error": 3, "failed": 2, "xfailed": 1, "skipped": 1, "passed": 0}
    for suite in suites:
        for key in declared:
            declared[key] += int(suite.get(key, 0) or 0)
        for tc in suite.iter("testcase"):
            # pytest counts reports: one test can fail in "call" and error in "teardown", and counts in both.
            elements["failures"] += tc.find("failure") is not None
            elements["errors"] += tc.find("error") is not None
            nid, outcome = node_id(tc), _outcome(tc)
            if nid not in ids or rank[outcome] > rank[ids[nid]]:  # the test's outcome is its worst report
                ids[nid] = outcome
    if elements["failures"] != declared["failures"] or elements["errors"] != declared["errors"]:
        raise InputError(f"{path}: the report's totals (failures {declared['failures']}, errors {declared['errors']}) "
                         f"disagree with its testcases (failures {elements['failures']}, errors {elements['errors']})")
    counted = {o: sum(1 for v in ids.values() if v == o) for o in ("passed", "failed", "error", "skipped", "xfailed")}
    return {"ids": ids, "counts": {**counted, "declared": declared, "testcases": len(ids)}}


def check_run(exit_code: int | None, counts: dict) -> str | None:
    """None when the exit code and the report agree; otherwise why the run is an infrastructure error."""
    failing = counts["failed"] + counts["error"]
    if exit_code == 0:
        if counts["passed"] < 1:
            return "exit 0 but no test passed: nothing was proven"
        if failing:
            return f"exit 0 but the report has {failing} failing tests"
        return None
    if exit_code == 1:
        if failing < 1:
            return "exit 1 but the report has no failing test"
        return None
    return f"exit {exit_code}: an interrupted, broken or killed run, not a test result"


def read_known(path: str | Path) -> tuple[list[str], str]:
    """The known-failure list (one node ID per line; ``#`` comments). Read only."""
    raw = Path(path).read_bytes()
    ids = []
    for n, line in enumerate(raw.decode("utf-8").splitlines(), 1):
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        if "::" not in line or " " in line:
            raise InputError(f"{path}:{n}: not a pytest node ID: {line!r}")
        ids.append(line)
    if len(set(ids)) != len(ids):
        raise InputError(f"{path}: duplicate entries")
    return ids, hashlib.sha256(raw).hexdigest()


def read_base(path: str | Path) -> set[str]:
    p = Path(path)
    if p.suffix == ".json":
        data = json.loads(p.read_text(encoding="utf-8"))
        if data.get("schema") != SCHEMA or "failing" not in data:
            raise InputError(f"{path}: not a {SCHEMA} result")
        if data.get("run_error"):
            raise InputError(f"{path}: the base run itself was an infrastructure error")
        return set(data["failing"])
    return {k for k, v in parse_junit(p)["ids"].items() if v in ("failed", "error")}


def compare(junit: str | Path, exit_code: int | None, known_path: str | Path, base: str | Path | None = None) -> dict:
    parsed = parse_junit(junit)
    known, known_sha = read_known(known_path)
    ids = parsed["ids"]
    failing = {k for k, v in ids.items() if v in ("failed", "error")}
    run_error = check_run(exit_code, parsed["counts"])
    base_failing = read_base(base) if base else None
    known_set = set(known)
    new = failing - known_set - (base_failing or set())
    result = {
        "schema": SCHEMA,
        "inputs": {"junit": str(junit), "junit_sha256": hashlib.sha256(Path(junit).read_bytes()).hexdigest(),
                   "exit_code": exit_code, "known": str(known_path), "known_sha256": known_sha,
                   "base": str(base) if base else None},
        "counts": parsed["counts"],
        "run_error": run_error,
        "failing": sorted(failing),
        "new": sorted(new),
        "known_still_failing": sorted(failing & known_set),
        "known_now_passing": sorted(k for k in known if ids.get(k) == "passed"),
        "known_not_run": sorted(k for k in known if ids.get(k) not in ("passed", "failed", "error")),
        "fixed_against_base": None if base_failing is None else sorted(base_failing - failing),
        "failing_in_base_but_not_known": None if base_failing is None else sorted((failing & base_failing) - known_set),
    }
    result["verdict"] = "error" if run_error else ("fail" if new else "pass")
    return result


def summary(result: dict) -> str:
    c = result["counts"]
    lines = [f"verdict {result['verdict'].upper()}" + (f" ({result['run_error']})" if result["run_error"] else ""),
             f"{c['passed']} passed, {c['failed']} failed, {c['error']} errors, {c['skipped']} skipped, "
             f"{c['xfailed']} xfailed; exit {result['inputs']['exit_code']}",
             f"new failures: {len(result['new'])}", *[f"  NEW {x}" for x in result["new"]],
             f"known still failing: {len(result['known_still_failing'])}",
             f"known now passing (for the owner's decision; the list is not changed): "
             f"{len(result['known_now_passing'])}", *[f"  NOW PASSING {x}" for x in result["known_now_passing"]],
             f"known not run: {len(result['known_not_run'])}"]
    if result["fixed_against_base"] is not None:
        lines.append(f"fixed against the base: {len(result['fixed_against_base'])}; failing in the base too but not "
                     f"known: {len(result['failing_in_base_but_not_known'])}")
        lines += [f"  BASE TOO {x}" for x in result["failing_in_base_but_not_known"]]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--junit", required=True)
    p.add_argument("--exit-code", type=int, required=True, help="the pytest run's exit code")
    p.add_argument("--known", required=True, help="the known-failure list")
    p.add_argument("--base", help="the base's JUnit XML or comparator JSON (same seed and environment)")
    p.add_argument("--out", help="write the result JSON here")
    a = p.parse_args(argv)
    try:
        result = compare(a.junit, a.exit_code, a.known, a.base)
        if a.out:
            Path(a.out).write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
        sys.stdout.write(summary(result))
    except InputError as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    except (OSError, UnicodeError, ValueError) as err:  # a missing or unreadable file, bad UTF-8, bad JSON (M-2)
        print(f"error: bad input: {type(err).__name__}: {err}", file=sys.stderr)
        return 2
    except Exception as err:  # noqa: BLE001 - exit 1 means a new failure, so no other error may reach it (M-2)
        print(f"error: the comparator failed: {type(err).__name__}: {err}", file=sys.stderr)
        return 2
    return {"pass": 0, "fail": 1}.get(result["verdict"], 2)


if __name__ == "__main__":
    raise SystemExit(main())

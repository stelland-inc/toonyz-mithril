"""A mutant that breaks the module's import (target pd6-job-model: a renamed pydantic validator field makes the class
fail at import; a conftest imports it, so pytest exits 4) is killed by an ``import error`` when the unmutated baseline
passed; a baseline that cannot import still aborts. A class member change scopes a diff campaign to that member. Real
campaigns on a toy repository, through the command line: marked slow."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.mutation.__main__ import main

from .toyrepo import PYPROJECT, commit, git, write

pytest.importorskip("pydantic")
pytestmark = pytest.mark.slow

JOB = '''"""A toy pydantic model, imported by the conftest (as app/models/job.py is in mithril-backend)."""

from __future__ import annotations

from pydantic import BaseModel, field_validator


class Job(BaseModel):
    status: str = "queued"
    retries: int = 0

    @field_validator("status")
    @classmethod
    def check(cls, v: str) -> str:
        if not v:
            raise ValueError("empty")
        return v
'''

CONFTEST = '''import pytest

from app.job import Job


@pytest.fixture
def job():
    return Job()
'''

TEST_JOB = '''import pytest

from app.job import Job


def test_job(job):
    assert job.status == "queued"
    assert job.retries == 0
    with pytest.raises(ValueError):
        Job(status="")
'''

TARGET = '''[target]
name = "toy-job"
module = "app/job.py"
tests = ["tests/test_job.py"]
pytest_args = ["-x", "-q", "-p", "no:cacheprovider", "-p", "no:xdist", "-p", "no:asyncio"]
{extra}
[guard]
mem_cap_mb = 1024
timeout_s = 20
poll_s = 0.05
'''


def make_job_repo(root: Path, job: str = JOB) -> tuple[Path, str]:
    repo = root / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    write(repo, {
        "mithril-backend/pyproject.toml": PYPROJECT,
        "mithril-backend/requirements.txt": "pytest\npydantic\n",
        "mithril-backend/app/__init__.py": "",
        "mithril-backend/app/job.py": job,
        "mithril-backend/tests/__init__.py": "",
        "mithril-backend/tests/conftest.py": CONFTEST,
        "mithril-backend/tests/test_job.py": TEST_JOB,
    })
    return repo, commit(repo, "toy job")


def run_cli(root: Path, repo: Path, head: str, name: str, *extra: str, target_extra: str = "") -> tuple[int, dict]:
    spec = root / f"{name}.toml"
    spec.write_text(TARGET.format(extra=target_extra), encoding="utf-8")
    out = root / "out" / name
    code = main(["run", "--target", str(spec), "--commit", head, "--repo", str(repo), "--out", str(out),
                 "--work-dir", str(root / "work"), "--worktree-check", str(repo),
                 "--lock-path", str(root / "lock" / "heavy-test.lock"), *extra])
    return code, json.loads((out / "evidence.json").read_text(encoding="utf-8"))


def test_a_mutant_that_breaks_the_import_is_killed_by_an_import_error_and_the_campaign_completes(tmp_path):
    repo, head = make_job_repo(tmp_path)
    code, e = run_cli(tmp_path, repo, head, "import")
    assert code == 0, e["abort_reason"]
    assert e["result"] == "complete"
    assert e["tool"]["version"] == "1.3.0"
    (renamed,) = (m for m in e["mutants"] if m["detail"] == "L12 constant 'status'")
    assert (renamed["outcome"], renamed["by"], renamed["exit_code"]) == ("killed", "import error", 4)
    assert "infrastructure_attempts" not in renamed
    c = e["counts"]
    assert c["killed_by_import_error"] == 1 and c["infrastructure_reruns"] == 0
    assert c["killed"] == (c["killed_by_tests"] + c["killed_by_collection_error"] + c["killed_by_import_error"]
                           + c["killed_by_guard_timeout"] + c["killed_by_guard_memory"])
    assert c["exit_codes"].get("4") == 1
    out = tmp_path / "out" / "import"
    summary = (out / "summary.txt").read_text(encoding="utf-8")
    assert "import error 1, " in summary
    assert "killed: import error (a conftest could not import the mutated module; not by a test) (1): " \
           "const: L12 constant 'status'" in summary
    assert "KILLED   const: L12 constant 'status'" in (out / "results.txt").read_text(encoding="utf-8")
    assert "KILLED   const: L12 constant 'status'  (by import error)" in \
        (out / "run-output.txt").read_text(encoding="utf-8")
    assert e["guard"]["baseline_run"]["code"] == 0
    assert e["worktrees"][0]["unchanged"] is True and e["source"]["copies_unchanged"] is True


def test_a_baseline_that_cannot_import_still_aborts(tmp_path):
    broken = JOB.replace('@field_validator("status")', '@field_validator("state")')
    repo, head = make_job_repo(tmp_path, broken)
    code, e = run_cli(tmp_path, repo, head, "broken")
    assert code == 3
    assert e["result"] == "aborted"
    assert "unparsed original does not pass" in e["abort_reason"]
    assert e["guard"]["baseline_run"]["code"] == 4
    assert e["mutants"] == [] and not e.get("mutants_partial")
    baseline = (tmp_path / "out" / "broken" / "baseline-output.txt").read_text(encoding="utf-8")
    assert "ImportError while loading conftest" in baseline


@pytest.mark.parametrize("granularity,expected", [("member", ["Job.retries"]), ("module", ["<module>"])])
def test_a_field_change_scopes_a_diff_campaign_to_that_field(tmp_path, granularity, expected):
    repo, base = make_job_repo(tmp_path)
    write(repo, {"mithril-backend/app/job.py": JOB.replace("    retries: int = 0", "    retries: float = 0")})
    head = commit(repo, "retries is a float")
    extra = f'diff_granularity = "{granularity}"' if granularity == "module" else ""
    code, e = run_cli(tmp_path, repo, head, granularity, "--scope", "diff", "--since", base, target_extra=extra)
    assert code == 0, e["abort_reason"]
    diff = e["mode"]["diff"]
    assert diff["changed"] == expected and diff["granularity"] == granularity
    assert e["target"]["diff_granularity"] == granularity
    if granularity == "member":
        assert [(m["detail"], m["block"]) for m in e["mutants"]] == [("L10 constant 0", "Job.retries")]
        assert e["counts"]["in_scope"] == 1
    else:
        assert e["counts"]["in_scope"] == 3  # every site outside a function body: both fields and the decorator
        assert {m["block"] for m in e["mutants"]} == {"<module>"}
    summary = (tmp_path / "out" / granularity / "summary.txt").read_text(encoding="utf-8")
    assert f"scope diff since {base} (by {granularity})" in summary

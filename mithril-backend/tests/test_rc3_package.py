"""#980 — the RC3 package (#979) is delivered byte-for-byte and its own checks pass.

The package's `tests/run_checks.py` rewrites `tests/check_results.json`, so it runs
on a copy; the tracked tree must stay identical to SHA256SUMS.txt.
"""

import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

from app.prompts.rc3 import contracts

PACKAGE = Path(__file__).resolve().parent.parent / "app" / "prompts" / "rc3"


def test_package_matches_sha256sums():
    lines = (PACKAGE / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines()
    assert lines
    for line in lines:
        expected, name = line.split("  ", 1)
        actual = hashlib.sha256((PACKAGE / name).read_bytes()).hexdigest()
        assert actual == expected, f"{name} differs from the delivered package"


def test_contracts_importable_as_namespace_package():
    assert not (PACKAGE / "__init__.py").exists()
    assert callable(contracts.check_script)
    assert callable(contracts.render_story)
    assert callable(contracts.digest)


def test_package_run_checks_pass(tmp_path):
    copy = tmp_path / "rc3"
    shutil.copytree(PACKAGE, copy, ignore=shutil.ignore_patterns("__pycache__"))
    result = subprocess.run(
        [sys.executable, str(copy / "tests" / "run_checks.py")],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONUTF8": "1"},
        cwd=copy,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert '"failed": 0' in result.stdout
    assert '"total": 93' in result.stdout

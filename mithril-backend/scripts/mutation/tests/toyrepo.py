"""Small throw-away git repositories for the tool's own tests: a ``mithril-backend`` with a toy module, its tests, a
conftest, a helper, a fixture file and an unrelated test file. Everything lives under pytest's ``tmp_path``."""

from __future__ import annotations

import subprocess
from pathlib import Path

PYPROJECT = '[tool.pytest.ini_options]\ntestpaths = ["tests"]\n'

CALC = '''"""A toy module for the mutation tool's tests."""

from __future__ import annotations

from app.limits import LOW


class Refused(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def add(a: int, b: int) -> int:
    return a + b


def clamp(x: int, hi: int) -> int:
    if x < LOW:
        return LOW
    if x > hi:
        return hi
    return x


def count_up(n: int) -> int:
    i = 0
    while i < n:
        i += 1
    return i


def check(name: str) -> str:
    if not name:
        raise Refused("EMPTY", "the name is empty")
    return name
'''

LIMITS = "LOW = 0\n"

TEST_CALC = '''import json
from pathlib import Path

import pytest

from app import calc
from tests.helpers import expected_sum

DATA = json.loads((Path(__file__).parent / "fixtures" / "data.json").read_text())


def test_add(marker):
    assert marker == "conftest"
    assert calc.add(2, 3) == expected_sum(2, 3)
    assert calc.add(DATA["a"], DATA["b"]) == DATA["sum"]


def test_clamp():
    assert calc.clamp(-5, 10) == 0
    assert calc.clamp(50, 10) == 10
    assert calc.clamp(5, 10) == 5


def test_count_up():
    assert calc.count_up(3) == 3


def test_check():
    assert calc.check("ann") == "ann"
    with pytest.raises(calc.Refused) as err:
        calc.check("")
    assert err.value.code == "EMPTY"
'''

CONFTEST = '''import pytest


@pytest.fixture
def marker():
    return "conftest"
'''

HELPERS = "def expected_sum(a, b):\n    return a + b\n"
DATA = '{"a": 4, "b": 5, "sum": 9}\n'
TEST_OTHER = "def test_other():\n    assert True\n"

GROW = '''"""A toy module whose mutant grows memory until the guard stops it (at most about 128 MB/s, so the guard's
polling cannot be outrun)."""

import time


def grow(n):
    chunks = []
    while len(chunks) < n:
        chunks.append(bytes(range(256)) * 1024)
        time.sleep(0.002)
    return len(chunks)
'''

TEST_GROW = '''from app import grow


def test_grow():
    assert grow.grow(3) == 3
'''

TARGET = '''[target]
name = "toy-calc"
module = "app/calc.py"
tests = ["tests/test_calc.py"]
message_calls = [{{name = "Refused", nargs = 2, arg = 1}}]
pytest_args = ["-x", "-q", "-p", "no:cacheprovider", "-p", "no:xdist", "-p", "no:asyncio"]
{register}
[guard]
mem_cap_mb = {mem}
timeout_s = {timeout}
poll_s = 0.05
'''


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout.strip()


def write(root: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")


def commit(repo: Path, message: str) -> str:
    git(repo, "add", "-A")
    git(repo, "-c", "user.name=test", "-c", "user.email=test@example.invalid", "commit", "-q", "-m", message)
    return git(repo, "rev-parse", "HEAD")


def make_repo(root: Path) -> tuple[Path, str]:
    repo = root / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    write(repo, {
        ".gitignore": "ignored/\n",
        "mithril-backend/pyproject.toml": PYPROJECT,
        "mithril-backend/requirements.txt": "pytest\n",
        "mithril-backend/app/__init__.py": "",
        "mithril-backend/app/calc.py": CALC,
        "mithril-backend/app/limits.py": LIMITS,
        "mithril-backend/app/grow.py": GROW,
        "mithril-backend/tests/__init__.py": "",
        "mithril-backend/tests/conftest.py": CONFTEST,
        "mithril-backend/tests/helpers.py": HELPERS,
        "mithril-backend/tests/fixtures/data.json": DATA,
        "mithril-backend/tests/test_calc.py": TEST_CALC,
        "mithril-backend/tests/test_grow.py": TEST_GROW,
        "mithril-backend/tests/test_other.py": TEST_OTHER,
    })
    return repo, commit(repo, "toy")


def target_file(root: Path, *, mem: int = 1536, timeout: float = 8, register: str | None = None,
                module: str = "app/calc.py", tests: str = "tests/test_calc.py", name: str = "toy-target") -> Path:
    text = TARGET.format(mem=mem, timeout=timeout,
                         register=f'equivalence_register = "{register}"' if register else "")
    text = text.replace('module = "app/calc.py"', f'module = "{module}"').replace(
        'tests = ["tests/test_calc.py"]', f'tests = ["{tests}"]')
    p = root / f"{name}.toml"
    p.write_text(text, encoding="utf-8")
    return p

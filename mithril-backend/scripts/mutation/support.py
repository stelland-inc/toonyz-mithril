"""The files besides the module and its selected tests that can change a test run's result, for the cache key.

X-E point 2 names the ``conftest.py``, helper and fixture files; "any relevant change invalidates the affected entries".
So the key takes, from the backend tree of the copy:

- every ``conftest.py`` from each test file's folder up to the backend root;
- the pytest configuration files of the backend root (``pyproject.toml``, ``pytest.ini``, ``setup.cfg``, ``tox.ini``);
- every file in the tests' top folder (``tests/`` and below) that is not a ``test_*.py`` file: helpers, fakes, fixtures,
  golden files and data, whether or not a test names them;
- the static import closure of the module, the tests and the conftests inside the backend tree (``app/...``, helper
  modules elsewhere), followed transitively;
- the target's own ``support`` globs.

Other test files (``test_*.py`` not selected) do not key the cache: they are not run.
"""

from __future__ import annotations

import ast
from pathlib import Path

from .sandbox import sha256_file

CONFIG_FILES = ("pyproject.toml", "pytest.ini", "setup.cfg", "tox.ini", "conftest.py")


def _module_file(backend: Path, dotted: str) -> Path | None:
    parts = dotted.split(".")
    as_file = backend.joinpath(*parts).with_suffix(".py")
    if as_file.is_file():
        return as_file
    as_pkg = backend.joinpath(*parts, "__init__.py")
    return as_pkg if as_pkg.is_file() else None


def _imports(backend: Path, path: Path) -> set[Path]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (SyntaxError, UnicodeDecodeError):
        return set()
    rel_pkg = path.relative_to(backend).parent.parts
    found: set[Path] = set()

    def add(dotted: str) -> None:
        parts = dotted.split(".")
        for i in range(1, len(parts) + 1):  # the packages on the way, then the module
            f = _module_file(backend, ".".join(parts[:i]))
            if f is not None:
                found.add(f)

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = list(rel_pkg[: len(rel_pkg) - (node.level - 1)]) if node.level > 1 else list(rel_pkg)
                prefix = ".".join(base + ([node.module] if node.module else []))
            else:
                prefix = node.module or ""
            if prefix:
                add(prefix)
                for alias in node.names:
                    add(f"{prefix}.{alias.name}")
            else:
                for alias in node.names:
                    add(alias.name)
    return found


def import_closure(backend: Path, roots: list[Path]) -> set[Path]:
    seen: set[Path] = set()
    todo = [p for p in roots if p.is_file()]
    while todo:
        p = todo.pop()
        if p in seen:
            continue
        seen.add(p)
        todo.extend(q for q in _imports(backend, p) if q not in seen)
    return seen


def support_files(backend: Path, module: str, tests: tuple[str, ...], globs: tuple[str, ...] = ()) -> dict[str, str]:
    """{path relative to the backend root: sha256} of the files that key the cache."""
    backend = Path(backend)
    picked: set[Path] = set()
    for name in CONFIG_FILES[:-1]:
        if (backend / name).is_file():
            picked.add(backend / name)
    test_paths = [backend / t for t in tests]
    for t in test_paths:
        folder = t.parent
        while True:
            if (folder / "conftest.py").is_file():
                picked.add(folder / "conftest.py")
            if folder == backend or backend not in folder.parents:
                break
            folder = folder.parent
    for top in {backend / Path(t).parts[0] for t in tests if len(Path(t).parts) > 1}:
        for f in top.rglob("*"):
            if f.is_file() and "__pycache__" not in f.parts and not (f.name.startswith("test_") and f.suffix == ".py"):
                picked.add(f)
    roots = [backend / module, *test_paths, *[p for p in picked if p.name == "conftest.py"]]
    picked |= import_closure(backend, roots)
    for pattern in globs:
        picked |= {f for f in backend.glob(pattern) if f.is_file()}
    picked.discard(backend / module)
    for t in test_paths:
        picked.discard(t)
    return {str(p.relative_to(backend)): sha256_file(p) for p in sorted(picked)}

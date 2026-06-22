"""Repo-root shim for `python -m eval`.

The actual eval CLI lives in the nested Python project at eval/eval. This
wrapper lets the same command work from the repository root by running the CLI
with eval/ as the working directory, so default paths like data/episodes keep
resolving correctly.
"""
from __future__ import annotations

import os
import runpy
import sys
from pathlib import Path


def main() -> None:
    project_dir = Path(__file__).resolve().parent
    package_dir = project_dir / "eval"
    main_path = package_dir / "__main__.py"

    sys.path.insert(0, str(project_dir))
    sys.modules.pop("eval", None)
    os.chdir(project_dir)

    runpy.run_path(str(main_path), run_name="__main__")


if __name__ == "__main__":
    main()

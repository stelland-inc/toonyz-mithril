"""Pytest configuration for the mithril-eval package.

Ensures that ``import eval`` resolves to the real eval/eval/ package
rather than the repo-root shim (eval/__init__.py), regardless of the
working directory from which pytest is invoked.
"""
from __future__ import annotations

import sys
from pathlib import Path

_eval_root = Path(__file__).parent  # .../toonyz-mithril/eval/
_repo_root = _eval_root.parent       # .../toonyz-mithril/

# Remove the repo root from sys.path if it got added (e.g. when pytest is
# invoked from toonyz-mithril/). The repo root exposes the shim eval/__init__.py
# which has no subpackages and shadows the real installed eval/eval/ package.
for _root_str in [str(_repo_root), str(_eval_root)]:
    while _root_str in sys.path:
        sys.path.remove(_root_str)

# Ensure the eval/ directory is on sys.path so "import eval" finds eval/eval/.
sys.path.insert(0, str(_eval_root))

# Reload eval if it was imported as the shim (no 'gates' attribute)
if "eval" in sys.modules and not hasattr(sys.modules["eval"], "gates"):
    import importlib
    del sys.modules["eval"]
    importlib.import_module("eval")

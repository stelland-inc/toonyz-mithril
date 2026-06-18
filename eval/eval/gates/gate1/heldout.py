"""Held-out split loader and filter for Gate 1 leakage prevention.

Reads eval/data/gate0/heldout_split.json (keyed by project_id/title).
An empty heldout_project_ids list is a valid no-op — all titles pass through.
"""
from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

_DEFAULT_SPLIT = (
    Path(__file__).parent.parent.parent.parent  # eval/ package root
    / "data"
    / "gate0"
    / "heldout_split.json"
)


class HeldoutFilter:
    """Load a heldout_split.json and provide membership / filtering helpers.

    Args:
        split_path: Path to the split JSON. Defaults to the canonical
            eval/data/gate0/heldout_split.json checked into the repo.
    """

    def __init__(self, split_path: Path | str | None = None) -> None:
        path = Path(split_path) if split_path is not None else _DEFAULT_SPLIT
        raw = json.loads(path.read_text(encoding="utf-8"))
        self._heldout: frozenset[str] = frozenset(raw.get("heldout_project_ids", []))

    @property
    def heldout_ids(self) -> frozenset[str]:
        """Immutable set of held-out project_ids."""
        return self._heldout

    def is_heldout(self, project_id: str) -> bool:
        """Return True when *project_id* is in the held-out set."""
        return project_id in self._heldout

    def filter_files(
        self,
        files: list[Path],
        *,
        project_id_fn: Callable[[Path], str],
    ) -> list[Path]:
        """Return the subset of *files* whose project_id is NOT held out.

        Files for which *project_id_fn* returns an empty string are kept
        (conservative: unknown title is not treated as held-out).
        """
        result = []
        for f in files:
            pid = project_id_fn(f)
            if pid and self.is_heldout(pid):
                continue
            result.append(f)
        return result


def load_heldout_ids(split_path: Path | str | None = None) -> frozenset[str]:
    """Convenience: return the heldout_project_ids set from the split file."""
    return HeldoutFilter(split_path).heldout_ids

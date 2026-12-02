"""Coverage matrix and gap report for the RC3 eval case set (#1076 R2, R3).

    python -m scripts.rc3_eval.coverage [--split] [--include-drafts]

Requirement is per value of each dimension (genre, position, length band, paragraph split, brief), never per
combination, unless a combination is named under ``combinations:`` in ``coverage.yaml``. Held-out cases are counted
from ``split.yaml`` (their coverage is recorded there per series), never fetched.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from scripts.rc3_eval.case import COVERAGE_PATH, REPO_ROOT, Case, load_cases

SPLIT_PATH = REPO_ROOT / "eval" / "data" / "rc3" / "split.yaml"
DIMENSIONS = ("genre", "position", "length", "split", "brief")
# Fields a case must set to be placed in the matrix (#1076 R4).
COVERAGE_FIELDS = ("series", "chapter", "sub_genre", "brief_id")
SIDES = ("train", "held_out")


def load_matrix(path: Path | str = COVERAGE_PATH) -> dict[str, Any]:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}


def load_split(path: Path | str = SPLIT_PATH) -> dict[str, Any] | None:
    path = Path(path)
    if not path.is_file():
        return None
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def length_band(chars: int, bands: dict[str, list[int | None]]) -> str | None:
    """The band whose ``[from, to)`` holds ``chars``; ``to: null`` is open."""
    for name, (low, high) in bands.items():
        if chars >= (low or 0) and (high is None or chars < high):
            return name
    return None


def values(case: Case, matrix: dict[str, Any]) -> dict[str, str | None]:
    """Per-case value on each dimension (R2). ``None`` when the case doesn't say."""
    bands = ((matrix.get("dimensions") or {}).get("length") or {}).get("bands") or {}
    if case.chapter is None:
        position = None
    else:
        position = "first" if case.chapter == 1 else "later"
    return {
        "genre": case.genre,
        "position": position,
        "length": length_band(len(case.source_text), bands) if bands else None,
        "split": case.paragraph_split,
        "brief": case.brief_id,
    }


def missing_fields(case: Case) -> list[str]:
    return [f for f in COVERAGE_FIELDS if getattr(case, f) in (None, "")]


@dataclass
class Row:
    dimension: str
    value: str  # for a named combination: "genre=horror, position=later"
    counts: dict[str, int]  # side -> count; the single side "all" without a split
    minimum: int
    below: list[str] = field(default_factory=list)  # sides under the minimum


@dataclass
class Report:
    sides: list[str]
    rows: list[Row]
    missing: dict[str, list[str]]  # case_id -> coverage fields not set
    unassigned: list[str]  # case ids whose series isn't in split.yaml (only with a split)

    @property
    def gaps(self) -> list[Row]:
        return [r for r in self.rows if r.below]


def _side_of(case: Case, split: dict[str, Any]) -> str | None:
    entry = (split.get("series") or {}).get(case.series or "")
    return entry.get("side") if entry else None


def _held_out_values(split: dict[str, Any]) -> list[tuple[str, dict[str, str | None]]]:
    out = []
    for entry in (split.get("series") or {}).values():
        if (entry or {}).get("side") != "held_out":
            continue
        for case_id, vals in ((entry or {}).get("cases") or {}).items():
            out.append((case_id, {d: (vals or {}).get(d) for d in DIMENSIONS}))
    return out


def report(cases: list[Case], matrix: dict[str, Any], split: dict[str, Any] | None = None) -> Report:
    """Counts per required value (per side when ``split`` is given), below-minimum marks, and cases missing fields.

    Without a split every case is counted once, under ``all``, against the minimum. With one, train cases come from
    ``cases`` (placed by their series), held-out cases from the split file, and each side is held to the minimum.
    """
    sides = list(SIDES) if split is not None else ["all"]
    # (side, case values) for every case counted.
    placed: list[tuple[str, dict[str, str | None]]] = []
    unassigned: list[str] = []
    missing: dict[str, list[str]] = {}
    for case in cases:
        if m := missing_fields(case):
            missing[case.case_id] = m
        vals = values(case, matrix)
        if split is None:
            placed.append(("all", vals))
            continue
        side = _side_of(case, split)
        if side == "train":
            placed.append(("train", vals))
        elif side == "held_out":
            continue  # counted from split.yaml below, never from the case
        else:
            unassigned.append(case.case_id)
    if split is not None:
        placed += [("held_out", vals) for _, vals in _held_out_values(split)]

    default_min = int(matrix.get("min_per_side", 1))
    rows: list[Row] = []
    for dim, spec in (matrix.get("dimensions") or {}).items():
        required = spec.get("required") or []
        minimum = int(spec.get("min_per_side", default_min))
        counted = Counter((side, vals.get(dim)) for side, vals in placed)
        for value in required:
            counts = {s: counted[(s, value)] for s in sides}
            rows.append(Row(dim, value, counts, minimum, [s for s in sides if counts[s] < minimum]))
    for combo in matrix.get("combinations") or []:
        combo = dict(combo)
        minimum = int(combo.pop("min_per_side", default_min))
        counts = {s: sum(1 for side, v in placed if side == s and all(v.get(d) == x for d, x in combo.items())) for s in sides}
        label = ", ".join(f"{d}={x}" for d, x in combo.items())
        rows.append(Row("combination", label, counts, minimum, [s for s in sides if counts[s] < minimum]))
    return Report(sides, rows, missing, unassigned)


def render(rep: Report, matrix_version: Any = None) -> str:
    head = ["dimension", "value", *rep.sides, "min", "status"]
    table = [head]
    for r in rep.rows:
        status = "GAP: " + ", ".join(r.below) if r.below else "ok"
        table.append([r.dimension, r.value, *(str(r.counts[s]) for s in rep.sides), str(r.minimum), status])
    widths = [max(len(row[i]) for row in table) for i in range(len(head))]
    lines = [f"coverage matrix v{matrix_version}" if matrix_version is not None else "coverage matrix"]
    lines += ["  ".join(c.ljust(w) for c, w in zip(row, widths)).rstrip() for row in table]
    lines.append("")
    lines.append(f"{len(rep.gaps)} of {len(rep.rows)} required values below their minimum")
    if rep.unassigned:
        lines.append(f"not in split.yaml ({len(rep.unassigned)}): {', '.join(rep.unassigned)}")
    if rep.missing:
        lines.append(f"cases missing coverage fields ({len(rep.missing)}):")
        lines += [f"  {cid}: {', '.join(f)}" for cid, f in sorted(rep.missing.items())]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--split", action="store_true", help="count per side, using split.yaml")
    parser.add_argument("--include-drafts", action="store_true", help="count draft cases too")
    args = parser.parse_args(argv)
    matrix = load_matrix()
    split = None
    if args.split:
        split = load_split()
        if split is None:
            print(f"--split: {SPLIT_PATH} does not exist yet", file=sys.stderr)
            return 2
    cases = load_cases(include_drafts=args.include_drafts)
    print(render(report(cases, matrix, split), matrix.get("version")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

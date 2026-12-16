"""Train / held-out split of the RC3 eval case set, by series (#1076 H1, S11).

    python -m scripts.rc3_eval.split propose --seed N [--include-drafts] [--target 0.33] [--out PATH]
    python -m scripts.rc3_eval.split check [--include-drafts] [--against PATH]

``propose`` writes a proposal (default ``.rc3_eval/split.proposal.yaml``) and prints coverage per side. A person
reviews it with the quality owner before it is copied to ``eval/data/rc3/split.yaml`` and committed:

- every phase-1 series (#1073 S9) and every series with a #1072 rule case is train;
- series already in ``split.yaml`` keep their side, and its ``moves`` are kept;
- the rest are assigned, seeded, so that about ``--target`` of the cases are held-out and each required coverage value
  meets ``min_per_side`` on both sides (as nearly as the cases allow; the printed table shows any gap).

``check`` refuses (exit 1): a series on both sides, a phase-1 or #1072 source series on held-out, a held-out -> train
move undone or rewritten, and a required value below ``min_per_side`` on either side. It compares with the committed
``split.yaml`` (``git show HEAD:``) unless ``--against`` names another file.

A case holds #1072 rule items when its folder has a ``corrections.yaml`` with entries (what
``scripts.rc3_corrections.export`` writes now), or an item's text starts with ``[R`` (the older ``export.tag`` form,
spec Fact 7).
"""

from __future__ import annotations

import argparse
import random
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from scripts.rc3_eval import coverage as cov
from scripts.rc3_eval.case import BACKEND_ROOT, CASE_ROOTS, REPO_ROOT, Case, load_cases

SPLIT_PATH = cov.SPLIT_PATH
PROPOSAL_PATH = BACKEND_ROOT / ".rc3_eval" / "split.proposal.yaml"
CORRECTIONS_SIDECAR = "corrections.yaml"  # scripts.rc3_corrections.export.SIDECAR
RULE_TAG = "[R"
DEFAULT_TARGET = 1 / 3
RESTARTS = 64

# The first set (#1073 S9). Their series stay on train (S11, Q7): they have been read closely while tuning.
PHASE_1_CASES = frozenset({
    "narin_ep01", "anicenter_ep01", "galatea_ep01", "unnie_ep01", "youhateme_ep01", "guest_ep01", "suwan_ep01",
    "devilhunt_ep01", "geomma_ep01", "grf_ep01", "see_ghost_ep01", "quest_ep01", "surgeon_ep01", "forest_ep01",
})

REASON_PHASE_1 = "phase 1 (Q7)"
REASON_RULES = "#1072 rule items (S11)"

Side = Literal["train", "held_out"]


# --- split.yaml model (S11) ------------------------------------------------------------------------------------------


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class HeldOutCase(_Model):
    """A held-out case's coverage, kept here so the gap report counts it without fetching the case (R3)."""

    genre: str | None = None
    position: str | None = None
    length: str | None = None
    split: str | None = None
    brief: str | None = None


class SeriesEntry(_Model):
    side: Side
    reason: str | None = None
    since: date
    cases: dict[str, HeldOutCase] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _cases_only_held_out(self) -> SeriesEntry:
        if self.cases and self.side != "held_out":
            raise ValueError("cases: only a held-out series records its cases here")
        return self


class Move(_Model):
    series: str
    from_: Side = Field(alias="from")
    to: Side
    reason: str
    date: date

    @model_validator(mode="after")
    def _held_out_to_train(self) -> Move:
        if (self.from_, self.to) != ("held_out", "train"):
            raise ValueError(f"{self.series}: a series moves only held_out -> train, never {self.from_} -> {self.to}")
        return self


class Split(_Model):
    held_out_version: int = Field(ge=1)
    series: dict[str, SeriesEntry] = Field(default_factory=dict)
    moves: list[Move] = Field(default_factory=list)

    def side(self, series: str | None) -> Side | None:
        entry = self.series.get(series or "")
        return entry.side if entry else None

    def to_yaml_dict(self) -> dict[str, Any]:
        """Plain data for ``yaml.safe_dump``: ``from`` spelled as in the file, empty ``cases`` left out."""
        out = self.model_dump(mode="json", by_alias=True)
        for entry in out["series"].values():
            if not entry["cases"]:
                del entry["cases"]
            if entry["reason"] is None:
                del entry["reason"]
        return out


def parse_split(raw: dict[str, Any] | None, label: str = "split.yaml") -> Split:
    try:
        return Split.model_validate(raw or {})
    except ValidationError as err:
        problems = "; ".join(f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in err.errors())
        raise ValueError(f"{label}: {problems}") from err


def load_split(path: Path | str = SPLIT_PATH) -> Split | None:
    path = Path(path)
    if not path.is_file():
        return None
    return parse_split(yaml.safe_load(path.read_text(encoding="utf-8")), str(path))


def committed_split(path: Path = SPLIT_PATH) -> Split | None:
    """``split.yaml`` as committed at ``HEAD``; ``None`` when it isn't committed yet (or git isn't there)."""
    rel = path.resolve().relative_to(REPO_ROOT).as_posix()
    try:
        out = subprocess.run(["git", "show", f"HEAD:{rel}"], cwd=REPO_ROOT, capture_output=True, text=True,
                             check=True, encoding="utf-8")
    except (OSError, subprocess.CalledProcessError):
        return None
    return parse_split(yaml.safe_load(out.stdout), f"HEAD:{rel}")


# --- which series are fixed to train ---------------------------------------------------------------------------------


def _strings(node: Any):
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for v in node.values():
            yield from _strings(v)
    elif isinstance(node, list):
        for v in node:
            yield from _strings(v)


def has_rule_items(directory: Path) -> bool:
    """True when the case holds #1072 rule items (see the module docstring). Reads the folder, drafts included."""
    sidecar = directory / CORRECTIONS_SIDECAR
    if sidecar.is_file() and (yaml.safe_load(sidecar.read_text(encoding="utf-8")) or []):
        return True
    raw = yaml.safe_load((directory / "case.yaml").read_text(encoding="utf-8")) or {}
    items = [raw.get("contract"), raw.get("answer_key")]
    return any(s.lstrip().startswith(RULE_TAG) for s in _strings(items))


@dataclass
class Fixed:
    """Series that must be train, with why; and case folders whose series can't be told."""

    train: dict[str, str] = field(default_factory=dict)  # series -> reason
    unplaced: list[str] = field(default_factory=list)  # "case_id: why"


def fixed_train(roots: tuple[Path, ...] | list[Path] = CASE_ROOTS) -> Fixed:
    """Phase-1 and #1072 source series, read from every case folder (drafts too: export writes drafts)."""
    fixed = Fixed()
    for root in roots:
        if not Path(root).is_dir():
            continue
        for sub in sorted(p for p in Path(root).iterdir() if (p / "case.yaml").exists()):
            raw = yaml.safe_load((sub / "case.yaml").read_text(encoding="utf-8")) or {}
            series = raw.get("series")
            reason = None
            if sub.name in PHASE_1_CASES:
                reason = REASON_PHASE_1
            elif has_rule_items(sub):
                reason = REASON_RULES
            if reason is None:
                continue
            if not series:
                fixed.unplaced.append(f"{sub.name}: {reason}, but no series set, so its series can't be kept on train")
            else:
                fixed.train.setdefault(series, reason)
    return fixed


# --- scoring an assignment ---------------------------------------------------------------------------------------


@dataclass
class _Need:
    label: str
    minimum: int
    match: dict[str, str]  # dimension -> value; one entry, or a named combination


def _needs(matrix: dict[str, Any]) -> list[_Need]:
    default_min = int(matrix.get("min_per_side", 1))
    needs = []
    for dim, spec in (matrix.get("dimensions") or {}).items():
        minimum = int(spec.get("min_per_side", default_min))
        needs += [_Need(f"{dim}={v}", minimum, {dim: v}) for v in spec.get("required") or []]
    for combo in matrix.get("combinations") or []:
        combo = dict(combo)
        minimum = int(combo.pop("min_per_side", default_min))
        needs.append(_Need(", ".join(f"{d}={x}" for d, x in combo.items()), minimum, combo))
    return needs


def _vector(vals_list: list[dict[str, str | None]], needs: list[_Need]) -> list[int]:
    return [sum(all(v.get(d) == x for d, x in n.match.items()) for v in vals_list) for n in needs]


# --- propose ---------------------------------------------------------------------------------------------------------


@dataclass
class Proposal:
    split: Split
    seed: int
    target_cases: int
    held_out_cases: int
    shortfall: int


def propose(
    cases: list[Case],
    matrix: dict[str, Any],
    seed: int,
    *,
    existing: Split | None = None,
    fixed: dict[str, str] | None = None,
    target: float = DEFAULT_TARGET,
    today: date | None = None,
) -> Proposal:
    """Assign every series of ``cases`` not already placed (S11). Deterministic for a seed.

    Series in ``existing`` keep their side (held-out cases already recorded there stay counted), ``fixed`` series are
    train, and the rest are searched: random starts from ``seed``, each improved by moving one series at a time while
    that lowers the shortfall below the minimums, then the distance from ``target`` of all cases held-out.
    """
    today = today or date.today()
    fixed = fixed or {}
    no_series = [c.case_id for c in cases if not c.series]
    if no_series:
        raise ValueError(f"cases without a series can't be split: {', '.join(sorted(no_series))}")
    existing = existing or Split(held_out_version=1)
    needs = _needs(matrix)

    by_series: dict[str, list[Case]] = {}
    for c in cases:
        by_series.setdefault(c.series, []).append(c)

    entries: dict[str, SeriesEntry] = {name: e.model_copy(deep=True) for name, e in existing.series.items()}
    for name, reason in sorted(fixed.items()):
        if name in by_series and name not in entries:
            entries[name] = SeriesEntry(side="train", reason=reason, since=today)
    free = sorted(s for s in by_series if s not in entries)

    # Fixed part of the counts: placed series' cases in the repo (train), and held-out cases recorded in the split.
    placed_train = [cov.values(c, matrix) for s, cs in by_series.items() if s in entries
                    and entries[s].side == "train" for c in cs]
    placed_held = [{d: getattr(v, d) for d in cov.DIMENSIONS}
                   for e in entries.values() if e.side == "held_out" for v in e.cases.values()]
    base: dict[Side, list[int]] = {"train": _vector(placed_train, needs), "held_out": _vector(placed_held, needs)}
    vals = {s: [cov.values(c, matrix) for c in by_series[s]] for s in free}
    vectors = {s: _vector(vals[s], needs) for s in free}
    sizes = {s: len(by_series[s]) for s in free}
    total = len(placed_train) + len(placed_held) + sum(sizes.values())
    target_cases = round(total * target)

    def score(held: set[str]) -> tuple[int, float]:
        """(shortfall below the minimums over both sides, distance from the held-out case target); lower is better."""
        counts = {side: list(vec) for side, vec in base.items()}
        for s in free:
            side: Side = "held_out" if s in held else "train"
            counts[side] = [a + b for a, b in zip(counts[side], vectors[s])]
        short = sum(max(0, n.minimum - counts[side][i]) for side in counts for i, n in enumerate(needs))
        held_cases = len(placed_held) + sum(sizes[s] for s in held)
        return short, abs(held_cases - target_cases)

    rng = random.Random(seed)
    best: tuple[tuple[int, float], list[str]] | None = None
    for _ in range(RESTARTS if free else 1):
        order = free[:]
        rng.shuffle(order)
        held: set[str] = set()
        for s in order:  # greedy fill toward the target, in a random order
            if len(placed_held) + sum(sizes[x] for x in held) + sizes[s] <= target_cases:
                held.add(s)
        current = score(held)
        improved = True
        while improved:
            improved = False
            for s in order:
                trial = held ^ {s}
                got = score(trial)
                if got < current:
                    held, current, improved = trial, got, True
        key = (current, sorted(held))
        if best is None or key < best:
            best = key

    held = set(best[1]) if best else set()
    for s in free:
        if s in held:
            recorded = {c.case_id: HeldOutCase(**cov.values(c, matrix)) for c in by_series[s]}
            entries[s] = SeriesEntry(side="held_out", reason=f"proposed, seed {seed}", since=today, cases=recorded)
        else:
            entries[s] = SeriesEntry(side="train", reason=f"proposed, seed {seed}", since=today)
    split = Split(held_out_version=existing.held_out_version, series=dict(sorted(entries.items())),
                  moves=list(existing.moves))
    shortfall, _ = score(held)
    return Proposal(split, seed, target_cases, len(placed_held) + sum(sizes[s] for s in held), shortfall)


def render_proposal(p: Proposal, cases: list[Case], matrix: dict[str, Any]) -> str:
    sides = {"train": 0, "held_out": 0}
    for e in p.split.series.values():
        sides[e.side] += 1
    rep = cov.report(cases, matrix, p.split.to_yaml_dict())
    return "\n".join([
        f"proposal, seed {p.seed}: {sides['train']} series train, {sides['held_out']} held-out; "
        f"{p.held_out_cases} held-out cases (target {p.target_cases})",
        cov.render(rep, matrix.get("version")),
    ])


def proposal_text(p: Proposal) -> str:
    header = (
        f"# split.py propose --seed {p.seed} (#1076 S11). A PROPOSAL: review it with the quality owner, then copy it\n"
        f"# to eval/data/rc3/split.yaml and commit. Shortfall below the coverage minimums: {p.shortfall}.\n"
    )
    return header + yaml.safe_dump(p.split.to_yaml_dict(), sort_keys=False, allow_unicode=True)


# --- check (H1) ------------------------------------------------------------------------------------------------------


@dataclass
class CheckResult:
    problems: list[str]
    warnings: list[str]

    @property
    def ok(self) -> bool:
        return not self.problems


def check(
    split: Split,
    cases: list[Case],
    matrix: dict[str, Any],
    *,
    fixed: Fixed | None = None,
    previous: Split | None = None,
) -> CheckResult:
    """The H1 rules. ``cases`` are the cases in the repo; held-out cases count from ``split`` (never fetched)."""
    problems: list[str] = []
    warnings: list[str] = []
    fixed = fixed or Fixed()

    # A series on both sides: one case under two series, or a repo case whose series disagrees with the split.
    owner: dict[str, str] = {}
    for name, entry in split.series.items():
        for case_id in entry.cases:
            if case_id in owner:
                problems.append(f"{case_id} is recorded under two series: {owner[case_id]} and {name}")
            owner[case_id] = name
    for c in cases:
        side = split.side(c.series)
        if not c.series:
            problems.append(f"{c.case_id}: no series, so it can't be placed")
        elif side is None:
            problems.append(f"{c.case_id}: series {c.series!r} is not in split.yaml")
        if c.case_id in owner and owner[c.case_id] != c.series:
            problems.append(f"{c.case_id}: in the repo under series {c.series!r}, but held-out under {owner[c.case_id]!r}")
        elif side == "held_out":
            if c.case_id in owner:
                warnings.append(f"{c.case_id}: held-out but still in the repo; run heldout.py put")
            else:
                problems.append(f"{c.case_id}: series {c.series!r} is held-out, but the case isn't recorded under "
                                f"its cases (and so isn't counted)")

    # Phase-1 and #1072 source series stay on train.
    for name, reason in sorted(fixed.train.items()):
        if split.side(name) == "held_out":
            problems.append(f"series {name!r} is held-out, but must be train: {reason}")
    problems += fixed.unplaced

    # Moves go held_out -> train only, and are never undone or rewritten.
    for m in split.moves:
        if split.side(m.series) != "train":
            problems.append(f"series {m.series!r} moved to train on {m.date} ({m.reason}), but is "
                            f"{split.side(m.series) or 'missing'} now")
    if previous is not None:
        prev_moves = [m.model_dump() for m in previous.moves]
        if [m.model_dump() for m in split.moves[: len(prev_moves)]] != prev_moves:
            problems.append("moves: entries already committed were changed or removed; moves only grow")
        moved_now = {m.series for m in split.moves[len(prev_moves):]}
        for name, entry in previous.series.items():
            now = split.side(name)
            if now is None:
                problems.append(f"series {name!r} was {entry.side} and has been removed")
            elif entry.side == "train" and now == "held_out":
                problems.append(f"series {name!r} was train and is held-out now; a series never moves to held-out")
            elif entry.side == "held_out" and now == "train" and name not in moved_now:
                problems.append(f"series {name!r} moved held-out -> train without a moves entry")
        if split.held_out_version < previous.held_out_version:
            problems.append(f"held_out_version went back from {previous.held_out_version} to {split.held_out_version}")

    # Every required value at its minimum on both sides.
    rep = cov.report(cases, matrix, split.to_yaml_dict())
    for r in rep.gaps:
        got = ", ".join(f"{s} {r.counts[s]}" for s in r.below)
        problems.append(f"{r.dimension} {r.value}: below the minimum {r.minimum} on {got}")
    return CheckResult(problems, warnings)


# --- CLI -------------------------------------------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("propose", help="propose a split of the series not yet placed")
    p.add_argument("--seed", type=int, required=True)
    p.add_argument("--target", type=float, default=DEFAULT_TARGET, help="share of cases held-out (default 1/3)")
    p.add_argument("--out", type=Path, default=PROPOSAL_PATH)
    p.add_argument("--include-drafts", action="store_true", help="place draft cases too")
    p = sub.add_parser("check", help="check split.yaml against the H1 rules")
    p.add_argument("--against", type=Path, help="the earlier split to compare with (default: split.yaml at HEAD)")
    p.add_argument("--include-drafts", action="store_true", help="check draft cases too")
    args = parser.parse_args(argv)

    try:
        matrix = cov.load_matrix()
        cases = load_cases(include_drafts=args.include_drafts)
        fixed = fixed_train()
        if args.command == "propose":
            if not 0 < args.target < 1:
                raise ValueError("--target is a share between 0 and 1")
            if fixed.unplaced:
                raise ValueError("fix these first: " + "; ".join(fixed.unplaced))
            proposal = propose(cases, matrix, args.seed, existing=load_split(), fixed=fixed.train,
                               target=args.target)
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(proposal_text(proposal), encoding="utf-8")
            print(render_proposal(proposal, cases, matrix))
            print(f"\nwrote {args.out}; review it, then copy it to {SPLIT_PATH} and commit")
            return 0
        split = load_split()
        if split is None:
            print(f"{SPLIT_PATH} does not exist yet; run propose first", file=sys.stderr)
            return 2
        previous = load_split(args.against) if args.against else committed_split()
        result = check(split, cases, matrix, fixed=fixed, previous=previous)
    except ValueError as err:
        print(err, file=sys.stderr)
        return 2
    for w in result.warnings:
        print(f"warning: {w}")
    for problem in result.problems:
        print(f"REFUSED: {problem}")
    if previous is None:
        print("no earlier split to compare with (not committed yet); moves checked within the file only")
    print("ok" if result.ok else f"{len(result.problems)} problem(s)")
    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

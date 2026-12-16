"""#1079 S11, L4: the experiment file of one optimizer run, ``eval/experiments/O<NNN>.yaml``.

Written after every generation and after a stop, so a run that ends early keeps its log. Committed, so it holds generic
text only: block lines and hypotheses are written only when they hold no case name, entity ID or neutral label (the
guards' ``name_hits``), and a names rejection is logged by line ID, without the name it found. Reflector inputs and
outputs, and the run records (train text), stay under ``.rc3_eval/optimizer/O<run>/``.

People fill in ``promotion``, ``decision`` and ``decided_by`` (spec S12); the optimizer never writes them after the
first write, and carries them over when it rewrites the file.
"""

from __future__ import annotations

import math
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, ValidationError

from scripts.rc3_eval import stats
from scripts.rc3_eval.case import REPO_ROOT
from scripts.rc3_optimizer import guards
from scripts.rc3_optimizer.candidate import OPTIMIZER_DIR, Candidate

EXPERIMENTS_DIR = REPO_ROOT / "eval" / "experiments"
_ID = re.compile(r"O(\d{3,})")
WITHHELD = "withheld: names"

PROMOTION_STEPS = ("held_out", "pd_check", "rules", "ship", "watch")


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Winner(_Model):
    id: str
    objective: float
    vs_seed: float
    noise_margin: float
    beyond_noise: bool


class Promotion(_Model):
    """S12, filled in by people. Each step is ``None`` until it is done, then a mapping with its result."""

    candidate: str | None = None  # the rc3_candidates name registered for the held-out run (S12.1)
    held_out: dict[str, Any] | None = None  # date, objective, vs_current, beyond_noise, guardrails_ok, passed
    pd_check: dict[str, Any] | None = None  # pairs, decisive, agree, passed (>= 75% on >= 20 decisive pairs)
    rules: list[str] = []  # the rules.yaml IDs accepted from the drafts (S12.3)
    shipped: dict[str, Any] | None = None  # date, 02 version
    watch: dict[str, Any] | None = None
    people_minutes: dict[str, float] = {}


class Experiment(_Model):
    id: str
    kind: Literal["optimizer"] = "optimizer"
    exploratory: bool
    status: Literal["running", "stopped", "interrupted"]
    stop: str | None = None
    started_at: datetime
    updated_at: datetime
    time_s: float
    settings: dict[str, Any]  # generations asked, seed, reflector model, stage sizes
    inputs: dict[str, Any]  # S10's fixed inputs, held-out names version
    budget: dict[str, Any]  # the ledger
    generations: list[dict[str, Any]]
    candidates: list[dict[str, Any]]
    seed: str | None = None
    best: Winner | None = None  # the best fully evaluated candidate other than the seed
    winner: Winner | None = None  # ``best`` when it beats the seed beyond noise; otherwise none
    promotion: Promotion = Promotion()
    decision: Literal["keep", "drop"] | None = None
    decided_by: str | None = None


# --- paths and IDs ---------------------------------------------------------------------------------------------------


def experiment_path(run: str, directory: Path | None = None) -> Path:
    return (directory or EXPERIMENTS_DIR) / f"O{run}.yaml"


def parse_id(value: str) -> str:
    """``O001`` or ``001`` -> ``001``."""
    match = _ID.fullmatch(value) or re.fullmatch(r"(\d{3,})", value)
    if not match:
        raise SystemExit(f"{value!r} is not an optimizer run ID such as O001")
    return match.group(1)


def next_run(directory: Path | None = None, runs_root: Path = OPTIMIZER_DIR) -> str:
    """One past the highest O-file or run directory, so a run's ID is never reused (even one that never wrote)."""
    numbers = [int(m.group(1)) for p in (directory or EXPERIMENTS_DIR).glob("O*.yaml") if (m := _ID.fullmatch(p.stem))]
    if runs_root.is_dir():
        numbers += [int(m.group(1)) for p in runs_root.iterdir() if (m := _ID.fullmatch(p.name))]
    return f"{max(numbers, default=0) + 1:03d}"


def load(path: Path | str) -> Experiment:
    path = Path(path)
    if not path.is_file():
        raise SystemExit(f"{path} not found")
    try:
        exp = Experiment.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    except ValidationError as exc:
        problems = "\n  ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
        raise SystemExit(f"{path}: not a valid optimizer experiment:\n  {problems}") from exc
    if exp.id != path.stem:
        raise SystemExit(f"{path}: id {exp.id} does not match the file name")
    return exp


def save(exp: Experiment, directory: Path | None = None) -> Path:
    path = experiment_path(parse_id(exp.id), directory)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = yaml.safe_dump(
        exp.model_dump(mode="json"), sort_keys=False, allow_unicode=True, default_flow_style=None, width=120
    )
    tmp = path.with_suffix(".yaml.tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)  # a kill mid-write leaves the previous generation's file, never half a file
    return path


# --- what a candidate looks like in the file -------------------------------------------------------------------------


def _clean(text: str | None, names: set[str]) -> str | None:
    if not text:
        return text
    return None if guards.name_hits([("x", text)], names) else text


def _round(x: Any) -> Any:
    return round(x, 6) if isinstance(x, float) and math.isfinite(x) else x


def _stage(scores: dict[str, Any] | None) -> dict[str, Any] | None:
    """A stage's scores without the raw per-run values: per-case means, counts, gain."""
    if not scores:
        return None
    per_case = {
        case: _round(sum(xs) / len(xs)) for case, xs in sorted((scores.get("per_case") or {}).items()) if xs
    }
    keep = ("objective", "repeats", "runs", "scored", "cost_usd", "complete", "gain", "parent_objective", "sampled")
    out = {k: _round(scores[k]) for k in keep if k in scores}
    out["per_case"] = per_case
    return out


def candidate_record(c: Candidate, names: set[str]) -> dict[str, Any]:
    """One candidate for the O-file (S11): its block and hypothesis only when they name nothing."""
    lines = [[lid, text] for lid, text in c.lines]
    withheld = []
    if any(_clean(text, names) is None for _, text in c.lines):
        lines = None  # type: ignore[assignment]
        withheld.append("lines")
    hypothesis = _clean(c.hypothesis, names)
    if hypothesis is None and c.hypothesis:
        withheld.append("hypothesis")
    guard = dict(c.guard) if c.guard else None
    if guard and guard.get("reason") == "names":
        # "<line ID>: <names found>" -> the line ID only.
        guard["detail"] = [d.split(":", 1)[0] for d in guard.get("detail") or []]
    edit = c.edit.to_dict() if c.edit else None
    if edit and "text" in edit:
        edit.pop("text")  # the text is the line of the same ID in ``lines``
    out = {
        "id": c.id, "generation": c.generation, "parents": list(c.parents), "status": c.status, "edit": edit,
        "lines": lines, "hypothesis": hypothesis, "guard": guard, "batch": _stage(c.batch), "full": _stage(c.full),
        "on_front": c.on_front,
    }
    if c.note:
        out["note"] = c.note if _clean(c.note, names) is not None else WITHHELD
    if withheld:
        out["withheld"] = withheld
    return out


# --- the winner ------------------------------------------------------------------------------------------------------


def is_seed(c: Candidate) -> bool:
    """The seed is generation 0 with no parents (its status moves on to ``full`` once evaluated)."""
    return c.generation == 0 and not c.parents


def _complete_full(c: Candidate) -> bool:
    return bool(c.full and c.full.get("complete", True) and isinstance(c.full.get("objective"), (int, float)))


def _means(c: Candidate) -> dict[str, float]:
    return {case: sum(xs) / len(xs) for case, xs in ((c.full or {}).get("per_case") or {}).items() if xs}


def compare(c: Candidate, seed: Candidate, pooled_variance: float) -> Winner | None:
    """``c`` against the seed on the train cases both have: the mean difference and the 95% noise margin."""
    mine, theirs = _means(c), _means(seed)
    shared = sorted(set(mine) & set(theirs))
    if not shared:
        return None
    delta = sum(mine[k] - theirs[k] for k in shared) / len(shared)
    repeats_a = int((c.full or {}).get("repeats") or 1)
    repeats_b = int((seed.full or {}).get("repeats") or 1)
    margin = stats.Z_95 * stats.standard_error(pooled_variance, repeats_a, repeats_b, len(shared))
    return Winner(
        id=c.id, objective=round(float(c.full["objective"]), 6), vs_seed=round(delta, 6),  # type: ignore[index]
        noise_margin=round(margin, 6), beyond_noise=delta > margin,
    )


def best_and_winner(candidates: list[Candidate], pooled_variance: float) -> tuple[Winner | None, Winner | None]:
    """The best fully evaluated non-seed candidate by its objective, and it again as the winner when it beats the seed
    beyond noise."""
    seed = next((c for c in candidates if is_seed(c)), None)
    if seed is None or not _complete_full(seed):
        return None, None
    rivals = [c for c in candidates if c.id != seed.id and _complete_full(c)]
    if not rivals:
        return None, None
    top = max(rivals, key=lambda c: (float(c.full["objective"]), -candidates.index(c)))  # type: ignore[index]
    best = compare(top, seed, pooled_variance)
    return best, best if best and best.beyond_noise else None


# --- the writer ------------------------------------------------------------------------------------------------------


class Writer:
    """``after_generation`` for ``loop.run``: rewrites the O-file from the run's state each time (L4)."""

    def __init__(self, run: str, settings: dict[str, Any], exploratory: bool, extra_inputs: dict[str, Any] | None = None,
                 directory: Path | None = None) -> None:
        self.run = run
        self.settings = settings
        self.exploratory = exploratory
        self.extra_inputs = extra_inputs or {}
        self.directory = directory
        self.started_at = datetime.now(UTC)
        self._clock = time.monotonic()
        self.path = experiment_path(run, directory)

    def build(self, state: Any, status: str | None = None) -> Experiment:
        elapsed = round(time.monotonic() - self._clock, 2)
        for entry in state.generations:
            if "front" in entry:  # finished: stamp when, for the report's time per generation
                entry.setdefault("elapsed_s", elapsed)
        candidates = state.store.load()
        names = state.names
        best, winner = best_and_winner(candidates, state.noise.pooled_variance)
        previous = load(self.path) if self.path.is_file() else None
        seed = next((c.id for c in candidates if is_seed(c)), None)
        return Experiment(
            id=f"O{self.run}",
            exploratory=self.exploratory,
            status=status or ("stopped" if state.stop else "running"),
            stop=state.stop,
            started_at=self.started_at,
            updated_at=datetime.now(UTC),
            time_s=elapsed,
            settings=self.settings,
            inputs={"noise": state.noise.record(), **state.fixed, **self.extra_inputs},
            budget=state.ledger.record(),
            generations=[dict(g) for g in state.generations],
            candidates=[candidate_record(c, names) for c in candidates],
            seed=seed,
            best=best,
            winner=winner,
            # People's part is kept as they wrote it.
            promotion=previous.promotion if previous else Promotion(),
            decision=previous.decision if previous else None,
            decided_by=previous.decided_by if previous else None,
        )

    def __call__(self, state: Any, status: str | None = None) -> Path:
        return save(self.build(state, status), self.directory)

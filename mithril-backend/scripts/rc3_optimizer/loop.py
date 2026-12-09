"""#1079 S5-S7, S9, S10, L2, L3: the optimizer's loop: the front, one generation, the budget and the fixed inputs.

- **Front (S5).** A candidate is on the front when, on some train case, its mean objective over repeats beats every
  other fully evaluated candidate's by more than that case's noise (#1075 ``stats``). Parents are drawn from it,
  weighted by the cases each one wins.
- **A generation (S6, S7).** A new batch of train cases; proposals by reflection on a parent's failures, and every
  third generation one merge; the guards; survivors on the batch (1 repeat); the 2 with the largest gain over their
  parent on all train cases (3 repeats). Every third generation one of those slots goes to a random batch failure, to
  measure how often the batch drops a good candidate.
- **Stops (S9, S10, L2, L3).** Before a set of local runs, its cost is estimated from the mean cost per run; the run
  stops before one that would cross the budget. The fixed inputs are recorded at start and checked before every
  generation. And it stops at the generation cap.

Local runs go through a ``Runner`` (``local_runner`` binds #1078's ``run_local``), so tests pass a fake. Run records
(train text) are kept under ``.rc3_eval/optimizer/O<run>/runs/``, never in the O-file.
"""

from __future__ import annotations

import dataclasses
import json
import math
import random
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from scripts.rc3_eval import stats
from scripts.rc3_optimizer import guards, reflect
from scripts.rc3_optimizer.candidate import Candidate, Line, Store

BATCH_SIZE = 10
PROPOSALS = 10
FULL_SLOTS = 2
BATCH_REPEATS = 1
FULL_REPEATS = 3
MERGE_EVERY = 3
SAMPLE_EVERY = 3

# (cases, candidate, repeats, dollars left or None) -> run_local's results
Runner = Callable[[list[Any], Candidate, int, float | None], Awaitable[dict[str, Any]]]

STOP_BUDGET = "budget"
STOP_GENERATIONS = "generations"
STOP_INPUTS = "inputs_changed"


class Stop(Exception):  # noqa: N818 - a stop is the loop's normal ending, not an error
    """Ends the run; ``reason`` goes into the log (``budget``, ``inputs_changed: …``, ``generations``)."""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = f"{reason}: {detail}" if detail else reason


# --- noise -----------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Noise:
    """The objective's noise (#1075's table): pooled variance, and per-case variance where a case has its own."""

    pooled_variance: float
    per_case: dict[str, float] = field(default_factory=dict)
    version: int | None = None
    digest: str | None = None

    def margin(self, case_id: str, runs_a: int, runs_b: int) -> float:
        """How far apart two means of one case, over ``runs_a`` and ``runs_b`` runs, must be to be beyond noise."""
        var = self.per_case.get(case_id, self.pooled_variance)
        return stats.Z_95 * stats.standard_error(var, max(runs_a, 1), max(runs_b, 1), 1)

    def record(self) -> dict[str, Any]:
        return {"version": self.version, "digest": self.digest, "pooled_variance": self.pooled_variance}


def load_noise(objective: Any, path: Path | None = None) -> Noise:
    """The objective row of #1075's noise table, refused when it was measured on another objective."""
    from scripts.rc3_eval import noise, study

    path = path or noise.NOISE_PATH
    if not path.is_file():
        raise SystemExit(f"{path} not found; the front needs #1075's noise table (run noise.py)")
    row = json.loads(path.read_text(encoding="utf-8")).get("objective") or {}
    if row.get("version") != objective.version or row.get("digest") != study.objective_digest(objective):
        raise SystemExit(f"{path}: its objective row is not for objective v{objective.version}; re-run noise.py")
    if not isinstance(row.get("pooled_variance"), (int, float)):
        raise SystemExit(f"{path}: the objective row has no pooled variance")
    return Noise(float(row["pooled_variance"]), version=row["version"], digest=row["digest"])


# --- scores ----------------------------------------------------------------------------------------------------------


def _mean(xs: Iterable[float | None]) -> float | None:
    known = [x for x in xs if x is not None]
    return math.fsum(known) / len(known) if known else None


def per_case_values(runs: list[dict[str, Any]], objective: Any) -> dict[str, list[float]]:
    """The objective of every scored run, per case, read as every eval tool reads it (length as ``|ratio - 1|``)."""
    from scripts.rc3_eval import agreement
    from scripts.rc3_eval import objective as objective_mod

    out: dict[str, list[float]] = {}
    for run in runs:
        if run.get("status") != "scored" or not run.get("scores"):
            continue
        value = objective_mod.value(objective, agreement.run_values(run["scores"]))
        if value is not None:
            out.setdefault(run["case_id"], []).append(value)
    return out


def case_means(scores: dict[str, Any] | None) -> dict[str, float]:
    per_case = (scores or {}).get("per_case") or {}
    return {case: m for case, xs in per_case.items() if (m := _mean(xs)) is not None}


def mean_over(means: dict[str, float], cases: Iterable[str]) -> float | None:
    return _mean(means.get(c) for c in cases)


def _fully_scored(c: Candidate) -> bool:
    return bool(c.full and c.full.get("complete", True) and c.full.get("per_case"))


# --- the front (S5) --------------------------------------------------------------------------------------------------


def front(candidates: list[Candidate], noise: Noise) -> dict[str, list[str]]:
    """Front members -> the train cases each wins beyond noise.

    Only fully evaluated candidates count (S5). When no candidate wins any case beyond noise (they are all alike, or
    only one is evaluated), the front is the one with the best mean, winning no case, so there is always a parent.
    """
    full = [c for c in candidates if _fully_scored(c)]
    per_case = {c.id: c.full["per_case"] for c in full}  # type: ignore[index]
    wins: dict[str, list[str]] = {c.id: [] for c in full}
    case_ids = sorted({case for values in per_case.values() for case in values})
    for case in case_ids:
        entries = [
            (cid, m, len(values[case])) for cid, values in per_case.items()
            if values.get(case) and (m := _mean(values[case])) is not None
        ]
        for cid, mean, runs in entries:
            others = [(m, r) for other, m, r in entries if other != cid]
            if others and all(mean - m > noise.margin(case, runs, r) for m, r in others):
                wins[cid].append(case)
    members = {cid: won for cid, won in wins.items() if won}
    if not members and full:
        best = max(full, key=lambda c: (_mean(case_means(c.full).values()) or -math.inf, -int(c.id.rsplit("c", 1)[1])))
        members = {best.id: []}
    return members


def pick_parents(members: dict[str, list[str]], k: int, rng: random.Random) -> list[str]:
    """``k`` parents from the front, with replacement, weighted by the number of cases each wins (at least 1)."""
    if not members or k <= 0:
        return []
    ids = sorted(members)
    return rng.choices(ids, weights=[max(1, len(members[i])) for i in ids], k=k)


def merge_pair(members: dict[str, list[str]], rng: random.Random) -> tuple[str, str] | None:
    """S6: two front members that won different cases, or ``None`` when there are no such two."""
    ids = sorted(members)
    pairs = [
        (a, b) for i, a in enumerate(ids) for b in ids[i + 1:]
        if members[a] and members[b] and set(members[a]) != set(members[b])
    ]
    return rng.choice(pairs) if pairs else None


def neutral_case_names(cases: list[Any]) -> dict[str, str]:
    """Case ID -> "<genre> case <n>", numbered per genre: how the merge reads the cases a parent won (no names)."""
    out: dict[str, str] = {}
    counts: dict[str, int] = {}
    for case in sorted(cases, key=lambda c: c.case_id):
        counts[case.genre] = counts.get(case.genre, 0) + 1
        out[case.case_id] = f"{case.genre} case {counts[case.genre]}"
    return out


# --- the batch (S7) --------------------------------------------------------------------------------------------------


def draw_batch(cases: list[Any], size: int, rng: random.Random) -> list[Any]:
    """``size`` train cases, balanced across genres: shuffled within each genre, then taken a genre at a time."""
    by_genre: dict[str, list[Any]] = {}
    for case in sorted(cases, key=lambda c: c.case_id):
        by_genre.setdefault(case.genre, []).append(case)
    for group in by_genre.values():
        rng.shuffle(group)
    order = sorted(by_genre)
    rng.shuffle(order)
    out: list[Any] = []
    while len(out) < size and any(by_genre.values()):
        for genre in order:
            if by_genre[genre] and len(out) < size:
                out.append(by_genre[genre].pop())
    return out


def generation_rng(seed: int, generation: int) -> random.Random:
    return random.Random(seed * 100_003 + generation)


# --- budget (L2, S9) -------------------------------------------------------------------------------------------------


@dataclass
class Ledger:
    """The run's spending. ``usd`` is the budget (``None``: none). ``run_cost_usd`` is #1078's measured mean cost of
    one local run, used until this run has its own mean."""

    usd: float | None = None
    run_cost_usd: float | None = None
    spent_usd: float = 0.0
    runs: int = 0
    runs_usd: float = 0.0
    other_usd: float = 0.0  # reflection, merge and conflict calls

    def mean_run(self) -> float | None:
        return self.runs_usd / self.runs if self.runs else self.run_cost_usd

    def estimate(self, runs: int) -> float | None:
        mean = self.mean_run()
        return None if mean is None else runs * mean

    def would_exceed(self, runs: int) -> bool:
        """Whether ``runs`` more local runs would cross the budget by the mean. With no mean yet, ``run_local``'s own
        budget (given the dollars left) lets one run in at a time and stops before crossing."""
        if self.usd is None:
            return False
        if self.spent_usd >= self.usd:
            return True
        estimate = self.estimate(runs)
        return estimate is not None and self.spent_usd + estimate > self.usd

    def remaining(self) -> float | None:
        return None if self.usd is None else max(0.0, self.usd - self.spent_usd)

    def add_runs(self, results: dict[str, Any]) -> None:
        for run in results.get("runs") or []:
            cost = float(run.get("cost_usd") or 0.0)
            if run.get("calls"):
                self.runs += 1
                self.runs_usd += cost
            self.spent_usd += cost

    def spend(self, usd: float) -> None:
        self.other_usd += usd
        self.spent_usd += usd

    def record(self) -> dict[str, Any]:
        mean = self.mean_run()
        return {
            "usd": self.usd, "spent_usd": round(self.spent_usd, 6), "runs": self.runs,
            "runs_usd": round(self.runs_usd, 6), "other_usd": round(self.other_usd, 6),
            "mean_run_usd": round(mean, 6) if mean is not None else None,
        }


# --- fixed inputs (S10, L3) ------------------------------------------------------------------------------------------


def fixed_inputs(
    cases: list[Any], objective: Any, noise: Noise, judge_model: str, writer_model: str, setups: dict[str, Any],
    reflector_model: str,
) -> dict[str, Any]:
    """What must not change during a run (S10): case digests, the objective and noise table, the judge's model and
    templates, the writer's model and templates, every case's switches, and the reflector model."""
    from app.prompts.rc3_eval_answer import ACTIVE_RC3_EVAL_ANSWER_PROMPT as ANSWER
    from app.prompts.rc3_eval_grade import ACTIVE_RC3_EVAL_GRADE_PROMPT as GRADE
    from app.prompts.rc3_templates import (
        ACTIVE_RC3_ADAPTATION_SCRIPT_CANON_PROMPT,
        ACTIVE_RC3_ADAPTATION_SCRIPT_PROMPT,
        ACTIVE_RC3_STORY_UNDERSTANDING_CANON_PROMPT,
        ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT,
    )
    from scripts.rc3_eval import study
    from scripts.rc3_eval.case import case_digest

    def versions(*templates: Any) -> dict[str, str]:
        return {t.id: t.version for t in templates}

    return {
        "cases": {c.case_id: case_digest(c.directory) for c in sorted(cases, key=lambda c: c.case_id)},
        "objective": {"version": objective.version, "digest": study.objective_digest(objective)},
        "noise": noise.record(),
        "judge": {"model": judge_model, "templates": versions(ANSWER, GRADE)},
        "writer": {"model": writer_model, "templates": versions(
            ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT, ACTIVE_RC3_STORY_UNDERSTANDING_CANON_PROMPT,
            ACTIVE_RC3_ADAPTATION_SCRIPT_PROMPT, ACTIVE_RC3_ADAPTATION_SCRIPT_CANON_PROMPT,
        )},
        "switches": {
            cid: {**dataclasses.asdict(s.switches), "fidelity_contract": s.fidelity_contract}
            for cid, s in sorted(setups.items())
        },
        "reflector": {"model": reflector_model},
    }


def changed_inputs(recorded: dict[str, Any], now: dict[str, Any]) -> list[str]:
    """What moved, as ``key`` or ``key.sub`` (``cases.narin_ep01``), sorted."""
    out: list[str] = []
    for key in sorted(set(recorded) | set(now)):
        a, b = recorded.get(key), now.get(key)
        if a == b:
            continue
        if isinstance(a, dict) and isinstance(b, dict):
            out.extend(f"{key}.{sub}" for sub in sorted(set(a) | set(b)) if a.get(sub) != b.get(sub))
        else:
            out.append(key)
    return out


# --- the run's state -------------------------------------------------------------------------------------------------


@dataclass
class Settings:
    batch_size: int = BATCH_SIZE
    proposals: int = PROPOSALS
    full_slots: int = FULL_SLOTS
    batch_repeats: int = BATCH_REPEATS
    full_repeats: int = FULL_REPEATS
    merge_every: int = MERGE_EVERY
    sample_every: int = SAMPLE_EVERY


@dataclass
class State:
    """Everything one optimizer run shares. ``cases`` are train cases only; held-out names reach the guards only,
    inside ``names`` (S4, G5)."""

    store: Store
    cases: list[Any]
    objective: Any
    noise: Noise
    runner: Runner
    ask: reflect.Ask  # reflect and merge
    conflict: guards.ConflictAsk
    names: set[str]
    ledger: Ledger
    fixed: dict[str, Any]  # recorded at start (S10)
    inputs_now: Callable[[], dict[str, Any]] | None = None
    seed: int = 0
    settings: Settings = field(default_factory=Settings)
    say: Callable[[str], None] = print
    generations: list[dict[str, Any]] = field(default_factory=list)  # one log entry per generation run
    stop: str | None = None


def _runs_path(store: Store, cid: str, stage: str) -> Path:
    return store.directory / "runs" / f"{cid}.{stage}.json"


def save_runs(store: Store, cid: str, stage: str, runs: list[dict[str, Any]]) -> None:
    path = _runs_path(store, cid, stage)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(runs, ensure_ascii=False, default=str), encoding="utf-8")


def load_runs(store: Store, cid: str, stage: str) -> list[dict[str, Any]]:
    path = _runs_path(store, cid, stage)
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []


def check_inputs(state: State) -> None:
    """S10: stop when a fixed input moved since the run started."""
    if state.inputs_now is None:
        return
    moved = changed_inputs(state.fixed, state.inputs_now())
    if moved:
        raise Stop(STOP_INPUTS, ", ".join(moved))


async def evaluate(state: State, candidate: Candidate, cases: list[Any], repeats: int, stage: str) -> Candidate:
    """Run ``candidate`` on ``cases`` × ``repeats`` and record the stage's scores.

    Stops (``budget``) before the runs when their estimate would cross the budget, and after them when ``run_local``'s
    own budget left some unstarted; the finished runs are recorded either way, marked ``complete: false``.
    """
    planned = len(cases) * repeats
    if state.ledger.would_exceed(planned):
        estimate = state.ledger.estimate(planned)
        raise Stop(STOP_BUDGET, f"{stage} of {candidate.id} ({planned} runs, about ${estimate or 0:.2f}) would cross "
                                f"${state.ledger.usd:.2f} with ${state.ledger.spent_usd:.2f} spent")
    results = await state.runner(cases, candidate, repeats, state.ledger.remaining())
    state.ledger.add_runs(results)
    runs = results.get("runs") or []
    save_runs(state.store, candidate.id, stage, runs)
    # G2: StoryPack names (variants the glossary doesn't spell) guard every later proposal.
    state.names |= guards.train_names([], runs)
    per_case = per_case_values(runs, state.objective)
    complete = not results.get("not_started")
    scores = {
        "objective": _mean(case_means({"per_case": per_case}).values()),
        "per_case": per_case,
        "repeats": repeats,
        "runs": len(runs),
        "scored": sum(len(v) for v in per_case.values()),
        "cost_usd": round(float(results.get("cost_usd") or 0.0), 6),
        "complete": complete,
    }
    updated = state.store.update(candidate, **{stage: scores, "status": stage})
    if not complete:
        raise Stop(STOP_BUDGET, f"{stage} of {candidate.id} stopped with {len(results['not_started'])} runs unstarted")
    return updated


def _set_front(state: State) -> dict[str, list[str]]:
    candidates = state.store.load()
    members = front(candidates, state.noise)
    for c in candidates:
        if c.on_front != (c.id in members):
            state.store.update(c, on_front=c.id in members)
    return members


async def start(state: State, seed_lines: list[Line] | None = None) -> Candidate:
    """Seed the store (the deployed block, unless ``seed_lines``) and evaluate the seed on all train cases."""
    seed = state.store.seed_from(seed_lines)
    state.say(f"seed {seed.id}: {len(seed.lines)} line(s), full evaluation")
    seed = await evaluate(state, seed, state.cases, state.settings.full_repeats, "full")
    _set_front(state)
    return seed


def _parent_reference(parents: list[Candidate], batch_ids: list[str]) -> float | None:
    """A child's reference on the batch: its (best) parent's full-run mean over the batch's cases."""
    refs = [m for p in parents if (m := mean_over(case_means(p.full), batch_ids)) is not None]
    return max(refs) if refs else None


async def _propose(state: State, n: int, rng: random.Random, batch: list[Any],
                   members: dict[str, list[str]]) -> tuple[list[Candidate], str | None]:
    """The generation's proposals: one merge every ``merge_every``-th generation when two front members won different
    cases, the rest reflections on parents drawn from the front."""
    by_id = {c.id: c for c in state.store.load()}
    proposals: list[Candidate] = []
    merged = None
    k = state.settings.proposals
    pair = merge_pair(members, rng) if n % state.settings.merge_every == 0 else None
    if pair:
        names = neutral_case_names(state.cases)
        a, b = by_id[pair[0]], by_id[pair[1]]
        wins_a = [names[c] for c in members[a.id] if c not in members[b.id]]
        wins_b = [names[c] for c in members[b.id] if c not in members[a.id]]
        child = await reflect.merge(state.store, a, b, wins_a, wins_b, n, state.ask)
        proposals.append(child)
        merged = child.id
        k -= 1
    log = reflect.log_summary(state.store.load())
    batch_ids = {c.case_id for c in batch}
    for pid in pick_parents(members, k, rng):
        parent = by_id[pid]
        runs = [r for r in load_runs(state.store, pid, "full") if r.get("case_id") in batch_ids]
        inputs = reflect.reflect_input(parent, runs, batch, state.objective, log)
        proposals.append(await reflect.propose(state.store, parent, n, inputs, state.ask))
    return proposals, merged


async def _guard(state: State, proposals: list[Candidate]) -> list[Candidate]:
    by_id = {c.id: c for c in state.store.load()}
    survivors = []
    for c in proposals:
        if c.status == "reflect_failed":
            continue
        parent_lines = [line for pid in c.parents for line in by_id[pid].lines]
        result = await guards.check(c, parent_lines, state.names, state.conflict)
        if result.ok:
            survivors.append(state.store.update(c, guard=result.to_dict()))
        else:
            state.store.update(c, guard=result.to_dict(), status="rejected")
            state.say(f"  {c.id}: rejected ({result.reason}: {'; '.join(result.detail)[:200]})")
    return survivors


async def generation(n: int, state: State) -> dict[str, Any]:
    """S6, S7: one generation. Returns its log entry; raises ``Stop`` when a fixed input moved or the budget is
    reached (what finished is in the store either way)."""
    check_inputs(state)
    settings = state.settings
    rng = generation_rng(state.seed, n)
    entry: dict[str, Any] = {"generation": n}
    state.generations.append(entry)
    batch = draw_batch(state.cases, settings.batch_size, rng)
    batch_ids = [c.case_id for c in batch]
    entry["batch"] = batch_ids
    members = front(state.store.load(), state.noise)
    proposals, merged = await _propose(state, n, rng, batch, members)
    entry.update(proposals=[c.id for c in proposals], merge=merged,
                 reflect_failed=[c.id for c in proposals if c.status == "reflect_failed"])
    survivors = await _guard(state, proposals)
    survivor_ids = {c.id for c in survivors}
    entry["rejected"] = [c.id for c in proposals if c.status != "reflect_failed" and c.id not in survivor_ids]

    by_id = {c.id: c for c in state.store.load()}
    gains: dict[str, float] = {}
    entry["batch_runs"] = []
    for proposed in survivors:
        c = await evaluate(state, proposed, batch, settings.batch_repeats, "batch")
        entry["batch_runs"].append(c.id)
        ref = _parent_reference([by_id[p] for p in c.parents], batch_ids)
        mine = mean_over(case_means(c.batch), batch_ids)
        gain = mine - ref if mine is not None and ref is not None else None
        if gain is not None:
            gains[c.id] = gain
        state.store.update(c, batch={**(c.batch or {}), "parent_objective": ref, "gain": gain})

    # The 2 that beat their parent on the batch by the most; the rest failed the batch.
    ranked = sorted((cid for cid, g in gains.items() if g > 0), key=lambda cid: -gains[cid])
    picks = ranked[: settings.full_slots]
    # Only candidates with a batch score count as failures: one whose batch runs all failed tells nothing about the
    # filter, so sampling it would skew the miss rate (L5).
    failed = [cid for cid in entry["batch_runs"] if cid in gains and cid not in picks]
    sampled = None
    if n % settings.sample_every == 0 and failed and settings.full_slots > 0:
        # S7: one full slot goes to a random batch failure, to measure how often the batch drops a good one.
        sampled = rng.choice(failed)
        picks = [*ranked[: settings.full_slots - 1], sampled]
    entry["full_runs"], entry["sampled"] = [], sampled

    for cid in picks:
        c = await evaluate(state, state.store.get(cid), state.cases, settings.full_repeats, "full")
        state.store.update(c, full={**(c.full or {}), "sampled": cid == sampled})
        entry["full_runs"].append(cid)

    entry["front"] = sorted(_set_front(state))
    entry["spent_usd"] = round(state.ledger.spent_usd, 6)
    return entry


async def run(state: State, generations: int, seed_lines: list[Line] | None = None,
              after_generation: Callable[[State], None] | None = None) -> str:
    """Seed, then up to ``generations`` generations (S9). Returns why it stopped; ``after_generation`` is called after
    each generation and after a stop, so the O-file is written even when the run ends early (L4)."""
    try:
        check_inputs(state)
        if not state.store.load():
            await start(state, seed_lines)
        for n in range(1, generations + 1):
            entry = await generation(n, state)
            state.say(f"generation {n}: {len(entry['proposals'])} proposed, {len(entry['batch_runs'])} on the batch, "
                      f"{len(entry['full_runs'])} full; front {', '.join(entry['front'])}; ${entry['spent_usd']:.2f}")
            if after_generation:
                after_generation(state)
        state.stop = STOP_GENERATIONS
    except Stop as stop:
        state.stop = stop.reason
        # A stop mid-generation can leave full runs that finished after the last front update (S5, L4).
        _set_front(state)
        state.say(f"stopped: {stop.reason}")
    if after_generation:
        after_generation(state)
    return state.stop


# --- the real runner -------------------------------------------------------------------------------------------------


def local_runner(setups: dict[str, Any], *, model: str, judge_model: str, cache: bool = True,
                 **kwargs: Any) -> Runner:
    """``run_local`` (#1078) with the candidate's two 02 templates, each case's switches, and a budget of the dollars
    left, so it stops before a run that would cross it even when this run has no mean cost yet."""
    from scripts.rc3_eval.limits import Budget
    from scripts.rc3_eval.local import Templates, run_local
    from scripts.rc3_optimizer.candidate import to_templates

    async def runner(cases: list[Any], candidate: Candidate, repeats: int, usd: float | None) -> dict[str, Any]:
        return await run_local(
            cases, Templates(script=to_templates(candidate)), {c.case_id: setups[c.case_id] for c in cases}, repeats,
            Budget(usd=usd), cache, model=model, judge_model=judge_model, **kwargs,
        )

    return runner

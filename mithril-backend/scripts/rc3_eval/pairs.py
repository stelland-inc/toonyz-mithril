"""Script pairs for the blind PD comparison (#1075 B1, S8, S9).

    python -m scripts.rc3_eval.pairs draw --batch 1 <run dir>... [--cross-version <run dir>...] [--size 20]

Draws pairs of scored study runs of the same approved case, by their gap on the protocol's objective measured in
noise SDs (small under 1, medium 1-2, large over 2), and appends them to ``eval/data/rc3/study/pairs.json``: run IDs,
band, kind and which side is left. No text. Refuses unless the protocol is committed (S2).

``--cross-version`` takes run dirs made with the variant 02 (S9, intent/1077); a cross-version pair has one run of
each. Without them no cross-version pair is drawn, and the output says so.

The page, import, grading and agreement subcommands come in later steps of the plan.

No ``app`` imports.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from scripts.rc3_eval import noise as noise_mod
from scripts.rc3_eval import objective as objective_mod
from scripts.rc3_eval import report, stats, study

PAIRS_PATH = study.STUDY_DIR / "pairs.json"
Band = Literal["small", "medium", "large"]
BANDS: tuple[Band, ...] = ("small", "medium", "large")


def _say(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


@dataclass(frozen=True)
class StudyRun:
    case_id: str
    genre: str
    project_id: str
    run_id: str
    value: float


def band_of(gap_sd: float) -> Band:
    return "small" if gap_sd < 1 else "medium" if gap_sd <= 2 else "large"


def band_counts(size: int, shares: dict[str, float]) -> dict[Band, int]:
    """Pairs per band: each share of ``size`` rounded down, the rest given to the largest remainders."""
    raw = {b: size * shares[b] for b in BANDS}
    counts = {b: int(raw[b]) for b in BANDS}
    for b in sorted(BANDS, key=lambda b: (raw[b] - counts[b], shares[b]), reverse=True)[: size - sum(counts.values())]:
        counts[b] += 1
    return counts


def study_runs(
    kept: list[tuple[str, dict[str, Any], dict[str, Any] | None]],
    objective: study.Objective,
    digests: dict[str, str] | None = None,
) -> list[StudyRun]:
    """Scored runs of approved cases whose case digest is the first one seen for the case (as ``noise.collect``).

    Pass the same ``digests`` for the study runs and then the variant runs, so a variant run of an edited case is
    left out too (J4).
    """
    out: list[StudyRun] = []
    digests = {} if digests is None else digests
    for _, results, _ in kept:
        for run in results.get("runs") or []:
            if run.get("status") != "scored" or run["draft"] or not run.get("case_digest") or not run.get("run_id"):
                continue
            if digests.setdefault(run["case_id"], run["case_digest"]) != run["case_digest"]:
                continue
            mv = {k: stats.metric_value(k, v) for k, v in report.metrics(run["scores"]).items()}
            value = objective_mod.value(objective, mv)
            if value is not None:
                out.append(StudyRun(run["case_id"], run["genre"], run["project_id"], run["run_id"], value))
    return out


def candidates(
    runs: list[StudyRun], sd: float, others: list[StudyRun] | None = None
) -> list[tuple[StudyRun, StudyRun, float]]:
    """Pairs of runs of one case with their gap in SDs. With ``others``, one run of each list (cross-version)."""
    out = []
    if others is None:
        by_case: dict[str, list[StudyRun]] = {}
        for r in runs:
            by_case.setdefault(r.case_id, []).append(r)
        for rs in by_case.values():
            out += [(rs[i], rs[j], abs(rs[i].value - rs[j].value) / sd) for i in range(len(rs)) for j in range(i + 1, len(rs))]
    else:
        out = [(a, b, abs(a.value - b.value) / sd) for a in runs for b in others if a.case_id == b.case_id]
    return out


def draw_pairs(
    pool: list[tuple[StudyRun, StudyRun, float]],
    cross_pool: list[tuple[StudyRun, StudyRun, float]],
    *,
    size: int,
    pairs_config: study.Pairs,
    batch: int,
    existing: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[str]]:
    """Pick ``size`` new pairs. Returns the pair records and the notes (what fell short).

    Deterministic for a seed and batch. Each slot goes to the case with the fewest pairs so far (cap per case counts
    earlier batches), and within it to the candidate whose runs are used least, so cases are spread and a run is
    reused only when it has to be. Sides are randomised by the same seed.
    """
    rng = random.Random(f"{pairs_config.seed}:{batch}")
    notes: list[str] = []
    taken = {frozenset(p["runs"]) for p in existing}
    per_case: dict[str, int] = {}
    used: dict[str, int] = {}
    for p in existing:
        per_case[p["case_id"]] = per_case.get(p["case_id"], 0) + 1
        for r in p["runs"]:
            used[r] = used.get(r, 0) + 1

    # The share is of all pairs drawn so far, so a batch that had no variant runs (S9) is made up in a later one.
    had_cross = sum(p.get("kind") == "cross_version" for p in existing)
    n_cross = min(size, max(0, round((len(existing) + size) * pairs_config.cross_version_share) - had_cross)) \
        if cross_pool else 0
    if pairs_config.cross_version_share and not cross_pool:
        notes.append("no cross-version runs given: single-version pairs only (S9)")
    counts = band_counts(size - n_cross, pairs_config.bands.model_dump())
    slots: list[tuple[str, Band | None]] = [("single", b) for b in BANDS for _ in range(counts[b])]
    # Cross-version pairs take whatever band they have; the band shares are for the single-version pairs.
    slots += [("cross_version", None)] * n_cross
    rng.shuffle(slots)

    chosen: list[dict[str, Any]] = []
    for kind, wanted in slots:
        source = cross_pool if kind == "cross_version" else pool
        options = [
            c for c in source
            if (wanted is None or band_of(c[2]) == wanted)
            and per_case.get(c[0].case_id, 0) < pairs_config.cap_per_case
            and frozenset((c[0].run_id, c[1].run_id)) not in taken
        ]
        if not options:
            notes.append(f"no {kind} pair left for band {wanted or 'any'}")
            continue
        options.sort(key=lambda c: (
            per_case.get(c[0].case_id, 0),
            used.get(c[0].run_id, 0) + used.get(c[1].run_id, 0),
            rng.random(),
        ))
        a, b, gap = options[0]
        left, right = (a, b) if rng.random() < 0.5 else (b, a)
        taken.add(frozenset((a.run_id, b.run_id)))
        per_case[a.case_id] = per_case.get(a.case_id, 0) + 1
        for r in (a, b):
            used[r.run_id] = used.get(r.run_id, 0) + 1
        chosen.append({
            "id": f"b{batch}-{len(chosen) + 1:02d}",
            "batch": batch,
            "case_id": a.case_id,
            "genre": a.genre,
            "runs": [{"project_id": r.project_id, "run_id": r.run_id} for r in (left, right)],
            "left": left.run_id,
            "band": band_of(gap),
            "gap_sd": round(gap, 3),
            "kind": kind,
            "shared": True,
        })
    # The IDs above count within this call; the order shown to the PD is shuffled so it doesn't follow the draw.
    order = list(range(len(chosen)))
    rng.shuffle(order)
    final = []
    for n, i in enumerate(order, 1):
        final.append({**chosen[i], "id": f"b{batch}-{n:02d}"})
    return final, notes


def _flat(existing: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{**p, "runs": [r["run_id"] for r in p["runs"]]} for p in existing]


def load_pairs(path: Path = PAIRS_PATH) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"pairs": []}


def cmd_draw(args: argparse.Namespace) -> None:
    loaded = study.load_protocol()
    committed, why = study.protocol_committed(loaded)
    if not committed:
        raise SystemExit(f"refusing to draw: the protocol {why} (S2)")
    cfg = loaded.protocol.pairs
    noise = report.load_noise(noise_mod.NOISE_PATH)
    row = (noise or {}).get("objective") or {}
    if (
        not noise
        or row.get("version") != loaded.objective.version
        or row.get("digest") != study.objective_digest(loaded.objective)
        or not row.get("pooled_sd")
    ):
        raise SystemExit(
            f"refusing to draw: {noise_mod.NOISE_PATH.name} has no noise for objective v{loaded.objective.version} "
            "as it stands now (missing, or measured before its weights changed); "
            "run noise.py --write with the protocol in place"
        )
    # Gaps are in the pooled objective SD, not each case's own: per-case SDs from 5 repeats are too rough to rely on
    # (S6), and noise.json keeps only their spread.
    sd = row["pooled_sd"]
    digests: dict[str, str] = {}

    def runs_of(dirs: list[str], reference: dict[str, Any] | None) -> list[StudyRun]:
        """``reference`` is the inputs the runs must match (S4); ``None`` matches the first dir given instead."""
        loaded_dirs = [(Path(d).name, *noise_mod.load_run_dir(Path(d))) for d in dirs]
        if reference is None:
            kept, left_out = noise_mod.keep_matching(loaded_dirs)
        else:
            kept, left_out = [], []
            for item in loaded_dirs:
                differs = report.inputs_changed(item[1].get("inputs") or {}, {"inputs": reference})
                if differs:
                    left_out.append((item[0], differs))
                else:
                    kept.append(item)
        for name, differs in left_out:
            _say(f"left out {name}: inputs differ from the noise study in {', '.join(differs)}")
        return study_runs(kept, loaded.objective, digests)

    # Study runs must be the noise study's own: their gaps are read against its SD. The variant runs differ from it
    # by design (S9), so they need only agree with each other.
    main_runs = runs_of(args.run_dirs, noise.get("inputs") or {})
    if not main_runs:
        raise SystemExit("refusing to draw: no scored run of an approved case matches the noise study's inputs")
    cross_pool = candidates(main_runs, sd, runs_of(args.cross_version, None)) if args.cross_version else []
    file = load_pairs()
    existing = file["pairs"]
    if len(existing) + args.size > cfg.total:
        raise SystemExit(f"{len(existing)} pairs drawn already; {args.size} more would pass the protocol's {cfg.total}")
    if any(p["batch"] == args.batch for p in existing):
        raise SystemExit(f"batch {args.batch} is already drawn")
    new, notes = draw_pairs(
        candidates(main_runs, sd), cross_pool, size=args.size, pairs_config=cfg, batch=args.batch,
        existing=_flat(existing),
    )
    cases = {p["case_id"] for p in [*existing, *new]}
    if len(cases) < cfg.min_cases:
        raise SystemExit(f"pairs cover {len(cases)} case(s); the protocol needs {cfg.min_cases}. Nothing written")
    for note in notes:
        _say(f"note: {note}")
    out = {"protocol_digest": loaded.digest, "seed": cfg.seed, "pairs": [*existing, *new]}
    if existing and file.get("protocol_digest") != loaded.digest:
        raise SystemExit("pairs.json was drawn under another protocol; a new protocol means a new pairs file (S2)")
    PAIRS_PATH.parent.mkdir(parents=True, exist_ok=True)
    PAIRS_PATH.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    by_band = {b: sum(p["band"] == b for p in new) for b in BANDS}
    _say(f"wrote {len(new)} pairs to {PAIRS_PATH} over {len({p['case_id'] for p in new})} cases; bands {by_band}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    draw = sub.add_parser("draw", help="draw a batch of pairs")
    draw.add_argument("run_dirs", nargs="+")
    draw.add_argument("--batch", type=int, required=True)
    draw.add_argument("--size", type=int, default=20, help="pairs in this batch (default 20: two batches make 40)")
    draw.add_argument("--cross-version", nargs="*", default=[], metavar="RUN_DIR", help="run dirs of the variant 02")
    draw.set_defaults(func=cmd_draw)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()

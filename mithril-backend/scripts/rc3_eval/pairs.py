"""Script pairs for the blind PD comparison (#1075 B1, S8, S9).

    python -m scripts.rc3_eval.pairs draw --batch 1 <run>... [--cross-version <run>...] [--size 20]

Draws pairs of scored study runs of the same approved case, by their gap on the protocol's objective measured in
noise SDs (small under 1, medium 1-2, large over 2), and appends them to ``eval/data/rc3/study/pairs.json``: run IDs,
band, kind and which side is left. No text. Refuses unless the protocol is committed (S2).

``--cross-version`` takes run dirs made with the variant 02 (S9, intent/1077); a cross-version pair has one run of
each. Without them no cross-version pair is drawn, and the output says so.

Every ``<run>`` is a run dir or a run ID; an ID not on this machine is pulled from the shared store (#1086 R1).

    python -m scripts.rc3_eval.pairs page --batch 1

``page`` writes ``.rc3_eval/pairs/batch-<n>.html`` (B2, B3): per pair the source, then scripts A and B side by side
(A is the pair's left side), with choice buttons, reason tags and a note. Choices stay in the browser; "Download
verdicts" saves ``verdicts-batch-<n>.json`` with the page's token. It refuses a case or a script that changed since
the runs were scored. The page holds no run IDs, scores, versions, dates or pair kind and band.

    python -m scripts.rc3_eval.pairs import verdicts-batch-1.json --pd <label>

``import`` (B4, S2) checks the file against ``pairs.json`` and adds choice, tags, PD label and protocol digest per
verdict to ``study/verdicts.json``; notes are merged into ``.rc3_eval/notes/`` only, because they may quote text. A
later sitting's file may repeat earlier verdicts: unchanged ones are skipped, changed ones refused. It refuses a
protocol that isn't committed or has changed, a file not from the page as drawn now, unknown or repeated pair IDs,
a PD label not in the protocol's ``agreed_with``, and a second PD under the same protocol.

    python -m scripts.rc3_eval.pairs grading <run>...
    python -m scripts.rc3_eval.pairs grading-import <grading-verdicts.json> --pd <label>

``grading`` (G1, S13) samples the protocol's ``grading_sample`` questions from scored runs of approved cases, spread
over cases and over the judge's grades (seeded), adds the sample (IDs and the judge's grade, no text) to
``study/grading_sample.json``, one per protocol, and the page to ``.rc3_eval/pairs/grading.html``: the beats the answerer saw, the
question and the key answer, and correct / partial / wrong. The judge's grade and answer are not on the page.
``grading-import`` (G2) adds to ``study/grading.json``: question, run, the PD's grade, the judge's, PD label and
protocol digest per grade. Like ``import``, it skips grades already in, refuses changed ones, and checks the file's
token and the PD label.

    python -m scripts.rc3_eval.pairs agreement <run>... [--cross-version <run>...]

``agreement`` (A1-A3) reads the pairs, verdicts and grades under the current protocol and the scores of every run in
the pairs (give the same run dirs as ``draw``, plus the cross-version ones). It refuses a run whose case or script
changed since the pair was drawn. It writes ``study/agreement.json`` and ``study/agreement.md`` (see ``agreement.py``).

No ``app`` imports at module level (``page`` imports them after the sandbox is prepared).
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import html
import json
import random
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from scripts.rc3_eval import agreement as agreement_mod
from scripts.rc3_eval import noise as noise_mod
from scripts.rc3_eval import objective as objective_mod
from scripts.rc3_eval import report, stats, study

PAIRS_PATH = study.STUDY_DIR / "pairs.json"
VERDICTS_PATH = study.STUDY_DIR / "verdicts.json"
NOTES_DIR = Path(__file__).resolve().parents[2] / ".rc3_eval" / "notes"
CHOICES = ("a", "b", "none")
GRADING_SAMPLE_PATH = study.STUDY_DIR / "grading_sample.json"
GRADING_PATH = study.STUDY_DIR / "grading.json"
AGREEMENT_JSON = study.STUDY_DIR / "agreement.json"
AGREEMENT_MD = study.STUDY_DIR / "agreement.md"
GRADES = ("correct", "partial", "wrong")
PAGES_DIR = Path(__file__).resolve().parents[2] / ".rc3_eval" / "pairs"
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
    case_digest: str = ""
    script_digest: str = ""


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
            if (
                run.get("status") != "scored" or run["draft"] or not run.get("case_digest") or not run.get("run_id")
                or not run.get("script_digest")  # the page checks the script it shows is the one scored
            ):
                continue
            if digests.setdefault(run["case_id"], run["case_digest"]) != run["case_digest"]:
                continue
            mv = {k: stats.metric_value(k, v) for k, v in report.metrics(run["scores"]).items()}
            value = objective_mod.value(objective, mv)
            if value is not None:
                out.append(StudyRun(
                    run["case_id"], run["genre"], run["project_id"], run["run_id"], value,
                    run["case_digest"], run["script_digest"],
                ))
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
            # Digests let the page refuse a case or script that changed since it was scored (J2, J4).
            "case_digest": a.case_digest,
            "runs": [
                {"project_id": r.project_id, "run_id": r.run_id, "script_digest": r.script_digest}
                for r in (left, right)
            ],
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


# --- import (B4, S2) ---------------------------------------------------------------------------------------------


def check_verdicts(
    data: Any,
    pairs_file: dict[str, Any],
    tags: tuple[str, ...],
    judged: dict[str, dict[str, Any]],
) -> tuple[list[dict[str, Any]], int, dict[str, str]]:
    """Read one downloaded file against ``pairs.json``. Nothing is written.

    ``judged`` maps pair IDs to verdicts already imported under the current protocol. The page downloads every pair
    chosen so far, so a later sitting's file repeats earlier ones: a pair recorded with the same choice and tags is
    skipped, and one whose choice or tags changed since is refused (the engineer decides). Returns the new records
    (no notes), how many were already in, and every non-empty note in the file by pair ID. ``ValueError`` says what
    is wrong.
    """
    if not isinstance(data, dict) or not isinstance(data.get("verdicts"), list) or not isinstance(data.get("batch"), int):
        raise ValueError("not a verdicts file from the comparison page")
    batch = data["batch"]
    drawn = [p for p in pairs_file.get("pairs") or [] if p["batch"] == batch]
    if not drawn:
        raise ValueError(f"no pairs drawn for batch {batch}")
    # The same token the page was written with (page_token, in pairs.json order), so a file from an earlier draw of
    # this batch, or from another protocol, is refused (B3, S2).
    if data.get("page") != page_token(pairs_file.get("protocol_digest") or "", batch, drawn):
        raise ValueError(f"the file is not from the page of batch {batch} as drawn now (an earlier draw, or another "
                         "protocol)")
    batch_pairs = {p["id"]: p for p in drawn}
    new: list[dict[str, Any]] = []
    notes: dict[str, str] = {}
    already = 0
    changed: list[str] = []
    seen: set[str] = set()
    for v in data["verdicts"]:
        pid = v.get("pair_id") if isinstance(v, dict) else None
        if pid not in batch_pairs:
            raise ValueError(f"unknown pair {pid!r} for batch {batch}")
        if pid in seen:
            raise ValueError(f"pair {pid} appears twice in the file")
        seen.add(pid)
        if v.get("choice") not in CHOICES:
            raise ValueError(f"pair {pid}: choice must be one of {', '.join(CHOICES)}")
        chosen_tags = v.get("tags") or []
        if not isinstance(chosen_tags, list) or any(t not in tags for t in chosen_tags):
            raise ValueError(f"pair {pid}: unknown reason tag")
        note = str(v.get("note") or "")
        if note:
            notes[pid] = note
        record_tags = sorted(set(chosen_tags))
        if pid in judged:
            if judged[pid]["choice"] != v["choice"] or sorted(judged[pid].get("tags") or []) != record_tags:
                changed.append(pid)
            else:
                already += 1
            continue
        runs = batch_pairs[pid]["runs"]  # A is the left side, runs[0] (B2)
        winner = {"a": runs[0]["run_id"], "b": runs[1]["run_id"], "none": None}[v["choice"]]
        new.append({"pair_id": pid, "batch": batch, "choice": v["choice"], "chosen_run": winner, "tags": record_tags})
    if changed:
        raise ValueError(
            f"choice or tags changed since they were imported for {', '.join(changed)}; nothing imported. "
            "Decide with the PD which stands, then fix the file"
        )
    if not new and not already:
        raise ValueError("the file holds no verdicts")
    return new, already, notes


def load_verdicts(path: Path | None = None) -> dict[str, Any]:
    path = path or VERDICTS_PATH
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"verdicts": []}


def cmd_import(args: argparse.Namespace) -> None:
    from app.core.rc3_corrections import CATEGORIES

    loaded = study.load_protocol()
    committed, why = study.protocol_committed(loaded)
    if not committed:
        raise SystemExit(f"refusing to import: the protocol {why} (S2)")
    if args.pd not in loaded.protocol.agreed_with:
        raise SystemExit(
            f"refusing to import: PD label {args.pd!r} is not in the protocol's agreed_with "
            f"({', '.join(loaded.protocol.agreed_with)}) (S12)"
        )
    pairs_file = load_pairs()
    if pairs_file.get("protocol_digest") != loaded.digest:
        raise SystemExit("refusing to import: pairs.json was drawn under another protocol (S2)")
    # Each verdict carries its protocol digest. Verdicts under an earlier protocol stay in the file and are never
    # reused (F1); only those under this one count as already judged.
    file = load_verdicts(VERDICTS_PATH)
    current = [v for v in file["verdicts"] if v.get("protocol_digest") == loaded.digest]
    others = sorted({v["pd"] for v in current} - {args.pd})
    if others:
        raise SystemExit(
            f"refusing to import: verdicts under this protocol are from PD {', '.join(others)}, not {args.pd!r}; "
            "a second PD is a new protocol version (S12)"
        )
    try:
        data = json.loads(Path(args.file).read_text(encoding="utf-8"))
        new, already, notes = check_verdicts(
            data, pairs_file, CATEGORIES, {v["pair_id"]: v for v in current}
        )
    except (OSError, json.JSONDecodeError, ValueError) as err:
        raise SystemExit(f"refusing to import {args.file}: {err}") from None
    if notes:
        # Notes may quote client text: never in git. Merged, so a later sitting's file keeps earlier notes.
        NOTES_DIR.mkdir(parents=True, exist_ok=True)
        notes_path = NOTES_DIR / f"batch-{data['batch']}-{args.pd}.json"
        kept = json.loads(notes_path.read_text(encoding="utf-8")) if notes_path.exists() else {}
        notes_path.write_text(json.dumps({**kept, **notes}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if not new:
        _say(f"nothing new: all {already} verdicts in the file are already imported")
        return
    records = [{**r, "pd": args.pd, "protocol_digest": loaded.digest} for r in new]
    out = {"verdicts": [*file["verdicts"], *records]}
    VERDICTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    VERDICTS_PATH.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _say(
        f"imported {len(new)} new verdicts from batch {data['batch']} ({already} already in); "
        f"{len(current) + len(new)} under this protocol in {VERDICTS_PATH}"
    )


# --- grading spot check (G1, G2, S13) -------------------------------------------------------------------------------


def sample_questions(items: list[dict[str, Any]], size: int, seed: int) -> list[dict[str, Any]]:
    """``size`` items spread over the judge's grades, then over cases, then over runs; the same seed gives the same.

    Each item has ``case_id``, ``run_id``, ``question_id`` and the judge's ``grade``. The grades are taken in turn
    (correct, partial, wrong), each time the item whose case and run have been picked least; a grade with nothing
    left is skipped. Fewer than ``size`` come back only when there are fewer items.
    """
    rng = random.Random(seed)
    pool = {g: [i for i in items if i["grade"] == g] for g in GRADES}
    for g in GRADES:
        pool[g].sort(key=lambda i: (i["case_id"], i["run_id"], i["question_id"]))
        rng.shuffle(pool[g])
    per_case: Counter[str] = Counter()
    per_run: Counter[str] = Counter()
    chosen: list[dict[str, Any]] = []
    while len(chosen) < size and any(pool.values()):
        for g in GRADES:
            if not pool[g] or len(chosen) >= size:
                continue
            best = min(pool[g], key=lambda i: (per_case[i["case_id"]], per_run[i["run_id"]]))  # first wins ties
            pool[g].remove(best)
            per_case[best["case_id"]] += 1
            per_run[best["run_id"]] += 1
            chosen.append(best)
    order = list(range(len(chosen)))
    rng.shuffle(order)
    return [{**chosen[i], "id": f"g-{n:02d}"} for n, i in enumerate(order, 1)]


def grading_token(protocol_digest: str, seed: int, items: list[dict[str, Any]]) -> str:
    """An opaque ID for one drawn sample: the protocol, the seed and each item's question, run and case, in order.

    Item IDs alone (``g-01``…) are the same in every sample, so a sample drawn again (F1) would open with the old
    grades and accept the old file; this doesn't. It reveals nothing about the runs.
    """
    h = hashlib.sha256(f"grading\0{protocol_digest}\0{seed}".encode())
    for i in items:
        h.update(f"\0{i['id']}\0{i['case_id']}\0{i['run_id']}\0{i['question_id']}".encode())
    return h.hexdigest()[:16]


def grading_page_html(entries: list[dict[str, Any]], token: str) -> str:
    """``entries`` are ``{id, beats, question, key}`` of already-escaped HTML. Nothing of the judge's goes in."""
    payload = json.dumps({"token": token, "grades": list(GRADES), "items": entries}, ensure_ascii=False)
    return _GRADING_PAGE.replace("@@DATA@@", payload.replace("</", "<\\/"))


def check_grading(
    data: Any, sample: dict[str, Any], done: dict[str, dict[str, Any]]
) -> tuple[list[dict[str, Any]], int]:
    """The PD's grades as records joined to the sample's judge grades, and how many were already in. Nothing is
    written; ``ValueError`` says what is wrong.

    ``done`` maps item IDs to grades already imported under this protocol. The page downloads every grade so far, so
    a later sitting's file repeats earlier ones: an unchanged grade is skipped, a changed one is refused.
    """
    items = {i["id"]: i for i in sample.get("items") or []}
    if not isinstance(data, dict) or not isinstance(data.get("grades"), list):
        raise ValueError("not a grading file from the grading page")
    if data.get("token") != sample.get("token"):
        raise ValueError("the file is not from the grading page of the sample as drawn now")
    out, seen, changed, already = [], set(), [], 0
    for g in data["grades"]:
        gid = g.get("id") if isinstance(g, dict) else None
        if gid not in items:
            raise ValueError(f"unknown question {gid!r}")
        if gid in seen:
            raise ValueError(f"question {gid} appears twice in the file")
        seen.add(gid)
        if g.get("grade") not in GRADES:
            raise ValueError(f"question {gid}: grade must be one of {', '.join(GRADES)}")
        if gid in done:
            if done[gid]["pd_grade"] != g["grade"]:
                changed.append(gid)
            else:
                already += 1
            continue
        i = items[gid]
        out.append({
            "id": gid, "case_id": i["case_id"], "run_id": i["run_id"], "question_id": i["question_id"],
            "pd_grade": g["grade"], "judge_grade": i["grade"],
        })
    if changed:
        raise ValueError(
            f"grade changed since it was imported for {', '.join(changed)}; nothing imported. "
            "Decide with the PD which stands, then fix the file"
        )
    if not out and not already:
        raise ValueError("the file holds no grades")
    return out, already


def load_grading_samples(path: Path | None = None) -> dict[str, Any]:
    path = path or GRADING_SAMPLE_PATH
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"samples": []}


def sample_for(samples: dict[str, Any], protocol_digest: str) -> dict[str, Any] | None:
    """The sample drawn under this protocol; samples under earlier ones stay in the file for their grades (F1)."""
    return next((x for x in samples["samples"] if x.get("protocol_digest") == protocol_digest), None)


def _gradable(dirs: list[str]) -> list[dict[str, Any]]:
    """Judge-graded questions of scored runs of approved cases, from run dirs whose inputs match the first's."""
    loaded = [(Path(d).name, *noise_mod.load_run_dir(Path(d))) for d in dirs]
    kept, left_out = noise_mod.keep_matching(loaded)
    for name, differs in left_out:
        _say(f"left out {name}: inputs differ in {', '.join(differs)}")
    digests: dict[str, str] = {}
    items = []
    for _, results, _ in kept:
        for run in results.get("runs") or []:
            if (
                run.get("status") != "scored" or run["draft"] or not run.get("case_digest") or not run.get("run_id")
                or not run.get("script_digest")  # the page checks the script it shows is the one graded (J2)
            ):
                continue
            if digests.setdefault(run["case_id"], run["case_digest"]) != run["case_digest"]:
                continue
            for q in run["scores"]["questions"]["questions"]:
                if q.get("grade") in GRADES:
                    items.append({
                        "case_id": run["case_id"], "project_id": run["project_id"], "run_id": run["run_id"],
                        "question_id": q["id"], "grade": q["grade"], "case_digest": run["case_digest"],
                        "script_digest": run["script_digest"],
                    })
    return items


async def cmd_grading(args: argparse.Namespace, sandbox: Any) -> None:
    from scripts.rc3_eval import score
    from scripts.rc3_eval.case import case_digest
    from scripts.rc3_eval.rejudge import load_one

    loaded = study.load_protocol()
    committed, why = study.protocol_committed(loaded)
    if not committed:
        raise SystemExit(f"refusing to sample: the protocol {why} (S2)")
    samples = load_grading_samples(GRADING_SAMPLE_PATH)
    if sample_for(samples, loaded.digest):
        raise SystemExit(f"a sample is already drawn under this protocol in {GRADING_SAMPLE_PATH}: one per protocol")
    items = _gradable(args.run_dirs)
    cases = {cid: load_one(cid) for cid in sorted({i["case_id"] for i in items})}
    # A case edited since the run no longer shows the questions the judge graded (J4).
    items = [
        i for i in items
        if cases[i["case_id"]][0] is not None and cases[i["case_id"]][0].directory
        and case_digest(cases[i["case_id"]][0].directory) == i["case_digest"]
    ]
    sample = sample_questions(items, loaded.protocol.grading_sample, loaded.protocol.pairs.seed)
    if len(sample) < loaded.protocol.grading_sample:
        raise SystemExit(f"only {len(sample)} gradable questions; the protocol needs {loaded.protocol.grading_sample}")
    runs = await _fetch_runs(
        [{"runs": [{k: i[k] for k in ("run_id", "project_id", "script_digest")}]} for i in sample], sandbox
    )
    entries = []
    for i in sample:
        q = next(q for q in cases[i["case_id"]][0].answer_key.questions if q.id == i["question_id"])
        beats = "".join(f"<p>{html.escape(line)}</p>" for line in score.beat_lines(runs[i["run_id"]]))
        entries.append({"id": i["id"], "beats": beats, "question": html.escape(q.q), "key": html.escape(q.a)})
    GRADING_SAMPLE_PATH.parent.mkdir(parents=True, exist_ok=True)
    keep = ("id", "case_id", "run_id", "question_id", "grade")
    items = [{k: i[k] for k in keep} for i in sample]
    seed = loaded.protocol.pairs.seed
    token = grading_token(loaded.digest, seed, items)
    samples["samples"].append({"protocol_digest": loaded.digest, "seed": seed, "token": token, "items": items})
    GRADING_SAMPLE_PATH.write_text(json.dumps(samples, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    PAGES_DIR.mkdir(parents=True, exist_ok=True)
    path = PAGES_DIR / "grading.html"
    path.write_text(grading_page_html(entries, token), encoding="utf-8")
    _say(f"wrote {GRADING_SAMPLE_PATH} and {path}: {len(entries)} questions over {len({i['case_id'] for i in sample})} cases")


def cmd_grading_import(args: argparse.Namespace) -> None:
    loaded = study.load_protocol()
    committed, why = study.protocol_committed(loaded)
    if not committed:
        raise SystemExit(f"refusing to import: the protocol {why} (S2)")
    if args.pd not in loaded.protocol.agreed_with:
        raise SystemExit(
            f"refusing to import: PD label {args.pd!r} is not in the protocol's agreed_with "
            f"({', '.join(loaded.protocol.agreed_with)}) (S12)"
        )
    sample = sample_for(load_grading_samples(GRADING_SAMPLE_PATH), loaded.digest)
    if sample is None:
        raise SystemExit("refusing to import: no grading sample drawn under this protocol")
    # Each grade carries its protocol digest; grades under an earlier protocol stay and are never reused (F1).
    file = json.loads(GRADING_PATH.read_text(encoding="utf-8")) if GRADING_PATH.exists() else {"grades": []}
    current = [g for g in file["grades"] if g.get("protocol_digest") == loaded.digest]
    others = sorted({g["pd"] for g in current} - {args.pd})
    if others:
        raise SystemExit(
            f"refusing to import: grades under this protocol are from PD {', '.join(others)}, not {args.pd!r}; "
            "a second PD is a new protocol version (S12)"
        )
    try:
        data = json.loads(Path(args.file).read_text(encoding="utf-8"))
        new, already = check_grading(data, sample, {g["id"]: g for g in current})
    except (OSError, json.JSONDecodeError, ValueError) as err:
        raise SystemExit(f"refusing to import {args.file}: {err}") from None
    if not new:
        _say(f"nothing new: all {already} grades in the file are already imported")
        return
    records = [{**r, "pd": args.pd, "protocol_digest": loaded.digest} for r in new]
    out = {"grades": [*file["grades"], *records]}
    GRADING_PATH.parent.mkdir(parents=True, exist_ok=True)
    GRADING_PATH.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _say(
        f"imported {len(new)} new grades ({already} already in); "
        f"{len(current) + len(new)} of {len(sample['items'])} under this protocol in {GRADING_PATH}"
    )


# --- agreement (A1-A3) ----------------------------------------------------------------------------------------------


def pair_run_values(
    pairs: list[dict[str, Any]], loaded_dirs: list[tuple[str, dict[str, Any], Any]]
) -> dict[str, dict[str, float | None]]:
    """Metric values of the runs in ``pairs``, from the run dirs. ``ValueError`` names a run whose case or script
    changed since the pair was drawn (J2, J4); a run in no dir is named later, by ``agreement.decisive``."""
    wanted = {
        r["run_id"]: (p["case_digest"], r["script_digest"]) for p in pairs for r in p["runs"]
    }
    values: dict[str, dict[str, float | None]] = {}
    stale: list[str] = []
    for _, results, _ in loaded_dirs:
        for run in results.get("runs") or []:
            rid = run.get("run_id")
            if rid not in wanted or run.get("status") != "scored":
                continue
            if (run.get("case_digest"), run.get("script_digest")) != wanted[rid]:
                stale.append(rid)
                continue
            values[rid] = agreement_mod.run_values(run["scores"])
    if stale:
        raise ValueError(f"case or script changed since the pairs were drawn: {', '.join(sorted(stale))}")
    return values


def cmd_agreement(args: argparse.Namespace) -> None:
    loaded = study.load_protocol()
    committed, why = study.protocol_committed(loaded)
    if not committed:
        raise SystemExit(f"refusing to measure agreement: the protocol {why} (S2)")
    pairs_file = load_pairs()
    if pairs_file.get("protocol_digest") != loaded.digest:
        raise SystemExit("refusing to measure agreement: pairs.json was drawn under another protocol (S2)")
    # Verdicts and grades under an earlier protocol stay in their files and are never reused (F1).
    verdicts = [v for v in load_verdicts(VERDICTS_PATH)["verdicts"] if v.get("protocol_digest") == loaded.digest]
    if not verdicts:
        raise SystemExit("refusing to measure agreement: no verdicts imported under this protocol")
    grades = []
    if GRADING_PATH.exists():
        grades = [g for g in json.loads(GRADING_PATH.read_text(encoding="utf-8"))["grades"]
                  if g.get("protocol_digest") == loaded.digest]
    sample = sample_for(load_grading_samples(GRADING_SAMPLE_PATH), loaded.digest)
    dirs = [(Path(d).name, *noise_mod.load_run_dir(Path(d))) for d in [*args.run_dirs, *args.cross_version]]
    try:
        values = pair_run_values(pairs_file["pairs"], dirs)
        doc = agreement_mod.build(
            loaded, pairs_file["pairs"], verdicts, grades, values, len((sample or {}).get("items") or [])
        )
    except ValueError as err:
        raise SystemExit(f"refusing to measure agreement: {err}") from None
    AGREEMENT_JSON.parent.mkdir(parents=True, exist_ok=True)
    AGREEMENT_JSON.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    AGREEMENT_MD.write_text(agreement_mod.render(doc), encoding="utf-8")
    obj = doc["scorers"][agreement_mod.OBJECTIVE]
    _say(
        f"{doc['status']}: objective {doc['objective']['status']}, agreement "
        f"{agreement_mod.rate_text(obj)} on {doc['decisive']} decisive pairs; grading {doc['grading']['status']}. "
        f"Wrote {AGREEMENT_JSON} and {AGREEMENT_MD}"
    )


_GRADING_PAGE = """<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8"><title>Grade the answers</title>
<style>
body{font:15px/1.5 system-ui,sans-serif;margin:0 auto;padding:0 1rem 4rem;max-width:900px}
header{position:sticky;top:0;background:#fff;border-bottom:1px solid #ccc;padding:.5rem 0;display:flex;gap:1rem;
align-items:center}
.item{border-bottom:2px solid #888;padding:1.5rem 0}
.beats{border:1px solid #ccc;border-radius:6px;padding:.25rem 1rem;max-height:20rem;overflow:auto}
.beats p{margin:.25rem 0}
button.on{background:#333;color:#fff}button{margin-right:.5rem}
</style></head><body>
<header><strong>Grade the answers</strong><span id="count"></span><button id="dl">Download grades</button></header>
<main id="items"></main>
<script>
const DATA = @@DATA@@;
const KEY = 'grading-' + DATA.token;
const state = JSON.parse(localStorage.getItem(KEY) || '{}');
const count = () => {
  document.getElementById('count').textContent =
    DATA.items.filter(i => state[i.id]).length + ' of ' + DATA.items.length + ' done';
};
const el = (tag, attrs = {}, ...kids) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) k === 'html' ? (e.innerHTML = v) : e.setAttribute(k, v);
  kids.forEach(k => e.append(k));
  return e;
};
DATA.items.forEach((it, n) => {
  const box = el('section', { class: 'item' }, el('h3', {}, 'Question ' + (n + 1)));
  box.append(el('div', { class: 'beats', html: it.beats }));
  box.append(el('p', { html: '<strong>Question:</strong> ' + it.question }));
  box.append(el('p', { html: '<strong>Key answer:</strong> ' + it.key }));
  box.append(el('p', {}, 'Does the script above show the key answer?'));
  const row = el('div');
  DATA.grades.forEach(g => {
    const b = el('button', { type: 'button' }, g);
    const paint = () => b.classList.toggle('on', state[it.id] === g);
    b.onclick = () => { state[it.id] = g; localStorage.setItem(KEY, JSON.stringify(state)); count();
      row.querySelectorAll('button').forEach(x => x.dispatchEvent(new Event('paint'))); };
    b.addEventListener('paint', paint); paint();
    row.append(b);
  });
  box.append(row);
  document.getElementById('items').append(box);
});
document.getElementById('dl').onclick = () => {
  const out = { token: DATA.token, grades: DATA.items.filter(i => state[i.id]).map(i => ({ id: i.id, grade: state[i.id] })) };
  const url = URL.createObjectURL(new Blob([JSON.stringify(out, null, 2)], { type: 'application/json' }));
  const a = el('a', { href: url, download: 'grading-verdicts.json' });
  document.body.append(a); a.click(); a.remove(); URL.revokeObjectURL(url);
};
count();
</script></body></html>
"""


# --- page (B2, B3, S10) ---------------------------------------------------------------------------------------------


def page_token(protocol_digest: str, batch: int, pairs: list[dict[str, Any]]) -> str:
    """An opaque ID for one draw of one batch: the protocol, the pair IDs and their runs, in order.

    The page keeps choices under it and writes it into the verdicts file, so a batch drawn again (a new protocol, F1)
    neither opens with the old choices nor accepts the old file at import. It reveals nothing about the runs.
    """
    h = hashlib.sha256(f"{protocol_digest}\0{batch}".encode())
    for p in pairs:
        h.update(("\0" + p["id"] + "\0" + "\0".join(r["run_id"] for r in p["runs"])).encode())
    return h.hexdigest()[:16]


def page_html(batch: int, pairs: list[dict[str, Any]], tags: tuple[str, ...], token: str) -> str:
    """One self-contained page. ``pairs`` are ``{id, source, a, b}`` with the three texts already rendered HTML."""
    payload = json.dumps({"batch": batch, "page": token, "tags": list(tags), "pairs": pairs}, ensure_ascii=False)
    return _PAGE.replace("@@TITLE@@", html.escape(f"Compare scripts, batch {batch}")).replace(
        "@@DATA@@", payload.replace("</", "<\\/")
    )


def pair_texts(pair: dict[str, Any], case: Any, runs: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """The page's entry for one pair: A is ``runs[0]``, the left side. Nothing but the id and the rendered texts."""
    from scripts.rc3_eval import render

    a, b = (runs[r["run_id"]] for r in pair["runs"])
    return {
        "id": pair["id"],
        "source": render.source_html(case),
        "a": render.script_html(a),
        "b": render.script_html(b),
    }


async def _fetch_runs(pairs: list[dict[str, Any]], sandbox: Any) -> dict[str, dict[str, Any]]:
    from scripts.rc3_eval.sandbox_client import SandboxClient

    client = SandboxClient(sandbox)
    wanted = {r["run_id"]: r for p in pairs for r in p["runs"]}
    gate = asyncio.Semaphore(3)

    async def one(ref: dict[str, Any]) -> tuple[str, dict[str, Any] | None]:
        async with gate:
            return ref["run_id"], await client.get_run(ref["project_id"], ref["run_id"])

    try:
        fetched = dict(await asyncio.gather(*(one(ref) for ref in wanted.values())))
    finally:
        await client.aclose()
    problems = script_problems(wanted, fetched)
    if problems:
        raise SystemExit("nothing written:\n  " + "\n  ".join(problems))
    return fetched  # type: ignore[return-value]


def script_problems(wanted: dict[str, dict[str, Any]], fetched: dict[str, dict[str, Any] | None]) -> list[str]:
    """Runs the page can't show: gone from sandbox, or whose script isn't the one scored (J2). Pair-free wording,
    since this is printed for the engineer, not the PD."""
    out = []
    for run_id, ref in wanted.items():
        run = fetched.get(run_id)
        if not run:
            out.append(f"{run_id}: can't be read back from sandbox")
        elif not ref.get("script_digest") or (run.get("views") or {}).get("scriptDigest") != ref["script_digest"]:
            out.append(f"{run_id}: script changed since it was scored (or no digest was recorded at draw)")
    return out


async def cmd_page(args: argparse.Namespace, sandbox: Any) -> None:
    from app.core.rc3_corrections import CATEGORIES
    from scripts.rc3_eval.case import case_digest
    from scripts.rc3_eval.rejudge import load_one

    file = load_pairs()
    pairs = [p for p in file["pairs"] if p["batch"] == args.batch]
    if not pairs:
        raise SystemExit(f"no pairs drawn for batch {args.batch}")
    cases = {cid: load_one(cid) for cid in sorted({p["case_id"] for p in pairs})}
    for cid, (case, reason) in cases.items():
        if case is None:
            raise SystemExit(f"{cid}: {reason}")
    # The source shown must be the one the scripts were written from (J4).
    changed = sorted({
        p["case_id"] for p in pairs if p.get("case_digest") != case_digest(cases[p["case_id"]][0].directory)
    })
    if changed:
        raise SystemExit(f"case changed since its runs were scored (or no digest at draw): {', '.join(changed)}")
    runs = await _fetch_runs(pairs, sandbox)
    entries = [pair_texts(p, cases[p["case_id"]][0], runs) for p in pairs]
    token = page_token(file.get("protocol_digest") or "", args.batch, pairs)
    PAGES_DIR.mkdir(parents=True, exist_ok=True)
    path = PAGES_DIR / f"batch-{args.batch}.html"
    path.write_text(page_html(args.batch, entries, CATEGORIES, token), encoding="utf-8")
    _say(f"wrote {path}: {len(entries)} pairs")


_PAGE = """<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8"><title>@@TITLE@@</title>
<style>
body{font:15px/1.5 system-ui,sans-serif;margin:0;padding:0 1rem 4rem;max-width:1400px;margin-inline:auto}
header{position:sticky;top:0;background:#fff;border-bottom:1px solid #ccc;padding:.5rem 0;display:flex;gap:1rem;
align-items:center;z-index:2}
.pair{border-bottom:2px solid #888;padding:1.5rem 0}
details{margin-bottom:1rem}
.para{display:flex;gap:.5rem}.pnum{color:#888;min-width:3rem}
.cols{display:grid;grid-template-columns:1fr 1fr;gap:1rem}
.col{border:1px solid #ccc;border-radius:6px;padding:.5rem 1rem}
.beat{margin:.3rem 0}.speaker{font-weight:600}.dialogue .speaker::after{content:":"}
.choices button,.tags label{margin-right:.5rem}
.choices button.on{background:#333;color:#fff}
textarea{width:100%;min-height:3rem}
</style></head><body>
<header><strong>@@TITLE@@</strong><span id="count"></span><button id="dl">Download verdicts</button></header>
<main id="pairs"></main>
<script>
const DATA = @@DATA@@;
const KEY = 'pairs-batch-' + DATA.batch + '-' + DATA.page;  // a redrawn batch starts empty
const state = JSON.parse(localStorage.getItem(KEY) || '{}');
const save = () => { localStorage.setItem(KEY, JSON.stringify(state)); count(); };
const entry = id => (state[id] = state[id] || { choice: null, tags: [], note: '' });
const count = () => {
  const done = DATA.pairs.filter(p => (state[p.id] || {}).choice).length;
  document.getElementById('count').textContent = done + ' of ' + DATA.pairs.length + ' done';
};
const el = (tag, attrs = {}, ...kids) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) k === 'html' ? (e.innerHTML = v) : e.setAttribute(k, v);
  kids.forEach(k => e.append(k));
  return e;
};
const root = document.getElementById('pairs');
DATA.pairs.forEach((p, i) => {
  const s = entry(p.id);
  const box = el('section', { class: 'pair' }, el('h3', {}, 'Pair ' + (i + 1)));
  box.append(el('details', {}, el('summary', {}, 'Source'), el('div', { html: p.source })));
  box.append(el('div', { class: 'cols' },
    el('div', { class: 'col' }, el('h4', {}, 'A'), el('div', { html: p.a })),
    el('div', { class: 'col' }, el('h4', {}, 'B'), el('div', { html: p.b }))));
  const choices = el('div', { class: 'choices' });
  [['a', 'A'], ['b', 'B'], ['none', 'No real difference']].forEach(([value, label]) => {
    const b = el('button', { type: 'button' }, label);
    const paint = () => b.classList.toggle('on', s.choice === value);
    b.onclick = () => { s.choice = value; save(); choices.querySelectorAll('button').forEach(x => x.dispatchEvent(new Event('paint'))); };
    b.addEventListener('paint', paint); paint();
    choices.append(b);
  });
  const tags = el('div', { class: 'tags' });
  DATA.tags.forEach(t => {
    const c = el('input', { type: 'checkbox' }); c.checked = s.tags.includes(t);
    c.onchange = () => { s.tags = c.checked ? [...s.tags, t] : s.tags.filter(x => x !== t); save(); };
    tags.append(el('label', {}, c, ' ' + t.replace(/_/g, ' ')));
  });
  const note = el('textarea', { placeholder: 'Note (optional)' }); note.value = s.note;
  note.oninput = () => { s.note = note.value; save(); };
  box.append(choices, el('div', {}, 'What decided it (optional):'), tags, note);
  root.append(box);
});
document.getElementById('dl').onclick = () => {
  const out = { batch: DATA.batch, page: DATA.page, verdicts: DATA.pairs.filter(p => (state[p.id] || {}).choice)
    .map(p => ({ pair_id: p.id, choice: state[p.id].choice, tags: state[p.id].tags, note: state[p.id].note })) };
  const url = URL.createObjectURL(new Blob([JSON.stringify(out, null, 2)], { type: 'application/json' }));
  const a = el('a', { href: url, download: 'verdicts-batch-' + DATA.batch + '.json' });
  document.body.append(a); a.click(); a.remove(); URL.revokeObjectURL(url);
};
count();
</script></body></html>
"""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    draw = sub.add_parser("draw", help="draw a batch of pairs")
    draw.add_argument("run_dirs", nargs="+", help="run dirs or run IDs")
    draw.add_argument("--batch", type=int, required=True)
    draw.add_argument("--size", type=int, default=20, help="pairs in this batch (default 20: two batches make 40)")
    draw.add_argument("--cross-version", nargs="*", default=[], metavar="RUN",
                      help="run dirs or run IDs of the variant 02")
    draw.add_argument("--env-file", help="sandbox env, used only to pull a run that isn't here (#1086 R1)")
    draw.set_defaults(func=cmd_draw)
    page = sub.add_parser("page", help="write the comparison page of a batch")
    page.add_argument("--batch", type=int, required=True)
    page.add_argument("--env-file")
    page.add_argument("--backend-url")
    page.set_defaults(func=None, run=cmd_page)
    imp = sub.add_parser("import", help="record the verdicts a PD downloaded")
    imp.add_argument("file")
    imp.add_argument("--pd", required=True, help="the PD's label from the protocol, not a name")
    imp.set_defaults(func=cmd_import)
    gr = sub.add_parser("grading", help="sample questions and write the grading page")
    gr.add_argument("run_dirs", nargs="+", help="run dirs or run IDs")
    gr.add_argument("--env-file")
    gr.add_argument("--backend-url")
    gr.set_defaults(func=None, run=cmd_grading)
    gi = sub.add_parser("grading-import", help="record the grades a PD downloaded")
    gi.add_argument("file")
    gi.add_argument("--pd", required=True)
    gi.set_defaults(func=cmd_grading_import)
    ag = sub.add_parser("agreement", help="measure how often the objective agrees with the PD")
    ag.add_argument("run_dirs", nargs="+", help="run dirs or run IDs")
    ag.add_argument("--cross-version", nargs="*", default=[], metavar="RUN",
                    help="run dirs or run IDs of the variant 02")
    ag.add_argument("--env-file", help="sandbox env, used only to pull a run that isn't here (#1086 R1)")
    ag.set_defaults(func=cmd_agreement)
    args = parser.parse_args()
    if hasattr(args, "run_dirs"):  # #1086 R1: run IDs become folders, pulled from the shared store when not here
        from scripts.rc3_eval.store import resolve_runs_cli

        args.run_dirs = resolve_runs_cli(args.run_dirs, args.env_file)
        if getattr(args, "cross_version", None):
            args.cross_version = resolve_runs_cli(args.cross_version, args.env_file)
    if args.func is None:
        from scripts import _sandbox

        sandbox = _sandbox.prepare(args.env_file or _sandbox.DEFAULT_ENV_FILE, args.backend_url)
        asyncio.run(getattr(args, "run", cmd_page)(args, sandbox))
    else:
        args.func(args)


if __name__ == "__main__":
    main()

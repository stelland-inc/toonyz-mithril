#!/usr/bin/env python
"""
Read-only audit: does Story Adaptation keep source order after the opening hook, and
does it mark past/dream scenes?

User report: "a later scene (often the ending) is pulled to the opening as a hook, and
the rest doesn't return to the original order, so cause and effect get reversed.
Past/dream scenes also have no marker."

The animation prompt already forbids the first half of that: move ONE hook beat to the
front, keep every other event in relative source order (story_adaptation.py, "오프닝 훅
전치" / "스토리 흐름 유지"). Nothing checks it. The coverage check (#907) locates every
scene's `sourceExcerpt` in the source but sorts by offset and drops scene order, and the
Gate 4 judge only sees scenes the model itself labelled `reorder`/`visualize`.

Per job this script:
  1. Places each scene at its source offset with the coverage matcher (`locate_excerpt`,
     calibrated in #908/#912; repeated quotes are left unplaced, never guessed).
  2. Treats scene 1 as the allowed hook and reports where in the source it came from.
  3. Over scenes 2..N: inverted pairs, the longest run already in source order, and the
     scenes outside it ("displaced"). displaced > 0 is the reported bug.
  4. Lists every backward jump between consecutive scenes, with both excerpts, so a
     reader can judge whether an effect now plays before its cause.
  5. Counts displaced scenes NOT labelled `reorder` (invisible to the Gate 4 judge).
     "displaced" is raw (every located scene after the hook, comparable with earlier runs);
     "live" is what the handler's check flags, with marked scenes left out (time marker
     #947, callback to an earlier scene other than the hook #949).
  5b. Hook callback (#950): when the hook moved, does a later clip call back to it with a
     non-empty `change`? Meaningful on v16+ jobs only (filter by prompt version).
  6. Opening-hook labels (#948, client rule max 1 per part): scenes labelled
     `opening_hook`, and how many are not scene 1. Label-only, so every job counts.
  7. Past/dream: strict cue words in the source around each scene (회상, 꿈속, N년 전, ...)
     vs. lenient marker words in the scene's output. Viewer-facing fields (clip action,
     narrative, background, dialogue, thought) are separated from planner-only fields
     (title, beat, reason): a marker only in `conversionReason` never reaches the screen.
     Cue matching is strict and marker matching lenient on purpose, so "unmarked" is an
     under-count, not an over-count. Cues are candidates; hand-check the listed cases.

Trailer mode is reported separately: its prompt orders scenes by emotional impact on
purpose ("시간 순서가 아닌 감정의 파고 순서"), so displacement there is by design.
Manga/webtoon jobs are skipped (their excerpts are prose, not quotes).

Usage:
    python scripts/audit_adaptation_order.py
    python scripts/audit_adaptation_order.py --days 90 --limit 400 --csv order.csv
    python scripts/audit_adaptation_order.py --project-id <PID> --verbose
    python scripts/audit_adaptation_order.py --job-id <JOB_ID>
    python scripts/audit_adaptation_order.py --env-file sandbox/.env   # sandbox Firestore + S3
    python scripts/audit_adaptation_order.py --env-file sandbox/.env --prompt-version v15  # after a change
"""

import argparse
import asyncio
import csv
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

# Allow importing from app/
sys.path.insert(0, str(Path(__file__).parent.parent))

from app.core import story_adaptation_coverage as coverage
from app.core.adaptation_order import (  # noqa: F401 (#944/#947/#949: shared with the handler)
    MIN_LOCATED_ORDER,
    callback_scene_indexes,
    count_inversions,
    has_time_marker,
    hook_callback_adds_meaning,
    locate_out_of_part,
    longest_ordered_run,
    opening_hook_indexes,
    seam_problems,
)

# A backward step smaller than this share of the source is matcher noise (merge scenes
# quoting overlapping sentences), not a reorder.
DEFAULT_TOLERANCE = 0.02
# Below this many located scenes 2..N there is no order to measure (one pair can invert).
MIN_LOCATED_REST = 2
# Chars of source on each side of a scene's excerpt searched for past/dream cues.
DEFAULT_CUE_WINDOW = 300
PREVIEW_CHARS = 60

# Strict: phrases that put the narration in the past or in a dream. Bare "그때"/"예전"
# are left out — they are everywhere in present-tense narration.
SOURCE_CUE_RE = re.compile(
    r"회상|꿈\s*속|꿈에서|꿈을\s*꾸|꿈이었|악몽|과거의|과거로|과거에|"
    r"(?:\d+|[한두세네몇수십일이삼사오육칠팔구]+|다섯|여섯|일곱|여덟|아홉|열)\s*(?:년|개월|달)\s*전|어린\s*시절|어렸을\s*때|그\s*시절|옛날|"
    r"기억\s*속|기억이\s*떠올|"
    r"flashback|years\s+(?:ago|earlier|before)|in\s+(?:a|his|her|my)\s+dream|was\s+dreaming|"
    r"nightmare|as\s+a\s+child|back\s+then",
    re.IGNORECASE,
)

# Lenient: anything that could tell a viewer (or the next stage) this is not the present.
MARKER_RE = re.compile(
    r"회상|과거|꿈|악몽|플래시백|년\s*전|어린\s*시절|어렸을|세피아|흑백|기억|"
    r"flash\s*-?\s*back|dream|nightmare|memor|recollect|years?\s+(?:ago|earlier|before)|"
    r"in\s+the\s+past|childhood|younger|sepia|black[\s-]and[\s-]white|desaturat|monochrome",
    re.IGNORECASE,
)

# A time jump stated to the viewer in the scene right after a moved hook ("Three days
# earlier", "그 전날", "회상"). Narrower than MARKER_RE on purpose: a spot check of prod
# jobs found bare "before"/"기억"/"dream" matching "stands before the door", the glossary
# ID `C_X_BEFORE` and "remembers" — none of them tells a viewer the story went back.
REWIND_MARKER_RE = re.compile(
    r"\b(?:\d+|an?|one|two|three|four|five|six|seven|several|a\s+few|few|many)\s+"
    r"(?:hours?|days?|weeks?|months?|years?)\s+(?:earlier|before|ago|prior)\b|"
    r"\bearlier\s+(?:that|this)\b|\bthe\s+(?:day|night|week)\s+before\b|\bpreviously\b|"
    r"flash\s*-?\s*back|회상|플래시백|"
    r"(?:\d+|[한두세네몇]+|며칠|몇)\s*(?:시간|일|주|주일|달|개월|년)\s*전|그\s*전날|전날\s*밤",
    re.IGNORECASE,
)
# Glossary IDs (`C_SEOLYONGHO_ADULT_BEFORE`) carry timeline words that are not markers.
_GLOSSARY_ID_RE = re.compile(r"\b[A-Z]_[A-Z0-9_]+\b")

VIEWER_CLIP_FIELDS = ("action", "clipNarrative", "backgroundContext", "dialogue", "internalThought")
PLANNER_SCENE_FIELDS = ("sceneTitle", "narrativeBeat", "conversionReason", "compressionNote")


@dataclass
class ScenePlacement:
    index: int  # 0-based scene order
    action: str
    hook_type: str
    start: int | None  # source offset (NFKC), None when unlocated
    end: int | None
    preview: str = ""


@dataclass
class TemporalCase:
    scene_index: int
    cue: str
    viewer_marked: bool
    planner_marked: bool
    source_preview: str


@dataclass
class JobOrder:
    scenes: list[ScenePlacement]
    total_chars: int
    hook_located: bool = False
    hook_ratio: float | None = None  # where scene 1 sits in the source, 0..1
    hook_moved: bool = False  # scene 1 comes from later in the source than scene 2's spot
    # When the hook moved: does scene 2 tell the viewer the story jumped back? Without it the
    # hook reads as the first event and everything after it as its consequence.
    rewind_marked: bool | None = None
    # When the hook moved: does a later scene reach the hook's source position again? If not,
    # the hook is never paid off in sequence.
    hook_reached: bool | None = None
    # When the hook moved: does a later clip call back to the hook with a non-empty `change`
    # (#950)? Without it an exact repeat of the hook passes every other check.
    hook_callback: bool | None = None
    rest_located: int = 0
    opening_hooks: int = 0  # scenes labelled `opening_hook` (#948)
    opening_hooks_misplaced: int = 0  # of those, not scene 1
    inversions: int = 0
    displaced: list[int] = field(default_factory=list)  # scene indexes outside the in-order run
    marked: list[int] = field(default_factory=list)  # scenes 2..N the live check skips (#947/#949)
    displaced_live: list[int] = field(default_factory=list)  # displaced with marked scenes left out
    unlocated: int = 0  # scenes whose excerpt is not in their own part
    out_of_part: list[int] = field(default_factory=list)  # of those, found in another part (#951)
    out_of_part_parts: list[int] = field(default_factory=list)  # the part each of those points at (#952)
    backward_jumps: list[tuple[int, int, float]] = field(default_factory=list)  # (from, to, drop ratio)
    temporal: list[TemporalCase] = field(default_factory=list)

    @property
    def measurable(self) -> bool:
        return self.rest_located >= MIN_LOCATED_REST

    @property
    def max_drop(self) -> float:
        return max((d for _, _, d in self.backward_jumps), default=0.0)


def _preview(text: str, start: int, end: int) -> str:
    return re.sub(r"\s+", " ", text[start:end]).strip()[:PREVIEW_CHARS]


def place_scenes(source: str, scenes: list[dict]) -> list[ScenePlacement]:
    """Locate each scene's excerpt. `source` must already be NFKC-normalized."""
    norm_src, src_index = coverage.normalize_with_index(source)
    placements = []
    for i, scene in enumerate(scenes):
        excerpt = unicodedata.normalize("NFKC", coverage.scene_excerpt(scene))
        spans = coverage.locate_excerpt(norm_src, src_index, excerpt) if excerpt and norm_src else []
        start = min(s for s, _ in spans) if spans else None
        end = max(e for _, e in spans) if spans else None
        placements.append(ScenePlacement(
            index=i,
            action=scene.get("adaptationAction") or "keep",
            hook_type=scene.get("hookType") or "",
            start=start,
            end=end,
            preview=_preview(source, start, end) if spans else "",
        ))
    return placements


def _fields_text(obj: dict, names: tuple[str, ...]) -> str:
    return " ".join(str(obj.get(n) or "") for n in names)


def find_temporal_cases(source: str, scenes: list[dict], placements: list[ScenePlacement],
                        window: int) -> list[TemporalCase]:
    cases = []
    for p in placements:
        if p.start is None:
            continue
        lo, hi = max(0, p.start - window), min(len(source), p.end + window)
        match = SOURCE_CUE_RE.search(source, lo, hi)
        if not match:
            continue
        scene = scenes[p.index]
        viewer_text = " ".join(_fields_text(c, VIEWER_CLIP_FIELDS) for c in scene.get("clips") or []
                               if isinstance(c, dict))
        planner_text = _fields_text(scene, PLANNER_SCENE_FIELDS)
        cue_lo = max(lo, match.start() - 25)
        cases.append(TemporalCase(
            scene_index=p.index,
            cue=match.group(0),
            viewer_marked=bool(MARKER_RE.search(viewer_text)) or has_time_marker(scene),
            planner_marked=bool(MARKER_RE.search(planner_text)),
            source_preview=_preview(source, cue_lo, match.end() + 35),
        ))
    return cases


def evaluate_order(source: str, scenes: list[dict], tolerance: float = DEFAULT_TOLERANCE,
                   cue_window: int = DEFAULT_CUE_WINDOW) -> JobOrder:
    source = unicodedata.normalize("NFKC", source or "")
    scenes = [s for s in (scenes or []) if isinstance(s, dict)]
    placements = place_scenes(source, scenes)
    total = len(source)
    tol = int(total * tolerance)
    result = JobOrder(scenes=placements, total_chars=total)
    hook_indexes = opening_hook_indexes(scenes)
    result.opening_hooks = len(hook_indexes)
    result.opening_hooks_misplaced = sum(1 for i in hook_indexes if i != 0)
    if not placements or not total:
        return result

    hook = placements[0]
    rest = [p for p in placements[1:] if p.start is not None]
    result.rest_located = len(rest)
    if hook.start is not None:
        result.hook_located = True
        result.hook_ratio = hook.start / total
        if rest:
            result.hook_moved = hook.start > rest[0].start + tol
        if result.hook_moved:
            after_hook = scenes[1] if len(scenes) > 1 else {}
            text = " ".join(
                _fields_text(c, VIEWER_CLIP_FIELDS) for c in after_hook.get("clips") or [] if isinstance(c, dict)
            )
            result.rewind_marked = (
                bool(REWIND_MARKER_RE.search(_GLOSSARY_ID_RE.sub(" ", text)))
                or after_hook.get("timeFrame") == "earlier"
                or bool(str(after_hook.get("timeLabel") or "").strip())
            )
            result.hook_reached = max(p.end for p in rest) >= hook.start - tol
            result.hook_callback = hook_callback_adds_meaning(scenes)

    positions = [p.start for p in rest]
    run = set(longest_ordered_run(positions, tol))
    result.displaced = [rest[k].index for k in range(len(rest)) if k not in run]
    callbacks = callback_scene_indexes(scenes)
    result.marked = [i for i in range(1, len(scenes)) if has_time_marker(scenes[i]) or i in callbacks]
    unmarked = [p for p in rest if p.index not in set(result.marked)]
    if len(unmarked) >= MIN_LOCATED_ORDER:
        live_run = set(longest_ordered_run([p.start for p in unmarked], tol))
        result.displaced_live = [unmarked[k].index for k in range(len(unmarked)) if k not in live_run]
    result.inversions = count_inversions(positions, tol)
    for a, b in zip(rest, rest[1:]):
        if a.start > b.start + tol:
            result.backward_jumps.append((a.index, b.index, (a.start - b.start) / total))
    result.temporal = find_temporal_cases(source, scenes, placements, cue_window)
    return result


# --------------------------------------------------------------------------- reporting


def _pct(n: int, d: int) -> str:
    return f"{100 * n / d:.0f}%" if d else "-"


def _sequence_line(order: JobOrder) -> str:
    parts = []
    displaced = set(order.displaced)
    jumped_to = {to for _, to, _ in order.backward_jumps}
    for p in order.scenes:
        where = f"@{p.start / order.total_chars:.0%}" if p.start is not None else "@?"
        flag = " <<" if p.index in jumped_to else ""
        flag += " *" if p.index in displaced else ""
        flag += " m" if p.index in order.marked else ""
        parts.append(f"S{p.index + 1}[{p.action}]{where}{flag}")
    return " | ".join(parts)


def _print_job_detail(row: dict) -> None:
    order: JobOrder = row["order"]
    print(f"  project={row['project_id']} job={row['id']} mode={row['mode']} target={row['target']} "
          f"scenes={len(order.scenes)} displaced={len(order.displaced)} live={len(order.displaced_live)} "
          f"marked={len(order.marked)} inversions={order.inversions}")
    print(f"    order: {_sequence_line(order)}")
    by_index = {p.index: p for p in order.scenes}
    for frm, to, drop in order.backward_jumps:
        a, b = by_index[frm], by_index[to]
        print(f"    jump S{frm + 1}->S{to + 1} back {drop:.0%}: "
              f"S{frm + 1} \"{a.preview}\" | S{to + 1} \"{b.preview}\"")
    for case in order.temporal:
        if not case.viewer_marked:
            where = "planner-only" if case.planner_marked else "none"
            print(f"    unmarked S{case.scene_index + 1} cue=\"{case.cue}\" marker={where}: \"{case.source_preview}\"")


def _report_hook_labels(rows: list[dict]) -> None:
    """#948: label-only, so every job counts, measurable or not."""
    counts = Counter(min(r["order"].opening_hooks, 2) for r in rows)
    misplaced = sum(1 for r in rows if r["order"].opening_hooks_misplaced)
    print("\nOpening-hook labels (client rule: max 1 per part, scene 1)")
    for k, label in ((0, "0"), (1, "1"), (2, "2+")):
        print(f"  opening_hook scenes = {label:<3}    {counts[k]:>4} ({_pct(counts[k], len(rows))})")
    print(f"  an opening_hook not scene 1    {misplaced} ({_pct(misplaced, len(rows))})")


def _report_out_of_part(rows: list[dict]) -> None:
    """#951, client rule [2].2: scenes not found in their own part, and how many of those are
    an exact, unique quote from another part. Every job counts, measurable or not."""
    unlocated = sum(r["order"].unlocated for r in rows)
    foreign = sum(len(r["order"].out_of_part) for r in rows)
    jobs = sum(1 for r in rows if r["order"].out_of_part)
    print("\nScenes not found in their own part (#951)")
    print(f"  unlocated scenes               {unlocated}")
    print(f"  of those, from another part    {foreign} ({_pct(foreign, unlocated)}) in {jobs} job(s)  "
          f"<- exact whole-excerpt quote, unique across parts")


def _report_seams(rows: list[dict]) -> None:
    """#952, client rule [2].3: per project, the seams between consecutive parts with a skipped
    ending/opening or a scene quoting the neighbouring part. Latest job per part; a project needs
    two consecutive parts to have a seam."""
    parts_by_project: dict[str, dict[int, dict]] = defaultdict(dict)
    for r in rows:
        if r.get("project_id") and r.get("part_index") is not None:
            # Rows are newest first (`_fetch`), so the first row seen per part is its latest job.
            parts_by_project[r["project_id"]].setdefault(r["part_index"], {
                "coverage": r["coverage"], "out_of_part": r["order"].out_of_part_parts})
    problems = total = 0
    flagged: list[tuple[str, dict]] = []
    for project_id, parts in parts_by_project.items():
        total += sum(1 for i in parts if i + 1 in parts)
        for seam in seam_problems(parts):
            problems += 1
            flagged.append((project_id, seam))
    print("\nSeams between parts (#952)")
    print(f"  seams checked                  {total} in {len(parts_by_project)} project(s)")
    print(f"  seams with a skip or overlap   {problems} ({_pct(problems, total)})")
    for project_id, s in flagged[:10]:
        print(f"    {project_id}: part {s['from'] + 1}->{s['to'] + 1} "
              f"tail {s['skipped_tail']:.0%} head {s['skipped_head']:.0%} overlap {s['overlap']}"
              + ("  (unverified)" if s["unverified"] else ""))


def _report_mode(mode: str, rows: list[dict], worst_n: int) -> None:
    measurable = [r for r in rows if r["order"].measurable]
    print(f"\n=== mode={mode}: {len(rows)} job(s), {len(measurable)} measurable "
          f"(>= {MIN_LOCATED_REST} located scenes after the hook)")
    _report_hook_labels(rows)
    _report_out_of_part(rows)
    _report_seams(rows)
    if not measurable:
        return

    hooked = [r for r in measurable if r["order"].hook_located]
    moved = [r for r in hooked if r["order"].hook_moved]
    print("\nHook (scene 1)")
    print(f"  located                        {len(hooked)}/{len(measurable)}")
    print(f"  pulled from later in source    {len(moved)} ({_pct(len(moved), len(hooked))})")
    bands = Counter()
    for r in moved:
        ratio = r["order"].hook_ratio
        bands["last 20%" if ratio >= 0.8 else "60-80%" if ratio >= 0.6 else "before 60%"] += 1
    for band in ("last 20%", "60-80%", "before 60%"):
        print(f"    from {band:<12} {bands[band]:>4}")

    print("\nOrder after the hook (scenes 2..N)")
    clean = [r for r in measurable if not r["order"].displaced]
    broken = [r for r in measurable if r["order"].displaced]
    print(f"  in source order                {len(clean)} ({_pct(len(clean), len(measurable))})")
    print(f"  >= 1 displaced scene           {len(broken)} ({_pct(len(broken), len(measurable))})  <- the report")
    dist = Counter(min(len(r["order"].displaced), 4) for r in measurable)
    for k in range(5):
        label = f"{k}+" if k == 4 else str(k)
        print(f"    displaced={label:<3} {dist[k]:>4}")
    live = [r for r in measurable if r["order"].displaced_live]
    exempted = sum(len(set(r["order"].displaced) & set(r["order"].marked)) for r in measurable)
    print(f"  >= 1 displaced, live check     {len(live)} ({_pct(len(live), len(measurable))})  "
          f"<- marked scenes left out (#947/#949)")
    print(f"  displaced scenes exempted      {exempted} (raw displaced that carry a marker)")
    marked = sum(1 for r in moved if r["order"].rewind_marked)
    reached = sum(1 for r in moved if r["order"].hook_reached)
    print(f"  scene 2 marks the jump back    {marked}/{len(moved)} ({_pct(marked, len(moved))})  "
          f"<- unmarked: the hook reads as the first event")
    print(f"  story catches up to the hook   {reached}/{len(moved)} ({_pct(reached, len(moved))})")
    called_back = sum(1 for r in moved if r["order"].hook_callback)
    print(f"  callback to hook with a change {called_back}/{len(moved)} ({_pct(called_back, len(moved))})  "
          f"<- v16+ only (#950); older prompts never ask for it")
    hook_and_broken = [r for r in broken if r["order"].hook_moved]
    print(f"  displaced AND hook moved       {len(hook_and_broken)} "
          f"(the 'pulled to the front and never returns' pattern)")

    displaced_actions = Counter()
    for r in measurable:
        actions = {p.index: p.action for p in r["order"].scenes}
        for idx in r["order"].displaced:
            displaced_actions[actions[idx]] += 1
    total_displaced = sum(displaced_actions.values())
    if total_displaced:
        unlabelled = total_displaced - displaced_actions["reorder"]
        print("\nLabels on displaced scenes (Gate 4 judge only sees reorder/visualize)")
        for action, n in displaced_actions.most_common():
            print(f"    {action:<10} {n:>4}")
        print(f"  not labelled reorder           {unlabelled}/{total_displaced} ({_pct(unlabelled, total_displaced)})")

    cases = [c for r in rows for c in r["order"].temporal]
    jobs_with = sum(1 for r in rows if r["order"].temporal)
    viewer = sum(1 for c in cases if c.viewer_marked)
    planner_only = sum(1 for c in cases if not c.viewer_marked and c.planner_marked)
    none = len(cases) - viewer - planner_only
    print(f"\nPast/dream candidates (source cue near the scene; {jobs_with} job(s), {len(cases)} scene(s))")
    print(f"  marked in viewer-facing fields {viewer} ({_pct(viewer, len(cases))})")
    print(f"  marked in planner fields only  {planner_only} ({_pct(planner_only, len(cases))})  <- never reaches the screen")
    print(f"  no marker anywhere             {none} ({_pct(none, len(cases))})")
    top_cues = Counter(c.cue for c in cases).most_common(8)
    if top_cues:
        print("  top cues: " + ", ".join(f"{cue}={n}" for cue, n in top_cues))

    worst = sorted(broken, key=lambda r: (len(r["order"].displaced), r["order"].max_drop), reverse=True)
    print(f"\n{min(worst_n, len(worst))} worst job(s) of {len(broken)} — hand-check these")
    print("  legend: S<n>[action]@<source position>, << = jumped back in the source, * = displaced, m = marked")
    for r in worst[:worst_n]:
        _print_job_detail(r)


def _report(rows: list[dict], skipped_i2v: int, skipped_other: int, worst_n: int, verbose: bool,
            tolerance: float) -> None:
    print(f"\nCompleted story_adaptation jobs evaluated: {len(rows)} "
          f"(skipped: {skipped_i2v} manga/webtoon, {skipped_other} no source or no scenes)")
    print(f"Backward-step tolerance: {tolerance:.0%} of the source")
    by_mode: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_mode[r["mode"]].append(r)
    for mode in sorted(by_mode, key=lambda m: (m != "animation", m)):
        if mode == "trailer":
            print("\n(trailer: the prompt orders scenes by emotional impact on purpose — "
                  "displacement here is by design; the past/dream numbers still apply)")
        _report_mode(mode, by_mode[mode], worst_n)

    if verbose:
        print("\nAll jobs")
        for r in rows:
            _print_job_detail(r)


# --------------------------------------------------------------------------- driver


PROMPT_ID = "story_adaptation"


def prompt_stamp(version: str) -> str:
    """`v15` or `15` -> `story_adaptation@v15`, the #716 stamp on the job doc."""
    version = version.strip()
    return f"{PROMPT_ID}@{version if version.startswith('v') else 'v' + version}"


def matches_prompt_version(job: dict, stamp: str) -> bool:
    """True when the job's main adaptation call ran on `stamp`. A job with no
    `promptStamps` predates #716 and never matches."""
    stamps = job.get("promptStamps")
    return isinstance(stamps, list) and stamp in stamps


async def _other_parts(job: dict, cache: dict[str, list | None]) -> dict[int, str]:
    """{part index: text} of the job's split, minus its own part; empty when the split cannot
    be loaded (#951). Cached per project: one Firestore read serves all of a project's parts."""
    project_id = job.get("project_id")
    if not project_id:
        return {}
    if project_id not in cache:
        cache[project_id] = None
        try:
            from app.services.firestore import get_story_splits_service
            splits = await get_story_splits_service().get_story_splits(project_id) or {}
            parts = splits.get("parts")
            if not parts and splits.get("resultKey"):
                from app.services.s3 import download_json_object
                parts = await download_json_object(splits["resultKey"])
            cache[project_id] = parts if isinstance(parts, list) else None
        except Exception as exc:
            print(f"  [warn] {project_id}: split not loadable ({exc})", file=sys.stderr)
    parts = cache[project_id] or []
    own = job.get("part_index") if job.get("part_index") is not None else 0
    return {i: p["text"] for i, p in enumerate(parts)
            if i != own and isinstance(p, dict) and isinstance(p.get("text"), str)}


async def audit(days: int, limit: int, project_id: str | None, job_id: str | None,
                csv_path: str | None, worst_n: int, verbose: bool, tolerance: float,
                cue_window: int, prompt_version: str | None = None) -> None:
    # Lazy: these pull in the Firestore client, which the unit tests never need.
    from scripts.audit_adaptation_coverage import _fetch, _is_i2v, _load_source

    since = datetime.now(UTC) - timedelta(days=days)
    jobs = await _fetch(project_id, since)
    if job_id:
        jobs = [j for j in jobs if j["id"] == job_id]
    # Client-side, like the date filter: array_contains + the type/status equalities would
    # need a composite index.
    stamp = prompt_stamp(prompt_version) if prompt_version else None
    if stamp:
        jobs = [j for j in jobs if matches_prompt_version(j, stamp)]
    jobs = jobs[:limit]
    print(f"Fetched {len(jobs)} completed story_adaptation job(s) in the last {days} day(s)"
          + (f" on {stamp}" if stamp else ""))

    rows: list[dict] = []
    splits_cache: dict[str, list | None] = {}
    skipped_i2v = skipped_other = 0
    for job in jobs:
        if _is_i2v(job.get("project_type")):
            skipped_i2v += 1
            continue
        scenes = (job.get("story_adaptation_result") or {}).get("adaptedScenes") or []
        source = await _load_source(job)
        if not source.strip() or not scenes:
            skipped_other += 1
            continue
        try:
            order = evaluate_order(source, scenes, tolerance, cue_window)
        except Exception as exc:
            print(f"  [warn] {job['id']}: order evaluation failed ({exc})", file=sys.stderr)
            skipped_other += 1
            continue
        unlocated = [p.index for p in order.scenes if p.start is None]
        order.unlocated = len(unlocated)
        # #951: the split is loaded only for jobs with an unlocated scene.
        other_parts = await _other_parts(job, splits_cache) if unlocated else {}
        if other_parts:
            dict_scenes = [x for x in scenes if isinstance(x, dict)]
            hits = locate_out_of_part(dict_scenes, unlocated, other_parts)
            order.out_of_part = sorted(hits)
            order.out_of_part_parts = [hits[i]["partIndex"] for i in order.out_of_part]
        rows.append({
            "id": job["id"],
            "project_id": job.get("project_id"),
            "mode": job.get("story_adaptation_mode") or "animation",
            "target": job.get("target_duration") or "-",
            "order": order,
            "part_index": job.get("part_index") if job.get("part_index") is not None else 0,
            "coverage": coverage.evaluate_source_coverage(source, scenes).to_dict(),
        })

    _report(rows, skipped_i2v, skipped_other, worst_n, verbose, tolerance)

    if csv_path and rows:
        cols = ["id", "project_id", "mode", "target", "scenes", "rest_located", "measurable",
                "hook_located", "hook_ratio", "hook_moved", "rewind_marked", "hook_reached", "hook_callback", "opening_hooks", "opening_hooks_misplaced", "displaced", "displaced_live", "marked", "inversions", "backward_jumps", "unlocated", "out_of_part",
                "max_drop", "displaced_not_reorder", "temporal_cases", "temporal_unmarked_viewer", "sequence"]
        with open(csv_path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=cols)
            writer.writeheader()
            for r in rows:
                o: JobOrder = r["order"]
                actions = {p.index: p.action for p in o.scenes}
                writer.writerow({
                    "id": r["id"],
                    "project_id": r["project_id"],
                    "mode": r["mode"],
                    "target": r["target"],
                    "scenes": len(o.scenes),
                    "rest_located": o.rest_located,
                    "measurable": o.measurable,
                    "hook_located": o.hook_located,
                    "hook_ratio": f"{o.hook_ratio:.3f}" if o.hook_ratio is not None else "",
                    "hook_moved": o.hook_moved,
                    "rewind_marked": o.rewind_marked,
                    "hook_reached": o.hook_reached,
                    "hook_callback": o.hook_callback,
                    "opening_hooks": o.opening_hooks,
                    "opening_hooks_misplaced": o.opening_hooks_misplaced,
                    "unlocated": o.unlocated,
                    "out_of_part": len(o.out_of_part),
                    "displaced": len(o.displaced),
                    "displaced_live": len(o.displaced_live),
                    "marked": len(o.marked),
                    "inversions": o.inversions,
                    "backward_jumps": len(o.backward_jumps),
                    "max_drop": f"{o.max_drop:.3f}",
                    "displaced_not_reorder": sum(1 for i in o.displaced if actions[i] != "reorder"),
                    "temporal_cases": len(o.temporal),
                    "temporal_unmarked_viewer": sum(1 for c in o.temporal if not c.viewer_marked),
                    "sequence": _sequence_line(o),
                })
        print(f"\nWrote {len(rows)} row(s) to {csv_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit Story Adaptation scene order and past/dream markers (read-only).")
    parser.add_argument("--days", type=int, default=60, help="Look-back window in days (default: 60)")
    parser.add_argument("--limit", type=int, default=300, help="Max newest jobs to evaluate (default: 300)")
    parser.add_argument("--project-id", default=None, help="Limit to a single project (default: all)")
    parser.add_argument("--job-id", default=None, help="Evaluate a single job (combine with --project-id to speed up)")
    parser.add_argument("--worst", type=int, default=10, help="How many worst jobs to detail per mode (default: 10)")
    parser.add_argument("--tolerance", type=float, default=DEFAULT_TOLERANCE,
                        help=f"Ignore backward steps under this share of the source (default: {DEFAULT_TOLERANCE})")
    parser.add_argument("--cue-window", type=int, default=DEFAULT_CUE_WINDOW,
                        help=f"Source chars around each excerpt searched for past/dream cues (default: {DEFAULT_CUE_WINDOW})")
    parser.add_argument("--csv", dest="csv_path", default=None, help="Also write one row per job to this CSV")
    parser.add_argument("--verbose", action="store_true", help="Detail every job")
    parser.add_argument("--prompt-version", default=None,
                        help="Only jobs whose main call ran on this story_adaptation prompt version "
                             "(e.g. v15), from the job's promptStamps (#716). Default: all versions")
    parser.add_argument("--env-file", default=None,
                        help="Read Firestore/S3 settings from this dotenv instead of .env (e.g. sandbox/.env)")
    args = parser.parse_args()

    if args.env_file:
        # Before anything imports app.config: get_settings() is lru_cached, and process env
        # outranks the `.env` file pydantic-settings reads, so these values win.
        from dotenv import load_dotenv

        if not load_dotenv(args.env_file, override=True):
            parser.error(f"--env-file {args.env_file}: not found or empty")
    from app.config import get_settings

    print(f"Reading Firestore project: {get_settings().firebase_project_id}")

    # Excerpts are Korean; the default Windows console codec cannot print them.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    asyncio.run(audit(args.days, args.limit, args.project_id, args.job_id, args.csv_path, args.worst,
                      args.verbose, args.tolerance, args.cue_window, args.prompt_version))


if __name__ == "__main__":
    main()

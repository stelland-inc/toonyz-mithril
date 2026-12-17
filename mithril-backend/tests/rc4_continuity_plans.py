"""Invented narrative plans and scripts for the Stream C tests (no real project or story text)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.services.rc4_narrative.schema import NarrativePlan

FIXTURE = Path(__file__).parent / "fixtures" / "rc4_narrative" / "lighthouse_30s.json"
_SECTION = {"setup": "setup", "inciting_incident": "inciting_incident", "rising_action": "rising_action",
            "turning_point": "rising_action", "climax": "climax", "falling_action": "resolution",
            "resolution": "resolution"}


def lighthouse() -> NarrativePlan:
    return NarrativePlan.model_validate(json.loads(FIXTURE.read_text(encoding="utf-8")))


def _scores(level: int) -> dict[str, int]:
    return {k: level for k in ("plot", "character", "emotion", "conflict", "causal", "climax_relevance",
                               "resolution_relevance")}


def make_plan(beats: list[dict[str, Any]], target: int, characters: list[tuple[str, str]] | None = None,
              dropped: list[dict[str, Any]] | None = None, climax_kind: str = "decision") -> NarrativePlan:
    """A valid plan from short beat specs: id, role, importance, sec, and optional deps, pays, learns, chars, impact.

    Seconds are scaled so the kept beats add up to ``target``; dropped beats get 0 s.
    """
    dropped_ids = {d["beat_id"] for d in dropped or []}
    kept = [b for b in beats if b["id"] not in dropped_ids]
    raw = sum(b["sec"] for b in kept)
    # Scaled to the target, with Stream B's floor of 2 s per on-screen beat where it fits: a short beat is raised to
    # 2 s and the longest kept beat gives up the difference, so the total stays on the target.
    scaled = {b["id"]: round(b["sec"] * target / raw, 3) for b in kept}
    short = {k: 2.0 - v for k, v in scaled.items() if v < 2.0}
    # A target too short for the floor (the tests of a skipped allocation) keeps the plain scaling.
    if short and 2.0 * len(scaled) <= target:
        longest = max(scaled, key=scaled.get)
        scaled = {k: max(v, 2.0) for k, v in scaled.items()}
        scaled[longest] = round(scaled[longest] - sum(short.values()), 3)
    out_beats = []
    for b in beats:
        sec = 0.0 if b["id"] in dropped_ids else scaled[b["id"]]
        out_beats.append({
            "beat_id": b["id"], "scene_id": b.get("scene"), "event": b.get("event", f"Event of {b['id']}."),
            "narrative_role": b["role"], "importance": b["importance"],
            "importance_scores": _scores({"critical": 5, "major": 4, "supporting": 2, "minor": 1}[b["importance"]]),
            "emotional_impact": b.get("impact", "medium"), "characters_involved": b.get("chars", ["mira"]),
            "causal_dependencies": b.get("deps", []), "pays_off": b.get("pays", []),
            "knowledge_changes": [{"character_id": who, "learns": fact} for who, fact in b.get("learns", [])],
            "must_preserve": b["importance"] == "critical", "estimated_duration_sec": sec,
            "reason_for_duration": "invented",
        })
    by_role: dict[str, list[str]] = {}
    for b in beats:
        by_role.setdefault(b["role"], []).append(b["id"])
    climax = by_role["climax"][0]
    allocation: dict[str, dict[str, Any]] = {}
    for b in out_beats:
        if b["beat_id"] in dropped_ids:
            continue
        section = _SECTION[b["narrative_role"]]
        entry = allocation.setdefault(section, {"section": section, "seconds": 0.0, "beat_ids": [], "reason": "r"})
        entry["seconds"] = round(entry["seconds"] + b["estimated_duration_sec"], 3)
        entry["beat_ids"].append(b["beat_id"])
    people = characters or [("mira", "Mira"), ("oren", "Oren")]
    plan = {
        "version": "rc4.narrative.v1", "premise": "An invented premise.", "central_conflict": "An invented conflict.",
        "protagonist_ids": [people[0][0]],
        "characters": [{"id": pid, "name": name, "motivation": "m", "relationships": [], "arc": "a"}
                       for pid, name in people],
        "beats": out_beats,
        "structure": {
            "setup": by_role.get("setup", []), "inciting_incident": (by_role.get("inciting_incident") or [None])[0],
            "rising_action": by_role.get("rising_action", []), "turning_points": by_role.get("turning_point", []),
            "climax": climax, "falling_action": by_role.get("falling_action", []),
            "resolution": by_role.get("resolution", []),
        },
        "climax": {"beat_id": climax, "kind": climax_kind, "reason": "The choice decides everything."},
        "adaptation": {
            "target_duration_sec": target, "strategy": "s", "kept_beat_ids": [b["id"] for b in kept],
            "compressed": [], "dropped": dropped or [], "allocation": list(allocation.values()),
            "total_sec": round(sum(a["seconds"] for a in allocation.values()), 3), "tradeoffs": [],
        },
    }
    return NarrativePlan.model_validate(plan)


def orchard(target: int = 60) -> NarrativePlan:
    """The owner's 60 s example: setup 8, inciting 8, rising 14 (a minor and a major beat), climax 20, resolution 10."""
    return make_plan([
        {"id": "B001", "role": "setup", "importance": "major", "sec": 8, "scene": "SC1",
         "event": "Mira tends the last orchard on the hill."},
        {"id": "B002", "role": "inciting_incident", "importance": "critical", "sec": 8, "scene": "SC2", "deps": ["B001"],
         "event": "A surveyor marks the orchard for flooding.",
         "learns": [("mira", "The valley dam will flood the orchard in spring.")]},
        {"id": "B003", "role": "rising_action", "importance": "minor", "sec": 4, "scene": "SC3", "deps": ["B002"],
         "event": "Mira walks the rows at dusk."},
        {"id": "B004", "role": "rising_action", "importance": "major", "sec": 10, "scene": "SC4", "deps": ["B002"],
         "event": "Oren offers to buy the trees as cuttings.", "chars": ["mira", "oren"]},
        {"id": "B005", "role": "climax", "importance": "critical", "sec": 20, "scene": "SC5", "deps": ["B004"],
         "pays": ["B001"], "impact": "high", "chars": ["mira", "oren"],
         "event": "Mira grafts the oldest tree onto Oren's rootstock and lets the orchard go."},
        {"id": "B006", "role": "resolution", "importance": "critical", "sec": 10, "scene": "SC6", "deps": ["B005"],
         "pays": ["B004"], "event": "In a new valley, the grafted tree blossoms."},
    ], target)


def clocktower(target: int = 120) -> NarrativePlan:
    """Many beats, two minor ones, a turning point and a revelation climax."""
    return make_plan([
        {"id": "B001", "role": "setup", "importance": "supporting", "sec": 10, "event": "Tam winds the town clock."},
        {"id": "B002", "role": "setup", "importance": "minor", "sec": 6, "event": "Children race the noon bell."},
        {"id": "B003", "role": "inciting_incident", "importance": "critical", "sec": 12, "deps": ["B001"],
         "event": "The clock stops at the hour Tam's mentor vanished."},
        {"id": "B004", "role": "rising_action", "importance": "major", "sec": 14, "deps": ["B003"],
         "event": "Tam finds gears filed by hand."},
        {"id": "B005", "role": "rising_action", "importance": "minor", "sec": 6, "deps": ["B003"],
         "event": "Tam asks the baker about the night."},
        {"id": "B006", "role": "turning_point", "importance": "critical", "sec": 14, "deps": ["B004"],
         "event": "The filings match the mentor's own tools."},
        {"id": "B007", "role": "climax", "importance": "critical", "sec": 34, "deps": ["B006"], "pays": ["B003"],
         "impact": "high", "event": "Inside the mechanism, Tam finds the mentor's letter: he stopped time to be found."},
        {"id": "B008", "role": "resolution", "importance": "critical", "sec": 24, "deps": ["B007"],
         "event": "Tam restarts the clock for the town."},
    ], target, characters=[("tam", "Tam")], climax_kind="revelation")


def script_for(scene_estimates: list[float], prefix: str = "SC", speaker: str = "MIRA",
               lines: dict[int, str] | None = None) -> dict[str, Any]:
    """A Step 2 script with one action beat per scene (plus a spoken line where ``lines`` gives one)."""
    scenes = []
    for i, estimate in enumerate(scene_estimates, 1):
        beats = [{"beat_id": f"S{i:02d}_B01", "kind": "action", "actor_refs": [speaker], "text": "움직인다.",
                  "delivery": "visual", "source_refs": [f"P{i:04d}"], "event_refs": [f"E{i}"]}]
        if lines and i in lines:
            beats.append({"beat_id": f"S{i:02d}_B02", "kind": "dialogue", "actor_refs": [speaker], "text": lines[i],
                          "delivery": "spoken", "source_refs": [f"P{i:04d}"], "event_refs": []})
        scenes.append({"scene_id": f"{prefix}{i}", "location_ref": "L1", "time_context": "낮", "purpose": f"장면 {i}",
                       "estimated_duration_sec": estimate, "beats": beats})
    return {"scenes": scenes, "adaptation_changes": []}

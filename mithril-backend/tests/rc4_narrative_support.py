"""Shared helpers for the Stream B narrative tests: the invented-story fixtures and a script built from a plan.

Every fixture under ``tests/fixtures/rc4_narrative/`` except ``lighthouse_30s.json`` is ``{title, brief, story, plan}``:
an invented story (paragraphs and its StoryPack) and a hand-written model reply for it. ``script_from_plan`` writes the
02 script a model following the plan would return: one scene per part of the allocation, one beat per on-screen plan
beat, citing the plan beat's paragraphs and events, with the part's seconds.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "rc4_narrative"
STORIES = sorted(p.stem for p in FIXTURES.glob("*.json") if p.stem != "lighthouse_30s")


def load(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def script_from_plan(plan: dict[str, Any], story_pack: dict[str, Any], *, tags: bool = False) -> dict[str, Any]:
    beats = {b["beat_id"]: b for b in plan["beats"]}
    entity_ids = {e["entity_id"] for e in story_pack["entities"]}
    location = story_pack["locations"][0]["location_id"]
    scenes = []
    for n, part in enumerate(plan["adaptation"]["allocation"], start=1):
        script_beats = []
        for bid in part["beat_ids"]:
            beat = beats[bid]
            script_beats.append(
                {
                    "beat_id": f"SC{n}-{len(script_beats) + 1}",
                    "kind": "action",
                    "actor_refs": [c for c in beat["characters_involved"] if c in entity_ids][:1],
                    "text": beat["event"],
                    "delivery": "visual",
                    "source_refs": list(beat["source_refs"]) or ["P0001"],
                    "event_refs": list(beat["event_refs"]),
                }
            )
        scenes.append(
            {
                "scene_id": f"SC{n}",
                "location_ref": location,
                "time_context": "night",
                "purpose": part["reason"],
                "estimated_duration_sec": part["seconds"],
                "beats": script_beats,
                **({"narrative_beat_ids": list(part["beat_ids"])} if tags else {}),
            }
        )
    return {"scenes": scenes, "adaptation_changes": []}


def drop_beat(plan: dict[str, Any], bid: str, carrier: str | None) -> dict[str, Any]:
    """``plan`` with ``bid`` moved to dropped and its seconds removed from the part (so the total falls short)."""
    d = copy.deepcopy(plan)
    a = d["adaptation"]
    if bid in a["kept_beat_ids"]:
        a["kept_beat_ids"].remove(bid)
    for c in a["compressed"]:
        c["beat_ids"] = [b for b in c["beat_ids"] if b != bid]
    a["compressed"] = [c for c in a["compressed"] if c["beat_ids"]]
    a["dropped"].append({"beat_id": bid, "reason": "length", "function_carried_by": carrier})
    beat = next(b for b in d["beats"] if b["beat_id"] == bid)
    seconds = beat["estimated_duration_sec"]
    beat["estimated_duration_sec"] = 0
    for part in a["allocation"]:
        if bid in part["beat_ids"]:
            part["beat_ids"].remove(bid)
            part["seconds"] -= seconds
    a["total_sec"] -= seconds
    return d


def critical_non_climax(plan: dict[str, Any]) -> str:
    """A critical on-screen beat that is neither the climax nor a resolution beat."""
    skip = {plan["climax"]["beat_id"], *plan["structure"]["resolution"]}
    dropped = {d["beat_id"] for d in plan["adaptation"]["dropped"]}
    return next(
        b["beat_id"] for b in plan["beats"]
        if b["importance"] == "critical" and b["beat_id"] not in skip and b["beat_id"] not in dropped
    )

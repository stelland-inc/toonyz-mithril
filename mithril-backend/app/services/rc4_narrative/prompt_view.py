"""What 02 (the adaptation script) is sent of a narrative plan, and what the page shows of it.

``script_view`` is the ``narrative_plan`` field of the 02 request: only what the script writer needs (no scores, no
per-beat reasons), the on-screen beats in story order with their part and seconds, the dropped beats with their
carrier, and the trade-offs. ``required_event_ids`` fills the package's ``editorial_contract.required_events`` with
the StoryPack events of the critical on-screen beats, so 02's own rule for required events also holds them.
``summary`` is the run doc's ``narrativePlan`` record that the Step 2 page reads: plain values, no ids beyond what the
page needs to order them. Pure: no I/O.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from app.services.rc4_narrative.schema import Beat, NarrativePlan

SUMMARY_VERSION = 1


def on_screen_ids(plan: NarrativePlan) -> set[str]:
    a = plan.adaptation
    return set(a.kept_beat_ids) | {bid for c in a.compressed for bid in c.beat_ids}


def _part_of(plan: NarrativePlan) -> dict[str, str]:
    return {bid: part.section for part in plan.adaptation.allocation for bid in part.beat_ids}


def is_critical(beat: Beat) -> bool:
    return beat.importance == "critical" or beat.must_preserve


def plan_digest(plan: NarrativePlan) -> str:
    """A short digest of the plan as stored, so a later reader can tell which plan a check was made against."""
    raw = json.dumps(plan.model_dump(mode="json"), ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def script_view(plan: NarrativePlan) -> dict[str, Any]:
    """The ``narrative_plan`` field of the 02 request."""
    shown = on_screen_ids(plan)
    part = _part_of(plan)
    merged = {bid: i for i, c in enumerate(plan.adaptation.compressed) for bid in c.beat_ids}
    by_id = {b.beat_id: b for b in plan.beats}
    return {
        "target_duration_sec": plan.adaptation.target_duration_sec,
        "premise": plan.premise,
        "central_conflict": plan.central_conflict,
        "protagonist_ids": list(plan.protagonist_ids),
        "characters": [
            {"id": c.id, "name": c.name, "motivation": c.motivation, "arc": c.arc} for c in plan.characters
        ],
        "strategy": plan.adaptation.strategy,
        "climax": {"beat_id": plan.climax.beat_id, "kind": plan.climax.kind, "reason": plan.climax.reason},
        # Round 2: the ending by the plan's own structure (``structure.resolution``), not by the part it sits in.
        "resolution_beat_ids": [bid for bid in plan.structure.resolution if bid in shown],
        "on_screen": [
            {
                "beat_id": b.beat_id,
                "event": b.event,
                "role": b.narrative_role,
                "importance": b.importance,
                "part": part.get(b.beat_id),
                "seconds": b.estimated_duration_sec,
                "source_refs": list(b.source_refs),
                "event_refs": list(b.event_refs),
                "knowledge_changes": [k.model_dump() for k in b.knowledge_changes],
                **({"compressed_group": merged[b.beat_id]} if b.beat_id in merged else {}),
            }
            for b in plan.beats
            if b.beat_id in shown
        ],
        "compressed": [{"group": i, "beat_ids": list(c.beat_ids), "into": c.into}
                       for i, c in enumerate(plan.adaptation.compressed)],
        "dropped": [
            {
                "beat_id": d.beat_id,
                "event": by_id[d.beat_id].event if d.beat_id in by_id else "",
                "function_carried_by": d.function_carried_by,
            }
            for d in plan.adaptation.dropped
        ],
        "parts": [{"part": p.section, "seconds": p.seconds, "beat_ids": list(p.beat_ids)}
                  for p in plan.adaptation.allocation],
        "tradeoffs": list(plan.adaptation.tradeoffs),
    }


def required_event_ids(plan: NarrativePlan, known_event_ids: list[str]) -> list[str]:
    """The StoryPack events of the critical on-screen beats, in StoryPack order, only ids the StoryPack has."""
    shown = on_screen_ids(plan)
    wanted = {ref for b in plan.beats if b.beat_id in shown and is_critical(b) for ref in b.event_refs}
    return [eid for eid in known_event_ids if eid in wanted]


def summary(plan: NarrativePlan) -> dict[str, Any]:
    """The run doc's ``narrativePlan`` record for the page: what Mithril understood, in the plan's own words."""
    by_id = {b.beat_id: b for b in plan.beats}

    def event(bid: str | None) -> str:
        return by_id[bid].event if bid in by_id else ""

    return {
        "status": "ready",
        "version": plan.version,
        "summaryVersion": SUMMARY_VERSION,
        "planDigest": plan_digest(plan),
        "targetDurationSec": plan.adaptation.target_duration_sec,
        "premise": plan.premise,
        "centralConflict": plan.central_conflict,
        "climax": {"beatId": plan.climax.beat_id, "kind": plan.climax.kind, "event": event(plan.climax.beat_id),
                   "reason": plan.climax.reason},
        "strategy": plan.adaptation.strategy,
        "beatCount": len(plan.beats),
        "onScreenCount": len(on_screen_ids(plan)),
        "compressed": [{"events": [event(b) for b in c.beat_ids], "into": c.into} for c in plan.adaptation.compressed],
        "dropped": [
            {"event": event(d.beat_id), "reason": d.reason,
             "carriedBy": event(d.function_carried_by) if d.function_carried_by else None}
            for d in plan.adaptation.dropped
        ],
        "parts": [{"part": p.section, "seconds": p.seconds} for p in plan.adaptation.allocation],
        "tradeoffs": list(plan.adaptation.tradeoffs),
    }

"""The narrative plan contract (``rc4.narrative.v1``), shared by story intelligence and storyboard planning.

One plan per Step 2 script run. It records what the model understood about the whole source story, scored per beat,
and how that story is told in the user's chosen duration:

- ``beats``: every narrative beat of the *source* story, in story order, each with its role, its importance and the
  reason for its seconds. A beat names the beats it depends on (``causal_dependencies``) and the facts each character
  learns in it (``knowledge_changes``), so later stages can keep cause and effect and character knowledge straight.
- ``structure``: setup, inciting incident, rising action, turning points, climax, resolution, by beat id.
- ``climax``: the decisive moment and its kind; it need not be physical.
- ``adaptation``: for the target duration, which beats are kept, compressed (and into what) or dropped (and which
  kept beat carries the dropped one's function), the seconds per section and the trade-offs said out loud.

The model returns this shape through a strict JSON schema (``strict_json_schema()``): every field is required and
optional values are ``null``. ``validate_plan`` then checks what a schema cannot: ids resolve, the climax and the
resolution are kept, no critical beat disappears without a carrier, and the seconds add up to the target.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

PLAN_VERSION = "rc4.narrative.v1"

NarrativeRole = Literal[
    "setup", "inciting_incident", "rising_action", "turning_point", "climax", "falling_action", "resolution"
]
Importance = Literal["critical", "major", "supporting", "minor"]
Impact = Literal["low", "medium", "high"]
ClimaxKind = Literal[
    "physical_confrontation", "revelation", "sacrifice", "decision", "confession", "relationship_change", "other"
]
Section = Literal["setup", "inciting_incident", "rising_action", "climax", "resolution"]

IMPORTANCE_RANK: dict[str, int] = {"critical": 3, "major": 2, "supporting": 1, "minor": 0}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Relationship(_Strict):
    with_id: str = Field(description="The other character's id.")
    relation: str = Field(description="What they are to each other at the start, in a few words.")


class CharacterProfile(_Strict):
    id: str = Field(description="The character's id as the script and records use it.")
    name: str
    motivation: str = Field(description="What they want and why, from the story itself.")
    relationships: list[Relationship]
    arc: str = Field(description="How they change by the end; 'unchanged' when they do not.")


class ImportanceScores(_Strict):
    """0 (none) to 5 (essential) per dimension; visual spectacle is deliberately not one of them."""

    plot: int = Field(ge=0, le=5)
    character: int = Field(ge=0, le=5)
    emotion: int = Field(ge=0, le=5)
    conflict: int = Field(ge=0, le=5)
    causal: int = Field(ge=0, le=5, description="How much later beats depend on this one.")
    climax_relevance: int = Field(ge=0, le=5)
    resolution_relevance: int = Field(ge=0, le=5)


class KnowledgeChange(_Strict):
    character_id: str
    learns: str = Field(description="The fact the character learns in this beat; they do not know it before.")


class Beat(_Strict):
    beat_id: str = Field(description="B001, B002, ... in source story order.")
    scene_id: str | None = Field(description="The source scene the beat happens in (S01, ...), null if unclear.")
    event: str = Field(description="What happens, one or two sentences, no invented facts.")
    narrative_role: NarrativeRole
    importance: Importance
    importance_scores: ImportanceScores
    emotional_impact: Impact
    characters_involved: list[str]
    causal_dependencies: list[str] = Field(description="beat_ids that must be understood before this one.")
    pays_off: list[str] = Field(description="beat_ids whose setup this beat pays off.")
    knowledge_changes: list[KnowledgeChange]
    must_preserve: bool = Field(description="True when the story does not make sense without this beat.")
    estimated_duration_sec: float = Field(ge=0, description="Seconds in the adapted video; 0 when dropped.")
    reason_for_duration: str
    # Added 2026-12-17 (Stream B): where the beat is in the source, so the script's beats and the storyboard can be
    # matched to it without the model writing plan ids into the script. Defaults keep older plans (the lighthouse
    # fixture) valid; the strict schema still asks the model for both.
    source_refs: list[str] = Field(
        default_factory=list, description="The source paragraph ids (P0001, ...) the beat happens in."
    )
    event_refs: list[str] = Field(
        default_factory=list, description="The StoryPack event ids (events[].event_id) this beat is part of."
    )


class StoryStructure(_Strict):
    setup: list[str]
    inciting_incident: str | None
    rising_action: list[str]
    turning_points: list[str]
    climax: str | None
    falling_action: list[str]
    resolution: list[str]


class Climax(_Strict):
    beat_id: str
    kind: ClimaxKind
    reason: str = Field(description="Why this, and not a louder moment, is the decisive one.")


class Compression(_Strict):
    beat_ids: list[str] = Field(description="Source beats merged into one moment on screen.")
    into: str = Field(description="What the viewer sees instead, in one sentence.")
    reason: str


class Drop(_Strict):
    beat_id: str
    reason: str
    function_carried_by: str | None = Field(
        description="The kept beat that now carries this beat's narrative function; required for a critical beat."
    )


class SectionAllocation(_Strict):
    section: Section
    seconds: float = Field(ge=0)
    beat_ids: list[str]
    reason: str


class Adaptation(_Strict):
    target_duration_sec: int = Field(gt=0)
    strategy: str = Field(description="How this story is told in this length, in two or three sentences.")
    kept_beat_ids: list[str]
    compressed: list[Compression]
    dropped: list[Drop]
    allocation: list[SectionAllocation]
    total_sec: float
    tradeoffs: list[str] = Field(description="What the length costs the story, said plainly; empty if nothing.")


class NarrativePlan(_Strict):
    version: Literal["rc4.narrative.v1"]
    premise: str
    central_conflict: str
    protagonist_ids: list[str]
    characters: list[CharacterProfile]
    beats: list[Beat]
    structure: StoryStructure
    climax: Climax
    adaptation: Adaptation


# --------------------------------------------------------------------------------------------- strict schema


def _strictify(node: object, defs: dict) -> object:
    """Inline $refs and make the schema OpenAI-strict: every property required, no extras, nullable via anyOf."""
    if isinstance(node, dict):
        if "$ref" in node:
            return _strictify(defs[node["$ref"].split("/")[-1]], defs)
        # Numeric bounds are left out (validate_plan and pydantic re-check them); const becomes a one-value enum.
        dropped_keys = ("$defs", "title", "default", "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum")
        out = {k: _strictify(v, defs) for k, v in node.items() if k not in dropped_keys}
        if "const" in out:
            out["enum"] = [out.pop("const")]
        if out.get("type") == "object" and "properties" in out:
            out["required"] = list(out["properties"])
            out["additionalProperties"] = False
        return out
    if isinstance(node, list):
        return [_strictify(v, defs) for v in node]
    return node


def strict_json_schema() -> dict:
    """The plan's JSON schema in the form OpenAI's strict Structured Outputs accept."""
    raw = NarrativePlan.model_json_schema()
    return _strictify(raw, raw.get("$defs", {}))  # type: ignore[return-value]


# --------------------------------------------------------------------------------------------- checks

DURATION_TOLERANCE_SEC = 2.0


def validate_plan(plan: NarrativePlan, *, target_duration_sec: int | None = None) -> list[str]:
    """What is wrong with ``plan`` beyond its shape; an empty list means it can be used.

    Checked: unique beat ids; every reference resolves; the climax beat exists, is a climax and is kept; at least one
    resolution beat is kept; a critical or must-preserve beat is kept, compressed, or dropped with a kept carrier;
    a dropped beat has 0 seconds and a kept one more than 0; the allocation sums to the target (within tolerance) and
    equals the kept beats' seconds; a kept beat's causal dependencies are kept, compressed or carried.
    """
    problems: list[str] = []
    ids = [b.beat_id for b in plan.beats]
    known = set(ids)
    if len(known) != len(ids):
        problems.append("duplicate beat_id")
    by_id = {b.beat_id: b for b in plan.beats}

    def _check_refs(where: str, refs: list[str] | None) -> None:
        for ref in refs or []:
            if ref not in known:
                problems.append(f"{where} names unknown beat {ref}")

    for b in plan.beats:
        _check_refs(f"{b.beat_id}.causal_dependencies", b.causal_dependencies)
        _check_refs(f"{b.beat_id}.pays_off", b.pays_off)
    s = plan.structure
    for name in ("setup", "rising_action", "turning_points", "falling_action", "resolution"):
        _check_refs(f"structure.{name}", getattr(s, name))
    _check_refs("structure.inciting_incident", [s.inciting_incident] if s.inciting_incident else [])
    _check_refs("structure.climax", [s.climax] if s.climax else [])

    a = plan.adaptation
    kept = set(a.kept_beat_ids)
    compressed = {bid for c in a.compressed for bid in c.beat_ids}
    dropped = {d.beat_id: d for d in a.dropped}
    _check_refs("adaptation.kept_beat_ids", a.kept_beat_ids)
    _check_refs("adaptation.compressed", sorted(compressed))
    _check_refs("adaptation.dropped", list(dropped))
    for c in a.allocation:
        _check_refs(f"allocation.{c.section}", c.beat_ids)
    on_screen = kept | compressed
    overlap = on_screen & set(dropped)
    if overlap:
        problems.append(f"beats both kept and dropped: {sorted(overlap)}")
    missing = known - on_screen - set(dropped)
    if missing:
        problems.append(f"beats neither kept, compressed nor dropped: {sorted(missing)}")

    if plan.climax.beat_id not in known:
        problems.append(f"climax beat {plan.climax.beat_id} is unknown")
    else:
        if plan.climax.beat_id not in on_screen:
            problems.append("the climax is not kept")
        if s.climax and s.climax != plan.climax.beat_id:
            problems.append("structure.climax and climax.beat_id disagree")
    if not (set(s.resolution) & on_screen):
        problems.append("no resolution beat is kept")

    for bid, d in dropped.items():
        beat = by_id.get(bid)
        if beat is None:
            continue
        if beat.importance == "critical" or beat.must_preserve:
            if not d.function_carried_by or d.function_carried_by not in on_screen:
                problems.append(f"critical beat {bid} dropped without a kept carrier")
        if beat.estimated_duration_sec > 0:
            problems.append(f"dropped beat {bid} still has {beat.estimated_duration_sec}s")
    for bid in kept:
        beat = by_id.get(bid)
        if beat is not None and beat.estimated_duration_sec <= 0:
            problems.append(f"kept beat {bid} has no seconds")
        if beat is not None:
            for dep in beat.causal_dependencies:
                if dep not in known:
                    continue  # already named as unknown
                carried = any(d.function_carried_by in on_screen for d in a.dropped if d.beat_id == dep)
                if dep not in on_screen and not carried:
                    problems.append(f"kept beat {bid} depends on {dep}, which is gone with nothing carrying it")

    target = target_duration_sec if target_duration_sec is not None else a.target_duration_sec
    alloc_total = sum(c.seconds for c in a.allocation)
    if abs(alloc_total - target) > DURATION_TOLERANCE_SEC:
        problems.append(f"allocation sums to {alloc_total:g}s, target is {target}s")
    if abs(a.total_sec - alloc_total) > 0.5:
        problems.append(f"total_sec {a.total_sec:g} differs from the allocation {alloc_total:g}")
    beat_total = sum(by_id[b].estimated_duration_sec for b in on_screen if b in by_id)
    if abs(beat_total - alloc_total) > DURATION_TOLERANCE_SEC:
        problems.append(f"kept beats take {beat_total:g}s but the allocation is {alloc_total:g}s")
    return problems

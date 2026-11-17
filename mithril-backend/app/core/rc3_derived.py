"""RC4 SA-P4 P4-D-4a: every derived field of a direction, from explicit inputs (pure).

The derived fields are what the direction job stores beside the scene graphs: timelines, shot states, world, identity,
relationship, ability and timeline checks, the sound plan and the series-ledger conflicts. They are computed here and
nowhere else:

- ``staged_fields``: the fields ``_stage`` adds beside the scene graphs, in its order;
- ``ledger_args`` and ``ledger_conflicts``: the series-ledger check the job runs after staging (main and shadow), with
  ``ledger_facts`` resolving the approved facts it checks against;
- ``derive``: all of them at once, in the job's order, from one set of inputs. The direction job reaches the same
  functions through its two call sites (``_stage`` and the ledger block), so they keep their names and patch points;
  ``tests/test_rc3_derived.py`` pins ``derive`` to what the job stores.

No I/O and no settings. The 12 settings that change a derived field arrive as ``flags`` (``flags_from``); the inputs the
job reads (the world state, the flashback states, the abilities, the relationships, the ledger facts) arrive as values
(``app/services/rc3_derived_inputs`` reads them). A derived field whose verified scene state cannot be read
(``StampedGraphError``) is left out and named in ``unavailable``, in the job's order, and ``left_out`` is told at once
(the job logs it, P4-C-6); every other error propagates.

P4-D-4b (AS-14): ``digest`` and ``derived_inputs`` build a v4 direction's ``derivedInputs``, the fingerprint of the exact
inputs its derived fields were computed from.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import math
from collections.abc import Callable
from typing import Any

from app.core import (
    rc3_ledger,
    rc3_scene_graph,
    rc3_sound_plan,
    rc3_state_refs,
    story_abilities,
    story_checks,
    story_entities,
    story_identity,
    story_position,
    story_relations,
    story_state,
)

# The settings a derived field, or an input the job reads for one, depends on (spec §4.2). Nothing else is read.
FLAGS = (
    "rc3_story_timeline_enabled",
    "rc3_state_refs_enabled",
    "rc3_world_state_enabled",
    "rc3_world_checks_enabled",
    "rc3_identity_assets_enabled",
    "rc3_relationships_enabled",
    "rc3_abilities_enabled",
    "rc3_timeline_state_enabled",
    "rc3_sound_bed_enabled",
    "rc3_carry_forward_enabled",
    "rc3_entity_registry_mode",
    "rc3_continuity_fixes_enabled",
)
STAGED_FIELDS = ("sceneTimelines", "shotStates", "worldChecks", "identityStates", "relationshipChecks", "abilityUses",
                 "abilityChecks", "timelineChecks", "soundPlan")
LEDGER_FIELDS = ("ledgerConflicts", "ledgerConflictsShadow")
DERIVED_FIELDS = (*STAGED_FIELDS, *LEDGER_FIELDS)

LeftOut = Callable[[str, Exception], None]

# P4-D-4b (AS-14): an input's read status. ``ok``: read; ``off``: its gates are off; ``failed``: the read failed (the job
# used its fail-open value) or could not be fingerprinted. Only ``ok`` carries a digest.
OK, FAILED, OFF = "ok", "failed", "off"
# P4-D-4b (R1): every input a stored derived field depends on (spec §4.2), as the job resolved it.
INPUTS = ("worldState", "sceneWorld", "abilities", "relations", "ledgerFacts", "ledgerFactsShadow", "assets", "script",
          "timelineOverrides", "timelineAnchors")
FINGERPRINT_VERSION = 1


def flags_from(settings: Any) -> dict[str, Any]:
    """The 12 settings, read once from ``settings`` (the only place a settings object is read)."""
    return {name: getattr(settings, name) for name in FLAGS}


def _locations(script: dict[str, Any] | None) -> dict[Any, Any]:
    return {s.get("scene_id"): s.get("location_ref") for s in (script or {}).get("scenes") or []}


def _skip(run: dict[str, Any], graphs: dict[str, Any] | None, flags: dict[str, Any]) -> frozenset[str]:
    """W1: the scenes off the main timeline (the PD's overrides included); none without the story timeline."""
    if not flags["rc3_story_timeline_enabled"]:
        return frozenset()
    return story_position.non_main(
        story_position.scene_timelines(run.get("script"), graphs, run.get("sceneTimelineOverrides")))


def staged_fields(*, run: dict[str, Any], direction: dict[str, Any], graphs: dict[str, Any] | None,
                  assets: list[dict[str, Any]], world_state: list[dict[str, Any]] | None,
                  timelines: dict[str, dict[str, Any]] | None, scene_world: dict[str, list[dict[str, Any]]] | None,
                  abilities: dict[str, Any] | None, relations: dict[str, Any] | None, flags: dict[str, Any],
                  left_out: LeftOut | None = None) -> tuple[dict[str, Any], list[str]]:
    """``(fields, unavailable)``: the derived fields ``_stage`` stores beside the scene graphs, in its order.

    ``run`` gives the script and the PD's timeline overrides and anchors. ``timelines``, ``abilities`` and ``relations``
    are None when their gates are off (as the job's readers give them), and then their fields are not computed."""
    out: dict[str, Any] = {}
    unavailable: list[str] = []
    script = run.get("script")

    def leave_out(field: str, exc: Exception) -> None:
        unavailable.append(field)
        if left_out is not None:
            left_out(field, exc)

    if flags["rc3_story_timeline_enabled"]:
        # W1: each scene's timeline from the script and the transitions; the PD's overrides stay on the run, so the
        # panel can show both.
        out["sceneTimelines"] = story_position.scene_timelines(script, graphs)
    if flags["rc3_state_refs_enabled"] and flags["rc3_world_state_enabled"]:
        # W4: each shot's visible lasting state, for the frames' and clips' references.
        skip = _skip(run, graphs, flags)
        locations = _locations(script)
        try:
            out["shotStates"] = rc3_state_refs.shot_states(
                direction, graphs, world_state, locations, assets, skip, scene_world,
                # W8: an identity state is written by its label and look.
                labels=story_identity.labels(relations["identities"]) if relations is not None else None,
                # Audit P1.3 (VIS-12): a sourced outfit change gets a state sheet too.
                outfits=flags["rc3_identity_assets_enabled"],
            )
        except rc3_scene_graph.StampedGraphError as exc:
            leave_out("shotStates", exc)
    if flags["rc3_world_checks_enabled"] and flags["rc3_world_state_enabled"]:
        # W5: continuity checks on every scene, from the same lasting facts (warn-only).
        skip = _skip(run, graphs, flags)
        locations = _locations(script)
        try:
            out["worldChecks"] = story_checks.world_checks(
                direction, graphs, script, world_state, locations, assets, skip, scene_world)
        except rc3_scene_graph.StampedGraphError as exc:
            leave_out("worldChecks", exc)
    if relations is not None:
        # W8: each shot's active identity states (for the voice), and wrong kinship addresses.
        every = [a.get("asset_id") for a in assets]
        try:
            facts = rc3_state_refs.asset_facts(
                {"shots": [{**s, "asset_ids": every} for s in direction.get("shots") or []]}, graphs, world_state,
                _locations(script), assets, frozenset(), scene_world,
            )
            out["identityStates"] = story_identity.by_shot(facts, relations["identities"])
        except rc3_scene_graph.StampedGraphError as exc:
            leave_out("identityStates", exc)
        # The addresses read no verified state: they stay apart from the identity states' failure.
        out["relationshipChecks"] = story_relations.address_checks(
            direction, graphs, script, relations["relationships"], relations["keys"])
    if abilities is not None:
        # W7: which shots use which ability, and uses the profiles or the ledger do not allow.
        ability_skip = _skip(run, graphs, flags)
        try:
            out["abilityUses"] = story_abilities.uses(direction, graphs, abilities["profiles"], ability_skip)
        except rc3_scene_graph.StampedGraphError as exc:
            leave_out("abilityUses", exc)
        try:
            out["abilityChecks"] = story_abilities.checks(
                direction, graphs, abilities["owners"], world_state, ability_skip)
        except rc3_scene_graph.StampedGraphError as exc:
            leave_out("abilityChecks", exc)
    if timelines is not None:
        # W6: flashbacks with no anchor, and present-day variants in a flashback.
        out["timelineChecks"] = story_position.timeline_checks(
            script,
            story_position.scene_timelines(script, graphs, run.get("sceneTimelineOverrides"),
                                           run.get("sceneTimelineAnchors")),
            assets,
        )
    if flags["rc3_sound_bed_enabled"]:
        # Batch 7: the sound plan the final cut will lay, shown to the PD with the staging.
        try:
            out["soundPlan"] = rc3_sound_plan.plan_from_graphs(direction, graphs)
        except rc3_scene_graph.StampedGraphError as exc:
            leave_out("soundPlan", exc)
    return out, unavailable


def ledger_args(run: dict[str, Any], graphs: dict[str, Any] | None,
                flags: dict[str, Any]) -> tuple[frozenset[str], dict[str, Any]]:
    """``(skip, extra)`` for the main ledger check: W1's skipped scenes, W2's ``by_entity`` with the registry on, and
    W3's scene locations with the world state."""
    script = run["script"]
    skip = (story_position.non_main(story_position.scene_timelines(script, graphs, run.get("sceneTimelineOverrides")))
            if flags["rc3_story_timeline_enabled"] else frozenset())
    extra: dict[str, Any] = {"by_entity": True} if flags["rc3_entity_registry_mode"] == "on" else {}
    if flags["rc3_world_state_enabled"]:
        # W3: where each scene is, for the place checks.
        extra["locations"] = _locations(script)
    return skip, extra


def ledger_needs_index(entries: list[dict[str, Any]], flags: dict[str, Any]) -> bool:
    """Whether ``ledger_facts`` reads the identity index for ``entries`` (only when there is a fact to annotate)."""
    if flags["rc3_world_state_enabled"]:
        return bool(entries)
    return bool(_v1_facts(entries, flags))


def _v1_facts(entries: list[dict[str, Any]], flags: dict[str, Any]) -> list[dict[str, Any]]:
    # Without W3 only batch 14's attributes are checked, as before.
    return [f for f in rc3_ledger.approved_facts(entries, lasting_only=flags["rc3_continuity_fixes_enabled"])
            if f.get("attribute") in rc3_ledger.V1_ATTRIBUTES]


def ledger_facts(entries: list[dict[str, Any]], index: dict[str, Any] | None, project_id: str,
                 flags: dict[str, Any], *, by_entity: bool) -> list[dict[str, Any]]:
    """Batch 16: the approved series facts a staging is checked against. W3: the resolved state (ended and superseded
    facts are not checked). W2 (``by_entity``): each fact against this episode's IDs of the same identity."""
    if flags["rc3_world_state_enabled"]:
        rank = story_state.ranks_from_nearest([e.get("projectId") for e in entries])
        if by_entity and entries:
            entries = story_entities.annotate_facts(entries, index, project_id)
        return story_state.active_facts(story_state.resolve(entries, rank, project_id))
    facts = _v1_facts(entries, flags)
    if by_entity and facts:
        facts = story_entities.annotate_facts(facts, index, project_id)
    return facts


def ledger_conflicts(facts: list[dict[str, Any]], direction: dict[str, Any], graphs: dict[str, Any] | None,
                     skip: frozenset[str] = frozenset(), locations: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """The approved series facts this staging disagrees with (``[]`` with none)."""
    return rc3_ledger.contradictions(facts, direction, graphs, skip, locations) if facts else []


def anchored(timelines: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """W6: each anchored scene's ``asOf``."""
    return {scene: info["asOf"] for scene, info in timelines.items() if info.get("asOf")}


def scene_world(timelines: dict[str, dict[str, Any]],
                resolved: dict[str, list[dict[str, Any]]] | None) -> dict[str, list[dict[str, Any]]]:
    """W6: a flashback's or an alternate scene's own world state: as of its anchor when resolved, else none."""
    out: dict[str, list[dict[str, Any]]] = {
        scene: [] for scene, info in timelines.items() if info["timeline"] in ("flashback", "alternate")
    }
    out.update(resolved or {})
    return out


def _canonical(value: Any) -> Any:
    """``value`` in its canonical JSON form: tuples as lists, sets as sorted lists, datetimes and dates as ISO 8601.
    Raises ``TypeError`` for a type with no canonical form (or a non-string key) and ``ValueError`` for NaN or an
    infinity, so such a value is never fingerprinted."""
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            raise ValueError("NaN or an infinity has no canonical form")
        return value
    if isinstance(value, (datetime.datetime, datetime.date)):
        return value.isoformat()
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError(f"a non-string key has no canonical form: {key!r}")
            out[key] = _canonical(item)
        return out
    if isinstance(value, (list, tuple)):
        return [_canonical(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return sorted((_canonical(item) for item in value), key=_dumps)
    raise TypeError(f"{type(value).__name__} has no canonical form")


def _dumps(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def digest(value: Any) -> str:
    """P4-D-4b (AS-14): the SHA-256 of ``value``'s canonical JSON (sorted keys, ``(",", ":")`` separators, UTF-8)."""
    return hashlib.sha256(_dumps(_canonical(value)).encode("utf-8")).hexdigest()


def derived_inputs(values: dict[str, Any], statuses: dict[str, str], flags: dict[str, Any],
                   fields: dict[str, Any]) -> dict[str, Any]:
    """P4-D-4b (AS-14): ``derivedInputs``, the fingerprint of what a v4 direction's derived fields were computed from.

    ``fields``: the derived fields written, in the job's order. ``settings``: the 12 flags. ``inputs``: for each of
    ``INPUTS``, its status and, for ``ok``, the digest of the exact value the job used. A value with no canonical form
    is recorded ``failed``: a direction whose input cannot be fingerprinted never accepts a staged value."""
    inputs: dict[str, dict[str, Any]] = {}
    for name in INPUTS:
        status, sha = statuses[name], None
        if status == OK:
            try:
                sha = digest(values[name])
            except (TypeError, ValueError):
                status = FAILED
        inputs[name] = {"status": status, "sha256": sha}
    return {"version": FINGERPRINT_VERSION, "fields": [f for f in DERIVED_FIELDS if f in fields],
            "settings": {name: flags[name] for name in FLAGS}, "inputs": inputs}


def derive(*, run: dict[str, Any], direction: dict[str, Any], graphs: dict[str, Any] | None,
           assets: list[dict[str, Any]], inputs: dict[str, Any], flags: dict[str, Any],
           left_out: LeftOut | None = None) -> tuple[dict[str, Any], list[str]]:
    """``(fields, unavailable)``: every derived field, in the job's order, from one set of inputs.

    ``inputs``: ``worldState``, ``timelines``, ``sceneWorld``, ``abilities``, ``relations`` (as ``staged_fields`` takes
    them), ``ledgerFacts`` and ``ledgerFactsShadow`` (``ledger_facts``, main and by entity). Strict: an error other than
    an unreadable verified state propagates (the job's own ledger read stays fail-open around this)."""
    fields, unavailable = staged_fields(
        run=run, direction=direction, graphs=graphs, assets=assets, world_state=inputs.get("worldState"),
        timelines=inputs.get("timelines"), scene_world=inputs.get("sceneWorld"), abilities=inputs.get("abilities"),
        relations=inputs.get("relations"), flags=flags, left_out=left_out)
    if flags["rc3_carry_forward_enabled"]:
        skip, extra = ledger_args(run, graphs, flags)
        checks = [("ledgerConflicts", inputs.get("ledgerFacts") or [], extra.get("locations"))]
        if flags["rc3_entity_registry_mode"] == "shadow":
            # W2: measured beside the ID-based check, never shown as the result.
            checks.append(("ledgerConflictsShadow", inputs.get("ledgerFactsShadow") or [], None))
        for field, facts, locations in checks:
            try:
                fields[field] = ledger_conflicts(facts, direction, graphs, skip, locations)
            except rc3_scene_graph.StampedGraphError as exc:
                unavailable.append(field)
                if left_out is not None:
                    left_out(field, exc)
    return fields, unavailable

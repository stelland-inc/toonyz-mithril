"""RC4 SA-P4 P4-D-4a: the inputs of a direction's derived fields, read with an explicit status.

Each reader returns a ``Read``: the value and whether it was read (``ok``), its gates are off (``off``), or the read
failed (``failed``, with the exception). A reader never falls back on its own: the direction job's wrappers
(``rc3_direction_generation._ability_inputs`` and the like, ``rc3_script_generation._world_state`` and
``_world_states_as_of``) turn ``failed`` into the same fail-open value and warning they always gave, while a strict
caller (P4-D-4b's fingerprints, P4-D-4d's answer path) sees the failure.

The services arrive as factories (``runs``, ``converter``) that are called inside the read, so a failure to reach a
service is a failed read, and the callers keep their own patchable service lookups. The settings arrive as
``rc3_derived.flags_from``'s 12 flags; this module reads no settings itself.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from app.core import (
    rc3_derived,
    rc3_scene_graph,
    story_abilities,
    story_entities,
    story_position,
    story_relations,
    story_state,
)

OK, FAILED, OFF = "ok", "failed", "off"

Factory = Callable[[], Any]


@dataclass(frozen=True)
class Read:
    """One input: its value (None when off or failed), ``status`` and, for ``failed``, the exception."""

    value: Any
    status: str
    error: BaseException | None = None


async def world_state(runs: Factory, project_id: str, flags: dict[str, Any]) -> Read:
    """W3: what is true at the start of this episode, resolved from the approved facts of the earlier episodes (by
    identity with W2 on)."""
    if not flags["rc3_world_state_enabled"]:
        return Read(None, OFF)
    try:
        service = runs()
        entries = await service.list_earlier_ledger(project_id)
        rank = story_state.ranks_from_nearest([e.get("projectId") for e in entries])
        if flags["rc3_entity_registry_mode"] == "on" and entries:
            entries = story_entities.annotate_facts(entries, await service.entity_index(project_id), project_id)
        return Read(story_state.resolve(entries, rank, project_id), OK)
    except Exception as exc:  # noqa: BLE001 - reported, never swallowed: the caller decides
        return Read(None, FAILED, exc)


async def world_states_as_of(runs: Factory, project_id: str, anchors: dict[str, Any], flags: dict[str, Any]) -> Read:
    """W6: ``{sceneId: world state as of the scene's anchor}`` for anchored flashbacks (``{}`` with none). Ranks come
    from the W1 episode order when there is one."""
    if not anchors:
        return Read({}, OK)
    try:
        service = runs()
        entries = await service.list_earlier_ledger(project_id)
        rank: dict[str, int] = {}
        if flags["rc3_story_timeline_enabled"]:
            view = await service.episode_order(project_id)
            rank = dict((view or {}).get("order") or {})
        rank = rank or story_state.ranks_from_nearest([e.get("projectId") for e in entries])
        if flags["rc3_entity_registry_mode"] == "on" and entries:
            entries = story_entities.annotate_facts(entries, await service.entity_index(project_id), project_id)
        return Read({scene: story_state.resolve_as_of(entries, rank, anchor, project_id)
                     for scene, anchor in anchors.items()}, OK)
    except Exception as exc:  # noqa: BLE001 - reported, never swallowed: the caller decides
        return Read(None, FAILED, exc)


def timelines_on(flags: dict[str, Any]) -> bool:
    """W6 needs W1: a scene's own timeline state only with both."""
    return bool(flags["rc3_timeline_state_enabled"] and flags["rc3_story_timeline_enabled"])


async def scene_world(runs: Factory, project_id: str, run: dict[str, Any], world: list[dict[str, Any]] | None,
                      flags: dict[str, Any]) -> tuple[dict[str, dict[str, Any]] | None, Read]:
    """W6: ``(timelines, the flashback and alternate scenes' own world states)``. ``off`` without the gates; ``ok`` with
    None without a world state; ``failed`` when the anchored states could not be resolved (the job then gives those
    scenes none)."""
    if not timelines_on(flags):
        return None, Read(None, OFF)
    timelines = story_position.scene_timelines(run.get("script"), None, run.get("sceneTimelineOverrides"),
                                               run.get("sceneTimelineAnchors") or {})
    if world is None:
        return timelines, Read(None, OK)
    resolved = await world_states_as_of(runs, project_id, rc3_derived.anchored(timelines), flags)
    if resolved.status == FAILED:
        return timelines, Read(None, FAILED, resolved.error)
    return timelines, Read(rc3_derived.scene_world(timelines, resolved.value), OK)


async def abilities(runs: Factory, converter: Factory, project_id: str, flags: dict[str, Any]) -> Read:
    """W7: ``{profiles, owners}``: the series' profiles, and which of this episode's characters own which approved
    ones."""
    if not (flags["rc3_abilities_enabled"] and flags["rc3_world_state_enabled"]):
        return Read(None, OFF)
    try:
        profiles = await runs().list_abilities(project_id)
        glossary = ((await converter().get_data(project_id)) or {}).get("glossary")
        return Read({"profiles": profiles, "owners": story_abilities.owners(glossary, profiles)}, OK)
    except Exception as exc:  # noqa: BLE001 - reported, never swallowed: the caller decides
        return Read(None, FAILED, exc)


async def relations(runs: Factory, converter: Factory, project_id: str, flags: dict[str, Any]) -> Read:
    """W8: the series' relationships and identity states, the episode's characters by name key, and which characters
    own which identity states."""
    if not (flags["rc3_relationships_enabled"] and flags["rc3_world_state_enabled"]):
        return Read(None, OFF)
    try:
        service = runs()
        relationships = await service.list_profiles(project_id, "relationships", "relationshipId")
        identities = await service.list_profiles(project_id, "identityStates", "stateId")
        glossary = ((await converter().get_data(project_id)) or {}).get("glossary")
        return Read({"relationships": relationships, "identities": identities,
                     "keys": story_relations.ids_by_key(glossary),
                     "owners": story_abilities.owners(glossary, identities)}, OK)
    except Exception as exc:  # noqa: BLE001 - reported, never swallowed: the caller decides
        return Read(None, FAILED, exc)


async def ledger_facts(runs: Factory, project_id: str, flags: dict[str, Any], *, by_entity: bool) -> Read:
    """Batch 16 / W0 / W2 / W3: the approved series facts a staging is checked against (``rc3_derived.ledger_facts``):
    the earlier episodes' with the continuity fixes, else the series'; the identity index only when a fact needs it."""
    try:
        service = runs()
        fixes = flags["rc3_continuity_fixes_enabled"]
        entries = await (service.list_earlier_ledger if fixes else service.list_series_ledger)(project_id)
        index = None
        if by_entity and rc3_derived.ledger_needs_index(entries, flags):
            index = await service.entity_index(project_id)
        return Read(rc3_derived.ledger_facts(entries, index, project_id, flags, by_entity=by_entity), OK)
    except rc3_scene_graph.StampedGraphError:
        raise  # never a read failure (P4-C-6)
    except Exception as exc:  # noqa: BLE001 - reported, never swallowed: the caller decides
        return Read(None, FAILED, exc)

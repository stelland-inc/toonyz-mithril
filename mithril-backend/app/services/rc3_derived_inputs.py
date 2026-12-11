"""RC4 SA-P4 P4-D-4a: the inputs of a direction's derived fields, read with an explicit status.

Each reader returns a ``Read``: the value and whether it was read (``ok``), its gates are off (``off``), or the read
failed (``failed``, with the exception). A reader never falls back on its own: the direction job's wrappers
(``rc3_direction_generation._ability_inputs`` and the like, ``rc3_script_generation._world_state`` and
``_world_states_as_of``) turn ``failed`` into the same fail-open value and warning they always gave, while a strict
caller (P4-D-4b's fingerprints, P4-D-4d's answer path) sees the failure.

The services arrive as factories (``runs``, ``converter``) that are called inside the read, so a failure to reach a
service is a failed read, and the callers keep their own patchable service lookups. The settings arrive as
``rc3_derived.flags_from``'s 12 flags; this module reads no settings itself.

P4-D-4b (AS-14): inside ``recording()`` every read is also kept, by name, so the direction job can fingerprint its
inputs (``job_inputs``) through the same wrappers and patch points it always used.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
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
from app.core.series_link import SeriesLinkChanged

OK, FAILED, OFF = rc3_derived.OK, rc3_derived.FAILED, rc3_derived.OFF

Factory = Callable[[], Any]


@dataclass(frozen=True)
class Read:
    """One input: its value (None when off or failed), ``status`` and, for ``failed``, the exception."""

    value: Any
    status: str
    error: BaseException | None = None


# P4-D-4b: the reads of the current direction job, by name, while ``recording()`` is open (None otherwise). A context
# variable: each job runs in its own task, so one job never sees another's reads.
_RECORDING: ContextVar[dict[str, Read] | None] = ContextVar("rc3_derived_inputs_recording", default=None)


@contextmanager
def recording() -> Iterator[dict[str, Read]]:
    """Keep every read made inside the block: ``worldState``, ``worldStatesAsOf``, ``abilities``, ``relations`` and
    ``ledgerFacts:<by_entity>`` (the last read of a name is kept)."""
    reads: dict[str, Read] = {}
    token = _RECORDING.set(reads)
    try:
        yield reads
    finally:
        _RECORDING.reset(token)


def recorded() -> dict[str, Read]:
    """The reads kept so far by the open ``recording()`` (``{}`` with none open)."""
    return dict(_RECORDING.get() or {})


def _seen(name: str, read: Read) -> Read:
    reads = _RECORDING.get()
    if reads is not None:
        reads[name] = read
    return read


async def world_state(runs: Factory, project_id: str, flags: dict[str, Any]) -> Read:
    """W3: what is true at the start of this episode, resolved from the approved facts of the earlier episodes (by
    identity with W2 on)."""
    if not flags["rc3_world_state_enabled"]:
        return _seen("worldState", Read(None, OFF))
    try:
        service = runs()
        entries = await service.list_earlier_ledger(project_id)
        rank = story_state.ranks_from_nearest([e.get("projectId") for e in entries])
        if flags["rc3_entity_registry_mode"] == "on" and entries:
            entries = story_entities.annotate_facts(entries, await service.entity_index(project_id), project_id)
        return _seen("worldState", Read(story_state.resolve(entries, rank, project_id), OK))
    except SeriesLinkChanged:
        raise  # Phase 0 P0-4i (SR-30): a refusal of the request, never a failed read
    except Exception as exc:  # noqa: BLE001 - reported, never swallowed: the caller decides
        return _seen("worldState", Read(None, FAILED, exc))


async def world_states_as_of(runs: Factory, project_id: str, anchors: dict[str, Any], flags: dict[str, Any]) -> Read:
    """W6: ``{sceneId: world state as of the scene's anchor}`` for anchored flashbacks (``{}`` with none). Ranks come
    from the W1 episode order when there is one."""
    if not anchors:
        return _seen("worldStatesAsOf", Read({}, OK))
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
        value = {scene: story_state.resolve_as_of(entries, rank, anchor, project_id) for scene, anchor in anchors.items()}
        return _seen("worldStatesAsOf", Read(value, OK))
    except SeriesLinkChanged:
        raise  # Phase 0 P0-4i (SR-30): a refusal of the request, never a failed read
    except Exception as exc:  # noqa: BLE001 - reported, never swallowed: the caller decides
        return _seen("worldStatesAsOf", Read(None, FAILED, exc))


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
        return _seen("abilities", Read(None, OFF))
    try:
        profiles = await runs().list_abilities(project_id)
        glossary = ((await converter().get_data(project_id)) or {}).get("glossary")
        value = {"profiles": profiles, "owners": story_abilities.owners(glossary, profiles)}
        return _seen("abilities", Read(value, OK))
    except SeriesLinkChanged:
        raise  # Phase 0 P0-4i (SR-30): a refusal of the request, never a failed read
    except Exception as exc:  # noqa: BLE001 - reported, never swallowed: the caller decides
        return _seen("abilities", Read(None, FAILED, exc))


async def relations(runs: Factory, converter: Factory, project_id: str, flags: dict[str, Any]) -> Read:
    """W8: the series' relationships and identity states, the episode's characters by name key, and which characters
    own which identity states."""
    if not (flags["rc3_relationships_enabled"] and flags["rc3_world_state_enabled"]):
        return _seen("relations", Read(None, OFF))
    try:
        service = runs()
        relationships = await service.list_profiles(project_id, "relationships", "relationshipId")
        identities = await service.list_profiles(project_id, "identityStates", "stateId")
        glossary = ((await converter().get_data(project_id)) or {}).get("glossary")
        value = {"relationships": relationships, "identities": identities,
                 "keys": story_relations.ids_by_key(glossary), "owners": story_abilities.owners(glossary, identities)}
        return _seen("relations", Read(value, OK))
    except SeriesLinkChanged:
        raise  # Phase 0 P0-4i (SR-30): a refusal of the request, never a failed read
    except Exception as exc:  # noqa: BLE001 - reported, never swallowed: the caller decides
        return _seen("relations", Read(None, FAILED, exc))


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
        facts = rc3_derived.ledger_facts(entries, index, project_id, flags, by_entity=by_entity)
        return _seen(f"ledgerFacts:{by_entity}", Read(facts, OK))
    except rc3_scene_graph.StampedGraphError:
        raise  # never a read failure (P4-C-6)
    except SeriesLinkChanged:
        raise  # Phase 0 P0-4i (SR-30): a refusal of the request, never a failed read
    except Exception as exc:  # noqa: BLE001 - reported, never swallowed: the caller decides
        return _seen(f"ledgerFacts:{by_entity}", Read(None, FAILED, exc))


def job_inputs(reads: dict[str, Read], *, world: Any, scene_world: Any, abilities: Any, relations: Any,
               run: dict[str, Any], assets: Any, flags: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    """P4-D-4b (AS-14): ``(values, statuses)`` of every ``rc3_derived.INPUTS``, as the direction job used them.

    ``world``, ``scene_world``, ``abilities`` and ``relations`` are the values the job passed on; the ledger facts are
    the recorded reads (the job never holds them: ``_ledger_conflicts`` reads and checks them). An input is ``off``
    with its gates off and ``failed`` when its read failed; a gated read the job made but that was never observed (only
    a stand-in for a job wrapper does that) is ``failed`` too, since nothing shows what was read. The script, the PD's
    timeline overrides and anchors and the direction's assets are always ``ok``."""
    mode = flags["rc3_entity_registry_mode"]
    values: dict[str, Any] = {}
    statuses: dict[str, str] = {}

    def put(name: str, on: bool, value: Any, read: Read | None, unobserved_failed: bool) -> None:
        if not on:
            status = OFF
        elif read is not None and read.status != OK:
            status = FAILED
        elif read is None and unobserved_failed:
            status = FAILED
        else:
            status = OK
        statuses[name], values[name] = status, value if status == OK else None

    world_on = bool(flags["rc3_world_state_enabled"])
    put("worldState", world_on, world, reads.get("worldState"), world is None)
    # The flashback states are read only when there is a world state (``_timeline_state``): without one they are none.
    put("sceneWorld", timelines_on(flags), scene_world, reads.get("worldStatesAsOf"), False)
    put("abilities", world_on and bool(flags["rc3_abilities_enabled"]), abilities, reads.get("abilities"),
        abilities is None)
    put("relations", world_on and bool(flags["rc3_relationships_enabled"]), relations, reads.get("relations"),
        relations is None)
    carry = bool(flags["rc3_carry_forward_enabled"])
    main = reads.get(f"ledgerFacts:{mode == 'on'}")
    put("ledgerFacts", carry, main.value if main else None, main, True)
    shadow = reads.get("ledgerFacts:True")
    put("ledgerFactsShadow", carry and mode == "shadow", shadow.value if shadow else None, shadow, True)
    for name, value in (("assets", assets), ("script", run.get("script")),
                        ("timelineOverrides", run.get("sceneTimelineOverrides")),
                        ("timelineAnchors", run.get("sceneTimelineAnchors"))):
        put(name, True, value, None, False)
    return values, statuses


# --- the owner's answer (P4-D-4d) ---------------------------------------------------------------------------------------

# The inputs that come from the answer's own transaction (the run's script and timeline overrides and anchors, the
# direction's assets), never from the reads made before it.
TRANSACTIONAL_INPUTS = ("assets", "script", "timelineOverrides", "timelineAnchors")


@dataclass(frozen=True)
class AnswerInputs:
    """P4-D-4d (AS-15): what an answer reads before its transaction. ``derive_inputs``: what ``rc3_derived.derive``
    takes (``worldState``, ``timelines``, ``sceneWorld``, ``abilities``, ``relations``, ``ledgerFacts``,
    ``ledgerFactsShadow``). ``values`` and ``statuses``: the fingerprint's value and status of every other input."""

    derive_inputs: dict[str, Any]
    values: dict[str, Any]
    statuses: dict[str, str]


async def read_for_answer(runs: Factory, converter: Factory, project_id: str, run_id: str,
                          flags: dict[str, Any]) -> AnswerInputs:
    """P4-D-4d (AS-15, R2): every input of a direction's derived fields, read once before an answer's transaction with
    the strict readers and the direction job's own status rules (``job_inputs``): the same reads the job made, in its
    order. Never raises for a failed read: a failure is a ``failed`` status, so only an answer that changes the state
    (and needs the inputs) is refused (409 ``inputs_unavailable``); a D-3 answer never looks at them. The run is read
    here only for the flashback states' anchors; the transaction reads it again (``derivation_for``)."""
    try:
        run = (await runs().get_run(project_id, run_id)) or {}
        run_failed = False
    except Exception:  # noqa: BLE001 - a failed read is a status, never swallowed
        run, run_failed = {}, True
    mode = flags["rc3_entity_registry_mode"]
    with recording() as reads:
        world = (await world_state(runs, project_id, flags)).value
        timelines, flashbacks = await scene_world(runs, project_id, run, world, flags)
        ability_read = (await abilities(runs, converter, project_id, flags)).value
        relation_read = (await relations(runs, converter, project_id, flags)).value
        if flags["rc3_carry_forward_enabled"]:
            await ledger_facts(runs, project_id, flags, by_entity=mode == "on")
            if mode == "shadow":
                await ledger_facts(runs, project_id, flags, by_entity=True)
        kept = dict(reads)
    values, statuses = job_inputs(kept, world=world, scene_world=flashbacks.value, abilities=ability_read,
                                  relations=relation_read, run=run, assets=None, flags=flags)
    if run_failed and statuses["sceneWorld"] != OFF:
        # Without the run, the flashback states could not be read as of their anchors.
        statuses["sceneWorld"], values["sceneWorld"] = FAILED, None
    for name in TRANSACTIONAL_INPUTS:
        values.pop(name, None)
        statuses.pop(name, None)
    derive_inputs = {"worldState": world, "timelines": timelines, "sceneWorld": flashbacks.value,
                     "abilities": ability_read, "relations": relation_read, "ledgerFacts": values["ledgerFacts"],
                     "ledgerFactsShadow": values["ledgerFactsShadow"]}
    return AnswerInputs(derive_inputs, values, statuses)


def derivation_for(fresh: AnswerInputs, *, run: dict[str, Any], doc: dict[str, Any], flags: dict[str, Any]
                   ) -> tuple[dict[str, Any], Callable[[dict[str, Any]], tuple[dict[str, Any], list[str]]]]:
    """P4-D-4d (AS-15), inside the answer's transaction: ``(fingerprint, recompute)``, the two parts of
    ``rc3_state_review.Derivation``. The fingerprint of ``fresh`` with the script, the PD's timeline overrides and
    anchors of ``run`` and the assets of ``doc`` as the transaction read them; the derivation over the same inputs, the
    transaction's run, direction and assets. Pure. (The caller builds the ``Derivation``: this module never imports
    the review module, so the engine stays outside the readers' imports, P4-D-4a A5.)"""
    assets = doc.get("assets") or []
    values = {**fresh.values, "assets": assets, "script": run.get("script"),
              "timelineOverrides": run.get("sceneTimelineOverrides"), "timelineAnchors": run.get("sceneTimelineAnchors")}
    statuses = {**fresh.statuses, **dict.fromkeys(TRANSACTIONAL_INPUTS, OK)}
    fingerprint = rc3_derived.derived_inputs(values, statuses, flags, doc)
    direction = doc.get("direction") or {}

    def recompute(records: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
        return rc3_derived.derive(run=run, direction=direction, graphs=records, assets=assets,
                                  inputs=fresh.derive_inputs, flags=flags)

    return fingerprint, recompute

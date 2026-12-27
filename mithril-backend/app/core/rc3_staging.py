"""The staging pass over a direction's scenes (batch 3, intent rc3-shots-have-no-scene-state; spec S1).

One call per scene, in script order. The reply is checked by the scene graph engine; if it has
error-level violations, the pass is asked once to repair them. The scene's end state becomes the
next scene's ``previous_state``, so outfits, props and positions carry across scenes. A failed call
records its error for that scene and never fails the direction.

W0 (intent rc3-continuity-leaks-between-episodes): the first scene can start from the previous
episode (``opening_state``), and each scene can carry the script's ``time_context``.

The provider call is injected (``call_pass``), so this module has no I/O of its own.

RC4 SA-P4 P4-C-7a: the opt-in v4 path (``stage_scenes(..., v4=V4Staging(...))``) evaluates each reply with the v2
engine, repairs once only for findings a reply could fix, verifies the repair, stamps the scene and chains on the
verified effective exit. Off by default; nothing in the direction job asks for it before P4-C-7b.

RC4 SA-P4 P4-C-7c-2: on that path, the episode's first main-timeline scene with shots can open on the previous
episode's verified exit (``V4Staging.opening``: the verified episode opening record), in its episode mode (QFC-16).
"""

from __future__ import annotations

import copy
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from app.core import (
    rc3_first_picture,
    rc3_place_names,
    rc3_place_plan,
    rc3_presence,
    rc3_watchers,
    story_state,
)
from app.core import rc3_scene_graph as sg

CallPass = Callable[[dict[str, Any], str, int], Awaitable[dict[str, Any]]]

# RC4 SA-P4 P4-C-7a (owner decision Q17, option B): the integrity findings never sent to a repair. A room that could
# not be read and an engine failure are not staging's to fix; a side change (D10 S2) and a permanent condition without
# evidence (OD-1 condition 3) are only the owner's or the ledger's to settle, and a repair could only hide them.
# PHYSICAL_WITHOUT_EVIDENCE stays a trigger: a reply can fix it with a sourced event.
V4_NOT_REPAIRED = frozenset({"ROOM_UNAVAILABLE", "ENGINE_ERROR", "SIDE_CHANGE", "PERMANENT_WITHOUT_EVIDENCE",
                             rc3_first_picture.NO_FIELD})


@dataclass(frozen=True)
class V4Staging:
    """RC4 SA-P4 P4-C-7a: the inputs of the opt-in v4 staging path.

    ``rooms``: the Background Bible's rooms by place ID (``rooms_by_place`` entries, as the direction job reads them).
    ``unavailable``: places whose Bible room could not be read (P-05; reported from P4-C-7b): their scenes are
    ``ROOM_UNAVAILABLE``. ``facts``: approved ledger or canon facts by character ID for the engine (S5 C4/C5; what feeds
    them is decided in P4-C-7b). Both default to the safe empty state: every room readable, no facts (an unproven
    physical or permanent condition then goes to review).

    RC4 SA-P4 P4-E E3c (C-8, C-9): ``enforcement``: the stages of the direction's enforcement snapshot
    (``rc3_state_review.staging_enforcement``), ``{ruleId: "S1"}``. Each reply and each verified repair is evaluated
    through ``rc3_continuity_calibration.enforce``, so a demoted value is the next scene's verified input (PE-2).
    Empty by default: the engine then runs once per evaluation, exactly as before.

    RC4 SA-P4 P4-C-7c-2 (owner decisions QFC-16, U-7, P-4, Q1 to Q6): ``opening``: the verified episode opening record
    ``{exit, release, idMap}``, the inputs of ``rc3_state_v2.episode_opening_state``, never a previous end state. Only
    an opening that carries something (never ``all``), derived for the episode's first main-timeline scene with
    shots. None (the default): the episode starts released, exactly as before.

    RC4 SA-P4 N2-2a (Q7-g, D9): ``ledger_facts``: each scene's engine facts are ``story_state.engine_facts`` of that
    scene's own world state (``scene_world`` for an anchored flashback or an alternate, else ``world_state``: the W3
    state, earlier episodes only), less the facts a verified heal already ended in the scene's chain. Each evaluated
    scene's record then carries those facts as ``stateFacts``. Off by default: nothing changes, and ``facts`` keeps its
    meaning. It never combines with ``facts`` (one source of facts).

    PV12-F2: ``people``: ``{script_id: person key}``, the script IDs the episode link attaches to one approved Step 3 (same age)
    person record (``rc3_step3_people.same_person``, made by the direction job from the package it already built, with
    ``rc3_step3_planning_enabled``). Each evaluation (first reply and verified repair) gets it, so a physical or
    permanent part inherited under one of a person's IDs is evidence for the same part staged under another, and each
    evaluated scene's record carries it as ``statePeople`` for the review replay. None or empty (the default): no
    evaluation gets it and no record carries it; nothing changes.

    PV12-F2b: ``refine`` (set by the direction job only with ``rc3_step3_planning_enabled`` and Step 3 planning that
    sends something): a scene whose cast holds an inherited physical or permanent condition
    (``rc3_state_v2.inherited_conditions_v2`` of the verified state it inherits, with ``people``) is sent those
    conditions as ``inherited_conditions`` (last), both its evaluations get ``refinements=`` the paragraphs of this
    scene that ``mentions`` (``paragraph_mentions`` of the run's StoryPack) says mention each listed ID (a sourced
    re-description of such a condition is evidence), and its record carries ``stateRefinements: {"mentions": ...}``
    for the review replay. A scene with nothing to show, and every scene with ``refine`` False (the default), is
    exactly as before.

    PV12b-F1 / F2 / F3: ``boundary`` (set by the direction job exactly with ``refine``) and ``items`` (the run's StoryPack
    entity IDs, ``story_entities``): each scene with an inherited state (never an episode opening) inherits
    ``rc3_state_v2.boundary_state(previous, mark, people)``, where ``mark`` is ``{from, to, cast, items}``: the place
    the chain's verified state describes (the last evaluated scene's ``location_ref``; a failed call moves nothing,
    Q9), this scene's place, its cast (``_scene_cast``) and ``items``. When that changes the state, the changed state
    is the one its payload (``initial_state``, ``inherited_conditions``) and both its evaluations use, and its record
    carries ``stateBoundary`` (the mark and the report) for the review replay. Otherwise, and with ``boundary`` False
    (the default), the scene is exactly as before."""

    rooms: dict[str, dict[str, Any]] = field(default_factory=dict)
    unavailable: frozenset[str] = frozenset()
    facts: dict[str, list[dict[str, Any]]] | None = None
    enforcement: dict[str, str] = field(default_factory=dict)
    opening: dict[str, Any] | None = None
    ledger_facts: bool = False
    # Audit RC3-01 (rc3_span_tagging_enabled): ``{variant id: glossary name forms}``, so a verified repair may cite a
    # paragraph that names an entity instead of writing its ID. None: the ID alone counts, as before.
    entity_names: dict[str, Any] | None = None
    people: dict[str, str] | None = None
    refine: bool = False
    mentions: dict[str, list[str]] | None = None
    boundary: bool = False
    items: frozenset[str] = frozenset()


def story_entities(story_pack: Any) -> frozenset[str]:
    """PV12b-F3: every entity ID the run's StoryPack records (its ``entities[].entity_id``): the script's own
    characters and items. A held prop outside it is incidental (acting colour); empty: nothing is incidental."""
    return frozenset(e["entity_id"] for e in (story_pack or {}).get("entities") or []
                     if isinstance(e, dict) and isinstance(e.get("entity_id"), str))


def paragraph_mentions(story_pack: Any) -> dict[str, list[str]]:
    """PV12-F2b (CD-95 F2bR-2): ``{entity_id: [paragraph IDs]}``, the paragraphs the run's StoryPack records for each
    entity (its ``source_refs``), never a name match. An entry that is not an ID with a list of IDs is left out."""
    out: dict[str, list[str]] = {}
    for e in (story_pack or {}).get("entities") or []:
        if isinstance(e, dict) and isinstance(e.get("entity_id"), str) and isinstance(e.get("source_refs"), list):
            out[e["entity_id"]] = [r for r in e["source_refs"] if isinstance(r, str)]
    return out


def _unended(facts: dict[str, list[dict[str, Any]]], ended: frozenset[tuple[Any, Any]]) -> dict[str, list[dict[str, Any]]]:
    """RC4 SA-P4 N2-2a (D9): ``facts`` less the (characterId, factId) pairs a verified heal ended in this chain, order
    kept; a character left with none is dropped."""
    out: dict[str, list[dict[str, Any]]] = {}
    for cid, items in facts.items():
        kept = [item for item in items if (cid, item.get("id")) not in ended]
        if kept:
            out[cid] = kept
    return out


DOOR_MODEL_V2_STAMP = {"doorModel": "v2"}


def _door_stamped(reply: dict[str, Any]) -> dict[str, Any]:
    """RC4 E1 P1b (D5 (c)): a copy of a v1 staging reply carrying exactly the production door stamp. The reply schema
    allows no ``stamp`` of the model's own (``additionalProperties: false``); the engine writes it, never the model."""
    out = copy.deepcopy(reply)
    out["stamp"] = dict(DOOR_MODEL_V2_STAMP)
    return out


def _ended_by_walk(result: dict[str, Any]) -> frozenset[tuple[Any, Any]]:
    """RC4 SA-P4 N2-2a (D9): the (characterId, factId) pairs whose fact-established part the scene's effective entry
    (``reader.entry``) carried and its verified exit no longer does: a heal the walk applied ended them (D8: only a
    heal that names a physical condition ends it; a permanent one never ends here). Nothing for an unwalked scene."""

    def parts(state: Any) -> set[tuple[Any, Any]]:
        out: set[tuple[Any, Any]] = set()
        for cid, character in ((state or {}).get("characters") or {}).items():
            for part in (character or {}).get("conditions") or []:
                source = part.get("source") if isinstance(part, dict) else None
                if isinstance(source, dict) and source.get("fact") is not None:
                    out.add((cid, source["fact"]))
        return out

    return frozenset(parts((result.get("reader") or {}).get("entry")) - parts(result.get("effectiveExit")))

# E-04 (S3-206): the staging payload field of the scene's approved outfits (``rc3_step3_planning.STAGING_FIELD``).
STEP3_OUTFITS_FIELD = "approved_outfits"
# PV12-F2b: the payload field of the scene's people's inherited conditions, and the record mark of a scene sent it.
INHERITED_CONDITIONS_FIELD = "inherited_conditions"
REFINEMENTS_KEY = "stateRefinements"
# PV12b-F1 / F2 / F3: the record mark of a scene whose inherited state a crossed boundary changed.
BOUNDARY_KEY = "stateBoundary"

_SHOT_FIELDS = (
    "shot_id", "primary_beat_ids", "composition", "camera_movement", "focus",
    "entry_state", "exit_state", "acting", "asset_ids",
)


def _shots_by_scene(direction: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for shot in direction.get("shots") or []:
        out.setdefault(shot.get("scene_id"), []).append(shot)
    return out


def _entity(asset_id: str) -> str:
    return asset_id.split(":", 1)[1] if ":" in asset_id else asset_id


def _scene_cast(scene: dict[str, Any], shots: list[dict[str, Any]]) -> list[str]:
    """SC-2 (review SC2-R-M1): the scene's character ids, in order of first appearance: its beats' ``actor_refs``,
    then its shots' character assets. Only ``C_`` ids: an item or a place is never a face."""
    refs = [r for beat in scene.get("beats") or [] for r in beat.get("actor_refs") or []]
    refs += [_entity(a) for shot in shots for a in shot.get("asset_ids") or [] if isinstance(a, str)]
    cast: list[str] = []
    for ref in refs:
        if isinstance(ref, str) and ref.startswith("C_") and ref not in cast:
            cast.append(ref)
    return cast


def _wanted_faces(named: Any, cast: list[str]) -> list[str]:
    """SC-2 (review SC2-R-M1): the faces a take names, kept only when they are this scene's characters, each once, in
    the take's order, at most one per cast member. Model-written text never reaches the staging request as is."""
    out: list[str] = []
    for face in named if isinstance(named, list) else []:
        if isinstance(face, str) and face in cast and face not in out:
            out.append(face)
    return out[: len(cast)]


def _staged_shot(shot: dict[str, Any], faces: dict[str, list[str]] | None, cast: list[str]) -> dict[str, Any]:
    """One shot of the staging payload; with SC-2's ``faces``, its wanted faces of the scene's cast last, when any."""
    out = {k: shot.get(k) for k in _SHOT_FIELDS}
    wanted = _wanted_faces((faces or {}).get(shot.get("shot_id")), cast)
    if wanted:
        out["faces_seen"] = wanted
    return out


def speaking_two_shots(reply: Any) -> Any:
    """The staging reply with each ``CU`` in which two or more people speak, side by side at one depth, as an ``MCU``.

    A close-up's keyframe shows only the person it faces (``rc3_scene_graph.first_frame_cast``), so Direction's "close-up
    two-shot" of the proposal and her bewildered answer was drawn without her, and her line had no face (paid test
    2026-12-19). ``MCU`` is the size that keeps both. Every other shot, and anything unreadable, is as given; the reply
    is never changed in place."""
    scene = reply.get("scene") if isinstance(reply, dict) else None
    if not isinstance(scene, dict) or not isinstance(scene.get("shots"), list):
        return reply

    def both_speak(shot: Any) -> bool:
        if not isinstance(shot, dict) or (shot.get("camera") or {}).get("size") != "CU":
            return False
        said = {p.get("entity_id") for p in shot.get("performances") or [] if isinstance(p, dict) and p.get("line")}
        people = [i for i in shot.get("in_frame") or [] if isinstance(i, dict) and i.get("entity_id") in said]
        return (len({i["entity_id"] for i in people}) > 1 and len({i.get("depth") for i in people}) == 1
                and len({i.get("screen") for i in people}) > 1)

    return {**reply, "scene": {**scene, "shots": [
        {**shot, "camera": {**shot["camera"], "size": "MCU"}} if both_speak(shot) else shot for shot in scene["shots"]]}}


def staging_payload(
    scene: dict[str, Any],
    shots: list[dict[str, Any]],
    assets: list[dict[str, Any]],
    paragraphs: list[dict[str, str]],
    previous_state: dict[str, Any] | None,
    with_time: bool = False,
    world_state: list[dict[str, Any]] | None = None,
    timeline: dict[str, Any] | None = None,
    abilities: dict[str, Any] | None = None,
    extras: dict[str, Any] | None = None,
    constrained: dict[str, Any] | None = None,
    faces: dict[str, list[str]] | None = None,
    outfits: list[dict[str, Any]] | None = None,
    place: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The user JSON for one scene's staging call. ``with_time`` (W0) adds the script's
    ``time_context``, so ``look`` follows the script instead of a guess. ``constrained`` (RC4 D6) is
    ``{room_context, initial_state}``: it replaces ``previous_state``. ``faces`` (SC-2, E12; the blocking prompt
    rules): ``{shot_id: [character ids]}``, sent as ``faces_seen`` after the shot's own fields, on the shots that name
    some faces of the scene's own characters only (``_wanted_faces``: filtered, deduplicated, capped at the cast size);
    None or empty leaves every shot exactly as it was. ``outfits`` (E-04, S3-206; ``rc3_step3_planning_enabled``): the
    scene's approved outfits from the Step 3 package (``rc3_step3_planning.outfits_block``), sent last as
    ``approved_outfits``; None or empty adds nothing. ``place`` (``rc3_place_plan_enabled``): the scene's place plan, sent
    as ``place_plan`` unless the room's zones are fixed already, with the assets of the places its doors open onto; None
    adds nothing."""
    beats = scene.get("beats") or []
    used = {scene.get("location_ref")}
    place = rc3_place_names.sent({str(scene.get("location_ref")): place} if place else None, scene,
                                 (constrained or {}).get("room_context"))
    if place:
        used.update(rc3_place_plan.links_of(place["plan"]).get(scene.get("location_ref")) or [])
    for beat in beats:
        used.update(beat.get("actor_refs") or [])
    for shot in shots:
        used.update(_entity(a) for a in shot.get("asset_ids") or [])
    refs = {r for beat in beats for r in beat.get("source_refs") or []}
    staged_scene: dict[str, Any] = {
        "scene_id": scene.get("scene_id"),
        "location_ref": scene.get("location_ref"),
    }
    if with_time:
        staged_scene["time_context"] = scene.get("time_context")
    if timeline is not None:
        # W6: which timeline the scene is on, and what that means for the state it starts from.
        staged_scene["timeline"] = timeline
    staged_scene["beats"] = [
        {k: beat.get(k) for k in ("beat_id", "kind", "actor_refs", "text", "source_refs")}
        for beat in beats
    ]
    payload: dict[str, Any] = {
        "scene": staged_scene,
        "shots": [_staged_shot(shot, faces, _scene_cast(scene, shots) if faces else []) for shot in shots],
        "assets": [
            {k: a.get(k) for k in ("asset_id", "kind", "entity_ref", "description")}
            for a in assets
            if a.get("entity_ref") in used
        ],
        "source": [p for p in paragraphs if p.get("id") in refs],
        "previous_state": previous_state,
    }
    if world_state is not None:
        # W3: what earlier episodes established about this scene's characters, place and objects.
        payload["world_state"] = story_state.for_scene(world_state, used)
    if abilities:
        # W7: this scene's characters' abilities and how to use, lose or gain them.
        payload["abilities"] = abilities
    # W8: relationships and identity states, each with its own note.
    payload.update({k: v for k, v in (extras or {}).items() if v})
    if constrained is not None:
        # RC4 D6 (design §6.5.1): the room's zones and objects, and the inherited state with how firm it is.
        payload.pop("previous_state", None)
        payload["room_context"] = constrained.get("room_context")
        payload["initial_state"] = constrained.get("initial_state")
    if outfits:
        payload[STEP3_OUTFITS_FIELD] = copy.deepcopy(outfits)
    if place:
        payload[rc3_place_names.FIELD] = rc3_place_plan.for_staging(place, scene.get("location_ref"))
    return payload


_UNNAMED_CHANGE = re.compile(r"(.+) changed but neither it nor its entities were named")


def _engine_shots(reply: Any, repaired: Any, brief: list[dict[str, Any]], room: Any, scene: dict[str, Any],
                  brief_findings: Any, payload: dict[str, Any], v2: Any, entity_names: Any) -> set[Any]:
    """SC-2c (SC2C-R-M6, R-M8, R-L11): the shots whose events the engine's own violations let a repair change: the shots
    they name, and every shot whose event change the repair verifier accepts on those violations alone (an entity
    they name, even with no shot). Asked of ``verify_repair`` itself with the engine's violations only (pure), so the
    presence scope never keeps a second copy of the verifier's rule; a presence violation never adds a shot here."""
    named = {v.get("shot_id") for v in brief if v.get("shot_id")}
    if not brief:
        return named
    alone = v2.verify_repair(reply, repaired, brief, room, scene.get("beats"), findings=brief_findings,
                             paragraphs=payload.get("source"),
                             inherited=v2.initial_state_prop_ids(payload["initial_state"]),
                             entity_names=entity_names)
    refused = {m.group(1) for r in alone.get("reasons") or [] if (m := _UNNAMED_CHANGE.fullmatch(r))}
    shots = {s.get("shot_id") for s in sg._scene(repaired).get("shots") or [] if isinstance(s, dict)}
    return named | {sid for sid in shots if sid not in refused}

async def stage_scenes(
    *,
    script: dict[str, Any],
    direction: dict[str, Any],
    assets: list[dict[str, Any]],
    paragraphs: list[dict[str, str]],
    call_pass: CallPass,
    model: dict[str, Any] | None = None,
    opening_state: dict[str, Any] | None = None,
    with_time: bool = False,
    world_state: list[dict[str, Any]] | None = None,
    timelines: dict[str, dict[str, Any]] | None = None,
    scene_world: dict[str, list[dict[str, Any]]] | None = None,
    abilities_for: Callable[[dict[str, Any], list[dict[str, Any]] | None], dict[str, Any] | None] | None = None,
    extras_for: Callable[[dict[str, Any], list[dict[str, Any]] | None], dict[str, Any]] | None = None,
    constrained_for: Callable[..., dict[str, Any]] | None = None,
    v4: V4Staging | None = None,
    door_model_v2: bool = False,
    faces: dict[str, list[str]] | None = None,
    outfits: dict[str, list[dict[str, Any]]] | None = None,
    presence: bool = False,
    watchers: rc3_watchers.Watchers | None = None,
    places_planned: dict[str, dict[str, Any]] | None = None,
    first_picture: bool = False,
    unseen: dict[str, frozenset[str]] | None = None,
    told_of: dict[str, frozenset[str]] | None = None,
) -> dict[str, dict[str, Any]]:
    """``{scene_id: {graph, violations, repaired, error, model}}`` for every scene with shots.

    ``places_planned`` (``rc3_place_plan_enabled``): ``{location: its planned record}`` (``rc3_place_names.by_place``). A
    scene at such a place is sent ``place_plan``, and each zone and opening of its first reply must mean one of the plan's
    (free, the solver's own rules). What does not rides in the scene's one repair call after everything else; of that
    repair the names are put into the first reply (``rc3_place_names.adopt``), which is evaluated again and is then the
    reply the repair is verified against. ``entry["placeNames"]`` records it. None: nothing here changes.

    ``watchers`` (CD-104; the job passes them only with the timelines on, ``rc3_watchers.find``): in a scene with
    ``timelines`` that has watchers, the payload's ``timeline`` names them with the shots that place them, and its note
    says that for them it overrides the frame rules except in those shots (``rc3_watchers.staging_timeline``, CD104R-M-2),
    ``faces`` leaves out each shot's unplaced watcher
    on the v4 path (``rc3_watchers.faces_without``), and the presence check never requires an unplaced watcher. A scene
    with none, or no ``timelines``, is staged exactly as before.

    ``faces`` (SC-2, E12; ``rc3_blocking_prompt_enabled``, off by default): ``{shot_id: [character ids]}``, sent as
    ``faces_seen`` on those shots of the v4 path's payloads, first attempt and repair alike. Ignored off the v4 path,
    whose templates carry no BLOCKING rules to read it.

    ``outfits`` (E-04, S3-206; ``rc3_step3_planning_enabled``, off by default): ``{scene_id: [approved outfits]}`` from
    the Step 3 package, sent as ``approved_outfits`` on that scene's v4 payloads, first attempt and repair alike. Ignored
    off the v4 path, as ``faces``; a scene it does not name gets nothing.

    ``presence`` (SC-2c; ``rc3_blocking_prompt_enabled``, off by default; ignored off the v4 path): each first reply is
    checked by ``rc3_presence.check`` (the cast from the scene's beats; the actors of the shot's action and reaction
    beats, and the witnesses of a shot where two or more people act). Its findings (``PRESENCE_DROPPED``, at
    most ``rc3_presence.MAX_SENT``) go into the scene's one repair call, after the engine's own violations, so a scene
    never gets a second repair call; a scene whose first reply has neither gets none. The repair is verified as any
    repair, its ``violations_sent`` naming those shots, and also refused (``REPAIR_UNSUPPORTED_CHANGE``) when it leaves
    its scope (``rc3_presence.scope_reasons``, SC2C-R-H1): a repair sent presence violations only may only add the named
    people to their shots (a witness reacting to an event of that shot, a reaction-beat actor to someone else's event
    of that shot or the one before, CD-69); any repair made with the check on keeps every person and performance of the
    first reply, every reaction on the event it names (emptied only where an engine violation's shot lost that event)
    and the camera of every shot no violation names. The engine
    writes no performance and no ``in_frame`` entry. ``stateValidation.repairs.presence`` records what was found and what stays open; it is
    advice (no review item and no check code). With ``presence`` False nothing here changes.

    ``first_picture`` (``rc3_staging_first_picture_enabled``, off): the reply says what is over in each shot's first picture. The
    repair call shows it back in the form the schema asks for (``rc3_first_picture.as_asked``), and the presence check does not ask
    for somebody who had left by then (``gone``). A repair that leaves a note standing against the state, or only
    drops it, is not taken (``unanswered``). False: as before.

    ``unseen`` (``rc4_position_names_enabled``, off): whom Direction's positions say a shot does not show; the presence check asks for
    nobody of them (``rc3_presence.check``). ``told_of`` (the same switch): whom Direction has in a shot; nobody else is asked for as a
    witness of it. None: as before.

    ``opening_state`` (W0) is the first scene's ``previous_state``: the previous episode's end
    state with its approved facts, as RC3 01 receives it. ``None`` keeps the empty start.

    ``timelines`` (W6): main scenes chain on the last main scene, skipping dreams and flashbacks;
    a block of scenes on another timeline starts empty and chains within itself. ``scene_world``
    gives a scene its own world state (a flashback's, as of its anchor).

    ``abilities_for(scene, its world state)`` (W7) gives the scene payload its ``abilities``;
    ``extras_for`` (W8) its ``relationships`` and ``identity_states``.

    ``constrained_for(scene, previous_state, previous_scene, timeline)`` (RC4 D6, constrained staging) gives
    ``{room_context, initial_state}``, which replace ``previous_state``. ``previous_scene`` is the chain's last
    staged scene (None at the start of the episode or of a block).

    ``door_model_v2`` (RC4 E1 P1b, D5 (c); ``rc3_door_model_v2_enabled``, off by default): on the v1 path, each reply
    and repair reply is stamped ``{"doorModel": "v2"}`` (``_door_stamped``) before it is checked, so its doors honour
    ``to`` in the check, the repair request's violations and the chained end state. The repair request still carries
    the model's own reply, unstamped. The v4 path ignores it (v4 stamps its own graphs).

    ``v4`` (RC4 SA-P4 P4-C-7a, opt-in, off by default) stages on the v2 engine instead, with the v4 payload built by
    the engine's own v4 builder (``rc3_state_v2.constrained_for_v4``: the v2 room context and initial state). The
    caller pairs it with the v4 template and schema. It cannot be combined with ``constrained_for``, and takes no
    ``opening_state``: an episode opens on the previous episode only through ``V4Staging.opening`` (P4-C-7c-2, below).
    For each scene:

    1. the payload's ``initial_state`` comes from the chain's verified effective exit, never staging's own claim;
    2. the reply is evaluated (``evaluate_scene``; it never raises: an engine failure is ``review`` with
       ``ENGINE_ERROR``, P-04) with the payload's own release, so the payload and the evaluation always agree;
    3. one repair call, with the reply and the error-level violations to fix, only when an integrity finding a reply
       could fix is open (owner decision Q17: ``V4_NOT_REPAIRED`` are never sent); the v1 check never decides (G-2);
    4. ``verify_repair`` (given the findings the brief was built from, the payload's paragraphs and the prop IDs its
       ``initial_state`` lists, for its structural scope: C1, C2, U-1 to U-8, and U-2 option D's tolerated text): a
       verified repair is evaluated and kept. A rejected one is discarded: the first reply's
       evaluation and every one of its findings and review items stand, and the verifier's
       ``REPAIR_UNSUPPORTED_CHANGE`` findings are appended to the stored findings and violations, with no review item
       of their own (owner decision for P4-C-7a, a deviation from the P4 plan's review item: the engine cannot attach
       an item to a finding from outside its evaluation, and the scene is in review already, since a repair is only
       asked for open integrity findings). A failed repair call also keeps the first reply's evaluation;
    5. the kept reply is stamped (``scene_record``), and ``stateValidation.repairs.model`` records
       ``{attempted, accepted, rejectedFor}`` (``repairs.state`` is omitted: no state repair is evaluated), plus
       ``tolerated`` (``[{entity, field}]``) only when an accepted repair changed text U-2 option D tolerates;
    6. the next scene inherits the verified effective exit, and the previous scene's last camera, per timeline.

    A failed staging call stores its error with no graph, and the chain carries the inherited verified state through
    unchanged; the next scene's release is computed as usual (owner decision Q9). Stored violations are the engine's
    only: the v1 non-walk checks the specification adds (``NO_SHEET``, ``SIDES_SWAPPED``, ``check_performance``,
    ``check_transitions``) are deferred until a v2 ``check`` reader exists (owner decision C7a-3); no v1 walk runs on
    this path.

    RC4 SA-P4 P4-C-7c-2 (owner decisions QFC-16, U-7, U-8, P-4, Q1 to Q6): with ``V4Staging.opening``, the episode's
    first main-timeline scene with shots opens on the verified episode opening. Before any staging call, the record is
    checked: exactly ``{exit, release, idMap}``, read in full by ``rc3_state_v2.episode_opening_state`` (its own errors
    are raised as they are), never ``all``, and derived for that scene (``release.firstSceneId``); anything else raises
    ``ValueError``, as does an episode with no main-timeline scene with shots. That scene's payload is the engine's
    episode-mode payload, it is evaluated in its episode mode (``episode_none``, ``episode_positions``: never the
    payload's base release) with the record as ``episodeOpening``, and it inherits the opening state, which a failed or
    unwalked scene passes on (Q9). ``decisionContinuous`` holds for ``none`` and ``episode_none`` only (U-8). Every
    other scene, and every scene of a staging with no opening, is unchanged.

    RC4 SA-P4 N2-2a (Q7-g, D9): with ``V4Staging.ledger_facts``, each scene's facts (for its first evaluation and for a
    verified repair alike) are ``story_state.engine_facts`` of the scene's own world state, the one its payload gets:
    an anchored flashback's or an alternate's from ``scene_world``, every other scene's (the opening included) from
    ``world_state``. A fact whose part the verified walk of a scene ended (a heal) is never applied again in that
    scene's chain: the main chain and each block keep their own, as they keep their state, and a failed or unwalked
    scene passes it on unchanged. Each evaluated scene's record carries the facts it was given as ``stateFacts``; a
    failed call's carries none. Without it, nothing here changes.
    """
    if v4 is not None:
        if constrained_for is not None:
            raise ValueError("the v4 staging path builds its own constrained payload; constrained_for is the v1 path")
        if opening_state is not None:
            raise ValueError("the v4 staging path takes no opening_state: an episode opens on the previous episode "
                             "only through V4Staging.opening, the verified episode opening record")
        if v4.ledger_facts and v4.facts is not None:
            raise ValueError("V4Staging.ledger_facts derives each scene's facts from its world state; it never "
                             "combines with V4Staging.facts")
        # RC4 SA-P4 P4-C-7a (owner decision C7a-5): the engine loads only here, on the opt-in path. Importing this
        # module never loads it. RC4 SA-P4 P4-E E3c (C-9): each scene is evaluated under the direction's enforcement
        # stages (the calibration module is standard library only; with no rule at S1 the engine runs once, as before).
        from app.core import rc3_continuity_calibration as cal
        from app.core import rc3_state_v2 as v2

        build_v4 = v2.constrained_for_v4(v4.rooms)
        # RC4 SA-P4 P4-C-7c-2: the verified episode opening, read in full before any staging call (Q1 to Q3, Q6).
        opening_scene: Any = None
        opening_inherited: dict[str, Any] | None = None
        opening_mode: str | None = None
        if v4.opening is not None:
            if not isinstance(v4.opening, dict) or set(v4.opening) != {"exit", "release", "idMap"}:
                raise ValueError("V4Staging.opening is the verified episode opening record {exit, release, idMap}")
            opened = v2.episode_opening_state(v4.opening["exit"], v4.opening["release"], v4.opening["idMap"])
            if opened["release"] == "all":
                raise ValueError("an 'all' episode opening carries nothing: pass no opening (P-4)")
            staged = _shots_by_scene(direction)
            opening_scene = next((s.get("scene_id") for s in script.get("scenes") or []
                                  if staged.get(s.get("scene_id"))
                                  and _timeline_info((timelines or {}).get(s.get("scene_id")))["timeline"] == "main"),
                                 None)
            if opening_scene is None:
                raise ValueError("an episode opening needs a main-timeline scene with shots to open on")
            derived_for = v4.opening["release"].get("firstSceneId")
            if derived_for != opening_scene:
                raise ValueError(f"the episode opening was derived for scene {derived_for!r}, not {opening_scene!r}, "
                                 "the first main-timeline scene with shots")
            opening_inherited, opening_mode = opened["state"], f"episode_{opened['release']}"
    shots_by_scene = _shots_by_scene(direction)
    graphs: dict[str, dict[str, Any]] = {}
    started = {**({"first_picture": True} if first_picture else {}), **({"unseen": unseen} if unseen else {}),
               **({"told_of": told_of} if told_of else {})}
    previous: dict[str, Any] | None = opening_state
    main_previous: dict[str, Any] | None = opening_state
    block: tuple[str, dict[str, Any] | None] | None = None  # (timeline, its last end state)
    last_scene: dict[str, Any] | None = None  # the chain's last staged scene (constrained staging only)
    main_last: dict[str, Any] | None = None
    block_last: tuple[str, dict[str, Any] | None] | None = None
    # The v4 path's previous camera per chain (the last shot's camera of the chain's last staged scene).
    camera: dict[str, Any] | None = None
    main_camera: dict[str, Any] | None = None
    block_camera: tuple[str, dict[str, Any] | None] | None = None
    # RC4 SA-P4 N2-2a (D9): the (characterId, factId) pairs a verified heal ended, per chain, like the state it carries.
    ended: frozenset[tuple[Any, Any]] = frozenset()
    main_ended: frozenset[tuple[Any, Any]] = frozenset()
    block_ended: tuple[str, frozenset[tuple[Any, Any]]] | None = None
    # PV12b-F1: per chain (main, each timeline), the place its verified state describes: the last evaluated scene's.
    places: dict[str, Any] = {}
    # PV12b-F3 (CD-99 M-2): the script's known IDs: the StoryPack's entities and every ID the script's beats and the
    # direction's shots and assets name. No StoryPack entities: none (nothing is ever released). Built only on that path
    # (CD-99 N-1), so every other path reads the script, shots and assets exactly as before; a non-text entry is skipped.
    script_ids: list[str] = []
    if v4 is not None and v4.items:
        named = [*v4.items,
                 *(r for sc in script.get("scenes") or [] for b in sc.get("beats") or [] for r in b.get("actor_refs") or []),
                 *(_entity(a) for x in direction.get("shots") or [] for a in x.get("asset_ids") or [] if isinstance(a, str)),
                 *(a.get(k) for a in assets for k in ("entity_ref", "state_ref"))]
        script_ids = sorted({i for i in named if isinstance(i, str)})
    for scene in script.get("scenes") or []:
        scene_id = scene.get("scene_id")
        shots = shots_by_scene.get(scene_id) or []
        if not shots:
            continue
        shot_ids = [s.get("shot_id") for s in shots]
        info = None
        if timelines is not None:
            info = _timeline_info(timelines.get(scene_id))
            if info["timeline"] == "main":
                previous, block = main_previous, None
                last_scene = main_last
                camera, block_camera = main_camera, None
                ended, block_ended = main_ended, None
            else:
                previous = block[1] if block and block[0] == info["timeline"] else None
                last_scene = block_last[1] if block_last and block_last[0] == info["timeline"] else None
                camera = block_camera[1] if block_camera and block_camera[0] == info["timeline"] else None
                ended = block_ended[1] if block_ended and block_ended[0] == info["timeline"] else frozenset()
        opens = v4 is not None and opening_scene is not None and scene_id == opening_scene
        if opens:
            # RC4 SA-P4 P4-C-7c-2 (U-7, Q9): the scene inherits the verified opening state, which a failed or unwalked
            # scene passes on; the record itself is only the payload builder's and the engine's input.
            previous = copy.deepcopy(opening_inherited)
            if info is not None:
                main_previous = previous
        scene_state = (scene_world or {}).get(scene_id, world_state) if scene_world is not None else world_state
        # RC4 SA-P4 N2-2a (Q7-g, D9): with ledger facts, the scene's own facts less those its chain already ended.
        scene_facts = (_unended(story_state.engine_facts(scene_state), ended) if v4 is not None and v4.ledger_facts
                       else v4.facts if v4 is not None else None)
        # PV12b-F1 / F2 / F3: with boundary, the state this scene inherits across the boundary from the chain's place;
        # used for its payload and both its evaluations only when it differs from the verified state (then marked).
        inherited, crossed = previous, None
        chain = (info or {}).get("timeline") or "main"
        if v4 is not None and v4.boundary and not opens and chain in places:
            mark = {"from": places[chain], "to": scene.get("location_ref"), "cast": _scene_cast(scene, shots),
                    "items": script_ids}
            state, report = v2.boundary_state(previous, mark, v4.people)
            if v2._canon(state) != v2._canon(previous):
                inherited, crossed = state, {**mark, **report}
        # CD-104: the scene's watchers, only with its timeline known.
        seeing = watchers if watchers and info is not None and watchers.of(scene_id) else None
        beats = rc3_watchers.beats_of({"scenes": [scene]})
        payload = staging_payload(
            scene, shots, assets, paragraphs, previous, with_time=with_time, world_state=scene_state,
            timeline=rc3_watchers.staging_timeline(
                info, seeing.placed_in(scene_id, beats, shots),
                {w: seeing.acts_in(scene_id, beats, shots, w) for w in seeing.of(scene_id) if (str(scene_id), w) in seeing.eyes},
            ) if seeing else info,
            abilities=abilities_for(scene, scene_state) if abilities_for else None,
            extras=extras_for(scene, scene_state) if extras_for else None,
            constrained=(build_v4(scene, v4.opening if opens else inherited, last_scene,
                                  (info or {}).get("timeline") or "main")
                         if v4 is not None else
                         constrained_for(scene, previous, last_scene, (info or {}).get("timeline") or "main")
                         if constrained_for else None),
            faces=rc3_watchers.faces_without(faces, scene_id, shots, beats, seeing) if v4 is not None else None,
            outfits=(outfits or {}).get(scene_id) if v4 is not None else None,
            **({"place": planned} if (planned := (places_planned or {}).get(scene.get("location_ref"))) else {}),
        )
        planned = planned if rc3_place_names.FIELD in payload else None
        # PV12-F2b: with refine, this scene's people's inherited conditions, exact text, from the verified state it
        # inherits; only a scene with something to show is sent the field, evaluated with refinements and marked.
        shown = (v2.inherited_conditions_v2(inherited, _scene_cast(scene, shots), v4.people)
                 if v4 is not None and v4.refine else [])
        mentions: dict[str, list[str]] = {}
        if shown:
            payload[INHERITED_CONDITIONS_FIELD] = shown
            # F2bR-2: the paragraphs of this scene the StoryPack says mention each listed ID.
            here = {r for beat in scene.get("beats") or [] for r in beat.get("source_refs") or []}
            mentions = {i: sorted(set((v4.mentions or {}).get(i) or []) & here)
                        for i in sorted({i for group in shown for i in group["ids"]})}
        entry: dict[str, Any] = {
            "graph": None, "violations": [], "repaired": False, "error": None, "model": model,
        }
        try:
            reply = await call_pass(payload, scene_id, 1)
        except Exception as exc:  # noqa: BLE001 - one scene's failure never fails the direction
            entry["error"] = f"{type(exc).__name__}: {exc}"
            graphs[scene_id] = entry
            if v4 is not None:
                # RC4 SA-P4 P4-C-7a (owner decision Q9): no graph, and the chain carries the inherited verified state
                # (and camera) through unchanged; the next scene's release is computed from this scene as usual.
                last_scene = scene
                if info is not None:
                    if info["timeline"] == "main":
                        main_last = scene
                    else:
                        block = (info["timeline"], previous)
                        block_last = (info["timeline"], scene)
                        block_camera = (info["timeline"], camera)
                        block_ended = (info["timeline"], ended)
                continue
            previous = None
            last_scene = None
            if info is not None:
                # W6: a failure clears only its own chain.
                if info["timeline"] == "main":
                    main_previous = None
                    main_last = None
                else:
                    block = (info["timeline"], None)
                    block_last = (info["timeline"], None)
            continue
        if v4 is not None:
            # The release the payload states, so the two agree; the episode opening's payload states its base release in
            # the prompt's vocabulary (QFC-16), and the scene is evaluated in its episode mode (P4-C-7c-2).
            release = opening_mode if opens else payload["initial_state"]["release"]
            room = v2.derive_room(v4.rooms.get(scene.get("location_ref")))
            scene_input: dict[str, Any] = {"sceneId": scene_id, "room": room, "beats": scene.get("beats"),
                                           "release": release,
                                           "decisionContinuous": release in ("none", "episode_none")}  # U-8, Q4
            if opens:
                scene_input["episodeOpening"] = copy.deepcopy(v4.opening)
            if scene.get("location_ref") in v4.unavailable:
                scene_input["roomUnavailable"] = True  # P-05: the scene is ROOM_UNAVAILABLE, never guessed roomless
            # PV12-F2: the same-person map only when there is one; otherwise no new keyword at all.
            people = {"people": copy.deepcopy(v4.people)} if v4.people else {}
            # PV12-F2b: the refinement rule only for a scene sent inherited_conditions; otherwise no new keyword.
            people.update({"refinements": copy.deepcopy(mentions)} if shown else {})
            def judged(given: dict[str, Any], scene_input: dict[str, Any] = scene_input, inherited: Any = inherited,
                       facts: Any = scene_facts, camera: Any = camera, people: dict[str, Any] = people,
                       scene: dict[str, Any] = scene, shots: list[dict[str, Any]] = shots, seeing: Any = seeing
                       ) -> tuple[Any, ...]:
                """A first reply's evaluation and what a repair is sent for it."""
                result = cal.enforce(v2.evaluate_scene, {**scene_input, "graph": given}, inherited,
                                     enforcement=v4.enforcement, facts=facts, previous_camera=camera, **people)
                brief = [v for v in result["violations"]
                         if v.get("level") == "error" and v.get("code") in v2._GATING
                         and v.get("code") not in V4_NOT_REPAIRED]
                # C2 (2026-11-18): the findings the brief was built from, for the verifier's structural scope. The brief
                # sent to the model is unchanged; if the two do not line up, no structure is passed (fail closed).
                brief_findings = [f for f in result["findings"]
                                  if f.get("level") == "integrity" and f.get("rule") in v2._GATING
                                  and f.get("rule") not in V4_NOT_REPAIRED]
                if [(v.get("code"), v.get("shot_id"), v.get("message")) for v in brief] != \
                        [(f.get("rule"), f.get("shot"), f.get("message")) for f in brief_findings]:
                    brief_findings = None
                # SC-2c (presence, off by default): the presence findings ride in the same one repair call, after the
                # engine's own; they never authorize a starting-state change (``findings`` stays the engine's).
                first = rc3_presence.check(scene, shots, given, result, watchers=seeing, **started) if presence else None
                sent = [*brief, *rc3_presence.violations(first)] if first is not None else brief
                return result, brief, brief_findings, first, sent

            result, brief, brief_findings, first_presence, sent = judged(reply)
            kept, rejected = reply, []
            repair: dict[str, Any] = {"attempted": False, "accepted": None, "rejectedFor": None}
            final_presence = first_presence
            # The place plan: the names the reply gave that mean nothing in it, in the same one repair call.
            strange = rc3_place_names.unresolved(planned, reply) if planned else []
            if strange:
                entry["placeNames"] = {"unknown": len(strange), "renamed": {}}
            if sent or strange:
                entry["repaired"] = True
                repair["attempted"] = True
                try:
                    shown_reply = rc3_first_picture.as_asked(reply) if first_picture else reply
                    repaired = await call_pass({**payload, "previous_reply": shown_reply, "violations": [*sent, *strange]},
                                               scene_id, 2)
                except Exception as exc:  # noqa: BLE001 - the first reply's evaluation stands
                    entry["repairError"] = f"{type(exc).__name__}: {exc}"
                    repair["accepted"] = False
                    repaired = None
                if repaired is not None and strange:
                    renamed, names = rc3_place_names.adopt(planned, reply, repaired)
                    again = judged(renamed) if names else None
                    if again is not None and len(again[1]) <= len(brief):  # never a name that breaks the scene
                        entry["placeNames"]["renamed"] = names
                        kept = reply = renamed
                        result, brief, brief_findings, first_presence, sent = again
                        final_presence = first_presence
                    if not sent:  # only names were asked for: nothing else of the repair is taken
                        repair["accepted"] = kept is renamed and bool(names)
                if repaired is not None and sent:
                    verdict = v2.verify_repair(reply, repaired, sent, room, scene.get("beats"),
                                               findings=brief_findings, paragraphs=payload.get("source"),
                                               inherited=v2.initial_state_prop_ids(payload["initial_state"]),
                                               entity_names=v4.entity_names)
                    if verdict["ok"]:
                        evaluated = cal.enforce(v2.evaluate_scene, {**scene_input, "graph": repaired}, inherited,
                                                enforcement=v4.enforcement, facts=scene_facts, previous_camera=camera,
                                                **people)
                        if first_presence is not None:
                            # SC2C-R-H1: a repair made with the check on stays within its scope (strict when it was
                            # sent presence violations only); the repaired reply is judged on its own walk, with the
                            # first reply's framing for the witness bound.
                            after = rc3_presence.check(scene, shots, repaired, evaluated, frames=reply, watchers=seeing, **started)
                            asked = first_presence["findings"][:rc3_presence.MAX_SENT] if len(sent) > len(brief) else []
                            taken = rc3_presence.scope_reasons(reply, repaired, asked,
                                                               {v.get("shot_id") for v in sent if v.get("shot_id")},
                                                               strict=bool(asked) and not brief,
                                                               event_key=v2._event_key,  # SC2C-R-M4
                                                               engine_named=_engine_shots(
                                                                   reply, repaired, brief, room, scene, brief_findings,
                                                                   payload, v2, v4.entity_names))  # SC2C-R-M6, R-M8, R-L11
                            if taken:
                                verdict = rc3_presence.refused(verdict, taken, sg._scene(reply).get("scene_id"))
                            else:
                                final_presence = after
                        if verdict["ok"] and first_picture:
                            left, answered = rc3_first_picture.unanswered(
                                result, evaluated, [s.get("shot_id") for s in sg._scene(repaired).get("shots") or []])
                            if answered and not left:
                                repair["answeredNotes"] = answered  # what each note told, beside what is recorded now
                            if left:
                                verdict = rc3_presence.refused(verdict, left, sg._scene(reply).get("scene_id"))
                                final_presence = first_presence
                    if verdict["ok"]:
                        kept = repaired
                        result = evaluated
                        repair["accepted"] = True
                        if verdict["tolerated"]:
                            repair["tolerated"] = copy.deepcopy(verdict["tolerated"])  # U-2 option D, C-3
                    else:
                        # The rejected reply is discarded; its verdict is recorded, never applied (P4-C-7a, option A).
                        rejected = verdict["findings"]
                        repair.update(accepted=False, rejectedFor=list(verdict["reasons"]))
            record = v2.scene_record(kept, result, base=entry)
            if rejected:
                # Appended to the first reply's findings and violations (the engine's violation shape), with no review
                # item: the first reply's own open review items keep the scene in review.
                record["stateValidation"]["findings"] = [*record["stateValidation"]["findings"],
                                                         *copy.deepcopy(rejected)]
                record["violations"] = [*record["violations"],
                                        *({"level": "error" if f["level"] == "integrity" else "warning",
                                           "code": f["rule"], "shot_id": f.get("shot"), "message": f.get("message")}
                                          for f in rejected)]
            record["stateValidation"]["repairs"] = {"model": repair}
            if first_presence is not None:
                record["stateValidation"]["repairs"]["presence"] = rc3_presence.record(
                    first_presence, final_presence, len(sent) - len(brief), repair["accepted"])
            if v4.ledger_facts:
                # RC4 SA-P4 N2-2a: exactly the facts this scene's evaluations were given (N2-2b stores them), and the
                # facts its verified walk ended, never applied again in this chain (D9).
                record["stateFacts"] = copy.deepcopy(scene_facts)
                ended = ended | _ended_by_walk(result)
            if v4.people:
                # PV12-F2: the map this scene's evaluations were given, for the review replay (rc3_state_review).
                record["statePeople"] = copy.deepcopy(v4.people)
            if shown:
                # PV12-F2b: this scene was evaluated with refinements, for the review replay (rc3_state_review).
                record[REFINEMENTS_KEY] = {"mentions": copy.deepcopy(mentions)}
            if crossed is not None:
                # PV12b: the boundary this scene was staged and evaluated across, for the review replay.
                record[BOUNDARY_KEY] = crossed
            graphs[scene_id] = record
            places[chain] = scene.get("location_ref")
            previous = copy.deepcopy(result["effectiveExit"])
            kept_shots = sg._scene(kept).get("shots") or []
            camera = copy.deepcopy(kept_shots[-1].get("camera")) if kept_shots else None
            last_scene = scene
            if info is not None:
                if info["timeline"] == "main":
                    main_previous, main_last, main_camera = previous, scene, camera
                    main_ended = ended
                else:
                    block = (info["timeline"], previous)
                    block_last = (info["timeline"], scene)
                    block_camera = (info["timeline"], camera)
                    block_ended = (info["timeline"], ended)
            continue
        sent_reply = reply  # the model's own reply: a repair request never carries the engine's stamp
        if door_model_v2:
            reply = _door_stamped(reply)  # P1b: before the check, so validation, repair and the chain see its doors
        violations = sg.check(reply, shot_ids, assets)
        strange = rc3_place_names.unresolved(planned, reply) if planned else []  # the place plan's names, as on v4
        if sg.errors(violations) or strange:
            retry = {**payload, "previous_reply": sent_reply, "violations": [*sg.errors(violations), *strange]}
            entry["repaired"] = True
            try:
                repaired = await call_pass(retry, scene_id, 2)
                if door_model_v2:
                    repaired = _door_stamped(repaired)
                again = sg.check(repaired, shot_ids, assets)
                # a repair asked only for names never brings an error in with them
                if sg.errors(violations) or not sg.errors(again):
                    reply, violations = repaired, again
            except Exception as exc:  # noqa: BLE001 - keep the first reply and its violations
                entry["repairError"] = f"{type(exc).__name__}: {exc}"
        entry["graph"] = reply
        entry["violations"] = violations
        graphs[scene_id] = entry
        previous = sg.end_state(reply)
        last_scene = scene
        if info is not None:
            if info["timeline"] == "main":
                main_previous = previous
                main_last = scene
            else:
                block = (info["timeline"], previous)
                block_last = (info["timeline"], scene)
    return graphs


_TIMELINE_NOTES = {
    "main": None,
    "flashback": (
        "Earlier than the present. world_state holds what was true then (as of {as_of}); when the "
        "'as of' is unknown it is empty: follow the source and carry no later change into this scene."
    ),
    "dream": "A dream: the dreamer is who they are now, but nothing that happens here lasts outside it.",
    "imagined": "Imagined: the characters are who they are now, but nothing that happens here lasts outside it.",
    "alternate": "An alternate reality: world_state does not apply, and nothing here lasts in the story.",
}


def _timeline_info(entry: dict[str, Any] | None) -> dict[str, Any]:
    """W6: ``{timeline, asOf, note}`` for the scene payload."""
    from app.core.story_position import anchor_text

    timeline = (entry or {}).get("timeline") or "main"
    as_of = anchor_text((entry or {}).get("asOf")) if timeline == "flashback" else None
    note = _TIMELINE_NOTES.get(timeline)
    return {"timeline": timeline, "asOf": as_of, "note": note.format(as_of=as_of) if note else None}

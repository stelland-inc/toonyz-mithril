"""RC4 E1 P1: the v2 scene-state engine, for stamped constrained graphs only. Pure: no I/O.

Implements the approved decisions (``docs/audit/rc4/E1/E1_STATE_ARCHITECTURE_PROPOSAL.md``; specification
``P0_TECHNICAL_SPECIFICATION.md`` revision 3): D1/D2 (derived unmodelled space, ``z_door`` interior, side from space
membership), D3/D4 (never silently applied; one verified repair; review holding both values), D5 (door model v2),
D6 (posture and movement), D7 (carry and containment), D8 (reblock authority, cut-time items), D9 (CT25 and one item
per departure), D10 (source floor, side changes to review), S5 (typed conditions) and OD-1 (owner acceptance).

Nothing here is called by production code in P1. ``rc3_scene_graph`` refuses stamped graphs (fail closed) until P4
registers v2 readers; unstamped graphs never reach this module.

SA-P4 increment 1: ``initial_state_v2`` (the next staging call's ``initial_state`` from the verified effective exit),
the stamp's reader context (``stamp.reader``), ``effective_states`` and ``project_v1``, and the ``end_state`` reader.
SA-P4 B2-1: the ``walk`` and ``initial_state`` readers. SA-P4 B2-2: the ``names_for_shot`` and ``condition_of``
readers, and ``shot_end_conditions`` (typed parts at the end of a shot). SA-P4 B2-3: the ``places_for_shot`` and
``look_for_shot`` readers (the shot's first frame). SA-P4 B2-4: the ``compile_performance`` reader. SA-P4 P4-F.a: the
``compile_staging`` reader, and LOOK's costume rule kept consistent with STAGING (QF-6); P4-F.b: the visual-QA
``keyframe_checklist`` and ``clip_checklist`` readers; P4-F.c: the typed episode boundary (``episode_exit_v2``,
``episode_release``, ``episode_opening_state``), the episode-opening entry modes and the ``episode_end_state`` reader;
P4-F.c-3: the ``ledger_events`` reader (the events a stamped scene's ledger proposals may come from). P4-F.d-1: the
``shot_spec`` reader (the shot spec from the verified first frame). P4-F.d-2: the ``audio_events`` reader (the timed
events and shot ends the sound and vocal plans read). P4-F.d-3: the ``vocal_events`` and ``ability_events`` readers (the
applied events the voice states and W7's abilities read).
Readers are registered only by an explicit ``register_readers()`` call; importing this module registers nothing. SA-P4
P4-C-1: its one production caller is the Taskiq worker-startup hook ``app.workers.worker_startup``, which imports this
module inside the hook, only when ``rc3_state_v2_readers_enabled`` is on, and checks ``registry_gaps()`` afterwards.

Main entry points:
- ``derive_room(room)``: the room context with derived spaces and openings (D1);
- ``evaluate_episode(scenes, answers, facts, digest)`` / ``evaluate_scene(...)``: effective states, findings,
  departures, review items and the verdict, with owner answers applied (OD-1) and stale ones detected;
- ``answerable(item)``, ``build_answer_record(...)``: OD-1's answer contract;
- ``verify_repair(...)``: D3's verified repair (and D10 S4), its scope structural (``repair_scope``: C1, C2, U-1 to U-8),
  with U-2 option D's tolerated text (``initial_state_prop_ids``);
- ``stamp(graph)``, ``scene_record(...)``, ``check_error_codes(...)``: the storage contract (written by P4).
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from typing import Any

from app.core import rc3_door_hands_off as _hands_off
from app.core import rc3_first_picture as _first
from app.core import rc3_handoff_carry as _carry
from app.core import rc3_scene_graph as sg
from app.core import rc3_step5_request_fixes as _fixes
from app.core.rc3_bible_drafts import is_door
from app.core.rc3_scene_state import decide as _decide
from app.core.rc3_scene_state import held_change
from app.core.rc3_scene_state import room_context as _room_context_v1
from app.core.rc3_scene_state import staging_release as _staging_release

STATE_MODEL = "rc4.1"
DOOR_MODEL = "v2"
STAMP_KEY = "stamp"

POSTURES = ("standing", "sitting", "lying", "kneeling", "fallen")
MOVEMENTS = ("stationary", "walking", "running")
CARRY = ("hand", "worn", "pocket")
CONDITION_KINDS = ("temporary", "physical", "permanent")
UNTIL = ("action", "time_skip")
POSITIONS = ("open", "ajar", "closed")
SKIP_KINDS = frozenset({"time_skip", "scene_change", "dream_exit"})
CAMERA_SETUP = ("size", "angle", "toward")
REBLOCK_FIELDS = frozenset({"entity_id", "zone", "posture", "facing", "movement"})

# D10 S1: events whose effect outlasts the shot need this scene's paragraphs.
S1_VERBS = frozenset({"enter", "exit", "appear", "disappear", "cross", "pick_up", "put_down", "hand_over",
                      "open", "close", "block", "unblock"})
OWN_VERBS_EXCLUDED = frozenset({"set_condition", "reblock"})

# §3.6 of the specification: integrity findings gate (D3, S2 review); record findings are recorded only.
INTEGRITY = frozenset({
    "ENTRY_DEPARTURE", "NEW_PROP_IN_CONTINUOUS_ENTRY", "PROP_ID_REPLACED", "ZONE_UNMAPPED", "OPENING_UNMAPPED",
    "UNKNOWN_ZONE", "UNKNOWN_OPENING", "UNKNOWN_ENTITY", "UNKNOWN_VERB", "DOOR_PASSAGE_CLOSED", "NOT_REACHABLE",
    "NOT_HOLDING", "HELD_BY_OTHER", "ALREADY_OPEN", "ALREADY_CLOSED", "DOOR_BLOCKED", "BLOCK_CLOSED_DOOR",
    "NOT_BLOCKING", "CONTAINER_CYCLE", "CONTACT_NOT_ADJACENT", "SIDE_CHANGE_WITHOUT_CROSSING", "ACTOR_ABSENT",
    "ENTER_WHILE_PRESENT", "HOLDER_CONFLICT", "CARRY_INVALID", "REBLOCK_WITHOUT_REASON", "REBLOCK_NOT_AT_CUT",
    "REBLOCK_NO_SETUP_CHANGE", "REBLOCK_UNSOURCED", "REBLOCK_REASON_NOT_ALLOWED", "REBLOCK_OUT_OF_SCOPE",
    "REBLOCK_CROSSES_SIDE", "CHANGE_WITHOUT_SOURCE", "SIDE_CHANGE", "OUTFIT_WITHOUT_SOURCE",
    "WORLD_CHANGE_WITHOUT_SOURCE", "ABILITY_WITHOUT_ID", "IDENTITY_WITHOUT_ID", "HEAL_WITHOUT_INJURY",
    "CONDITION_KIND_MISSING", "PERMANENT_WITHOUT_EVIDENCE", "PHYSICAL_WITHOUT_EVIDENCE", "ENGINE_ERROR",
    "ROOM_UNAVAILABLE", "REPAIR_UNSUPPORTED_CHANGE", "OPENING_NOT_ADJACENT",
    "HEAL_TARGET_AMBIGUOUS",  # RC4 D8: a bare heal with several physical conditions
    # The continuity rules D3 lists as integrity invariants (on the same review item as their departure).
    "CT07", "CT23", "CT25",
})
# Codes that describe a physically impossible or unmappable event: an owner cannot "accept" them (OD-1, M97).
NOT_ACCEPTABLE = frozenset({
    "ZONE_UNMAPPED", "OPENING_UNMAPPED", "UNKNOWN_ZONE", "UNKNOWN_OPENING", "UNKNOWN_ENTITY", "UNKNOWN_VERB",
    "DOOR_PASSAGE_CLOSED", "NOT_REACHABLE", "NOT_HOLDING", "HELD_BY_OTHER", "ALREADY_OPEN", "ALREADY_CLOSED",
    "DOOR_BLOCKED", "BLOCK_CLOSED_DOOR", "NOT_BLOCKING", "CONTAINER_CYCLE", "CONTACT_NOT_ADJACENT",
    "SIDE_CHANGE_WITHOUT_CROSSING", "ACTOR_ABSENT", "ENTER_WHILE_PRESENT", "HOLDER_CONFLICT", "CARRY_INVALID",
    "ENGINE_ERROR", "ROOM_UNAVAILABLE", "OPENING_NOT_ADJACENT", "HEAL_WITHOUT_INJURY",
    "HEAL_TARGET_AMBIGUOUS",  # RC4 D8: which condition the heal ends is unknown; accepting it would end none
})
# The two rules of ``rc3_first_picture`` gate as these do, apart from the lists above, which are served and shown as they are.
_GATING, _NEVER_ACCEPTED = INTEGRITY | _first.GATES, NOT_ACCEPTABLE | _first.GATES
# The attributes an engine-written owner_instruction reblock may carry (D8 R2/R4); everything else takes provenance
# "owner" when accepted (OD-1).
REBLOCK_ATTRIBUTES = frozenset({"zone", "posture", "facing", "movement"})
ANSWERS = ("accept_staged", "keep_inherited", "restage")
# RC4 SA-P4 P4-E E3a (Q11, PE-3): an answer a demotion made (``rc3_continuity_calibration.enforce``) is applied as an
# accept with provenance "demoted": never "owner" and never an owner_instruction reblock. An owner's answer is unchanged.
DEMOTION_MECHANISM = "demotion"
DEMOTED = "demoted"

_SPACE_LABEL_ONE = "outside the front door (not modelled)"


StampedGraphError = sg.StampedGraphError  # defined beside the v1 readers it guards


# --- stamps and storage contract ------------------------------------------------------------------------------


def stamp_of(graph: Any) -> dict[str, Any] | None:
    """The engine-owned stamp inside a stored graph, or None for every unstamped (v1) graph."""
    if not isinstance(graph, dict):
        return None
    value = graph.get(STAMP_KEY)
    return value if isinstance(value, dict) and value.get("stateModel") == STATE_MODEL else None


def is_stamped(graph: Any) -> bool:
    return stamp_of(graph) is not None


def stamp(graph: dict[str, Any], reader: dict[str, Any] | None = None) -> dict[str, Any]:
    """A copy of ``graph`` carrying the v2 stamp (the engine-owned key; v1 code never reads it). ``reader`` is the
    evaluation's reader context (``result["reader"]``); a stamp without it is unreadable (the readers fail closed)."""
    out = copy.deepcopy(graph)
    out[STAMP_KEY] = {"stateModel": STATE_MODEL, "doorModel": DOOR_MODEL}
    if reader is not None:
        out[STAMP_KEY]["reader"] = copy.deepcopy(reader)
    return out


def scene_record(graph: dict[str, Any], result: dict[str, Any], base: dict[str, Any] | None = None) -> dict[str, Any]:
    """The stored ``sceneGraphs[sceneId]`` record for a stamped scene (specification §3.4; P4 writes it). Per-shot
    states are not stored here (the direction doc's size, F14); they are recomputed from the stamp's reader context,
    which is rewritten from ``result`` on every call, so a re-evaluated scene never keeps an older context."""
    record = dict(base or {})
    record.update({
        "graph": stamp(graph, result.get("reader")),
        "stateModel": STATE_MODEL, "doorModel": DOOR_MODEL,
        "violations": result.get("violations") or [],
        "stateValidation": {k: result.get(k) for k in ("status", "findings", "departures", "reviewItems",
                                                       "effectiveExit", "answers")},
    })
    return record


def check_error_codes(results: list[dict[str, Any]]) -> list[str]:
    """``STATE_REVIEW:<sceneId>:<rule>`` for every open review item of every scene (the approval wiring is P4)."""
    codes = set()
    for result in results:
        for item in result.get("reviewItems") or []:
            if item.get("open"):
                for rule in item.get("rules") or []:
                    codes.add(f"STATE_REVIEW:{result.get('sceneId')}:{rule}")
    return sorted(codes)


# --- room context (D1, D2) ------------------------------------------------------------------------------------


def derive_room(room: dict[str, Any] | None) -> dict[str, Any]:
    """The room context from a Bible room (``rooms_by_place`` entry): zones, derived unmodelled spaces and openings.

    D1 rule: a space ``ext_<zoneId>`` is derived only for a zone with ``boundary: true``, ``connection: null`` and a
    physical-door anchor (``is_door``). A boundary zone without a door anchor is reported (``BOUNDARY_WITHOUT_DOOR``);
    a boundary zone with a connection (E5) derives nothing, and ``ext_<zoneId>`` is read through an alias. The Bible
    is never written; nothing beyond the door is described.

    Furniture reach (owner decision of 2026-11-25, Option A): a zone's optional ``reach`` lists the zones of this room
    from which what lies in it can be picked up. ``reach`` is in the result only when a zone names one; a room without
    it derives exactly what it did before."""
    if not room:
        return {"roomless": True, "roomId": None, "zones": {}, "labels": {}, "spaces": {}, "openings": {},
                "aliases": {}, "findings": []}
    version = room.get("version") or {}
    objects = {o.get("objectId"): o for o in version.get("objects") or [] if o.get("objectId")}
    zones, labels, spaces, openings, aliases, findings = {}, {}, {}, {}, {}, []
    declared: dict[str, Any] = {}
    for z in version.get("zones") or []:
        zid = z.get("zoneId")
        if not zid:
            continue
        declared[zid] = z.get("reach")
        zones[zid] = {"label": z.get("label"), "boundary": bool(z.get("boundary")), "connection": z.get("connection"),
                      "anchors": list(z.get("anchors") or [])}
        for key in ("label", "labelKo", "displayLabel"):
            if z.get(key):
                labels[str(z[key]).strip()] = zid
    for zid, z in zones.items():
        if not z["boundary"]:
            continue
        doors = [a for a in z["anchors"] if a in objects and is_door(objects[a].get("category"), objects[a].get("name"))]
        if z["connection"]:
            target = z["connection"].get("toZone") if isinstance(z["connection"], dict) else None
            if target:
                aliases[f"ext_{zid}"] = target
            continue
        if not doors:
            findings.append(_finding("BOUNDARY_WITHOUT_DOOR", None, None, None, entity=zid,
                                     message=f"{zid} is a room boundary with no door anchor; no outside space derived"))
            continue
        sid = f"ext_{zid}"
        spaces[sid] = {"via_zone": zid, "opening_id": doors[0], "modelled": False}
        openings[doors[0]] = {"between": [zid, sid], "name": objects[doors[0]].get("name")}
        look = str(objects[doors[0]].get("description") or "").strip().rstrip(".")
        if look:
            # E2E 2026-11-18 (the owner: solid in one shot, glass in another): the door's look in the Bible's own
            # words, so every keyframe and clip that shows it draws the same door (``_door_look``).
            openings[doors[0]]["look"] = look
    for sid, s in spaces.items():
        s["label"] = _SPACE_LABEL_ONE if len(spaces) == 1 else f"outside the door of {zones[s['via_zone']]['label']} (not modelled)"
    reach = _declared_reach(declared, zones)
    return {"roomless": False, "roomId": room.get("roomId"), "zones": zones, "labels": labels, "spaces": spaces,
            "openings": openings, "aliases": aliases, "findings": findings, **({"reach": reach} if reach else {})}


def _declared_reach(declared: dict[str, Any], zones: dict[str, Any]) -> dict[str, list[str]]:
    """``{object's zone: [zones it can be picked up from]}``, as the zones declare it. Never inferred: only exact IDs of
    other zones of this room count. Anything else (a space beyond a door, a label, an unknown or malformed entry) is left
    out, so it grants nothing."""
    out = {}
    for zid, listed in declared.items():
        named = dict.fromkeys(x for x in listed if isinstance(x, str)) if isinstance(listed, list) else {}
        known = [x for x in named if x in zones and x != zid]
        if known:
            out[zid] = known
    return out


# --- SA-P2: the constrained payload's room (spec §3.4) --------------------------------------------------------------
OPENING_STATES = ("closed", "ajar", "open")  # spec §3.4's order; the same positions as POSITIONS (SA-D5)


def room_context_v2(room: dict[str, Any] | None) -> dict[str, Any] | None:
    """SA-P2 (spec §3.4; design §6.5.1, AM-3): today's ``room_context``, exactly as ``rc3_scene_state.room_context``
    builds it, plus the engine-derived ``adjacent`` spaces and their ``openings`` (SA-D1, SA-D2, SA-D5).

    Built only from ``derive_room``: a space exists only for a boundary zone with no connection and a door anchor, and
    its label is the engine's own, never a corridor or hallway (SA-D11 T3). Nothing is guessed, inferred or mapped.
    Pure: no I/O; the input room is never changed and the result shares nothing with it. ``None`` for a scene with no
    Bible room, as today. Not wired into staging: that comes with the v4 prompt (SA-P3)."""
    base = _room_context_v1(room)
    if base is None:
        return None
    geo = derive_room(room)
    adjacent = [{"space_id": sid, "via_zone": space["via_zone"], "opening_id": space["opening_id"],
                 "label": space["label"], "modelled": space["modelled"]} for sid, space in geo["spaces"].items()]
    openings = [{"opening_id": oid, "between": list(opening["between"]), "states": list(OPENING_STATES)}
                for oid, opening in geo["openings"].items()]
    return {**copy.deepcopy(base), "adjacent": adjacent, "openings": openings}


def _is_v2_state(state: Any) -> bool:
    """A v2 state (an effective exit, or ``from_v1_state``'s output) carries ``prov`` and typed condition lists; a v1
    state (``rc3_scene_graph.end_state``, staging's own claim) has neither."""
    return isinstance(state, dict) and isinstance(state.get("prov"), dict) and \
        all(isinstance(c, dict) and "conditions" in c for c in (state.get("characters") or {}).values())


def _payload_part(part: dict[str, Any]) -> dict[str, Any]:
    """A condition part in the reply's entry vocabulary: ``text``, ``kind`` and ``until`` (None unless temporary)."""
    kind = part.get("kind")
    return {"text": part.get("text"), "kind": kind,
            "until": (part.get("until") or "time_skip") if kind == "temporary" else None}


def _description(prop: dict[str, Any]) -> dict[str, Any]:
    """U2-O1 option C (v4.2): a prop's ``description`` from the verified state, for the payload, when it has one (an
    empty or blank one is left out, as ``_keep_descriptions`` treats it as no earlier text). Never for an opening."""
    text = prop.get("description")
    return {"description": text} if isinstance(text, str) and text.strip() else {}


def initial_state_v2(effective_exit: dict[str, Any] | None, release: str, room: dict[str, Any] | None,
                     geo: dict[str, Any] | None = None) -> dict[str, Any]:
    """SA-P4 (spec §6 P4-A): the ``initial_state`` of the next v4 staging call, from the previous scene's **verified**
    effective exit (``evaluate_scene(...)["effectiveExit"]``), never from staging's own end state. ``room`` is the next
    scene's Bible room (``rooms_by_place`` entry), or None.

    The reply's entry vocabulary, so staging can copy it into ``entry``: each present character's ``outfit``, typed
    ``conditions`` and ``carrying`` (``prop_id`` and ``carry``); with release ``none`` also ``zone``, ``space`` and
    ``side`` (with a room), ``posture``, ``movement``, ``facing`` and ``interaction``. ``objects``: every opening's
    ``state`` and ``blocked_by``; with release ``none`` every prop's ``zone``, ``holder``, ``carry`` and
    ``contained_in``; with release ``positions`` every prop's ID, holder and carry, and ``contained_in`` (owner decision
    Q10: a loose prop's zone is dropped, as in v1; containment is kept). Every prop entry and every carried item also
    has the prop's non-empty ``description`` (U2-O1 option C, v4.2), from the same verified state; openings never do.
    A temporary part ``until: time_skip`` ends at a released start, as the engine's entry composition ends it. With a
    room, an ID the room does not have (a zone, a space or an opening) is never passed on: nothing unmapped or
    unverified reaches the payload.

    ``geo``: the room as ``derive_room`` gave it, in place of ``room``: a stored scene keeps only that (stage 4B)."""
    if release == "all" or not effective_exit:
        return {"release": "all", "characters": [], "objects": []}
    if release in EPISODE_MODES:
        return _episode_initial_state(effective_exit, release, room)
    if release not in ("none", "positions"):
        raise ValueError(f"unknown release {release!r}")
    if not _is_v2_state(effective_exit):
        raise TypeError("initial_state_v2 takes a v2 state (the verified effective exit), not a v1 state")
    state = effective_exit
    geo = derive_room(room) if geo is None else geo
    roomed = not geo["roomless"]

    def placed(zone: Any) -> Any:
        if zone is None or not roomed:
            return zone
        return zone if zone in geo["zones"] or zone in geo["spaces"] else None

    characters = []
    for cid, c in sorted(state["characters"].items()):
        if not c.get("present"):
            continue
        parts = [p for p in c.get("conditions") or []
                 if release == "none" or not (p.get("kind") == "temporary" and p.get("until", "time_skip") == "time_skip")]
        item: dict[str, Any] = {
            "entity_id": cid, "outfit": c.get("outfit") or "", "conditions": [_payload_part(p) for p in parts],
            "carrying": [{"prop_id": pid, **_description(state["props"][pid]),
                          "carry": state["props"][pid].get("carry") or "hand"} for pid in carried_by(state, cid)],
        }
        if release == "none":
            zone = placed(c.get("zone"))
            item["zone"] = zone
            if roomed and zone is not None:
                item["space"], item["side"] = space_of(geo, zone), side_of(geo, zone)
            item.update(posture=c.get("posture") or "standing", movement=c.get("movement") or "stationary",
                        facing=c.get("facing") or "")
            if c.get("interaction"):
                item["interaction"] = copy.deepcopy(c["interaction"])
            if c.get(_first.DOORWAY) and zone is not None and (not roomed or c[_first.DOORWAY] in geo["openings"]):
                item[_first.DOORWAY] = c[_first.DOORWAY]
        characters.append(item)
    objects: list[dict[str, Any]] = []
    for oid, o in sorted(state["openings"].items()):
        if roomed and oid not in geo["openings"]:
            continue
        objects.append({"object_id": oid, "state": o.get("position") or "closed", "blocked_by": o.get("blockedBy")})
    for pid, p in sorted(state["props"].items()):
        held = bool(p.get("holder"))
        if release == "none":
            objects.append({"object_id": pid, **_description(p),
                            "zone": None if held or p.get("contained_in") else placed(p.get("zone")),
                            "holder": p.get("holder"), "carry": (p.get("carry") or "hand") if held else None,
                            "contained_in": p.get("contained_in")})
        elif held:
            objects.append({"object_id": pid, **_description(p), "holder": p["holder"], "carry": p.get("carry") or "hand"})
        elif p.get("contained_in"):
            objects.append({"object_id": pid, **_description(p), "contained_in": p["contained_in"]})
        else:
            # Q10: a loose prop's zone is released with the positions; its ID stays, because the entry composition
            # treats an inherited prop missing from the entry as a departure at every release but "all".
            objects.append({"object_id": pid, **_description(p)})
    # PV12b-F1: on a return, the props this place is known to hold again (``boundary_state``): listed by ID and
    # description, last, never demanded by the entry composition. No such key: nothing is added.
    objects.extend({"object_id": pid, **_description(p)} for pid, p in sorted((state.get(KNOWN_HERE) or {}).items()))
    alight = [x for x in _first.alight(state, state.get(_first.FIRES) or {})
              if x in (_first.PLACE, *state["props"]) or placed(x)] if release == "none" else []
    return {"release": release, "characters": characters, "objects": objects, **({_first.BURNING: alight} if alight else {})}


def constrained_for_v4(rooms: dict[str, dict[str, Any]]) -> Any:
    """SA-P3/SA-P4: each scene's v4 constrained inputs, ``{room_context, initial_state}``, for the opt-in v4 bundle
    (``staging_bundle(..., constrained_v4=True)``): ``room_context_v2`` and ``initial_state_v2``.

    ``previous`` is the chain's state: within the chain (``last`` given) it must be the previous scene's verified
    effective exit, and a v1 state (staging's own end state) is refused (``TypeError``). At the start of an episode it
    is None (release ``all``) or the verified episode opening (SA-P4 P4-F.c-2b, QFC-16): ``{"exit", "release",
    "idMap"}``, the inputs of ``episode_opening_state``, recomputed here; its payload is the episode mode's
    (``_episode_initial_state``). Anything else, the W0 summary or a v1 end state included, is refused (``TypeError``):
    an episode never starts from an unverified state. The same opening is ``evaluate_scene``'s ``episodeOpening``. Pure;
    nothing in the direction job calls it before SA-P4's staging integration."""

    def build(scene: dict[str, Any], previous: dict[str, Any] | None, last: dict[str, Any] | None,
              timeline: str) -> dict[str, Any]:
        room = rooms.get(scene.get("location_ref"))
        if last is not None:
            release = _staging_release(last, scene, timeline, timeline)
            if previous is not None and not _is_v2_state(previous):
                raise TypeError("the v4 chain takes the previous scene's verified effective exit, not a staging end state")
            return {"room_context": room_context_v2(room), "initial_state": initial_state_v2(previous, release, room)}
        if previous is None:
            return {"room_context": room_context_v2(room), "initial_state": initial_state_v2(None, "all", room)}
        # SA-P4 P4-F.c-2b (QFC-16): an episode's first scene takes only the verified episode opening, recomputed here
        # (the exit, decide()'s evidence and the ID map are re-checked); never a previous end state.
        if not isinstance(previous, dict) or set(previous) != {"exit", "release", "idMap"}:
            raise TypeError("an episode's first scene takes the verified episode opening ({exit, release, idMap}), "
                            "not the previous episode's end state")
        opening = episode_opening_state(previous["exit"], previous["release"], previous["idMap"])
        mode = "all" if opening["release"] == "all" else f"episode_{opening['release']}"
        return {"room_context": room_context_v2(room), "initial_state": initial_state_v2(opening["state"], mode, room)}

    return build


def _scene_geo(room: dict[str, Any], graph: dict[str, Any]) -> dict[str, Any]:
    """Zones and openings this scene may use: the room's (with a room), or the scene's own geography (roomless)."""
    if not room["roomless"]:
        return room
    scene = sg._scene(graph)
    zones = {zid: {"label": (z or {}).get("description"), "boundary": False, "connection": None, "anchors": []}
             for zid, z in sg._zones(scene).items()}
    openings = {oid: {"between": list((o or {}).get("between") or []), "name": (o or {}).get("description")}
                for oid, o in sg._openings(scene).items()}
    return {**room, "zones": zones, "openings": openings}


def resolve_zone(geo: dict[str, Any], value: Any) -> tuple[str | None, str | None]:
    """``(zone or space id, None)`` or ``(None, code)``. Never guesses: exact IDs, the E5 alias and exact labels only.
    The door object is never a zone (D2): ``UNKNOWN_ZONE``."""
    if value is None:
        return None, None
    if value in geo["zones"] or value in geo["spaces"]:
        return value, None
    if value in geo.get("aliases", {}):
        return geo["aliases"][value], None
    if str(value).strip() in geo.get("labels", {}):
        return geo["labels"][str(value).strip()], None
    if value in geo["openings"]:
        return None, "UNKNOWN_ZONE"
    return None, ("UNKNOWN_ZONE" if geo["roomless"] else "ZONE_UNMAPPED")


def resolve_opening(geo: dict[str, Any], value: Any) -> tuple[str | None, str | None]:
    if value in geo["openings"]:
        return value, None
    for oid, o in geo["openings"].items():
        if value and o.get("name") and str(value).strip().lower() == str(o["name"]).strip().lower():
            return oid, None
    return None, ("UNKNOWN_OPENING" if geo["roomless"] else "OPENING_UNMAPPED")


def space_of(geo: dict[str, Any], zone: str | None) -> str | None:
    if zone is None:
        return None
    return zone if zone in geo["spaces"] else "room"


def side_of(geo: dict[str, Any], zone: str | None) -> str | None:
    space = space_of(geo, zone)
    return None if space is None else ("interior" if space == "room" else "exterior")


# --- findings, items and provenance ---------------------------------------------------------------------------


def _finding(rule: str, scene: Any, shot: Any, index: Any, *, entity: Any = None, attribute: str | None = None,
             message: str = "", evidence: dict[str, Any] | None = None, level: str | None = None) -> dict[str, Any]:
    return {"rule": rule, "level": level or ("integrity" if rule in _GATING else "record"), "scene": scene,
            "shot": shot, "eventIndex": index, "entity": entity, "attribute": attribute, "message": message,
            "evidence": evidence or {}}


def _item_id(scene: Any, key: Any) -> str:
    return hashlib.sha1(f"{scene}|{json.dumps(key, sort_keys=True, ensure_ascii=False, default=str)}".encode()).hexdigest()[:16]


def _canon(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)


def _prov(state: dict[str, Any], key: str, provenance: str, **evidence: Any) -> None:
    state["prov"][key] = {"provenance": provenance, "evidence": {k: v for k, v in evidence.items() if v is not None}}


def _accept_prov(state: dict[str, Any], key: str, answer: dict[str, Any] | None, provenance: str,
                 **evidence: Any) -> None:
    """The provenance of a value an accepted answer applied. The owner's answer: ``provenance`` with ``evidence``,
    exactly as before. An answer a demotion made (P4-E E3a, Q11): "demoted" with the demotion's answer ID and the item,
    never "owner" and never an owner_instruction reason."""
    if (answer or {}).get("mechanism") == DEMOTION_MECHANISM:
        _prov(state, key, DEMOTED, answerId=(answer or {}).get("answerId"), item=evidence.get("item"))
    else:
        _prov(state, key, provenance, **evidence)


# --- entry parsing -------------------------------------------------------------------------------------------


def _norm_posture(posture: Any, movement: Any = None) -> tuple[str, str]:
    """D6: legacy ``walking``/``running`` postures become ``standing`` plus that movement."""
    posture = str(posture or "standing")
    if posture in ("walking", "running"):
        return "standing", posture
    return (posture if posture in POSTURES else "standing"), (movement if movement in MOVEMENTS else "stationary")


def _parse_conditions(c: dict[str, Any], legacy: bool) -> tuple[list[dict[str, Any]], list[tuple[str, str]]]:
    """``(parts, problems)``. A stamped entry writes typed parts; a legacy string is one untyped part (audit only)."""
    parts, problems = [], []
    raw = c.get("conditions")
    if raw is None:
        text = str(c.get("condition") or "").strip()
        if text and not sg.is_neutral_condition(text):
            parts.append({"text": text, "kind": None})
            if not legacy:
                problems.append(("CONDITION_KIND_MISSING", text))
        return parts, problems
    for part in raw or []:
        text = str((part or {}).get("text") or "").strip()
        kind = (part or {}).get("kind")
        if not text:
            continue
        if kind not in CONDITION_KINDS:
            problems.append(("CONDITION_KIND_MISSING" if kind is None else "CONDITION_KIND_INVALID", text))
            continue
        item = {"text": text, "kind": kind}
        if kind == "temporary":
            item["until"] = part.get("until") if part.get("until") in UNTIL else "time_skip"
        if kind == "physical" and part.get(_first.TOLD_IN):
            item[_first.TOLD_IN] = part[_first.TOLD_IN]
        parts.append(item)
    return parts, problems


def parse_entry(graph: dict[str, Any], geo: dict[str, Any], legacy: bool = False) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The staged entry as a v2 state, and the entry's own problems (unmapped IDs, conflicts, untyped conditions)."""
    scene_id = sg._scene(graph).get("scene_id")
    entry = sg._scene(graph).get("entry") or {}
    state = {"characters": {}, "props": {}, "openings": {}, "place": {"condition": entry.get("place_condition") or ""},
             "prov": {}}
    problems: list[dict[str, Any]] = []
    holding: dict[str, list[str]] = {}
    for c in entry.get("characters") or []:
        cid = c.get("entity_id")
        posture, movement = _norm_posture(c.get("posture"), c.get("movement"))
        zone, code = resolve_zone(geo, c.get("zone")) if c.get("present") else (None, None)
        if code:
            problems.append(_finding(code, scene_id, None, None, entity=cid, attribute="zone",
                                     message=f"{cid} starts in {c.get('zone')!r}", evidence={"staged": c.get("zone")}))
        parts, bad = _parse_conditions(c, legacy)
        for rule, text in bad:
            problems.append(_finding(rule, scene_id, None, None, entity=cid, attribute="condition", message=text,
                                     level="integrity" if rule == "CONDITION_KIND_MISSING" else "record"))
        state["characters"][cid] = {
            "name": c.get("name") or "", "present": bool(c.get("present")), "zone": zone,
            "stagedZone": c.get("zone") if code else None, "posture": posture, "movement": movement,
            "facing": c.get("facing") or "", "interaction": c.get("interaction") or None,
            "outfit": c.get("outfit") or "", "outfitChanged": False, "conditions": parts, "appearance": None,
        }
        if c.get(_first.DOORWAY):  # checked against the doors as the first picture has them (``_in_doorways``)
            state["characters"][cid][_first.DOORWAY] = resolve_opening(geo, c[_first.DOORWAY])[0] or c[_first.DOORWAY]
        holding[cid] = list(c.get("holding") or [])
    for p in entry.get("props") or []:
        pid = p.get("prop_id")
        zone, code = resolve_zone(geo, p.get("zone")) if p.get("zone") is not None else (None, None)
        if code:
            problems.append(_finding(code, scene_id, None, None, entity=pid, attribute="zone",
                                     message=f"{pid} is in {p.get('zone')!r}", evidence={"staged": p.get("zone")}))
        carry = p.get("carry")
        state["props"][pid] = {"description": p.get("description") or "", "holder": p.get("holder"),
                               "carry": (carry if carry in CARRY else ("hand" if p.get("holder") else None)),
                               "contained_in": p.get("contained_in"), "zone": zone,
                               "condition": p.get("condition") or ""}
    for cid, pids in holding.items():
        for pid in pids:
            prop = state["props"].get(pid)
            if prop is None:
                problems.append(_finding("UNKNOWN_ENTITY", scene_id, None, None, entity=cid,
                                         message=f"{cid} holds unknown prop {pid!r}"))
            elif prop["holder"] and prop["holder"] != cid:
                problems.append(_finding("HOLDER_CONFLICT", scene_id, None, None, entity=pid,
                                         message=f"{pid} is held by {prop['holder']} and {cid}"))
            elif not prop["holder"]:
                prop["holder"], prop["carry"] = cid, prop["carry"] or "hand"
    for pid, p in state["props"].items():
        if p["holder"] and p["holder"] not in state["characters"]:
            problems.append(_finding("UNKNOWN_ENTITY", scene_id, None, None, entity=pid,
                                     message=f"{pid} is held by unknown {p['holder']!r}"))
        if p["holder"] and p["contained_in"]:
            # D7 condition 1: a contained item has no holder.
            problems.append(_finding("HOLDER_CONFLICT", scene_id, None, None, entity=pid,
                                     message=f"{pid} is both held and inside {p['contained_in']}"))
            p["holder"], p["carry"] = None, None
        if p["contained_in"] and p["contained_in"] not in state["props"]:
            problems.append(_finding("UNKNOWN_ENTITY", scene_id, None, None, entity=pid,
                                     message=f"{pid} is inside unknown {p['contained_in']!r}"))
    for o in entry.get("openings") or []:
        oid, code = resolve_opening(geo, o.get("opening_id"))
        if code:
            problems.append(_finding(code, scene_id, None, None, entity=o.get("opening_id"),
                                     message=f"unknown opening {o.get('opening_id')!r} at entry"))
            continue
        position = o.get("state") if o.get("state") in POSITIONS else "closed"
        state["openings"][oid] = {"position": position, "blockedBy": o.get("blocked_by")}
    for oid in geo["openings"]:
        # Not staged at entry: closed by default, but never a departure from an inherited state (compose_entry).
        state["openings"].setdefault(oid, {"position": "closed", "blockedBy": None, "_default": True})
    if isinstance(entry.get(_first.BURNING), list):
        for rule, x, message in _first.fires_at_start(state, entry[_first.BURNING], _areas(geo)):
            problems.append(_finding(rule, scene_id, None, None, entity=x, attribute=_first.BURNING, message=message))
    return state, problems


# --- derived reads --------------------------------------------------------------------------------------------


def outermost(state: dict[str, Any], pid: str) -> str:
    seen = set()
    while state["props"].get(pid, {}).get("contained_in") and pid not in seen:
        seen.add(pid)
        pid = state["props"][pid]["contained_in"]
    return pid


def prop_location(state: dict[str, Any], pid: str) -> dict[str, Any]:
    """Where a prop is, derived (H4, A4): a carried prop is with its holder; a contained one with its outermost
    container; otherwise its own zone."""
    top = state["props"].get(outermost(state, pid)) or {}
    if top.get("holder"):
        holder = state["characters"].get(top["holder"]) or {}
        return {"holder": top["holder"], "zone": holder.get("zone")}
    return {"holder": None, "zone": top.get("zone")}


def carried_by(state: dict[str, Any], cid: str) -> list[str]:
    return sorted(pid for pid, p in state["props"].items() if p.get("holder") == cid)


def _adjacent(state: dict[str, Any], geo: dict[str, Any], a: str, b: str) -> bool:
    """Contact across spaces only through an open opening between them; within a space no rule is imposed."""
    za, zb = (state["characters"].get(a) or {}).get("zone"), (state["characters"].get(b) or {}).get("zone")
    if za is None or zb is None:
        return True
    sa, sb = space_of(geo, za), space_of(geo, zb)
    if sa == sb:
        return True
    for oid, o in geo["openings"].items():
        between = set(o.get("between") or [])
        sides = {space_of(geo, x) for x in between}
        if {sa, sb} <= sides and state["openings"].get(oid, {}).get("position") == "open":
            return True
    return False


def _next_to_opening(geo: dict[str, Any], zone: str | None, oid: str) -> bool:
    between = (geo["openings"].get(oid) or {}).get("between") or []
    return not between or zone in between


# --- the walk -------------------------------------------------------------------------------------------------


class _Ctx:
    def __init__(self, scene_id: str, geo: dict[str, Any], beats: list[dict[str, Any]] | None, release: str,
                 answers: dict[str, dict[str, Any]], previous_camera: dict[str, Any] | None, legacy: bool):
        self.scene_id = scene_id
        self.geo = geo
        self.beats = beats
        self.scene_refs = None if beats is None else {r for b in beats for r in b.get("source_refs") or []}
        self.release = release
        self.answers = answers
        self.previous_camera = previous_camera
        self.legacy = legacy
        self.findings: list[dict[str, Any]] = []
        self.items: dict[str, dict[str, Any]] = {}
        self.ends: list[dict[str, Any]] = []  # each shot's own end: after its last event, before the next cut's changes
        # PV12-F2b: the reply's refinement claims (``_refinement_claims``), or None (refinements off: never read); the
        # paragraphs that mention each script ID (``evaluate_scene(refinements=...)``); the same-person map; and the
        # anchors refined so far in this scene, by anchor, as (staged ID, part key, the source written).
        self.refinements: dict[str, dict[str, dict[str, Any]]] | None = None
        self.mentions: dict[str, Any] = {}
        self.people: dict[str, str] = {}
        self.refined: dict[str, tuple[Any, str, dict[str, Any]]] = {}
        self.injured: dict[Any, list[dict[str, Any]]] = {}  # ``rc3_first_picture.injured_here``
        self.on_the_move = False  # a door is ajar in a first picture (``walk``): that picture is not how the shot before it ends
        self.first_picture = False  # the reply has the fields of ``rc3_first_picture``: a finding may name them

    def answer(self, item_id: str) -> dict[str, Any] | None:
        return self.answers.get(item_id)

    def cited_beats(self, refs: list[str]) -> list[str]:
        if not self.beats:
            return []
        return [f"{b.get('beat_id')}: {b.get('text')}" for b in self.beats if set(b.get("source_refs") or []) & set(refs or [])]


def _sourced(ctx: _Ctx, event: dict[str, Any]) -> bool | None:
    """D10 S1: every ref is a paragraph of this scene's beats. None when the scene's beats are unknown."""
    if ctx.scene_refs is None:
        return None
    refs = event.get("source_refs") or []
    return bool(refs) and all(isinstance(r, str) and r in ctx.scene_refs for r in refs)


def _event_item(ctx: _Ctx, shot_id: Any, index: int, event: dict[str, Any], rules: list[str], *, staged: Any,
                inherited: Any, entity: Any, message: str) -> str:
    item_id = _item_id(ctx.scene_id, ["event", shot_id, index])
    item = ctx.items.setdefault(item_id, {
        "id": item_id, "scene": ctx.scene_id, "kind": "event", "shot": shot_id, "eventIndex": index,
        "entity": entity, "attribute": "event", "rules": [], "inherited": copy.deepcopy(inherited),
        "staged": copy.deepcopy(staged),
        "verb": event.get("verb"), "message": message,
        "evidence": {"stagingCitation": {"source_refs": list(event.get("source_refs") or []), "verified": False},
                     "citedBeats": ctx.cited_beats(event.get("source_refs") or [])},
    })
    for rule in rules:
        if rule not in item["rules"]:
            item["rules"].append(rule)
    return item_id


def _end_until_action(state: dict[str, Any], cid: str, shot_id: Any, index: int) -> None:
    c = state["characters"].get(cid)
    if not c:
        return
    kept = []
    for part in c["conditions"]:
        if part.get("kind") == "temporary" and part.get("until") == "action":
            _prov(state, f"c:{cid}:condition:{part['text']}", "condition_end", shot=shot_id, eventIndex=index,
                  rule="until_action")
            continue
        kept.append(part)
    c["conditions"] = kept


def _comes_in_by(ctx: _Ctx, event: dict[str, Any]) -> bool:
    """Whether somebody who is not in the scene opens the very door they come in by next (``rc3_first_picture.ARRIVES``): the
    zone they come into is beside it, and the text has them come in. Anything else somebody absent does is still not done."""
    then = event.get(_first.ARRIVES)
    if event.get("verb") != "open" or not isinstance(then, dict):
        return False
    oid, code = resolve_opening(ctx.geo, event.get("target"))
    zone, unknown = resolve_zone(ctx.geo, then.get("to"))
    return not code and not unknown and zone is not None and _next_to_opening(ctx.geo, zone, oid) and _sourced(ctx, then) is not False


def _apply_event(state: dict[str, Any], event: dict[str, Any], shot_id: Any, index: int, ctx: _Ctx,
                 shot_kind: str | None) -> dict[str, Any]:
    """One in-shot event. Returns the new state. An event that raises an integrity finding is not applied (D3),
    unless the owner accepted it (OD-1: provenance ``owner``)."""
    geo = ctx.geo
    verb, actor_id, target, to = event.get("verb"), event.get("actor"), event.get("target"), event.get("to")
    new = copy.deepcopy(state)
    errors: list[tuple[str, str]] = []

    def err(code: str, message: str) -> None:
        errors.append((code, message))

    actor = new["characters"].get(actor_id)
    known_world = verb in sg.WORLD_VERBS or verb in sg.ABILITY_VERBS or verb in sg.IDENTITY_VERBS
    # Nobody in the cast is told to do it (``rc3_first_picture.DOERS``): what it changes is checked, who does it cannot be.
    untold = bool(event.get(_first.UNTOLD)) and verb in _first.DONE_TO
    if verb == "reblock":
        err("REBLOCK_NOT_AT_CUT", "a reblock after another event in its shot (R1)")
    elif verb not in sg.VERBS and verb not in ("cross", "block", "unblock", "set_condition", _first.KNEEL):
        err("UNKNOWN_VERB", f"unknown verb {verb!r}")
    elif not known_world and not untold and actor is None:
        err("UNKNOWN_ENTITY", f"{verb}: unknown actor {actor_id!r}")
    elif not known_world and not untold and verb not in ("enter", "appear") and not actor["present"] and not _comes_in_by(ctx, event):
        err("ACTOR_ABSENT", f"{actor_id} cannot {verb}: not present")

    # D10 S1 (and S5 C4 for injure): this scene's paragraphs, or the change is not applied. E-1 (option A): S1 no
    # longer stops the walk, so an unsourced change also carries every physical rule it breaks (AM-9, M97, C-3).
    unsourced = not errors and (verb in S1_VERBS or verb == "injure") and _sourced(ctx, event) is False

    side_change = False
    if not errors:
        if untold and not known_world:
            _done_to(new, geo, event, shot_id, index, err)
        elif verb in ("enter", "appear"):
            if actor["present"]:
                err("ENTER_WHILE_PRESENT", f"{actor_id} {verb}s but is already present")
            else:
                zone, code = resolve_zone(geo, to) if to is not None else (None, None)
                if code:
                    err(code, f"{actor_id} {verb}s into {to!r}")
                else:
                    actor["present"], actor["zone"] = True, zone
                    _prov(new, f"c:{actor_id}:presence", "event", shot=shot_id, eventIndex=index, verb=verb,
                          source_refs=event.get("source_refs"))
        elif verb in ("exit", "disappear"):
            actor["present"], actor["zone"] = False, None
            actor["interaction"] = None
            if verb == "exit" and _first.FIRES in state:
                actor["posture"] = "standing"  # they went on their feet: who sat in an earlier shot does not come back sitting
                _prov(new, f"c:{actor_id}:posture", "event", shot=shot_id, eventIndex=index, verb=verb)
            _prov(new, f"c:{actor_id}:presence", "event", shot=shot_id, eventIndex=index, verb=verb,
                  source_refs=event.get("source_refs"))
        elif verb == "move":
            zone, code = resolve_zone(geo, to)
            if code or zone is None:
                # v1 too: a move to no zone, or to one the scene does not have, is UNKNOWN_ZONE.
                err(code or "UNKNOWN_ZONE", f"{actor_id} moves to {to!r}")
            elif space_of(geo, zone) != space_of(geo, actor["zone"]) and actor["zone"] is not None:
                err("SIDE_CHANGE_WITHOUT_CROSSING", f"{actor_id} moves from {actor['zone']} to {zone} without crossing")
            else:
                actor["zone"], actor["interaction"] = zone, None
                _prov(new, f"c:{actor_id}:zone", "event", shot=shot_id, eventIndex=index, verb=verb)
        elif verb == "cross":
            oid, code = resolve_opening(geo, target)
            if code:
                err(code, f"{actor_id} crosses {target!r}")
            else:
                between = geo["openings"][oid].get("between") or []
                position = new["openings"].get(oid, {}).get("position", "closed")
                here = actor["zone"]
                there = None
                if to is not None:
                    there, zcode = resolve_zone(geo, to)
                    if zcode:
                        err(zcode, f"{actor_id} crosses into {to!r}")
                elif here in between and len(between) == 2:
                    there = between[1] if between[0] == here else between[0]
                if not errors:
                    if position != "open":
                        err("DOOR_PASSAGE_CLOSED", f"{actor_id} crosses {oid} while it is {position} (CT04)")
                    elif between and (here not in between or there not in between or here == there):
                        err("OPENING_NOT_ADJACENT", f"{actor_id} crosses {oid} from {here} to {there}, not across it")
                    else:
                        side_change = space_of(geo, here) != space_of(geo, there)
                        actor["zone"], actor["interaction"] = there, None
                        _prov(new, f"c:{actor_id}:zone", "event", shot=shot_id, eventIndex=index, verb=verb,
                              source_refs=event.get("source_refs"))
        elif verb == "turn":
            actor["facing"] = target or to or actor["facing"]
            _prov(new, f"c:{actor_id}:facing", "event", shot=shot_id, eventIndex=index, verb=verb)
        elif verb == "fall" and not sg.is_fall(event.get("detail")):
            pass  # a collision, not a fall (v1's rule)
        elif verb in ("sit", "stand", "lie", "fall", _first.KNEEL):
            actor["posture"] = {"sit": "sitting", "stand": "standing", "lie": "lying", "fall": "fallen", _first.KNEEL: "kneeling"}[verb]
            actor["interaction"] = None
            _prov(new, f"c:{actor_id}:posture", "event", shot=shot_id, eventIndex=index, verb=verb)
        elif verb == "pick_up":
            _pick_up(new, geo, actor_id, target, event, err)
        elif verb == "put_down":
            _put_down(new, geo, actor_id, target, to, err)
            if event.get(_first.UNPLACED) and not errors:
                new["props"][target].update({"zone": None, _first.UNPLACED: True})  # let go; where it is, nobody said
        elif verb == "hand_over":
            prop = new["props"].get(target)
            receiver = new["characters"].get(to)
            if prop is None:
                err("UNKNOWN_ENTITY", f"{actor_id} hands over unknown {target!r}")
            elif prop.get("holder") != actor_id:
                err("NOT_HOLDING", f"{actor_id} hands over {target} without holding it")
            elif receiver is None:
                err("UNKNOWN_ENTITY", f"{actor_id} hands {target} to unknown {to!r}")
            elif not receiver["present"]:
                err("ACTOR_ABSENT", f"{actor_id} hands {target} to {to}, who is not present")
            elif not _adjacent(new, geo, actor_id, to):
                err("CONTACT_NOT_ADJACENT", f"{actor_id} hands {target} to {to} through a closed door")
            else:
                prop["holder"], prop["carry"] = to, "hand"
                _prov(new, f"p:{target}:holder", "event", shot=shot_id, eventIndex=index, verb=verb)
        elif verb in ("open", "close"):
            _open_close(new, geo, actor_id, verb, target, to, err)
        elif verb in ("block", "unblock"):
            _block(new, geo, actor_id, verb, target, err)
        elif verb == "change_outfit":
            if not event.get("source_refs"):
                err("OUTFIT_WITHOUT_SOURCE", f"{actor_id} changes outfit with no source paragraph")
            else:
                actor["outfit"], actor["outfitChanged"] = event.get("outfit") or actor["outfit"], True
                _prov(new, f"c:{actor_id}:outfit", "event", shot=shot_id, eventIndex=index, verb=verb,
                      source_refs=event.get("source_refs"))
        elif verb == "injure":
            who = new["characters"].get(target) or actor
            text = str(event.get("detail") or "").strip().rstrip(".") or "injured"
            who["conditions"] = [*who["conditions"], {"text": text, "kind": "physical",
                                                      "source": {"shot": shot_id, "source_refs": event.get("source_refs")}}]
        elif verb in ("hug", "push"):
            if target in new["characters"]:
                if not _adjacent(new, geo, actor_id, target):
                    err("CONTACT_NOT_ADJACENT", f"{actor_id} {verb}es {target} through a closed door")
            elif target not in new["props"] and target not in geo["openings"]:
                err("UNKNOWN_ENTITY", f"{actor_id} {verb}es unknown {target!r}")
        elif verb == "set_condition":
            _set_condition(new, ctx, actor_id, event, shot_id, index, err)
        elif known_world:
            _world(new, geo, event, verb, err)
        thing = new["props"].get(target) if isinstance(target, str) else None
        if (thing or {}).get(_first.UNPLACED) and any(thing.get(k) for k in ("holder", "zone", "contained_in")):
            del thing[_first.UNPLACED]  # it is somewhere again, and so may depart from there

    if unsourced:
        errors.insert(0, ("CHANGE_WITHOUT_SOURCE",
                          f"{verb} with no paragraph of this scene in source_refs {event.get('source_refs')!r}"))
    rules = [code for code, _ in errors]
    integrity = [r for r in rules if r in _GATING]
    if side_change:
        integrity.append("SIDE_CHANGE")
    if not integrity:
        for code, message in errors:
            ctx.findings.append(_finding(code, ctx.scene_id, shot_id, index, entity=actor_id, message=message))
        if untold:
            ctx.findings.append(_finding(_first.DOER_NOT_TOLD, ctx.scene_id, shot_id, index, entity=target, message=f"{verb} {target or 'the place'}: "
                                         + ("by somebody the text is said not to name" if actor_id == _first.UNKNOWN else "said to be no person's doing")))
            if verb == "pick_up":
                ctx.findings.append(_finding("PLACE_NOT_STATED", ctx.scene_id, shot_id, index, entity=target, message=f"{target}: where it is now is not told"))
        if actor_id in new["characters"] and verb not in OWN_VERBS_EXCLUDED and new["characters"][actor_id]["present"]:
            _end_until_action(new, actor_id, shot_id, index)
        return new
    # Rejected, routed or accepted (OD-1).
    staged_summary = {"verb": verb, "actor": actor_id, "target": target, "to": to}
    message = "; ".join(m for _, m in errors) or f"{actor_id} crosses between inside and outside (D10 S2)"
    item_id = _event_item(ctx, shot_id, index, event, integrity, staged=staged_summary, inherited=None,
                          entity=actor_id, message=message)
    for code in integrity:
        ctx.findings.append(_finding(code, ctx.scene_id, shot_id, index, entity=actor_id,
                                     message=message if code != "SIDE_CHANGE" else
                                     f"{actor_id} changes side by {verb} (D10 S2)", evidence={"item": item_id}))
    answer = ctx.answer(item_id)
    if answer and answer.get("answer") == "accept_staged" and not (set(integrity) & _NEVER_ACCEPTED):
        accepted = {"answerId": answer.get("answerId"), "item": item_id, "shot": shot_id, "eventIndex": index}
        if errors and not (unsourced and len(errors) == 1):
            # A rule raised inside the verb stopped the walk (OUTFIT_WITHOUT_SOURCE, say): the staged result is forced.
            new = _force_event(state, event, geo, shot_id, index)
            if verb == "change_outfit":
                _accept_prov(new, f"c:{actor_id}:outfit", answer, "owner", **accepted)
        else:
            # O-1 (option A): the walk's own result (E-1: it ran in full); the attribute provenance this event wrote is
            # the answer's, never "event" (AM-9, O1-Q3).
            for key, value in list(new["prov"].items()):
                evidence = value.get("evidence") or {}
                if value.get("provenance") == "event" and evidence.get("shot") == shot_id \
                        and evidence.get("eventIndex") == index:
                    _accept_prov(new, key, answer, "owner", **accepted)
        if actor_id in new["characters"] and verb not in OWN_VERBS_EXCLUDED and new["characters"][actor_id]["present"]:
            _end_until_action(new, actor_id, shot_id, index)  # O1-Q2: an accepted event is an action
        _accept_prov(new, f"event:{shot_id}:{index}", answer, "owner", answerId=answer.get("answerId"), item=item_id)
        return new
    return state


def _done_to(state: dict[str, Any], geo: dict[str, Any], event: dict[str, Any], shot_id: Any, index: int, err: Any) -> None:
    """A change to a thing, a door or a person's body by one of ``rc3_first_picture.DOERS``. Whoever or whatever does it is nowhere in the
    state, so nothing is asked of their place or their hands; the thing, the door and the person are checked as ever. What is taken is held
    by nobody here, and where it is now is not known, as of a thing put down nowhere."""
    verb, doer, target, to = event.get("verb"), event.get("actor"), event.get("target"), event.get("to")
    if verb in ("open", "close"):
        _open_close(state, geo, doer, verb, target, to, err)
        return
    if verb == "injure":
        who = state["characters"].get(target)
        if who is None:
            err("UNKNOWN_ENTITY", f"{verb} by {doer}: unknown character {target!r}")
            return
        text = str(event.get("detail") or "").strip().rstrip(".") or "injured"
        who["conditions"] = [*who["conditions"], {"text": text, "kind": "physical",
                                                  "source": {"shot": shot_id, "source_refs": event.get("source_refs")}}]
        return
    prop = state["props"].get(target)
    if prop is None:
        err("UNKNOWN_ENTITY", f"{verb} by {doer}: unknown {target!r}")
        return
    nowhere = {"holder": None, "carry": None, "contained_in": None, "zone": None}
    if verb == "hand_over":
        receiver = state["characters"].get(to)
        if receiver is None or not receiver["present"]:
            err("UNKNOWN_ENTITY" if receiver is None else "ACTOR_ABSENT", f"{target} comes to {to!r}, who is not {'known' if receiver is None else 'present'}")
            return
        if prop.get("holder") == to:
            err("HELD_BY_OTHER", f"{target} comes to {to}, who already has it")
            return
        prop.update({**nowhere, "holder": to, "carry": "hand"})
        _prov(state, f"p:{target}:holder", "event", shot=shot_id, eventIndex=index, verb=verb)
    elif verb == "pick_up" or to is None:
        prop.update({**nowhere, _first.UNPLACED: _first.TAKEN if verb == "pick_up" else True})
    elif to in state["props"]:
        if to == target or outermost(state, to) == target or _inside(state, to, target):
            err("CONTAINER_CYCLE", f"{target} cannot go inside {to}")
            return
        prop.update({**nowhere, "contained_in": to})
    else:
        zone, code = resolve_zone(geo, to)
        if code or zone is None:
            err(code or "UNKNOWN_ZONE", f"{target} comes to rest in {to!r}")
            return
        prop.update({**nowhere, "zone": zone})


def _force_event(state: dict[str, Any], event: dict[str, Any], geo: dict[str, Any], shot_id: Any, index: int) -> dict[str, Any]:
    """Apply an accepted event's result without the rule that rejected it (an unsourced but otherwise valid change).
    Only event kinds whose result is well defined are forced; the provenance is set by the caller. E-1 (option A):
    every rule of the event has run before this, so it is reached only when every rule the event breaks is acceptable
    (an impossible or unmapped change carries a ``NOT_ACCEPTABLE`` rule and is never forced). O-1 (option A): an
    accepted event whose walk ran in full keeps the walk's own result; this serves only a rule raised inside a verb
    that stopped the walk (``OUTFIT_WITHOUT_SOURCE`` is the one that applies anything)."""
    new = copy.deepcopy(state)
    verb, actor_id, target, to = event.get("verb"), event.get("actor"), event.get("target"), event.get("to")
    actor = new["characters"].get(actor_id) or {}
    if verb in ("enter", "appear"):
        zone, _ = resolve_zone(geo, to)
        actor.update(present=True, zone=zone)
    elif verb in ("exit", "disappear"):
        actor.update(present=False, zone=None, interaction=None)
    elif verb == "cross":
        zone, _ = resolve_zone(geo, to)
        actor.update(zone=zone, interaction=None)
    elif verb == "put_down":
        prop = new["props"].get(target)
        if prop is not None:
            if to in new["props"]:
                prop.update(holder=None, carry=None, contained_in=to, zone=None)
            else:
                zone, _ = resolve_zone(geo, to)
                prop.update(holder=None, carry=None, contained_in=None, zone=zone or actor.get("zone"))
    elif verb == "pick_up":
        prop = new["props"].get(target)
        if prop is not None:
            prop.update(holder=actor_id, carry=event.get("carry") if event.get("carry") in CARRY else "hand",
                        contained_in=None, zone=None)
    elif verb == "hand_over":
        prop = new["props"].get(target)
        if prop is not None:
            prop.update(holder=to, carry="hand")
    elif verb in ("open", "close", "block", "unblock"):
        oid, _ = resolve_opening(geo, target)
        if oid:
            o = new["openings"].setdefault(oid, {"position": "closed", "blockedBy": None})
            if verb == "open":
                o["position"] = to if to in ("open", "ajar") else "open"
            elif verb == "close":
                o["position"] = to if to in ("closed", "ajar") else "closed"
            elif verb == "block":
                o.update(position="ajar", blockedBy=actor_id)
            else:
                o["blockedBy"] = None
    elif verb == "injure":
        who = new["characters"].get(target) or actor
        text = str(event.get("detail") or "").strip().rstrip(".") or "injured"
        who["conditions"] = [*who.get("conditions", []), {"text": text, "kind": "physical",
                                                          "source": {"shot": shot_id, "owner": True}}]
    elif verb == "change_outfit":
        actor.update(outfit=event.get("outfit") or actor.get("outfit"), outfitChanged=True)
    return new


def _within_reach(geo: dict[str, Any], here: Any, there: Any) -> bool:
    """Whether what lies in zone ``there`` says it can be picked up from zone ``here`` (``_declared_reach``). Directional:
    ``there`` declares it. Not passed on: only what ``there`` itself lists."""
    return here in (geo.get("reach") or {}).get(there, ())


def _pick_up(state: dict[str, Any], geo: dict[str, Any], actor_id: str, target: Any, event: dict[str, Any], err: Any) -> None:
    prop = state["props"].get(target)
    actor = state["characters"][actor_id]
    carry = event.get("carry")
    if carry is not None and carry not in CARRY:
        err("CARRY_INVALID", f"{actor_id} picks up {target} with carry {carry!r}")
        return
    if prop is None:
        err("UNKNOWN_ENTITY", f"{actor_id} picks up unknown {target!r}")
        return
    if prop.get("holder") == actor_id:
        # P-08 (D9 H5): re-carry.
        new_carry = carry or prop.get("carry") or "hand"
        if new_carry == prop.get("carry"):
            return
        prop["carry"] = new_carry
        return
    if prop.get("holder"):
        err("HELD_BY_OTHER", f"{actor_id} picks up {target}, which {prop['holder']} holds")
        return
    where = prop_location(state, target)
    if prop.get("contained_in"):
        # D7 A4 and condition 2: taking it out needs the outermost container carried by the actor or in their zone. Owner
        # decision of 2026-11-25: or the container it is directly in stands in a zone that says it can be reached from
        # theirs. One level only: a container in reach gives no access to what is inside another container in it.
        direct = not (state["props"].get(prop["contained_in"]) or {}).get("contained_in")
        if not (where["holder"] == actor_id or (where["holder"] is None and (
                where["zone"] == actor["zone"] or (direct and _within_reach(geo, actor["zone"], where["zone"]))))):
            err("NOT_REACHABLE", f"{actor_id} takes {target} out of {prop['contained_in']}, which is out of reach")
            return
    elif where["zone"] is not None and actor["zone"] is not None and where["zone"] != actor["zone"] \
            and not _within_reach(geo, actor["zone"], where["zone"]):
        err("NOT_REACHABLE", f"{actor_id} in {actor['zone']} picks up {target}, which is in {where['zone']}")
        return
    prop.update(holder=actor_id, carry=carry or "hand", contained_in=None, zone=None)


def _put_down(state: dict[str, Any], geo: dict[str, Any], actor_id: str, target: Any, to: Any, err: Any) -> None:
    prop = state["props"].get(target)
    actor = state["characters"][actor_id]
    if prop is None:
        err("UNKNOWN_ENTITY", f"{actor_id} puts down unknown {target!r}")
        return
    if prop.get("holder") != actor_id:
        err("NOT_HOLDING", f"{actor_id} puts down {target} without holding it")
        return
    if to in state["props"]:
        if to == target or outermost(state, to) == target or _inside(state, to, target):
            err("CONTAINER_CYCLE", f"{target} cannot go inside {to}")
            return
        where = prop_location(state, to)
        if not (where["holder"] == actor_id or (where["holder"] is None and where["zone"] == actor["zone"])):
            err("NOT_REACHABLE", f"{actor_id} puts {target} into {to}, which is out of reach")
            return
        prop.update(holder=None, carry=None, contained_in=to, zone=None)
        return
    zone, code = resolve_zone(geo, to) if to is not None else (None, None)
    prop.update(holder=None, carry=None, contained_in=None, zone=zone if not code and zone else actor["zone"])


def _inside(state: dict[str, Any], pid: str, container: str) -> bool:
    seen = set()
    while pid and pid not in seen:
        seen.add(pid)
        parent = (state["props"].get(pid) or {}).get("contained_in")
        if parent == container:
            return True
        pid = parent
    return False


def _open_close(state: dict[str, Any], geo: dict[str, Any], actor_id: str, verb: str, target: Any, to: Any, err: Any) -> None:
    oid, code = resolve_opening(geo, target)
    if code:
        err(code, f"{actor_id} {verb}s {target!r}")
        return
    o = state["openings"].setdefault(oid, {"position": "closed", "blockedBy": None})
    # D5 V2-1: honour `to`; the default is unchanged (open → open, close → closed).
    desired = (to if to in ("open", "ajar") else "open") if verb == "open" else (to if to in ("closed", "ajar") else "closed")
    if verb == "close" and o.get("blockedBy") and desired == "closed":
        err("DOOR_BLOCKED", f"{actor_id} closes {oid}, which {o['blockedBy']} is blocking")
        return
    if o["position"] == desired:
        # D5 V2-2: ALREADY_* only when nothing changes.
        err("ALREADY_OPEN" if verb == "open" else "ALREADY_CLOSED", f"{actor_id} {verb}s {oid}, which is already {desired}")
        return
    o["position"] = desired


def _block(state: dict[str, Any], geo: dict[str, Any], actor_id: str, verb: str, target: Any, err: Any) -> None:
    oid, code = resolve_opening(geo, target)
    if code:
        err(code, f"{actor_id} {verb}s {target!r}")
        return
    o = state["openings"].setdefault(oid, {"position": "closed", "blockedBy": None})
    actor = state["characters"][actor_id]
    if verb == "block":
        if not _next_to_opening(geo, actor["zone"], oid):
            err("OPENING_NOT_ADJACENT", f"{actor_id} in {actor['zone']} is not at {oid}")
        elif o["position"] == "closed":
            err("BLOCK_CLOSED_DOOR", f"{actor_id} blocks {oid}, which is closed")
        else:
            # D2 condition 4, D5 V2-3: the door is held ajar; the character's position does not change.
            o.update(position="ajar", blockedBy=actor_id)
            actor["interaction"] = {"with": oid, "kind": "blocking"}
    else:
        if o.get("blockedBy") != actor_id:
            err("NOT_BLOCKING", f"{actor_id} unblocks {oid}, which they are not blocking")
        else:
            o["blockedBy"] = None
            actor["interaction"] = None


def _set_condition(state: dict[str, Any], ctx: _Ctx, actor_id: str, event: dict[str, Any], shot_id: Any, index: int,
                   err: Any) -> None:
    """S5 (P-07; the event's name is confirmed at P3): replaces the actor's temporary parts. Physical needs `injure`;
    permanent is never staged; an emotion is never a condition."""
    actor = state["characters"][actor_id]
    parts = []
    for part in event.get("conditions") or []:
        kind = (part or {}).get("kind", "temporary")
        if kind != "temporary":
            ctx.findings.append(_finding("CONDITION_KIND_INVALID", ctx.scene_id, shot_id, index, entity=actor_id,
                                         message=f"set_condition writes only temporary conditions, not {kind!r}"))
            continue
        text = str((part or {}).get("text") or "").strip()
        if text:
            parts.append({"text": text, "kind": "temporary",
                          "until": part.get("until") if part.get("until") in UNTIL else "time_skip"})
    if _sourced(ctx, event) is False:
        ctx.findings.append(_finding("CONDITION_WITHOUT_SOURCE", ctx.scene_id, shot_id, index, entity=actor_id,
                                     message="a temporary condition with no paragraph of this scene (recorded, S5)"))
    actor["conditions"] = [p for p in actor["conditions"] if p.get("kind") != "temporary"] + parts


def _areas(geo: dict[str, Any]) -> dict[str, Any]:
    """Every part of the place something can happen at: its zones and the spaces beside it."""
    return {**geo["zones"], **geo["spaces"]}


def _world(state: dict[str, Any], geo: dict[str, Any], event: dict[str, Any], verb: str, err: Any) -> None:
    target, actor_id, detail = event.get("target"), event.get("actor"), event.get("detail")
    if not event.get("source_refs"):
        err("WORLD_CHANGE_WITHOUT_SOURCE", f"{verb} with no source paragraph")
        return
    if verb in sg.ABILITY_VERBS or verb in sg.IDENTITY_VERBS:
        if not str(detail or "").strip():
            err("ABILITY_WITHOUT_ID" if verb in sg.ABILITY_VERBS else "IDENTITY_WITHOUT_ID", f"{verb} names nothing")
        return
    if verb in ("burn", "extinguish") and _first.FIRES in state:
        what = None if target == _first.PLACE else target if target in state["props"] else resolve_zone(geo, target)[0]
        if what is not None or target in (None, _first.PLACE):
            for rule, message in _first.fire(state, verb, what, detail, _areas(geo), lambda pid: prop_location(state, pid)["zone"]):
                err(rule, message)
            return
    if verb == "heal":
        who = state["characters"].get(target) or state["characters"].get(actor_id)
        if who is None:
            err("UNKNOWN_ENTITY", f"heal: unknown character {target or actor_id!r}")
            return
        # RC4 D8: a heal ends only the physical conditions it names: those whose text contains its detail
        # (case-insensitive), or with no detail the only one there is. A bare heal with several names none: it is
        # rejected (HEAL_TARGET_AMBIGUOUS) and ends nothing. Permanent and temporary conditions never end here.
        healed = str(detail or "").strip().lower()
        physical = [p for p in who["conditions"] if p.get("kind") == "physical"]
        if not healed and len(physical) > 1:
            err("HEAL_TARGET_AMBIGUOUS", f"heal: {target or actor_id} has {len(physical)} physical conditions and the "
                                         "heal names none of them")
            return
        ended = {id(p) for p in physical if not healed or healed in p["text"].lower()}
        if not ended:
            err("HEAL_WITHOUT_INJURY", f"heal: {target or actor_id} has no physical condition to heal")
            return
        who["conditions"] = [p for p in who["conditions"] if id(p) not in ended]
    elif verb == "change_hair":
        who = state["characters"].get(actor_id)
        if who is None:
            err("UNKNOWN_ENTITY", f"change_hair: unknown character {actor_id!r}")
        elif detail:
            who["appearance"] = str(detail).strip().rstrip(".")
    elif verb in sg._OBJECT_OR_PLACE and target in state["props"]:
        state["props"][target]["condition"] = sg._with_detail(sg._OBJECT_OR_PLACE[verb], detail)
        if verb == "destroy":
            state["props"][target].update(holder=None, carry=None)
        _first.changed(state, target, _areas(geo))
    elif target is None or target in geo["zones"]:
        base = sg._PLACE_ONLY.get(verb, sg._OBJECT_OR_PLACE.get(verb, ""))
        state["place"]["condition"] = sg._with_detail(base, detail) if base else ""
        _first.changed(state, None, _areas(geo))
    else:
        err("UNKNOWN_ENTITY", f"{verb}: unknown object or zone {target!r}")


def _camera_changed(before: dict[str, Any] | None, now: dict[str, Any] | None) -> bool:
    before, now = before or {}, now or {}
    return any(before.get(k) != now.get(k) for k in CAMERA_SETUP)


def _apply_reblock(state: dict[str, Any], event: dict[str, Any], shot: dict[str, Any], index: int, ctx: _Ctx,
                   shot_index: int, previous_camera: dict[str, Any] | None) -> dict[str, Any]:
    """D8 R1–R7: a reblock at the cut into its shot, scoped by its reason; a reblock that breaks a rule is not applied
    (unless the owner accepted its result, OD-1)."""
    shot_id, kind = shot.get("shot_id"), (shot.get("transition_in") or {}).get("kind")
    reason = event.get("reason")
    errors: list[str] = []
    if reason not in sg.REBLOCK_REASONS:
        errors.append("REBLOCK_WITHOUT_REASON")
    elif reason == "owner_instruction" and not event.get("_engine"):
        errors.append("REBLOCK_REASON_NOT_ALLOWED")
    if shot_index > 0 and kind == "continuous":
        errors.append("REBLOCK_NOT_AT_CUT")
    new = copy.deepcopy(state)
    changes = []
    for item in event.get("characters") or []:
        cid = item.get("entity_id")
        who = new["characters"].get(cid)
        if who is None:
            errors.append("UNKNOWN_ENTITY")
            continue
        if not who["present"]:
            errors.append("ACTOR_ABSENT")
            continue
        if {k for k, v in item.items() if v is not None} - REBLOCK_FIELDS:
            errors.append("REBLOCK_OUT_OF_SCOPE")
        posture, movement = _norm_posture(item.get("posture") or who["posture"], item.get("movement") or who["movement"])
        if item.get("posture") in ("walking", "running"):
            movement = item["posture"]
        zone = who["zone"]
        if item.get("zone") is not None:
            zone, code = resolve_zone(ctx.geo, item.get("zone"))
            if code:
                errors.append(code)
                zone = who["zone"]
            elif space_of(ctx.geo, zone) != space_of(ctx.geo, who["zone"]):
                errors.append("REBLOCK_CROSSES_SIDE")
        changes.append((cid, zone, posture, movement, item.get("facing")))
    for cid, zone, posture, movement, facing in changes:
        who = new["characters"][cid]
        moved = zone != who["zone"] or posture != who["posture"] or movement != who["movement"]
        if reason == "cut_new_setup" and moved:
            errors.append("REBLOCK_OUT_OF_SCOPE")
    if reason == "cut_new_setup" and not _camera_changed(previous_camera, shot.get("camera")):
        errors.append("REBLOCK_NO_SETUP_CHANGE")
    if reason == "story_beat" and _sourced(ctx, event) is not True and ctx.scene_refs is not None:
        errors.append("REBLOCK_UNSOURCED")
    if reason == "time_passes" and not (kind == "time_skip" or (shot_index == 0 and _base_release(ctx.release) != "none")):
        errors.append("REBLOCK_REASON_NOT_ALLOWED")
    errors = list(dict.fromkeys(errors))
    if not errors:
        for cid, zone, posture, movement, facing in changes:
            who = new["characters"][cid]
            who.update(zone=zone, posture=posture, movement=movement, interaction=None)
            if facing:
                who["facing"] = facing
            for attr in ("zone", "posture", "movement", "facing"):
                _prov(new, f"c:{cid}:{attr}", "reblock", shot=shot_id, reason=reason, eventIndex=index)
        return new
    item_id = _event_item(ctx, shot_id, index, event, errors, staged={"verb": "reblock", "reason": reason,
                          "characters": event.get("characters")}, inherited=None,
                          entity=[c.get("entity_id") for c in event.get("characters") or []],
                          message=f"reblock ({reason}) breaks {', '.join(errors)}")
    for code in errors:
        ctx.findings.append(_finding(code, ctx.scene_id, shot_id, index, message=f"reblock ({reason})",
                                     evidence={"item": item_id}))
    answer = ctx.answer(item_id)
    if answer and answer.get("answer") == "accept_staged" and not (set(errors) & NOT_ACCEPTABLE):
        for cid, zone, posture, movement, facing in changes:
            who = new["characters"][cid]
            crosses = space_of(ctx.geo, zone) != space_of(ctx.geo, who["zone"])
            who.update(zone=zone, posture=posture, movement=movement, interaction=None)
            if facing:
                who["facing"] = facing
            for attr in ("zone", "posture", "movement", "facing"):
                # OD-1: a positional acceptance is an engine-written owner_instruction reblock (D8 R4); crossing a side
                # is not something a reblock may carry, so it takes provenance "owner". A demotion: "demoted" (E3a).
                _accept_prov(new, f"c:{cid}:{attr}", answer, "owner" if crosses else "reblock",
                             reason=None if crosses else "owner_instruction", answerId=answer.get("answerId"),
                             item=item_id)
        return new
    return state


def _cut(state: dict[str, Any], shot: dict[str, Any], shot_index: int, ctx: _Ctx) -> dict[str, Any]:
    """What happens at the cut into a shot, before its first frame: movement ends at any cut that is not continuous
    (D6), and temporary conditions with ``until: time_skip`` end at a time skip (S5 C3)."""
    kind = (shot.get("transition_in") or {}).get("kind")
    new = copy.deepcopy(state)
    if shot_index > 0 and kind != "continuous":
        for cid, c in new["characters"].items():
            if c.get("movement", "stationary") != "stationary":
                c["movement"] = "stationary"
                _prov(new, f"c:{cid}:movement", "movement_end", shot=shot.get("shot_id"), cut=kind)
    if kind == "time_skip":
        for cid, c in new["characters"].items():
            kept = []
            for part in c["conditions"]:
                if part.get("kind") == "temporary" and part.get("until", "time_skip") == "time_skip":
                    _prov(new, f"c:{cid}:condition:{part['text']}", "condition_end", shot=shot.get("shot_id"), cut=kind)
                    continue
                kept.append(part)
            c["conditions"] = kept
    return new


def _cut_time_head(events: list[dict[str, Any]], kind: str | None) -> int:
    """How many leading events belong to the cut (D8 R1, R8): reblocks, a change_outfit opening a skip shot, and what has
    already happened in the first picture: as staging wrote it (``rc3_first_picture``), or a door the approved words have
    open there (``rc4_shot_agreement.AT_CUT``, never stored)."""
    n = 0
    for e in events:
        if e.get("verb") == "reblock" or (e.get("verb") == "change_outfit" and kind in SKIP_KINDS) or e.get("at_cut") is True:
            n += 1
        else:
            break
    return n


def _seen_at_start(state: dict[str, Any], shot: dict[str, Any]) -> dict[str, Any]:
    """The shot's start as the approved words have it: a door part open in the first picture, which the shot then opens
    (``rc4_shot_agreement.DOOR_AT_START``), and a thing that lies beside the person who takes it up only during the shot
    (``LAID_AT_START``); neither is ever stored. The walk itself goes on from ``state``, so only the first picture differs."""
    seen, laid = shot.get("door_at_start"), shot.get("laid_at_start")
    if isinstance(seen, dict) and seen:
        doors = {k: {**v, "position": seen[k]} if k in seen else v for k, v in (state.get("openings") or {}).items()}
        state = {**state, "openings": doors}
    if isinstance(laid, list) and laid:
        people = state.get("characters") or {}
        props = {k: {**v, "holder": None, "carry": None, "zone": (people.get(v["holder"]) or {}).get("zone")}
                 if k in laid and v.get("holder") else v for k, v in (state.get("props") or {}).items()}
        state = {**state, "props": props}
    return state


def _shut_apart(state: dict[str, Any], geo: dict[str, Any], one: dict[str, Any], two: dict[str, Any]) -> bool:
    """Whether every opening between the two people's zones is closed. ``_adjacent`` asks the room's spaces, which a place with
    no room of its own does not have."""
    between = [oid for oid, o in geo["openings"].items() if set(o.get("between") or []) == {one.get("zone"), two.get("zone")}]
    return one.get("zone") != two.get("zone") and bool(between) and all(
        (state["openings"].get(oid) or {}).get("position", "closed") == "closed" for oid in between)


def _touches(state: dict[str, Any], shot: dict[str, Any], ctx: _Ctx) -> dict[str, Any]:
    """The shot's first picture with who touches whom or what in it (``rc3_first_picture``: a state of that picture only, so
    the walk itself goes on without it). A contact that cannot be is left out and recorded."""
    kept = []
    for c in shot.get(_first.CONTACTS) or []:
        who, other = c["entity_id"], c["with"]
        people = [state["characters"].get(x) for x in (who, other)]
        why = None
        if people[0] is None or (people[1] is None and other not in state["props"] and other not in ctx.geo["openings"]):
            why = "one of them is unknown"
        elif who == other:
            why = "they are the same"
        elif not all(p["present"] for p in people if p is not None):
            why = "one of them is not present"
        elif people[1] is not None and (not _adjacent(state, ctx.geo, who, other) or _shut_apart(state, ctx.geo, *people)):
            why = "a closed door is between them"
        if why:
            ctx.findings.append(_finding("CONTACT_NOT_POSSIBLE", ctx.scene_id, shot.get("shot_id"), None, entity=who,
                                         attribute=_first.CONTACTS, message=f"{who} {c['how']} {other}: {why}"))
        else:
            kept.append(copy.deepcopy(c))
    return {**state, _first.CONTACTS: kept} if kept else state


def _in_doorways(state: dict[str, Any], ctx: _Ctx, shot_id: Any) -> dict[str, Any]:
    """The first picture of a scene, less every doorway its person cannot stand in there (recorded; their zone stays)."""
    if not _first.anyone(state):
        return state
    new = copy.deepcopy(state)
    for cid, c in new["characters"].items():
        oid = c.get(_first.DOORWAY)
        why = oid and _no_doorway(new, ctx, cid, oid)
        if why:
            c.pop(_first.DOORWAY)
            ctx.findings.append(_finding("DOORWAY_NOT_POSSIBLE", ctx.scene_id, shot_id, None, entity=cid,
                                         attribute=_first.DOORWAY, message=f"{cid} in the doorway of {oid!r}: {why}"))
    return new


def _no_doorway(state: dict[str, Any], ctx: _Ctx, cid: Any, oid: Any) -> str | None:
    if oid not in ctx.geo["openings"]:
        return "there is no such door"
    person = state["characters"][cid]
    return _first.not_there(state, person, oid, _next_to_opening(ctx.geo, person.get("zone"), oid))


def _apply(state: dict[str, Any], event: dict[str, Any], shot_id: Any, index: int, ctx: _Ctx, kind: str | None) -> dict[str, Any]:
    """``_apply_event``, then who stands in a doorway after it."""
    return _doorways_after(state, _apply_event(state, event, shot_id, index, ctx, kind), event, shot_id, index, ctx)


def _doorways_after(before: dict[str, Any], after: dict[str, Any], event: dict[str, Any], shot_id: Any, index: int,
                    ctx: _Ctx) -> dict[str, Any]:
    """An applied event ends a doorway (``rc3_first_picture.leave``) or, a move to one, begins it. A move into a doorway
    nobody can stand in is still the move, and is recorded. An event that was not applied changes nothing."""
    oid, actor = event.get(_first.DOORWAY), event.get("actor")
    if after is before or not (oid or _first.anyone(after)):
        return after
    _first.leave(before, after, event)
    if oid and event.get("verb") == "move" and actor in after["characters"]:
        why = _no_doorway(after, ctx, actor, oid)
        if why:
            ctx.findings.append(_finding("DOORWAY_NOT_POSSIBLE", ctx.scene_id, shot_id, index, entity=actor,
                                         attribute=_first.DOORWAY, message=f"{actor} in the doorway of {oid!r}: {why}"))
        else:
            after["characters"][actor][_first.DOORWAY] = oid
            _prov(after, f"c:{actor}:{_first.DOORWAY}", "event", shot=shot_id, eventIndex=index, verb="move")
    return after


def walk(graph: dict[str, Any], entry_state: dict[str, Any], ctx: _Ctx) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """``(states, exit)``: ``states[i]`` is the start of shot i (its first frame), after the cut-time items."""
    shots = sg._scene(graph).get("shots") or []
    state = entry_state if shots else _in_doorways(entry_state, ctx, None)
    states = []
    previous_camera = ctx.previous_camera
    for i, shot in enumerate(shots):
        kind = (shot.get("transition_in") or {}).get("kind")
        state = _cut(state, shot, i, ctx)
        events = shot.get("events") or []
        head = _cut_time_head(events, kind)
        for j in range(head):
            e = events[j]
            if e.get("verb") == "reblock":
                state = _doorways_after(state, _apply_reblock(state, e, shot, j, ctx, i, previous_camera), e,
                                        shot.get("shot_id"), j, ctx)
            else:
                state = _apply(state, e, shot.get("shot_id"), j, ctx, kind)
        if i == 0:
            state = _in_doorways(state, ctx, shot.get("shot_id"))
        start, moving, touched = state, {}, set()
        runs_on = kind == "continuous"  # its first picture is the last one of the shot before, where nothing had begun
        for j in range(head, len(events)):
            before, state = state, _apply(state, events[j], shot.get("shot_id"), j, ctx, kind)
            doors = {k for k, v in state["openings"].items() if v != before["openings"].get(k)}
            if _first.FIRES in start and not runs_on and events[j].get(_first.TIMING) == _first.UNDER_WAY and events[j].get("verb") in ("open", "close"):
                moving |= {k: {**(start["openings"].get(k) or {"blockedBy": None}), "position": "ajar"} for k in doors - touched - set(shot.get("door_at_start") or {})}
            touched |= doors
        start = _touches(_seen_at_start(start, shot), shot, ctx)
        if moving:  # a door on the move in the first picture is neither shut nor open; the walk goes on from what it was
            start, ctx.on_the_move = {**start, "openings": {**start["openings"], **moving}}, True
        states.append(start)
        for rule, j, who, message in _first.open_points(shot):
            ctx.findings.append(_finding(rule, ctx.scene_id, shot.get("shot_id"), j, entity=who, message=message))
        for f in _first.against_state(shot, states[-1], state):
            ctx.findings.append(_finding(f["rule"], ctx.scene_id, shot.get("shot_id"), None, entity=f["who"], attribute=f["attribute"],
                                         message=f["message"], evidence=copy.deepcopy(f["evidence"])))
        ctx.ends.append(state)
        previous_camera = shot.get("camera")
    return states, state


# --- entry composition (Diff) ---------------------------------------------------------------------------------


def _attr_item(ctx: _Ctx, entity: str, attribute: str, rules: list[str], inherited: Any, staged: Any,
               evidence: dict[str, Any] | None = None, kind: str = "departure") -> str:
    key = ["prop", entity] if kind == "prop" else ["character", entity, attribute]
    item_id = _item_id(ctx.scene_id, key)
    item = ctx.items.setdefault(item_id, {"id": item_id, "scene": ctx.scene_id, "kind": kind, "entity": entity,
                                          "attribute": attribute, "rules": [], "inherited": copy.deepcopy(inherited),
                                          "staged": copy.deepcopy(staged), "evidence": copy.deepcopy(evidence or {})})
    for rule in rules:
        if rule not in item["rules"]:
            item["rules"].append(rule)
    return item_id


def _accepted(ctx: _Ctx, item_id: str) -> dict[str, Any] | None:
    answer = ctx.answer(item_id)
    return answer if answer and answer.get("answer") == "accept_staged" else None


def _part_key(part: dict[str, Any]) -> str:
    return re.sub(r"\s+", " ", str(part.get("text") or "").strip().lower())


def compose_entry(inherited: dict[str, Any] | None, staged: dict[str, Any], ctx: _Ctx,
                  facts: dict[str, list[dict[str, Any]]] | None, first_shot: dict[str, Any] | None,
                  decision_continuous: bool, people: dict[str, str] | None = None) -> dict[str, Any]:
    """The effective entry (§4 of the proposal): the inherited effective exit, the release level and authorized
    changes. A staged departure on an integrity attribute is not applied; it is held for review with both values
    (D3), unless the owner accepted it (OD-1).

    An episode mode (``episode_none``, ``episode_positions``; QFC-16) is its base release restricted to the owner's
    episode-carry matrix: presence, zone, posture, facing and movement (``episode_none``; only presence with
    ``episode_positions``), temporary conditions and verified containment are compared as the base release compares
    them; outfit, interaction, held / worn / pocketed items, new props and doors are staging's, never compared. An
    omitted inherited contained item or container is recorded and kept off-screen (C-i); a contradicted containment
    is an integrity departure (C-ii).

    PV12-F2: ``people`` (``{script_id: person key}``, ``rc3_step3_people.same_person``) only widens where the evidence
    check finds a staged physical or permanent part (``_same_person_parts``); None or empty changes nothing."""
    release = ctx.release
    base = _base_release(release)
    carried = _EPISODE_CARRIED.get(release)
    effective = copy.deepcopy(staged)
    effective["prov"] = {}
    facts = facts or {}
    first_kind = ((first_shot or {}).get("transition_in") or {}).get("kind")
    # R6: the scene's first shot may authorize positional changes with cut-time reblocks; those are applied by the walk
    # on top of the effective entry, so the comparison target is the inherited value plus those reblocks.
    authorized = _first_shot_targets(inherited, first_shot, ctx) if inherited else {}
    for cid, c in effective["characters"].items():
        for attr in ("zone", "posture", "facing", "movement", "outfit", "presence", "interaction"):
            if carried is None:
                provenance = "release" if release != "none" or not inherited else "inherited"
            else:
                provenance = "inherited" if inherited and attr in carried else "release"
            _prov(effective, f"c:{cid}:{attr}", provenance)
        # Approved canon or ledger facts (S5 C4/C5): their parts are established, whatever staging wrote.
        for fact in facts.get(cid, []):
            if fact.get("kind") in ("physical", "permanent") and _part_key(fact) not in {_part_key(p) for p in c["conditions"]}:
                c["conditions"].append({"text": fact.get("text"), "kind": fact["kind"], "source": {"fact": fact.get("id")}})
        _check_new_conditions(cid, c, (inherited or {}).get("characters", {}).get(cid), ctx, facts,
                              _same_person_parts(cid, inherited, people))
    if not inherited or release == "all":
        return _finish_entry(effective)
    _carry_places(inherited, effective)
    for cid, before in inherited["characters"].items():
        now = effective["characters"].get(cid)
        if now is None:
            if before.get("present") and base == "none":
                # Staging forgot an inherited character: kept off-screen (a deterministic state repair).
                effective["characters"][cid] = copy.deepcopy(before)
                _prov(effective, f"c:{cid}:presence", "repaired", rule="inherited character kept")
            elif before.get("present") or base != "none":
                effective["characters"][cid] = copy.deepcopy(before)
            continue
        _compose_character(cid, before, now, effective, ctx, authorized.get(cid, {}), first_kind, decision_continuous)
    _compose_props(inherited, effective, ctx)
    if carried is not None:
        return _finish_entry(effective)  # rule 11: an episode opening's doors are staging's
    for oid, before in inherited["openings"].items():
        now = effective["openings"].get(oid)
        if now is not None and now.get("_default"):
            effective["openings"][oid] = copy.deepcopy(before)
    if release == "none":
        kept, begun = _first.carry_fires(inherited, effective, _areas(ctx.geo))
        for x, message in kept:
            ctx.findings.append(_finding("ENTRY_DEPARTURE", ctx.scene_id, None, None, entity=x, level="record",
                                         attribute=_first.BURNING, message=message))
        for x, message in begun:
            item_id = _attr_item(ctx, x, _first.BURNING, ["ENTRY_DEPARTURE"], False, True)
            ctx.findings.append(_finding("ENTRY_DEPARTURE", ctx.scene_id, None, None, entity=x, attribute=_first.BURNING,
                                         message=message, evidence={"item": item_id}))
            if not _accepted(ctx, item_id):
                _first.unlit(inherited, effective, x, _areas(ctx.geo))
        for oid, before in inherited["openings"].items():
            now = effective["openings"].get(oid)
            if now is not None and (now.get("position"), now.get("blockedBy")) != (before.get("position"), before.get("blockedBy")):
                item_id = _attr_item(ctx, oid, "opening", ["ENTRY_DEPARTURE"], before, now, kind="departure")
                ctx.findings.append(_finding("ENTRY_DEPARTURE", ctx.scene_id, None, None, entity=oid, attribute="opening",
                                             message=f"{oid} starts {now} but was left {before}", evidence={"item": item_id}))
                answer = _accepted(ctx, item_id)
                if not answer:
                    effective["openings"][oid] = copy.deepcopy(before)
                else:
                    _accept_prov(effective, f"o:{oid}", answer, "owner", item=item_id)
            elif now is None:
                effective["openings"][oid] = copy.deepcopy(before)
    return _finish_entry(effective)


def _carry_places(inherited: dict[str, Any], effective: dict[str, Any]) -> None:
    """PV12b-F1: what a crossed boundary left (``boundary_state``) goes on with the scene: ``elsewhere`` as inherited,
    and the ``knownHere`` props the entry did not stage (a staged one is an ordinary prop from now on). Neither key is
    written when it would be empty."""
    if inherited.get(ELSEWHERE):
        effective[ELSEWHERE] = copy.deepcopy(inherited[ELSEWHERE])
    known = {pid: copy.deepcopy(p) for pid, p in (inherited.get(KNOWN_HERE) or {}).items()
             if pid not in effective["props"]}
    if known:
        effective[KNOWN_HERE] = known


def _finish_entry(effective: dict[str, Any]) -> dict[str, Any]:
    """Drop the composition's working marks: rejected condition parts (never applied) and default openings."""
    for c in effective["characters"].values():
        c["conditions"] = [{k: v for k, v in p.items() if k != "_rejected"} for p in c.get("conditions") or []
                           if not p.get("_rejected")]
        c.pop("stagedZone", None)
    for o in effective["openings"].values():
        o.pop("_default", None)
    return effective


def _first_shot_targets(inherited: dict[str, Any], first_shot: dict[str, Any] | None, ctx: _Ctx) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for e in (first_shot or {}).get("events") or []:
        if e.get("verb") != "reblock":
            break
        for item in e.get("characters") or []:
            before = (inherited["characters"].get(item.get("entity_id")) or {})
            zone, _ = resolve_zone(ctx.geo, item.get("zone")) if item.get("zone") else (before.get("zone"), None)
            posture, movement = _norm_posture(item.get("posture") or before.get("posture"), item.get("movement"))
            out[item.get("entity_id")] = {"zone": zone, "posture": posture, "facing": item.get("facing") or before.get("facing")}
    return out


def _compose_character(cid: str, before: dict[str, Any], now: dict[str, Any], effective: dict[str, Any], ctx: _Ctx,
                       authorized: dict[str, Any], first_kind: str | None, decision_continuous: bool) -> None:
    release = ctx.release
    base = _base_release(release)
    episode = release in EPISODE_MODES  # QFC-16: interaction and outfit are staging's at an episode opening
    if base == "none":
        if bool(before.get("present")) != bool(now.get("present")):
            _depart(ctx, effective, cid, "presence", before.get("present"), now.get("present"),
                    apply=lambda: None, revert=lambda: now.update(present=before.get("present"), zone=before.get("zone")))
        if before.get("present") and now.get("present"):
            # Position: the inherited value, or the value a first-shot reblock authorizes (R6), is not a departure.
            for attr in ("zone", "posture"):
                unmapped = attr == "zone" and bool(now.get("stagedZone"))
                staged_value = now["stagedZone"] if unmapped else now.get(attr)
                if not unmapped and staged_value in (before.get(attr), authorized.get(attr)):
                    now[attr] = before.get(attr)
                    continue
                if unmapped:
                    # An unmapped zone: reported by the entry (ZONE_UNMAPPED); the inherited zone stays.
                    item_id = _attr_item(ctx, cid, "zone", ["ZONE_UNMAPPED", "ENTRY_DEPARTURE"], before.get("zone"),
                                         now["stagedZone"])
                    ctx.findings.append(_finding("ENTRY_DEPARTURE", ctx.scene_id, None, None, entity=cid, attribute="zone",
                                                 message=f"{cid} starts in unmapped {now['stagedZone']!r}",
                                                 evidence={"item": item_id}))
                    now["zone"] = before.get("zone")
                    continue
                rules = ["ENTRY_DEPARTURE"] + (["CT23"] if attr == "zone" else ["CT07"])
                if attr == "zone" and staged_value is not None and before.get("zone") is not None \
                        and space_of(ctx.geo, staged_value) != space_of(ctx.geo, before.get("zone")):
                    rules.append("SIDE_CHANGE")
                _depart(ctx, effective, cid, attr, before.get(attr), staged_value, rules=rules,
                        apply=lambda a=attr, v=staged_value: now.update({a: v}),
                        revert=lambda a=attr: now.update({a: before.get(a)}))
            # Interaction (D3 list).
            if not episode and (before.get("interaction") or None) != (now.get("interaction") or None):
                _depart(ctx, effective, cid, "interaction", before.get("interaction"), now.get("interaction"),
                        apply=lambda: None, revert=lambda: now.update(interaction=before.get("interaction")))
            # A doorway, record level as facing: the inherited one stays while its person does, a new one is recorded.
            if before.get(_first.DOORWAY) and not now.get(_first.DOORWAY) and now.get("zone") == before.get("zone"):
                now[_first.DOORWAY] = before[_first.DOORWAY]
            elif (now.get(_first.DOORWAY) or None) != (before.get(_first.DOORWAY) or None):
                ctx.findings.append(_finding("ENTRY_DEPARTURE", ctx.scene_id, None, None, entity=cid, level="record",
                                             attribute=_first.DOORWAY,
                                             message=f"{cid} doorway {before.get(_first.DOORWAY)!r} → {now.get(_first.DOORWAY)!r}"))
            # Facing and outfit are record level: staging's value applies, the change is recorded.
            for attr in ("facing",) if episode else ("facing", "outfit"):
                if (before.get(attr) or "") != (now.get(attr) or "") and now.get(attr):
                    ctx.findings.append(_finding("ENTRY_DEPARTURE", ctx.scene_id, None, None, entity=cid, attribute=attr,
                                                 message=f"{cid} {attr} {before.get(attr)!r} → {now.get(attr)!r}",
                                                 level="record"))
                elif not now.get(attr):
                    now[attr] = before.get(attr)
            if not episode:
                now["outfitChanged"] = before.get("outfitChanged", False) or now.get("outfitChanged", False)
    # Movement (D6 rule 3): inherited only into a continuous first shot of a continuous scene; otherwise it ends.
    if not (base == "none" and first_kind == "continuous" and decision_continuous):
        if before.get("movement", "stationary") != "stationary" and now.get("movement", "stationary") == before.get("movement"):
            now["movement"] = "stationary"
            _prov(effective, f"c:{cid}:movement", "movement_end", rule="scene boundary", cut=first_kind)
    _compose_conditions(cid, before, now, effective, ctx)


def _depart(ctx: _Ctx, effective: dict[str, Any], cid: str, attribute: str, inherited: Any, staged: Any, *,
            rules: list[str] | None = None, apply: Any, revert: Any) -> None:
    rules = rules or ["ENTRY_DEPARTURE"]
    item_id = _attr_item(ctx, cid, attribute, rules, inherited, staged)
    for rule in rules:
        if rule in INTEGRITY:
            ctx.findings.append(_finding(rule, ctx.scene_id, None, None, entity=cid, attribute=attribute,
                                         message=f"{cid} {attribute}: {inherited!r} inherited, {staged!r} staged",
                                         evidence={"item": item_id}))
    answer = _accepted(ctx, item_id)
    if answer is None:
        revert()
        return
    apply()
    positional = attribute in REBLOCK_ATTRIBUTES and "SIDE_CHANGE" not in rules
    _accept_prov(effective, f"c:{cid}:{attribute}", answer, "reblock" if positional else "owner",
                 reason="owner_instruction" if positional else None, answerId=answer.get("answerId"), item=item_id)


def _compose_conditions(cid: str, before: dict[str, Any], now: dict[str, Any], effective: dict[str, Any], ctx: _Ctx) -> None:
    release = _base_release(ctx.release)
    staged_keys = {_part_key(p): p for p in now["conditions"]}
    kept: list[dict[str, Any]] = []
    for part in before.get("conditions") or []:
        key = _part_key(part)
        kind = part.get("kind")
        if kind in ("physical", "permanent"):
            if key in staged_keys:
                staged_keys.pop(key)
                kept.append(part)
                continue
            # S5 C4/C8: a physical or permanent part dropped with no heal is a departure; it stays.
            item_id = _attr_item(ctx, cid, f"condition:{key}", ["ENTRY_DEPARTURE"], part, None)
            ctx.findings.append(_finding("ENTRY_DEPARTURE", ctx.scene_id, None, None, entity=cid, attribute="condition",
                                         message=f"{cid} no longer shows {part['text']!r} ({kind})",
                                         evidence={"item": item_id}))
            if _accepted(ctx, item_id) is None:
                kept.append(part)
            else:
                _prov(effective, f"c:{cid}:condition:{key}", "owner", item=item_id)
        elif kind == "temporary":
            if release != "none" and part.get("until", "time_skip") == "time_skip":
                _prov(effective, f"c:{cid}:condition:{key}", "condition_end", rule="released start")
                continue
            if key in staged_keys:
                staged_keys.pop(key)
                kept.append(part)
            elif release == "none":
                ctx.findings.append(_finding("ENTRY_DEPARTURE", ctx.scene_id, None, None, entity=cid,
                                             attribute="condition", level="record",
                                             message=f"{cid} temporary condition {part['text']!r} dropped (recorded)"))
        elif key in staged_keys:
            staged_keys.pop(key)
            kept.append(part)
    # Staged parts not inherited: temporary ones apply (recorded); physical and permanent ones were checked for
    # evidence by _check_new_conditions and are kept only if applied there.
    for key, part in staged_keys.items():
        if part.get("_rejected"):
            continue
        kept.append(part)
        if part.get("kind") == "temporary" and release == "none" and before.get("present"):
            ctx.findings.append(_finding("ENTRY_DEPARTURE", ctx.scene_id, None, None, entity=cid, attribute="condition",
                                         level="record", message=f"{cid} gains temporary {part['text']!r} (recorded)"))
    now["conditions"] = [{k: v for k, v in p.items() if k != "_rejected"} for p in kept]


def _same_person_parts(cid: str, inherited: dict[str, Any] | None,
                       people: dict[str, str] | None) -> list[dict[str, Any]]:
    """PV12-F2: the physical and permanent parts the inherited (verified) state holds under the other script IDs that
    the episode link attaches to the same Step 3 person record, at the same age, as ``cid`` (``people``: ``{script_id: person key}``). Never
    by name; never another ID's staged part. ``[]`` with no map, an ID the map does not hold, or no inherited state."""
    record = (people or {}).get(cid)
    if record is None or not inherited:
        return []
    return [part for other, c in (inherited.get("characters") or {}).items()
            if other != cid and people.get(other) == record
            for part in c.get("conditions") or [] if part.get("kind") in ("physical", "permanent")]


def _check_new_conditions(cid: str, c: dict[str, Any], before: dict[str, Any] | None, ctx: _Ctx,
                          facts: dict[str, list[dict[str, Any]]], linked: list[dict[str, Any]] | tuple[()] = ()) -> None:
    """S5 C4/C5: a staged physical part needs evidence (an event, the canon or an approved ledger fact); a staged
    permanent part needs the canon or an approved ledger fact. Without it the part is not applied and goes to review
    (accepting a permanent one needs an owner-origin ledger fact, OD-1 condition 3).

    PV12-F2: ``linked`` (``_same_person_parts``) are the same person's inherited physical and permanent parts under
    another state ID; a staged part with the same text is inherited, as under its own ID. Nothing is recorded here.

    PV12-F2b: with refinements on, a physical part that names, in ``refines``, an injury the verified chain gained by a
    sourced event and cites this scene's paragraphs (``_refined``) is evidenced; its ``source`` says so, and a record
    finding ``CONDITION_REFINED`` shows it.

    ``rc3_first_picture.TOLD_IN``: a physical part that cites paragraphs is evidenced as an ``injure`` event with them would be
    (``_sourced``), and recorded (``INJURY_TOLD``); not where such an event of this scene tells of it for the same person
    (``rc3_first_picture.tells``: the injury may not be there from the start), nor where the part claims a refinement that was refused."""
    inherited = [*((before or {}).get("conditions") or []), *linked]
    inherited_keys = {_part_key(p) for p in inherited}
    fact_keys = {_part_key(f) for f in facts.get(cid, [])}
    for part in c["conditions"]:
        kind, key, told = part.get("kind"), _part_key(part), part.pop(_first.TOLD_IN, None)
        if kind not in ("physical", "permanent") or key in inherited_keys or key in fact_keys or part.get("source"):
            continue
        refined = _refined(cid, part, inherited, ctx)
        if refined is not None:
            part["source"] = refined
            continue
        why, by_event = "", any(_first.tells(e, {**part, _first.TOLD_IN: told}, _part_key) for e in ctx.injured.get(cid, []))
        if told and kind == "physical" and not by_event and key not in (ctx.refinements or {}).get(cid, {}) \
                and _sourced(ctx, {"source_refs": told}) is not False:
            part["source"] = {"source_refs": told}
            ctx.findings.append(_finding(_first.INJURY_TOLD, ctx.scene_id, None, None, entity=cid, attribute="condition",
                                         message=f"{cid} has {part['text']!r} as the scene starts, as told in {', '.join(told)}",
                                         evidence={"source_refs": list(told), "citedBeats": ctx.cited_beats(told)}))
            continue
        if ctx.first_picture and kind == "physical":
            why = (": an injure event of this scene has the same words or paragraph. If that is this same injury, tell it once: keep the "
                   "event when it happens in this scene, else keep it here and take the event out. If they are two injuries, leave both") \
                if by_event else (f". Name in {_first.TOLD_IN} the paragraphs of this scene that tell of it; when it happens here, write an "
                                  "injure event in its place")
        rule = "PHYSICAL_WITHOUT_EVIDENCE" if kind == "physical" else "PERMANENT_WITHOUT_EVIDENCE"
        item_id = _attr_item(ctx, cid, f"condition:{key}", [rule], None, part)
        ctx.items[item_id]["conditionKind"] = kind
        ctx.findings.append(_finding(rule, ctx.scene_id, None, None, entity=cid, attribute="condition",
                                     message=f"{cid} is staged {part['text']!r} ({kind}) with no evidence{why}",
                                     evidence={"item": item_id, **({"condition": key} if why else {})}))
        answer = _accepted(ctx, item_id)
        if answer is None or (kind == "permanent" and not answer.get("ledgerEntryId")):
            part["_rejected"] = True
        else:
            part["source"] = {"owner": answer.get("answerId"),
                              **({"ledgerEntryId": answer["ledgerEntryId"]} if kind == "permanent" else {})}


def _anchor(part: dict[str, Any]) -> bool:
    """PV12-F2b (CD-95 F2bR-1 b, d): an inherited part a refinement may name: a **physical** part the chain gained by a
    verified, sourced event (``injure``: its ``source`` names the shot and a non-empty list of paragraphs). Never a
    canon, fact, owner or initial part, never a permanent or temporary one, and never a part that is itself a
    refinement (non-transitive)."""
    source = part.get("source")
    return (part.get("kind") == "physical" and isinstance(source, dict) and "refines" not in source
            and source.get("shot") is not None and isinstance(source.get("source_refs"), list)
            and bool(source.get("source_refs")))


def _refined(cid: str, part: dict[str, Any], inherited: list[dict[str, Any]], ctx: _Ctx) -> dict[str, Any] | None:
    """PV12-F2b: the evidence for a staged physical part that re-describes an inherited injury of the same person, or
    None. Only with refinements on (``ctx.refinements``), and only when **all** hold:
    - the part is ``physical``;
    - its claim's ``refines`` is the text (``_part_key``) of an anchor (``_anchor``) in ``inherited`` (the verified
      inherited parts of ``cid`` and of its same-person IDs, never a staged one);
    - that anchor is refined by no other part in this scene (CD-95 F2bR-1 c: at most one refinement per anchor);
    - its ``source_refs`` are not empty, and each is a paragraph of a beat of this scene whose ``actor_refs`` name
      ``cid`` **and** a paragraph the story's record says mentions ``cid`` or a same-person ID (``ctx.mentions``,
      the StoryPack entities' ``source_refs``; F2bR-2). Unknown beats: none is.
    Accepted, it writes the record finding ``CONDITION_REFINED`` (never blocking). The checker never reads what a
    paragraph says, as for every sourced event."""
    if ctx.refinements is None or part.get("kind") != "physical":
        return None
    key = _part_key(part)
    claim = ctx.refinements.get(cid, {}).get(key)
    if claim is None:
        return None
    wanted = _part_key({"text": claim["refines"]})
    anchor = next((p for p in inherited if _anchor(p) and _part_key(p) == wanted), None)
    refs = claim["source_refs"]
    if anchor is None or not refs:
        return None
    held = _canon([anchor["text"], anchor["source"]])
    used = ctx.refined.get(held)
    if used is not None:
        return copy.deepcopy(used[2]) if used[:2] == (cid, key) else None  # the same part again; another: refused
    group = ctx.people.get(cid)  # None for an ID the map does not hold: the map's values are texts, so only cid stays
    ids = {i for i, k in ctx.people.items() if k == group} | {cid}
    mentioned = {r for i in ids for r in ctx.mentions.get(i) or []}
    naming = [b for b in ctx.beats or [] if cid in (b.get("actor_refs") or [])]
    if not all(isinstance(r, str) and r in mentioned and any(r in (b.get("source_refs") or []) for b in naming)
               for r in refs):
        return None
    source = {"refines": anchor["text"], "source_refs": list(refs)}
    ctx.refined[held] = (cid, key, source)
    ctx.findings.append(_finding(
        CONDITION_REFINED, ctx.scene_id, None, None, entity=cid, attribute="condition", level="record",
        message=f"{cid} is staged {part['text']!r} as how {anchor['text']!r} looks now ({', '.join(refs)})",
        evidence={"text": part["text"], "refines": anchor["text"], "source_refs": list(refs),
                  "citedBeats": ctx.cited_beats(refs)}))
    return copy.deepcopy(source)


def _refinement_claims(graph: dict[str, Any]) -> dict[str, dict[str, dict[str, Any]]]:
    """PV12-F2b: ``{entity_id: {part key: {"refines", "source_refs"}}}`` from the reply's own entry: each condition part
    whose ``refines`` is a non-empty text (the first claim of a text counts; a part with no claim claims nothing).
    ``source_refs`` that is not a list is no citation. An empty part is skipped and anything else that is not an
    object fails as ``parse_entry`` fails on it. Read only with refinements on; the parsed entry never carries these
    fields."""
    out: dict[str, dict[str, dict[str, Any]]] = {}
    for c in (sg._scene(graph).get("entry") or {}).get("characters") or []:
        for p in c.get("conditions") or []:
            refines = (p or {}).get("refines")
            if isinstance(refines, str) and refines.strip():
                refs = p.get("source_refs")
                out.setdefault(c.get("entity_id"), {}).setdefault(
                    _part_key(p), {"refines": refines, "source_refs": list(refs) if isinstance(refs, list) else []})
    return out


def inherited_conditions_v2(inherited: dict[str, Any] | None, ids: Any,
                            people: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """PV12-F2b: the staging request's ``inherited_conditions``: for each person among ``ids`` (a scene's cast), every
    script ID of that person (the ID alone, or its ``people`` group: ``rc3_step3_people.same_person``) and the injuries
    the verified ``inherited`` state holds under any of them that a refinement may name (``_anchor``: physical, gained
    by a sourced event; IDs in sorted order, each text once by ``_part_key``), in the reply's entry vocabulary
    (``_payload_part``). Exactly the anchors ``_refined`` accepts for a staged ID. A person with none is left out;
    ``[]`` without a v2 state."""
    if not _is_v2_state(inherited):
        return []
    people = people or {}
    held = inherited["characters"]
    groups = {tuple(sorted(i for i, k in people.items() if k == people[cid])) if cid in people else (cid,)
              for cid in ids if isinstance(cid, str)}
    out = []
    for members in sorted(groups):
        seen: set[str] = set()
        shown = []
        for member in members:
            for p in (held.get(member) or {}).get("conditions") or []:
                if _anchor(p) and _part_key(p) not in seen:
                    seen.add(_part_key(p))
                    shown.append(_payload_part(p))
        if shown:
            out.append({"ids": list(members), "conditions": shown})
    return out


# PV12b-F1 / F2 / F3: the state keys a crossed boundary may add (only on the Step 3 planning path, only when non-empty):
# ``elsewhere`` {place ID: {prop ID: prop}}, the props left at each place the chain left; ``knownHere`` {prop ID: prop},
# the props this place is known to hold again after a return, listed in the request and never demanded.
ELSEWHERE = "elsewhere"
KNOWN_HERE = "knownHere"
# The attributes an existing ID of the same person takes from the ID it follows (F2): where the person is.
_FOLLOWS = ("zone", "posture", "facing", "movement", "interaction")


def _incidental(state: dict[str, Any], pid: str, items: set[str]) -> bool:
    """PV12b-F3 (CD-99 M-2): a prop is clearly acting colour only when its ID is none of the script's known IDs
    (``items``: the StoryPack's entities and every ID the script's beats and the direction's shots and assets name) and
    neither its ID, read as words, nor its description names one of them by PV12-F1's own rule
    (``rc4_approved_look.names``: the ID's last word) or by any word of its ID (``rc4_approved_look._id_words``, as
    ``_resolve`` reads a clause). Anything else may be a script item under another ID: it is never released."""
    from app.core import rc4_approved_look as look

    if pid in items:
        return False
    text = f"{pid.replace('_', ' ')} {(state['props'].get(pid) or {}).get('description') or ''}"
    lower = text.lower()
    return not any(look.names(text, item) or any(re.search(rf"(?<![-\w]){re.escape(w)}(?:s|es)?(?![-\w])", lower)
                                                 for w in look._id_words(item))
                   for item in sorted(items))


def boundary_state(state: dict[str, Any] | None, boundary: dict[str, Any],
                   people: dict[str, str] | None = None) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """PV12b-F1 / F2 / F3: ``(state, report)``, the verified ``state`` a scene inherits as it is across the scene
    boundary ``{"from": place, "to": place, "cast": [script IDs], "items": [script item IDs]}`` (``rc3_staging``,
    ``V4Staging.boundary``); ``people`` is PV12-F2's same-person map. Pure: ``state`` is never changed.

    1. Same person (F2): for each cast ID the map holds, when exactly one other ID of its group is present, the cast ID
       is not, and no other ID of the group is in the cast, the cast ID becomes present (a copy of the other's entry
       when it has none, else its own entry with the other's ``_FOLLOWS``), the other is no longer present, and what
       the other held is held by the cast ID. Conditions stay where they are (PV12-F2 / F2b read them by the map).
    2. Only when ``from`` and ``to`` are non-empty texts that differ (a place change):
       - (F3) a held prop that is not a script item and holds none is put down off-screen (holder, carry, zone None);
       - (F1) every prop whose outermost container no one holds is left at ``from`` (``elsewhere[from]``, with the
         place's unstaged ``knownHere``); on arriving, ``elsewhere[to]`` (less what travelled in) is ``knownHere``.
    ``report``: ``{"left", "released", "renamed", "known"}`` (sorted). Not a v2 state: returned as it is."""
    report: dict[str, Any] = {"left": [], "released": [], "renamed": {}, "known": []}
    if not _is_v2_state(state):
        return copy.deepcopy(state), report
    out = copy.deepcopy(state)
    characters, props = out["characters"], out["props"]
    people = people or {}
    cast = [cid for cid in boundary.get("cast") or [] if isinstance(cid, str)]
    for cid in cast:
        # An ID the map does not hold has no group (the map's keys are texts, never None): nothing moves for it.
        group = [i for i, k in people.items() if k == people.get(cid) and i != cid]
        if any(i in cast for i in group) or (characters.get(cid) or {}).get("present"):
            continue
        present = [i for i in sorted(group) if (characters.get(i) or {}).get("present")]
        if len(present) != 1:
            continue
        old = present[0]
        if cid in characters:
            # CD-99 M-1: the cast ID keeps its own entry, takes the old ID's place, and every condition part the old
            # ID holds that it does not (by ``_part_key``, sources kept), so no part only the old ID held is lost.
            mine = characters[cid].get("conditions") or []
            keys = {_part_key(part) for part in mine}
            gained = [copy.deepcopy(part) for part in characters[old].get("conditions") or []
                      if _part_key(part) not in keys and not keys.add(_part_key(part))]
            characters[cid].update({a: copy.deepcopy(characters[old].get(a)) for a in _FOLLOWS}, present=True,
                                   conditions=[*mine, *gained])
            characters[cid].pop(_first.DOORWAY, None)
            if characters[old].get(_first.DOORWAY):
                characters[cid][_first.DOORWAY] = characters[old][_first.DOORWAY]
        else:
            characters[cid] = copy.deepcopy(characters[old])
        characters[old]["present"] = False
        for p in props.values():
            if p.get("holder") == old:
                p["holder"] = cid
        report["renamed"][old] = cid
    report["renamed"] = dict(sorted(report["renamed"].items()))
    here, there = boundary.get("from"), boundary.get("to")
    if not (isinstance(here, str) and here and isinstance(there, str) and there and here != there):
        return out, report
    items = {i for i in boundary.get("items") or [] if isinstance(i, str)}
    for pid, p in sorted(props.items()):
        if p.get("holder") and items and all(_incidental(out, x, items) for x in props
                                              if x == pid or _inside(out, x, pid)):
            p.update(holder=None, carry=None, zone=None)
            report["released"].append(pid)
    loose = [pid for pid in sorted(props) if not (props.get(outermost(out, pid)) or {}).get("holder")]
    memory = out.pop(ELSEWHERE, {})
    leaving = {**out.pop(KNOWN_HERE, {}), **{pid: props.pop(pid) for pid in loose}}
    if leaving:
        memory[here] = {**memory.get(here, {}), **leaving}
        report["left"] = sorted(leaving)
    arriving = {pid: p for pid, p in memory.pop(there, {}).items() if pid not in props}
    if arriving:
        out[KNOWN_HERE] = arriving
        report["known"] = sorted(arriving)
    if memory:
        out[ELSEWHERE] = memory
    return out, report


DESCRIPTION_KEPT = "DESCRIPTION_KEPT"
# PV12-F2b (CD-95 F2bR-1 a): the record finding of every accepted refinement; it never blocks and is never repaired.
CONDITION_REFINED = "CONDITION_REFINED"


def _keep_descriptions(inherited_props: dict[str, Any], staged_props: dict[str, Any], ctx: _Ctx) -> None:
    """U2-O1 option B (owner decisions U2O1-D1 to D5, 2026-11-18): a carried-over object keeps its description. A prop
    the scene inherits (continuous release or the episode opening) and stages under the same ID takes the inherited
    description when that one is non-empty; a reply that wrote another (or none) is recorded as a ``DESCRIPTION_KEPT``
    record finding, never a review item. An empty inherited description takes the reply's (D4), which is kept from
    then on. Called after every item of the prop composition, so items and answers are untouched (C-1); the reply
    itself is never edited (D5)."""
    for pid, before in sorted(inherited_props.items()):
        now = staged_props.get(pid)
        if now is None:
            continue
        kept = str(before.get("description") or "").strip()
        staged = str(now.get("description") or "").strip()
        if not kept or now.get("description") == before.get("description"):
            continue
        now["description"] = before.get("description")
        ctx.findings.append(_finding(DESCRIPTION_KEPT, ctx.scene_id, None, None, entity=pid, attribute="description",
                                     message=f"{pid}: the reply describes it differently; its earlier description is "
                                     "kept", evidence={"inherited": before.get("description"),
                                                       "staged": staged or None}))


def _compose_episode_props(inherited: dict[str, Any], effective: dict[str, Any], ctx: _Ctx) -> None:
    """QFC-16: an episode opening's items. Only the verified containment the opening carries is compared (rule 4): a
    staged prop that contradicts it is an integrity departure, not applied unless the owner accepts it (C-ii); an
    inherited contained item or container staging omits is recorded and kept off-screen (C-i). A container's holder,
    carry and place, held / worn / pocketed items and new props are staging's (QFC-13), never compared."""
    staged_props = effective["props"]
    for pid, before in sorted(inherited["props"].items()):
        now = staged_props.get(pid)
        if now is None:
            staged_props[pid] = copy.deepcopy(before)
            ctx.findings.append(_finding("ENTRY_DEPARTURE", ctx.scene_id, None, None, entity=pid, attribute="prop",
                                         level="record", message=f"{pid} is not staged at the episode opening: kept "
                                         "off-screen with its containment (recorded)"))
            _prov(effective, f"p:{pid}:presence", "inherited", rule="episode opening: kept off-screen")
            continue
        if not before.get("contained_in") or now.get("contained_in") == before.get("contained_in"):
            continue
        item_id = _attr_item(ctx, pid, "prop", ["ENTRY_DEPARTURE"], before, now,
                             {"attributes": ["contained_in"], "label": "containment"}, kind="prop")
        ctx.findings.append(_finding("ENTRY_DEPARTURE", ctx.scene_id, None, None, entity=pid, attribute="contained_in",
                                     message=f"{pid}: contained_in {before.get('contained_in')!r}→"
                                     f"{now.get('contained_in')!r}", evidence={"item": item_id}))
        answer = _accepted(ctx, item_id)
        if answer is None:
            staged_props[pid] = copy.deepcopy(before)
        else:
            _accept_prov(effective, f"p:{pid}:location", answer, "owner", item=item_id)
    _keep_descriptions(inherited["props"], staged_props, ctx)  # U2-O1 B, after every item (C-1)


def _compose_props(inherited: dict[str, Any], effective: dict[str, Any], ctx: _Ctx) -> None:
    """D7, D9: items. One review item per prop (H2), carrying every rule that describes it (CT25 included)."""
    if ctx.release in EPISODE_MODES:
        _compose_episode_props(inherited, effective, ctx)
        return
    release = ctx.release
    staged_props = effective["props"]
    inherited_props = inherited["props"]
    new_ids = [pid for pid in staged_props if pid not in inherited_props]
    paired: dict[str, str] = {}
    for pid, before in inherited_props.items():
        if pid in staged_props:
            continue
        candidate = next((n for n in new_ids if n not in paired.values() and
                          held_change([pid], [n], {pid: before}, {n: staged_props[n]})["change"] == "renamed"), None)
        rules = ["PROP_ID_REPLACED"] if candidate else ["ENTRY_DEPARTURE"]
        if before.get("holder"):
            rules.append("CT25")
        evidence = {"suggestedReplacement": candidate, "label": "renamed" if candidate else "dropped"}
        item_id = _attr_item(ctx, pid, "prop", rules, before, staged_props.get(candidate), evidence, kind="prop")
        for rule in rules:
            ctx.findings.append(_finding(rule, ctx.scene_id, None, None, entity=pid, attribute="prop",
                                         message=f"{pid} is missing at entry" + (f" (suggested: {candidate})" if candidate else ""),
                                         evidence={"item": item_id}))
        if candidate:
            paired[pid] = candidate
        answer = _accepted(ctx, item_id)
        if answer is None:
            staged_props[pid] = copy.deepcopy(before)
            if candidate:
                staged_props.pop(candidate, None)
        else:
            _accept_prov(effective, f"p:{pid}:presence", answer, "owner", item=item_id)
    for pid in new_ids:
        if pid in paired.values():
            continue
        if release != "none" or pid in (inherited.get(KNOWN_HERE) or {}):
            continue  # PV12b-F1: a prop the place is known to hold is not new here
        # D7 A5: a prop present at a continuous entry that was not in the previous exit.
        item_id = _attr_item(ctx, pid, "prop", ["NEW_PROP_IN_CONTINUOUS_ENTRY"], None, staged_props[pid],
                             {"label": "gained"}, kind="prop")
        ctx.findings.append(_finding("NEW_PROP_IN_CONTINUOUS_ENTRY", ctx.scene_id, None, None, entity=pid,
                                     attribute="prop", message=f"{pid} appears with no event", evidence={"item": item_id}))
        answer = _accepted(ctx, item_id)
        if answer is None:
            staged_props.pop(pid)
        else:
            _accept_prov(effective, f"p:{pid}:presence", answer, "owner", item=item_id)
    for pid, before in inherited_props.items():
        now = staged_props.get(pid)
        if now is None or now is before:
            continue
        diffs = {}
        if (before.get("holder"), before.get("carry")) != (now.get("holder"), now.get("carry")):
            diffs["holder"] = ((before.get("holder"), before.get("carry")), (now.get("holder"), now.get("carry")))
        if before.get("contained_in") != now.get("contained_in"):
            diffs["contained_in"] = (before.get("contained_in"), now.get("contained_in"))
        # H4: a carried or contained prop's location is its holder's or container's; zone compared only when free.
        free_before = not before.get("holder") and not before.get("contained_in")
        free_now = not now.get("holder") and not now.get("contained_in")
        learned = before.get(_first.UNPLACED) and before.get("zone") is None  # a place nobody had told is no departure
        if release == "none" and free_before and free_now and before.get("zone") != now.get("zone") and not learned:
            diffs["zone"] = (before.get("zone"), now.get("zone"))
        if release != "none":
            diffs.pop("zone", None)
        if not diffs:
            if not free_now:
                now["zone"] = None
            continue
        rules = ["ENTRY_DEPARTURE"]
        if before.get("holder") and now.get("holder") != before.get("holder"):
            rules.append("CT25")
        label = held_change([pid] if before.get("holder") else [], [pid] if now.get("holder") else [],
                            {pid: before}, {pid: now})
        evidence = {"attributes": sorted(diffs), "label": (label or {}).get("change", "moved")}
        item_id = _attr_item(ctx, pid, "prop", rules, before, now, evidence, kind="prop")
        for rule in rules:
            ctx.findings.append(_finding(rule, ctx.scene_id, None, None, entity=pid, attribute=",".join(sorted(diffs)),
                                         message=f"{pid}: {', '.join(f'{k} {a!r}→{b!r}' for k, (a, b) in diffs.items())}",
                                         evidence={"item": item_id}))
        answer = _accepted(ctx, item_id)
        if answer is None:
            staged_props[pid] = copy.deepcopy(before)
        else:
            _accept_prov(effective, f"p:{pid}:location", answer, "owner", item=item_id)
    _keep_descriptions(inherited_props, staged_props, ctx)  # U2-O1 B, after every item (C-1)


def _episode_initial_state(opening: dict[str, Any], release: str, room: dict[str, Any] | None) -> dict[str, Any]:
    """``initial_state_v2`` for an episode mode (SA-P4 P4-F.c-2a, QFC-16): the payload of the next episode's first
    staging call from ``episode_opening_state``'s state, in the prompt's existing vocabulary (``release`` ``none`` or
    ``positions``). Only what the episode-carry matrix carries: each present character's temporary conditions, and with
    ``episode_none`` their ``zone`` (``space`` and ``side`` with a room), ``posture``, ``movement`` and ``facing``; the
    contained items with their container (and each container by ID), each with its non-empty ``description`` (U2-O1
    option C, v4.2). No outfit, carrying or doors: those are staging's (rules 9, 11; QFC-13). With a room, a zone the
    room does not have is never passed on."""
    if not _is_v2_state(opening):
        raise TypeError("an episode mode's payload takes episode_opening_state's state")
    base = EPISODE_MODES[release]
    geo = derive_room(room)
    roomed = not geo["roomless"]
    characters = []
    for cid, c in sorted(opening["characters"].items()):
        if not c.get("present"):
            continue
        parts = [p for p in c.get("conditions") or [] if p.get("kind") == "temporary"
                 and (base == "none" or p.get("until", "time_skip") != "time_skip")]
        item: dict[str, Any] = {"entity_id": cid, "conditions": [_payload_part(p) for p in parts]}
        if base == "none":
            zone = c.get("zone")
            zone = zone if zone is None or not roomed or zone in geo["zones"] or zone in geo["spaces"] else None
            item["zone"] = zone
            if roomed and zone is not None:
                item["space"], item["side"] = space_of(geo, zone), side_of(geo, zone)
            item.update(posture=c.get("posture") or "standing", movement=c.get("movement") or "stationary",
                        facing=c.get("facing") or "")
        characters.append(item)
    containers = {p["contained_in"] for p in opening["props"].values() if p.get("contained_in")}
    # U2-O1 option C (v4.2): each listed item and container with its non-empty description.
    objects = [{"object_id": pid, **_description(p), "contained_in": p["contained_in"]} if p.get("contained_in")
               else {"object_id": pid, **_description(p)}
               for pid, p in sorted(opening["props"].items()) if p.get("contained_in") or pid in containers]
    return {"release": base, "characters": characters, "objects": objects}


def from_v1_state(v1: dict[str, Any] | None) -> dict[str, Any] | None:
    """A v1 state (``rc3_scene_graph.end_state``) as a v2 state, for the audit of unstamped stored data and for
    tests that start from a stored scene's exit. Zones are kept as written (an unmapped one stays visible);
    a legacy condition string is one untyped part; held props are carried in hand (D7 A3)."""
    if v1 is None:
        return None
    out = {"characters": {}, "props": {}, "openings": {}, "place": dict(v1.get("place") or {"condition": ""}), "prov": {}}
    for cid, c in (v1.get("characters") or {}).items():
        posture, movement = _norm_posture(c.get("posture"))
        text = str(c.get("condition") or "").strip()
        out["characters"][cid] = {
            "name": c.get("name") or "", "present": bool(c.get("present")), "zone": c.get("zone"), "posture": posture,
            "movement": movement, "facing": c.get("facing") or "", "interaction": c.get("interaction") or None,
            "outfit": c.get("outfit") or "", "outfitChanged": bool(c.get("outfitChanged")),
            "conditions": [{"text": text, "kind": None}] if text and not sg.is_neutral_condition(text) else [],
            "appearance": c.get("appearance"),
        }
    for pid, p in (v1.get("props") or {}).items():
        out["props"][pid] = {"description": p.get("description") or "", "holder": p.get("holder"),
                             "carry": "hand" if p.get("holder") else None, "contained_in": None,
                             "zone": None if p.get("holder") else p.get("zone"), "condition": p.get("condition") or ""}
    for oid, value in (v1.get("openings") or {}).items():
        out["openings"][oid] = {"position": value if value in POSITIONS else "closed", "blockedBy": None}
    return out


# --- answers (OD-1) -------------------------------------------------------------------------------------------


def answerable(item: dict[str, Any]) -> list[str]:
    """The answers an item offers. ``accept_staged`` is not offered for unmapped or impossible changes (OD-1, M97)."""
    if set(item.get("rules") or []) & _NEVER_ACCEPTED:
        return ["keep_inherited", "restage"]
    return list(ANSWERS)


def build_answer_record(item: dict[str, Any], answer: str, *, reason: str, by: dict[str, Any], at: str,
                        direction_digest: str, project_id: str | None = None, run_id: str | None = None,
                        direction_id: str | None = None, ledger_entry_id: str | None = None,
                        supersedes: str | None = None) -> dict[str, Any]:
    """OD-1 condition 2: the immutable answer record. Raises ``ValueError`` for an answer the item does not offer, a
    missing reason, identity or time, or a permanent condition accepted without its owner-origin ledger fact."""
    if answer not in answerable(item):
        raise ValueError(f"{answer!r} is not offered for item {item.get('id')} ({item.get('rules')})")
    if not str(reason or "").strip() or not (by or {}).get("uid") or not at or not direction_digest:
        raise ValueError("an answer needs a reason, the owner's identity, a time and the direction digest")
    permanent = item.get("conditionKind") == "permanent" or "PERMANENT_WITHOUT_EVIDENCE" in (item.get("rules") or [])
    if answer == "accept_staged" and permanent and not ledger_entry_id:
        raise ValueError("a permanent condition is accepted only through an owner-origin ledger fact (S5 C5)")
    rules = set(item.get("rules") or [])
    positional = (item.get("kind") == "departure" and item.get("attribute") in REBLOCK_ATTRIBUTES
                  and "SIDE_CHANGE" not in rules) or \
        (item.get("kind") == "event" and item.get("verb") == "reblock" and "REBLOCK_CROSSES_SIDE" not in rules)
    accepted = answer == "accept_staged"
    record = {
        "answerId": _item_id(item.get("scene"), [item.get("id"), answer, at, (by or {}).get("uid")]),
        "projectId": project_id, "runId": run_id, "directionId": direction_id, "directionDigest": direction_digest,
        "sceneId": item.get("scene"), "itemId": item.get("id"), "rules": list(item.get("rules") or []),
        "entity": item.get("entity"), "attribute": item.get("attribute"), "answer": answer,
        "inheritedValue": item.get("inherited"), "stagedValue": item.get("staged"),
        "effectiveValue": item.get("staged") if accepted else item.get("inherited"),
        "provenance": ("reblock" if positional else "owner") if accepted else "inherited",
        "mechanism": (("ledger_fact" if permanent else "owner_instruction_reblock" if positional else "owner_provenance")
                      if accepted else None),
        "ledgerEntryId": ledger_entry_id if accepted and permanent else None,
        "stagingCitation": (item.get("evidence") or {}).get("stagingCitation"),
        "reason": str(reason).strip(), "by": {"uid": by["uid"], "role": by.get("role", "owner")}, "at": at,
        "supersedes": supersedes, "stale": False,
    }
    return record


def _valid_answers(answers: list[dict[str, Any]] | None, digest: str | None) -> dict[str, dict[str, Any]]:
    """The latest answer per item (a later record supersedes an earlier one), bound to the direction digest."""
    by_item: dict[str, dict[str, Any]] = {}
    for record in answers or []:
        if digest is not None and record.get("directionDigest") != digest:
            continue
        by_item[record["itemId"]] = record
    return by_item


def map_references(graph: dict[str, Any], geo: dict[str, Any], scene_id: Any) -> list[dict[str, Any]]:
    """The Map step over the whole reply (§6.5.5 step 1): every zone and opening ID staging used that the room does not
    have, once per ID, with every placement. Staging's own geography that names them is reported too (an opening whose
    ``between`` uses an unmapped zone). Nothing is guessed or rewritten. Roomless scenes have nothing to map against."""
    if geo["roomless"]:
        return []
    scene = sg._scene(graph)
    zones: dict[str, list[str]] = {}
    openings: dict[str, list[str]] = {}

    def zone_ref(value: Any, where: str) -> None:
        if value is None:
            return
        zid, code = resolve_zone(geo, value)
        if code:
            zones.setdefault(str(value), []).append(where)

    def opening_ref(value: Any, where: str) -> None:
        if value is None:
            return
        oid, code = resolve_opening(geo, value)
        if code:
            openings.setdefault(str(value), []).append(where)

    entry = scene.get("entry") or {}
    for c in entry.get("characters") or []:
        if c.get("present"):
            zone_ref(c.get("zone"), f"entry:{c.get('entity_id')}")
    for p in entry.get("props") or []:
        zone_ref(p.get("zone"), f"entry:{p.get('prop_id')}")
    for o in entry.get("openings") or []:
        opening_ref(o.get("opening_id"), "entry")
    prop_ids = {p.get("prop_id") for p in entry.get("props") or []}
    for shot in scene.get("shots") or []:
        for j, e in enumerate(shot.get("events") or []):
            where = f"{shot.get('shot_id')}#{j}:{e.get('verb')}"
            if e.get("verb") in ("enter", "appear", "move", "cross"):
                zone_ref(e.get("to"), where)
            if e.get("verb") == "put_down" and e.get("to") not in prop_ids:
                zone_ref(e.get("to"), where)
            if e.get("verb") == "reblock":
                for item in e.get("characters") or []:
                    zone_ref(item.get("zone"), where)
            if e.get("verb") in ("open", "close", "cross", "block", "unblock"):
                opening_ref(e.get("target"), where)
    out = []
    for zid, placements in sorted(zones.items()):
        out.append(_finding("ZONE_UNMAPPED", scene_id, None, None, entity=zid, attribute="reference",
                            message=f"{zid} is not a zone of this room ({len(placements)} placements)",
                            evidence={"placements": placements}))
    for oid, placements in sorted(openings.items()):
        between = (sg._openings(scene).get(oid) or {}).get("between") or []
        out.append(_finding("OPENING_UNMAPPED", scene_id, None, None, entity=oid, attribute="reference",
                            message=f"{oid} is not an opening of this room ({len(placements)} placements)",
                            evidence={"placements": placements, "stagedBetween": between,
                                      "betweenUnmapped": [z for z in between if resolve_zone(geo, z)[1]]}))
    return out


# --- the scene and the episode --------------------------------------------------------------------------------


def evaluate_scene(scene: dict[str, Any], inherited: dict[str, Any] | None, *, answers: dict[str, dict[str, Any]] | None = None,
                   facts: dict[str, list[dict[str, Any]]] | None = None, previous_camera: dict[str, Any] | None = None,
                   legacy: bool = False, people: dict[str, str] | None = None,
                   refinements: dict[str, Any] | None = None) -> dict[str, Any]:
    """One scene: ``scene`` is ``{sceneId, graph, room (derive_room), beats, release, decisionContinuous}``. Never
    raises: an engine failure is ``review`` with ``ENGINE_ERROR`` and the inherited state passed on (P-04).

    PV12-F2: ``people`` (``{script_id: person key}``, ``rc3_step3_people.same_person``): a
    physical or permanent part inherited under another ID of the same person record is evidence for the same part
    staged under this ID (``_same_person_parts``). None (the default) or empty: every result is exactly as before.

    PV12-F2b: ``refinements`` (``V4Staging.refine``, only with ``rc3_step3_planning_enabled``): ``{script_id:
    [paragraph IDs that mention it]}`` (the StoryPack's entities, for this scene). With it, a staged physical part that
    re-describes an injury the same person gained by a sourced event, citing this scene's paragraphs that mention the
    person, is evidence (``_refined``) and shows as ``CONDITION_REFINED``. None (the default): the reply's ``refines``
    and ``source_refs`` are never read."""
    scene_id = scene.get("sceneId")
    try:
        return _evaluate(scene, inherited, answers or {}, facts, previous_camera, legacy, people, refinements)
    except Exception as exc:  # noqa: BLE001 - never silently accepted, never fatal (REQ-ENG-7)
        finding = _finding("ENGINE_ERROR", scene_id, None, None, message=f"{type(exc).__name__}: {exc}"[:300])
        item_id = _item_id(scene_id, ["engine"])
        item = {"id": item_id, "scene": scene_id, "kind": "engine", "rules": ["ENGINE_ERROR"], "open": True,
                "answers": ["keep_inherited", "restage"], "inherited": None, "staged": None, "evidence": {}}
        return {"sceneId": scene_id, "status": "review", "findings": [finding], "departures": [], "reviewItems": [item],
                "states": [], "effectiveExit": copy.deepcopy(inherited), "answers": [], "violations": [],
                "reader": _passthrough_reader(scene, inherited, previous_camera, "ENGINE_ERROR")}


def _release_of(scene: dict[str, Any], inherited: dict[str, Any] | None) -> str:
    return scene.get("release") or ("all" if inherited is None else "none")


# The releases a scene is composed with. ``none``, ``positions`` and ``all`` keep their meaning exactly. The two
# episode-opening modes (SA-P4 P4-F.c-2a, owner decision QFC-16) compose an episode's first scene on
# ``episode_opening_state``: each is its base release restricted to what the owner's episode-carry matrix carries;
# every other attribute is staging's, never compared.
EPISODE_MODES = {"episode_none": "none", "episode_positions": "positions"}
SCENE_RELEASES = ("none", "positions", "all", *EPISODE_MODES)
_EPISODE_CARRIED = {"episode_none": frozenset({"presence", "zone", "posture", "facing", "movement"}),
                    "episode_positions": frozenset({"presence"})}


def _base_release(release: Any) -> Any:
    """An episode mode's base release (``episode_none`` is ``none``, ``episode_positions`` is ``positions``); any other
    release is its own base."""
    return EPISODE_MODES.get(release, release)


def _checked_episode_opening(scene: dict[str, Any], inherited: dict[str, Any] | None, release: str) -> None:
    """QFC-16: an episode mode composes only on the verified opening state. ``scene["episodeOpening"]`` holds the inputs
    ``episode_opening_state`` took (``exit``, ``release`` record, ``idMap``); the opening is recomputed (re-checking
    the exit, ``decide``'s evidence and the ID map) and must be this mode's and identical to ``inherited``. Anything else
    raises, so the scene fails closed (``ENGINE_ERROR``, not walked)."""
    opening = scene.get("episodeOpening")
    if not isinstance(opening, dict):
        raise ValueError(f"release {release!r} needs the verified episode opening record (episodeOpening)")
    recomputed = episode_opening_state(opening.get("exit"), opening.get("release"), opening.get("idMap"))
    if recomputed["release"] != EPISODE_MODES[release] or recomputed["state"] is None \
            or _canon(recomputed["state"]) != _canon(inherited):
        raise ValueError(f"release {release!r}: the inherited state is not the verified episode opening state")


def _passthrough_reader(scene: dict[str, Any], inherited: dict[str, Any] | None, previous_camera: dict[str, Any] | None,
                        rule: str) -> dict[str, Any]:
    """The reader context of a scene the engine did not walk (``ENGINE_ERROR``, ``ROOM_UNAVAILABLE``): no shot states,
    and the inherited state passed on as the exit, exactly as the result reports it."""
    scene_id = scene.get("sceneId")
    if scene_id is None and isinstance(scene.get("graph"), dict) and isinstance(scene["graph"].get("scene"), dict):
        scene_id = scene["graph"]["scene"].get("scene_id")  # never raises: this also runs inside the ENGINE_ERROR path
    return {"sceneId": scene_id, "entry": copy.deepcopy(inherited), "geo": None, "sceneRefs": None,
            "release": _release_of(scene, inherited), "answers": {}, "previousCamera": copy.deepcopy(previous_camera),
            "passthrough": rule}


def _evaluate(scene: dict[str, Any], inherited: dict[str, Any] | None, answers: dict[str, dict[str, Any]],
              facts: dict[str, list[dict[str, Any]]] | None, previous_camera: dict[str, Any] | None,
              legacy: bool, people: dict[str, str] | None, refinements: dict[str, Any] | None) -> dict[str, Any]:
    graph = scene["graph"]
    scene_id = scene.get("sceneId") or sg._scene(graph).get("scene_id")
    room = scene.get("room") or derive_room(None)
    release = _release_of(scene, inherited)
    if release not in SCENE_RELEASES:
        raise ValueError(f"unknown release {release!r}")  # fails closed: ENGINE_ERROR, the scene is not walked
    if release in EPISODE_MODES:
        _checked_episode_opening(scene, inherited, release)
    if scene.get("roomUnavailable"):
        finding = _finding("ROOM_UNAVAILABLE", scene_id, None, None, message="the Bible room could not be read")
        item_id = _item_id(scene_id, ["room"])
        return {"sceneId": scene_id, "status": "review", "findings": [finding], "departures": [],
                "reviewItems": [{"id": item_id, "scene": scene_id, "kind": "room", "rules": ["ROOM_UNAVAILABLE"],
                                 "open": True, "answers": ["keep_inherited", "restage"]}],
                "states": [], "effectiveExit": copy.deepcopy(inherited), "answers": [], "violations": [],
                "reader": _passthrough_reader(scene, inherited, previous_camera, "ROOM_UNAVAILABLE")}
    geo = _scene_geo(room, graph)
    ctx = _Ctx(scene_id, geo, scene.get("beats"), _release_of(scene, inherited), answers, previous_camera, legacy)
    if refinements is not None:
        # PV12-F2b: the claims, the paragraphs that mention each ID, and the same-person map, for ``_refined``.
        ctx.refinements, ctx.mentions, ctx.people = _refinement_claims(graph), refinements, dict(people or {})
    ctx.findings.extend(copy.deepcopy(room.get("findings") or []))
    for f in map_references(graph, geo, scene_id):
        item_id = _item_id(scene_id, ["reference", f["entity"]])
        ctx.items.setdefault(item_id, {"id": item_id, "scene": scene_id, "kind": "reference", "entity": f["entity"],
                                       "attribute": "reference", "rules": [f["rule"]], "inherited": None,
                                       "staged": f["entity"], "evidence": copy.deepcopy(f["evidence"])})
        f["evidence"] = {**f["evidence"], "item": item_id}
        ctx.findings.append(f)
    staged, problems = parse_entry(graph, geo, legacy)
    for p in problems:
        p["scene"] = scene_id
        if p["rule"] in INTEGRITY and p.get("attribute") != "zone":
            item_id = _attr_item(ctx, p.get("entity") or "entry", p.get("attribute") or "entry", [p["rule"]], None,
                                 p.get("evidence"))
            p["evidence"] = {**(p.get("evidence") or {}), "item": item_id}
        elif p["rule"] in INTEGRITY and inherited is None:
            item_id = _attr_item(ctx, p.get("entity"), "zone", [p["rule"]], None, (p.get("evidence") or {}).get("staged"))
            p["evidence"] = {**(p.get("evidence") or {}), "item": item_id}
        ctx.findings.append(p)
    shots = sg._scene(graph).get("shots") or []
    hurt, who = _first.injured_here(shots, staged["characters"]), people or {}
    ctx.first_picture = _first.FIRES in staged
    ctx.injured = {cid: [e for other, events in hurt.items() if other == cid or who.get(cid) is not None and who.get(other) == who.get(cid)
                         for e in events] for cid in staged["characters"]} if hurt else {}
    effective = compose_entry(inherited, staged, ctx, facts, shots[0] if shots else None,
                              bool(scene.get("decisionContinuous", True)), people)
    entry = copy.deepcopy(effective)  # the walk's input, for the stamp's reader context
    states, exit_state = walk(graph, effective, ctx)
    # where something is already so in a shot's first picture, the shot before did not end as this one begins
    cut_time = any(isinstance(e, dict) and e.get(_first.AT_CUT) is True for s in shots for e in s.get("events") or [])
    # Every integrity finding belongs to a review item: none can pass unanswered (D3).
    for f in ctx.findings:
        if f["level"] == "integrity" and not (f.get("evidence") or {}).get("item"):
            key_entity = f.get("entity") if isinstance(f.get("entity"), str) else f["rule"]
            note = (f.get("evidence") or {}).get("note")  # each note its own item: one answer never closes two
            item_id = _attr_item(ctx, key_entity, f"{f['rule']}:{f.get('attribute') or ''}:{f.get('shot') or ''}"
                                 + ("" if note is None else f":{note}"),
                                 [f["rule"]], None, (f.get("evidence") or {}).get("staged"), kind="finding")
            f["evidence"] = {**(f.get("evidence") or {}), "item": item_id}
    items = list(ctx.items.values())
    applied = []
    for item in items:
        item["answers"] = answerable(item)
        answer = answers.get(item["id"])
        if answer and (_canon(answer.get("inheritedValue")) != _canon(item.get("inherited"))
                       or _canon(answer.get("stagedValue")) != _canon(item.get("staged"))):
            answer = {**answer, "stale": True}
        item["answer"] = answer
        item["open"] = not answer or answer.get("stale") or answer.get("answer") == "restage" \
            or answer.get("answer") not in item["answers"]
        if answer and not item["open"]:
            applied.append(answer)
    status = "review" if any(i["open"] for i in items) else "accepted"
    departures = [{"attribute": i.get("attribute"), "entity": i.get("entity"), "inherited": i.get("inherited"),
                   "staged": i.get("staged"), "rules": i["rules"], "item": i["id"]}
                  for i in items if i["kind"] in ("departure", "prop")]
    violations = [{"level": "error" if f["level"] == "integrity" else "warning", "code": f["rule"],
                   "shot_id": f.get("shot"), "message": f.get("message")} for f in ctx.findings]
    # SA-P4 (owner decision Q1): everything the walk read, so a stamped graph's shot states and exit are recomputed
    # exactly (``effective_states``). Only the answers of this scene's own items: the walk consults no other.
    reader = {"sceneId": scene_id, "entry": entry, "geo": copy.deepcopy(geo),
              "sceneRefs": None if ctx.scene_refs is None else sorted(ctx.scene_refs), "release": ctx.release,
              "answers": {i: copy.deepcopy(answers[i]) for i in sorted(ctx.items) if i in answers},
              "previousCamera": copy.deepcopy(previous_camera), "passthrough": None}
    return {"sceneId": scene_id, "status": status, "findings": ctx.findings, "departures": departures,
            "reviewItems": items, "states": states, "effectiveExit": exit_state, "answers": applied,
            **({"ends": ctx.ends} if cut_time or ctx.on_the_move else {}),
            "violations": violations, "reader": reader}


def evaluate_episode(scenes: list[dict[str, Any]], *, answers: list[dict[str, Any]] | None = None,
                     facts: dict[str, list[dict[str, Any]]] | None = None, digest: str | None = None,
                     legacy: bool = False) -> dict[str, Any]:
    """Every scene in order, chaining each timeline on its own effective exits (main on main; a dream or flashback
    block within itself). Answers are applied where their basis still holds; an answer whose inherited or staged
    value changed (because an earlier answer changed what later scenes inherit) is marked stale (OD-1 condition 7)."""
    valid = _valid_answers(answers, digest)
    results = []
    last_by_timeline: dict[str, dict[str, Any]] = {}
    camera_by_timeline: dict[str, Any] = {}
    stale = []
    for scene in scenes:
        timeline = scene.get("timeline") or "main"
        previous = last_by_timeline.get(timeline)
        inherited = previous["effectiveExit"] if previous is not None else scene.get("opening")
        result = evaluate_scene(scene, inherited, answers=valid, facts=facts,
                                previous_camera=camera_by_timeline.get(timeline), legacy=legacy)
        stale += [i["answer"]["itemId"] for i in result["reviewItems"] if i.get("answer") and i["answer"].get("stale")]
        results.append(result)
        last_by_timeline[timeline] = result
        shots = sg._scene(scene["graph"]).get("shots") or []
        camera_by_timeline[timeline] = shots[-1].get("camera") if shots else None
    status = "empty" if not results else ("review" if any(r["status"] == "review" for r in results) else "accepted")
    return {"scenes": results, "status": status, "staleAnswers": stale, "checkErrors": check_error_codes(results)}


def reevaluate_chain(scenes: list[dict[str, Any]], answers: list[dict[str, Any]], *, facts: dict[str, list[dict[str, Any]]] | None = None,
                     digest: str | None = None) -> dict[str, Any]:
    """After an answer: the whole chain again (pure, $0, nothing re-staged). Later scenes inherit the accepted
    effective state; new departures surface; answers whose basis changed are stale."""
    return evaluate_episode(scenes, answers=answers, facts=facts, digest=digest)


def audit_episode(script: dict[str, Any], direction_doc: dict[str, Any], rooms: dict[str, dict[str, Any]] | None = None,
                  timelines: dict[str, dict[str, Any]] | None = None, *, with_room: bool = True) -> dict[str, Any]:
    """Audit mode (P1): the v2 engine over an unstamped stored direction, read only. Scene order, timelines and each
    boundary's decision and release come from today's engine (``rc3_scene_state.episode_state``); conditions are
    legacy strings (untyped). Nothing is enforced or stored: this is a report. ``rooms`` are ``rooms_by_place`` entries
    (with their ``version``)."""
    from app.core import rc3_scene_state as ss

    v1 = ss.episode_state(script, direction_doc, {p: {k: v for k, v in r.items() if k != "version"}
                                                  for p, r in (rooms or {}).items()}, timelines)
    boundary = {t["to"].split("/")[0]: t for t in v1["transitions"] if t["boundary"] == "scene"}
    by_id = {s.get("scene_id"): s for s in (script or {}).get("scenes") or []}
    graphs = (direction_doc or {}).get("sceneGraphs") or {}
    scenes = []
    for record in v1["scenes"]:
        sid = record["sceneId"]
        graph = (graphs.get(sid) or {}).get("graph")
        if not graph:
            continue
        t = boundary.get(sid) or {}
        place = (by_id.get(sid) or {}).get("location_ref")
        scenes.append({"sceneId": sid, "graph": graph,
                       "room": derive_room((rooms or {}).get(place)) if with_room else derive_room(None),
                       "beats": (by_id.get(sid) or {}).get("beats"), "release": t.get("release", "all"),
                       "timeline": record.get("timeline") or "main",
                       "decisionContinuous": t.get("decision") == "continuous"})
    return evaluate_episode(scenes, legacy=True)


# --- SA-P4: stamped-graph readers ----------------------------------------------------------------------------------

READER_KEYS = ("sceneId", "entry", "geo", "sceneRefs", "release", "answers", "previousCamera", "passthrough")


def canonical_state(state: Any) -> Any:
    """CD-108: a copy of a v2 state whose ``characters``, ``props`` and ``openings`` are ordered by ID (as text). A
    stamped entry is stored as a Firestore map, and a map read back from Firestore has no guaranteed key order: it
    changed between two processes reading the same document (the 12-09 demo's phone and tote bag swapped places in
    05's shot_facts and in the keyframe's STAGING). Every text the readers build iterates these mappings, so the same
    document must always give the same order, and the order is taken from the stamped entry alone: staging's own list
    order would mean reading staging's raw entry, which no v2 reader may do (P4-F). A malformed state is returned
    unchanged, for ``_checked_state`` to refuse."""
    if not isinstance(state, dict) or not all(isinstance(state.get(k), dict) for k in ("characters", "props", "openings")):
        return state
    out = dict(state)
    for key in ("characters", "props", "openings"):
        out[key] = {k: state[key][k] for k in sorted(state[key], key=str)}
    return out


def canonical_map(value: Any) -> Any:
    """CD-109 L2: a copy of ``value`` with every mapping, at any depth, ordered by key (as text); a list keeps its order
    (a Firestore array does) with its items made canonical. The stamp's room geometry (``geo``: zones, spaces, openings,
    labels, aliases, reach) and its ``answers`` are stored Firestore maps too, read back in no guaranteed order, and a
    reader iterates them (``_outside_places``, the door maps of STAGING, the walk's opening lookup by name), so they get
    one order from the stamp alone, as the entry does (``canonical_state``)."""
    if isinstance(value, dict):
        return {k: canonical_map(value[k]) for k in sorted(value, key=str)}
    if isinstance(value, list):
        return [canonical_map(v) for v in value]
    return value


def reader_context(graph: Any) -> dict[str, Any]:
    """The stamp's reader context, or ``StampedGraphError`` (fail closed): a stamp of another state model, or one with
    no complete context, is never read through the graph's own entry (staging's claim). CD-108: the returned context
    is a copy whose entry is in ``canonical_state`` (ID) order, never the stored map's (unordered) key order; CD-109
    L2: its ``geo`` and ``answers`` are ``canonical_map`` copies (every mapping by key)."""
    if stamp_of(graph) is None:
        raise StampedGraphError(f"not an {STATE_MODEL} stamp: no v2 reader applies")
    reader = graph[STAMP_KEY].get("reader")
    missing = [k for k in READER_KEYS if not isinstance(reader, dict) or k not in reader]
    if missing:
        raise StampedGraphError(f"the stamp has no complete reader context (missing {', '.join(missing)})")
    if reader["release"] not in SCENE_RELEASES:
        raise StampedGraphError(f"the stamp's release {reader['release']!r} is not one the engine knows")
    out = {**reader, "entry": canonical_state(reader["entry"]), "geo": canonical_map(reader["geo"]),
           "answers": canonical_map(reader["answers"])}
    if _fixes.active() and isinstance(out["entry"], dict):
        # S2-A A3 (fix pass H-3): every reader of this stamp, the walk and the entry's own readers (PERFORMANCE's
        # names), reads a carried description without its momentary state; the stamp itself is never changed.
        out["entry"] = _fixes.settle_entry(out["entry"], out["sceneId"], transient_carry_v2)
    return out


def transient_carry_v2(direction_doc: dict[str, Any] | None) -> dict[str, dict[str, str]]:
    """S2-A A3 (fix pass H-1): ``{sceneId: {propId: the previous exit's condition}}`` for each prop whose description
    a scene's stamped entry carries over its boundary: the scene inherits from another (the direction's ``stateChain``,
    ``inheritsFrom``; release not ``all``), and the prop is in that scene's verified exit (recomputed from its stamp) with
    the same non-empty description, and is no prop the owner accepted as new. A scene with no chain link, an unstamped
    or unreadable graph on either side, or an episode opening (no scene before it in this direction): nothing, so
    nothing of it is settled. Read the stamps as stored (the caller suspends the fixes)."""
    doc = direction_doc or {}
    graphs = doc.get("sceneGraphs") or {}
    out: dict[str, dict[str, str]] = {}
    for link in doc.get("stateChain") or []:
        if not isinstance(link, dict) or not link.get("inheritsFrom"):
            continue
        scene_id, parent = link.get("sceneId"), link.get("inheritsFrom")
        current = (graphs.get(scene_id) or {}).get("graph")
        previous = (graphs.get(parent) or {}).get("graph")
        if not is_stamped(current) or not is_stamped(previous):
            continue
        try:
            reader = reader_context(current)
            if reader["release"] == "all" or not isinstance(reader["entry"], dict):
                continue
            _states, exit_state = effective_states(previous)
        except StampedGraphError:
            continue
        before = (exit_state or {}).get("props") or {}
        prov = reader["entry"].get("prov") or {}
        carried = {}
        for pid, prop in (reader["entry"].get("props") or {}).items():
            earlier = before.get(pid)
            if (isinstance(prop, dict) and isinstance(earlier, dict) and str(prop.get("description") or "").strip()
                    and prop.get("description") == earlier.get("description")
                    and (prov.get(f"p:{pid}:presence") or {}).get("provenance") not in ("owner", DEMOTED)):
                carried[pid] = str(earlier.get("condition") or "")
        if carried:
            out[scene_id] = carried
    return out


def _rewalk(graph: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any] | None, _Ctx | None, dict[str, Any]]:
    """``(states, exit, ctx, reader)``: the walk recomputed from the stamp's reader context. ``ctx`` holds the walk's
    own findings (None for a scene the engine did not walk). A malformed stamped entry fails closed here, for every
    reader that re-walks (SA-P4 P4-F.c-2b: ``walk``, ``initial_state`` and ``end_state`` crashed or read it before)."""
    reader = reader_context(graph)
    if reader["entry"] is not None:
        _checked_state(reader["entry"], "stamped entry")
    if reader["passthrough"]:
        return [], copy.deepcopy(reader["entry"]), None, reader
    ctx = _Ctx(reader["sceneId"], copy.deepcopy(reader["geo"]), None, reader["release"],
               copy.deepcopy(reader["answers"]), copy.deepcopy(reader["previousCamera"]), False)
    ctx.scene_refs = None if reader["sceneRefs"] is None else set(reader["sceneRefs"])
    states, exit_state = walk(graph, copy.deepcopy(reader["entry"]), ctx)
    return states, exit_state, ctx, reader


def effective_states(graph: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """``(states, exit)`` of a stamped graph, recomputed from its reader context: the same walk over the same verified
    effective entry, room geometry, paragraphs, release, answers and previous camera as the evaluation that stamped it.
    ``states[i]`` is the start of shot i (as ``evaluate_scene``'s ``states``). Pure; the graph is not changed."""
    states, exit_state, _ctx, _reader = _rewalk(graph)
    return states, exit_state


def _require_walked(reader: dict[str, Any], name: str) -> None:
    """Owner decision Q-B2-4: a per-shot reader fails closed on a scene the engine did not walk (``ENGINE_ERROR``,
    ``ROOM_UNAVAILABLE``). No shot state is ever synthesized for it."""
    if reader["passthrough"]:
        raise StampedGraphError(f"{name}: a {reader['passthrough']} scene has no verified shot states")


def project_v1(state: dict[str, Any] | None, geo: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """A v2 state in the v1 shape the 24 importers of ``rc3_scene_graph`` read, with the v2 facts as added keys.

    v1 keys, v1 types: ``characters{name, present, zone, posture, facing, holding[], outfit, condition: str,
    interaction?}``, ``props{description, holder, zone, condition}``, ``openings{id: position}``, ``place``. ``holding``
    keeps v1's invariant (a prop's holder holds it): every carried prop, whatever its carry. A contained prop has no
    holder and its outermost container's location. Added: a character's ``movement``, typed ``conditions``,
    ``carrying[{prop_id, carry}]``, ``outfitChanged``, ``appearance`` (when set) and, with ``geo``, ``space`` and
    ``side``; a prop's ``carry`` and ``contained_in``; ``openingsV2{id: {position, blockedBy}}``."""
    if state is None:
        return None
    characters: dict[str, Any] = {}
    for cid, c in state["characters"].items():
        carried = carried_by(state, cid)
        out = {"name": c.get("name") or "", "present": bool(c.get("present")), "zone": c.get("zone"),
               "posture": c.get("posture") or "standing", "facing": c.get("facing") or "", "holding": list(carried),
               "outfit": c.get("outfit") or "",
               "condition": "; ".join(str(p.get("text")) for p in c.get("conditions") or [] if p.get("text")),
               "movement": c.get("movement") or "stationary", "conditions": copy.deepcopy(c.get("conditions") or []),
               "carrying": [{"prop_id": pid, "carry": state["props"][pid].get("carry") or "hand"} for pid in carried],
               "outfitChanged": bool(c.get("outfitChanged"))}
        if c.get("interaction"):
            out["interaction"] = copy.deepcopy(c["interaction"])
        if c.get(_first.DOORWAY):
            out[_first.DOORWAY] = c[_first.DOORWAY]
        if c.get("appearance") is not None:
            out["appearance"] = copy.deepcopy(c["appearance"])
        if geo is not None:
            out["space"], out["side"] = space_of(geo, c.get("zone")), side_of(geo, c.get("zone"))
        characters[cid] = out
    props: dict[str, Any] = {}
    for pid, p in state["props"].items():
        located = prop_location(state, pid) if p.get("contained_in") else None
        props[pid] = {"description": p.get("description") or "", "holder": p.get("holder"),
                      "zone": located["zone"] if located is not None else (None if p.get("holder") else p.get("zone")),
                      "condition": p.get("condition") or "", "carry": p.get("carry"), "contained_in": p.get("contained_in")}
    return {"characters": characters, "props": props,
            **({_first.CONTACTS: copy.deepcopy(state[_first.CONTACTS])} if state.get(_first.CONTACTS) else {}),
            "openings": {oid: o.get("position") or "closed" for oid, o in state["openings"].items()},
            "place": copy.deepcopy(state.get("place") or {"condition": ""}),
            "openingsV2": {oid: {"position": o.get("position") or "closed", "blockedBy": o.get("blockedBy")}
                           for oid, o in state["openings"].items()}}


def end_state_v2(graph: dict[str, Any]) -> dict[str, Any] | None:
    """``rc3_scene_graph.end_state`` for a stamped graph: the verified effective exit in the v1 shape (``project_v1``),
    never the exit of staging's own entry."""
    reader = reader_context(graph)
    _states, exit_state = effective_states(graph)
    return project_v1(exit_state, None if reader["passthrough"] else reader["geo"])


def _unseen_at_start(state: dict[str, Any], shot: dict[str, Any], zones: dict[str, Any],
                     openings: dict[str, Any], opened: set[Any]) -> dict[str, str]:
    """``{entity ID: opening ID}``: who, in frame during the shot, its first frame cannot show yet: they stand behind a
    door that is closed at the start and that the shot itself opens (Guardians ep.1 S03_SH01: Narin runs out of her
    flat into the man in the corridor; at the first moment the door between them is shut). As someone who arrives during
    the shot, they are in the shot and not in its first frame.

    Only from staging's structure, never from words: the camera's side is known (the owner's stand, else the one zone
    everyone in the foreground stands in), the person stands in another zone, every opening between the two zones is
    closed, and the shot opens one of them (``opened``: the targets of its ``open`` events the verified walk applied). A
    door the shot does not open is left as it is (the frame's staging is then wrong, and the fact gate holds it)."""
    characters = state["characters"]
    present = [i for i in shot.get("in_frame") or [] if isinstance(i, dict)
               and (characters.get(i.get("entity_id")) or {}).get("present")]
    stand = (shot.get("camera") or {}).get("stand")
    if isinstance(stand, str) and stand:
        side = _declared_zone(stand, characters, zones)
    else:
        fore = {characters[i["entity_id"]]["zone"] for i in present if i.get("depth") == "fore"}
        side = next(iter(fore)) if len(fore) == 1 else None
    if side is None or not opened:
        return {}
    out: dict[str, str] = {}
    for item in present:
        zone = characters[item["entity_id"]]["zone"]
        between = [oid for oid, o in openings.items() if set((o or {}).get("between") or []) == {side, zone}]
        if zone and zone != side and between \
                and not any(state["openings"].get(oid) in _carry.OPEN_POSITIONS for oid in between):
            door = next((oid for oid in between if oid in opened), None)
            if door is not None:
                out[item["entity_id"]] = door
    return out


def walk_v2(graph: dict[str, Any], shot_ids: list[str] | None = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """``rc3_scene_graph.walk`` for a stamped graph (SA-P4 B2-1; owner decision Q-B2-3): ``(states, violations)`` with
    ``n + 1`` states in the v1 shape (``project_v1``). ``states[i]`` is shot i's **first frame**, after the cut-time
    changes (a cut-time reblock, an outfit change at a skip cut, movement and time-skip conditions ending);
    ``states[n]`` is the verified scene exit. ``states[i + 1]`` is therefore not the end of shot i when shot i + 1 has
    cut-time changes: the end of a shot is a truncated re-walk, never ``states[i + 1]``. A character in frame whom a door
    the shot opens still hides at its start carries ``unseenBehind`` (the opening's ID; ``_unseen_at_start``).

    ``violations`` are the walk's own findings in the v1 shape (``level`` error for an integrity finding, else
    warning), with v1's ``SHOTS_MISMATCH`` first when ``shot_ids`` differ from the graph's shots. The entry, reference
    and composition findings are not here: they belong to the scene record's ``stateValidation``. A scene the engine did
    not walk fails closed (Q-B2-4)."""
    _require_walked(reader_context(graph), "walk")
    states, exit_state, ctx, reader = _rewalk(graph)
    geo = reader["geo"]
    projected = [project_v1(state, geo) for state in states] + [project_v1(exit_state, geo)]
    scene = sg._scene(graph)
    zones, openings = sg._zones(scene), sg._openings(scene)
    for state, shot in zip(projected, scene.get("shots") or [], strict=False):
        opened = {e.get("target") for _i, e in _applied_in(ctx, reader, shot) if e.get("verb") == "open"}
        for entity_id, opening_id in _unseen_at_start(state, shot, zones, openings, opened).items():
            state["characters"][entity_id]["unseenBehind"] = opening_id
    violations = [{"level": sg.ERROR if f["level"] == "integrity" else sg.WARNING, "code": f["rule"],
                   "shot_id": f.get("shot"), "message": f.get("message")} for f in ctx.findings]
    graph_shots = [s.get("shot_id") for s in sg._scene(graph).get("shots") or []]
    if shot_ids is not None and graph_shots != list(shot_ids):
        violations.insert(0, {"level": sg.ERROR, "code": "SHOTS_MISMATCH", "shot_id": None,
                              "message": f"graph shots {graph_shots} != direction shots {list(shot_ids)}"})
    return projected, violations


def initial_state_reader(graph: dict[str, Any]) -> dict[str, Any]:
    """``rc3_scene_graph.initial_state`` for a stamped graph (SA-P4 B2-1): the verified effective entry (the stamp's
    ``entry``) in the v1 shape, never the graph's own entry (staging's claim). For a scene the engine did not walk it is
    the inherited verified state passed on (Q-B2-4); with nothing inherited there is no verified entry, and it fails
    closed rather than invent one. Named apart from ``initial_state_v2``, the staging payload builder."""
    reader = reader_context(graph)
    if reader["entry"] is None:
        raise StampedGraphError(f"initial_state: a {reader['passthrough']} scene with nothing inherited has no verified entry")
    _checked_state(reader["entry"], "initial_state (stamped entry)")  # SA-P4 P4-F.c-2b: a malformed entry fails closed
    return project_v1(reader["entry"], None if reader["passthrough"] else reader["geo"])


def _checked_state(state: Any, what: str) -> dict[str, Any]:
    """``state`` when its characters, props and openings are mappings and every condition part is well formed (a dict
    with string ``text``, ``kind`` one of ``CONDITION_KINDS`` or None, a temporary part's ``until`` one of ``UNTIL``);
    else ``StampedGraphError`` (Q-B2-2b: malformed data fails closed, it is never read as empty)."""
    if not isinstance(state, dict) or not all(isinstance(state.get(k), dict) for k in ("characters", "props", "openings")):
        raise StampedGraphError(f"{what}: the state is malformed")
    for key in ("props", "openings"):
        bad = [i for i, v in state[key].items() if not isinstance(v, dict)]
        if bad:
            raise StampedGraphError(f"{what}: {key} {bad} are malformed")
    for cid, c in state["characters"].items():
        if not isinstance(c, dict) or not isinstance(c.get("conditions"), list):
            raise StampedGraphError(f"{what}: character {cid!r} is malformed")
        for part in c["conditions"]:
            if not isinstance(part, dict) or not isinstance(part.get("text"), str) \
                    or part.get("kind") not in (*CONDITION_KINDS, None) \
                    or (part.get("kind") == "temporary" and part.get("until") not in (*UNTIL, None)):
                raise StampedGraphError(f"{what}: a condition part of {cid!r} is malformed: {part!r}")
    return state


def _stamped_graph_for(direction_doc: dict[str, Any] | None, shot_id: str, what: str) -> tuple[dict[str, Any], int]:
    """The current stamped graph holding ``shot_id`` and the shot's index, or ``StampedGraphError``. Through
    ``rc3_scene_graph`` a shot no current graph holds never reaches a v2 reader (v1 answers it); this guards a direct
    call."""
    graph = sg._current_graph_with(direction_doc, shot_id)
    if graph is None:
        raise StampedGraphError(f"{what}: no current scene graph holds shot {shot_id!r}")
    reader_context(graph)  # an unstamped graph, or an unreadable stamp, fails closed here
    index = next((i for i, s in enumerate(sg._scene(graph).get("shots") or []) if s.get("shot_id") == shot_id), None)
    if index is None:
        raise StampedGraphError(f"{what}: shot {shot_id!r} is not in the graph")
    return graph, index


def _shot_end_state(graph: dict[str, Any], index: int) -> dict[str, Any]:
    """The verified state at the **end of shot** ``index``: after its last event, before the next shot's cut-time
    changes. A truncated re-walk: the same walk over the shots up to and including ``index`` (the walk is shot by shot,
    so the truncated walk is the full walk's prefix). Never ``walk_v2``'s ``states[index + 1]``, which is the next
    shot's first frame (Q-B2-3). A scene the engine did not walk fails closed (Q-B2-4)."""
    reader = reader_context(graph)
    _require_walked(reader, "end of shot")
    _checked_state(reader["entry"], "end of shot (stamped entry)")
    scene = sg._scene(graph)
    shots = scene.get("shots") or []
    if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < len(shots):
        raise StampedGraphError(f"end of shot: no shot {index!r} in a scene of {len(shots)} shots")
    _states, end, _ctx, _reader = _rewalk({**graph, "scene": {**scene, "shots": shots[:index + 1]}})
    return _checked_state(end, "end of shot")


def shot_end_conditions(graph: dict[str, Any], shot_id: str, entity_id: str) -> list[dict[str, Any]]:
    """The character's typed condition parts at the end of the shot (SA-P4 B2-2), deep copies with every key kept
    (``text``, ``kind``, ``until``, ``source``): the v2 representation, which ``condition_of_v2`` flattens for v1
    callers. ``[]`` for a character not in the scene; ``StampedGraphError`` for a shot not in the graph, an unwalked
    scene or malformed data. Pure; nothing in ``app`` calls it."""
    index = next((i for i, s in enumerate(sg._scene(graph).get("shots") or []) if s.get("shot_id") == shot_id), None)
    if index is None:
        raise StampedGraphError(f"shot_end_conditions: shot {shot_id!r} is not in the graph")
    c = _shot_end_state(graph, index)["characters"].get(entity_id)
    return copy.deepcopy(c["conditions"]) if c is not None else []


def names_for_shot_v2(direction_doc: dict[str, Any] | None, shot_id: str) -> dict[str, str]:
    """``rc3_scene_graph.names_for_shot`` for a stamped graph (SA-P4 B2-2): entity ID to name for every character of
    the **verified entry** (the stamp's ``entry``, never the graph's own entry), present or not, inherited characters
    staging left out included. Names never change during a walk. An empty or missing name is skipped, as in v1. Fails
    closed (Q-B2-2a, Q-B2-2b) for an unwalked scene, a malformed ``characters`` mapping or character, or a name that is
    set but is not a string."""
    graph, _index = _stamped_graph_for(direction_doc, shot_id, "names_for_shot")
    reader = reader_context(graph)
    _require_walked(reader, "names_for_shot")
    return _entry_names(reader, "names_for_shot")


def _entry_names(reader: dict[str, Any], what: str) -> dict[str, str]:
    """Entity ID to name for every character of the stamp's **verified entry** (``names_for_shot_v2``; also the hands-off
    door's cast, D-6). An empty or missing name is skipped; fails closed for a malformed mapping, character or name."""
    characters = reader["entry"].get("characters") if isinstance(reader["entry"], dict) else None
    if not isinstance(characters, dict):
        raise StampedGraphError(f"{what}: the verified entry's characters are malformed")
    names: dict[str, str] = {}
    for cid, c in characters.items():
        if not isinstance(c, dict):
            raise StampedGraphError(f"{what}: character {cid!r} is malformed")
        name = c.get("name")
        if name is None or name == "":
            continue
        if not isinstance(name, str):
            raise StampedGraphError(f"{what}: the name of {cid!r} is not text: {name!r}")
        names[cid] = name
    return names


def condition_of_v2(direction_doc: dict[str, Any] | None, shot_id: str, entity_id: str) -> str:
    """``rc3_scene_graph.condition_of`` for a stamped graph (SA-P4 B2-2): the character's visible condition at the
    **end of the shot** (``_shot_end_state``), as the v1 string ``project_v1`` gives (Q-B2-2c: parts joined with
    ``"; "``; Q-B2-2d: an untyped part's text included). ``""`` for a character not in the scene, as in v1. The typed
    parts are ``shot_end_conditions``. Fails closed for an unwalked scene or malformed data."""
    graph, index = _stamped_graph_for(direction_doc, shot_id, "condition_of")
    end = _shot_end_state(graph, index)
    if entity_id not in end["characters"]:
        return ""
    return project_v1(end)["characters"][entity_id]["condition"]


def _first_frame_for(direction_doc: dict[str, Any] | None, shot_id: str,
                     what: str) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
    """``(graph, shot, first-frame state, reader)`` for a frame reader (SA-P4 B2-3): the shot's first frame from
    ``walk_v2`` (Q-B2-3), in the v1 shape. Fails closed (Q-B2-3d) for no current stamped graph or shot, an unwalked
    scene, a malformed stamped state, or ``in_frame`` that is not a list of dicts."""
    graph, index = _stamped_graph_for(direction_doc, shot_id, what)
    reader = reader_context(graph)
    _require_walked(reader, what)
    _checked_state(reader["entry"], f"{what} (stamped entry)")
    shot = sg._scene(graph)["shots"][index]
    in_frame = shot.get("in_frame")
    if in_frame is not None and (not isinstance(in_frame, list) or not all(isinstance(i, dict) for i in in_frame)):
        raise StampedGraphError(f"{what}: the in_frame of shot {shot_id!r} is malformed")
    return graph, shot, walk_v2(graph)[0][index], reader


def places_for_shot_v2(direction_doc: dict[str, Any] | None, shot_id: str, first_frame: bool = False) -> list[str]:
    """``rc3_scene_graph.places_for_shot`` for a stamped graph (SA-P4 B2-3): the descriptions of every zone the shot
    shows, from the shot's **first frame** (``walk_v2``; never the previous shot's end). v1's selection is kept: each
    in-frame character's zone in frame order without repeats, or the scene's first zone when nobody is in frame;
    ``first_frame`` keeps only who is present at the start (a close-up only its subject). The text is staging's own
    geography description, as in v1 (owner decision Q-B2-3a); a zone it does not describe is left out.

    E2E 2026-11-18 (owner: "Pause, fix code first"), revising Q-B2-3a for the far side of an opening: a space outside
    a door that staging does not describe takes the room's own words for it (``_outside_places``: "outside the front
    door"), so the zone view can send the hallway picture; and a shot across the door whose foreground stands outside
    is seen from outside (``_camera_side``)."""
    graph, shot, state, reader = _first_frame_for(direction_doc, shot_id, "places_for_shot")
    scene = sg._scene(graph)
    zones = sg._zones(scene)
    outside = _outside_places(zones, sg._openings(scene), reader.get("geo"))
    described = {**zones, **outside}
    in_frame, shown, zone_id = sg._on_screen(state, shot, zones, first_frame)
    ids = list(dict.fromkeys(shown)) or ([zone_id] if zone_id else [])
    ids = _camera_side(ids, in_frame, state, outside)
    return [described[z]["description"] for z in ids if (described.get(z) or {}).get("description")]


def _outfits_changed_in_scene(graph: dict[str, Any], reader: dict[str, Any]) -> set[str]:
    """The characters whose outfit the **verified** walk changed in this scene (owner decision Q-B2-3b): an applied
    ``change_outfit`` (provenance ``event`` at the exit, a cut-time change included) or an exit outfit that differs from
    the verified entry's (an owner-accepted change). A ``change_outfit`` the walk rejected changes nothing."""
    _states, exit_state = effective_states(graph)
    _checked_state(exit_state, "look_for_shot (scene exit)")
    entry = reader["entry"]["characters"]
    prov = exit_state.get("prov") if isinstance(exit_state.get("prov"), dict) else {}
    return {cid for cid, c in exit_state["characters"].items()
            if (prov.get(f"c:{cid}:outfit") or {}).get("provenance") == "event"
            or c.get("outfit") != (entry.get(cid) or {}).get("outfit")}


def _first_frame_outfit_changed(character: dict[str, Any]) -> bool:
    """Whether the verified first-frame state marks the outfit as changed from the sheet. Under ``sheet_look``, STAGING
    prints the outfit exactly then (``compile_staging_v2``) and LOOK leaves the sheet costume out exactly then
    (``look_for_shot_v2``, QF-6), so the two blocks never name two outfits."""
    return bool(character.get("outfitChanged"))


def look_for_shot_v2(direction_doc: dict[str, Any] | None, shot_id: str, first_frame: bool = False,
                     cards: dict[str, dict[str, Any]] | None = None, approved: dict[str, dict[str, Any]] | None = None,
                     only_approved: bool = False) -> str | None:
    """``rc3_scene_graph.look_for_shot`` for a stamped graph (SA-P4 B2-3): the LOOK block from the shot's **first
    frame** (``walk_v2``). v1's selection and rendering are kept: ``first_frame`` keeps who is present at the start (a
    close-up only its subject), otherwise every listed character the state knows; a character whose look an event
    changed (``appearance``) is left to STAGING; a missing name falls back to the ID; a card gives its look line, else
    the sheet's identity phrases. The costume is left out only from the verified walk, never on staging's claim alone:
    when the walk changed that character's outfit in this scene (Q-B2-3b), or when the shot's verified first frame
    already has it changed (``outfitChanged``, carried over a continuous scene boundary; QF-6, SA-P4 P4-F.a-4), which
    is when STAGING prints the outfit itself. ``approved`` and ``only_approved`` (C-06) as in v1: an approved look's
    line in place of the card or sheet line, its costume left out exactly where a card's is."""
    from app.core import rc3_sheet_cards

    graph, shot, state, reader = _first_frame_for(direction_doc, shot_id, "look_for_shot")
    if approved:
        from app.core import rc4_approved_look

        approved = rc4_approved_look.follow_staging(approved, state)  # PV12-F1: carried things as staged here
    described = sg.sheet_descriptions(direction_doc)
    shown = sg.first_frame_cast(state, shot) if first_frame else shot.get("in_frame") or []
    changed: set[str] | None = None
    lines = []
    for item in shown:
        entity_id = item.get("entity_id")
        c = state["characters"].get(entity_id)
        if not c or c.get("appearance"):
            continue
        name = c.get("name") or entity_id
        look = (approved or {}).get(entity_id)
        card = (cards or {}).get(entity_id)
        if look is None and only_approved:
            continue
        if look is not None or card:
            if changed is None:
                changed = _outfits_changed_in_scene(graph, reader)
            costume = entity_id not in changed and not _first_frame_outfit_changed(c)  # Q-B2-3b, QF-6
            if look is not None:
                from app.core import rc4_approved_look

                line = rc4_approved_look.line(name, look, costume=costume)
            else:
                line = rc3_sheet_cards.look_line(name, card, costume=costume)
            if line:
                lines.append(line)
            continue
        text = sg.identity_text(described.get(entity_id))
        if text:
            lines.append(f"{name}: {text}.")
    if not lines:
        return None
    return "\n".join(["LOOK (keep exactly, as on each character's sheet):", *lines])


def _verified_performance_inputs(graph: dict[str, Any], shot: dict[str, Any],
                                 what: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """``(reader, performances)`` for a shot that exists in ``graph`` and has performances (SA-P4 B2-4). Fails closed
    for an unreadable stamp, a scene the engine did not walk (Q-B2-4), a malformed stamped state, or ``in_frame`` /
    ``performances`` that are not lists of dicts (Q-B2-3d)."""
    reader = reader_context(graph)
    _require_walked(reader, what)
    _checked_state(reader["entry"], f"{what} (stamped entry)")
    in_frame = shot.get("in_frame")
    if in_frame is not None and (not isinstance(in_frame, list) or not all(isinstance(i, dict) for i in in_frame)):
        raise StampedGraphError(f"{what}: the in_frame of shot {shot.get('shot_id')!r} is malformed")
    performances = shot["performances"]
    if not isinstance(performances, list) or not all(isinstance(p, dict) for p in performances):
        raise StampedGraphError(f"{what}: the performances of shot {shot.get('shot_id')!r} are malformed")
    return reader, performances


def compile_performance_v2(graph: dict[str, Any], shot_id: str, names: dict[str, str],
                           first_frame: bool = False, face_hidden: set[str] | None = None,
                           start_frame: bool = False) -> str | None:
    """``rc3_scene_graph.compile_performance`` for a stamped graph (SA-P4 B2-4): v1's PERFORMANCE block over verified
    state. v1's rendering is kept exactly (order, ``describe`` / ``contrast`` / ``known_path``, ``_path_text``, the
    ``_ID_LIKE`` gaze rule, ``_name``, the name merge order). Verified state gives the entry's prop and character names
    and, with ``first_frame``, the shot's first-frame presence and cast (``walk_v2``); zone and door names are staging's
    geography descriptions, as in v1 (Q-B2-4b).

    ``performance_for_shot`` asks every graph of a direction for the shot, so a shot this graph does not hold, or one
    with no performances, is ``None`` before the stamp is read or checked, even on a malformed or unwalked stamp
    (Q-B2-4a). Otherwise malformed state, ``in_frame`` or ``performances`` and an unwalked scene fail closed.

    ``face_hidden`` (C-01, PC-12): as in v1, a face-hidden character's line is ``sg.hidden_face_sentence``.

    ``start_frame`` (CD-109 G, ``rc3_step45_consistency_enabled``; with ``first_frame`` only): the keyframe is the
    shot's start, so "looking at" follows the first frame's facing where it names something other than the
    performance's gaze (S02_SH02 of the 2026-12-09 demo: facing the phone, "looking at" the front door), and the intent,
    which may describe what happens later in the shot, is labelled as the whole shot's ("Over the shot: …; this frame
    is its start."). False: as before."""
    from app.prompts.rc3_performance_lexicon import contrast, describe, known_path

    scene = sg._scene(graph)
    shot = next((s for s in scene.get("shots") or [] if s.get("shot_id") == shot_id), None)
    if not shot or not shot.get("performances"):
        return None
    reader, performances = _verified_performance_inputs(graph, shot, "compile_performance")
    entry = project_v1(reader["entry"])
    names = {
        **{p: v["description"] for p, v in entry["props"].items() if v.get("description")},
        **{z.get("zone_id"): z.get("description") for z in (scene.get("geography") or {}).get("zones") or []},
        **{o.get("opening_id"): o.get("description") for o in (scene.get("geography") or {}).get("openings") or []
           if o.get("description")},
        **names,
        **{c: v["name"] for c, v in entry["characters"].items() if v.get("name")},
    }
    order = [i.get("entity_id") for i in shot.get("in_frame") or []]
    start_state: dict[str, Any] | None = None
    if first_frame:
        start_state = walk_v2(graph)[0][(scene.get("shots") or []).index(shot)]
        at_start = start_state["characters"]
        shown = {i.get("entity_id") for i in sg.first_frame_cast(start_state, shot)}
        listed = {i.get("entity_id") for i in shot.get("in_frame") or []}
        performances = [p for p in performances
                        if p.get("entity_id") not in at_start
                        or (at_start[p.get("entity_id")]["present"]
                            and (p.get("entity_id") in shown or p.get("entity_id") not in listed))]
        if not performances:
            return None
    perfs = sorted(
        performances,
        key=lambda p: order.index(p.get("entity_id")) if p.get("entity_id") in order else len(order),
    )
    lines = ["PERFORMANCE (keep exactly):"]
    for p in perfs:
        entity_id = p.get("entity_id")
        if face_hidden and entity_id in face_hidden:
            lines.append(sg.hidden_face_sentence(p, names))
            continue
        start = p.get("start_nuance") or p.get("nuance")
        end = p.get("end_nuance") or p.get("nuance")
        path = known_path(p.get("nuance_path"))
        if first_frame:
            start = start or (path[0].get("nuance") if path else None)
            end = start
            cues = describe(start, p.get("intensity"))
        elif len(path) >= 2:
            cues = sg._path_text(path, p.get("intensity"), describe)
        else:
            cues = describe(start, p.get("intensity"))
            if end and end != start:
                cues += f", shifting to {describe(end, p.get('intensity'))}"
        parts = [f"{sg._name(entity_id, names)}: {cues}"]
        gaze = p.get("gaze")
        at_start = start_frame and first_frame and start_state is not None
        if at_start:
            gaze = _start_gaze(gaze, (start_state["characters"].get(entity_id) or {}).get("facing"), names,
                               start_state)
        if gaze and (gaze in names or not sg._ID_LIKE.fullmatch(str(gaze))):
            parts.append(f"looking at {sg._name(gaze, names).rstrip('.')}")
        sentence = "; ".join(parts) + "."
        if p.get("intent") and at_start:
            sentence += f" Over the shot: {p['intent'].rstrip('.')}; this frame is its start."
        elif p.get("intent"):
            sentence += f" Intent: {p['intent'].rstrip('.')}."
        not_cues = contrast(end or start)
        if not_cues:
            sentence += f" Not {not_cues}."
        lines.append(sentence)
    return "\n".join(lines)


def _start_gaze(gaze: Any, facing: Any, names: dict[str, str], state: dict[str, Any]) -> Any:
    """CD-109 G: what a character looks at in the shot's first frame: its facing there when that names something (an
    ID PERFORMANCE can name, or words that are no ID) and differs from the performance's ``gaze``; else ``gaze``. A
    door faced while the gaze is on someone present is the body's direction, not what the eyes are on (two people
    face the door between them and look at each other): the gaze stays."""
    if not isinstance(facing, str) or not facing.strip() or facing == gaze:
        return gaze
    if facing in (state.get("openings") or {}) and (state["characters"].get(gaze) or {}).get("present"):
        return gaze
    if facing in names or not sg._ID_LIKE.fullmatch(facing):
        return facing
    return gaze


def _verified_shot_inputs(graph: dict[str, Any], shot: dict[str, Any], what: str) -> dict[str, Any]:
    """The reader context for a shot that exists in ``graph`` (SA-P4 P4-F.a). Fails closed for an unreadable stamp, a
    scene the engine did not walk (Q-B2-4), a malformed stamped state, or ``in_frame`` / ``events`` that are not lists
    of dicts (Q-B2-3d)."""
    reader = reader_context(graph)
    _require_walked(reader, what)
    _checked_state(reader["entry"], f"{what} (stamped entry)")
    for key in ("in_frame", "events"):
        value = shot.get(key)
        if value is not None and (not isinstance(value, list) or not all(isinstance(i, dict) for i in value)):
            raise StampedGraphError(f"{what}: the {key} of shot {shot.get('shot_id')!r} is malformed")
    return reader


_LEADING_ARTICLES = re.compile(r"^(?:(?:the|a|an)\s+|\S+'s\s+)+")


def _plain(text: Any) -> str:
    """A description for comparing with another: lower case, punctuation and leading articles or possessives dropped
    ("The host's shoulder bag." → "shoulder bag"). Text only: it decides what is printed, never what is true."""
    words = re.sub(r"[^\w\s']", " ", str(text or "").lower().replace("’", "'")).strip()
    return re.sub(r"\s+", " ", _LEADING_ARTICLES.sub("", words)).strip()


def _door_name(opening_id: Any, openings: dict[str, Any], geo: dict[str, Any] | None) -> str | None:
    """D5 V2-4, QF-W: staging's description of the opening, else the Bible object's name (the stamp's room geometry),
    never an ID: None when neither names it."""
    for value in ((openings.get(opening_id) or {}).get("description"),
                  (((geo or {}).get("openings") or {}).get(opening_id) or {}).get("name")):
        text = str(value or "").strip().rstrip(".")
        if text:
            return text
    return None


def door_names(graph: dict[str, Any]) -> dict[str, str]:
    """``{opening ID: the name STAGING's door lines give it}`` (``_door_name``; an older graph has only staging's own); a door nobody
    names is left out."""
    openings = sg._openings(sg._scene(graph))
    geo = reader_context(graph).get("geo") if stamp_of(graph) is not None else None
    keys = [*openings, *((geo or {}).get("openings") or {})]
    return {str(k): name for k in keys if (name := _door_name(k, openings, geo))}


def door_looks(graph: dict[str, Any]) -> dict[str, str]:
    """``{opening ID: its look}`` from the stamp's room geometry (``_door_look``); {} for an older graph."""
    geo = reader_context(graph).get("geo") if stamp_of(graph) is not None else None
    return {str(k): look for k in (geo or {}).get("openings") or {} if (look := _door_look(k, "", geo))}


def _door_look(opening_id: Any, door: str, geo: dict[str, Any] | None) -> str | None:
    """E2E 2026-11-18: how the door looks, from the Bible object's description in the stamp's room geometry ("light
    brown wooden door, glass panel, silver handle, wooden frame"), or None: no description, or only its name again.
    A stamp made before the geometry carried it has none, and prints as before."""
    look = str((((geo or {}).get("openings") or {}).get(opening_id) or {}).get("look") or "").strip().rstrip(".")
    return look if look and look.lower() != door.lower() else None


# A note the room's geometry adds to an outside space's label for the engine, never for a picture.
_MODEL_NOTE = re.compile(r"\s*\((?:not modell?ed)\)\s*$", re.IGNORECASE)


def _the(text: str) -> str:
    """"door" as it reads after "outside": "the door"; a name with its own article or owner as it is, a leading article
    lowered ("The door" → "the door", "Narin's front door" unchanged)."""
    head, _, rest = text.partition(" ")
    if head in ("The", "A", "An") and rest:
        return f"{head.lower()} {rest}"
    if head.lower() in ("the", "a", "an") or head.endswith(("'s", "’s")):
        return text
    return f"the {text}"


def _roomless(geo: dict[str, Any] | None) -> bool:
    """CD-105: the stamp's room geometry says the place has no Bible room (``derive_room``'s ``roomless``); a stamp
    with no geometry has no room either."""
    return bool((geo or {}).get("roomless", not geo))


def _outside_places(zones: dict[str, Any], openings: dict[str, Any],
                    geo: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """E2E 2026-11-18 (owner: "Pause, fix code first"): the far side of a room's opening as a described place,
    ``{space id: {description, outside}}``. Constrained staging uses the room's own zones, so the hallway outside the
    front door is only an endpoint (``ext_z_door``) with no zone description. Every reader left it out: keyframes were
    sent the room picture, and STAGING never said where the visitor stood, so he was drawn inside the room (사방신 ep.1
    frames 2-4, 2-6, 2-7, 3-1, 3-2).

    The description is the room geometry's label for the space (its "(not modelled)" note dropped), else "outside
    {the door}" from the opening's name. A space the scene describes as a zone is left to the zone; an opening neither
    staging nor the Bible names gives no place (never an ID)."""
    out: dict[str, dict[str, Any]] = {}
    for space_id, space in ((geo or {}).get("spaces") or {}).items():
        if not isinstance(space_id, str) or space_id in zones or not isinstance(space, dict):
            continue
        label = _MODEL_NOTE.sub("", str(space.get("label") or "")).strip().rstrip(".")
        if not label:
            door = _door_name(space.get("opening_id"), openings, geo)
            label = f"outside {_the(door)}" if door else ""
        if label:
            out[space_id] = {"zone_id": space_id, "description": label, "outside": True}
    for opening_id, opening in {**((geo or {}).get("openings") or {}), **openings}.items():
        door = _door_name(opening_id, openings, geo)
        if not door or not isinstance(opening, dict):
            continue
        for side in opening.get("between") or []:
            if isinstance(side, str) and side and side not in zones and side not in out:
                out[side] = {"zone_id": side, "description": f"outside {_the(door)}", "outside": True}
    return out


def _side_of(zone: Any, zones: dict[str, Any], outside: dict[str, dict[str, Any]], across: bool) -> str | None:
    """E2E 2026-11-18: which side of the door an in-frame character stands on, for STAGING. Someone outside always
    gets the outside place; someone inside only in a shot that also shows someone outside ("inside, in the front-door
    area"). Otherwise None, as before."""
    if zone in outside:
        return outside[zone]["description"]
    described = (zones.get(zone) or {}).get("description") if across and zone else None
    if not described:
        return None
    text = str(described).strip().rstrip(".")
    head = text.split(" ", 1)[0].lower()
    if head == "inside":
        return text  # "inside the front door" already says it
    if head in ("in", "at", "by", "near", "on", "under", "beside", "next"):
        return f"inside, {text}"
    return f"inside, in {_the(text)}"


_SIDE_WORDS = ("outside", "inside", "in", "at", "by", "near", "on", "under", "beside", "next", "beyond", "behind")


def _at(text: str) -> str:
    """A place as it reads after "arrives" or "appears": "outside the front door" as it is, "hallway" → "in the
    hallway"."""
    return text if text.split(" ", 1)[0].lower() in _SIDE_WORDS else f"in {_the(text)}"


def _camera_side(ids: list[str], in_frame: list[dict[str, Any]], state: dict[str, Any],
                 outside: dict[str, dict[str, Any]], zone_of: Any = None) -> list[str]:
    """E2E 2026-11-18: a shot across an opening is seen from the side of its foreground. When everyone in the
    foreground stands outside, the camera stands outside too (frame 2-6: over Baek Eunho's shoulder in the hallway,
    Narin in her doorway), so the outside alone is the place. Otherwise every place stays, and the zone view keeps the
    room picture that shows the door between them (QA Q2's SH009). ``zone_of(entity_id)`` is where each one stands
    (default: the state's zone; a clip's STAGING passes where an arrival takes them)."""
    if len(ids) < 2 or not any(z in outside for z in ids):
        return ids
    zone_of = zone_of or (lambda entity_id: state["characters"][entity_id]["zone"])
    near = [zone_of(i["entity_id"]) for i in in_frame
            if i.get("depth") == "fore" and i.get("entity_id") in state["characters"]]
    if near and all(z in outside for z in near):
        return [z for z in ids if z in outside]
    return ids


def _item_text(prop: dict[str, Any] | None, prop_id: str, continuity: bool, sheet_look: bool) -> str | None:
    """D7 A6: a prop as v1 prints a held one (``_held_text``: its description, with its condition under
    ``continuity``), or None when it has no description: a prop ID never prints."""
    if not prop or not str(prop.get("description") or "").strip():
        return None
    return sg._held_text(prop, prop_id, continuity, sheet_look)


def _applied_events(graph: dict[str, Any], reader: dict[str, Any], shot: dict[str, Any]) -> list[tuple[int, dict[str, Any]]]:
    """``(index, event)`` for each of the shot's in-shot events the **verified** walk applied (QF-2): after the cut-time
    head (reblocks, and an outfit change opening a skip shot: D8 R1, R8), and either raising no integrity finding or
    accepted by the owner where acceptable (OD-1). Read from the re-walk's own items and answers, never re-decided here."""
    _states, _exit, ctx, _reader = _rewalk(graph)
    return _applied_in(ctx, reader, shot)


def _applied_in(ctx: _Ctx | None, reader: dict[str, Any], shot: dict[str, Any]) -> list[tuple[int, dict[str, Any]]]:
    """``_applied_events`` with the re-walk's ``ctx`` given (one re-walk for many shots: ``_hands_off_how``)."""
    events = shot.get("events") or []
    out = []
    for j in range(_cut_time_head(events, (shot.get("transition_in") or {}).get("kind")), len(events)):
        item_id = _item_id(reader["sceneId"], ["event", shot.get("shot_id"), j])
        item = ctx.items.get(item_id)
        if item is not None:
            answer = ctx.answer(item_id)
            if not (answer and answer.get("answer") == "accept_staged" and not (set(item["rules"]) & _NEVER_ACCEPTED)):
                continue  # rejected, or awaiting the owner's answer: not a fact
        out.append((j, events[j]))
    return out


def _hands_off_how(graph: dict[str, Any], reader: dict[str, Any], index: int, opening_id: Any, blocker: Any,
                   position: Any) -> str | None:
    """Hands off the door (``rc3_door_hands_off``, active only): how ``blocker`` blocks ``opening_id`` at the start of
    shot ``index`` (``FOOT``, ``BODY`` or None), from the events the verified walk applied (review M-1: a rejected or
    pending event is no fact), their targets resolved, each clause credited to whoever the verified entry's names say
    does it (D-6); None unless the door is ajar there, or the scene was not walked. Off, or not ajar: no walk at all.

    D-7 (owner 2026-12-15): the walk, the names and each answer are kept in the active hands-off record
    (``rc3_step5_request_fixes.hands_off_cache``) under the graph's content digest, so a scene is walked once per job,
    not once per blocked door at each of the four call sites (STAGING, the keyframe check, the facts' start and end)."""
    if not _hands_off.active() or position != "ajar" or not blocker:
        return None
    cache = _fixes.hands_off_cache()
    key = _graph_digest(graph)
    answer_key = ("how", key, index, opening_id, blocker)
    if cache is not None and answer_key in cache:
        return cache[answer_key]
    walked = cache.get(("walk", key)) if cache is not None else None
    if walked is None:
        _states, _exit, ctx, _reader = _rewalk(graph)
        walked = (ctx, _entry_names(reader, "hands off the door") if ctx is not None else {})
        if cache is not None:
            cache[("walk", key)] = walked
    ctx, names = walked
    if ctx is None:
        how = None
    else:
        geo = reader["geo"]
        how = _hands_off.instrument(sg._scene(graph), index, opening_id, blocker,
                                    applied=lambda shot: [e for _j, e in _applied_in(ctx, reader, shot)],
                                    resolve=lambda target: resolve_opening(geo, target)[0], names=names)
    if cache is not None:
        cache[answer_key] = how
    return how


def _graph_digest(graph: dict[str, Any]) -> str:
    """The graph's content, as a key (D-7): the same scene read twice in a job is walked once; a changed graph, never
    a stale walk."""
    return hashlib.sha256(json.dumps(graph, sort_keys=True, default=str, ensure_ascii=False).encode()).hexdigest()


_OBJECT_OR_PLACE = {"damage": "is damaged", "destroy": "is destroyed", "repair": "is repaired", "burn": "catches fire",
                    "flood": "floods"}
_ABILITY_OR_IDENTITY = {"use_ability": "uses {}", "lose_ability": "loses {}", "gain_ability": "gains {}",
                        "switch_identity": "becomes {}", "transform": "transforms into {}"}


def _event_sentence_v2(event: dict[str, Any], say: Any, contained: dict[str, Any], props: dict[str, Any],
                       outside: dict[str, dict[str, Any]] | None = None) -> str | None:
    """One applied event as a sentence (QF-W; v1's wording for the verbs QF-W does not change), or None when a name it
    needs would be an ID: an event never prints an ID. ``say`` names an ID or returns None; ``contained`` is each
    prop's container as the shot's applied events leave it so far.

    E2E 2026-11-18 (owner: clip 2-4 showed Baek Eunho inside Narin's room): an arrival on the far side of a door
    (``outside``, from ``_outside_places``) reads "{name} arrives outside the front door" / "appears outside …". It
    read "comes in", with no place, so the clip drew him coming into the room."""
    verb, target, to = event.get("verb"), event.get("target"), event.get("to")
    if verb in sg._ARRIVE and isinstance(to, str) and to in (outside or {}):
        actor = say(event.get("actor"))
        if actor is None:
            return None
        return f"{actor} {'arrives' if verb == 'enter' else 'appears'} {_at(outside[to]['description'])}"
    if verb == "reblock":
        return None  # D8 R1: a reblock is never action, even one the owner accepted away from the cut
    untold = bool(event.get(_first.UNTOLD))
    actor = None if untold else say(event.get("actor"))
    thing = say(target) if target is not None else None
    place = say(to) if to is not None else None
    if verb in _OBJECT_OR_PLACE or verb == "extinguish":
        where = thing or ("the place" if target is None else None)
        if where is None:
            return None
        return f"the fire at {where} goes out" if verb == "extinguish" else f"{where} {_OBJECT_OR_PLACE[verb]}"
    if verb in ("injure", "heal"):
        who = thing or actor
        return f"{who} {'is hurt' if verb == 'injure' else 'heals'}" if who else None
    if untold:
        return _first.happens(event, thing, place)
    if actor is None:
        return None
    if verb in _ABILITY_OR_IDENTITY:
        detail = str(event.get("detail") or "").strip()
        if not detail or sg._ID_LIKE.fullmatch(detail):
            return None  # W7/W8 name the ability or identity by its ID
        return f"{actor} {_ABILITY_OR_IDENTITY[verb].format(detail)}"
    if verb == "enter":
        return f"{actor} comes in" + (f" to {place}" if place else "")
    if verb == "appear":
        return f"{actor} appears" + (f" in {place}" if place else "")
    if verb in ("exit", "disappear"):
        return f"{actor} {'leaves' if verb == 'exit' else 'disappears'}"
    if verb == "move":
        return f"{actor} moves" + (f" to {place}" if place else "")
    if verb == "turn":
        toward = thing or place
        return f"{actor} turns toward {toward}" if toward else None
    if verb in ("sit", "stand", "lie"):
        return f"{actor} {({'sit': 'sits down', 'stand': 'stands up', 'lie': 'lies down'})[verb]}"
    if verb == _first.KNEEL:
        return f"{actor} kneels down"
    if verb == "fall":
        if sg.is_fall(event.get("detail")):
            return f"{actor} falls"
        return f"{actor} bumps into {thing or 'something'}, staying on their feet"
    if verb == "pick_up":
        if thing is None:
            return None
        container = say(contained.get(target)) if contained.get(target) else None
        if container:
            return f"{actor} takes {thing} out of {container}"  # D7 A6, M45
        return f"{actor} {'puts on' if event.get('carry') == 'worn' else 'picks up'} {thing}"
    if verb == "put_down":
        if thing is None:
            return None
        if to in props:
            return f"{actor} puts {thing} in {place}" if place else None
        return f"{actor} puts down {thing}"
    if verb == "hand_over":
        return f"{actor} hands {thing} to {place}" if thing and place else None
    if verb in ("open", "close"):
        return f"{actor} {verb}s {thing}" if thing else None
    if verb == "block":
        if not thing:
            return None
        # S2-A A2: blocking, never "holds … open" (staging's event names no hand)
        return _fixes.block_sentence(actor, thing) if _fixes.active() else f"{actor} holds {thing} open"
    if verb == "unblock":
        if not thing:
            return None
        # S2-A fix pass L-1: the end of a block, without hands
        return _fixes.unblock_sentence(actor, thing) if _fixes.active() else f"{actor} lets go of {thing}"
    if verb == "cross":
        if to is not None and place is None:
            return None  # QF-W: a crossing to a place staging does not describe is left out
        door = thing or "the doorway"
        return f"{actor} goes through {door}" + (f" to {place}" if place else "")
    if verb == "set_condition":
        parts = [str(p.get("text")).strip().rstrip(".") for p in event.get("conditions") or []
                 if isinstance(p, dict) and str(p.get("text") or "").strip()]
        return f"{actor} becomes {' and '.join(parts)}" if parts else None
    if verb == "change_outfit":
        return f"{actor} is now wearing {event.get('outfit') or 'other clothes'}"  # an in-shot change; never a cut's
    if verb in ("hug", "push"):
        return f"{actor} {'hugs' if verb == 'hug' else 'pushes'} {thing}" if thing else None
    if verb == "change_hair":
        return f"{actor}'s hair is now {event.get('detail') or 'different'}"
    return None


def _namer(names: dict[str, str], zones: dict[str, Any], openings: dict[str, Any], geo: dict[str, Any] | None,
           state: dict[str, Any]) -> Any:
    """``say(value)``: the ID-safe name STAGING and visual QA give an ID (P4-F.a-3, shared in P4-F.b): a door by
    ``_door_name``, a zone by staging's description, a prop or character by ``names``, free text as itself; None rather
    than an ID. ``names`` is the merged prop and character names; ``state`` is the shot's verified state."""
    doors = {**((geo or {}).get("openings") or {}), **openings}  # every opening the scene or its room knows

    def say(value: Any) -> str | None:
        """A name for an ID, or the text itself when it is words; None rather than an ID."""
        if not isinstance(value, str):
            return None
        if value in doors:
            return _door_name(value, openings, geo)
        if value in zones:
            return str((zones.get(value) or {}).get("description") or "").strip().rstrip(".") or None
        if value in names:
            return str(names[value] or "").strip().rstrip(".") or None
        text = value.strip()
        if not text or value in state["characters"] or value in state["props"] or sg._ID_LIKE.fullmatch(text):
            return None
        return text.rstrip(".")

    return say


def _applied_sentences(applied: list[tuple[int, dict[str, Any]]], say: Any, state: dict[str, Any],
                       outside: dict[str, dict[str, Any]] | None = None) -> list[tuple[int, dict[str, Any], str | None]]:
    """``(index, event, sentence or None)`` for each applied event in order (P4-F.a-3, shared in P4-F.b), following
    each item in and out of its containers through the shot, so "takes X out of Y" reads the container the shot's
    earlier events left it in. ``state`` is the shot's first frame; ``outside`` the far side of each door
    (``_outside_places``), for an arrival there."""
    contained = {pid: p.get("contained_in") for pid, p in state["props"].items()}
    out = []
    for index, event in applied:
        sentence = _first.told(event) or _event_sentence_v2(event, say, contained, state["props"], outside)
        if event.get("verb") == "pick_up":
            contained[event.get("target")] = None
        elif event.get("verb") == "put_down" and event.get("to") in state["props"]:
            contained[event.get("target")] = event.get("to")
        out.append((index, event, sentence))
    return out


def _timed_events(graph: dict[str, Any], reader: dict[str, Any], shot: dict[str, Any], start: dict[str, Any],
                  applied: list[tuple[int, dict[str, Any]]] | None = None) -> list[tuple[int, dict[str, Any], str]]:
    """``(index, event, sentence)`` for each event of ``shot`` the clip check times (QFB-7): a Foley event the verified
    walk applied in the shot (never the cut-time head, never a rejected or unanswered one) whose STAGING sentence needs
    no ID. The one definition of the timed set: the v2 clip check asks for these, and the sound and vocal plans cue only
    these (owner decision QFD-4), keyed by the staged index. ``start`` is the shot's first frame (v1 shape)."""
    from app.core.rc3_sound_plan import FOLEY_VERBS

    scene = sg._scene(graph)
    applied = _applied_events(graph, reader, shot) if applied is None else applied
    names = {**{p: v["description"] for p, v in start["props"].items() if v.get("description")},
             **{c: v["name"] for c, v in start["characters"].items() if v.get("name")}}
    zones, openings = sg._zones(scene), sg._openings(scene)
    say = _namer(names, zones, openings, reader["geo"], start)
    outside = _outside_places(zones, openings, reader["geo"])  # E2E 2026-11-18: "arrives outside the front door"
    return [(index, event, sentence) for index, event, sentence in _applied_sentences(applied, say, start, outside)
            if event.get("verb") in FOLEY_VERBS and sentence]


def _condition_text(character: dict[str, Any], sheet_look: bool) -> str:
    """The condition text STAGING prints for a character (SA-S5, Q-B2-2c/d; shared with visual QA in P4-F.b): the
    typed parts' text joined with "; ", a neutral part left out under ``sheet_look``; "" for none. The caller strips
    a final period, as STAGING always has."""
    return "; ".join(str(p.get("text")) for p in character.get("conditions") or []
                     if p.get("text") and not (sheet_look and sg.is_neutral_condition(p.get("text"))))


_CAPITAL_WORD = re.compile(r"[A-Z][a-z]+(?:-[a-z]+)*")


def _carry_mid(text: str) -> str:
    """CD-105 (review R-6): a description as it reads mid-sentence: a leading article dropped, and a capital first word
    followed by a lower-case one lowered ("Tiled entryway …" → "tiled entryway …"); a possessive or a name followed by
    another capital word ("Mina's flat", "Seoul Station concourse") as it is."""
    text = re.sub(r"^(?:the|a|an)\s+", "", text.strip(), flags=re.IGNORECASE)
    head, _, rest = text.partition(" ")
    if _CAPITAL_WORD.fullmatch(head) and rest[:1].islower():
        return head.lower() + " " + rest
    return text


def _carry_the(text: str) -> str:
    """CD-105: "the {description}" mid-sentence (``_carry_mid``); a possessive name as it is ("Mina's front door"); a
    description that opens with a place word as a phrase of its own, that word lowered ("outside Mina's front door, in
    the building corridor"; spot-check S-2)."""
    mid = _carry_mid(text)
    head, _, rest = mid.partition(" ")
    if head.lower() in _SIDE_WORDS:
        return f"{head.lower()} {rest}".strip()
    return mid if head.endswith(("'s", "’s")) else f"the {mid}"


def _carry_at(text: str) -> str:
    """CD-105: "in the {zone}", or the zone as it reads when it opens with a place word ("outside the front door")."""
    the = _carry_the(text)
    return the if the.split(" ", 1)[0] in _SIDE_WORDS else f"in {the}"


def _carry_side(zone: Any, zones: dict[str, Any], openings: dict[str, Any], door_ref: Any,
                beyond: dict[str, Any], others: set[Any] | frozenset[Any] = frozenset()) -> dict[str, Any] | None:
    """CD-105 F-2 (STAGING's lines, F-8's questions): ``{clause, other}`` for someone standing in ``zone``, or None
    when the scene has no opening between two described zones (nothing to say) or ``zone`` is not described.
    ``clause`` is "in {zone}, on the outside / the inside of {door}" (``rc3_handoff_carry.side_words``), or, for two
    zones of one place, "in {zone}, across {door} from {the other zone}" (review R-6); only "in {zone}" for a zone that
    is no side of such an opening. ``other`` is the other side's zone id. The door is the opening whose other side
    holds someone in ``others`` (the rest of the frame), else the first in scene order. ``door_ref(opening id)`` words
    it ("the front door"), or None (never an ID: the zone alone)."""
    relevant = _carry.relevant_openings(zones, openings)
    text = _carry.described(zones, zone)
    if not relevant or not text:
        return None
    head = _carry_at(text)
    touching = [(o, a, b) for o, a, b in relevant if zone in (a, b)]
    if not touching:
        return {"clause": head, "other": None}
    opening_id, a, b = next(((o, a, b) for o, a, b in touching if _carry.other_side(a, b, zone) in others),
                            touching[0])
    other, door = _carry.other_side(a, b, zone), door_ref(opening_id)
    if not door:
        return {"clause": head, "other": None}
    side = _carry.side_words(zone, other, beyond)
    where = f"on {side} of {door}" if side else f"across {door} from {_carry_the(_carry.described(zones, other))}"
    return {"clause": f"{head}, {where}", "other": other}


def _carry_through(positions: dict[str, Any], zones: dict[str, Any], openings: dict[str, Any], door_ref: Any,
                   shown: set[Any], camera_zone: Any) -> list[str]:
    """CD-105 F-3 (STAGING): for each open or ajar door between two described zones, what lies on its far side:
    "Through the open doorway of {door}: {far zone}." or "Through the narrow gap of {door}: {far zone}.". The far side
    is the side the camera does not stand on (``camera_zone``); without a camera side, the side not shown when exactly
    one is shown; otherwise no line (the split place already names both)."""
    out = []
    for opening_id, a, b in _carry.relevant_openings(zones, openings):
        position = positions.get(opening_id)
        if position not in _carry.OPEN_POSITIONS:
            continue
        if camera_zone in (a, b):
            far = _carry.other_side(a, b, camera_zone)
        else:
            sides = [z for z in (a, b) if z in shown]
            if len(sides) != 1:
                continue
            far = _carry.other_side(a, b, sides[0])
        door = door_ref(opening_id)
        if not door:
            continue
        gap = "open doorway" if position == "open" else "narrow gap"
        out.append(f"Through the {gap} of {door}: {_carry.described(zones, far)}.")
    return out


# Slice 3 (owner brief 2026-12-11, S03_SH07): where the camera stands, as the owner decided it at Step 4, is kept on the
# Direction doc as ``viewpoints[shot_id] = {stand: zone ID | entity ID, by, at}``. Only the viewpoint route writes it
# (with ``rc4_fact_gate_enabled``); a Direction without it reads exactly as before.
VIEWPOINTS = "viewpoints"


def declared_viewpoint(direction_doc: dict[str, Any] | None, shot_id: str) -> str | None:
    """The stand (a zone ID or a person's entity ID) the owner declared for ``shot_id``, or None
    (``rc3_scene_graph.viewpoint_stands``)."""
    return sg.viewpoint_stands(direction_doc).get(shot_id)


def _declared_zone(declared: str, characters: dict[str, Any], zones: dict[str, Any]) -> str | None:
    """The zone a declared stand names: a zone of the scene's geography, or the zone of a person present at the shot's
    first frame (the camera takes their place: a point-of-view or over-the-shoulder shot). None: it names neither."""
    if declared in zones:
        return declared
    person = characters.get(declared)
    if isinstance(person, dict) and person.get("present") and person.get("zone") in zones:
        return person["zone"]
    return None


def _carry_camera(state: dict[str, Any], shot: dict[str, Any], zones: dict[str, Any], openings: dict[str, Any],
                  door_name: Any, beyond: dict[str, Any], declared: str | None = None) -> dict[str, Any] | None:
    """CD-105 F-4a (STAGING's through lines, FRAMING, the clip's STAGING): ``{zone, opening, line}`` for the side of a
    door the camera stands on, or None. From the shot's raw ``in_frame`` (present characters), **before** the close-up
    rule (``first_frame_cast``) drops the foreground partner of an over-the-shoulder close-up: every foreground
    character stands in one zone, that zone is a side of an opening between two described zones, and the shot looks
    across it (someone in frame stands on the other side, or the camera looks at the door or at someone on the other
    side). ``line``: "Camera: {in zone}, on {side} of {the door}, looking toward {the other zone}." (two zones of one
    place: "across {the door} from {the other zone}"); with the door shut at the start, "looking toward the closed {door}"
    (review R-4). With nobody in the foreground there is no datum for the camera's side, and none is invented."""
    characters = state["characters"]
    raw = [i for i in shot.get("in_frame") or []  # a list of dicts: every reader checks it first (Q-B2-3d)
           if i.get("entity_id") in characters and characters[i["entity_id"]]["present"]]
    if declared is None:  # Slice 3: the stand the graph carries for this shot (``rc3_scene_graph.with_stands``)
        stand = (shot.get("camera") or {}).get("stand")
        declared = stand if isinstance(stand, str) and stand else None
    if declared is not None:
        # Slice 3: the owner's stand wins over the foreground rule. A person named as the stand is where the camera is,
        # so they are no datum of what the frame shows. A stand that names no zone or present person gives no camera
        # (the gate reports it as unknown; nothing is guessed).
        zone = _declared_zone(declared, characters, zones)
        if zone is None:
            return None
        raw = [i for i in raw if i.get("entity_id") != declared]
    else:
        fore = {characters[i["entity_id"]]["zone"] for i in raw if i.get("depth") == "fore"}
        if len(fore) != 1:
            return None
        zone = next(iter(fore))
    seen = {characters[i["entity_id"]]["zone"] for i in raw}
    toward = (shot.get("camera") or {}).get("toward")
    subject = characters.get(toward) if isinstance(toward, str) else None
    for opening_id, a, b in _carry.relevant_openings(zones, openings):
        if zone not in (a, b):
            continue
        other = _carry.other_side(a, b, zone)
        across = other in seen or toward == opening_id or bool(subject and subject["present"]
                                                               and subject["zone"] == other)
        if not across:
            continue
        door = door_name(opening_id)
        if door:
            side = _carry.side_words(zone, other, beyond)
            far = _carry_the(_carry.described(zones, other))
            where = f"on {side} of {_carry_the(door)}" if side else f"across {_carry_the(door)} from {far}"
            if state["openings"].get(opening_id) in _carry.OPEN_POSITIONS:
                looking = far
            else:
                bare = _carry_mid(door)
                looking = f"{bare} (closed)" if bare.split(" ", 1)[0].endswith(("'s", "’s")) else f"the closed {bare}"
            line = f"Camera: {_carry_at(_carry.described(zones, zone))}, {where}, looking toward {looking}."
            return {"zone": zone, "opening": opening_id, "line": line,
                    **({"declared": declared} if declared is not None else {})}
    if declared is not None:
        # Slice 3: a declared stand that does not look across a door still places the camera (in that zone's room).
        where = _carry.described(zones, zone)
        line = f"Camera: {_carry_at(where)}." if where else None
        return {"zone": zone, "opening": None, "line": line, "declared": declared}
    return None


def _viewpoint_need(state: dict[str, Any], shot: dict[str, Any], zones: dict[str, Any],
                    relevant: list[tuple[str, str, str]], camera: dict[str, Any] | None,
                    declared: str | None) -> dict[str, Any]:
    """Slice 3 (fail closed, never inferred): ``{declared, zone, needed, unknown, candidates}`` for a shot. ``needed``:
    no camera side is known (no declared stand, no single foreground zone) while people present at the first frame
    stand on both sides of one door the scene describes and the frame shows only one side: the camera could stand on
    either, and the solver would otherwise take the side of whoever it frames (S03_SH07: the corridor). A split shot
    (both sides in frame) is CD-109's threshold rule, not this. ``unknown``: a declared stand names no zone of the
    scene's layout and no person present. ``candidates``: each side of such a door with the people standing there, a
    proposal the owner chooses from (never applied)."""
    characters = state.get("characters") or {}
    present = {eid: c for eid, c in characters.items() if isinstance(c, dict) and c.get("present") and c.get("zone")}
    framed = {characters[i["entity_id"]]["zone"] for i in shot.get("in_frame") or []
              if isinstance(i, dict) and i.get("entity_id") in present}
    toward = (shot.get("camera") or {}).get("toward")
    if isinstance(toward, str) and toward in present:
        framed.add(present[toward]["zone"])
    unknown = declared is not None and _declared_zone(declared, characters, zones) is None
    fore = {characters[i["entity_id"]]["zone"] for i in shot.get("in_frame") or []
            if isinstance(i, dict) and i.get("entity_id") in present and i.get("depth") == "fore"}
    candidates: list[dict[str, Any]] = []
    needed = False
    # The camera's side is known from the owner's stand, or from the one zone everyone in the foreground stands in
    # (``_carry_camera``'s rule, also when the shot does not look across the door).
    if camera is None and not unknown and declared is None and len(fore) != 1:
        for opening_id, a, b in relevant:
            if state.get("openings", {}).get(opening_id) not in _carry.OPEN_POSITIONS:
                continue  # review M5: through a closed door the camera can only stand on the side the frame shows
            sides = {z: sorted(str(c.get("name") or eid) for eid, c in present.items() if c["zone"] == z) for z in (a, b)}
            if not (sides[a] and sides[b]) or (a in framed and b in framed) or not ({a, b} & framed):
                continue
            needed = True
            for z in (a, b):
                members = sorted(({"entityId": eid, "name": str(c.get("name") or eid)} for eid, c in present.items()
                                  if c["zone"] == z), key=lambda m: m["entityId"])
                entry = {"zone": z, "label": _carry.described(zones, z), "people": [m["name"] for m in members],
                         "entities": [m["entityId"] for m in members], "members": members}
                if entry not in candidates:
                    candidates.append(entry)
    stand_zone = (camera or {}).get("zone")
    if stand_zone is None and len(fore) == 1:
        stand_zone = next(iter(fore))  # the foreground's side, also when the shot does not look across a door
    return {"declared": declared, "zone": (camera or {}).get("zone"), "side": stand_zone, "needed": needed,
            "unknown": unknown, "candidates": candidates,
            "present": [{"entityId": eid, "name": str(c.get("name") or eid), "zone": c["zone"],
                         "label": _carry.described(zones, c["zone"])} for eid, c in sorted(present.items())]}


def _carry_partners(state: dict[str, Any], shot: dict[str, Any], openings: dict[str, Any],
                    geo: dict[str, Any] | None) -> list[dict[str, Any]]:
    """CD-106 F-4b: the raw ``in_frame`` entries a keyframe close-up keeps at the frame edge, as a blurred shoulder or
    silhouette, instead of leaving them out (``first_frame_cast``). In a ``CU`` / ``ECU`` toward someone present in
    frame, each other present person at depth ``fore`` or ``back`` who stands in the subject's zone, or across a door
    between the two zones that is open at the start and that no event of the shot touches. QA Q2's SH011 (the
    visitor's close-up through the door the host closes during the shot) keeps no partner: showing the host's shoulder
    asks the model to open the door. Nobody for any other shot."""
    camera = shot.get("camera") or {}
    toward, characters = camera.get("toward"), state["characters"]
    raw = [i for i in shot.get("in_frame") or [] if i.get("entity_id") in characters
           and characters[i["entity_id"]]["present"]]
    if camera.get("size") not in sg._CLOSE_UP or not any(i.get("entity_id") == toward for i in raw):
        return []
    near = characters[toward]["zone"]
    touched = {e.get("target") for e in shot.get("events") or []}
    doors = {**((geo or {}).get("openings") or {}), **openings}  # every opening the scene or its room knows

    def seen(zone: Any) -> bool:
        if not zone or not near:
            return False
        return zone == near or any(
            set(door.get("between") or []) == {zone, near} and state["openings"].get(opening_id) == "open"
            and opening_id not in touched for opening_id, door in doors.items())

    return [i for i in raw if i.get("entity_id") != toward and i.get("depth") in ("fore", "back")
            and seen(characters[i["entity_id"]]["zone"])]


def _carry_where(zone: Any, zones: dict[str, Any], openings: dict[str, Any], door_ref: Any, beyond: dict[str, Any],
                 outside: dict[str, Any], others: set[Any]) -> str | None:
    """CD-106: where someone in ``zone`` stands, in words: CD-105's side clause ("in {zone}, on {side} of {door}",
    ``_carry_side``; ``door_ref`` words the door as CD-105 does), else the zone alone ("in {zone}", ``_carry_at``), else
    a room's outside space in its own words, else None."""
    found = _carry_side(zone, zones, openings, door_ref, beyond, others)
    if found:
        return found["clause"]
    text = _carry.described(zones, zone) or str((outside.get(zone) or {}).get("description") or "").strip().rstrip(".")
    return _carry_at(text) if text else None


def _carry_doors(state: dict[str, Any], names: dict[str, str], door_name: Any,
                 how: Any = None) -> list[dict[str, Any]]:
    """CD-106 F-6: each named door's ``{door, position, held_by}`` in a (v1-shaped) state; "ajar" glossed (L-6).
    Hands off the door (``rc3_door_hands_off``, active): a named blocker's ``blocked_with`` (``foot`` or ``body``) when
    ``how(opening_id, blocker, position)`` gives one."""
    out = []
    for opening_id, value in state["openings"].items():
        door = door_name(opening_id)
        if door:
            holder = ((state.get("openingsV2") or {}).get(opening_id) or {}).get("blockedBy")
            named = names.get(holder) if isinstance(holder, str) else None
            out.append({"door": door, "position": _carry.AJAR_GLOSS if value == "ajar" else value,
                        # S2-A A2: "blocked_by" with the fixes on
                        _fixes.BLOCKED_BY if _fixes.active() else "held_by": named})
            with_ = how(opening_id, holder, value) if named and how is not None and _hands_off.active() else None
            if with_:
                out[-1][_hands_off.FACTS_KEY] = with_
    return out


def _carry_partner_entries(state: dict[str, Any], shot: dict[str, Any], zones: dict[str, Any], openings: dict[str, Any],
                           geo: dict[str, Any] | None, beyond: dict[str, Any], outside: dict[str, Any],
                           in_frame: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """CD-106 F-4b: ``[{entityId, name, side, depth, where, through}]`` for a keyframe close-up's partners
    (``_carry_partners``), in frame order; ``through``: they stand across the open door from the close-up's subject
    (R-6: a background partner is then "seen through the open doorway")."""
    characters = state["characters"]
    edge = _carry_partners(state, shot, openings, geo)
    if not edge:
        return []
    near = characters[(shot.get("camera") or {}).get("toward")]["zone"]
    frame_zones = {characters[i.get("entity_id")]["zone"] for i in (*in_frame, *edge)}
    # merge M-1: a door with no name is never worded (``_carry_the("")`` is "the "): the zone alone.
    door_ref = lambda opening_id: (_carry_the(_door_name(opening_id, openings, geo))  # noqa: E731
                                   if _door_name(opening_id, openings, geo) else None)
    out = []
    for item in edge:
        entity_id = item["entity_id"]
        zone = characters[entity_id]["zone"]
        out.append({"entityId": entity_id, "name": characters[entity_id].get("name") or entity_id,
                    "side": item.get("screen"), "depth": item.get("depth"),
                    "where": _carry_where(zone, zones, openings, door_ref, beyond, outside, frame_zones - {zone}),
                    "through": zone != near})
    return out


def _carry_shot_facts(graph: dict[str, Any], index: int, shot: dict[str, Any], state: dict[str, Any],
                      reader: dict[str, Any], first_frame: bool) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """CD-106 (F-6, the 06 facts, F-4b): ``(the shot's facts, its close-up partners)`` from its verified first frame
    ``state`` and the events the verified walk applies in it (``_applied_events``). The facts are what 05 draws and 06
    animates from (``rc3_handoff_carry.shot_facts``); the partners are FRAMING's and the check's. Zones and doors are
    named by staging's descriptions or the Bible's door name, never an ID; each person carries their script ``ref``."""
    scene, geo = sg._scene(graph), reader.get("geo")
    zones, openings = sg._zones(scene), sg._openings(scene)
    beyond = _carry.beyond_zones(zones, openings, _roomless(geo))
    outside = {**_outside_places(zones, openings, geo), **beyond}
    characters = state["characters"]
    names = {**{p: v["description"] for p, v in state["props"].items() if v.get("description")},
             **{c: v["name"] for c, v in characters.items() if v.get("name")}}
    door_of = lambda opening_id: _door_name(opening_id, openings, geo)  # noqa: E731
    full = lambda opening_id: _carry_the(door_of(opening_id)) if door_of(opening_id) else None  # noqa: E731
    say = _namer(names, zones, openings, geo, state)
    on_screen, shown_zones, zone_id = sg._on_screen(state, shot, zones, first_frame)
    # R-7: the start frame shows only who is there at the start, whatever the close-up rule (an arrival is an event).
    in_frame = [i for i in on_screen if characters[i.get("entity_id")]["present"]]
    partners = (_carry_partner_entries(state, shot, zones, openings, geo, beyond, outside, in_frame)
                if first_frame else [])
    seen = {i.get("entity_id") for i in in_frame} | {p["entityId"] for p in partners}
    frame_zones = {characters[i]["zone"] for i in seen}

    def where(entity_id: str) -> str | None:
        zone = characters[entity_id]["zone"]
        return _carry_where(zone, zones, openings, full, beyond, outside, frame_zones - {zone})

    def held(c: dict[str, Any]) -> list[str]:
        texts = [_item_text(state["props"].get(x.get("prop_id")), x.get("prop_id"), True, True)
                 for x in c.get("carrying") or [] if x.get("carry") == "hand"]  # a pocketed item is out of sight
        return [t for t in texts if t]

    shown = []
    for item in in_frame:
        entity_id = item["entity_id"]
        c = characters[entity_id]
        moving = c.get("movement") in ("walking", "running")
        shown.append({"ref": entity_id, "name": c.get("name") or entity_id, "screen": item.get("screen"),
                      "depth": item.get("depth"), "where": where(entity_id),
                      "posture": c["movement"] if moving else c["posture"],
                      "facing": say(c["facing"]) if c["facing"] else None, "holding": held(c)})
    # R-10: what lies loose in view at the start (STAGING's "Also in the place", by the same rule).
    view = set(shown_zones) or ({zone_id} if zone_id else set())
    lying = []
    for prop_id, p in state["props"].items():
        if p.get("holder") or p.get("contained_in") or not p.get("zone") or p["zone"] not in view:
            continue  # N-6: STAGING's rule; a prop with no zone is never "in the place"
        text = _item_text(p, prop_id, True, True)
        if text:
            lying.append({"item": text, "where": _carry_where(p["zone"], zones, {}, full, beyond, outside, set())})
    sentences = [f"{s}." for _i, _e, s in _applied_sentences(_applied_events(graph, reader, shot), say, state, outside)
                 if s]
    facts = {
        "shot_id": shot.get("shot_id"),
        "start_frame": {
            "in_frame": shown,
            "partly_in_frame": [{"ref": p["entityId"], "name": p["name"], "screen": p["side"], "depth": p["depth"],
                                 "where": p["where"], "shown_as": _carry.partner_words(p["depth"], p["through"])}
                                for p in partners],
            "not_in_frame": [{"ref": e, "name": c.get("name") or e, "where": where(e)}
                             for e, c in characters.items() if c["present"] and e not in seen],
            "lying": lying,
            "doors": _carry_doors(state, names, door_of,
                                  lambda opening_id, blocker, position: _hands_off_how(graph, reader, index, opening_id,
                                                                                       blocker, position)),
            "camera": (_carry_camera(state, shot, zones, openings, door_of, beyond) or {}).get("line"),
        },
        "during_shot_after_start_frame": sentences,
        "doors_at_end_of_shot": _carry_doors(
            project_v1(_shot_end_state(graph, index)), names, door_of,
            lambda opening_id, blocker, position: _hands_off_how(graph, reader, index + 1, opening_id, blocker,
                                                                 position)),
    }
    return facts, partners


def _touching(state: dict[str, Any], who: Any, shown: set[Any], names: dict[str, str], door_of: Any) -> list[str]:
    """What ``who`` touches in the first picture, in staging's words: somebody in the frame, a thing or a door with a name."""
    out = []
    for c in state.get(_first.CONTACTS) or []:
        other = c["with"]
        name = (sg._name(other, names) if other in shown else None) if other in state["characters"] \
            else names.get(other) if other in state["props"] else door_of(other)
        if c["entity_id"] == who and name and not sg._ID_LIKE.search(c["how"]):
            out.append(f"{c['how']} {name.rstrip('.')}")
    return out


def compile_staging_v2(graph: dict[str, Any], shot_id: str, names: dict[str, str], continuity: bool = False,
                       sheet_look: bool = False, first_frame: bool = False, split_place: bool = False,
                       handoff: bool = False, partners: bool = False) -> str | None:
    """``rc3_scene_graph.compile_staging`` for a stamped graph (SA-P4 P4-F.a, owner decision Q-B2-1). Served as the
    ``compile_staging`` reader only after an explicit ``register_readers()`` call (P4-F.a-4). v1's signature; the
    STAGING block from the shot's **first frame** (``walk_v2``), with the verified first-frame state's prop and
    character names merged as v1 merges them.

    ``staging_for_shot`` asks every graph of a direction for the shot, so a shot this graph does not hold is ``None``
    before the stamp is read or checked, even on a malformed or unwalked stamp. Otherwise an unreadable or malformed
    stamp, malformed ``in_frame`` / ``events``, or an unwalked scene fails closed.

    F.a-1, as v1 renders them: the header; ``Place`` (staging's zone description, or the split place) with the light;
    the place condition; each in-frame character's name, screen and depth, facing, outfit (``sheet_look``: only when
    ``outfitChanged``) and hair; ``Not in frame``; "Nobody else is in the frame."

    F.a-2, the approved v2 rules:
    - doors (D5 V2-4, QF-W): each opening's position ("ajar" included), named by staging's description or else the
      Bible object's name, never an ID (an opening neither names is left out; so is facing it); ", held by {name}"
      while a named character blocks it;
    - movement (D6): "walking" or "running" in place of the posture while it is active;
    - carry (D7 A6, QF-W): hand-carried items "holding …"; worn items join "wearing …" after the outfit, not repeated
      when the outfit text already names them; pocketed items are not shown; an item with no description never prints;
    - lying items (D7 A6, ``continuity``): only loose props in view; nothing held, worn, pocketed or contained;
    - conditions (SA-S5, Q-B2-2c/d): the typed parts' text joined with "; " as ``condition_of_v2`` gives it; under
      ``sheet_look`` a neutral part ("normal") is left out.

    F.a-3, events and arrivals (not for a keyframe, as in v1):
    - "In this shot": only the events the verified walk applied (``_applied_events``, QF-2), never the cut-time head:
      a reblock is never printed as action (D8 R1) and an outfit change opening a skip shot is already in the first
      frame (R8, M50); QF-W's sentences for ``block``, ``unblock``, ``set_condition``, taking an item out of or putting
      it into a container, putting on a worn item and crossing to a described place, v1's for the rest; a sentence
      that would need an ID is left out;
    - "arriving during the shot": an in-frame character absent at the first frame whose ``enter`` or ``appear`` in
      this shot the walk applied; never someone present at the first frame.

    E2E 2026-11-18 (owner: "Pause, fix code first"): the far side of a door that staging does not describe is a place in
    the room's own words (``_outside_places``). An in-frame character standing there is printed with it ("outside the
    front door"); in a shot that also shows them, the others are printed "inside, in {their zone}". The ``Place`` of a
    shot whose first character stands outside, and ``Not in frame`` for someone there, use it too.

    E2E 2026-11-18, clip 2-4 (owner: Baek Eunho was drawn inside the room as Narin pulled the door open): someone
    arriving during the shot stands where the arrival takes them, so an arrival outside the door prints that side
    ("outside the front door, …, arriving during the shot", "Baek Eunho arrives outside the front door"). The side came
    from the first frame, where he was not yet present, and the arrival read "comes in".

    E2E 2026-11-18 (the owner: the door was solid in one shot and glass in another): a door the Bible describes is
    printed with its look on its line ("Door (light brown wooden door, glass panel, silver handle, wooden frame) is
    closed at the start."), from the stamp's room geometry (``_door_look``).

    CD-105 (``handoff``, ``rc3_handoff_carry_enabled``; F-2, F-3, F-5b): in a roomless place a zone staging describes as
    outside, on one side of a door, is the far side too (``rc3_handoff_carry.beyond_zones``), so the rules above run
    for it; each in-frame person in a described zone is printed with their zone and side of the door
    (``_carry_side``: "in the corridor …, on the outside of the front door …"); after the door lines, what lies
    through an open or ajar door (``_carry_through``, from the camera's side when the foreground gives it); and the
    first "ajar" of a door line is glossed (``gloss_ajar``). Off: not one character changes.

    CD-106 F-4b (``partners``, ``rc3_handoff_carry_enabled``; a keyframe, ``first_frame``): a close-up's over-the-shoulder
    partner (``_carry_partners``) is printed "At the frame edge: …: only a blurred shoulder or silhouette, no face."
    instead of "Not in frame: …". Off: not one character changes."""
    scene = sg._scene(graph)
    shots = scene.get("shots") or []
    index = next((i for i, s in enumerate(shots) if s.get("shot_id") == shot_id), None)
    if index is None:
        return None
    shot = shots[index]
    reader = _verified_shot_inputs(graph, shot, "compile_staging")
    geo = reader["geo"]
    state = walk_v2(graph)[0][index]
    names = {
        **{p: v["description"] for p, v in state["props"].items() if v.get("description")},
        **names,
        **{c: v["name"] for c, v in state["characters"].items() if v.get("name")},
    }
    zones, openings, look = sg._zones(scene), sg._openings(scene), scene.get("look") or {}
    # E2E 2026-11-18: the far side of a door, in the room's own words, and whether the shot looks across it.
    outside = _outside_places(zones, openings, geo)
    # CD-105 F-5b: a roomless place's zone described as outside is the far side of its door too.
    beyond = _carry.beyond_zones(zones, openings, _roomless(geo)) if handoff else {}
    outside = {**outside, **beyond}
    in_frame, shown_zones, zone_id = sg._on_screen(state, shot, zones, first_frame)
    frame_ids = {i.get("entity_id") for i in in_frame}
    # CD-106 F-4b: a close-up's over-the-shoulder partner, kept at the frame edge (a keyframe only).
    edge = _carry_partners(state, shot, openings, geo) if partners and first_frame else []
    # F.a-3: what the verified walk applied in this shot (a keyframe prints no event and shows nobody arriving).
    applied = [] if first_frame else _applied_events(graph, reader, shot)
    arriving = {e.get("actor") for _, e in applied if e.get("verb") in sg._ARRIVE}
    # E2E 2026-11-18 (clip 2-4): someone absent at the first frame stands where their first arrival takes them.
    arrives_at: dict[str, Any] = {}
    for _, e in applied:
        if e.get("verb") in sg._ARRIVE and e.get("to"):
            arrives_at.setdefault(e.get("actor"), e.get("to"))

    def zone_of(entity_id: Any) -> Any:
        c = state["characters"][entity_id]
        return arrives_at.get(entity_id, c["zone"]) if not c["present"] else c["zone"]

    across = any(zone_of(i.get("entity_id")) in outside for i in in_frame)

    lines = ["STAGING (keep exactly):"]
    place_zone = zone_id
    if across:
        # E2E 2026-11-18: a shot across the door is placed on the camera's side (``_camera_side``): outside when its
        # foreground stands outside, else the room zone of the first person inside, never the first name's side.
        ids = list(dict.fromkeys(z for z in (zone_of(i.get("entity_id")) for i in in_frame) if z))
        side = _camera_side(ids, in_frame, state, outside, zone_of)
        place_zone = next((z for z in side if z not in outside), side[0] if side else zone_id)
    place = (zones.get(place_zone) or outside.get(place_zone) or {}).get("description") if place_zone else None
    if split_place:
        place = sg._split_place(state, in_frame, zones, openings, names) or place
    light = ", ".join(x for x in (look.get("time_of_day"), look.get("light")) if x)
    if place or light:
        lines.append("Place: " + "; ".join(x.rstrip(".") for x in (place, light) if x) + ".")
    place_condition = (state.get("place") or {}).get("condition")
    if place_condition:
        lines.append(f"The place is {place_condition.rstrip('.')}.")
    doors = {**((geo or {}).get("openings") or {}), **openings}  # every opening the scene or its room knows
    glossed: set[int] = set()  # CD-105 F-3: the door lines, whose first "ajar" is glossed
    for opening_id, value in state["openings"].items():
        door = _door_name(opening_id, openings, geo)
        if not door:
            continue  # neither staging nor the Bible names it: never an ID
        look = _door_look(opening_id, door, geo)  # E2E 2026-11-18: one door in every picture
        line = f"{door[0].upper() + door[1:]}{f' ({look})' if look else ''} is {value} at the start"
        blocker = ((state.get("openingsV2") or {}).get(opening_id) or {}).get("blockedBy")
        holder = names.get(blocker)
        if holder:
            # Hands off the door (rc3_door_hands_off_enabled, with S2-A): a foot or body block, by staging's own words.
            how = _hands_off_how(graph, reader, index, opening_id, blocker, value)
            line += (_hands_off.clause(holder, how) if how else
                     _fixes.blocked_clause(holder) if _fixes.active() else f", held by {holder}")  # S2-A A2
        glossed.add(len(lines))
        lines.append(line + ".")
    door_of = lambda opening_id: _door_name(opening_id, openings, geo)  # noqa: E731
    if handoff:
        # CD-105 (review R-6): after its full name on its door line, a door is "the front door" where no other door
        # shares that short name; one with no door line keeps its full name.
        short = _carry.short_door({o: door_of(o) for o in doors})
        printed = {o for o in state["openings"] if door_of(o)}
        door_ref = lambda opening_id: (short.get(opening_id) if opening_id in printed and opening_id in short  # noqa: E731
                                       else (_carry_the(door_of(opening_id)) if door_of(opening_id) else None))
        # CD-105 F-3: what lies through an open or ajar door, seen from the camera's side (F-4a) when known.
        camera = _carry_camera(state, shot, zones, openings, door_of, beyond)
        lines += _carry_through(state["openings"], zones, openings, door_ref, set(shown_zones) or {zone_id},
                                (camera or {}).get("zone"))
    for item in in_frame:
        entity_id = item.get("entity_id")
        c = state["characters"][entity_id]
        where = ", ".join(x for x in (sg._SCREEN.get(item.get("screen")), sg._DEPTH.get(item.get("depth"))) if x)
        parts = [f"{sg._name(entity_id, names)} {where}".strip()]
        side = _side_of(zone_of(entity_id), zones, outside, across)
        if handoff and (side is None or _roomless(geo)):
            # CD-105 F-2: their zone and their side of the door, for a zone staging describes. A Bible room's own words
            # ("inside, in the entryway") stay, and no other door's clause takes their place (review R-3).
            others = {zone_of(i.get("entity_id")) for i in in_frame}  # their own zone is never across a door
            found = _carry_side(zone_of(entity_id), zones, openings, door_ref, beyond, others)
            side = found["clause"] if found else side
        if side:
            parts.append(side)  # E2E 2026-11-18: which side of the door, so nobody outside is drawn in the room
        if c.get("movement") in ("walking", "running"):
            parts.append(c["movement"])  # D6: the movement while it is active, in place of the posture
        elif c["posture"]:
            parts.append(c["posture"])
        if c["facing"]:
            if c["facing"] in doors:
                door = _door_name(c["facing"], openings, geo)
                if door:
                    parts.append(f"facing {door}")
            else:
                facing = (zones.get(c["facing"]) or {}).get("description")
                parts.append(f"facing {(facing or sg._name(c['facing'], names)).rstrip('.')}")
        shows_outfit = not sheet_look or _first_frame_outfit_changed(c)  # the same test LOOK uses (QF-6)
        wearing = [c["outfit"].rstrip(".")] if c["outfit"] and shows_outfit else []
        held = []
        for carried in c.get("carrying") or []:
            prop_id = carried.get("prop_id")
            text = _item_text(state["props"].get(prop_id), prop_id, continuity, sheet_look)
            if text is None:
                continue
            if carried.get("carry") == "hand":
                held.append(text)
            elif carried.get("carry") == "worn":
                plain = _plain(state["props"][prop_id].get("description"))
                if not (plain and any(plain in _plain(w) for w in wearing)):
                    wearing.append(text)
            # carry "pocket": out of sight, never printed
        if wearing:
            parts.append("wearing " + " and ".join(wearing))
        condition = _condition_text(c, sheet_look)
        if condition:
            parts.append(condition.rstrip("."))
        if c.get("appearance"):
            parts.append(f"hair: {c['appearance']}")
        if held:
            parts.append("holding " + " and ".join(held))
        parts += _touching(state, entity_id, frame_ids, names, door_of)
        if entity_id in arriving and not c["present"]:
            parts.append("arriving during the shot")
        lines.append("In frame: " + ", ".join(parts) + ".")
    near = zone_of((shot.get("camera") or {}).get("toward")) if edge else None
    for item in edge:
        # CD-106 F-4b, R-6: in place of "Not in frame", by depth: "At the frame edge: {name} at screen {side}, in the
        # foreground, {where}: only a blurred shoulder, no face." or "In the background: {name} at screen {side},
        # {where}: only small and blurred[, seen through the open doorway], no face."
        entity_id = item.get("entity_id")
        back = item.get("depth") == "back"
        where = ", ".join(x for x in (sg._SCREEN.get(item.get("screen")), None if back else sg._DEPTH.get("fore")) if x)
        others = {zone_of(i.get("entity_id")) for i in (*in_frame, *edge)} - {zone_of(entity_id)}
        ref = door_ref if handoff else (lambda o: _carry_the(door_of(o)) if door_of(o) else None)
        clause = _carry_where(zone_of(entity_id), zones, openings, ref, beyond, outside, others)
        head = ", ".join(x for x in (f"{sg._name(entity_id, names)} {where}".strip(), clause) if x)
        if back:
            through = ", seen through the open doorway" if zone_of(entity_id) != near else ""
            lines.append(f"In the background: {head}: only small and blurred{through}, no face.")
        else:
            lines.append(f"At the frame edge: {head}: only a blurred shoulder, no face.")
    edge_ids = {i.get("entity_id") for i in edge}
    for entity_id, c in state["characters"].items():
        if c["present"] and entity_id not in frame_ids and entity_id not in edge_ids:
            zone = (zones.get(c["zone"]) or outside.get(c["zone"]) or {}).get("description") if c["zone"] else None
            where = f" ({zone.rstrip('.')})" if zone else ""
            lines.append(f"Not in frame: {sg._name(entity_id, names)}{where}.")
    if continuity:
        view = set(shown_zones) or ({zone_id} if zone_id else set())
        lying = []
        for prop_id, p in state["props"].items():
            if p.get("holder") or p.get("contained_in") or not p.get("zone") or p["zone"] not in view:
                continue  # held, worn, pocketed or inside something: never lying around (D7 A6)
            text = str(p.get("description") or "").strip().rstrip(".")
            if not text:
                continue  # never an ID
            if p["condition"].strip() and not (sheet_look and sg.is_neutral_condition(p["condition"])):
                text += f", {p['condition'].strip().rstrip('.')}"
            zone = ((zones.get(p["zone"]) or {}).get("description") or "").rstrip(".")
            lying.append(f"{text} ({zone})" if zone else text)
        if lying:
            lines.append("Also in the place: " + "; ".join(lying) + ".")
    if applied:
        say = _namer(names, zones, openings, geo, state)
        sentences = [sentence + "." for _index, _event, sentence in _applied_sentences(applied, say, state, outside)
                     if sentence]
        if sentences:
            lines.append("In this shot: " + " ".join(sentences))
    if in_frame:
        lines.append("Nobody else is in the frame.")
    if handoff:
        lines = _carry.gloss_ajar(lines, glossed)  # CD-105 F-3: "ajar", once
    return "\n".join(lines)


def handoff_facts_v2(direction_doc: dict[str, Any] | None, shot_id: str, first_frame: bool = True,
                     shot_facts: bool = False, partners: bool = False, consistency: bool = False,
                     performance: bool = False, face_hidden: set[str] | None = None,
                     viewpoint: bool = False) -> dict[str, Any]:
    """CD-105: what a keyframe and its clip carry for one shot of a stamped graph, from the shot's verified first frame
    (``walk_v2``); the registered v2 reader ``handoff_facts``, asked through ``rc3_handoff_carry.facts_for_shot``. Fails
    closed as every per-shot reader does. ``first_frame`` (as STAGING's): who is shown is the keyframe's cast (a
    close-up only its subject).

    - ``roomless``: the stamp's room geometry has no room; ``beyond``: the zones beyond the place (F-5b,
      ``rc3_handoff_carry.beyond_zones``); ``shown``: the zones the frame shows (the cast's, else the place's);
    - ``camera`` (F-4a): ``_carry_camera`` (with its ``line`` for FRAMING and the clip), or None;
    - ``set`` (F-5b): the outside SET, or None: ``{camera: True, door}`` when the camera stands beyond the place;
      ``{camera: False, door}`` when, with no camera side, every shown zone is beyond it; ``{camera: False, doorway:
      True, door}`` when the camera stands inside and looks out through the open or ajar door at shown zones that are
      all beyond it (review R-2, demo S03_SH02);
    - ``farSide`` (F-5a): ``[{door, zone}]`` for each zone beyond the place, or that may be (``unsure_zones``, review
      R-1), that the frame shows or sees through an open or ajar door of a shown zone; ``farShownOnly``: every shown
      zone is such a zone, so a zone view picked for the shot is a picture of it (review R-5);
    - ``sides`` (F-8): ``[{name, clause, other}]`` per named person in frame order, for a split shot (the cast in the
      two sides of one door) or a shot whose one shown zone is beyond the place; a nameless person is not asked about
      (review R-7).

    CD-106 (``shot_facts``, passed only with ``rc3_handoff_carry_enabled``): two more keys, from ``_carry_shot_facts``:
    ``shotFacts`` (the shot's facts for 05 and 06: who is where at the first frame, the doors, what is held, what
    happens after the first frame, the doors at the end) and ``partners`` (F-4b: a close-up's partners at the frame
    edge, ``[{entityId, name, side, depth, where, through}]``). Without it, exactly CD-105's keys. A scene the engine
    could not walk (``ENGINE_ERROR``, ``ROOM_UNAVAILABLE``) gives ``{unwalked, sceneId}`` in this mode, never an error
    (fix pass R-1: one scene under review never fails a whole 05 or 06 job); a malformed stamp still fails closed.

    ``partners`` (the keyframe's read, fix pass R-11): only ``partners`` beside CD-105's keys, without the shot's events
    or its end; a failure there gives no partner, never a failed keyframe.

    ``consistency`` (CD-109, ``rc3_step45_consistency_enabled``; the keyframe's read): three more keys, from
    ``_carry_consistency``: ``threshold`` (D: a split shot with no camera side across one open or ajar door), ``doors``
    (E: each named door's position at the start and whether the shot opens or closes it) and ``outfits`` (A: the
    outfit of each person whose first frame has it changed from the sheet). Without it, exactly the keys above.
    ``performance`` (CD-109 G, with ``consistency``): ``performance`` too, the shot's first-frame PERFORMANCE block
    (``compile_performance_v2`` with ``start_frame``; ``face_hidden`` as there), or None out of first-frame mode."""
    graph, index = _stamped_graph_for(direction_doc, shot_id, "handoff facts")
    if shot_facts:
        reader = reader_context(graph)
        if reader["passthrough"]:
            return {"unwalked": reader["passthrough"], "sceneId": reader["sceneId"]}
    for walked in sg._scene(graph).get("shots") or []:  # as the shot spec: every shot the first frame is walked from
        events = walked.get("events")
        if events is not None and (not isinstance(events, list) or not all(isinstance(e, dict) for e in events)):
            raise StampedGraphError(f"handoff facts: the events of shot {walked.get('shot_id')!r} are malformed")
    graph, shot, state, reader = _first_frame_for(direction_doc, shot_id, "handoff facts")
    scene, geo = sg._scene(graph), reader.get("geo")
    zones, openings = sg._zones(scene), sg._openings(scene)
    roomless = _roomless(geo)
    beyond = _carry.beyond_zones(zones, openings, roomless)
    far_zones = _carry.unsure_zones(zones, openings, roomless) | set(beyond)
    door_of = lambda opening_id: _door_name(opening_id, openings, geo)  # noqa: E731
    in_frame, shown_zones, zone_id = sg._on_screen(state, shot, zones, first_frame)
    shown = set(shown_zones) or ({zone_id} if zone_id else set())
    declared = declared_viewpoint(direction_doc, shot_id)
    camera = _carry_camera(state, shot, zones, openings, door_of, beyond, declared)
    relevant = _carry.relevant_openings(zones, openings)
    outside_set = None
    all_beyond = bool(shown) and shown <= set(beyond)
    if camera and camera["zone"] in beyond:
        outside_set = {"camera": True, "door": door_of(camera["opening"]) if camera["opening"] else None}
    elif camera is None and all_beyond:
        opening_id = next(o for o, a, b in relevant if a in shown or b in shown)
        outside_set = {"camera": False, "door": door_of(opening_id)}
    elif camera and camera["opening"] and all_beyond and state["openings"].get(camera["opening"]) in _carry.OPEN_POSITIONS:
        outside_set = {"camera": False, "doorway": True, "door": door_of(camera["opening"]),
                       **({"ajar": True} if state["openings"].get(camera["opening"]) == "ajar" else {})}  # S-3
    far_side: list[dict[str, Any]] = []
    for opening_id, a, b in relevant:
        door = door_of(opening_id)
        for zone, other in ((a, b), (b, a)):
            seen = zone in shown or (other in shown and state["openings"].get(opening_id) in _carry.OPEN_POSITIONS)
            entry = {"door": door, "zone": _carry.described(zones, zone)}
            if zone in far_zones and seen and door and entry not in far_side:
                far_side.append(entry)
    full = lambda opening_id: _carry_the(door_of(opening_id)) if door_of(opening_id) else None  # noqa: E731
    sides: list[dict[str, Any]] = []
    groups = list(dict.fromkeys(state["characters"][i.get("entity_id")]["zone"] for i in in_frame))
    split = len(groups) == 2 and any({a, b} == set(groups) for _o, a, b in relevant)
    if split or (len(groups) == 1 and groups[0] in beyond):
        for item in in_frame:
            character = state["characters"][item.get("entity_id")]
            found = _carry_side(character["zone"], zones, openings, full, beyond, set(groups) - {character["zone"]})
            if character.get("name") and found["other"]:  # never an ID in a question; None for a nameless door
                sides.append({"name": character["name"], "clause": found["clause"],
                              "other": _carry_the(_carry.described(zones, found["other"]))})
    out = {"roomless": roomless, "beyond": sorted(beyond), "shown": sorted(z for z in shown if isinstance(z, str)),
           "camera": camera, "set": outside_set, "farSide": far_side,
           "farShownOnly": bool(shown) and shown <= far_zones, "sides": sides}
    if viewpoint:
        out["viewpoint"] = _viewpoint_need(state, shot, zones, relevant, camera, declared)
    if consistency:
        # CD-109 (review): a state reader fails closed (no keyframe is drawn on facts it could not read), unlike the
        # partner read below; the failure carries its own code into the frame's error (``StampedGraphError``: the
        # worker's STATE_UNAVAILABLE, the chain stopped) instead of a bare "internal_error".
        try:
            out.update(_carry_consistency(state, shot, zones, openings, door_of, beyond, camera, outside_set, in_frame,
                                          relevant))
            if performance:
                out["performance"] = (compile_performance_v2(graph, shot_id, {}, first_frame=True,
                                                             face_hidden=face_hidden, start_frame=True)
                                      if first_frame else None)
        except Exception as exc:  # noqa: BLE001 - re-raised with its code
            raise StampedGraphError(f"{CONSISTENCY_UNREADABLE}: shot {shot_id!r}: {type(exc).__name__}: {exc}"[:500]
                                    ) from exc
    if shot_facts:
        out["shotFacts"], out["partners"] = _carry_shot_facts(graph, index, shot, state, reader, first_frame)
    elif partners:
        outside = {**_outside_places(zones, openings, geo), **beyond}
        try:
            out["partners"] = (_carry_partner_entries(state, shot, zones, openings, geo, beyond, outside, in_frame)
                               if first_frame else [])
        except Exception as exc:  # noqa: BLE001 - R-11: a partner read never fails the keyframe; it draws without one
            out["partners"] = []
            out["partnersError"] = f"{type(exc).__name__}: {exc}"[:300]  # N-5: the keyframe logs and records it
    return out


_SCREEN_ORDER = {"left": 0, "center": 1, "right": 2}
# CD-109: the consistency or first-frame PERFORMANCE part of ``handoff_facts_v2`` could not be read.
CONSISTENCY_UNREADABLE = "HANDOFF_CONSISTENCY_UNREADABLE"


def _carry_threshold(state: dict[str, Any], zones: dict[str, Any], openings: dict[str, Any], door_of: Any,
                     beyond: dict[str, Any], in_frame: list[dict[str, Any]],
                     relevant: list[tuple[str, str, str]]) -> dict[str, Any] | None:
    """CD-109 D: ``{opening, door, position, line, sides}`` for a split shot (the frame's people in the two zones on
    either side of one door staging describes, the door open or ajar at the start), or None. ``line`` is FRAMING's
    camera sentence: "Camera: beside the open front door, looking along the threshold; on the left: {zone}; on the
    right: {zone}." (the sides by where the frame puts each side's people; "on one side: {zone}; on the other: {zone}" when they
    do not say). ``sides``: ``[{zone, screen, outside}]`` in that order, each zone in staging's words (never
    an ID). Only for a shot with no camera side (``_carry_camera``): the caller asks."""
    characters = state["characters"]
    groups = list(dict.fromkeys(characters[i.get("entity_id")]["zone"] for i in in_frame))
    if len(groups) != 2:
        return None
    opening_id = next((o for o, a, b in relevant if {a, b} == set(groups)), None)
    position = state["openings"].get(opening_id) if opening_id else None
    door = door_of(opening_id) if opening_id else None
    if position not in _carry.OPEN_POSITIONS or not door:
        return None
    screens: dict[Any, set[str]] = {z: set() for z in groups}
    for item in in_frame:
        if item.get("screen") in _SCREEN_ORDER:
            screens[characters[item.get("entity_id")]["zone"]].add(item["screen"])
    placed = {z: next(iter(s)) if len(s) == 1 else None for z, s in screens.items()}
    known = all(placed.values()) and len(set(placed.values())) == 2
    ordered = sorted(groups, key=lambda z: _SCREEN_ORDER[placed[z]]) if known else list(groups)
    short = _carry.short_door({opening_id: door}).get(opening_id)
    bare = short.removeprefix("the ") if short else _carry_mid(door)
    possessive = bare.split(" ", 1)[0].endswith(("'s", "’s"))
    if position == "open":
        words = f"{bare} (open)" if possessive else f"the open {bare}"
    else:
        words = f"{bare} (ajar)" if possessive else f"the {bare}, ajar"
    near, far = (_carry_the(_carry.described(zones, z)) for z in ordered)
    sides = (f"; on the {placed[ordered[0]]}: {near}; on the {placed[ordered[1]]}: {far}" if known
             else f"; on one side: {near}; on the other: {far}")
    return {"opening": opening_id, "door": door, "position": position,
            "line": f"Camera: beside {words}, looking along the threshold{sides}.",
            "sides": [{"zone": _carry.described(zones, z), "screen": placed[z] if known else None,
                       "outside": z in beyond} for z in ordered]}


def _carry_consistency(state: dict[str, Any], shot: dict[str, Any], zones: dict[str, Any], openings: dict[str, Any],
                       door_of: Any, beyond: dict[str, Any], camera: dict[str, Any] | None,
                       outside_set: dict[str, Any] | None, in_frame: list[dict[str, Any]],
                       relevant: list[tuple[str, str, str]]) -> dict[str, Any]:
    """CD-109: ``handoff_facts_v2``'s ``consistency`` keys (``threshold``, ``doors``, ``outfits``)."""
    threshold = (_carry_threshold(state, zones, openings, door_of, beyond, in_frame, relevant)
                 if camera is None and outside_set is None else None)
    moved = {e.get("target") for e in shot.get("events") or [] if e.get("verb") in ("open", "close")}
    doors = [{"door": door_of(oid), "position": position, "moves": oid in moved}
             for oid, position in sorted(state["openings"].items(), key=lambda kv: str(kv[0])) if door_of(oid)]
    characters = state["characters"]
    outfits = {cid: (str(c.get("outfit") or "").strip().rstrip(".") or None) if c.get("outfitChanged") else None
               for cid, c in sorted(characters.items(), key=lambda kv: str(kv[0])) if c.get("present")}
    return {"threshold": threshold, "doors": doors, "outfits": outfits}


# --- the episode boundary (SA-P4 P4-F.c-1; owner decisions QFC-1 to QFC-16) -------------------------------------------
#
# Pure and unregistered. ``episode_exit_v2`` is the verified typed exit of an episode; ``episode_release`` decides with
# ``rc3_scene_state.decide`` how the next episode opens; ``episode_opening_state`` keeps only what the owner's
# episode-carry rules permit (QFC-2 rules 1-11) and records the rest. Nothing here is called by production code.

EPISODE_RELEASES = ("none", "positions", "all")
# ``decide`` gives this evidence only from the script's own continuity words (its ``time_context`` branch); its
# fallback (``"no time skip found"``) is not positive evidence (QFC-12).
_CONTINUITY_EVIDENCE = "time_context: "


def episode_exit_v2(direction_doc: dict[str, Any] | None, script: dict[str, Any] | None = None,
                    skip: frozenset[str] | set[str] = frozenset()) -> dict[str, Any] | None:
    """The verified typed exit of an episode (SA-P4 P4-F.c-1), or None.

    The last eligible main-timeline scene is chosen as ``rc3_episode_state.end_state_from_graphs`` walks them: the
    direction's scene order, a graph present, no staging error, not in ``skip`` (W1: a dream or flashback changes no
    lasting state). None when the direction is not current, no scene is eligible, or that scene is unstamped (QFC-11:
    the v1 summary alone). Its stamp is read through the reader context; an unreadable, malformed or tampered stamp,
    entry or exit fails closed (``StampedGraphError``; QFC-10). A scene the engine did not walk passes on the exit it
    inherited (the engine's own chaining); with nothing inherited there is no verified state, and the result is None.

    ``{"stateModel", "lastScene": {sceneId, timeline, locationRef, timeOfDay}, "passthrough", "exit"}``: ``exit`` is a
    deep copy of the verified effective exit with every v2 fact (typed conditions, hand / worn / pocket carry,
    containment, ``outfitChanged``, movement, door positions and holders); ``locationRef`` is the script's, None
    without a script."""
    if not sg.graph_is_current(direction_doc):
        return None
    doc = direction_doc or {}
    order: list[Any] = []
    for shot in (doc.get("direction") or {}).get("shots") or []:
        if shot.get("scene_id") not in order:
            order.append(shot.get("scene_id"))
    last = None
    for scene_id in order:
        entry = (doc.get("sceneGraphs") or {}).get(scene_id) or {}
        if entry.get("graph") and not entry.get("error") and scene_id not in skip:
            last = (scene_id, entry["graph"])
    if last is None:
        return None
    scene_id, graph = last
    if not sg._stamped(graph):
        return None
    reader = reader_context(graph)
    if reader["passthrough"] and reader["entry"] is None:
        return None
    _checked_state(reader["entry"], "episode exit (stamped entry)")
    _states, exit_state = effective_states(graph)
    _checked_state(exit_state, "episode exit")
    script_scene = next((s for s in (script or {}).get("scenes") or [] if s.get("scene_id") == scene_id), None) or {}
    return {"stateModel": STATE_MODEL,
            "lastScene": {"sceneId": scene_id, "timeline": "main", "locationRef": script_scene.get("location_ref"),
                          "timeOfDay": (sg._scene(graph).get("look") or {}).get("time_of_day")},
            "passthrough": reader["passthrough"], "exit": copy.deepcopy(exit_state)}


def _checked_exit(exit_v2: Any, what: str) -> dict[str, Any]:
    """``exit_v2`` when it is ``episode_exit_v2``'s record with a well-formed v2 exit; else ``StampedGraphError``."""
    if not isinstance(exit_v2, dict) or exit_v2.get("stateModel") != STATE_MODEL \
            or not isinstance(exit_v2.get("lastScene"), dict) or not _is_v2_state(exit_v2.get("exit")):
        raise StampedGraphError(f"{what}: not an episode exit from episode_exit_v2")
    _checked_state(exit_v2["exit"], what)
    return exit_v2


def _exit_digest(exit_v2: dict[str, Any] | None) -> str | None:
    return None if exit_v2 is None else hashlib.sha256(_canon(exit_v2).encode("utf-8")).hexdigest()[:20]


def _episode_release_of(decision: Any, evidence: list[Any], same_place: bool) -> tuple[bool, str]:
    """``(verified, release)``: continuity is verified only when ``decide`` says continuous from the script's own
    continuity words (QFC-12); verified continuity in the same place keeps positions (``none``), in another place
    releases them (``positions``); anything else releases every episode-scoped constraint (``all``; rule 1)."""
    verified = decision == "continuous" and any(str(e).startswith(_CONTINUITY_EVIDENCE) for e in evidence)
    return verified, ("none" if verified and same_place else "positions" if verified else "all")


def episode_release(exit_v2: dict[str, Any] | None, first_scene: dict[str, Any] | None,
                    timeline: str = "main") -> dict[str, Any]:
    """How the next episode opens (SA-P4 P4-F.c-1; QFC-3, QFC-12): ``rc3_scene_state.decide`` between the previous
    episode's last main scene (``exit_v2["lastScene"]``) and the next episode's first script scene, with the same
    records ``staging_release`` builds (no shot kind yet: the scene is not staged). Continuity is verified only by
    ``decide``'s positive evidence; its fallback is not (QFC-12). The place is the same only when both scenes name the
    same ``location_ref`` (a missing one is never the same place). No exit: ``decide``'s episode start (``all``).

    The record (``release``, ``decision``, ``evidence``, ``verified``, ``samePlace``, the two scenes and the exit's
    digest) is what ``episode_opening_state`` takes: a caller cannot pass a bare release."""
    if exit_v2 is not None:
        _checked_exit(exit_v2, "episode release")
    scene = first_scene or {}
    last = (exit_v2 or {}).get("lastScene") or {}
    prev = None if exit_v2 is None else {"timeline": last.get("timeline") or "main", "timeOfDay": None,
                                         "place": {"locationRef": last.get("locationRef")}}
    cur = {"timeline": timeline, "timeOfDay": None, "timeContext": scene.get("time_context"), "firstKind": None,
           "place": {"locationRef": scene.get("location_ref")}}
    decided = _decide(prev, cur)
    same_place = bool(last.get("locationRef")) and last.get("locationRef") == scene.get("location_ref")
    verified, release = _episode_release_of(decided["decision"], decided["evidence"], same_place)
    return {"release": release, "decision": decided["decision"], "evidence": list(decided["evidence"]),
            "verified": verified, "samePlace": same_place, "lastSceneId": last.get("sceneId"),
            "lastLocationRef": last.get("locationRef"), "firstSceneId": scene.get("scene_id"),
            "firstLocationRef": scene.get("location_ref"), "exitDigest": _exit_digest(exit_v2)}


def _checked_release(release: Any, exit_v2: dict[str, Any] | None) -> tuple[str, dict[str, Any]]:
    """The release ``episode_release`` derived for this exit, re-derived from the record's own ``decide`` evidence and
    place comparison; a bare release, another exit's record, or a record whose release does not follow from its own
    evidence is refused. This guards against an arbitrary or stale release, not against a deliberately forged one."""
    if not isinstance(release, dict):
        raise TypeError("episode_opening_state takes episode_release's record, not a bare release: continuity needs "
                        "decide()'s evidence")
    last = (exit_v2 or {}).get("lastScene") or {}
    if release.get("exitDigest") != _exit_digest(exit_v2) or release.get("lastSceneId") != last.get("sceneId") \
            or release.get("lastLocationRef") != last.get("locationRef"):
        raise ValueError("the release was not derived for this episode exit")
    same_place = bool(release.get("lastLocationRef")) and release.get("lastLocationRef") == release.get("firstLocationRef")
    evidence = release.get("evidence")
    if not isinstance(evidence, list):
        raise ValueError("the release carries no decide() evidence")
    verified, derived = _episode_release_of(release.get("decision"), evidence, same_place)
    if (release.get("release"), release.get("verified"), release.get("samePlace")) != (derived, verified, same_place):
        raise ValueError("the release does not follow from its own decide() evidence")
    return derived, release


def _checked_id_map(id_map: Any) -> tuple[dict[str, str], set[str]]:
    """``(mapping, ambiguous previous IDs)``: an explicit previous-ID to current-ID map (characters and props), never
    guessed. Two previous IDs that map to one current ID are both ambiguous. A malformed map raises."""
    if not isinstance(id_map, dict) or not all(isinstance(k, str) and k and isinstance(v, str) and v
                                               for k, v in id_map.items()):
        raise ValueError("id_map must map each previous ID (a string) to its current ID (a string)")
    seen: dict[str, list[str]] = {}
    for previous, current in id_map.items():
        seen.setdefault(current, []).append(previous)
    return dict(id_map), {p for previous in seen.values() if len(previous) > 1 for p in previous}


def episode_opening_state(exit_v2: dict[str, Any] | None, release: dict[str, Any],
                          id_map: dict[str, str]) -> dict[str, Any]:
    """What the next episode's first scene inherits from the previous episode (SA-P4 P4-F.c-1; the owner's episode-carry
    rules, QFC-2 rules 1-11, and QFC-13 to QFC-15). ``release`` is ``episode_release``'s record for this exit (a bare
    release is refused); ``id_map`` is the explicit previous-ID to current-ID map (QFC-7).

    ``{"release", "decision", "state", "dropped", "released"}``. ``state`` is a v2 state (``_is_v2_state``) holding only
    what carries, keyed by current IDs, or None; ``dropped`` lists every previous ID that could not be mapped
    (``unmapped`` or ``ambiguous``: never guessed); ``released`` lists every last-seen fact that does not carry, by its
    previous ID, with the rule. The exit is not changed.

    - ``all`` (no verified continuity; rule 1): nothing carries; last-seen values are context only.
    - ``none`` (verified continuity, the same place) and ``positions`` (verified continuity, another place):
      - each character present at the end, mapped: ``present``; zone, posture and facing only with ``none`` (rule 3);
        movement only with ``none`` (rule 10: the engine still ends it unless the first staged shot is continuous);
      - temporary condition parts as they were, with their ``until`` (rule 5), except that with ``positions`` (a
        released start) a part ``until: time_skip`` ends (QFC-17, S5 C3) and only ``until: action`` survives; physical
        (rule 6), permanent (rule 7), and any other or untyped part (rule 8, or ambiguous) never carry;
      - the outfit resets (rule 9: ``""``, ``outfitChanged`` false); hair and interaction reset (rules 6, 11);
      - what a character holds, wears or pockets is not ownership and does not carry (QFC-13);
      - containment carries when the item and its container both map (rule 4), with no holder, carry or zone;
      - a loose prop's place, object and place conditions (QFC-15) and doors (rule 11) do not carry."""
    if exit_v2 is not None:
        _checked_exit(exit_v2, "episode opening state")
    derived, record = _checked_release(release, exit_v2)
    mapping, ambiguous = _checked_id_map(id_map)
    out: dict[str, Any] = {"release": derived, "decision": record.get("decision"), "state": None, "dropped": [],
                           "released": []}
    if exit_v2 is None:
        return out
    if derived == "all":
        out["released"].append({"entity": None, "attribute": "all", "reason": "rule 1: no verified continuity; "
                                "last-seen values are context, not an initial state"})
        return out
    exit_state = exit_v2["exit"]
    dropped: dict[tuple[str, str], str] = {}

    def current(previous: str, kind: str) -> str | None:
        if previous in ambiguous:
            dropped.setdefault((kind, previous), "ambiguous")
            return None
        if previous not in mapping:
            dropped.setdefault((kind, previous), "unmapped")
            return None
        return mapping[previous]

    def release_fact(entity: Any, attribute: str, reason: str, **values: Any) -> None:
        out["released"].append({"entity": entity, "attribute": attribute, "reason": reason, **values})

    keep_positions = derived == "none"
    state: dict[str, Any] = {"characters": {}, "props": {}, "openings": {}, "place": {"condition": ""}, "prov": {}}
    for cid, c in sorted(exit_state["characters"].items()):
        if not c.get("present"):
            continue  # not there at the end: no last position, nothing to carry
        new = current(cid, "character")
        if new is None:
            continue
        facing = c.get("facing") or ""
        if keep_positions and facing in exit_state["characters"]:
            facing = current(facing, "character") or ""
        parts = [copy.deepcopy(p) for p in c.get("conditions") or [] if p.get("kind") == "temporary"
                 and (keep_positions or p.get("until", "time_skip") != "time_skip")]  # QFC-17: S5 C3
        state["characters"][new] = {
            "name": c.get("name") or "", "present": True,
            "zone": c.get("zone") if keep_positions else None,
            "posture": (c.get("posture") or "standing") if keep_positions else "standing",
            "movement": (c.get("movement") or "stationary") if keep_positions else "stationary",
            "facing": facing if keep_positions else "", "interaction": None, "outfit": "", "outfitChanged": False,
            "conditions": parts, "appearance": None,
        }
        if not keep_positions:
            release_fact(cid, "position", "rule 3: continuity verified, but the episode opens in another place",
                         zone=c.get("zone"), posture=c.get("posture"))
            if (c.get("movement") or "stationary") != "stationary":
                release_fact(cid, "movement", "rule 10: movement never crosses into another place", value=c["movement"])
        if c.get("outfit"):
            release_fact(cid, "outfit", "rule 9: outfits reset at an episode boundary (W0)", value=c["outfit"])
        if c.get("interaction"):
            release_fact(cid, "interaction", "rule 11: scene-scoped interactions reset", value=c["interaction"])
        if c.get("appearance") is not None:
            release_fact(cid, "appearance", "rule 6: a physical change carries only as an owner-approved ledger fact",
                         value=c["appearance"])
        for p in c.get("conditions") or []:
            kind = p.get("kind")
            if kind == "temporary":
                if not keep_positions and p.get("until", "time_skip") == "time_skip":
                    release_fact(cid, "condition", "QFC-17 (S5 C3): a temporary part until time_skip ends at a released "
                                 "episode start", value=p.get("text"), kind=kind, until="time_skip")
                continue
            reason = {"physical": "rule 6: physical conditions carry only as owner-approved ledger facts",
                      "permanent": "rule 7: permanent conditions carry only through the approved ledger or canon"
                      }.get(kind, "rule 8 or ambiguous: an untyped or emotional part never carries")
            release_fact(cid, "condition", reason, value=p.get("text"), kind=kind)
        for pid in carried_by(exit_state, cid):
            release_fact(cid, "carrying", "QFC-13: holding, wearing or pocketing is not ownership", value=pid,
                         carry=exit_state["props"][pid].get("carry") or "hand")
    for pid, p in sorted(exit_state["props"].items()):
        if p.get("condition"):
            release_fact(pid, "condition", "QFC-15: no reliable class distinguishes a lasting object state",
                         value=p["condition"])
        container = p.get("contained_in")
        if not container:
            if not p.get("holder") and p.get("zone"):
                release_fact(pid, "location", "rule 4: a loose prop's place is not a series-class state",
                             zone=p["zone"])
            continue
        item, holder = current(pid, "prop"), current(container, "prop")
        if item is None or holder is None:
            release_fact(pid, "containment", "QFC-7: the item or its container has no current ID", container=container)
            continue
        state["props"].setdefault(item, {"description": p.get("description") or "", "holder": None, "carry": None,
                                         "contained_in": None, "zone": None, "condition": ""})["contained_in"] = holder
        outer = exit_state["props"].get(container) or {}
        state["props"].setdefault(holder, {"description": outer.get("description") or "", "holder": None, "carry": None,
                                           "contained_in": None, "zone": None, "condition": ""})
    for oid, o in sorted(exit_state["openings"].items()):
        release_fact(oid, "opening", "rule 11: doors reset", value=o.get("position"), blockedBy=o.get("blockedBy"))
    if (exit_state.get("place") or {}).get("condition"):
        release_fact(None, "place", "QFC-15: no reliable class distinguishes a lasting place state",
                     value=exit_state["place"]["condition"])
    out["dropped"] = [{"kind": kind, "id": previous, "reason": reason}
                      for (kind, previous), reason in sorted(dropped.items())]
    out["state"] = _checked_state(state, "episode opening state")
    return out


def episode_end_state_v2(graph: dict[str, Any], scene_id: Any, zones: dict[Any, str]) -> dict[str, Any]:
    """``rc3_episode_state``'s entries for one stamped scene (SA-P4 P4-F.c-2b; QFC-5, QFC-11): ``{"characters": {id:
    entry}, "props": {id: entry}}`` from the scene's **verified** effective exit, never staging's claim. ``zones`` are
    the scene's zone descriptions, as ``end_state_from_graphs`` reads them.

    v1's fields (``entityId``, ``name``, ``lastScene``, ``place``, ``outfit``, ``condition``, ``holding``; ``propId``,
    ``description``, ``holder``, ``place``, ``lastScene``) with the typed facts: ``holding`` is what the character holds
    in hand, ``wearing`` and ``pocketed`` what they wear and pocket (D7); ``conditions`` the physical and permanent parts
    with their kind, and ``condition`` their text. A temporary part is never in the end state (M77), and neither is an
    untyped one (an emotion is never a condition; ambiguous parts never carry). A prop gets its ``carry`` and
    ``containedIn``. Last-seen values are context, not facts (W0). A scene the engine did not walk gives its inherited
    exit (QFC-10), or nothing when it inherited nothing; an unreadable, malformed or tampered stamp fails closed."""
    reader = reader_context(graph)
    if reader["passthrough"] and reader["entry"] is None:
        return {"characters": {}, "props": {}}
    _checked_state(reader["entry"], "episode end state (stamped entry)")
    _states, exit_state = effective_states(graph)
    _checked_state(exit_state, "episode end state")

    def clean(text: Any) -> str:
        return str(text or "").strip().rstrip(".")

    def items(cid: str, carry: str) -> list[str]:
        return [clean(exit_state["props"][pid].get("description")) or pid for pid in carried_by(exit_state, cid)
                if (exit_state["props"][pid].get("carry") or "hand") == carry]

    characters: dict[str, Any] = {}
    for cid, c in exit_state["characters"].items():
        if not c.get("present"):
            continue
        lasting = [p for p in c.get("conditions") or [] if p.get("kind") in ("physical", "permanent")]
        characters[cid] = {
            "entityId": cid, "name": c.get("name") or "", "lastScene": scene_id, "place": zones.get(c.get("zone")) or "",
            "outfit": clean(c.get("outfit")), "condition": "; ".join(clean(p.get("text")) for p in lasting),
            "holding": items(cid, "hand"), "wearing": items(cid, "worn"), "pocketed": items(cid, "pocket"),
            "conditions": [{"text": clean(p.get("text")), "kind": p["kind"]} for p in lasting],
        }
    props = {pid: {"propId": pid, "description": clean(p.get("description")), "holder": p.get("holder"),
                   "place": zones.get(p.get("zone")) or "", "lastScene": scene_id, "carry": p.get("carry"),
                   "containedIn": p.get("contained_in")}
             for pid, p in exit_state["props"].items()}
    return {"characters": characters, "props": props}


# Owner-accepted events that never produce an automatic ledger proposal (M98; S5 C6): an accepted physical condition stays
# physical and crosses episodes only through a ledger fact the owner adds. ``heal`` ends one: treated the same (QF3-2).
_NO_PROPOSAL_WHEN_ACCEPTED = frozenset({"injure", "heal"})
# Owner decision (P4-F.c-3, Option A): an accepted event counts only when the verified walk applied its result. The walk
# applies none for these verbs (``_force_event`` forces no world, ability or identity change), so their acceptance is
# recorded (provenance ``owner``) while the state is unchanged: acceptance alone is not evidence of an applied change.
_NOT_APPLIED_WHEN_ACCEPTED = frozenset(sg.WORLD_VERBS) | frozenset(sg.ABILITY_VERBS) | frozenset(sg.IDENTITY_VERBS)


def ledger_events_v2(graph: dict[str, Any]) -> list[tuple[int, int, str | None]]:
    """``(shot index, event index, answerId)`` for each event of a stamped scene that may produce a ledger proposal
    (SA-P4 P4-F.c-3; owner decisions QF3-1 to QF3-4), in story order. ``rc3_ledger`` builds the proposals from these
    events with its own (v1) rules: this reader only decides which events count, never what a proposal says.

    An event counts when the **verified** walk applied it: it raised no integrity finding, or the owner answered
    ``accept_staged`` where that is acceptable (OD-1; the test ``_apply_event`` applies). Read from the re-walk's own
    items and answers, never re-decided here. Cut-time events count (a change_outfit opening a skip shot is applied at
    the cut), unlike ``_applied_events``, which serves the "In this shot" text. ``answerId`` is the owner's answer for
    an accepted event, else None. An accepted ``injure`` or ``heal`` never counts (M98, QF3-2), nor does an accepted
    world, ability or identity change, whose result the walk does not apply (Option A). A scene the engine did
    not walk (``ENGINE_ERROR``, ``ROOM_UNAVAILABLE``) fails closed: no proposal ever comes from unverified events, and
    the scene is never silently skipped (QF3-3). An unreadable, malformed or tampered stamp fails closed too."""
    _states, _exit, ctx, reader = _rewalk(graph)
    _require_walked(reader, "ledger events")
    out: list[tuple[int, int, str | None]] = []
    for i, shot in enumerate(sg._scene(graph).get("shots") or []):
        for j, event in enumerate(shot.get("events") or []):
            item = ctx.items.get(_item_id(reader["sceneId"], ["event", shot.get("shot_id"), j]))
            if item is None:
                out.append((i, j, None))
                continue
            answer = ctx.answer(item["id"])
            if not (answer and answer.get("answer") == "accept_staged" and not (set(item["rules"]) & _NEVER_ACCEPTED)):
                continue  # rejected, or awaiting the owner's answer: not applied
            if event.get("verb") in _NO_PROPOSAL_WHEN_ACCEPTED or event.get("verb") in _NOT_APPLIED_WHEN_ACCEPTED:
                continue
            if answer.get("mechanism") == DEMOTION_MECHANISM:
                # P4-E E3a-2 (a): an event applied only by a demotion proposes nothing. The answerId here is the owner's
                # (QF3-2), and a demotion is never attributed to the owner; rc3_ledger's proposal shape is unchanged.
                continue
            out.append((i, j, answer.get("answerId")))
    return out


# --- the shot spec (SA-P4 P4-F.d-1; owner decisions QFD-1 to QFD-3) ---------------------------------------------------

# D7 A6 (QFD-2): what a visible character carries that a frame shows. A pocketed item is never seen.
_SEEN_CARRY = frozenset({"hand", "worn"})


def _spec_outfit(c: dict[str, Any]) -> dict[str, Any]:
    """A cast entry's costume, in ``rc3_shot_spec``'s shape, from the verified first frame: the event's outfit exactly
    when the first frame has it changed, which is when STAGING prints it and LOOK leaves the sheet costume out (QF-6)."""
    if _first_frame_outfit_changed(c) and c.get("outfit"):
        return {"source": "event", "label": str(c["outfit"]).strip().rstrip(".")}
    return {"source": "sheet"}


def shot_spec_v2(direction_doc: dict[str, Any] | None, shot_id: str,
                 face_hidden: set[str] | None = None) -> dict[str, Any]:
    """``rc3_shot_spec.build`` for a stamped graph (SA-P4 P4-F.d-1; owner decisions QFD-1 to QFD-3): the same spec from
    the shot's verified **first frame** (``walk_v2``: after a cut-time reblock or outfit change), with v1's selection
    kept: the cast is who is present at the start (a close-up only its subject, an arriving character left out), plus
    the camera's subject when present but not listed; the costume follows the first frame (as STAGING and LOOK, QF-6);
    places are staging's own zone descriptions (Q-B2-3a). Two differences, both approved:

    - props (QFD-2, D7 A6): what a visible character holds in hand or wears, and loose props in a zone a cast member is
      in. Never a pocketed item, never a contained one (its container's place is not its own, even in view), never one
      carried by someone not in the cast. They stay in ``knownProps``, so ``validate`` drops their references;
    - each cast entry carries the first frame's verified ``movement`` beside its ``posture`` (QFD-3, D6), which is kept.

    Fails closed for no current stamped graph or shot, an unwalked scene (Q-B2-4), an unreadable or malformed stamp, a
    malformed stamped entry, a malformed ``in_frame``, or malformed ``events`` in any shot the first frame is walked
    from (Q-B2-3d): v1's state is never computed for a stamped graph."""
    graph, _index = _stamped_graph_for(direction_doc, shot_id, "shot spec")
    for walked in sg._scene(graph).get("shots") or []:
        events = walked.get("events")
        if events is not None and (not isinstance(events, list) or not all(isinstance(e, dict) for e in events)):
            raise StampedGraphError(f"shot spec: the events of shot {walked.get('shot_id')!r} are malformed")
    graph, shot, state, _reader = _first_frame_for(direction_doc, shot_id, "shot spec")
    scene = sg._scene(graph)
    camera = shot.get("camera") or {}
    characters = state["characters"]

    def member(entity: Any, c: dict[str, Any], side: Any, depth: Any, subject_only: bool) -> dict[str, Any]:
        return {"entityId": entity, "name": c.get("name") or entity, "side": side, "depth": depth,
                "posture": c.get("posture"), "movement": c.get("movement"), "zone": c.get("zone"),
                **({"subjectOnly": True} if subject_only else {}), "outfit": _spec_outfit(c),
                **({"faceHidden": True} if entity in (face_hidden or set()) else {})}

    cast = [member(item.get("entity_id"), characters[item.get("entity_id")], item.get("screen"), item.get("depth"), False)
            for item in sg.first_frame_cast(state, shot)]
    toward = camera.get("toward")
    subject = toward if toward in characters else None
    unseen_behind = (characters.get(subject) or {}).get("unseenBehind")  # the camera looks at the door that hides them
    if subject and not unseen_behind and subject not in {c["entityId"] for c in cast} \
            and characters[subject].get("present"):
        # The camera's subject is seen (a point of view on them) even when staging left them out.
        cast.append(member(subject, characters[subject], None, None, True))
    visible = {c["entityId"] for c in cast}
    zones = {c["zone"] for c in cast if c.get("zone")}
    props = []
    for prop_id, p in (state.get("props") or {}).items():
        holder = p.get("holder")
        if p.get("contained_in"):
            continue  # inside its container, never lying around (D7 A6)
        if holder:
            seen = holder in visible and (p.get("carry") or "hand") in _SEEN_CARRY
        else:
            seen = p.get("zone") in zones
        if seen:
            props.append({"entityId": prop_id, "heldBy": holder, "description": p.get("description")})
    shown_zone = next((c["zone"] for c in cast if c.get("zone")), None)
    described = sg._zones(scene)
    return {
        "shotId": shot_id,
        "framing": {
            "size": camera.get("size"), "angle": camera.get("angle"), "move": camera.get("move"),
            **({"detail": True} if camera.get("detail") is True else {}),  # ``rc4_shot_agreement.DETAIL``, never stored
            "toward": (_door_name(unseen_behind, sg._openings(scene), _reader["geo"]) or "the door") if unseen_behind
            else (characters.get(toward) or {}).get("name") or toward,
        },
        "visibleCast": cast,
        "props": props,
        "knownCharacters": sorted(characters),
        "knownProps": sorted(state.get("props") or {}),
        "place": {"zone": shown_zone,
                  "description": (described.get(shown_zone) or {}).get("description") if shown_zone else None},
        "zones": {z: (v or {}).get("description") or "" for z, v in described.items() if z},
    }


# --- the audio plan (SA-P4 P4-F.d-2; owner decisions QFD-4 to QFD-6) --------------------------------------------------


def audio_events_v2(graph: dict[str, Any]) -> dict[str, Any]:
    """What the sound and vocal plans read from a stamped graph (SA-P4 P4-F.d-2), per shot in scene order:

    - ``timed``: the staged indices of the events the clip check times (``_timed_events``, QFB-7): the Foley and vocal
      event cues come only from these (QFD-4), so a rejected, unanswered or cut-time event never gets a cue, and the
      cues the plan lists are exactly the ones the clip check can time;
    - ``ends``: the verified state at the **end** of the shot (``_shot_end_state``, v1 shape), which a breath cue reads
      (QFD-5); never the next shot's first frame, where a time skip has already ended a temporary condition.

    The plans build every cue with their own (v1) code from these: the wording, the event-to-cue mapping and the
    ``{shot}#{index}`` keys are v1's. Fails closed for a scene the engine did not walk, so the whole sound plan does
    (QFD-6), and for an unreadable or malformed stamp, a malformed stamped entry, or ``events``, ``in_frame`` or
    ``performances`` that are not lists of dicts in any shot (Q-B2-3d)."""
    reader = reader_context(graph)
    _require_walked(reader, "audio events")
    _checked_state(reader["entry"], "audio events (stamped entry)")
    shots = sg._scene(graph).get("shots") or []
    for shot in shots:
        for key in ("events", "in_frame", "performances"):
            value = shot.get(key)
            if value is not None and (not isinstance(value, list) or not all(isinstance(i, dict) for i in value)):
                raise StampedGraphError(f"audio events: the {key} of shot {shot.get('shot_id')!r} is malformed")
    starts = walk_v2(graph)[0]
    return {"timed": [[index for index, _event, _sentence in _timed_events(graph, reader, shot, starts[i])]
                      for i, shot in enumerate(shots)],
            "ends": [project_v1(_shot_end_state(graph, i), reader["geo"]) for i in range(len(shots))]}


# --- raw readers: voice states and abilities (SA-P4 P4-F.d-3; owner decision QFD-7) ---------------------------------


def _verified_shots(graph: dict[str, Any], what: str, keys: tuple[str, ...]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """``(reader, shots)`` of a stamped scene a raw reader reads event by event: fails closed for an unreadable stamp, a
    scene the engine did not walk (Q-B2-4), a malformed stamped entry, or ``keys`` that are not lists of dicts in any
    shot (Q-B2-3d), before any event is read."""
    reader = reader_context(graph)
    _require_walked(reader, what)
    _checked_state(reader["entry"], f"{what} (stamped entry)")
    shots = sg._scene(graph).get("shots") or []
    for shot in shots:
        for key in keys:
            value = shot.get(key)
            if value is not None and (not isinstance(value, list) or not all(isinstance(i, dict) for i in value)):
                raise StampedGraphError(f"{what}: the {key} of shot {shot.get('shot_id')!r} is malformed")
    return reader, shots


def vocal_events_v2(graph: dict[str, Any]) -> list[list[int]]:
    """``rc3_vocal_state``'s events of a stamped scene (SA-P4 P4-F.d-3, QFD-7): per shot, the staged indices of the
    events the verified walk applied (``_applied_events``, QF-2: no rejected, unanswered or cut-time event). A fall or a
    push winds a speaker only from these, so a rejected one never reaches the voice. Fails closed as
    ``_verified_shots``."""
    reader, shots = _verified_shots(graph, "vocal events", ("events", "performances"))
    return [[index for index, _event in _applied_events(graph, reader, shot)] for shot in shots]


def ability_events_v2(graph: dict[str, Any]) -> dict[str, list[list[int]]]:
    """W7's events of a stamped scene (``story_abilities``; SA-P4 P4-F.d-3, QFD-7), per shot as staged indices:

    - ``uses``: the ``use_ability`` events the verified walk applied (QF-2, as "In this shot" prints them: owner-accepted
      ones included), which alone become ability uses, their effect references and their QA items;
    - ``changes``: the ``lose_ability`` and ``gain_ability`` events that may change availability, by the ledger's rule
      (``ledger_events_v2``, Option A): an accepted change the walk does not apply never counts.

    Fails closed as ``_verified_shots``."""
    reader, shots = _verified_shots(graph, "ability events", ("events",))
    changes: list[list[int]] = [[] for _ in shots]
    for i, j, _answer in ledger_events_v2(graph):
        if (shots[i]["events"][j] or {}).get("verb") in ("lose_ability", "gain_ability"):
            changes[i].append(j)
    return {"uses": [[index for index, event in _applied_events(graph, reader, shot)
                      if event.get("verb") == "use_ability"] for shot in shots],
            "changes": changes}


# --- visual QA (SA-P4 P4-F.b; owner decisions QFB-1 to QFB-8) ---------------------------------------------------------


def _qa_shot(direction_doc: dict[str, Any] | None, shot_id: str,
             what: str) -> tuple[dict[str, Any], int, dict[str, Any], dict[str, Any]]:
    """``(graph, index, shot, reader)`` for a visual-QA reader: the current stamped graph holding the shot (as
    ``rc3_visual_qa._locate`` finds it), validated as every per-shot reader is. A direct call for a shot no current
    stamped graph holds, an unreadable stamp, a scene the engine did not walk (Q-B2-4), a malformed stamped entry, or
    ``in_frame`` / ``events`` / ``performances`` that are not lists of dicts fail closed (Q-B2-3d)."""
    graph, index = _stamped_graph_for(direction_doc, shot_id, what)
    shot = sg._scene(graph)["shots"][index]
    reader = _verified_shot_inputs(graph, shot, what)
    performances = shot.get("performances")
    if performances is not None and (not isinstance(performances, list)
                                     or not all(isinstance(p, dict) for p in performances)):
        raise StampedGraphError(f"{what}: the performances of shot {shot_id!r} are malformed")
    return graph, index, shot, reader


def _qa_item(state: dict[str, Any], prop_id: Any) -> str | None:
    """A carried item as a question names it: its description, or None (a prop ID never prints; D7 A6)."""
    description = str((state["props"].get(prop_id) or {}).get("description") or "").strip().rstrip(".")
    return description or None


def _carried(character: dict[str, Any], carry: str) -> list[str]:
    """The props a character carries this way (``hand``, ``worn`` or ``pocket``), in the state's order."""
    return [x.get("prop_id") for x in character.get("carrying") or [] if (x.get("carry") or "hand") == carry]


def _holder(state: dict[str, Any], opening_id: str, who_names: dict[str, str]) -> tuple[Any, str | None]:
    """``(blockedBy, name)`` of the character holding an opening, the name None when the character has none."""
    blocked_by = ((state.get("openingsV2") or {}).get(opening_id) or {}).get("blockedBy")
    return blocked_by, who_names.get(blocked_by) if blocked_by else None


def keyframe_checklist_v2(
    direction_doc: dict[str, Any] | None,
    shot_id: str,
    conditions: bool = False,
    lasting: bool = False,
    abilities: bool = False,
    sheet_look: bool = False,
    keyframe_fixes: bool = False,
    sheet_ids: set[str] | None = None,
    background: str | None = None,
    cards: dict[str, dict[str, Any]] | None = None,
    place_card: dict[str, Any] | None = None,
    face_hidden: set[str] | None = None,
    place_record: dict[str, Any] | None = None,
    structured: bool = False,
    no_expression: set[str] | None = None,
    record_looks: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """``rc3_visual_qa.keyframe_checklist`` for a stamped graph (SA-P4 P4-F.b; QFB-1), served as the
    ``keyframe_checklist`` reader only after an explicit ``register_readers()`` call (F.b-2). v1's signature, flags,
    building blocks and question order, over the shot's verified **first frame** (``walk_v2``), the
    frame STAGING and LOOK describe. What differs from v1:
    - doors (QFB-3, D5 V2-4): named by ``_door_name`` (an opening nothing names is not asked about, never by ID); a
      door held by a named character also asks "Is {name} holding {door} open?";
    - carried items (QFB-4, D7 A6): a hand-carried item asks "holding", a worn one "wearing"; a pocketed item, or one
      with no description, is not asked about;
    - conditions (QFB-5): the typed parts as STAGING prints them (``_condition_text``);
    - the sheet's costume (QFB-8): asked only when LOOK prints it (Q-B2-3b and QF-6), never from staging's claim.
    A character with no name is still named by its ID in a question, as v1 and STAGING do.
    ``record_looks`` (D-04, S3-316) as in v1; the record's outfit, like the sheet's costume, exactly when LOOK prints it
    (``look_for_shot_v2``'s rule)."""
    import app.core.rc3_visual_qa as vq
    from app.core.rc3_places import place_question_list
    from app.prompts.rc3_performance_lexicon import describe

    strict = cards is not None
    identity_severity = vq.HARD if strict else vq.SOFT
    described = sg.sheet_descriptions(direction_doc) if sheet_look and sheet_ids else {}
    graph, index, shot, reader = _qa_shot(direction_doc, shot_id, "keyframe_checklist")
    if record_looks:
        from app.core import rc4_record_check_questions as record_questions

        # D-04: a face the approved record hides gets no face question, its expression included (as C-01).
        no_expression = set(no_expression or ()) | record_questions.hidden_ids(record_looks)
    scene, geo = sg._scene(graph), reader["geo"]
    openings = sg._openings(scene)
    state = walk_v2(graph)[0][index]
    if record_looks:
        record_looks = record_questions.follow(record_looks, state)  # PV12-F1: what the LOOK line says here
    who_names = {c: v["name"] for c, v in state["characters"].items() if v.get("name")}
    name = lambda entity_id: who_names.get(entity_id) or str(entity_id)  # noqa: E731
    in_frame = [i for i in shot.get("in_frame") or [] if i.get("entity_id") in state["characters"]]
    later = []
    if keyframe_fixes:
        later = [i.get("entity_id") for i in in_frame if not state["characters"][i.get("entity_id")]["present"]]
        in_frame = sg.first_frame_cast(state, shot)
    frame_ids = [i.get("entity_id") for i in in_frame]

    items = []
    if in_frame:
        items.append(vq._item("crowd", vq.HARD,
                              f"Count every person in the image, including the background and anyone partly visible. "
                              f"Are there exactly {vq._people(len(in_frame))}?",
                              "yes", "redraw the keyframe with nobody else in the frame"))
    else:
        items.append(vq._item("crowd", vq.HARD, "Is the image free of people, with nobody visible even in the background?",
                              "yes", "redraw the keyframe with nobody in the frame"))
    if keyframe_fixes or structured:
        items[-1]["count"] = len(in_frame)
    if structured:
        items[-1]["report"] = "count"
        items[-1]["names"] = [name(i.get("entity_id")) for i in in_frame]
    changed: set[str] | None = None
    for item in in_frame:
        entity_id = item.get("entity_id")
        c = state["characters"][entity_id]
        who = name(entity_id)
        items.append(vq._item("cast", vq.HARD, f"Is {who} visible?", "yes", f"redraw the keyframe with {who} in the frame"))
        if entity_id in (face_hidden or set()):
            items.append(vq._item("identity", vq.SOFT, f"Is {who}'s face hidden (seen from behind, in shadow, or out of "
                                  "frame)?", "yes", f"redraw with {who}'s face hidden: from behind, in shadow, or out of frame"))
        side = item.get("screen")
        if side in ("left", "right"):
            items.append(vq._item("screen", vq.SOFT, f"Is {who} on the {side} half of the image?", "yes",
                                  f"redraw with {who} at screen {side}; keep screen sides across the scene"))
        if c["outfit"] and (not sheet_look or _first_frame_outfit_changed(c)):
            outfit = vq._clean(c["outfit"])
            items.append(vq._item("outfit", vq.SOFT, f"Is {who} wearing {outfit}?", "yes",
                                  f"redraw with {who} in {outfit}; use a sheet that shows this outfit"))
        if sheet_look and sheet_ids and entity_id in sheet_ids and not c.get("appearance"):
            card = (cards or {}).get(entity_id) or {}
            hair = card.get("hair") or sg.identity_text(described.get(entity_id), only=sg.HAIR)
            notes = f" (the sheet: {hair})" if hair else ""
            question = vq._item("identity", identity_severity,
                                f"Is {who}'s hair the same colour and style as on {who}'s sheet{notes}?",
                                "yes", f"redraw with {who}'s hair exactly as on the sheet{': ' + hair if hair else ''}")
            if hair:
                question["hair"] = hair
                if structured:
                    question["report"] = "hair"
            items.append(question)
            if changed is None:
                changed = _outfits_changed_in_scene(graph, reader)
            # QFB-8: the sheet's costume is asked exactly when LOOK prints it (Q-B2-3b, QF-6).
            if card.get("costume") and entity_id not in changed and not _first_frame_outfit_changed(c):
                costume = vq._clean(card["costume"])
                items.append(vq._item("identity", identity_severity,
                                      f"Is {who} wearing the costume from {who}'s sheet ({costume})?", "yes",
                                      f"redraw with {who} in the costume from the sheet: {costume}"))
                if structured:
                    items[-1].update({"report": "garments", "costume": costume})
        for prop_id in _carried(c, "hand"):  # QFB-4
            prop = _qa_item(state, prop_id)
            if prop:
                items.append(vq._item("holding", vq.SOFT, f"Is {who} holding {prop}?", "yes",
                                      f"redraw with {who} holding {prop}"))
        for prop_id in _carried(c, "worn"):
            prop = _qa_item(state, prop_id)
            if prop:
                items.append(vq._item("holding", vq.SOFT, f"Is {who} wearing {prop}?", "yes",
                                      f"redraw with {who} wearing {prop}"))
        condition = _condition_text(c, sheet_look)  # QFB-5
        if conditions and condition.strip():
            condition = vq._clean(condition)
            items.append(vq._item("condition", vq.SOFT, f"Does {who} visibly show this condition: {condition}?", "yes",
                                  f"redraw; {who} should visibly show: {condition}"))
        if record_looks and entity_id in record_looks and not c.get("appearance"):
            # D-04: the approved record's soft questions; the outfit exactly where LOOK prints the costume (Q-B2-3b, QF-6).
            if changed is None:
                changed = _outfits_changed_in_scene(graph, reader)
            items.extend(record_questions.items(
                entity_id, who, record_looks[entity_id], clip=False, structured=structured,
                costume=entity_id not in changed and not _first_frame_outfit_changed(c),
                face_asked=entity_id in (face_hidden or set())))
    for entity_id, c in state["characters"].items():
        if c["present"] and entity_id not in frame_ids:
            who = name(entity_id)
            items.append(vq._item("absent", vq.SOFT, f"Is {who} visible?", "no",
                                  f"redraw without {who}; they are in the place but not in this shot"))
    for entity_id in later:
        who = name(entity_id)
        items.append(vq._item("absent", vq.SOFT, f"Is {who} visible?", "no",
                              f"redraw without {who}; they arrive later in the shot, after this first frame"))
    for opening_id, value in state["openings"].items():  # QFB-3
        door = _door_name(opening_id, openings, geo)
        if not door:
            continue
        what = vq._clean(door)
        items.append(vq._item("opening", vq.SOFT, f"Is {what} {value}?", "yes", f"redraw with {what} {value}"))
        blocked_by, holder = _holder(state, opening_id, who_names)
        if holder:
            question, correction = (_fixes.blocking_item(holder, what) if _fixes.active() else  # S2-A A2
                                    (f"Is {holder} holding {what} open?", f"redraw with {holder} holding {what} open"))
            items.append(vq._item("opening", vq.SOFT, question, "yes", correction))
            # Hands off the door (rc3_door_hands_off_enabled, with S2-A): STAGING's foot or body line, asked.
            how = _hands_off_how(graph, reader, index, opening_id, blocked_by, value)
            if how:
                question, correction = _hands_off.hands_off_item(holder, what, how)
                items.append(vq._item("opening", vq.SOFT, question, "yes", correction))
    for p in shot.get("performances") or []:
        if p.get("entity_id") not in frame_ids or (no_expression and p.get("entity_id") in no_expression):  # C-01
            continue
        nuance = p.get("start_nuance") or p.get("nuance")
        if not nuance:
            continue
        who = name(p.get("entity_id"))
        cues = describe(nuance, p.get("intensity"))
        items.append(vq._item("expression", vq.SOFT, f"Does {who} show {cues}?", "yes",
                              f"redraw; {who} should read as {nuance} ({cues})"))
    if lasting:
        items.extend(vq._lasting_items(direction_doc, shot_id, frame_ids, name, clip=False))
    if abilities:
        items.extend(vq._ability_items(direction_doc, shot_id, frame_ids, name, clip=False))
    elements = place_question_list(place_record)
    if elements:
        items.append(vq._item("place", vq.HARD if strict else vq.SOFT,
                              f"This place has these fixed elements: {vq._clean(elements)}. Does the picture show a door, "
                              "window or large piece of furniture that is none of them (for example a second front door)?",
                              "no", f"redraw the place with only its own fixed elements: {vq._clean(elements)}"))
    elif background:
        items.append(vq._item("place", vq.HARD if strict else vq.SOFT,
                              f"Compare the place with the image labelled \"{background}\". Does the picture show a door, "
                              "window or large piece of furniture that this background does not have (for example a "
                              "second front door)?",
                              "no", "redraw the place as in the background reference, with no door, window or furniture "
                              "it does not show"))
    if place_card and place_card.get("door"):
        door_look = vq._clean(place_card["door"])
        items.append(vq._item("place", vq.HARD, f"If a door of this place is visible, does it look like this: {door_look}? "
                              "(unsure if no door is visible)", "yes",
                              f"redraw with the door exactly as in the background: {door_look}"))
        if structured:
            items[-1]["unsure_ok"] = True
    items.append(vq._item("text", vq.HARD, f"Is there any {vq._LETTERING}?", "no",
                          "redraw without lettering; take sound effects and captions out of the frame text"))
    return vq._numbered(items)


def clip_checklist_v2(
    direction_doc: dict[str, Any] | None,
    shot_id: str,
    speaker: str | None = None,
    timing: bool = False,
    conditions: bool = False,
    lasting: bool = False,
    abilities: bool = False,
    sheet_look: bool = False,
    no_expression: set[str] | None = None,
    record_looks: dict[str, dict[str, Any]] | None = None,
    structured: bool = False,
) -> list[dict[str, Any]]:
    """``rc3_visual_qa.clip_checklist`` for a stamped graph (SA-P4 P4-F.b; QFB-1), served as the ``clip_checklist``
    reader only after an explicit ``register_readers()`` call (F.b-2). v1's signature, flags, building blocks and
    question order, over the change from the shot's verified **first frame** to the verified
    **end of the shot** (``_shot_end_state``: after its last event, before the next cut's changes; never the next shot's
    first frame). What differs from v1:
    - the cast (QFB-6): the listed characters present at the start or the end, and the arrivals the walk applied;
      "By the end of the clip, has {name} left?" only for someone the clip shows leaving; a listed character absent
      throughout is not in the cast;
    - carried items (QFB-4): "holding" for hand-carried items, "wearing" for worn ones, at the end of the clip;
      pocketed items and items with no description are not asked about;
    - conditions (QFB-5): STAGING's typed text, asked at the end of the clip when the shot changes it, else throughout;
    - posture (D6): the posture only, never the movement;
    - doors (QFB-3): named by ``_door_name``; a change of holder asks "is {name} holding {door} open?";
    - timing (QFB-7): only the Foley events the walk applied in the shot (never the cut-time head, never a rejected or
      unanswered one), in STAGING's ID-safe wording; an event whose sentence would need an ID is not asked; the event
      key keeps the staged index (``{shot}#{index}``), as the sound and vocal plans key it.
    ``record_looks`` and ``structured`` (D-04, S3-316) as in v1; the record's outfit where the clip's LOOK prints the
    costume (``look_for_shot_v2``'s first-frame rule) and the shot does not change it."""
    import app.core.rc3_visual_qa as vq
    from app.prompts.rc3_performance_lexicon import describe

    graph, index, shot, reader = _qa_shot(direction_doc, shot_id, "clip_checklist")
    changed: set[str] | None = None
    if record_looks:
        from app.core import rc4_record_check_questions as record_questions

        no_expression = set(no_expression or ()) | record_questions.hidden_ids(record_looks)  # D-04, as the keyframe
    scene, geo = sg._scene(graph), reader["geo"]
    openings = sg._openings(scene)
    start = walk_v2(graph)[0][index]
    end = project_v1(_shot_end_state(graph, index), geo)
    if record_looks:
        record_looks = record_questions.follow(record_looks, start, end)  # PV12-F1: held throughout the clip
    who_names = {c: v["name"] for c, v in end["characters"].items() if v.get("name")}
    name = lambda entity_id: who_names.get(entity_id) or str(entity_id)  # noqa: E731
    applied = _applied_events(graph, reader, shot)
    arrivals = list(dict.fromkeys(e.get("actor") for _, e in applied if e.get("verb") in sg._ARRIVE))
    cast = [i.get("entity_id") for i in shot.get("in_frame") or []
            if i.get("entity_id") in start["characters"]
            and (start["characters"][i.get("entity_id")]["present"] or end["characters"][i.get("entity_id")]["present"]
                 or i.get("entity_id") in arrivals)]
    cast += [a for a in arrivals if a in end["characters"] and a not in cast]

    items = [
        vq._item("cut", vq.SOFT, "Does the clip cut to a different camera angle or shot partway through?", "no",
                 "regenerate as one continuous shot, or split the shot in the plan"),
    ]
    if cast:
        items.append(vq._item("crowd", vq.HARD, f"Does anyone appear other than {', '.join(name(c) for c in cast)}?", "no",
                              "regenerate; nobody else is in the frame"))
    else:
        items.append(vq._item("crowd", vq.HARD, "Does any person appear?", "no", "regenerate; nobody is in the frame"))
    for entity_id in cast:
        who = name(entity_id)
        before, after = start["characters"][entity_id], end["characters"][entity_id]
        if after["present"]:
            items.append(vq._item("cast", vq.HARD, f"Is {who} visible in the clip?", "yes",
                                  f"regenerate from the keyframe with {who} in it"))
        else:
            items.append(vq._item("cast", vq.SOFT, f"By the end of the clip, has {who} left?", "yes",
                                  f"regenerate; {who} leaves during this shot"))
            continue
        if after["outfit"] and after["outfit"] != before["outfit"]:
            outfit = vq._clean(after["outfit"])
            items.append(vq._item("outfit", vq.SOFT, f"At the end of the clip, is {who} wearing {outfit}?", "yes",
                                  f"regenerate; {who} ends the shot in {outfit}"))
        elif after["outfit"] and (not sheet_look or _first_frame_outfit_changed(after)):
            outfit = vq._clean(after["outfit"])
            items.append(vq._item("outfit", vq.SOFT, f"Does {who} wear {outfit} throughout the clip?", "yes",
                                  f"regenerate from a keyframe with {who} in {outfit}"))
        held_after = _carried(after, "hand")
        for prop_id in dict.fromkeys([*_carried(before, "hand"), *held_after]):  # QFB-4
            prop = _qa_item(end, prop_id)
            if not prop:
                continue
            holds = prop_id in held_after
            items.append(vq._item("holding", vq.SOFT, f"At the end of the clip, is {who} holding {prop}?",
                                  "yes" if holds else "no",
                                  f"regenerate; {who} {'still holds' if holds else 'no longer holds'} {prop} at the end"))
        worn_after = _carried(after, "worn")
        for prop_id in dict.fromkeys([*_carried(before, "worn"), *worn_after]):
            prop = _qa_item(end, prop_id)
            if not prop:
                continue
            wears = prop_id in worn_after
            items.append(vq._item("holding", vq.SOFT, f"At the end of the clip, is {who} wearing {prop}?",
                                  "yes" if wears else "no",
                                  f"regenerate; {who} {'still wears' if wears else 'no longer wears'} {prop} at the end"))
        condition_after, condition_before = _condition_text(after, sheet_look), _condition_text(before, sheet_look)
        if conditions and condition_after.strip():  # QFB-5
            condition = vq._clean(condition_after)
            if condition_after != condition_before:
                question = f"At the end of the clip, does {who} visibly show this condition: {condition}?"
                fix = f"regenerate; {who} ends the shot showing: {condition}"
            else:
                question = f"Does {who} visibly show this condition throughout the clip: {condition}?"
                fix = f"regenerate from a keyframe where {who} shows: {condition}"
            items.append(vq._item("condition", vq.SOFT, question, "yes", fix))
        if after["posture"] != before["posture"]:  # D6: the posture, never the movement
            items.append(vq._item("posture", vq.SOFT, f"At the end of the clip, is {who} {after['posture']}?", "yes",
                                  f"regenerate; {who} ends the shot {after['posture']}"))
        if record_looks and entity_id in record_looks and not (before.get("appearance") or after.get("appearance")):
            # D-04: the approved record's soft questions, throughout the clip.
            if changed is None:
                changed = _outfits_changed_in_scene(graph, reader)
            items.extend(record_questions.items(
                entity_id, who, record_looks[entity_id], clip=True, structured=structured, face_asked=False,
                costume=(entity_id not in changed and not _first_frame_outfit_changed(before)
                         and after["outfit"] == before["outfit"])))
    for opening_id, value in end["openings"].items():  # QFB-3
        door = _door_name(opening_id, openings, geo)
        if not door:
            continue
        what = vq._clean(door)
        if start["openings"].get(opening_id) != value:
            items.append(vq._item("opening", vq.SOFT, f"At the end of the clip, is {what} {value}?", "yes",
                                  f"regenerate; {what} is {value} at the end of the shot"))
        held_from, holder_then = _holder(start, opening_id, who_names)
        held_by, holder_now = _holder(end, opening_id, who_names)
        if held_by != held_from and _fixes.active():
            # S2-A fix pass M-3: blocking, never holding
            items += [vq._item("opening", vq.SOFT, q, a, c) for q, a, c in
                      _fixes.clip_blocking_items(what, holder_now, holder_then)]
        elif held_by != held_from:
            if holder_now:
                items.append(vq._item("opening", vq.SOFT, f"At the end of the clip, is {holder_now} holding {what} open?",
                                      "yes", f"regenerate; {holder_now} holds {what} open at the end of the shot"))
            if holder_then:
                items.append(vq._item("opening", vq.SOFT, f"At the end of the clip, is {holder_then} holding {what} open?",
                                      "no", f"regenerate; {holder_then} lets go of {what} during the shot"))
    for p in shot.get("performances") or []:
        if p.get("entity_id") not in cast or (no_expression and p.get("entity_id") in no_expression):  # C-01
            continue
        nuance = p.get("end_nuance") or p.get("nuance")
        if not nuance:
            continue
        who = name(p.get("entity_id"))
        cues = describe(nuance, p.get("intensity"))
        items.append(vq._item("expression", vq.SOFT, f"By the end of the clip, does {who} show {cues}?", "yes",
                              f"strengthen the contrast cues for {nuance} and regenerate"))
    talkers = [c for c in cast if end["characters"][c]["present"] or start["characters"][c]["present"]]
    if speaker in talkers:
        who = name(speaker)
        items.append(vq._item("mouth", vq.SOFT, f"Does {who}'s mouth move as if speaking?", "yes",
                              f"regenerate with {who} named as the speaker; check the lip-sync report"))
        for other in talkers:
            if other != speaker:
                items.append(vq._item("mouth", vq.SOFT, f"Does {name(other)}'s mouth move as if speaking?", "no",
                                      f"regenerate with every mouth but {who}'s closed (mouth rules)"))
    elif talkers:
        items.append(vq._item("mouth", vq.SOFT, "Does anyone's mouth move as if speaking?", "no",
                              "regenerate with every mouth closed (mouth rules); nobody speaks in this shot"))
    if lasting:
        items.extend(vq._lasting_items(direction_doc, shot_id, cast, name, clip=True))
    if abilities:
        items.extend(vq._ability_items(direction_doc, shot_id, cast, name, clip=True))
    items.append(vq._item("text", vq.SOFT, f"Does any {vq._LETTERING} appear?", "no",
                          "redraw the keyframe without lettering, then regenerate"))
    if timing:  # QFB-7: the one timed set, shared with the sound and vocal plans (QFD-4)
        for event_index, _event, sentence in _timed_events(graph, reader, shot, start, applied):
            item = vq._item("timing", vq.SOFT, f"Does this happen in the clip: {sentence}? If it does, give the second "
                            "it happens in seconds.", "yes", "regenerate; the planned action does not happen in the clip")
            item["event"] = f"{shot_id}#{event_index}"
            items.append(item)
    return vq._numbered(items)


# The v2 readers registered by ``register_readers`` (SA-P4 increment 1: ``end_state``; B2-1: ``walk`` and
# ``initial_state``; B2-2: ``names_for_shot`` and ``condition_of``; B2-3: ``places_for_shot`` and ``look_for_shot``;
# B2-4: ``compile_performance``; P4-F.a-4: ``compile_staging``; P4-F.b-2: ``keyframe_checklist`` and ``clip_checklist``,
# which ``rc3_visual_qa`` asks for stamped graphs; P4-F.c-2b: ``episode_end_state``, which ``rc3_episode_state`` asks for
# a stamped episode's scenes; P4-F.c-3: ``ledger_events``, which ``rc3_ledger`` asks for a stamped scene's events;
# P4-F.d-1: ``shot_spec``, which ``rc3_shot_spec`` asks for a stamped graph's shot; P4-F.d-2: ``audio_events``, which
# ``rc3_sound_plan`` and ``rc3_vocal_plan`` ask for a stamped scene's timed events and shot ends; P4-F.d-3:
# ``vocal_events``, which ``rc3_vocal_state`` asks for, and ``ability_events``, which W7's ``story_abilities`` asks for).
# ``check`` has no v2 reader (owner decision Q-B2-2 A): it fails closed and cannot be registered.
_READERS: dict[str, Any] = {"ability_events": ability_events_v2, "audio_events": audio_events_v2,
                            "clip_checklist": clip_checklist_v2, "compile_performance": compile_performance_v2,
                            "compile_staging": compile_staging_v2, "condition_of": condition_of_v2,
                            "end_state": end_state_v2, "episode_end_state": episode_end_state_v2,
                            "initial_state": initial_state_reader,
                            "keyframe_checklist": keyframe_checklist_v2, "ledger_events": ledger_events_v2,
                            "look_for_shot": look_for_shot_v2,
                            "names_for_shot": names_for_shot_v2, "places_for_shot": places_for_shot_v2,
                            "shot_spec": shot_spec_v2, "vocal_events": vocal_events_v2, "walk": walk_v2,
                            # CD-105: ``handoff_facts``, which ``rc3_handoff_carry.facts_for_shot`` asks for.
                            "handoff_facts": handoff_facts_v2}


def register_readers(names: list[str] | None = None) -> list[str]:
    """Make stamped graphs readable through ``rc3_scene_graph`` by registering v2 readers. Explicit only: importing this
    module registers nothing, and the one caller in ``app`` is the worker-startup hook (``app.workers.worker_startup``,
    SA-P4 P4-C-1), which calls this only when ``rc3_state_v2_readers_enabled`` is on (tests pin both). With it off, a
    worker that meets a stamped graph still fails closed. Returns the names registered."""
    chosen = sorted(_READERS) if names is None else list(names)
    unknown = [n for n in chosen if n not in _READERS]
    if unknown:
        raise KeyError(f"no v2 reader for {unknown} in this increment")
    for name in chosen:
        sg.register_v2_reader(name, _READERS[name])
    return chosen


def registry_gaps() -> list[str]:
    """SA-P4 P4-C-1: what keeps ``rc3_scene_graph``'s v2 registry from being exactly this engine's readers: a reader not
    registered, a name registered to another function, a registered name with no v2 reader here (``check`` among them).
    Empty only when the registry is exactly ``_READERS``. Reads the registry, never a graph."""
    registered = dict(sg._V2_READERS)
    gaps = [f"{name}: not registered" for name in sorted(_READERS) if name not in registered]
    gaps += [f"{name}: registered to another function" for name in sorted(_READERS)
             if name in registered and registered[name] is not _READERS[name]]
    gaps += [f"{name}: registered, but no v2 reader has this name" for name in sorted(set(registered) - set(_READERS))]
    return gaps


# --- the verified repair (D3, D10 S4; structural scope: owner decisions C1, C2, U-1 to U-8, 2026-11-18) ---------

_STATE_VERBS = S1_VERBS | {"reblock", "injure", "change_outfit", "move", "set_condition"} | set(sg.WORLD_VERBS)

# What a repair brief authorizes (C2, U-1 to U-4, U-8). Each finding the brief was built from (``findings``, aligned
# with the violations sent) authorizes, structurally and never from message text:
# - its shot, and for a shot change the entities it identifies: the finding's entity and its event's actor, target
#   and ``to`` (an entity) in the first reply (U-1 b);
# - NOT_REACHABLE: the starting location (``zone``, ``contained_in``) of the entity reach is judged on: the event's
#   object, or the outermost container it is taken from or put into; NOT_HOLDING, HELD_BY_OTHER and CONTAINER_CYCLE:
#   the starting location of the event's object (U-2). Never the actor, never held items;
# - a starting-state finding (no shot) of ``REPAIR_ENTRY_RULES``: exactly its entity and attribute (a finding without
#   an attribute authorizes nothing). A door's starting state only through such a finding (attribute ``opening``);
# - UNKNOWN_ZONE / UNKNOWN_OPENING, in a roomless scene only: adding the zone or opening it identifies (U-3);
# - every other rule (door rules and ACTOR_ABSENT included): shot changes only.
# A starting-state change also needs a paragraph of the scene's source naming the entity (U-8: otherwise it is staged
# as an action in a shot). The look is never repaired (U-4). Geography is compared only in a roomless scene, where the
# staged geography is the scene's geography; with a Bible room the engine reads the room, never the staged list (C1).
REPAIR_LOCATION_RULES = frozenset({"NOT_REACHABLE", "NOT_HOLDING", "HELD_BY_OTHER", "CONTAINER_CYCLE"})
REPAIR_ENTRY_RULES = frozenset({"ENTRY_DEPARTURE", "NEW_PROP_IN_CONTINUOUS_ENTRY", "PROP_ID_REPLACED", "ZONE_UNMAPPED",
                                "OPENING_UNMAPPED", "UNKNOWN_ENTITY", "HOLDER_CONFLICT", "CT07", "CT23", "CT25"})
REPAIR_LOCATION_FIELDS = frozenset({"zone", "contained_in"})
_REPAIR_RECORD = "<record>"  # a starting-state record added or removed
_REPAIR_ANY = "*"  # every field of the entity's record, the record itself included
_REPAIR_ATTRIBUTE_FIELDS = {
    "zone": {"zone", _first.DOORWAY}, "posture": {"posture"}, "movement": {"movement"}, "facing": {"facing"},
    "presence": {"present"}, "interaction": {"interaction"}, "condition": {"condition", "conditions"},
    "outfit": {"outfit"}, "holder": {"holder", "carry"}, "contained_in": {"contained_in"},
    "opening": {"state", "blocked_by"}, "prop": {_REPAIR_ANY},
}
# U-2 option D (owner decision 2026-11-18): free text that carries no state may change without a violation authorizing
# it, but only on a prop the brief already authorizes a change to, that the scene did not inherit (C-1: its payload's
# ``initial_state`` does not list it), from non-empty to non-empty text (C-6), and only when the caller says what was
# inherited (C-4: otherwise nothing is tolerated). A character's name, outfit and condition and a prop's condition stay
# strict. A prop whose only change is tolerated text needs no paragraph naming it (C-2: text is no state change, as an
# event's ``detail`` is not compared). The verdict lists what was tolerated; staging stores it with the accepted repair.
REPAIR_TOLERATED_TEXT = frozenset({"description"})


def initial_state_prop_ids(initial_state: dict[str, Any] | None) -> set[str]:
    """U-2 option D (C-1): the IDs a scene's payload ``initial_state`` gives the model as already existing: its objects'
    ``object_id`` and its characters' carried items (``carrying[].prop_id``). Openings are objects too; an opening is
    never a prop, so listing it tolerates nothing more."""
    state = initial_state if isinstance(initial_state, dict) else {}
    ids = {str(o["object_id"]) for o in state.get("objects") or [] if isinstance(o, dict) and o.get("object_id")}
    for c in state.get("characters") or []:
        if isinstance(c, dict):
            ids |= {str(x["prop_id"]) for x in c.get("carrying") or [] if isinstance(x, dict) and x.get("prop_id")}
    return ids


def _tolerated_text(entity: Any, fields: set[str], allowed: set[str], first_props: dict[str, Any],
                    second_props: dict[str, Any], inherited: set[str] | None) -> set[str]:
    """The fields of ``fields`` U-2 option D tolerates for ``entity`` (see ``REPAIR_TOLERATED_TEXT``): only text fields
    the brief does not already authorize, of a prop in both replies that the brief authorizes a change to (``allowed``)
    and that was not inherited."""
    if inherited is None or not allowed or _REPAIR_ANY in allowed or str(entity) in inherited \
            or entity not in first_props or entity not in second_props:
        return set()
    out = set()
    for field in (fields & REPAIR_TOLERATED_TEXT) - allowed:
        before, after = first_props[entity].get(field), second_props[entity].get(field)
        if isinstance(before, str) and isinstance(after, str) and before.strip() and after.strip():
            out.add(field)
    return out


_FIRST_KEYS = (_first.AT_CUT, _first.TIMING, _first.ACTION, _first.UNPLACED)


def _event_key(e: dict[str, Any]) -> str:
    return _canon({**{k: e.get(k) for k in ("verb", "actor", "target", "to", "reason", "characters", "outfit", "carry",
                                            "conditions")}, **{k: e[k] for k in _FIRST_KEYS if e.get(k)}})


def _outermost_container(container: Any, props: dict[str, Any]) -> Any:
    seen = set()
    while container and container not in seen and (props.get(container) or {}).get("contained_in"):
        seen.add(container)
        container = props[container]["contained_in"]
    return container


def repair_scope(first: dict[str, Any], findings: list[dict[str, Any]] | None, *, roomless: bool) -> dict[str, Any]:
    """What the findings a repair brief was built from authorize (see above): ``entities`` (for shot changes),
    ``entry`` (``{entity: fields}``), ``zones`` and ``openings`` (geography additions, roomless only). Pure."""
    scene = sg._scene(first)
    shots = {s.get("shot_id"): s for s in scene.get("shots") or []}
    props = {p.get("prop_id"): p for p in (scene.get("entry") or {}).get("props") or [] if isinstance(p, dict)}
    out: dict[str, Any] = {"entities": set(), "entry": {}, "zones": set(), "openings": set()}
    for f in findings or []:
        rule, shot, index, entity = f.get("rule"), f.get("shot"), f.get("eventIndex"), f.get("entity")
        if entity:
            out["entities"].add(entity)
        event = None
        if shot is not None and isinstance(index, int) and not isinstance(index, bool):
            events = (shots.get(shot) or {}).get("events") or []
            event = events[index] if 0 <= index < len(events) else None
        if event is not None:
            out["entities"] |= {x for x in (event.get("actor"), event.get("target")) if x and x != "system" and not (event.get(_first.UNTOLD) and x == event.get("actor"))}
            if event.get("to") in props:
                out["entities"].add(event["to"])
        if shot is None and rule in REPAIR_ENTRY_RULES and entity and f.get("attribute"):
            fields = set()
            for attribute in str(f["attribute"]).split(","):
                fields |= _REPAIR_ATTRIBUTE_FIELDS.get(attribute.strip(), set())
            if fields:
                out["entry"].setdefault(entity, set()).update(fields)
        elif event is not None and rule in REPAIR_LOCATION_RULES and event.get("target"):
            target = event["target"]
            container = event.get("to") if event.get("to") in props else (props.get(target) or {}).get("contained_in")
            where = _outermost_container(container, props) if rule == "NOT_REACHABLE" and container else target
            out["entry"].setdefault(where, set()).update(REPAIR_LOCATION_FIELDS)
        if roomless and rule == "UNKNOWN_ZONE":
            missing = event.get("to") if event is not None else (f.get("evidence") or {}).get("staged")
            if missing:
                out["zones"].add(missing)
        if roomless and rule == "UNKNOWN_OPENING":
            missing = event.get("target") if event is not None else entity
            if missing:
                out["openings"].add(missing)
    return out


def _entry_changes(first: dict[str, Any], second: dict[str, Any]) -> dict[str, set[str]]:
    """``{entity: fields}`` changed at the start, keyed by ID (list order is no change). A prop entering or leaving a
    character's ``holding`` is a change of that prop's ``holder``; a record added or removed is ``<record>``."""
    out: dict[str, set[str]] = {}
    ea, eb = first.get("entry") or {}, second.get("entry") or {}
    for part, key in (("characters", "entity_id"), ("props", "prop_id"), ("openings", "opening_id")):
        before = {x.get(key): x for x in ea.get(part) or [] if isinstance(x, dict)}
        after = {x.get(key): x for x in eb.get(part) or [] if isinstance(x, dict)}
        for i in set(before) | set(after):
            x, y = before.get(i), after.get(i)
            if x is None or y is None:
                out.setdefault(i, set()).add(_REPAIR_RECORD)
                continue
            for field in set(x) | set(y):
                if field not in (key, "holding") and _canon(x.get(field)) != _canon(y.get(field)):
                    out.setdefault(i, set()).add(field)
            if part == "characters":
                for pid in set(x.get("holding") or []) ^ set(y.get("holding") or []):
                    out.setdefault(pid, set()).add("holder")
    return out


def _paragraphs_naming(entity: Any, paragraphs: list[dict[str, Any]] | None,
                       names: dict[str, Any] | None = None) -> list[str]:
    """The paragraphs that name ``entity``: its ID inline or, with ``names`` (audit RC3-01, span tagging writes an ID
    only where a reference was verified), one of its glossary names at the start of a word."""
    pattern = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(str(entity))}(?![A-Za-z0-9_])")
    forms = [str(f) for f in (names or {}).get(str(entity)) or () if f]
    by_name = re.compile(r"(?<![가-힣A-Za-z0-9_])(?:" + "|".join(re.escape(f) + ("(?![A-Za-z])" if f[-1].isascii() and f[-1].isalpha() else "") for f in forms)
                         + ")") if forms else None  # "Ann" is not named by "Annette"; a Korean name takes particles

    def names_it(text: str) -> bool:
        return bool(pattern.search(text)) or (by_name is not None and bool(by_name.search(text)))

    return [str(p.get("id")) for p in paragraphs or [] if isinstance(p, dict) and names_it(str(p.get("text") or ""))]


def _geography_ids(scene: dict[str, Any]) -> dict[str, Any]:
    geography = scene.get("geography") or {}
    return {"zones": {str(z.get("zone_id")) for z in geography.get("zones") or [] if isinstance(z, dict)},
            "openings": {str(o.get("opening_id")): sorted(str(x) for x in o.get("between") or [])
                         for o in geography.get("openings") or [] if isinstance(o, dict)}}


def verify_repair(first: dict[str, Any], second: dict[str, Any], violations_sent: list[dict[str, Any]],
                  room: dict[str, Any] | None = None, beats: list[dict[str, Any]] | None = None, *,
                  findings: list[dict[str, Any]] | None = None,
                  paragraphs: list[dict[str, Any]] | None = None,
                  inherited: set[str] | frozenset[str] | list[str] | None = None,
                  entity_names: dict[str, Any] | None = None) -> dict[str, Any]:
    """Compared with the first reply, the repair may change only the shots and entities its violations name (D3), as
    the findings it was built from identify them structurally (``repair_scope``; ``findings`` None: no starting-state
    change and no entity of an unnamed shot is authorized). A starting-state change must also be named by a paragraph
    of the scene (``paragraphs``, the payload's ``source``); the look never changes; a roomless scene's geography only
    as its UNKNOWN_ZONE / UNKNOWN_OPENING findings identify. A new state-changing event must cite this scene's
    paragraphs (D10 S4) and must not change side or room. Otherwise ``REPAIR_UNSUPPORTED_CHANGE``: the repair is
    rejected and the first reply's findings stand.

    U-2 option D: with ``inherited`` (the prop IDs the scene's payload ``initial_state`` lists, from
    ``initial_state_prop_ids``), a prop's description may change as ``REPAIR_TOLERATED_TEXT`` says; ``inherited`` None
    tolerates nothing. The verdict's ``tolerated`` lists each such change (``{"entity", "field"}``)."""
    room = room or derive_room(None)
    geo = _scene_geo(room, first)
    named_shots = {v.get("shot_id") for v in violations_sent or [] if v.get("shot_id")}
    a, b = sg._scene(first), sg._scene(second)
    ids = set()
    for part in ("characters", "props", "openings"):
        for x in (a.get("entry") or {}).get(part) or []:
            ids.add(x.get("entity_id") or x.get("prop_id") or x.get("opening_id"))
    ids |= set(sg._openings(a))
    scope = repair_scope(first, findings, roomless=bool(room.get("roomless")))
    named = scope["entities"]
    reasons = []

    def entities(e: dict[str, Any]) -> set[str]:
        """Characters, props and openings an event touches. A zone (``to`` of a move or a crossing) is a place,
        not an entity a violation names."""
        out = {None if e.get(_first.UNTOLD) else e.get("actor"), e.get("target")}
        if e.get("to") in ids:
            out.add(e.get("to"))
        out |= {c.get("entity_id") for c in e.get("characters") or []}
        return {x for x in out if x and x != "system"}

    first_props = {p.get("prop_id"): p for p in (a.get("entry") or {}).get("props") or [] if isinstance(p, dict)}
    second_props = {p.get("prop_id"): p for p in (b.get("entry") or {}).get("props") or [] if isinstance(p, dict)}
    known = None if inherited is None else {str(x) for x in inherited}
    tolerated: list[dict[str, Any]] = []
    unproven: dict[Any, set[str]] = {}  # the injuries at the start the findings ask a source for, by person
    for f in findings or []:
        if f.get("rule") == _first.INJURY and (f.get("evidence") or {}).get("condition"):
            unproven.setdefault(f.get("entity"), set()).add(f["evidence"]["condition"])
    hurt = [_first.injured_here(x.get("shots") or [], ids) if unproven else {} for x in (a, b)]
    parts = [{c.get("entity_id"): c.get("conditions") or [] for c in (x.get("entry") or {}).get("characters") or [] if isinstance(c, dict)}
             if unproven else {} for x in (a, b)]
    for entity, fields in sorted(_entry_changes(a, b).items(), key=lambda kv: str(kv[0])):
        allowed = scope["entry"].get(entity) or set()
        if entity in unproven and "conditions" in fields and all(entity in x for x in parts) and _first.injury_may_change(
                *(x[entity] for x in parts), unproven[entity], _part_key, *(x.get(entity) or [] for x in hurt)):
            fields = fields - {"conditions"}  # it names its own paragraphs, or is now told in a shot
        text = _tolerated_text(entity, fields, allowed, first_props, second_props, known)
        tolerated += [{"entity": entity, "field": f} for f in sorted(text)]
        fields = fields - text
        if not fields:
            continue  # U-2 option D, C-2: only tolerated text changed, which is no state change
        outside = sorted(f for f in fields if _REPAIR_ANY not in allowed and f not in allowed)
        if outside:
            reasons.append(f"entry {entity} {', '.join(outside)} changed but no violation authorizes it")
        elif not _paragraphs_naming(entity, paragraphs, entity_names):
            reasons.append(f"entry {entity} changed but no paragraph of this scene names it: stage it in a shot")
    was, now = (set((x.get("entry") or {}).get(_first.BURNING) or []) for x in (a, b))
    begun = {f.get("entity") for f in findings or [] if f.get("rule") == "ENTRY_DEPARTURE" and f.get("attribute") == _first.BURNING}
    if was != now:
        # What a sent finding asks for, and nothing else: a fire that shot puts out burned as the scene began, one for each finding; a
        # fire no event lit is taken off the list.
        missing = [f.get("shot") for f in findings or [] if f.get("rule") == _first.NOT_BURNING]
        put_out = {e.get("target") or _first.PLACE for s in b.get("shots") or [] if s.get("shot_id") in missing
                   for e in s.get("events") or [] if e.get("verb") == "extinguish"}
        if was - now - begun or now - was - put_out or len(now - was) > len(missing):
            reasons.append(f"entry {_first.BURNING} changed but no violation authorizes it")
    if _canon(a.get("look") or {}) != _canon(b.get("look") or {}):
        reasons.append("the repair changed the look, which is never repaired")
    if room.get("roomless"):
        ga, gb = _geography_ids(a), _geography_ids(b)
        for zone in sorted(gb["zones"] - ga["zones"] - scope["zones"]):
            reasons.append(f"geography zone {zone} added but no violation identifies it")
        for zone in sorted(ga["zones"] - gb["zones"]):
            reasons.append(f"geography zone {zone} removed")
        for oid in sorted(set(ga["openings"]) | set(gb["openings"])):
            before, after = ga["openings"].get(oid), gb["openings"].get(oid)
            if before != after and not (before is None and oid in scope["openings"]):
                reasons.append(f"geography opening {oid} {'added' if before is None else 'removed' if after is None else 'changed'}"
                               " but no violation identifies it")
    shots_a = {s.get("shot_id"): s for s in a.get("shots") or []}
    shots_b = {s.get("shot_id"): s for s in b.get("shots") or []}
    if list(shots_a) != list(shots_b):
        reasons.append("the repair changed the shot list")
    scene_refs = None if beats is None else {r for bt in beats for r in bt.get("source_refs") or []}
    cast = {c.get("entity_id") for c in (a.get("entry") or {}).get("characters") or [] if isinstance(c, dict)}
    for thing in _first.unasked(list(shots_a.values()), list(shots_b.values()), findings or [], cast,
                                {k: p.get("contained_in") for k, p in first_props.items()}):
        reasons.append(f"{thing}: moved, opened or shut by somebody unnamed, and nothing asked about says so")
    # an event written in place of a note the state spoke against needs its paragraph too, a posture's like any other
    cited = _STATE_VERBS | ({"sit", "stand", "lie", _first.KNEEL} if any(f.get("rule") == _first.AGAINST_STATE for f in findings or []) else set())
    for sid in shots_b:
        ea, eb = (shots_a.get(sid) or {}).get("events") or [], (shots_b.get(sid) or {}).get("events") or []
        if sid not in named_shots and any((shots_a.get(sid) or {}).get(k) != shots_b[sid].get(k)
                                          for k in (_first.CONTACTS, _first.NOT_STAGED)):
            reasons.append(f"{sid}: what is touched or left open in it changed but it was not named")
        if [_event_key(e) for e in ea] == [_event_key(e) for e in eb]:
            continue
        keys_a = [_event_key(e) for e in ea]
        changed = [e for e in eb if _event_key(e) not in keys_a] + [e for e in ea if _event_key(e) not in [_event_key(x) for x in eb]]
        if not changed:
            changed = eb  # a reorder: every event of the shot is involved
        if begun and sid == next(iter(shots_b)):  # a fire no event lit, now written as one: what the finding asks for
            changed = [e for e in changed if not (e.get("verb") == "burn" and (e.get("target") or _first.PLACE) in begun)]
        # an injury at the start that nothing proved, now told by an event, or no longer told by one: who caused it need not be named
        told = [e for who in unproven for e in hurt[1].get(who) or [] if _event_key(e) not in keys_a]
        told += [e for who, keys in unproven.items() for e in hurt[0].get(who) or []
                 if any(_first.tells(e, p, _part_key) for p in parts[0].get(who) or [] if _part_key(p) in keys)]
        changed = [e for e in changed if e not in told]
        if sid not in named_shots and not all(entities(e) <= named and (entities(e) or not e.get(_first.UNTOLD)) for e in changed):
            reasons.append(f"{sid} changed but neither it nor its entities were named")
        for e in eb:
            if _event_key(e) in keys_a or e.get("verb") not in cited:
                continue
            refs = e.get("source_refs") or []
            if scene_refs is not None and e.get("verb") != "reblock" and not (refs and all(r in scene_refs for r in refs)):
                reasons.append(f"{sid}: a new {e.get('verb')} with no paragraph of this scene")
            if e.get("verb") == "reblock" and e.get("reason") == "story_beat" and scene_refs is not None \
                    and not (refs and all(r in scene_refs for r in refs)):
                reasons.append(f"{sid}: a new story_beat reblock with no paragraph of this scene")
            if e.get("verb") == "reblock" and not refs and e.get("reason") not in ("cut_new_setup", "time_passes"):
                reasons.append(f"{sid}: a new sourceless reblock")
            if e.get("verb") == "cross":
                there, _ = resolve_zone(geo, e.get("to"))
                if there is not None and not geo["roomless"] and space_of(geo, there) != "room":
                    reasons.append(f"{sid}: a new crossing to {there} changes side")
    return {"ok": not reasons, "reasons": reasons, "tolerated": tolerated,
            "findings": [_finding("REPAIR_UNSUPPORTED_CHANGE", sg._scene(first).get("scene_id"), None, None, message=r)
                         for r in reasons]}

"""Where Direction wants people and doors, as data beside its words (spatial ownership, stage 3; ``rc4_direction_positions_enabled``).

The shot itself does not change: the data is taken off the reply (``taken_off``), settled (``record``) and stored on the
Direction document as ``directionPositions``, outside ``direction`` and its digest. Direction's positions are what it asks
for, never where anybody is: staging places them, and nothing here changes staging or is sent to a model.

A value is kept only where it can mean one thing. What Direction left empty stays empty; what contradicts itself (seen, yet
not there; in the doorway of a closed door), is no value of its kind, or names somebody who is not in the story or a room the
place plan does not have is emptied and listed in ``dropped``, value by value: the rest of the shot is kept. Each shot keeps the digest of the words it was written with: once somebody edits those
words the data is no longer of them, and ``of_shot`` gives nothing.

Pure: no I/O, no settings, no model call.
"""

from __future__ import annotations

import copy
import hashlib
import json
from typing import Any

from app.prompts.rc4_direction_positions import (
    CAMERA_PLACE,
    DEPTHS,
    DOOR_STATES,
    FIELD,
    SEEN,
    SIDES,
)

SCHEMA = "rc4.direction_positions.v1"
KEY = "directionPositions"
START, END = "start", "end"

MISSING, INVALID, NO_VALUE = "missing", "invalid", "no_such_value"
NO_CAMERA_ROOM = "no_room_of_the_plan_for_the_camera"
NOBODY, UNKNOWN_ROOM, UNKNOWN_DOOR = "nobody_of_the_story", "no_room_of_the_plan", "no_door_of_the_plan"
_ONE_OF = {"here": ("yes", "no"), "seen": SEEN, "side": SIDES, "depth": DEPTHS, "state": DOOR_STATES}
_MOST, _LONGEST, _LISTED = 20, 80, 200  # people or doors of a moment, letters of a name, things listed as dropped
TWICE, NOT_THERE, SHUT_DOOR, NOT_SEEN = "said_twice", "seen_but_not_there", "in_the_doorway_of_a_closed_door", "a_side_but_not_seen"

_WORDS = ("entry_state", "exit_state", "composition", "focus", "camera_movement", "audio_intent")


def words_digest(shot: dict[str, Any]) -> str:
    """Of the words that tell where people and doors are; its purpose is not among them."""
    said = [shot.get(k) for k in _WORDS] + [[a.get("actor_ref"), a.get("instruction")] for a in shot.get("acting") or []]
    return hashlib.sha256(json.dumps(said, ensure_ascii=False).encode()).hexdigest()[:16]


def taken_off(reply: Any) -> tuple[Any, list[Any] | None]:
    """``(the reply without positions, each shot's positions in the order of the shots)``. The input is not changed; None
    where the reply has no list of shots."""
    payload = reply.get("payload") if isinstance(reply, dict) else None
    shots = payload.get("shots") if isinstance(payload, dict) else None
    if not isinstance(shots, list):
        return reply, None
    said = [copy.deepcopy(s.get(FIELD)) if isinstance(s, dict) else None for s in shots]
    plain = [{k: v for k, v in s.items() if k != FIELD} if isinstance(s, dict) else s for s in shots]
    return {**reply, "payload": {**payload, "shots": plain}}, said


def _cast(direction: dict[str, Any], script: dict[str, Any], story_pack: dict[str, Any] | None) -> set[str]:
    beats = [b for s in script.get("scenes") or [] for b in s.get("beats") or []]
    out = {str(e.get("entity_id")) for e in (story_pack or {}).get("entities") or [] if isinstance(e, dict)}
    out |= {str(a) for b in beats for a in b.get("actor_refs") or []}
    for shot in direction.get("shots") or []:
        out |= {str(a.get("actor_ref")) for a in shot.get("acting") or []}
        out |= {str(a)[5:] for a in shot.get("asset_ids") or [] if str(a).startswith("CHAR:")}
    return out


def _plans(script: dict[str, Any], planned: dict[str, dict[str, Any]] | None) -> dict[str, dict[str, Any]]:
    """Per scene at a planned place: the room of each spot, and what each room and each opening is called."""
    out = {}
    for scene in script.get("scenes") or []:
        record = (planned or {}).get(str(scene.get("location_ref")))
        if record:
            out[str(scene.get("scene_id"))] = {
                "rooms": {str(z["zoneId"]): str(z["room"]) for z in record.get("zones") or []},
                "names": {str(r["roomId"]): str(r.get("label") or "") for r in record.get("rooms") or []},
                "doors": {str(o["openingId"]): str(o.get("label") or "") for o in record.get("openings") or []}}
    return out


def _text(value: Any) -> str | None:
    """A name or a value as it can be stored; None for an empty one, one too long to be a name, or no text at all."""
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > _LONGEST:
        return None
    return None if any("\ud800" <= c <= "\udfff" for c in value) else value.strip()  # half a character cannot be stored


def _read(said: Any, keys: tuple[str, ...], name: str, drop: Any) -> list[dict[str, Any]]:
    """The entries of a list that have a name, each value one of its kind or None."""
    out = []
    for entry in (said if isinstance(said, list) else [])[:_MOST]:
        who = _text(entry.get(name)) if isinstance(entry, dict) else None
        if who is None:
            continue
        values: dict[str, Any] = {}
        for key in keys:
            raw, value = entry.get(key), _text(entry.get(key))
            if key in _ONE_OF and value is not None:
                value = value.lower() if value.lower() in _ONE_OF[key] else None
            if value is None and raw not in (None, "") and str(raw).strip():
                drop(NO_VALUE, who, key)
            values[key] = {"yes": True, "no": False}.get(str(value)) if key == "here" else value
        out.append({name: who, **values})
    return out


def _settled(said: dict[str, Any], first: bool, cast: set[str], plan: dict[str, Any] | None) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """One moment, with what cannot be meant emptied, and why."""
    dropped: list[dict[str, Any]] = []

    def drop(why: str, who: str, value: Any) -> None:
        dropped.append({"why": why, "of": who, "value": value})

    doors: dict[str, str | None] = {}
    for d in _read(said.get("doors"), ("state",), "door", drop):
        name, state = d["door"], d["state"]
        if state is None:
            continue
        if plan is not None and name not in plan["doors"]:
            drop(UNKNOWN_DOOR, name, state)
        elif doors.get(name, state) != state:
            drop(TWICE, name, "state")
            doors[name] = None
        else:
            doors.setdefault(name, state)
    people: dict[str, dict[str, Any]] = {}
    for p in _read(said.get("people"), ("here", *(("seen", "side", "depth") if first else ()), "place", "doorway", "posture"), "who", drop):
        who, told = p["who"], {k: v for k, v in p.items() if k != "who"}
        if who not in cast:
            drop(NOBODY, who, None)
        elif who in people:
            for k, v in told.items():
                if people[who][k] != v:
                    drop(TWICE, who, k)
                    people[who][k] = None
        else:
            people[who] = told
    shut: set[str] = set()
    for who, p in people.items():
        if plan is not None and p["place"] is not None and p["place"] not in plan["names"]:
            drop(UNKNOWN_ROOM, who, p["place"])
            p["place"] = None
        if plan is not None and p["doorway"] is not None and p["doorway"] not in plan["doors"]:
            drop(UNKNOWN_DOOR, who, p["doorway"])
            p["doorway"] = None
        if p["here"] is False and p.get("seen") in ("yes", "partly"):
            drop(NOT_THERE, who, p["seen"])
            p["here"] = p["seen"] = None
        if p["here"] is False:  # where somebody is who is somewhere else is not asked
            p["place"] = p["doorway"] = p["posture"] = None
        if p.get("seen") in ("later", "no") and (p["side"] or p["depth"]):
            drop(NOT_SEEN, who, p["side"] or p["depth"])
            p["side"] = p["depth"] = None
        if p["doorway"] is not None and doors.get(p["doorway"]) == "closed":
            drop(SHUT_DOOR, who, p["doorway"])
            shut.add(p["doorway"])
            p["doorway"] = None
    return {"people": [{"who": w, **p} for w, p in people.items()],
            "doors": [{"door": d, "state": s} for d, s in doors.items() if s and d not in shut]}, dropped


def record(direction: dict[str, Any], said: list[Any] | None, script: dict[str, Any],
           planned: dict[str, dict[str, Any]] | None = None, story_pack: dict[str, Any] | None = None) -> dict[str, Any]:
    """The ``directionPositions`` of a finished direction; ``said`` as ``taken_off`` gave it, ``planned`` the place plans
    Direction was sent, by script place."""
    shots = direction.get("shots") or []
    said = said if said is not None and len(said) == len(shots) else [None] * len(shots)
    cast, plans = _cast(direction, script, story_pack), _plans(script, planned)
    out: dict[str, Any] = {}
    dropped: list[dict[str, Any]] = []
    for shot, positions in zip(shots, said, strict=True):
        data, lost = _of_shot(shot, positions, cast, plans)
        dropped += lost
        if data is not None:
            out[str(shot.get("shot_id"))] = data
    return {"schema": SCHEMA, "shots": out, "plans": {k: dict(p) for k, p in plans.items()},
            "dropped": dropped[:_LISTED]}


def _of_shot(shot: dict[str, Any], positions: Any, cast: set[str], plans: dict[str, dict[str, Any]]) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    shot_id = str(shot.get("shot_id"))
    if not isinstance(positions, dict) or not all(isinstance(positions.get(when), dict) for when in (START, END)):
        return None, [{"shot": shot_id, "why": MISSING if positions is None else INVALID}]
    moments, dropped = {}, []
    for when in (START, END):
        moments[when], lost = _settled(positions[when], when == START, cast, plans.get(str(shot.get("scene_id"))))
        dropped += [{"shot": shot_id, "when": when, **d} for d in lost]
    if CAMERA_PLACE in positions[START]:  # stage 5: only where Direction was asked; None: it was, and its words do not say
        room, plan = _text(positions[START][CAMERA_PLACE]), plans.get(str(shot.get("scene_id")))
        if room is not None and plan is not None and room not in plan["names"]:
            dropped.append({"shot": shot_id, "when": START, "why": NO_CAMERA_ROOM, "of": "", "value": room})
            room = None
        moments[START][CAMERA_PLACE] = room
    return {"words": words_digest(shot), **moments}, dropped


def rewritten(kept: dict[str, Any], direction: dict[str, Any], said: dict[str, Any], script: dict[str, Any],
              story_pack: dict[str, Any] | None = None) -> dict[str, Any]:
    """The record ``kept`` with the shots of ``said`` (``{shot_id: positions}``) as they are told now, their words in ``direction`` having
    been written again (stage 4C). Every other shot, and the place plans, stay as they were kept."""
    cast, shots = _cast(direction, script, story_pack), dict(kept.get("shots") or {})
    dropped = [d for d in kept.get("dropped") or [] if d.get("shot") not in said]
    for shot in direction.get("shots") or []:
        if (shot_id := str(shot.get("shot_id"))) in said:
            data, lost = _of_shot(shot, said[shot_id], cast, kept.get("plans") or {})
            dropped += lost
            shots.pop(shot_id, None)
            if data is not None:
                shots[shot_id] = data
    order = {str(s.get("shot_id")): k for k, s in enumerate(direction.get("shots") or [])}
    return {**kept, "shots": dict(sorted(shots.items(), key=lambda x: order.get(x[0], len(order)))), "dropped": dropped[:_LISTED]}


def as_told(data: dict[str, Any]) -> dict[str, Any]:
    """A shot's kept positions as Direction writes them (``POSITIONS_SCHEMA``): every value a string, empty where it says nothing."""
    def text(value: Any) -> str:
        return "" if value is None else ("yes" if value else "no") if isinstance(value, bool) else str(value)
    return {when: {"people": [{k: text(v) for k, v in p.items()} for p in data[when]["people"]],
                   "doors": [{k: text(v) for k, v in d.items()} for d in data[when]["doors"]],
                   **({CAMERA_PLACE: text(data[when][CAMERA_PLACE])} if CAMERA_PLACE in data[when] else {})} for when in (START, END)}


def with_camera(direction_doc: dict[str, Any] | None) -> bool:
    """Whether this Direction was asked in which room its camera stands."""
    shots = ((direction_doc or {}).get(KEY) or {}).get("shots") or {}
    return any(CAMERA_PLACE in (s.get(START) or {}) for s in shots.values())


def of_shot(direction_doc: dict[str, Any] | None, shot_id: str) -> dict[str, Any] | None:
    """``{start, end, plan}`` of a shot, while its words are the ones the data was written with; else None."""
    kept = (direction_doc or {}).get(KEY) or {}
    data = (kept.get("shots") or {}).get(shot_id)
    shot = next((s for s in ((direction_doc or {}).get("direction") or {}).get("shots") or [] if s.get("shot_id") == shot_id), None)
    if kept.get("schema") != SCHEMA or not data or shot is None or data["words"] != words_digest(shot):
        return None
    return {START: data[START], END: data[END], "plan": (kept.get("plans") or {}).get(str(shot.get("scene_id")))}

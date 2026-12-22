"""RC3 scene graph v1 (batch 3, intent rc3-shots-have-no-scene-state; spec S2-S3).

A scene graph is what the staging pass writes for one scene: its geography and look, every
character's and prop's state when the scene starts, and per shot the camera, who is in frame and
the events that change state. The model proposes the events; code applies them, so every shot's
start and end state is computed, never written by a model, and a plan that contradicts itself is
caught before anything is drawn:

- nobody is in frame who is absent; nobody enters twice or leaves twice;
- a door is not opened twice (the 2026-11-13 batch 1 shot that "opens the door" again);
- a prop is handed over only by whoever holds it;
- an outfit changes only through an event with a source paragraph (Narin "getting dressed" while
  dressed);
- every character in frame has a sheet; screen sides hold between consecutive two-shots.

``compile_staging`` turns a shot's state into the STAGING block appended to frame and clip
prompts.

Pure: no I/O.
"""

from __future__ import annotations

import copy
import re
from typing import Any

ERROR = "error"
WARNING = "warning"

# W3 (intent rc3-lasting-facts-cannot-change-or-end): changes that outlast the scene. The staging
# schema offers them only with the world state gate; each needs a source paragraph.
WORLD_VERBS = ("heal", "change_hair", "damage", "destroy", "repair", "burn", "extinguish", "flood")
# W7 (intent rc3-abilities-have-no-shape): an ability used, lost or gained, named by its id
# (``detail``); offered only with the abilities gate. They change no scene state.
ABILITY_VERBS = ("use_ability", "lose_ability", "gain_ability")
# W8 (intent rc3-relationships-and-personas-are-not-data): a character enters an identity state
# (persona, possession, disguise, form) named by its id, or leaves it ("none"); offered only with
# the relationships gate. They change no scene state: the state is a lasting fact (W3/W4).
IDENTITY_VERBS = ("switch_identity", "transform")
VERBS = (
    "enter", "exit", "move", "turn", "sit", "stand", "lie",
    "pick_up", "put_down", "hand_over", "open", "close", "change_outfit",
    "appear", "disappear", "hug", "push", "fall", "injure",
    *WORLD_VERBS,
    *ABILITY_VERBS,
    *IDENTITY_VERBS,
)
# RC4 E1c (design §6.5, D6): offered only with constrained staging. ``cross`` passes through an opening
# (``target``) into a zone (``to``); ``reblock`` repositions characters at a cut, with a reason. Kept out of
# ``VERBS`` so nothing changes while the gate is off.
CONSTRAINED_VERBS = ("cross", "reblock")
REBLOCK_REASONS = ("cut_new_setup", "time_passes", "story_beat", "owner_instruction")
_PLACE_ONLY = {"burn": "burning", "extinguish": "burned", "flood": "flooded"}
_OBJECT_OR_PLACE = {"damage": "damaged", "destroy": "destroyed", "repair": ""}
_ARRIVE = {"enter", "appear"}
_LEAVE = {"exit", "disappear"}
_POSTURE = {"sit": "sitting", "stand": "standing", "lie": "lying", "fall": "fallen"}
_ENDS_INTERACTION = {"sit", "stand", "lie", "fall", "move", "exit", "disappear", "cross"}

# What a `fall` event's detail says when the character really goes down (English and Korean).
_FALL_WORDS = re.compile(
    r"\b(?:fall|falls|fell|fallen|falling|trip|trips|tripped|stumbl\w*|collaps\w*|slip|slips|slipped|tumbl\w*"
    r"|knock\w* (?:down|over)|to the (?:floor|ground)|on the (?:floor|ground)|onto the (?:floor|ground))\b"
    r"|넘어|쓰러|주저앉|엉덩방아|미끄러|나동그라",
    re.IGNORECASE,
)


def is_fall(detail: Any) -> bool:
    """A `fall` event is a fall unless its detail describes something else (a collision). No detail: a fall."""
    text = str(detail or "").strip()
    return not text or bool(_FALL_WORDS.search(text))
_MOVING_CAMERA = {"pan", "track", "handheld", "dolly_in", "dolly_out", "tilt"}


def _violation(level: str, code: str, shot_id: Any, message: str) -> dict[str, Any]:
    return {"level": level, "code": code, "shot_id": shot_id, "message": message}


# --- RC4 E1 P1: the stamp check ---------------------------------------------------------------------------------
# A graph staged under the v2 scene-state model carries an engine-owned stamp (``graph["stamp"]["stateModel"]``,
# written by ``rc3_state_v2.stamp``). Such a graph is never read by the v1 bodies below: each of the ten
# state-reading functions sends it to the v2 reader registered for it, and with none registered it fails closed
# (``StampedGraphError``) instead of running v1 transitions on v4 verbs. P1 registers no reader: nothing writes
# stamped graphs before P4, which registers them. Unstamped graphs (every stored direction) are untouched.


def _door_v2(graph: Any) -> bool:
    """RC4 D5 (c), P1b: a v1 graph staged with the production door fix on (``stamp: {"doorModel": "v2"}``, no
    ``stateModel``). Read from the graph alone, never from the flag, so a stamped graph keeps its doors (D5 rollback)."""
    stamp = graph.get("stamp") if isinstance(graph, dict) else None
    return isinstance(stamp, dict) and stamp.get("doorModel") == "v2" and not stamp.get("stateModel")


class StampedGraphError(RuntimeError):
    """A stamped (v2) graph reached a v1 state reader with no v2 reader registered for it."""


_V2_READERS: dict[str, Any] = {}


def _stamped(graph: Any) -> bool:
    return isinstance(graph, dict) and isinstance(graph.get("stamp"), dict) and bool(graph["stamp"].get("stateModel"))


def register_v2_reader(name: str, reader: Any) -> None:
    """P4: the v2 reader for one of the ten state-reading functions (same arguments, same return shape)."""
    _V2_READERS[name] = reader


def _v2(name: str, *args: Any, **kwargs: Any) -> Any:
    reader = _V2_READERS.get(name)
    if reader is None:
        raise StampedGraphError(f"{name}: a stamped (v2) graph needs its v2 reader, which is registered in P4")
    return reader(*args, **kwargs)


def _scene(graph: dict[str, Any] | None) -> dict[str, Any]:
    return (graph or {}).get("scene") or {}


def _zones(scene: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {z.get("zone_id"): z for z in (scene.get("geography") or {}).get("zones") or []}


def _openings(scene: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {o.get("opening_id"): o for o in (scene.get("geography") or {}).get("openings") or []}


def initial_state(graph: dict[str, Any] | None) -> dict[str, Any]:
    """The scene's entry state: characters, props and openings by id."""
    if _stamped(graph):
        return _v2("initial_state", graph)
    entry = _scene(graph).get("entry") or {}
    characters = {}
    for c in entry.get("characters") or []:
        characters[c.get("entity_id")] = {
            "name": c.get("name") or "",
            "present": bool(c.get("present")),
            "zone": c.get("zone"),
            "posture": c.get("posture") or "standing",
            "facing": c.get("facing") or "",
            "holding": list(c.get("holding") or []),
            "outfit": c.get("outfit") or "",
            "condition": c.get("condition") or "",
        }
        if c.get("interaction"):
            # D6 (constrained staging only): sitting on, leaning on, talking to… Absent otherwise, so the
            # state of a graph staged without the gate is unchanged.
            characters[c.get("entity_id")]["interaction"] = c["interaction"]
    props = {}
    for p in entry.get("props") or []:
        props[p.get("prop_id")] = {
            "description": p.get("description") or "",
            "holder": p.get("holder"),
            "zone": p.get("zone"),
            "condition": p.get("condition") or "",
        }
    openings = {o.get("opening_id"): o.get("state") or "closed" for o in entry.get("openings") or []}
    extra: dict[str, Any] = {}
    if "place_condition" in entry:
        # W3: the place's visible condition; graphs made without the gate have no such key.
        extra["place"] = {"condition": entry.get("place_condition") or ""}
    # A held prop is written on both sides (the prop's holder, the character's holding); make them
    # agree, so either is enough. A real conflict is reported by _entry_violations.
    for prop_id, p in props.items():
        holder = characters.get(p["holder"])
        if holder is not None and prop_id not in holder["holding"]:
            holder["holding"].append(prop_id)
    for entity_id, c in characters.items():
        for prop_id in c["holding"]:
            if prop_id in props and not props[prop_id]["holder"]:
                props[prop_id]["holder"] = entity_id
    return {"characters": characters, "props": props, "openings": openings, **extra}


def _entry_violations(graph: dict[str, Any]) -> list[dict[str, Any]]:
    scene = _scene(graph)
    zones = _zones(scene)
    openings = _openings(scene)
    state = initial_state(graph)
    out = []
    for entity_id, c in state["characters"].items():
        if c["present"] and c["zone"] not in zones:
            out.append(_violation(ERROR, "UNKNOWN_ZONE", None, f"{entity_id} starts in unknown zone {c['zone']!r}"))
        for prop_id in c["holding"]:
            if prop_id not in state["props"]:
                out.append(_violation(ERROR, "UNKNOWN_ENTITY", None, f"{entity_id} holds unknown prop {prop_id!r}"))
    holders: dict[str, list[str]] = {}
    for entity_id, c in state["characters"].items():
        for prop_id in c["holding"]:
            holders.setdefault(prop_id, []).append(entity_id)
    for prop_id, who in holders.items():
        if len(who) > 1:
            out.append(_violation(ERROR, "HOLDER_CONFLICT", None, f"{prop_id} is held by {', '.join(who)}"))
    for prop_id, p in state["props"].items():
        if p["holder"] and p["holder"] not in state["characters"]:
            out.append(_violation(ERROR, "UNKNOWN_ENTITY", None, f"{prop_id} is held by unknown {p['holder']!r}"))
        if p["zone"] and p["zone"] not in zones:
            out.append(_violation(ERROR, "UNKNOWN_ZONE", None, f"{prop_id} is in unknown zone {p['zone']!r}"))
    for opening_id in state["openings"]:
        if opening_id not in openings:
            out.append(_violation(ERROR, "UNKNOWN_OPENING", None, f"unknown opening {opening_id!r} at entry"))
    return out


def _drop_from_holders(state: dict[str, Any], prop_id: str) -> None:
    for c in state["characters"].values():
        if prop_id in c["holding"]:
            c["holding"].remove(prop_id)


def _with_detail(base: str, detail: Any) -> str:
    detail = str(detail or "").strip().rstrip(".")
    return f"{base}: {detail}" if base and detail else base or detail


def _apply_world(
    state: dict[str, Any], event: dict[str, Any], verb: str, zones: dict[str, Any], err: Any
) -> None:
    """W3: a lasting change. The place is changed by a null target or a zone id."""
    target, actor_id, detail = event.get("target"), event.get("actor"), event.get("detail")
    if not event.get("source_refs"):
        err("WORLD_CHANGE_WITHOUT_SOURCE", f"{verb} with no source paragraph")
    if verb == "heal":
        who = state["characters"].get(target) or state["characters"].get(actor_id)
        if who is None:
            err("UNKNOWN_ENTITY", f"heal: unknown character {target or actor_id!r}")
            return
        parts = [p.strip() for p in who["condition"].split(",") if p.strip()]
        healed = str(detail or "").strip().lower()
        who["condition"] = ", ".join(p for p in parts if "injur" not in p.lower() and (not healed or healed not in p.lower()))
    elif verb == "change_hair":
        who = state["characters"].get(actor_id)
        if who is None:
            err("UNKNOWN_ENTITY", f"change_hair: unknown character {actor_id!r}")
        elif detail:
            who["appearance"] = str(detail).strip().rstrip(".")
    elif verb in _OBJECT_OR_PLACE and target in state["props"]:
        prop = state["props"][target]
        prop["condition"] = _with_detail(_OBJECT_OR_PLACE[verb], detail)
        if verb == "destroy":
            _drop_from_holders(state, target)
            prop["holder"] = None
    elif target is None or target in zones:
        place = state.setdefault("place", {"condition": ""})
        base = _PLACE_ONLY.get(verb, _OBJECT_OR_PLACE.get(verb, ""))
        zone = (zones.get(target) or {}).get("description") if target else None
        place["condition"] = _with_detail(base, ", ".join(x for x in (zone, detail) if x)) if base else ""
    else:
        err("UNKNOWN_ENTITY", f"{verb}: unknown object or zone {target!r}")


def apply_event(
    state: dict[str, Any], event: dict[str, Any], shot_id: Any, graph: dict[str, Any]
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """``(new state, violations)`` after one event. The input state is not changed."""
    scene = _scene(graph)
    zones = _zones(scene)
    openings = _openings(scene)
    state = copy.deepcopy(state)
    out: list[dict[str, Any]] = []
    verb = event.get("verb")
    actor_id = event.get("actor")
    target = event.get("target")
    to = event.get("to")

    def err(code: str, message: str) -> None:
        out.append(_violation(ERROR, code, shot_id, message))

    if verb in WORLD_VERBS:
        _apply_world(state, event, verb, zones, err)
        return state, out
    if verb == "reblock":
        # D6: a declared repositioning at a cut. Its reason is required; it never changes the room.
        if event.get("reason") not in REBLOCK_REASONS:
            err("REBLOCK_WITHOUT_REASON", f"reblock with no valid reason ({event.get('reason')!r})")
        for item in event.get("characters") or []:
            who = state["characters"].get(item.get("entity_id"))
            if who is None:
                err("UNKNOWN_ENTITY", f"reblock: unknown {item.get('entity_id')!r}")
                continue
            if not who["present"]:
                err("ACTOR_ABSENT", f"reblock: {item.get('entity_id')} is not present")
                continue
            if "interaction" in who:
                who["interaction"] = None  # repositioned: what they were doing there ends (E1d)
            if item.get("zone") is not None:
                if item["zone"] not in zones:
                    err("UNKNOWN_ZONE", f"reblock: unknown zone {item['zone']!r}")
                else:
                    who["zone"] = item["zone"]
            for key in ("posture", "facing"):
                if item.get(key):
                    who[key] = item[key]
        return state, out
    if verb in ABILITY_VERBS or verb in IDENTITY_VERBS:
        if not event.get("source_refs"):
            err("WORLD_CHANGE_WITHOUT_SOURCE", f"{verb} with no source paragraph")
        if not str(event.get("detail") or "").strip():
            err("ABILITY_WITHOUT_ID" if verb in ABILITY_VERBS else "IDENTITY_WITHOUT_ID", f"{verb} names nothing")
        if actor_id not in state["characters"]:
            err("UNKNOWN_ENTITY", f"{verb}: unknown actor {actor_id!r}")
        return state, out
    actor = state["characters"].get(actor_id)
    if actor is None:
        err("UNKNOWN_ENTITY", f"{verb}: unknown actor {actor_id!r}")
        return state, out
    if verb not in _ARRIVE and not actor["present"]:
        err("ACTOR_ABSENT", f"{actor_id} cannot {verb}: not present")
        return state, out
    if "interaction" in actor and verb in _ENDS_INTERACTION:
        # D6 (constrained staging only; the key exists only then): standing up, moving or leaving ends "lying on
        # the bed". E1d found the entry's interaction carried to the next scene after she had stood up.
        actor["interaction"] = None

    if verb in _ARRIVE:
        if actor["present"]:
            err("ENTER_WHILE_PRESENT", f"{actor_id} {verb}s but is already present")
        actor["present"] = True
        if to is not None:
            if to not in zones:
                err("UNKNOWN_ZONE", f"{actor_id} {verb}s into unknown zone {to!r}")
            actor["zone"] = to
    elif verb in _LEAVE:
        actor["present"] = False
        actor["zone"] = None
    elif verb == "move":
        if to not in zones:
            err("UNKNOWN_ZONE", f"{actor_id} moves to unknown zone {to!r}")
        else:
            actor["zone"] = to
    elif verb == "cross":
        # D6: through an opening into a zone; a closed opening is the engine's CT04.
        if target not in openings:
            err("UNKNOWN_OPENING", f"{actor_id} crosses unknown {target!r}")
        if to is not None:
            if to not in zones:
                err("UNKNOWN_ZONE", f"{actor_id} crosses into unknown zone {to!r}")
            else:
                actor["zone"] = to
    elif verb == "turn":
        actor["facing"] = target or to or actor["facing"]
    elif verb == "fall" and not is_fall(event.get("detail")):
        # Intent rc3-keyframe-strays-from-the-plan: staging has no "bump into" verb, so a collision
        # came as `fall` ("Collides face-first into his chest") and Narin was drawn on the floor in
        # QA Q2's SH007 and SH009; the source keeps her standing. Only a fall the text says is one.
        pass
    elif verb in _POSTURE:
        actor["posture"] = _POSTURE[verb]
    elif verb == "pick_up":
        prop = state["props"].get(target)
        if prop is None:
            err("UNKNOWN_ENTITY", f"{actor_id} picks up unknown {target!r}")
        elif prop["holder"] and prop["holder"] != actor_id:
            err("HELD_BY_OTHER", f"{actor_id} picks up {target}, which {prop['holder']} holds")
        else:
            _drop_from_holders(state, target)
            prop["holder"], prop["zone"] = actor_id, None
            actor["holding"].append(target)
    elif verb in ("put_down", "hand_over"):
        prop = state["props"].get(target)
        if prop is None:
            err("UNKNOWN_ENTITY", f"{actor_id} {verb}s unknown {target!r}")
        elif target not in actor["holding"]:
            doing = "puts down" if verb == "put_down" else "hands over"
            err("NOT_HOLDING", f"{actor_id} {doing} {target} without holding it")
        elif verb == "put_down":
            actor["holding"].remove(target)
            prop["holder"], prop["zone"] = None, (to if to in zones else actor["zone"])
        else:
            receiver = state["characters"].get(to)
            if receiver is None:
                err("UNKNOWN_ENTITY", f"{actor_id} hands {target} to unknown {to!r}")
            elif not receiver["present"]:
                err("ACTOR_ABSENT", f"{actor_id} hands {target} to {to}, who is not present")
            else:
                actor["holding"].remove(target)
                receiver["holding"].append(target)
                prop["holder"] = to
    elif verb in ("open", "close"):
        if target not in openings:
            err("UNKNOWN_OPENING", f"{actor_id} {verb}s unknown {target!r}")
        else:
            current = state["openings"].get(target, "closed")
            if _door_v2(graph):
                # RC4 D5 (c), P1b: `to` honoured (V2-1); ALREADY_* only when nothing changes (V2-2).
                desired = ((to if to in ("open", "ajar") else "open") if verb == "open"
                           else (to if to in ("closed", "ajar") else "closed"))
                if current == desired:
                    err("ALREADY_OPEN" if verb == "open" else "ALREADY_CLOSED",
                        f"{actor_id} {verb}s {target}, which is already {desired}")
                state["openings"][target] = desired
            else:
                if verb == "open" and current == "open":
                    err("ALREADY_OPEN", f"{actor_id} opens {target}, which is already open")
                if verb == "close" and current == "closed":
                    err("ALREADY_CLOSED", f"{actor_id} closes {target}, which is already closed")
                state["openings"][target] = "open" if verb == "open" else "closed"
    elif verb == "change_outfit":
        if not event.get("source_refs"):
            err("OUTFIT_WITHOUT_SOURCE", f"{actor_id} changes outfit with no source paragraph")
        actor["outfit"] = event.get("outfit") or actor["outfit"]
        if event.get("source_refs"):
            # Intent rc3-staging-text-overrides-the-sheets: an outfit the source changed, not one staging chose.
            actor["outfitChanged"] = True
    elif verb == "injure":
        who = state["characters"].get(target) or actor
        who["condition"] = (who["condition"] + ", injured").strip(", ") if "injured" not in who["condition"] else who["condition"]
        detail = str(event.get("detail") or "").strip().rstrip(".")
        if detail and detail.lower() not in who["condition"].lower():
            # W3: how the character is hurt ("left eye burned"), when the staging says.
            who["condition"] = f"{who['condition']}, {detail}"
    elif verb in ("hug", "push"):
        known = target in state["characters"] or target in state["props"] or target in openings
        if not known:
            err("UNKNOWN_ENTITY", f"{actor_id} {verb}es unknown {target!r}")
    else:
        err("UNKNOWN_VERB", f"unknown verb {verb!r}")
    return state, out


def walk(graph: dict[str, Any] | None, shot_ids: list[str] | None = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """``(states, violations)``: ``states[i]`` is the start of shot i, ``states[-1]`` the scene's end."""
    if _stamped(graph):
        return _v2("walk", graph, shot_ids)
    scene = _scene(graph)
    shots = scene.get("shots") or []
    out = _entry_violations(graph or {})
    if shot_ids is not None and [s.get("shot_id") for s in shots] != list(shot_ids):
        out.append(
            _violation(ERROR, "SHOTS_MISMATCH", None, f"graph shots {[s.get('shot_id') for s in shots]} != direction shots {list(shot_ids)}")
        )
    state = initial_state(graph)
    states = [state]
    for shot in shots:
        shot_id = shot.get("shot_id")
        events = shot.get("events") or []
        arriving = {e.get("actor") for e in events if e.get("verb") in _ARRIVE}
        for item in shot.get("in_frame") or []:
            entity_id = item.get("entity_id")
            if entity_id in state["characters"]:
                if not state["characters"][entity_id]["present"] and entity_id not in arriving:
                    out.append(_violation(ERROR, "NOT_PRESENT", shot_id, f"{entity_id} is in frame but not present"))
            elif entity_id not in state["props"]:
                out.append(_violation(ERROR, "UNKNOWN_ENTITY", shot_id, f"unknown {entity_id!r} in frame"))
        for event in events:
            state, found = apply_event(state, event, shot_id, graph or {})
            out.extend(found)
        states.append(state)
    return states, out


def up_to_shot(graph: dict[str, Any], index: int) -> dict[str, Any]:
    """The graph with its scene cut after shot ``index``: ``walk`` of it gives that shot's start at ``[index]`` and its end at
    ``[index + 1]``. In the walk of a whole stamped scene ``[index + 1]`` is the next shot's first frame, after what changes
    at the cut into it (``rc3_state_v2.walk_v2``). A copy; the graph is not changed."""
    scene = _scene(graph)
    return {**graph, "scene": {**scene, "shots": (scene.get("shots") or [])[:index + 1]}}


def _sides(shot: dict[str, Any], characters: set[str]) -> dict[str, str]:
    return {
        i.get("entity_id"): i.get("screen")
        for i in shot.get("in_frame") or []
        if i.get("entity_id") in characters and i.get("screen") in ("left", "right")
    }


def check(
    graph: dict[str, Any] | None,
    shot_ids: list[str] | None,
    assets: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Every violation of a scene graph (spec S2): the walk's errors plus the warnings."""
    if _stamped(graph):
        return _v2("check", graph, shot_ids, assets)
    _, out = walk(graph, shot_ids)
    scene = _scene(graph)
    characters = set(initial_state(graph)["characters"])
    sheets = {a.get("entity_ref") for a in assets if a.get("kind") == "character"}
    shots = scene.get("shots") or []
    for shot in shots:
        for item in shot.get("in_frame") or []:
            entity_id = item.get("entity_id")
            if entity_id in characters and entity_id not in sheets:
                out.append(_violation(WARNING, "NO_SHEET", shot.get("shot_id"), f"{entity_id} is in frame with no sheet"))
    for before, after in zip(shots, shots[1:]):
        a, b = _sides(before, characters), _sides(after, characters)
        shared = [e for e in a if e in b]
        if len(shared) >= 2 and ((after.get("camera") or {}).get("move") not in _MOVING_CAMERA):
            x, y = shared[0], shared[1]
            if (a[x] == "left") != (b[x] == "left") and (a[y] == "left") != (b[y] == "left"):
                out.append(
                    _violation(WARNING, "SIDES_SWAPPED", after.get("shot_id"), f"{x} and {y} swap screen sides from {before.get('shot_id')}")
                )
    out.extend(check_performance(graph))
    out.extend(check_transitions(graph))
    return out


def errors(violations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [v for v in violations if v.get("level") == ERROR]


def end_state(graph: dict[str, Any] | None) -> dict[str, Any] | None:
    """The state the scene ends in, handed to the next scene's pass as ``previous_state``."""
    if _stamped(graph):
        return _v2("end_state", graph)
    if not graph:
        return None
    states, _ = walk(graph)
    return states[-1]


# --- STAGING block (spec S3) ----------------------------------------------------------------

_SCREEN = {"left": "at screen left", "center": "in the center", "right": "at screen right"}
_DEPTH = {"fore": "in the foreground", "mid": "in the middle ground", "back": "in the background"}


def _name(entity_id: Any, names: dict[str, str]) -> str:
    return names.get(entity_id) or str(entity_id)


# An identifier, not words: no spaces, an underscore, ASCII letters and digits only.
_ID_LIKE = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+")


def _event_sentence(event: dict[str, Any], names: dict[str, str], scene: dict[str, Any]) -> str:
    verb = event.get("verb")
    actor = _name(event.get("actor"), names)
    target_id = event.get("target")
    openings = _openings(scene)
    zones = _zones(scene)
    if target_id in openings:
        target = (openings[target_id].get("description") or target_id).rstrip(".")
    elif target_id in zones:
        target = (zones[target_id].get("description") or target_id).rstrip(".")
    else:
        target = _name(target_id, names) if target_id else ""
    to_id = event.get("to")
    # A move to a door or to nowhere was printed as "moves to o_front_door" or "moves to ." (QA Q2):
    # an id can be drawn as text, so a door is named by its description and a missing place is left out.
    to = ((zones.get(to_id) or openings.get(to_id) or {}).get("description") or _name(to_id, names)) if to_id else ""
    to = to.rstrip(".") if to else ""
    sentences = {
        "enter": f"{actor} comes in" + (f" to {to}" if to else ""),
        "appear": f"{actor} appears" + (f" in {to}" if to else ""),
        "exit": f"{actor} leaves",
        "disappear": f"{actor} disappears",
        "move": f"{actor} moves" + (f" to {to}" if to else ""),
        "turn": f"{actor} turns toward {target or to}",
        "sit": f"{actor} sits down",
        "stand": f"{actor} stands up",
        "lie": f"{actor} lies down",
        # A `fall` whose detail is not a fall is the collision it describes (see ``is_fall``).
        "fall": f"{actor} falls" if is_fall(event.get("detail")) else (
            f"{actor} bumps into {target or 'something'}, staying on their feet"
        ),
        "pick_up": f"{actor} picks up {target}",
        "put_down": f"{actor} puts down {target}",
        "hand_over": f"{actor} hands {target} to {to}",
        "open": f"{actor} opens {target}",
        "close": f"{actor} closes {target}",
        "change_outfit": f"{actor} is now wearing {event.get('outfit') or 'other clothes'}",
        "hug": f"{actor} hugs {target}",
        "push": f"{actor} pushes {target}",
        "injure": f"{target or actor} is hurt",
        "heal": f"{target or actor} heals",
        "change_hair": f"{actor}'s hair is now {event.get('detail') or 'different'}",
        "damage": f"{target or 'the place'} is damaged",
        "destroy": f"{target or 'the place'} is destroyed",
        "repair": f"{target or 'the place'} is repaired",
        "burn": f"{target or 'the place'} catches fire",
        "extinguish": f"the fire at {target or 'the place'} goes out",
        "flood": f"{target or 'the place'} floods",
        "use_ability": f"{actor} uses {event.get('detail') or 'an ability'}",
        "lose_ability": f"{actor} loses {event.get('detail') or 'an ability'}",
        "gain_ability": f"{actor} gains {event.get('detail') or 'an ability'}",
        "switch_identity": f"{actor} becomes {event.get('detail') or 'someone else'}",
        "transform": f"{actor} transforms into {event.get('detail') or 'another form'}",
        "cross": f"{actor} goes through {target or 'the doorway'}" + (f" to {to}" if to else ""),
        "reblock": ", ".join(
            f"{_name(i.get('entity_id'), names)} is now "
            + ((zones.get(i.get("zone")) or {}).get("description") or "elsewhere in the room").rstrip(".")
            for i in event.get("characters") or []
        ) or "the characters are repositioned",
    }
    return sentences.get(verb, f"{actor} {verb} {target}".strip()) + "."


def _held_text(prop: dict[str, Any], prop_id: str, with_condition: bool, sheet_look: bool = False) -> str:
    text = (prop.get("description") or prop_id).rstrip(".")
    condition = (prop.get("condition") or "").strip().rstrip(".")
    if sheet_look and is_neutral_condition(condition):
        condition = ""
    return f"{text} ({condition})" if with_condition and condition else text


# Intent rc3-staging-text-overrides-the-sheets: words that say "nothing to show". Printed into an image
# prompt or asked of the vision model they are noise ("Narin ..., normal, holding the phone (normal)").
NEUTRAL_CONDITIONS = frozenset({
    "normal", "none", "n/a", "ok", "fine", "healthy", "unharmed", "intact", "as usual", "no condition",
    "정상", "없음", "보통", "멀쩡함", "건강함",
})


def is_neutral_condition(text: Any) -> bool:
    return str(text or "").strip().rstrip(".").strip().lower() in NEUTRAL_CONDITIONS


_CLOSE_UP = {"ECU", "CU"}


def first_frame_cast(state: dict[str, Any], shot: dict[str, Any]) -> list[dict[str, Any]]:
    """The shot's ``in_frame`` entries as its first frame (a keyframe) shows them.

    Only characters present at the start (intent rc3-keyframe-draws-every-step), and not those a door the shot opens
    still hides then (``unseenBehind``, set by the v2 walk). In a close-up
    (camera ``ECU`` or ``CU``) facing one of them, only that one (intent
    rc3-keyframe-strays-from-the-plan): QA Q2's SH011, an extreme close-up of the visitor's eye
    through the door crack, listed Narin in the foreground as well, and was drawn as a medium shot
    of both with the door wide open. Not where the approved Direction's own words call it a two-shot
    (``camera.both``, put on by ``with_stands``): a close two-shot was drawn of one of them.
    """
    in_frame = [i for i in shot.get("in_frame") or []
                if i.get("entity_id") in state["characters"] and state["characters"][i.get("entity_id")]["present"]
                and not state["characters"][i.get("entity_id")].get("unseenBehind")]
    camera = shot.get("camera") or {}
    toward = camera.get("toward")
    if camera.get("size") in _CLOSE_UP and not camera.get("both") and any(i.get("entity_id") == toward for i in in_frame):
        in_frame = [i for i in in_frame if i.get("entity_id") == toward]
    return in_frame


def _on_screen(
    state: dict[str, Any], shot: dict[str, Any], zones: dict[str, Any], first_frame: bool
) -> tuple[list[dict[str, Any]], list[str], str | None]:
    """``(characters in frame, their zones, the zone the shot shows)``: the first in-frame
    character's zone, else the scene's first zone. ``first_frame``: as ``first_frame_cast``."""
    if first_frame:
        in_frame = first_frame_cast(state, shot)
    else:
        in_frame = [i for i in shot.get("in_frame") or [] if i.get("entity_id") in state["characters"]]
    shown = [state["characters"][i.get("entity_id")]["zone"] for i in in_frame
             if state["characters"][i.get("entity_id")]["zone"]]
    if shown:
        return in_frame, shown, shown[0]
    if first_frame and any((state["characters"].get(i.get("entity_id")) or {}).get("unseenBehind")
                           for i in shot.get("in_frame") or []):
        # Everyone in the frame is still hidden by the door the shot opens: the place is the camera's side of it.
        # The stand is a zone, or a person whose place the camera takes (their zone).
        stand = (shot.get("camera") or {}).get("stand")
        side = stand if stand in zones else (state["characters"].get(stand) or {}).get("zone")
        if side in zones:
            return in_frame, shown, side
    return in_frame, shown, next(iter(zones), None)


def places_for_shot(direction_doc: dict[str, Any] | None, shot_id: str, first_frame: bool = False) -> list[str]:
    """The descriptions of every zone a shot shows: each in-frame character's zone, in frame order,
    or the scene's first zone when nobody is in frame. Two places mean the shot looks across an
    opening (Narin inside the flat, the visitor in the hallway outside its open door)."""
    graph = _current_graph_with(direction_doc, shot_id)
    if _stamped(graph):
        return _v2("places_for_shot", direction_doc, shot_id, first_frame=first_frame)
    scene = _scene(graph)
    shots = scene.get("shots") or []
    index = next((i for i, s in enumerate(shots) if s.get("shot_id") == shot_id), None)
    if graph is None or index is None:
        return []
    states, _ = walk(graph)
    zones = _zones(scene)
    _, shown, zone_id = _on_screen(states[index], shots[index], zones, first_frame)
    ids = list(dict.fromkeys(shown)) or ([zone_id] if zone_id else [])
    return [zones[z]["description"] for z in ids if (zones.get(z) or {}).get("description")]


def _lower_article(text: str) -> str:
    """"The hallway…" as it reads mid-sentence: "the hallway…" (only a leading article is lowered)."""
    head, _, rest = text.partition(" ")
    return f"{head.lower()} {rest}" if head in ("The", "A", "An") and rest else text


def _split_place(state: dict[str, Any], in_frame: list[dict[str, Any]], zones: dict[str, Any],
                 openings: dict[str, Any], names: dict[str, str]) -> str | None:
    """Intent rc3-one-background-for-every-zone: the place of a shot whose characters stand in
    different zones, with who is where and the opening between them, or None for one zone. QA Q2's
    SH009 printed only the visitor's zone ("the hallway"), and Narin, inside her flat, was drawn
    sitting in the hallway."""
    groups: dict[str, list[str]] = {}
    for item in in_frame:
        zone = state["characters"][item.get("entity_id")]["zone"]
        if zone and (zones.get(zone) or {}).get("description"):
            groups.setdefault(zone, []).append(_name(item.get("entity_id"), names))
    if len(groups) < 2:
        return None
    parts = [f"{' and '.join(who)} in {_lower_article(zones[z]['description'].rstrip('.'))}" for z, who in groups.items()]
    between = next((o for o in openings.values() if set(o.get("between") or []) == set(groups)), None)
    door = (between or {}).get("description")
    head = f"Either side of {_lower_article(door.rstrip('.'))}: " if door else ""
    return head + "; ".join(parts)


def compile_staging(
    graph: dict[str, Any] | None, shot_id: str, names: dict[str, str], continuity: bool = False,
    sheet_look: bool = False, first_frame: bool = False, split_place: bool = False, handoff: bool = False,
    partners: bool = False,
) -> str | None:
    """The STAGING block for one shot, or None when the graph has no such shot.

    Characters are named by the graph's English name, then ``names``, then their id; props by
    their description. Ids are a last resort: an id in an image prompt can be drawn as text.

    ``continuity`` (W0): a held prop is printed with its condition, and props held by nobody in a
    zone on screen are listed, so a broken sword is drawn broken and a dropped one stays dropped.

    ``sheet_look`` (``RC3_SHEET_LOOK_ENABLED``, intent rc3-staging-text-overrides-the-sheets): the
    sheet sets how a character looks. Staging writes an outfit for everyone at the scene's start
    with no source, and the image model followed those words over the sheet (QA Q2: a silver-haired
    character in a hanbok-style coat drawn with black hair in a turtleneck). So only an outfit a
    sourced ``change_outfit`` gave is printed, and a neutral condition ("normal") is left out.

    ``first_frame`` (``RC3_KEYFRAME_FIXES_ENABLED``, intent rc3-keyframe-draws-every-step): the block
    is for a keyframe, the shot's first frame. A character who arrives during the shot is not in it
    yet, and the shot's events are left out: they happen after the frame (QA Q2, SH006: the visitor
    who arrives when Narin opens the door was drawn behind the closed door, through a window).

    ``split_place`` (``RC3_ZONE_VIEWS_ENABLED``, intent rc3-one-background-for-every-zone): when the
    characters in frame stand in different zones, the place says who is where and names the
    opening between them, instead of only the first character's zone.

    ``handoff`` (``RC3_HANDOFF_CARRY_ENABLED``, CD-105): for a stamped graph, each person's side of the door, what lies
    through an open door and the size of "ajar" (``rc3_state_v2.compile_staging_v2``); passed only when on, so the
    reader is called exactly as before with it off. An unstamped (v1) graph is compiled as before.

    ``partners`` (``RC3_HANDOFF_CARRY_ENABLED``, CD-106 F-4b): for a stamped graph's keyframe, a close-up's
    over-the-shoulder partner stays at the frame edge (``rc3_state_v2.compile_staging_v2``); passed only when on.
    """
    if _stamped(graph):
        return _v2("compile_staging", graph, shot_id, names, continuity=continuity, sheet_look=sheet_look,
                   first_frame=first_frame, split_place=split_place, **({"handoff": True} if handoff else {}),
                   **({"partners": True} if partners else {}))
    scene = _scene(graph)
    shots = scene.get("shots") or []
    index = next((i for i, s in enumerate(shots) if s.get("shot_id") == shot_id), None)
    if index is None:
        return None
    states, _ = walk(graph)
    state = states[index]
    names = {
        **{p: v["description"] for p, v in state["props"].items() if v.get("description")},
        **names,
        **{c: v["name"] for c, v in state["characters"].items() if v.get("name")},
    }
    shot = shots[index]
    zones = _zones(scene)
    openings = _openings(scene)
    look = scene.get("look") or {}
    in_frame, shown_zones, zone_id = _on_screen(state, shot, zones, first_frame)
    frame_ids = {i.get("entity_id") for i in in_frame}
    arriving = {e.get("actor") for e in shot.get("events") or [] if e.get("verb") in _ARRIVE}

    lines = ["STAGING (keep exactly):"]
    place = (zones.get(zone_id) or {}).get("description") if zone_id else None
    if split_place:
        place = _split_place(state, in_frame, zones, openings, names) or place
    light = ", ".join(x for x in (look.get("time_of_day"), look.get("light")) if x)
    if place or light:
        lines.append("Place: " + "; ".join(x.rstrip(".") for x in (place, light) if x) + ".")
    place_condition = (state.get("place") or {}).get("condition")
    if place_condition:
        lines.append(f"The place is {place_condition.rstrip('.')}.")
    for opening_id, value in state["openings"].items():
        description = ((openings.get(opening_id) or {}).get("description") or opening_id).rstrip(".")
        lines.append(f"{description[0].upper() + description[1:]} is {value} at the start.")
    for item in in_frame:
        entity_id = item.get("entity_id")
        c = state["characters"][entity_id]
        where = ", ".join(x for x in (_SCREEN.get(item.get("screen")), _DEPTH.get(item.get("depth"))) if x)
        parts = [f"{_name(entity_id, names)} {where}".strip()]
        if c["posture"]:
            parts.append(c["posture"])
        if c["facing"]:
            facing = (openings.get(c["facing"]) or zones.get(c["facing"]) or {}).get("description")
            parts.append(f"facing {(facing or _name(c['facing'], names)).rstrip('.')}")
        if c["outfit"] and (not sheet_look or c.get("outfitChanged")):
            parts.append(f"wearing {c['outfit'].rstrip('.')}")
        if c["condition"] and not (sheet_look and is_neutral_condition(c["condition"])):
            parts.append(c["condition"].rstrip("."))
        if c.get("appearance"):
            parts.append(f"hair: {c['appearance']}")
        held = [_held_text(state["props"][p], p, continuity, sheet_look) for p in c["holding"] if p in state["props"]]
        if held:
            parts.append("holding " + " and ".join(held))
        if entity_id in arriving and not c["present"]:
            parts.append("arriving during the shot")
        lines.append("In frame: " + ", ".join(parts) + ".")
    for entity_id, c in state["characters"].items():
        if c["present"] and entity_id not in frame_ids:
            zone = (zones.get(c["zone"]) or {}).get("description") if c["zone"] else None
            where = f" ({zone.rstrip('.')})" if zone else ""
            lines.append(f"Not in frame: {_name(entity_id, names)}{where}.")
    if continuity:
        view = set(shown_zones) or ({zone_id} if zone_id else set())
        lying = []
        for prop_id, p in state["props"].items():
            if p["holder"] or not p["zone"] or p["zone"] not in view:
                continue
            text = (p["description"] or prop_id).rstrip(".")
            if p["condition"].strip() and not (sheet_look and is_neutral_condition(p["condition"])):
                text += f", {p['condition'].strip().rstrip('.')}"
            zone = ((zones.get(p["zone"]) or {}).get("description") or "").rstrip(".")
            lying.append(f"{text} ({zone})" if zone else text)
        if lying:
            lines.append("Also in the place: " + "; ".join(lying) + ".")
    events = [] if first_frame else shot.get("events") or []
    if events:
        lines.append("In this shot: " + " ".join(_event_sentence(e, names, scene) for e in events))
    if in_frame:
        lines.append("Nobody else is in the frame.")
    return "\n".join(lines)


def graph_is_current(direction_doc: dict[str, Any] | None) -> bool:
    """The stored graphs were made for the direction as it is now."""
    doc = direction_doc or {}
    return bool(doc.get("sceneGraphs")) and doc.get("sceneGraphDigest") == doc.get("directionDigest")


def scene_states(direction_doc: dict[str, Any] | None) -> dict[str, list[dict[str, Any]]]:
    """PV12-F1: each scene's walked staging states (``walk``: each shot's start, then the scene's end), by the scene
    graph's key, for the current graphs only (``graph_is_current``). A graph with an error, or one that cannot be walked
    (a stamped graph without its v2 reader included), is left out, never raised: its scene is read as without staging."""
    if not graph_is_current(direction_doc):
        return {}
    out: dict[str, list[dict[str, Any]]] = {}
    for scene_id, entry in ((direction_doc or {}).get("sceneGraphs") or {}).items():
        graph = (entry or {}).get("graph")
        if not graph or (entry or {}).get("error"):
            continue
        try:
            out[scene_id] = walk(graph)[0]
        except Exception:  # noqa: BLE001 - a scene that cannot be walked has no staging to follow
            continue
    return out


# R0.2 of the room audit (owner 2026-11-19): why a shot's STAGING would not be sent. Every staging reader returns None for
# a stale or missing graph, and the frame stored ``stagingBlock: None`` with no reason.
STAGING_OFF, STAGING_CURRENT, STAGING_SENT, STAGING_DROPPED = "off", "current", "sent", "dropped"
STALE_GRAPH, NO_GRAPH, SCENE_FAILED, NO_SHOT, EMPTY = "stale_graph", "no_graph", "scene_failed", "no_shot", "empty"


def staging_status(direction_doc: dict[str, Any] | None, shot_id: str, enabled: bool = True) -> dict[str, Any]:
    """R0.2: ``{status, reason, expectedDigest, actualDigest, sceneId}`` for ``shot_id``'s staging. ``status`` is
    ``off`` (the scene graph is not in use), ``current`` (its scene's graph is current and staged), or ``dropped`` with
    ``reason``: ``no_shot`` (not in the direction), ``no_graph`` (never staged), ``stale_graph`` (the direction changed
    after staging: ``expectedDigest`` is the direction's, ``actualDigest`` the one it was staged for) or
    ``scene_failed`` (its scene has no graph). A caller that then gets no block from a current graph records ``empty``."""
    doc = direction_doc or {}
    out: dict[str, Any] = {"status": STAGING_OFF, "reason": None, "expectedDigest": doc.get("directionDigest"),
                           "actualDigest": doc.get("sceneGraphDigest"), "sceneId": None}
    if not enabled:
        return out
    shots = (doc.get("direction") or {}).get("shots") or []
    out["sceneId"] = next((s.get("scene_id") for s in shots if isinstance(s, dict) and s.get("shot_id") == shot_id), None)
    graphs = doc.get("sceneGraphs") or {}
    if out["sceneId"] is None:
        reason = NO_SHOT
    elif not graphs:
        reason = NO_GRAPH
    elif not graph_is_current(doc):
        reason = STALE_GRAPH
    elif not (graphs.get(out["sceneId"]) or {}).get("graph") or (graphs.get(out["sceneId"]) or {}).get("error"):
        reason = SCENE_FAILED
    else:
        return {**out, "status": STAGING_CURRENT}
    return {**out, "status": STAGING_DROPPED, "reason": reason}


def staging_record(status: dict[str, Any], block: str | None) -> dict[str, Any]:
    """R0.2: what a draw stores: ``sent`` when a block went out, else ``dropped`` with the reason (``empty`` for a
    current graph that gave this shot no block); ``off`` stays ``off``."""
    if status.get("status") == STAGING_OFF:
        return status
    if block:
        return {**status, "status": STAGING_SENT, "reason": None}
    return {**status, "status": STAGING_DROPPED, "reason": status.get("reason") or EMPTY}


def staging_for_shot(
    direction_doc: dict[str, Any] | None, shot_id: str, names: dict[str, str], continuity: bool = False,
    sheet_look: bool = False, first_frame: bool = False, split_place: bool = False, handoff: bool = False,
    partners: bool = False,
) -> str | None:
    """The STAGING block for a shot from a current direction doc, or None (missing, stale, failed). ``handoff``:
    ``compile_staging``'s (CD-105); ``partners``: ``compile_staging``'s (CD-106)."""
    if not graph_is_current(direction_doc):
        return None
    for entry in (direction_doc or {}).get("sceneGraphs", {}).values():
        graph = (entry or {}).get("graph")
        if not graph or (entry or {}).get("error"):
            continue
        # The camera's side is the owner's where they chose one, as for every other reader of this graph: STAGING said the
        # camera stood in the corridor while WORLD and the guide stood it inside the flat (Guardians ep.1 S03_SH11).
        block = compile_staging(
            _as_decided(graph, direction_doc), shot_id, names, continuity=continuity, sheet_look=sheet_look, first_frame=first_frame,
            split_place=split_place, **({"handoff": True} if handoff else {}), **({"partners": True} if partners else {}),
        )
        if block:
            return block
    return None


# --- Batch 4: performances (intent rc3-performances-are-generic) ----------------------------


def _has_performances(graph: dict[str, Any] | None) -> bool:
    return any("performances" in s for s in _scene(graph).get("shots") or [])


def check_performance(graph: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Batch 4 rules: everyone in frame performs, witnesses react, emotions do not jump.

    - ``NO_PERFORMANCE`` (warning): a character in frame with no performance in that shot;
    - ``MISSING_REACTION`` (error): a high-salience event seen by a present character in the
      actor's zone gets no performance from them with ``reacts_to`` that event, in that shot or
      the next;
    - ``EMOTION_JUMP`` (warning): a start nuance that differs from the character's previous end
      nuance, with no ``reacts_to`` and no mid- or high-salience event in this shot or the one
      before.
    """
    if not _has_performances(graph):
        return []
    shots = _scene(graph).get("shots") or []
    states, _ = walk(graph)
    out: list[dict[str, Any]] = []
    last_end: dict[str, str] = {}

    def perfs_of(index: int) -> dict[str, dict[str, Any]]:
        if index >= len(shots):
            return {}
        return {p.get("entity_id"): p for p in shots[index].get("performances") or []}

    def salient(index: int) -> bool:
        if index < 0:
            return False
        return any(e.get("salience") in ("mid", "high") for e in shots[index].get("events") or [])

    for i, shot in enumerate(shots):
        shot_id = shot.get("shot_id")
        perfs = perfs_of(i)
        state = states[i]
        for item in shot.get("in_frame") or []:
            entity_id = item.get("entity_id")
            if entity_id in state["characters"] and entity_id not in perfs:
                out.append(_violation(WARNING, "NO_PERFORMANCE", shot_id, f"{entity_id} is in frame with no performance"))
        following = perfs_of(i + 1)
        for k, event in enumerate(shot.get("events") or []):
            if event.get("salience") != "high":
                continue
            actor = event.get("actor")
            zone = (state["characters"].get(actor) or {}).get("zone")
            key = f"{shot_id}#{k}"
            for entity_id, c in state["characters"].items():
                if entity_id == actor or not c["present"] or c["zone"] != zone:
                    continue
                reacted = any(
                    (p or {}).get("reacts_to") == key for p in (perfs.get(entity_id), following.get(entity_id))
                )
                if not reacted:
                    out.append(
                        _violation(ERROR, "MISSING_REACTION", shot_id, f"{entity_id} sees {actor} {event.get('verb')} ({key}) and does not react")
                    )
        for entity_id, p in perfs.items():
            start = p.get("start_nuance") or p.get("nuance")
            end = p.get("end_nuance") or p.get("nuance")
            previous = last_end.get(entity_id)
            if previous and start and start != previous and not p.get("reacts_to") and not (salient(i) or salient(i - 1)):
                out.append(
                    _violation(WARNING, "EMOTION_JUMP", shot_id, f"{entity_id} goes from {previous} to {start} with nothing in between")
                )
            if end:
                last_end[entity_id] = end
            path = p.get("nuance_path") or []
            if path:
                # W5: a path runs forward in time, from the start nuance to the end nuance.
                from app.prompts.rc3_performance_lexicon import NUANCES

                unknown = [s.get("nuance") for s in path if s.get("nuance") not in NUANCES]
                times = [s.get("at") for s in path]
                ordered = all(isinstance(t, (int, float)) and 0 <= t <= 1 for t in times) and times == sorted(times)
                if unknown:
                    # The schema no longer enforces the lexicon here (QA Q1); these steps are dropped.
                    out.append(
                        _violation(WARNING, "NUANCE_PATH", shot_id,
                                   f"{entity_id}'s nuance path names nuances outside the list: {', '.join(map(str, unknown))}")
                    )
                elif not ordered or path[0].get("nuance") != start or path[-1].get("nuance") != end:
                    out.append(
                        _violation(WARNING, "NUANCE_PATH", shot_id,
                                   f"{entity_id}'s nuance path does not run in order from {start} to {end}")
                    )
    return out


def _path_text(path: list[dict[str, Any]], intensity: Any, describe: Any) -> str:
    """W5: "{step 1}, then {step 2} ({cue}), then {step 3}"."""
    parts = []
    for i, step in enumerate(path):
        cue = str(step.get("cue") or "").strip().rstrip(".")
        text = describe(step.get("nuance"), intensity) + (f" ({cue})" if cue and i else "")
        parts.append(text if i == 0 else f"then {text}")
    return ", ".join(parts)


# C-01 (S3-208 part, PC-12): what a face-hidden character's PERFORMANCE line says in place of the lexicon's face and
# body cues, so no request asks for an expression on a face the source never shows.
HIDDEN_FACE_CUE = "face not shown; the feeling reads only in posture and gesture"


def hidden_face_sentence(p: dict[str, Any], names: dict[str, str]) -> str:
    """C-01: one PERFORMANCE line for a character whose face the source hides: no nuance cue and no "Not …" contrast;
    the gaze (v1's ``_ID_LIKE`` rule) and the intent are kept as in the normal line."""
    parts = [f"{_name(p.get('entity_id'), names)}: {HIDDEN_FACE_CUE}"]
    gaze = p.get("gaze")
    if gaze and (gaze in names or not _ID_LIKE.fullmatch(str(gaze))):
        parts.append(f"looking at {_name(gaze, names).rstrip('.')}")
    sentence = "; ".join(parts) + "."
    if p.get("intent"):
        sentence += f" Intent: {p['intent'].rstrip('.')}."
    return sentence


def compile_performance(
    graph: dict[str, Any] | None, shot_id: str, names: dict[str, str], first_frame: bool = False,
    face_hidden: set[str] | None = None,
) -> str | None:
    """The PERFORMANCE block for one shot from the lexicon, or None without performances.

    ``face_hidden`` (C-01, ``RC4_HIDDEN_FACE_RULES_ENABLED``): characters whose face the source never shows get
    ``hidden_face_sentence`` instead of expression cues. None or empty leaves the block byte-identical.

    ``first_frame`` (``RC3_KEYFRAME_FIXES_ENABLED``, intent rc3-keyframe-draws-every-step): the block
    is for a keyframe, the shot's first frame, so each character gets only the starting expression.
    A path ("…, then …, then …") in a still image was drawn as one copy of the character per step
    (QA Q2, SH001: the boy three times). The path and the shift stay in the clip's block.
    """
    from app.prompts.rc3_performance_lexicon import contrast, describe, known_path

    if _stamped(graph):
        return _v2("compile_performance", graph, shot_id, names, first_frame=first_frame,
                   **({"face_hidden": face_hidden} if face_hidden else {}))
    scene = _scene(graph)
    shot = next((s for s in scene.get("shots") or [] if s.get("shot_id") == shot_id), None)
    if not shot or not shot.get("performances"):
        return None
    state = initial_state(graph)
    names = {
        **{p: v["description"] for p, v in state["props"].items() if v.get("description")},
        **{z.get("zone_id"): z.get("description") for z in (scene.get("geography") or {}).get("zones") or []},
        # A gaze at a door was printed as its id ("looking at o_door", QA Q2): doors are named too.
        **{o.get("opening_id"): o.get("description") for o in (scene.get("geography") or {}).get("openings") or []
           if o.get("description")},
        **names,
        **{c: v["name"] for c, v in state["characters"].items() if v.get("name")},
    }
    order = [i.get("entity_id") for i in shot.get("in_frame") or []]
    performances = shot["performances"]
    if first_frame:
        # Someone who arrives during the shot is not in its first frame, so has no expression yet;
        # nor has someone a close-up leaves out (``first_frame_cast``).
        states, _ = walk(graph)
        start_state = states[(scene.get("shots") or []).index(shot)]
        at_start = start_state["characters"]
        shown = {i.get("entity_id") for i in first_frame_cast(start_state, shot)}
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
            lines.append(hidden_face_sentence(p, names))
            continue
        start = p.get("start_nuance") or p.get("nuance")
        end = p.get("end_nuance") or p.get("nuance")
        path = known_path(p.get("nuance_path"))
        if first_frame:
            # The same starting expression the keyframe vision check asks about.
            start = start or (path[0].get("nuance") if path else None)
            end = start
            cues = describe(start, p.get("intensity"))
        elif len(path) >= 2:
            # W5: an expression that changes more than once inside the shot.
            cues = _path_text(path, p.get("intensity"), describe)
        else:
            cues = describe(start, p.get("intensity"))
            if end and end != start:
                cues += f", shifting to {describe(end, p.get('intensity'))}"
        parts = [f"{_name(entity_id, names)}: {cues}"]
        gaze = p.get("gaze")
        # An id nothing names ("o_door") would be drawn as text; such a gaze is left out.
        if gaze and (gaze in names or not _ID_LIKE.fullmatch(str(gaze))):
            parts.append(f"looking at {_name(gaze, names).rstrip('.')}")
        sentence = "; ".join(parts) + "."
        if p.get("intent"):
            sentence += f" Intent: {p['intent'].rstrip('.')}."
        not_cues = contrast(end or start)
        if not_cues:
            sentence += f" Not {not_cues}."
        lines.append(sentence)
    return "\n".join(lines)


def performance_for_shot(
    direction_doc: dict[str, Any] | None, shot_id: str, names: dict[str, str], first_frame: bool = False,
    face_hidden: set[str] | None = None,
) -> str | None:
    """The PERFORMANCE block from a current direction doc, or None (missing, stale, failed). ``face_hidden``: C-01."""
    if not graph_is_current(direction_doc):
        return None
    for entry in (direction_doc or {}).get("sceneGraphs", {}).values():
        graph = (entry or {}).get("graph")
        if not graph or (entry or {}).get("error"):
            continue
        block = (compile_performance(graph, shot_id, names, first_frame=first_frame, face_hidden=face_hidden)
                 if face_hidden else compile_performance(graph, shot_id, names, first_frame=first_frame))
        if block:
            return block
    return None


# --- Batch 5: transitions (intent rc3-cuts-have-no-transition-kind) --------------------------

_OPENINGS = {"establishing", "scene_change", "time_skip", "dream_exit"}
_SKIPS = {"time_skip", "scene_change", "dream_exit"}
MAX_CHAIN = 3


def _kind(shot: dict[str, Any]) -> str | None:
    return (shot.get("transition_in") or {}).get("kind")


def check_transitions(graph: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Batch 5 rules (warnings): a scene opens with an opening kind, a continuous shot keeps the
    camera setup, and an outfit changes only across a time skip or scene change."""
    shots = _scene(graph).get("shots") or []
    if not any("transition_in" in s for s in shots):
        return []
    out: list[dict[str, Any]] = []
    for i, shot in enumerate(shots):
        shot_id = shot.get("shot_id")
        kind = _kind(shot)
        if i == 0 and kind in ("continuous", "match_on_action"):
            out.append(_violation(WARNING, "SCENE_OPENS_CONTINUOUS", shot_id, f"the scene's first shot is {kind}"))
        if i > 0 and kind == "continuous":
            before = shots[i - 1].get("camera") or {}
            now = shot.get("camera") or {}
            if before.get("size") != now.get("size") or before.get("toward") != now.get("toward"):
                out.append(
                    _violation(WARNING, "CONTINUOUS_SETUP_CHANGED", shot_id, "a continuous shot changes the camera size or direction")
                )
        if any(e.get("verb") == "change_outfit" for e in shot.get("events") or []) and kind not in _SKIPS:
            out.append(
                _violation(WARNING, "OUTFIT_CHANGE_WITHOUT_SKIP", shot_id, f"an outfit changes in a {kind or 'plain'} shot")
            )
    return out


def transition_into(direction_doc: dict[str, Any] | None, shot_id: str) -> dict[str, Any] | None:
    """``{kind, previous, depth}`` for a shot from a current direction doc, or None.

    ``previous`` is the shot before it in the same scene (None for a scene's first shot);
    ``depth`` counts the continuous shots in a row ending at this one (1 for the first).
    """
    if not graph_is_current(direction_doc):
        return None
    for entry in (direction_doc or {}).get("sceneGraphs", {}).values():
        graph = (entry or {}).get("graph")
        if not graph or (entry or {}).get("error"):
            continue
        shots = _scene(graph).get("shots") or []
        index = next((i for i, s in enumerate(shots) if s.get("shot_id") == shot_id), None)
        if index is None:
            continue
        kind = _kind(shots[index])
        depth = 0
        j = index
        while j >= 0 and _kind(shots[j]) == "continuous":
            depth += 1
            j -= 1
        return {
            "kind": kind,
            "previous": shots[index - 1].get("shot_id") if index > 0 else None,
            "depth": depth,
        }
    return None


def dip_boundaries(direction_doc: dict[str, Any] | None, scene_changes: bool = False) -> set[str]:
    """Shot ids entered through a time skip or dream exit: the cut dips through black there.

    ``scene_changes`` (audit P2.4, DUR-10): a scene change dips too, as the staging plan labels it.
    """
    if not graph_is_current(direction_doc):
        return set()
    found: set[str] = set()
    for entry in (direction_doc or {}).get("sceneGraphs", {}).values():
        graph = (entry or {}).get("graph")
        if not graph or (entry or {}).get("error"):
            continue
        for shot in _scene(graph).get("shots") or []:
            if _kind(shot) in ("time_skip", "dream_exit") or (scene_changes and _kind(shot) == "scene_change"):
                found.add(shot.get("shot_id"))
    return found


# --- Batch 7 (intent rc3-episodes-are-silent-between-lines): lookups for the dialogue ---------


def _current_graph_with(direction_doc: dict[str, Any] | None, shot_id: str) -> dict[str, Any] | None:
    if not graph_is_current(direction_doc):
        return None
    for entry in (direction_doc or {}).get("sceneGraphs", {}).values():
        graph = (entry or {}).get("graph")
        if not graph or (entry or {}).get("error"):
            continue
        if any(s.get("shot_id") == shot_id for s in _scene(graph).get("shots") or []):
            return _as_decided(graph, direction_doc)
    return None


def _as_decided(graph: dict[str, Any], direction_doc: dict[str, Any] | None) -> dict[str, Any]:
    """The graph with what the owner decided over staging's own words: the camera's stand and the places' names."""
    decided = with_stands(graph, viewpoint_stands(direction_doc), (direction_doc or {}).get("directionTwoShots"))
    return with_place_names(decided, (direction_doc or {}).get(PLACE_NAMES))


PLACE_NAMES = "placeZoneNames"


def with_place_names(graph: dict[str, Any], names: Any) -> dict[str, Any]:
    """``graph`` with each zone named as the approved place record names it (``names``: ``{scene_id: {zone_id: name}}``,
    put on the loaded document by the step that builds a request, ``rc4_place_names``; never stored). Staging writes its
    own description of a zone, and one named a shoe cabinet no approved record has (Guardians ep.1 scene 3), which
    STAGING then told the image model to keep exactly. A copy along the changed path; no name: the graph itself.

    A name that would move the zone to the other side of its door (staging says it lies outside the place, the name
    does not, or the reverse) is not used: STAGING's "on the outside of the door" reads those words."""
    scene = _scene(graph)
    mine = names.get(scene.get("scene_id")) if isinstance(names, dict) else None
    zones = _zones(scene)
    if not mine:
        return graph
    from app.core import rc3_handoff_carry as carry

    new = {z: str(n).strip() for z, n in mine.items() if z in zones and str(n or "").strip() and carry.places_outside(n)
           == carry.places_outside(zones[z].get("description")) and n != zones[z].get("description")}
    if not new:
        return graph
    geography = scene.get("geography") or {}
    out = {**graph, "scene": {**scene, "geography": {**geography, "zones": [
        {**z, "description": new[z["zone_id"]]} if z.get("zone_id") in new else z for z in geography.get("zones") or []]}}}
    stamp = graph.get("stamp")
    geo = ((stamp or {}).get("reader") or {}).get("geo") or {}
    labels = geo.get("zones") or {}
    if any(z in labels for z in new):  # the stamped reader's own copy of the same words
        out["stamp"] = {**stamp, "reader": {**stamp["reader"], "geo": {**geo, "zones": {
            z: ({**v, "label": new[z]} if z in new and "label" in v else v) for z, v in labels.items()}}}}
    return out


def viewpoint_stands(direction_doc: dict[str, Any] | None) -> dict[str, str]:
    """Slice 3: where the owner said the camera stands, by shot (``viewpoints[shot] = {stand}``). Only the viewpoint
    route writes them, and only with ``rc4_fact_gate_enabled``; a Direction without any reads exactly as before. This
    module reads no settings (the derivation's closure, ``test_rc3_derived``): a stand chosen while the switch was on
    stays the owner's decision if it is turned off later (a recorded limitation, L3-11). Under them, the side the approved
    Direction's own words give (``directionStands``, put on the loaded document by ``rc3_camera_side.with_stands``, never
    stored)."""
    out: dict[str, str] = {}
    for key in ("directionStands", "viewpoints"):
        raw = (direction_doc or {}).get(key)
        out.update({k: v["stand"] for k, v in raw.items()
                    if isinstance(v, dict) and isinstance(v.get("stand"), str) and v["stand"]}
                   if isinstance(raw, dict) else {})
    return out


def with_stands(graph: dict[str, Any], stands: dict[str, str], both: list[str] | None = None) -> dict[str, Any]:
    """Slice 3: ``graph`` with each listed shot's ``camera.stand`` set (a copy along the changed path only; the stored
    graph is never changed). Every reader of the graph (the hand-off's camera, STAGING's through lines, the 05/06 shot
    facts, the solver's camera zone) then reads the one stand. ``both``: the close shots the Direction's words call a
    two-shot (``rc3_camera_side.with_stands``), marked ``camera.both`` for ``first_frame_cast``. Neither: the graph itself."""
    shots = _scene(graph).get("shots") or []
    added = [{**({"stand": stands[s["shot_id"]]} if s.get("shot_id") in stands else {}),
              **({"both": True} if s.get("shot_id") in (both or []) else {})} for s in shots]
    if not any(added):
        return graph
    new_shots = [{**s, "camera": {**(s.get("camera") or {}), **more}} if more else s
                 for s, more in zip(shots, added, strict=True)]
    return {**graph, "scene": {**_scene(graph), "shots": new_shots}}


# Intent rc3-keyframe-does-not-name-the-look: the parts of a sheet's description that say who a
# character is (hair, eyes, face, marks) rather than what they wear, which may change in a scene.
# An English word stands alone ("chairman" and "wheelchair" are no hair, "scared" no scar); Hangul may follow it ("hair의").
# A word that only holds the hair's or is said of something else is left out in both languages: the head of a gang
# (우두머리), a clever head (머리가 좋은), the bedside (머리맡), somebody caught (적발된), a hairdresser.
_HAIR_EN = (
    r"(?<![a-z])(?:"
    r"hair(?:s|styles?|cuts?|dos?|lines?|less|ed|pins?|bands?|ties?)?(?![a-z])(?![\s-]+(?:raising|triggers?|salons?|dressers?|stylists?|dryers?|brush|spray|care|products?)(?![a-z]))|"
    r"blonde?s?(?![a-z])|brunettes?(?![a-z])|red-?head(?:s|ed)?(?![a-z])|(?:pony|pig)tail(?:s|ed)?(?![a-z])|"
    r"braid(?:s|ed)?(?![a-z])(?!\s+(?:belts?|ropes?|cords?|trims?|leather|straps?|bracelets?)(?![a-z]))|"
    r"bangs(?![a-z])(?!\s+(?:on|at|into|against|the|a|his|her|their)(?![a-z]))|dreadlocks|cornrows|mohawk|pompadour|topknot|"
    r"bald(?:ing|ness)?(?![a-z])|shaved\s+head(?![a-z])|(?:buzz|crew|pixie|bowl|bob)[\s-]cut(?![a-z])|undercut(?![a-z])|"
    r"(?:chin-length|shoulder-length|short|long|sleek|blunt|black|brown|dark)\s+bob(?![a-z])|(?:in|into)\s+a\s+(?:\w+\s+){0,2}bun(?![a-z])|"
    r"(?:dark|long|golden|silver|black|brown|red|curly|wavy|flowing)\s+(?:locks|curls)(?![a-z]))")
_HAIR_KO = (
    r"(?<!우두)머리(?!맡|\s*회전)(?!(?:가|도|는|은)?\s*(?:아주\s*|매우\s*|정말\s*)?(?:좋|나쁘|나쁜|비상|명석|영리|아프|아픈))(?!를\s*(?:굴리|굴려|쓰))|"
    r"[은흑금백갈]발(?!백중)|적발(?!\s*(?:되|된|될|됐|하|한|할|했|당|시))|(?<![가-힣])(?:단발|장발|삭발|포니테일|양갈래|숏컷|쇼트커트)(?!\s*(?:마|성|적|로))")
# The colour or the shape of the eyes as the two languages say it beside "eyes" and 눈동자: "blue-eyed", 파란 눈 (never snow).
_EYES = (
    r"(?<![a-z])(?:blue|green|brown|hazel|gr[ae]y|black|dark|amber|golden|violet|red|bright|pale|light|almond|round|narrow|doe|one)-eyed(?![a-z])|"
    r"(?:파란|푸른|검은|까만|새까만|갈색|회색|초록색?|녹색|붉은|빨간|금색|은색|보라색|호박색)\s*눈(?=$|[^가-힣]|[을은에의과]|이(?!\s*(?:내|오|온|쌓|녹))|이며|이고)")
_IDENTITY = re.compile(
    r"\beyes?\b|eyebrow|\bfaces?\b|(?<![a-z])scar(?:s|red|ring)?(?![a-z])|glasses|beard|freckle|tattoo|(?<![a-z])hairy(?![a-z])|"
    r"눈동자|눈매|눈빛|얼굴|흉터|안경|수염|주근깨|문신|" + _HAIR_EN + "|" + _HAIR_KO + "|" + _EYES,
    re.IGNORECASE,
)
HAIR = re.compile(_HAIR_EN + "|" + _HAIR_KO, re.IGNORECASE)


def identity_text(description: Any, only: re.Pattern[str] | None = None) -> str:
    """The description's identity phrases, joined with "; " ("" without any).

    "성인, 은발에 가까운 회색 머리, 흑주 같은 새까만 눈동자, 큰 키" gives
    "은발에 가까운 회색 머리; 흑주 같은 새까만 눈동자". ``only`` narrows it (``HAIR``).
    """
    parts = [p.strip() for p in re.split(r"[,.;\n·]+", str(description or "")) if p.strip()]
    return "; ".join(p for p in parts if (only or _IDENTITY).search(p))


def sheet_descriptions(direction_doc: dict[str, Any] | None) -> dict[str, str]:
    """Character entity id to the description its sheet had when the direction was made."""
    out = {}
    for asset in (direction_doc or {}).get("assets") or []:
        if asset.get("kind") == "character" and asset.get("entity_ref"):
            out[asset["entity_ref"]] = asset.get("description") or ""
    return out


def changes_outfit_from_source(graph: dict[str, Any] | None, entity_id: str) -> bool:
    """The scene changes this character's outfit from a source paragraph (Narin dresses for class)."""
    return any(
        e.get("verb") == "change_outfit" and e.get("actor") == entity_id and e.get("source_refs")
        for s in _scene(graph).get("shots") or [] for e in s.get("events") or []
    )


def look_for_shot(
    direction_doc: dict[str, Any] | None, shot_id: str, first_frame: bool = False,
    cards: dict[str, dict[str, Any]] | None = None, approved: dict[str, dict[str, Any]] | None = None,
    only_approved: bool = False,
) -> str | None:
    """The LOOK block for a keyframe: each character in frame and their sheet's identity phrases.

    ``RC3_SHEET_LOOK_ENABLED``, intent rc3-keyframe-does-not-name-the-look. The sheet is sent as an
    image but nothing in the text said who has which hair, and QA Q2 drew Baek Eunho's silver hair
    black in SH010 and Narin's long black hair short and brown in SH012. A character whose look a
    sourced event changed (``appearance``) is left to STAGING, which prints the new hair.

    ``cards`` (entity id → sheet card, ``RC3_KEYFRAME_CONSISTENCY_ENABLED``, intent
    rc3-keyframes-drift-from-their-sheets): a character with a card gets its English hair, eyes,
    face, build and costume, read from the sheet image; QA Q2 drew Baek Eunho's hanbok coat as a
    bathrobe when nothing named it. The costume is left out when the scene changes the character's
    outfit from a source: before the change they wear something else, after it STAGING prints it.

    ``approved`` (entity id → approved look, C-06 / S3-205, ``RC4_APPROVED_LOOK_TEXT_ENABLED``): a character with one
    gets its approved record's line (``rc4_approved_look.line``) in place of its card or sheet line, the costume left
    out exactly where a card's is. ``only_approved`` (the clip) gives only those lines. Without them, as before.
    """
    from app.core import rc3_sheet_cards

    graph = _current_graph_with(direction_doc, shot_id)
    if _stamped(graph):
        extra = {"approved": approved, "only_approved": only_approved} if approved or only_approved else {}
        return _v2("look_for_shot", direction_doc, shot_id, first_frame=first_frame, cards=cards, **extra)
    shots = _scene(graph).get("shots") or []
    index = next((i for i, s in enumerate(shots) if s.get("shot_id") == shot_id), None)
    if graph is None or index is None:
        return None
    states, _ = walk(graph)
    state = states[index]
    if approved:
        from app.core import rc4_approved_look

        approved = rc4_approved_look.follow_staging(approved, state)  # PV12-F1: carried things as staged here
    described = sheet_descriptions(direction_doc)
    shown = first_frame_cast(state, shots[index]) if first_frame else shots[index].get("in_frame") or []
    lines = []
    for item in shown:
        entity_id = item.get("entity_id")
        c = state["characters"].get(entity_id)
        if not c or c.get("appearance"):
            continue
        name = c.get("name") or entity_id
        look = (approved or {}).get(entity_id)
        if look is not None:
            from app.core import rc4_approved_look

            line = rc4_approved_look.line(name, look, costume=not changes_outfit_from_source(graph, entity_id))
            if line:
                lines.append(line)
            continue
        if only_approved:
            continue
        card = (cards or {}).get(entity_id)
        if card:
            line = rc3_sheet_cards.look_line(name, card, costume=not changes_outfit_from_source(graph, entity_id))
            if line:
                lines.append(line)
            continue
        text = identity_text(described.get(entity_id))
        if text:
            lines.append(f"{name}: {text}.")
    if not lines:
        return None
    return "\n".join(["LOOK (keep exactly, as on each character's sheet):", *lines])


def names_for_shot(direction_doc: dict[str, Any] | None, shot_id: str) -> dict[str, str]:
    """Entity id to the graph's name for every character of the shot's scene ({} without one)."""
    graph = _current_graph_with(direction_doc, shot_id)
    if _stamped(graph):
        return _v2("names_for_shot", direction_doc, shot_id)
    if not graph:
        return {}
    return {c: v["name"] for c, v in initial_state(graph)["characters"].items() if v.get("name")}


def performance_of(direction_doc: dict[str, Any] | None, shot_id: str, entity_id: str) -> dict[str, Any] | None:
    """The entity's performance in the shot from a current graph, or None."""
    graph = _current_graph_with(direction_doc, shot_id)
    shot = next((s for s in _scene(graph).get("shots") or [] if s.get("shot_id") == shot_id), None)
    return next((p for p in (shot or {}).get("performances") or [] if p.get("entity_id") == entity_id), None)


def condition_of(direction_doc: dict[str, Any] | None, shot_id: str, entity_id: str) -> str:
    """Audio V2: the entity's visible condition after the shot's events, from a current graph
    ("" without one). The voice reads the same fact the frame does (audit §8)."""
    graph = _current_graph_with(direction_doc, shot_id)
    if _stamped(graph):
        return _v2("condition_of", direction_doc, shot_id, entity_id)
    shots = _scene(graph).get("shots") or []
    index = next((i for i, s in enumerate(shots) if s.get("shot_id") == shot_id), None)
    if graph is None or index is None:
        return ""
    states, _ = walk(graph)
    return str(((states[index + 1]["characters"].get(entity_id)) or {}).get("condition") or "")


def in_frame_of(direction_doc: dict[str, Any] | None, shot_id: str) -> list[str] | None:
    """Audio V6: the entity ids visible in the shot from a current graph, or None without one
    (the caller then cannot tell on-screen from off-screen)."""
    graph = _current_graph_with(direction_doc, shot_id)
    shot = next((s for s in _scene(graph).get("shots") or [] if s.get("shot_id") == shot_id), None)
    if graph is None or shot is None:
        return None
    return [str(i.get("entity_id")) for i in shot.get("in_frame") or [] if i.get("entity_id")]


def performances_in(direction_doc: dict[str, Any] | None, shot_id: str) -> list[dict[str, Any]]:
    """Audio V6: every performance of the shot from a current graph ([] without one)."""
    graph = _current_graph_with(direction_doc, shot_id)
    shot = next((s for s in _scene(graph).get("shots") or [] if s.get("shot_id") == shot_id), None)
    return list((shot or {}).get("performances") or [])

"""RC4 E1 (design §5–§8): the Scene State engine at **S0** (monitor). Pure: no I/O, and wired into nothing.

It generalises ``rc3_scene_graph.walk`` (one scene) to the whole episode:
- **snapshots by layer** at the start of every shot (§6.2): layer 1 by reference (the Bible room the scene's
  ``location_ref`` binds to), layer 2 scene state (clock, openings, props, place), layer 3 character state with
  ``provenance`` and ``since``, layer 4 the staged camera and who is in frame;
- **scene location tracking** (§6.4);
- **the transition decision** at every scene boundary (§8.2): ``continuous``, ``ellipsis`` (time or travel
  between the scenes, positions released), ``timeline`` (into or out of a flashback or dream), ``episode_start``;
- **inheritance** (§6.3): each scene's staged entry is diffed against what the previous scene (in the same
  timeline) left behind. ``walk`` restarts every scene from its own entry; nothing compared scenes until now;
- **findings** from the rule catalogue (§8.1), each with its evidence, recorded at ``stage: "S0"``: nothing is
  shown, blocked or changed. Rules the stored data cannot evaluate are listed in ``notEvaluable``.

At S0 a finding is information only. Its ``target`` is the highest outcome the rule may reach after calibration.
"""

from __future__ import annotations

import copy
import re
from typing import Any

from app.core import rc3_scene_graph as sg

STAGE = "S0"

# CT rule → (code, target outcome) (design §8.1)
RULES = {
    "CT01": ("LOCATION_JUMP", "block"), "CT02": ("REAPPEARS_AFTER_EXIT", "block"), "CT03": ("VANISHES", "warn"),
    "CT04": ("DOOR_PASSAGE_CLOSED", "block"), "CT05": ("TELEPORT_IN_ROOM", "warn"), "CT06": ("ROOM_SWAP", "block"),
    "CT07": ("POSTURE_JUMP", "warn"), "CT10": ("OBJECT_RESET", "warn"), "CT12": ("TIME_OF_DAY_JUMP", "warn"),
    "CT13": ("ENV_CHANGE_UNSOURCED", "block"), "CT14": ("INTERACT_ABSENT_OBJECT", "block"),
    "CT15": ("THROUGH_WALL", "block"), "CT16": ("AXIS_CROSSED", "warn"), "CT17": ("ZONE_UNMAPPED", "review"),
    "CT18": ("ROOM_IDENTITY_UNSURE", "review"), "CT22": ("EPISODE_ENTRY_CONFLICT", "review"),
    "CT23": ("REBLOCK_UNEXPLAINED", "warn"), "CT24": ("IMPOSSIBLE_POSITION", "block"), "CT25": ("STATE_DROPPED", "warn"),
}
NOT_EVALUABLE = [
    {"rule": "CT06", "reason": "needs camera poses and positions (E3)"},
    {"rule": "CT15", "reason": "needs the walkable area and coordinates (E2/E3)"},
    {"rule": "CT16", "reason": "needs camera poses (E3)"},
    {"rule": "CT18", "reason": "needs the room matcher (section 10)"},
    {"rule": "CT24", "reason": "needs coordinates and the walkable area (E2/E3)"},
    {"rule": "CT03", "reason": "needs the visible set (E3); exits without presence are covered by the walk"},
    {"rule": "CT22", "reason": "needs the previous episode's end state; none is given"},
]

# Elapsed time or travel between two scenes, in the script's time_context (Korean and English).
_SKIP = re.compile(
    r"다음\s*날|다음날|이튿날|다음\s*주|며칠|몇\s*(?:시간|일|주|달)|(?:한참|얼마|잠시)\s*(?:후|뒤)|그\s*후|그\s*뒤|이후|"
    r"그날\s*(?:밤|저녁|오후)|next\s+(?:day|morning|evening|night|week)|the\s+following|(?:hours?|days?|weeks?)\s+later|"
    r"later\s+that|that\s+(?:night|evening)|the\s+morning\s+after", re.IGNORECASE)
_CONTINUOUS = re.compile(r"직후|곧바로|바로\s*이어|이어서|이어짐|이어지는|직전\s*장면|same\s+moment|immediately|continuous|"
                         r"continues|moments?\s+later", re.IGNORECASE)
_RELEASING_KINDS = {"time_skip", "dream_exit", "dream_enter"}


def _finding(rule: str, scene_id: str, message: str, shot_id: str | None = None, entity_id: str | None = None,
             evidence: dict[str, Any] | None = None) -> dict[str, Any]:
    code, target = RULES[rule]
    return {"rule": rule, "code": code, "target": target, "stage": STAGE, "sceneId": scene_id, "shotId": shot_id,
            "entityId": entity_id, "message": message, "evidence": evidence or {}}


def _first_kind(graph: dict[str, Any] | None) -> str | None:
    shots = (sg._scene(graph).get("shots") or [])
    return ((shots[0].get("transition_in") or {}).get("kind")) if shots else None


def _place(scene: dict[str, Any], rooms: dict[str, dict[str, Any]]) -> dict[str, Any]:
    ref = scene.get("location_ref")
    room = rooms.get(ref) if ref else None
    if room:
        return {"locationRef": ref, "envId": room.get("envId"), "roomId": room.get("roomId"),
                "layoutVersion": room.get("layoutVersion"), "approval": room.get("approval"), "bible": True}
    return {"locationRef": ref, "envId": None, "roomId": None, "layoutVersion": None, "approval": None, "bible": False}


def _place_key(place: dict[str, Any]) -> str | None:
    return place.get("roomId") or place.get("locationRef")


def decide(prev: dict[str, Any] | None, cur: dict[str, Any]) -> dict[str, Any]:
    """The transition decision at a scene boundary (design §8.2), with its evidence.

    ``prev`` and ``cur`` are scene records: ``{sceneId, timeline, timeContext, timeOfDay, firstKind, place}``.
    """
    if prev is None:
        return {"decision": "episode_start", "release": "all", "evidence": ["the episode's first scene"]}
    evidence: list[str] = []
    kind = cur.get("firstKind")
    if kind:
        evidence.append(f"staging: {kind}")
    if prev.get("timeline") != cur.get("timeline"):
        evidence.append(f"timeline {prev.get('timeline')} → {cur.get('timeline')}")
        return {"decision": "timeline", "release": "positions", "evidence": evidence}
    text = str(cur.get("timeContext") or "")
    continuous = _CONTINUOUS.search(text)
    if continuous:
        # The script says the scene continues the previous one: the source wins over staging's kind.
        evidence.append(f"time_context: {continuous.group(0)!r}")
        if kind in _RELEASING_KINDS or kind == "scene_change":
            evidence.append(f"staging's {kind} disagrees with the script")
        return {"decision": "continuous", "release": "none", "evidence": evidence}
    skip = _SKIP.search(text)
    if skip:
        evidence.append(f"time_context: {skip.group(0)!r}")
    tod_prev, tod_cur = _clock(prev.get("timeOfDay")), _clock(cur.get("timeOfDay"))
    tod_changed = bool(tod_prev and tod_cur and tod_prev != tod_cur)
    if tod_changed:
        evidence.append(f"time of day {tod_prev} → {tod_cur}")
    if kind in _RELEASING_KINDS or skip:
        return {"decision": "ellipsis", "release": "positions", "evidence": evidence}
    if kind == "scene_change" and (tod_changed or _place_key(prev["place"]) != _place_key(cur["place"])):
        if not tod_changed:
            evidence.append("place changes")
        return {"decision": "ellipsis", "release": "positions", "evidence": evidence}
    return {"decision": "continuous", "release": "none", "evidence": evidence or ["no time skip found"]}


def _clock(value: Any) -> str:
    """A time of day compared case- and spacing-blind ("Morning" is "morning")."""
    return re.sub(r"\s+", " ", str(value or "")).strip().lower()


def _events(graph: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    return [(s.get("shot_id"), e) for s in sg._scene(graph).get("shots") or [] for e in s.get("events") or []]


def _within_scene(scene_id: str, graph: dict[str, Any]) -> list[dict[str, Any]]:
    """CT04 and CT14, event by event (``walk`` does not check doors on exits and entrances)."""
    out = []
    openings = sg._openings(sg._scene(graph))
    state = sg.initial_state(graph)
    for shot_id, event in _events(graph):
        verb, target, actor = event.get("verb"), event.get("target"), event.get("actor")
        if verb in sg._LEAVE | sg._ARRIVE | {"cross"} and target in openings and state["openings"].get(target, "closed") != "open":
            out.append(_finding("CT04", scene_id, f"{actor} {verb}s through {target} while it is {state['openings'].get(target, 'closed')}",
                                shot_id, actor, {"opening": target, "state": state["openings"].get(target, "closed")}))
        if verb in ("pick_up", "put_down", "hand_over") and target not in state["props"]:
            out.append(_finding("CT14", scene_id, f"{actor} {verb}s {target!r}, which is not in the scene", shot_id, actor,
                                {"target": target, "props": sorted(state["props"])}))
        if verb == "reblock" and event.get("reason") not in sg.REBLOCK_REASONS:
            out.append(_finding("CT23", scene_id, "a reblock with no reason", shot_id, actor,
                                {"characters": [i.get("entity_id") for i in event.get("characters") or []]}))
        state, _ = sg.apply_event(state, event, shot_id, graph)
    return out


HELD_VERBS = ("pick_up", "put_down", "hand_over")


def held_item_events(graph: dict[str, Any]) -> list[dict[str, Any]]:
    """The held-item changes inside one scene (CT25 proposal), in order: every pick_up, put_down and hand_over with
    its shot, actor, item and ``to`` (a zone or surface for put_down, the receiver for hand_over). An event the walk
    accepts is ``legitimate``; one it rejects (unknown item, not holding, held by someone else, receiver absent) is
    listed with its violation codes. These events are never CT25 findings: CT25 compares a scene's exit with the
    next scene's entry, and the exit already includes them."""
    out = []
    state = sg.initial_state(graph)
    for shot_id, event in _events(graph):
        new_state, violations = sg.apply_event(state, event, shot_id, graph)
        if event.get("verb") in HELD_VERBS:
            codes = sorted({v["code"] for v in violations})
            out.append({"shot": shot_id, "verb": event.get("verb"), "actor": event.get("actor"), "item": event.get("target"),
                        "to": event.get("to"), "legitimate": not codes, "issues": codes})
        state = new_state
    return out


def _words(text: Any) -> set[str]:
    return set(re.findall(r"[a-z0-9]+|[가-힣]+", str(text or "").lower())) - {"a", "an", "the", "of", "s"}


def _same_object(a: dict[str, Any] | None, b: dict[str, Any] | None) -> bool:
    """Two prop records that describe one object (staging re-identified it): their descriptions share most words."""
    wa, wb = _words((a or {}).get("description")), _words((b or {}).get("description"))
    return bool(wa and wb) and len(wa & wb) / len(wa | wb) >= 0.5


def held_change(before: list[str], now: list[str], props_before: dict[str, Any], props_now: dict[str, Any]) -> dict[str, Any] | None:
    """How a character's held items changed across a boundary with no event to explain it (CT25 proposal):
    ``renamed`` (the same object under a new id), ``swapped`` (one item for another), ``dropped`` or ``gained``.
    Legitimate changes (pick_up, put_down, hand_over) happen inside a scene and never reach this check."""
    lost, gained = sorted(set(before) - set(now)), sorted(set(now) - set(before))
    if not lost and not gained:
        return None
    renamed = {}
    for x in lost:
        match = next((y for y in sorted(props_now) if y not in before and _same_object(props_before.get(x), props_now.get(y))), None)
        if match:
            renamed[x] = match
    if renamed and set(renamed) == set(lost):
        where = ", ".join(f"{x} → {y}" + ("" if y in now else f" (not held: {(props_now.get(y) or {}).get('condition') or 'in the scene'})")
                          for x, y in renamed.items())
        return {"change": "renamed", "lost": lost, "gained": gained, "renamedTo": renamed,
                "message": f"the same object came back under a new id ({where})"}
    if lost and gained:
        return {"change": "swapped", "lost": lost, "gained": gained,
                "message": f"now holds {', '.join(gained)} instead of {', '.join(lost)}, with no event"}
    if lost:
        return {"change": "dropped", "lost": lost, "gained": [],
                "message": f"no longer holds {', '.join(lost)}, with no put_down or hand_over"}
    return {"change": "gained", "lost": [], "gained": gained,
            "message": f"now holds {', '.join(gained)}, with no pick_up or hand_over"}


def _diff_entry(scene_id: str, shot_id: str | None, inherited: dict[str, Any], entry: dict[str, Any], transition: dict[str, Any],
                same_place: bool, inherited_place: dict[str, Any], place: dict[str, Any], exited: set[str],
                zones_prev: set[str], zones_cur: set[str], tod: tuple[Any, Any],
                held_items: str = "lost") -> tuple[list[dict[str, Any]], dict[str, str]]:
    """The staged entry against the inherited state (design §6.5.5 step 2). Returns findings and, per character,
    the provenance of its entry state."""
    out, provenance = [], {}
    release = transition["release"]
    ev = {"transition": transition["decision"], "because": transition["evidence"]}
    for cid, now in entry["characters"].items():
        before = inherited["characters"].get(cid)
        if before is None:
            provenance[cid] = "new"
            continue
        if not before.get("present") and now.get("present"):
            if cid in exited and same_place and release == "none":
                out.append(_finding("CT02", scene_id, f"{cid} left this place and is inside again with no entrance",
                                    shot_id, cid, ev))
            provenance[cid] = "staged"
            continue
        if before.get("present") and not now.get("present"):
            provenance[cid] = "inherited" if release != "none" else "staged"
            continue
        if not now.get("present"):
            provenance[cid] = "inherited"
            continue
        issues = []
        if not same_place and release == "none":
            out.append(_finding("CT01", scene_id, f"{cid} is in {_place_key(place)} but was last in {_place_key(inherited_place)}, "
                                "with no exit, crossing or time skip", shot_id, cid,
                                {**ev, "from": _place_key(inherited_place), "to": _place_key(place)}))
            issues.append("CT01")
        if same_place and release == "none":
            if before.get("zone") != now.get("zone") and before.get("zone") in zones_cur and now.get("zone") in zones_prev:
                out.append(_finding("CT23", scene_id, f"{cid} starts in {now.get('zone')} but was left in {before.get('zone')}, "
                                    "with no move or reblock", shot_id, cid, {**ev, "from": before.get("zone"), "to": now.get("zone")}))
                issues.append("CT23")
            if before.get("posture") != now.get("posture"):
                out.append(_finding("CT07", scene_id, f"{cid} starts {now.get('posture')} but was {before.get('posture')}",
                                    shot_id, cid, {**ev, "from": before.get("posture"), "to": now.get("posture")}))
                issues.append("CT07")
        if release != "all":
            change = held_change(before.get("holding") or [], now.get("holding") or [], inherited.get("props") or {},
                                 entry.get("props") or {})
            if change and (held_items == "all" or change["change"] == "dropped" or change.get("lost")):
                if held_items == "lost":
                    # The adopted rule (design §8.1): only what was lost, reported as before.
                    lost = change.get("lost") or []
                    out.append(_finding("CT25", scene_id, f"{cid} no longer holds {', '.join(lost)}, with no put_down or hand_over",
                                        shot_id, cid, {**ev, "dropped": lost}))
                else:
                    out.append(_finding("CT25", scene_id, f"{cid}: {change['message']}", shot_id, cid, {**ev, **change}))
                issues.append("CT25")
        if issues:
            provenance[cid] = "staged"
        elif release != "none" and any(before.get(k) != now.get(k) for k in ("zone", "posture", "facing")):
            provenance[cid] = "transition_release"
        else:
            provenance[cid] = "inherited"
    if same_place and release == "none":
        for pid, now in entry["props"].items():
            before = inherited["props"].get(pid)
            if before and before.get("zone") != now.get("zone") and before.get("zone") in zones_cur and now.get("zone") in zones_prev \
                    and not now.get("holder") and not before.get("holder"):
                out.append(_finding("CT10", scene_id, f"{pid} is back in {now.get('zone')} after being left in {before.get('zone')}",
                                    shot_id, None, {**ev, "object": pid, "from": before.get("zone"), "to": now.get("zone")}))
        for oid, state in entry["openings"].items():
            before = inherited["openings"].get(oid)
            if before and before != state:
                out.append(_finding("CT10", scene_id, f"{oid} is {state} but was left {before}", shot_id, None,
                                    {**ev, "object": oid, "from": before, "to": state}))
        if _clock(tod[0]) and _clock(tod[1]) and _clock(tod[0]) != _clock(tod[1]):
            out.append(_finding("CT12", scene_id, f"continuous time, but {tod[0]} becomes {tod[1]}", shot_id, None,
                                {**ev, "from": tod[0], "to": tod[1]}))
    return out, provenance


def _snapshot(scene_id: str, shot: dict[str, Any] | None, state: dict[str, Any], scene: dict[str, Any], place: dict[str, Any],
              provenance: dict[str, dict[str, str]], timeline: str) -> dict[str, Any]:
    characters = {}
    for cid, c in state["characters"].items():
        p = provenance.get(cid) or {"provenance": "inherited", "since": None}
        characters[cid] = {"present": c.get("present"), "roomId": _place_key(place) if c.get("present") else None,
                           "zone": c.get("zone"), "posture": c.get("posture"), "facing": c.get("facing"),
                           "holding": list(c.get("holding") or []), "outfit": c.get("outfit"), "condition": c.get("condition"),
                           "provenance": p["provenance"], "since": p["since"], "confidence": "staged"}
    look = scene.get("look") or {}
    return {
        "shotId": (shot or {}).get("shot_id"), "sceneId": scene_id, "timeline": timeline,
        "environment": {k: place.get(k) for k in ("envId", "roomId", "layoutVersion", "approval", "locationRef")},
        "scene": {"clock": {"timeOfDay": look.get("time_of_day"), "light": look.get("light")},
                  "openings": dict(state.get("openings") or {}), "props": copy.deepcopy(state.get("props") or {}),
                  "place": (state.get("place") or {}).get("condition")},
        "characters": characters,
        "shot": {"camera": (shot or {}).get("camera"), "inFrame": [i.get("entity_id") for i in (shot or {}).get("in_frame") or []],
                 "transitionIn": ((shot or {}).get("transition_in") or {}).get("kind")},
    }


def episode_state(script: dict[str, Any], direction_doc: dict[str, Any], rooms: dict[str, dict[str, Any]] | None = None,
                  timelines: dict[str, dict[str, Any]] | None = None, held_items: str = "lost") -> dict[str, Any]:
    """The episode walked shot by shot and scene by scene. ``rooms`` maps a scene ``location_ref`` to its Bible room
    ``{envId, roomId, layoutVersion, approval, zones}``; ``timelines`` is ``story_position.scene_timelines``.

    ``held_items``: ``"lost"`` (default, the adopted CT25: items lost across a boundary) or ``"all"`` (the CT25
    proposal: every unexplained change of held items, classified as renamed, swapped, dropped or gained, and each
    scene's legitimate pick_up, put_down and hand_over listed as ``heldItemEvents``). With ``"lost"`` the output is
    what it was before the proposal."""
    if held_items not in ("lost", "all"):
        raise ValueError(f"held_items must be 'lost' or 'all', not {held_items!r}")
    from app.core import story_position

    rooms = rooms or {}
    graphs = {sid: (entry or {}).get("graph") for sid, entry in (direction_doc.get("sceneGraphs") or {}).items()}
    timelines = timelines or story_position.scene_timelines(script, graphs)
    shots_by_scene: dict[str, list[str]] = {}
    for shot in (direction_doc.get("direction") or {}).get("shots") or []:
        shots_by_scene.setdefault(shot.get("scene_id"), []).append(shot.get("shot_id"))

    scenes_out, transitions, findings, snapshots, skipped = [], [], [], {}, []
    last_by_timeline: dict[str, dict[str, Any]] = {}
    previous: dict[str, Any] | None = None
    for order, scene in enumerate((script or {}).get("scenes") or []):
        scene_id = scene.get("scene_id")
        graph = graphs.get(scene_id)
        if not graph or not sg._scene(graph).get("shots"):
            skipped.append({"sceneId": scene_id, "reason": "no stored scene graph"})
            continue
        body = sg._scene(graph)
        states, walk_violations = sg.walk(graph, shots_by_scene.get(scene_id))
        entry, exit_state = states[0], states[-1]
        place = _place(scene, rooms)
        timeline = (timelines.get(scene_id) or {}).get("timeline") or "main"
        events = _events(graph)
        record = {
            "sceneId": scene_id, "order": order, "timeline": timeline, "timeContext": scene.get("time_context"),
            "timeOfDay": (body.get("look") or {}).get("time_of_day"), "firstKind": _first_kind(graph), "place": place,
            "stagingZones": sorted(sg._zones(body)), "roomZones": (rooms.get(scene.get("location_ref")) or {}).get("zones"),
            "charactersIn": sorted(c for c, v in entry["characters"].items() if v.get("present")),
            "charactersEnter": sorted({e.get("actor") for _, e in events if e.get("verb") in sg._ARRIVE}),
            "charactersExit": sorted({e.get("actor") for _, e in events if e.get("verb") in sg._LEAVE}),
            "objectsTouched": sorted({e.get("target") for _, e in events
                                      if e.get("verb") in ("pick_up", "put_down", "hand_over", "open", "close") and e.get("target")}),
            "walkViolations": sorted({v["code"] for v in walk_violations}),
        }
        if held_items == "all":
            # The CT25 proposal's picture: the held-item changes made inside the scene, each by its event.
            record["heldItemEvents"] = held_item_events(graph)
        # Which earlier state this scene inherits (design §6.3): the same timeline's last scene.
        anchor = last_by_timeline.get(timeline)
        transition = decide(previous, record)
        if transition["decision"] == "timeline":
            # Into a block: its own state (nothing to compare). Back to a timeline: what it left behind.
            transition = ({**transition, "inheritsFrom": anchor["sceneId"]} if anchor is not None
                          else {**transition, "release": "all"})
        inherited = anchor if anchor is not None else previous
        first_shot = (body.get("shots") or [{}])[0].get("shot_id")
        provenance_now: dict[str, dict[str, str]] = {}
        if inherited is not None and transition["release"] != "all":
            same = _place_key(inherited["place"]) == _place_key(place) and _place_key(place) is not None
            found, prov = _diff_entry(scene_id, first_shot, inherited["exit"], entry, transition, same, inherited["place"], place,
                                      set(inherited["charactersExit"]), set(inherited["stagingZones"]), set(record["stagingZones"]),
                                      (inherited.get("timeOfDay"), record["timeOfDay"]), held_items)
            findings += found
            provenance_now = {c: {"provenance": p, "since": first_shot} for c, p in prov.items()}
            transitions.append({"boundary": "scene", "from": f"{inherited['sceneId']}/{inherited['lastShot']}",
                                "to": f"{scene_id}/{first_shot}", "previousScene": previous["sceneId"] if previous else None,
                                **transition, "samePlace": same, "findings": [f["rule"] for f in found]})
        else:
            start = "episode_start" if transition["decision"] == "episode_start" else "transition_release"
            provenance_now = {c: {"provenance": start, "since": first_shot} for c in entry["characters"]}
            transitions.append({"boundary": "scene", "from": f"{previous['sceneId']}/{previous['lastShot']}" if previous else None,
                                "to": f"{scene_id}/{first_shot}", "previousScene": previous["sceneId"] if previous else None,
                                **transition, "samePlace": None, "findings": []})
        findings += _within_scene(scene_id, graph)
        snaps = []
        shots = body.get("shots") or []
        for i, state in enumerate(states[:-1]):
            shot = shots[i]
            if i > 0:
                prev_state = states[i - 1]
                reblocked = {item.get("entity_id") for e in shots[i - 1].get("events") or [] if e.get("verb") == "reblock"
                             for item in e.get("characters") or []}
                for cid, c in state["characters"].items():
                    old = prev_state["characters"].get(cid) or {}
                    if any(c.get(k) != old.get(k) for k in ("present", "zone", "posture", "facing", "holding", "outfit", "condition")):
                        kind = "reblock" if cid in reblocked else "action"
                        provenance_now[cid] = {"provenance": kind, "since": shots[i - 1].get("shot_id")}
                transitions.append({"boundary": "shot", "from": f"{scene_id}/{shots[i - 1].get('shot_id')}",
                                    "to": f"{scene_id}/{shot.get('shot_id')}", "decision": "within_scene",
                                    "kind": (shot.get("transition_in") or {}).get("kind"), "findings": []})
            snaps.append(_snapshot(scene_id, shot, state, body, place, provenance_now, timeline))
        snapshots[scene_id] = snaps
        record.update(exit=exit_state, lastShot=shots[-1].get("shot_id") if shots else None,
                      transitionIn={k: transition[k] for k in ("decision", "release", "evidence")})
        record["startRoom"] = record["endRoom"] = _place_key(place)
        scenes_out.append(record)
        last_by_timeline[timeline] = record
        previous = record

    main = last_by_timeline.get("main")
    return {
        "scenes": [{k: v for k, v in s.items() if k != "exit"} for s in scenes_out],
        "snapshots": snapshots, "transitions": transitions, "findings": findings,
        "notEvaluable": NOT_EVALUABLE + [{"rule": "CT17", "reason": f"room {room_id} has no zones to map staging zones to"}
                                         for room_id in sorted({s["place"]["roomId"] for s in scenes_out
                                                                if s["place"]["roomId"] and not s.get("roomZones")})],
        "skippedScenes": skipped,
        "exits": {s["sceneId"]: s["exit"] for s in scenes_out},
        "exit": {"sceneId": main["sceneId"], "place": main["place"], "state": main["exit"]} if main else None,
        "stage": STAGE,
    }


# --- constrained staging (design §6.5, D6): what each staging call receives --------------------------


def staging_release(previous_scene: dict[str, Any] | None, scene: dict[str, Any], previous_timeline: str | None,
                    timeline: str) -> str:
    """``none`` | ``positions`` | ``all``: how much of the inherited state staging may change, from the script
    alone (the scene is not staged yet). The first scene, or another timeline with nothing before it: ``all``."""
    if previous_scene is None:
        return "all"
    prev = {"timeline": previous_timeline or "main", "timeOfDay": None,
            "place": {"locationRef": previous_scene.get("location_ref")}}
    cur = {"timeline": timeline, "timeOfDay": None, "timeContext": scene.get("time_context"), "firstKind": None,
           "place": {"locationRef": scene.get("location_ref")}}
    decision = decide(prev, cur)
    if decision["decision"] == "continuous" and prev["place"] != cur["place"]:
        return "positions"  # another place in continuous time still needs a journey: positions are not kept
    return decision["release"]


def initial_state(previous_state: dict[str, Any] | None, release: str) -> dict[str, Any]:
    """The ``initial_state`` payload (§6.5.1): who is where and holding what when the scene starts, and how firm
    that is. ``positions`` drops zones, postures and facings (time passed) but keeps what is held."""
    if release == "all" or not previous_state:
        return {"release": "all", "characters": [], "objects": []}
    characters = []
    for cid, c in sorted((previous_state.get("characters") or {}).items()):
        if not c.get("present"):
            continue
        item = {"entity_id": cid, "holding": list(c.get("holding") or []), "outfit": c.get("outfit") or "",
                "condition": c.get("condition") or ""}
        if release == "none":
            item.update(zone=c.get("zone"), posture=c.get("posture"), facing=c.get("facing"))
            if c.get("interaction"):
                item["interaction"] = c["interaction"]
        characters.append(item)
    objects = [{"object_id": oid, "state": state} for oid, state in sorted((previous_state.get("openings") or {}).items())]
    if release == "none":
        objects += [{"object_id": pid, "zone": p.get("zone"), "holder": p.get("holder")}
                    for pid, p in sorted((previous_state.get("props") or {}).items())]
    return {"release": release, "characters": characters, "objects": objects}


def room_context(room: dict[str, Any] | None) -> dict[str, Any] | None:
    """The ``room_context`` payload (§6.5.1) from a Bible room and its current layout version: zones, connections
    and essential objects only (the payload budget). None when the scene's place has no Bible room.

    A boundary zone (a doorway, §7.2) carries ``"boundary": true``; other zones carry no flag."""
    if not room:
        return None
    version = room.get("version") or {}
    return {
        "room_id": room.get("roomId"), "approval": room.get("approval"),
        "zones": [{"zone_id": z.get("zoneId"), "label": z.get("label"), **({"boundary": True} if z.get("boundary") else {})}
                  for z in version.get("zones") or [] if z.get("zoneId")],
        "connections": list(room.get("connections") or []),
        "essential_objects": [{"object_id": o.get("objectId"), "name": o.get("name"), "against": o.get("against")}
                              for o in version.get("objects") or [] if o.get("continuityEssential")],
    }


def scene_state_docs(result: dict[str, Any]) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """``(summary, {sceneId: doc})`` for storage: a summary on the direction (findings, scene transitions,
    not-evaluable rules) and one ``sceneState/{sceneId}`` doc per scene ``{scene, shots, exit}``."""
    scenes = {s["sceneId"]: s for s in result["scenes"]}
    docs = {sid: {"scene": scenes.get(sid), "shots": snaps, "exit": (result.get("exits") or {}).get(sid), "stage": STAGE}
            for sid, snaps in result["snapshots"].items()}
    summary = {
        "stage": STAGE, "findings": result["findings"], "notEvaluable": result["notEvaluable"],
        "sceneTransitions": [t for t in result["transitions"] if t["boundary"] == "scene"],
        "skippedScenes": result["skippedScenes"], "scenes": sorted(docs),
        "exitScene": (result.get("exit") or {}).get("sceneId"),
    }
    return summary, docs

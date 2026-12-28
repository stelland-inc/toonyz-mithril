"""What is already so in a shot's first picture (spatial ownership, stage 2; ``rc3_staging_first_picture_enabled``, off).

Staging could only write what happens during a shot, in one of the engine's verbs. With the switch on, the model that reads the
script may also say, whatever the action and the language, and code only checks it:

- an event's ``timing``: ``before`` the first picture, ``under_way`` in it, ``during`` the shot, or ``unclear``. Only an event
  that is over changes the first picture (``at_cut``: the engine applies it first, ``rc3_state_v2._cut_time_head``, and nothing
  tells it as action). What is under way or unclear changes nothing there and keeps the word;
- an event's ``action``: what is really done, where the verb is only the change it makes (a throw lets go of the thing);
- a shot's ``contacts``: who touches whom or what in the first picture. A state, never worked out from an event: a hug that is
  over may have let go. It is true of that one picture; how the shot ends is told by the next one;
- a shot's ``not_staged``: something physical no field can hold, or that the words leave open. Recorded, never fitted into a verb;
- ``doorway`` on a person at the scene's start, or ``target`` on a move: the opening they stand in. Their zone stays the side
  they belong to, so every rule about zones, doors and reach is as it was;
- ``burning`` at the scene's start, and ``burn`` / ``extinguish`` on a thing as on a part of the place: each burns, and goes out,
  by itself. Nothing is taken to be on fire, or out, because what is near it is;
- ``told_in`` on an injury somebody has as the scene starts: the paragraphs that tell of it, the evidence an ``injure`` event gives
  with its ``source_refs`` and an entry could not. Judged as that event's are, and not taken where such an event tells it;
- an event's ``actor`` may be nobody in the cast (``DOERS``): ``unknown``, somebody the text does not name, or ``nobody``, no person's
  doing. Without it a change the text tells of could only be written by naming a person who, as far as the text goes, did not do it;
- a note's ``replaces``: which recorded fact it makes untrue. A note never changes a state. One that speaks against it is held for
  review (``against_state``; without asking the model again where no event or field could say it), and one about a thing no event of its shot touches is recorded as not checked.

Somebody may open a door from outside the picture when the next thing they do is come in by it (``arrives``). A door whose opening
or closing is under way is ajar in the first picture. Who leaves goes on their feet, so nobody comes back sitting as they sat.

``settled`` keeps of a reply only what the engine can take, and marks what it could not. Pure: no I/O, no settings, no model."""

from __future__ import annotations

import re
from typing import Any

from app.core.rc3_scene_graph import _ID_LIKE, _with_detail

AT_CUT, DOORWAY, TIMING, ACTION, CONTACTS, NOT_STAGED = "at_cut", "doorway", "timing", "action", "contacts", "not_staged"
BEFORE, UNDER_WAY, DURING, UNCLEAR = "before", "under_way", "during", "unclear"
#: on a put_down that says no place: the thing left the hand and where it is now is not known
UNPLACED = "unplaced"
#: as its value on a thing: somebody the text does not name, or nobody, took it, so who has it is not known either
TAKEN = "taken"
#: on an open by somebody not in the scene yet: the ``enter`` that follows it, for the engine to check that it is by that door
ARRIVES = "arrives"
#: a cut after which an opened door and a coming in are no longer one act
_APART = frozenset({"time_skip", "scene_change", "dream_enter", "dream_exit"})
KNEEL = "kneel"
#: on a loaded Direction, never stored: each shot's first picture as it was approved (``rc4_approved_picture``)
PICTURES = "approvedPictures"
BURNING, REPLACES = "burning", "replaces"
#: on a physical condition of the entry; ``INJURY`` is the engine's rule for one that nothing proves
TOLD_IN, INJURY = "told_in", "PHYSICAL_WITHOUT_EVIDENCE"
#: recorded for each injury taken on the word of its paragraphs: code cannot read them, a person can
INJURY_TOLD = "INJURY_TOLD"
#: the state's fires, ``{thing, zone or PLACE: {burning, detail, base}}``; only where the reply's entry has ``burning``
FIRES, PLACE = "fires", "place"
NOT_BURNING, AGAINST_STATE = "NOT_BURNING", "NOTE_AGAINST_STATE"
#: a note against the state that no event or field could say either: held for a person like the other, and never sent back to the model,
#: which could only write something else instead
NO_FIELD = "NOTE_WITHOUT_FIELD"
#: what must be put right or answered by a person. Beside the engine's own list, which is served and shown with the switch off
GATES = frozenset({NOT_BURNING, AGAINST_STATE, NO_FIELD})
#: who does what nobody in the cast is told to do: somebody the text does not name, or no person at all
UNKNOWN, NOBODY = "unknown", "nobody"
DOERS = frozenset({UNKNOWN, NOBODY})
#: what can happen to a thing, a door, a part of the place or a person's body without the text naming who did it. All else is an act of its
#: own actor's
DONE_TO = frozenset({"pick_up", "put_down", "hand_over", "open", "close", "injure", "damage", "destroy", "repair", "burn", "extinguish", "flood"})
#: of these, what makes another act possible: where a thing is, and whether a door is open
_MOVES = frozenset({"pick_up", "put_down", "hand_over", "open", "close"})
#: recorded for each such change: code cannot see whether the text does name somebody, a person can
DOER_NOT_TOLD = "DOER_NOT_TOLD"
#: the engine's own mark on an event of theirs (``settled``): a reply written without these fields has none, whatever its actor is called
UNTOLD = "untold"
_NOTHING = frozenset({"", "null", "none", "nothing"})
#: read elsewhere as an event of their shot or of its cut, so one that is over cannot be taken yet: it is recorded instead
NEVER_BEFORE = frozenset({"reblock", "change_outfit", "use_ability", "gain_ability", "lose_ability", "switch_identity",
                          "transform"})


def _words(value: Any) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""


def _arrivals(shots: list[Any]) -> None:
    """Mark each open whose actor's next act is to come in, in its shot or, with no time between, in the next one."""
    for i, shot in enumerate(shots):
        events = shot.get("events") or [] if isinstance(shot, dict) else []
        after = shots[i + 1] if i + 1 < len(shots) and isinstance(shots[i + 1], dict) else {}
        later = [] if (after.get("transition_in") or {}).get("kind") in _APART else after.get("events") or []
        for k, event in enumerate(events):
            if not isinstance(event, dict) or event.get("verb") != "open":
                continue
            act: dict[str, Any] = {}
            for e in [*events[k + 1:], *later]:
                if not isinstance(e, dict) or (e.get("verb") == "close" and e.get("target") == event.get("target")):
                    break  # shut again before they are through
                if e.get("actor") == event.get("actor"):
                    act = e
                    break
            if act.get("verb") == "enter":
                event[ARRIVES] = {"to": act.get("to"), "source_refs": list(act.get("source_refs") or [])}


def _events(shot: dict[str, Any], first: bool, openings: set[Any], cast: set[Any]) -> list[Any]:
    """The shot's events. ``before`` becomes ``at_cut`` only on the leading ones and never where the picture runs on from the
    last shot; elsewhere the word stays, for ``open_points``, and the event happens during the shot."""
    leading = first or (shot.get("transition_in") or {}).get("kind") != "continuous"
    out = []
    for event in shot.get("events") or []:
        if not isinstance(event, dict):
            out.append(event)
            continue
        kept = {k: v for k, v in event.items() if k not in (AT_CUT, DOORWAY, TIMING, ACTION, UNPLACED, ARRIVES, UNTOLD)}
        verb, timing = event.get("verb"), event.get(TIMING)
        if timing == BEFORE and leading and verb not in NEVER_BEFORE:
            kept[AT_CUT] = True
        else:
            if timing not in (None, DURING):
                kept[TIMING] = timing if timing in (BEFORE, UNDER_WAY) else UNCLEAR
            leading = leading and verb in ("reblock", "change_outfit")
        if _words(event.get(ACTION)):
            kept[ACTION] = _words(event[ACTION])
        doer = event.get("actor")
        if isinstance(doer, str) and doer not in cast and doer.strip().lower() in DOERS:
            kept.update({"actor": doer.strip().lower(), UNTOLD: True})
        if verb == "move" and event.get("target") in openings:
            kept[DOORWAY] = event["target"]
        if verb == "put_down" and event.get("to") is None:
            kept[UNPLACED] = True
        out.append(kept)
    return out


def _shot(shot: dict[str, Any], first: bool, openings: set[Any], cast: set[Any]) -> dict[str, Any]:
    out = {k: v for k, v in shot.items() if k not in (CONTACTS, NOT_STAGED)}
    out["events"] = _events(shot, first, openings, cast)
    touching = [{"entity_id": c["entity_id"], "with": c["with"], "how": _words(c.get("how")).rstrip(".")}
                for c in shot.get(CONTACTS) or [] if isinstance(c, dict) and c.get("entity_id") and c.get("with") and _words(c.get("how"))]
    left = [{**{k: v for k, v in x.items() if k != REPLACES}, "what": _words(x.get("what")),
             **({REPLACES: said} if (said := _words(x.get(REPLACES)).lower()) not in _NOTHING else {})}
            for x in shot.get(NOT_STAGED) or [] if isinstance(x, dict) and _words(x.get("what"))]
    return {**out, **({CONTACTS: touching} if touching else {}), **({NOT_STAGED: left} if left else {})}


def _conditions(person: dict[str, Any], told: Any) -> dict[str, Any]:
    """``person`` with each condition's ``told_in`` as ``told`` has it; no key where that is None."""
    if not isinstance(person.get("conditions"), list):
        return person
    out = []
    for part in person["conditions"]:
        if isinstance(part, dict):
            refs = told(part.get(TOLD_IN))
            part = {**{k: v for k, v in part.items() if k != TOLD_IN}, **({} if refs is None else {TOLD_IN: refs})}
        out.append(part)
    return {**person, "conditions": out}


def _refs(value: Any) -> list[str]:
    return [x for x in value if isinstance(x, str) and x] if isinstance(value, list) else []


def settled(reply: Any) -> Any:
    """A staging reply with the added fields only where they say something the engine can take or somebody must see; every other
    key as it is. A reply that says none of it is, key for key, one written without them, but for a thing put down nowhere."""
    scene = reply.get("scene") if isinstance(reply, dict) else None
    if not isinstance(scene, dict) or not isinstance(scene.get("entry"), dict) or not isinstance(scene.get("shots"), list):
        return reply
    openings = {i.get("opening_id") for i in (scene.get("geography") or {}).get("openings") or [] if isinstance(i, dict)}
    openings |= {i.get("opening_id") for i in scene["entry"].get("openings") or [] if isinstance(i, dict)}
    people = [_conditions({k: v for k, v in c.items() if k != DOORWAY or v}, lambda x: _refs(x) or None) if isinstance(c, dict) else c
              for c in scene["entry"].get("characters") or []]
    cast = {c.get("entity_id") for c in people if isinstance(c, dict)}
    shots = [_shot(s, i == 0, openings - {None}, cast) if isinstance(s, dict) else s for i, s in enumerate(scene["shots"])]
    _arrivals(shots)
    entry = {**scene["entry"], "characters": people}
    if isinstance(entry.get(BURNING), list):
        entry[BURNING] = list(dict.fromkeys(x for x in entry[BURNING] if isinstance(x, str) and x))
    return {**reply, "scene": {**scene, "entry": entry, "shots": shots}}


def as_asked(reply: Any) -> Any:
    """A settled reply in the form the schema asks for: what a repair is shown as ``previous_reply``. The engine's own words
    (``at_cut``, ``unplaced``, ``arrives``, ``untold``, a move's ``doorway``) are nothing the model was told of; ``settled`` makes them again from this."""
    scene = reply.get("scene") if isinstance(reply, dict) else None
    if not isinstance(scene, dict) or not isinstance(scene.get("entry"), dict) or not isinstance(scene.get("shots"), list):
        return reply

    def event(e: Any) -> Any:
        if not isinstance(e, dict):
            return e
        kept = {k: v for k, v in e.items() if k not in (AT_CUT, DOORWAY, UNPLACED, ARRIVES, UNTOLD)}
        return {**kept, TIMING: BEFORE if e.get(AT_CUT) is True else e.get(TIMING) or DURING, ACTION: e.get(ACTION)}

    people = [{**_conditions(c, _refs), DOORWAY: c.get(DOORWAY)} if isinstance(c, dict) else c for c in scene["entry"].get("characters") or []]
    shots = [{**s, "events": [event(e) for e in s.get("events") or []], CONTACTS: s.get(CONTACTS) or [],
              NOT_STAGED: [{**x, REPLACES: x.get(REPLACES)} for x in s.get(NOT_STAGED) or []]} if isinstance(s, dict) else s for s in scene["shots"]]
    entry = {**scene["entry"], "characters": people, BURNING: scene["entry"].get(BURNING) or []}
    return {**reply, "scene": {**scene, "entry": entry, "shots": shots}}


def ends(result: Any) -> list[Any]:
    """Each shot's own end in an evaluation. Without the key nothing is over at a cut, so each shot ends as the next one begins."""
    result = result or {}
    return list(result.get("ends") or [*list(result.get("states") or [])[1:], result.get("effectiveExit")])


def _there(state: Any, who: str) -> bool:
    return bool((((state or {}).get("characters") or {}).get(who) or {}).get("present"))


def gone(states: list[Any], ends: list[Any], index: int, shots: list[Any], who: str) -> bool:
    """Whether the verified walk has ``who`` out of shot ``index`` from its first picture to its end, for a reason the reply gives:
    all they do there is over at that picture and they have left; or they open, from outside, the door they come in by later; or
    they do nothing there and left in the shot before. Anybody who is there is asked for as ever, whatever a note says of them, and
    so is anybody who is away without a word: they may have been forgotten."""
    if _there(states[index], who) or _there(ends[index], who):
        return False

    def acts(i: int) -> list[dict[str, Any]]:
        return [e for e in shots[i].get("events") or [] if isinstance(e, dict) and e.get("actor") == who]
    here = acts(index)
    if here:
        return all(e.get(AT_CUT) is True or ARRIVES in e for e in here) and (
            ARRIVES in here[-1] or any(e.get("verb") in ("exit", "disappear") for e in here))
    return index > 0 and any(e.get("verb") in ("exit", "disappear") for e in acts(index - 1))


def shut_away(scene: dict[str, Any], shots: list[Any], states: list[Any], ends: list[Any], index: int, who: str, acts_here: bool) -> bool:
    """Whether ``who`` is behind a shut door for the whole of shot ``index`` while everybody it frames is on its other side: one picture
    cannot show both. True only when all of this is so, and else they are asked for as before:

    - the shot itself has nothing of them: no event after its first picture by them or to them, no frame, performance, contact or camera;
    - they are at one end of a door, the only opening on that side as far as the reply's walks show it, shut in the first picture and at
      the end, touched by nobody in between;
    - everybody framed is at its other end, or where people walk to from there. A place does not say which of its zones are one room, so
      a ``move`` counts as "no door between", though nothing but a room's own map stops a reply from moving somebody through one;
    - the walk has everybody, in every shot of the scene, where the reply last put them: a crossing the engine refused may have happened;
    - ``acts_here`` (a beat of the shot has them act): they came there at its cut or in the shot before. After that a return may have
      been forgotten (as in ``gone``).

    Not known here: a door one can see through. Rarely true in a place with a room of its own, whose walk refuses most crossings."""
    def zones(state: Any) -> dict[Any, Any]:
        return {c: p.get("zone") for c, p in ((state or {}).get("characters") or {}).items() if isinstance(p, dict) and p.get("present")}

    def rows(value: Any) -> list[dict[str, Any]]:
        return [x for x in value if isinstance(x, dict)] if isinstance(value, list) else []
    shot, walked = shots[index], [zones(states[index]), zones(ends[index])]
    people = {x.get("entity_id") for x in rows(shot.get("in_frame"))} & set((states[index] or {}).get("characters") or {})
    later = [e for e in rows(shot.get("events")) if e.get(AT_CUT) is not True]
    camera = shot.get("camera") if isinstance(shot.get("camera"), dict) else {}
    if not people or who in people or camera.get("toward") == who or any(who in (e.get("actor"), e.get("target"), e.get("to")) for e in later) or any(
            who in (x.get("entity_id"), x.get("with")) for x in rows(shot.get("performances")) + rows(shot.get(CONTACTS))):
        return False
    here = walked[0].get(who)
    geography = scene.get("geography") if isinstance(scene.get("geography"), dict) else {}
    openings = [(o, [z for z in o["between"] if isinstance(z, str)]) for o in rows(geography.get("openings")) if isinstance(o.get("between"), list)]
    doors = [(o, sides) for o, sides in openings if here in sides]
    if here is None or walked[1].get(who) != here or len(doors) != 1:
        return False
    there = [z for z in doors[0][1] if z != here]
    door = doors[0][0].get("opening_id")
    names = {str(x).strip().lower() for x in (door, doors[0][0].get("description")) if x}

    def at_door(e: dict[str, Any]) -> bool:
        return str(e.get("target")).strip().lower() in names
    if len(there) != 1 or any(at_door(e) for e in later) or any(
            (((p or {}).get("openings") or {}).get(door) or {}).get("position") != "closed" for p in (states[index], ends[index])):
        return False
    room: dict[Any, Any] = {}

    def side(zone: Any) -> Any:
        while zone in room:
            zone = room[zone]
        return zone
    at = {c.get("entity_id"): c.get("zone") for c in rows((scene.get("entry") or {}).get("characters")) if c.get("present")}
    came = None
    for i, before in enumerate(shots):
        for e in rows(before.get("events")):
            actor, verb, to = e.get("actor"), e.get("verb"), e.get("to")
            if verb == "reblock":
                at.update({c.get("entity_id"): c.get("zone") for c in rows(e.get("characters")) if c.get("zone")})
            elif verb == "move" and at.get(actor) and to and side(at[actor]) != side(to):
                room[side(to)] = side(at[actor])
            if verb in ("move", "cross", "enter", "appear", "exit", "disappear"):
                at[actor] = to
                came = i if actor == who and verb != "move" and i <= index else came
            if i <= index and at_door(e) and verb in ("destroy", "damage", "burn"):
                return False  # still "closed" in the walk, and no longer a door
        if any(at.get(c) != zones(ends[i]).get(c) for c in {who, *at, *zones(ends[i])}):
            return False
        at.update(zones(ends[i]))
    if acts_here and (came is None or came < index - 1) or side(here) == side(there[0]) or sum(
            side(here) in [side(z) for z in sides] for _, sides in openings) != 1:
        return False
    return all({side(p[c]) for p in walked if c in p} == {side(there[0])} for c in people)


def open_points(shot: dict[str, Any]) -> list[tuple[str, int | None, Any, str]]:
    """``(rule, event index, who, message)`` for all the shot leaves open: for a person to see, never a reason to stop."""
    out: list[tuple[str, int | None, Any, str]] = []
    for i, e in enumerate(shot.get("events") or []):
        if e.get(TIMING) == UNCLEAR:
            out.append(("TIMING_UNCLEAR", i, e.get("actor"), f"{e.get('verb')}: not clear whether it is over in the first picture"))
        elif e.get(TIMING) == BEFORE:
            out.append(("TIMING_NOT_TAKEN", i, e.get("actor"), f"{e.get('verb')}: said to be over in the first picture, staged during the shot"))
        if e.get(UNPLACED):
            out.append(("PLACE_NOT_STATED", i, e.get("target"), f"{e.get('target')}: where it ends up is not told"))
    return out + [("NOT_STAGED", None, x.get("entity_id"), f"{x['what']} ({x.get(TIMING) or UNCLEAR}): {x.get('why') or 'no reason given'}")
                  for x in shot.get(NOT_STAGED) or []]


def unasked(first: list[Any], second: list[Any], findings: list[dict[str, Any]], people: set[Any], inside: dict[Any, Any]) -> list[Any]:
    """The things and doors a repair lets ``DOERS`` move, open or shut though nothing it was asked about says that somebody did: with one
    such event before it, or in its place, every act that broke a rule would be possible. ``first``, ``second``: the scene's shots in the
    two replies; ``people``: the cast; ``inside``: each thing of the scene and what it is in as it starts. Asked for: the thing whose place
    or holder a note speaks against, the door a note is about, or, of a note that names no thing, any thing no finding is about, nor what
    holds it; and what the first reply already had done by somebody who is not in the cast. Also a door not open that somebody still goes through, but
    only as found open in that shot's first picture: that a hand nobody saw opens it in front of them is not what was asked."""
    def acts(shots: list[Any], ours: bool) -> list[Any]:
        return [(e.get("verb"), e.get("target"), s.get("shot_id") if e.get(AT_CUT) else None) for s in shots for e in s.get("events") or []
                if isinstance(e, dict) and e.get("verb") in _MOVES and (bool(e.get(UNTOLD)) if ours else e.get("actor") not in people)]
    notes = [f for f in findings if f.get("rule") == AGAINST_STATE]
    at = {s.get("shot_id"): s.get("events") or [] for s in first}
    wrong = [(f, at[f["shot"]][f["eventIndex"]]) for f in findings if f.get("rule") != AGAINST_STATE and f.get("shot") in at
             and isinstance(f.get("eventIndex"), int) and 0 <= f["eventIndex"] < len(at[f["shot"]])]
    through = {(s.get("shot_id"), e.get("target")) for s in second for e in s.get("events") or [] if isinstance(e, dict) and e.get("verb") == "cross" and isinstance(e.get("target"), str)}
    broke, shut = [e for _, e in wrong], through & {(f["shot"], e.get("target")) for f, e in wrong if f.get("rule") == "DOOR_PASSAGE_CLOSED" and isinstance(e, dict)}
    about = {f.get("entity") for f in notes if f.get("entity") not in inside or f.get("attribute") in ("place", "holder")} | {act[1] for act in acts(first, False)}
    broken = {e.get(k) for e in broke if isinstance(e, dict) for k in ("target", "to")}
    into = [(e.get("target"), e.get("to")) for es in at.values() for e in es if isinstance(e, dict) and e.get("verb") == "put_down"]
    while more := {box for thing, box in [*inside.items(), *into] if thing in broken and box in inside} - broken:
        broken |= more
    any_thing = any(f.get("entity") is None or (f.get("entity") in people and f.get("attribute") == "holder") for f in notes)
    had, out = [act[:2] for act in acts(first, True)], set()
    for act in acts(second, True):
        if act[:2] in had:
            had.remove(act[:2])
        elif act[0] == "open" and (act[2], act[1]) in shut:
            continue
        elif act[1] not in about and not (any_thing and act[0] not in ("open", "close") and act[1] not in broken):
            out.add(act[1])
    return sorted(out, key=str)


def happens(event: dict[str, Any], thing: str | None, place: str | None) -> str | None:
    """The sentence of a change whose doer is one of ``DOERS``; None when the thing has no name. ``place``: the name of its ``to``. The
    verbs told by what they change alone (``burn``, ``injure`` and the like) need none."""
    verb, by = event.get("verb"), "someone out of frame" if event.get("actor") == UNKNOWN else None
    if not thing:
        return None
    if verb in ("open", "close"):
        return f"{by} {verb}s {thing}" if by else f"{thing} {verb}s with nobody in the scene touching it"
    if verb == "pick_up":
        return f"{by} takes {thing} away" if by else f"{thing} is carried off"
    if verb == "put_down":
        at = f" at {place}" if place else ""
        return f"{by} puts down {thing}{at}" if by else f"{thing} comes to rest{at}"
    if verb == "hand_over" and place:
        return f"{by} gives {thing} to {place}" if by else f"{thing} comes into the hands of {place}"
    return None


def told(event: dict[str, Any]) -> str | None:
    """The event in the words of its ``action``, or None: none given, or it names an ID, which is never printed."""
    words = _words(event.get(ACTION)).rstrip(".")
    return words if words and not _ID_LIKE.search(words) else None


# --- the engine's rules (``rc3_state_v2``) ----------------------------------------------------------------------------------

_GOES = ("move", "cross", "enter", "appear", "exit", "disappear")


def anyone(state: dict[str, Any]) -> bool:
    return any(c.get(DOORWAY) for c in state["characters"].values())


def not_there(state: dict[str, Any], person: dict[str, Any], opening: Any, beside: bool) -> str | None:
    """Why somebody cannot stand in that doorway, or None."""
    if not person.get("present"):
        return "is not present"
    if not beside:
        return f"is in {person.get('zone')}, which is not beside it"
    if (state["openings"].get(opening) or {}).get("position", "closed") == "closed":
        return "it is closed"
    return None


def leave(before: dict[str, Any], after: dict[str, Any], event: dict[str, Any]) -> None:
    """Take out of a doorway whoever ``event`` took out of it: they went somewhere, or the door was shut. Changes ``after``."""
    for who, c in after["characters"].items():
        opening = c.get(DOORWAY)
        if not opening:
            continue
        was = before["characters"].get(who) or {}
        shut = [((s["openings"].get(opening) or {}).get("position", "closed")) == "closed" for s in (before, after)]
        if (event.get("actor") == who and event.get("verb") in _GOES) or was.get("zone") != c.get("zone") \
                or not c.get("present") or shut == [False, True]:
            c.pop(DOORWAY)


# --- an injury somebody has as the scene starts ----------------------------------------------------------------------------


def injured_here(shots: list[Any], people: Any) -> dict[Any, list[dict[str, Any]]]:
    """``{person: [event, ...]}``: the ``injure`` events of this scene that hurt each person."""
    out: dict[Any, list[dict[str, Any]]] = {}
    for shot in shots:
        for e in shot.get("events") or [] if isinstance(shot, dict) else []:
            if isinstance(e, dict) and e.get("verb") == "injure":
                out.setdefault(e.get("target") if e.get("target") in people else e.get("actor"), []).append(e)
    return out


def tells(event: dict[str, Any], part: dict[str, Any], key: Any) -> bool:
    """Whether an ``injure`` event tells of the injury ``part``, as far as code can see: in the same words, or from the same paragraph."""
    return key({"text": _words(event.get("detail")).rstrip(".") or "injured"}) == key({"text": _words(part.get("text")).rstrip(".")}) \
        or not set(_refs(event.get("source_refs"))).isdisjoint(_refs(part.get(TOLD_IN)))


def injury_may_change(before: list[Any], after: list[Any], unproven: set[str], key: Any, was: list[Any], now: list[Any]) -> bool:
    """Whether a repair changed of a person's conditions only injuries nothing proved (``unproven``, by ``key``): each written with the
    paragraphs that tell of it, or told by an ``injure`` event instead (``was``, ``now``: those that hurt them in the two replies): one the
    repair added, or one that told of it already. Never only gone, and never made a condition of another kind, which would need no proof."""
    gone = list({key(p): p for p in before if p not in after}.values())
    come = [p for p in after if p not in before]
    more = max(0, len([e for e in now if e not in was]) - len([e for e in was if e not in now]))  # one only reworded is not one more
    old = [[p for p in gone if tells(e, p, key)] for e in now if e in was]
    more += min(len([x for x in old if x]), len({key(p) for x in old for p in x}))  # two events may tell of one injury, and one of two
    return all(key(p) in unproven for p in gone) and 0 <= len(gone) - len(come) <= more \
        and all(p.get("kind") == "physical" and p.get(TOLD_IN) for p in come)


# --- fire -------------------------------------------------------------------------------------------------------------------

SAID = "said"  # in a fire's mark: what the place's own condition told of it
_FIRE = re.compile(r"\b(?:fires?|flames?|ablaze|alight|aflame|afire|burns?|burning|blazing|smou?ldering)\b"
                   r"|불타|불길|불꽃|불[이에]?\s*(?:\S+\s+)?(?:붙|나|났|난|타|탄|탔)|화염|타오르|타고\s*있", re.IGNORECASE)
_NO_FIRE = re.compile(r"\b(?:not|no|never|without)\b|\b(?:is|are|was|were|went|goes|gone|put|now)\s+out\b(?!\s+of)|꺼[졌진져]|않|없", re.IGNORECASE)
_VERB = re.compile(r"\b(?:is|are|was|were|has|have)\b", re.IGNORECASE)
_BESIDE = re.compile(r"\s(?:near|beside|by|next\s+to|close\s+to|behind|under|above|below|opposite|against)\s", re.IGNORECASE)


def _clauses(text: Any) -> list[str]:
    """The words clause by clause; "and" parts two of them only where each has a verb of its own."""
    out: list[str] = []
    for part in re.split(r"\s*[;,.]\s*", _words(text)):
        both = re.split(r"\s+and\s+", part)
        out += both if len(both) > 1 and all(_VERB.search(x) for x in both) else [part]
    return [x for x in out if x]


def _tells_fire(text: Any) -> bool:
    return any(_FIRE.search(x) and not _NO_FIRE.search(x) for x in _clauses(text))


def _apart_from_fire(text: Any, about: Any = None) -> tuple[str, list[str]]:
    """``(what else the words tell, the clauses that tell of a fire)``; only the clauses ``about`` holds for are taken out, and the
    words are as they were when there is none."""
    parts = _clauses(text)
    hot = [x for x in parts if _tells_fire(x) and (about is None or about(x))]
    return (", ".join(x for x in parts if x not in hot), hot) if hot else (_words(text).rstrip("."), [])


def _named(clause: str, state: dict[str, Any], zones: dict[str, Any], key: str) -> bool:
    """Whether the words name that thing or part of the place: by the last word of its id, or of its description or label, as a whole
    word (Korean: with what is joined on behind it), and not only as what something else is beside."""
    said = (state["props"][key].get("description") if key in state["props"] else (zones.get(key) or {}).get("label")) or ""
    heads = {_BESIDE.split(_words(re.split(r"[,.;(]", str(said))[0]).lower())[0].split(" ")[-1], re.split(r"[_\W]+", key.lower())[-1]}
    text = _BESIDE.split(clause.lower())[0]
    return any(len(h) > 1 and re.search(rf"(?<!\w){re.escape(h)}" + (r"(?:e?s)?(?![a-z0-9_])" if h.isascii() else ""), text) for h in heads)


def _told_fire(mark: dict[str, Any], where: str | None = None) -> str:
    at = f" at {where}" if where else ""
    return _with_detail(f"burning{at}" if mark["burning"] else f"burned{at}, the fire there is out" if at else "burned, the fire is out",
                        mark.get("detail"))


def _tell_fire(state: dict[str, Any], key: str, zones: dict[str, Any]) -> None:
    """Write what burns, and what has burned, into the condition of the thing, or of the place with each of its parts."""
    fires = state[FIRES]
    if key in state["props"]:
        base, told_ = fires[key]["base"], _told_fire(fires[key])
        state["props"][key]["condition"] = "; ".join(x for x in (base, told_ if told_ not in base else "") if x)
        return
    said = [_told_fire(fires[PLACE])] if "burning" in fires[PLACE] else []
    for zone, mark in fires.items():
        if zone in zones:
            label = _words((zones[zone] or {}).get("label")).rstrip(".")
            said.append(_told_fire(mark, label if label and not _ID_LIKE.search(label) else "one part of it"))
    base = fires[PLACE]["base"]
    state["place"]["condition"] = "; ".join(x for x in (base, *(t for t in said if t not in base)) if x)


def fires_at_start(state: dict[str, Any], burning: list[str], zones: dict[str, Any]) -> list[tuple[str, Any, str]]:
    """Give ``state`` its fires: what the entry's list ``burning`` names, and nothing else. Words never make a fire (candles burn on a
    table, a sunset is ablaze). Where they tell of a listed one they go to its own mark, so nothing goes on telling of it when it is
    out: all a listed thing's condition says of fire, and what the place's says of a listed fire by name (of several at once: of none
    of them, for the words would outlive the first that goes out). ``(rule, id, message)`` for
    each id that is nothing here, and for each condition that tells of a fire the list does not have: its words are kept."""
    found: list[tuple[str, Any, str]] = []
    props, marks = state["props"], {}
    for key in burning:
        if key in props or key in zones or key == PLACE:
            marks[key] = {"burning": True, "detail": "", "base": ""}
        else:
            found.append(("FIRE_UNKNOWN", key, f"{key!r} is said to burn and is nothing in this scene"))
    for pid, prop in props.items():
        if pid in marks:
            base, hot = _apart_from_fire(prop.get("condition"))
            marks[pid].update(base=base, detail=", ".join(hot))
        elif _tells_fire(prop.get("condition")):
            found.append(("FIRE_NOT_LISTED", pid, f"{pid}: its condition says {prop['condition']!r}, and it is not listed as burning: not taken as a fire"))
    words = state["place"].get("condition")

    def of(clause: str) -> list[str]:
        return [k for k in marks if k != PLACE and _named(clause, state, zones, k)] or [k for k in marks if k == PLACE]
    base, hot = _apart_from_fire(words, of)
    for clause in hot:
        for key in (whose := of(clause)):
            marks[key][SAID] = [*marks[key].get(SAID, []), clause]
            if len(whose) == 1:
                marks[key]["detail"] = marks[key]["detail"] or clause
    if _tells_fire(base):
        found.append(("FIRE_NOT_LISTED", None, f"the place's condition says {base!r}, which is of none of the listed fires: not taken as a fire"))
    marks[PLACE] = {**marks.get(PLACE, {}), "base": base}
    state[FIRES] = marks
    for key in marks:
        if key in props or (key == PLACE and (hot or any(k not in props and "burning" in m for k, m in marks.items()))):
            _tell_fire(state, key, zones)
    return found


def fire(state: dict[str, Any], verb: str, target: Any, detail: Any, zones: dict[str, Any], zone_of: Any) -> list[tuple[str, str]]:
    """``burn`` or ``extinguish`` on a thing, a zone or (None) the whole place, for that one alone. Returns ``(rule, message)``s:
    ``NOT_BURNING`` (nothing is changed) or, recorded only, what still burns there and which words went, or still tell of a fire.
    ``zone_of``: a thing's zone."""
    fires, key = state[FIRES], PLACE if target is None else target
    lit = [k for k, m in fires.items() if m.get("burning")]
    if verb == "extinguish" and key not in lit:
        name = "the whole place (target null)" if key == PLACE else key
        return [(NOT_BURNING, f"extinguish {name}: nothing says it is on fire" + (f"; what burns is {', '.join(sorted(lit))}" if lit else "")
                             + ". Name the very thing or part of the place whose fire goes out, and list it in entry.burning when it burns "
                               "as the scene starts")]
    thing = key in state["props"]
    mark = fires.setdefault(key, {"base": (state["props"][key].get("condition") or "") if thing else ""})
    mark.update(burning=verb == "burn", detail=_words(detail).rstrip("."))
    gone_with_it = mark.pop(SAID, [])
    _tell_fire(state, key, zones)
    still = [k for k in lit if k != key and (key == PLACE or (k in state["props"] and zone_of(k) == key))]
    if verb == "burn":
        return []
    out = [("FIRE_STILL_BURNING", f"the fire at {key} is out; {', '.join(sorted(still))} there still burns, no event puts it out")] if still and not thing else []
    left = fires[PLACE]["base"]
    if gone_with_it:
        out.append(("FIRE_WORDS_GONE", f"the fire at {key} is out, and with it what the place's condition said of it: {'; '.join(gone_with_it)!r}"))
    return out + ([("FIRE_WORDS_LEFT", f"the fire at {key} is out, and the place's condition still says {left!r}")] if _tells_fire(left) else [])


def changed(state: dict[str, Any], key: Any, zones: dict[str, Any]) -> None:
    """After another change wrote the condition of a thing or of the place: what burns there still burns."""
    key = key if key in state["props"] else PLACE
    if key in state.get(FIRES, {}):
        state[FIRES][key]["base"] = (state["props"][key] if key in state["props"] else state["place"]).get("condition") or ""
        _tell_fire(state, key, zones)


def alight(state: dict[str, Any], zones: dict[str, Any]) -> list[str]:
    """What burns and is in this scene: its things, its zones, the whole place."""
    return sorted(k for k, m in state.get(FIRES, {}).items() if m.get("burning") and (k == PLACE or k in state["props"] or k in zones))


def carry_fires(before: dict[str, Any], now: dict[str, Any], zones: dict[str, Any]) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """A scene that runs on from ``before``: what burned at its end still burns, though this entry does not list it, and what was put
    out there stays told. ``(kept, begun)``, each ``(id, message)``: ``begun`` is on fire here with nothing that lit it (``unlit``)."""
    if FIRES not in before or FIRES not in now:
        return [], []
    kept, begun, burns = [], [], alight(now, zones)
    for key, was in before[FIRES].items():
        if "burning" not in was or not (key == PLACE or key in now["props"] or key in zones) or key in burns:
            continue
        mine = now[FIRES].get(key) or {"base": _apart_from_fire(now["props"][key].get("condition"))[0] if key in now["props"] else ""}
        now[FIRES][key] = {**mine, "burning": was["burning"], "detail": was.get("detail") or ""}
        _tell_fire(now, key, zones)
        if was["burning"]:
            kept.append((key, f"{key} was left burning and still burns, the entry does not list it"))
    for key in burns:
        if not (before[FIRES].get(key) or {}).get("burning") and (key == PLACE or key in zones or key in before["props"]):
            begun.append((key, f"{key} burns as the scene starts and did not when the scene before ended"))
    return kept, begun


def unlit(before: dict[str, Any], now: dict[str, Any], key: str, zones: dict[str, Any]) -> None:
    """Take back a fire the entry has begun with no event: as the scene before left it."""
    was = before[FIRES].get(key) or {}
    if "burning" in was:
        now[FIRES][key].update(burning=False, detail=was.get("detail") or "")
        _tell_fire(now, key, zones)
        return
    base = now[FIRES][key]["base"]
    if key == PLACE:
        now[FIRES][PLACE] = {"base": base}
    else:
        now[FIRES].pop(key)
    if key in now["props"]:
        now["props"][key]["condition"] = base
    else:
        _tell_fire(now, PLACE, zones)


# --- a note against the state -----------------------------------------------------------------------------------------------

_OWN_START = re.compile(r"(?:(?:is|now|still|already|then|he|she|they)\s+)*$", re.IGNORECASE)
# what may follow a posture; not "lies to him", "runs a hand", "standing lamp"
_OWN_END = re.compile(r"\s*(?!on\s+by\b)(?:$|[,.;…]|(?:on|in|at|by|beside|near|next|under|against|with|behind|among|between|down|up|upright|still|there|motionless|alone"
                      r"|facing|before|across|inside|outside|over)\b)", re.IGNORECASE)
_KO_END = re.compile(r"[가-힣]{0,2}(?:\s*(?:있|채)[가-힣]*)?\s*[.…]?$")
_KO_SOMEBODY = re.compile(r"[가-힣](?:이|가|은|는)\s")


def _posture(note: str, others: list[str]) -> tuple[str | None, bool]:
    """``(the one posture the note tells, whether it is surely its own person's)`` by the readers the app has. None when it tells
    none, two, or a negated one. Surely: the note begins with it, or, in Korean, ends with it and names nobody else as its subject."""
    from app.core import rc3_scene_entry, rc3_step45_consistency

    found, sure = set(), True
    for posture, pattern in rc3_scene_entry._SAID:
        for m in pattern.finditer(note):
            head, tail = note[:m.start()], note[m.end():]
            if any(name in head or tail.lstrip().startswith(name) for name in others) or re.search(r"\bto\s+$", head, re.I) \
                    or rc3_step45_consistency._negated_before(note, m.start()) or rc3_step45_consistency._negated_after_ko(note, m.end()):
                return None, False
            found.add(posture)
            sure = sure and bool(_KO_END.match(tail) and not _KO_SOMEBODY.search(head) if re.search("[가-힣]", m.group())
                                 else _OWN_START.match(head) and _OWN_END.match(tail))
    return (next(iter(found)), sure) if len(found) == 1 else (None, False)


# How a body can be that no event here brings about: borne by somebody or something, or crouched. Words, and so never all of them: a note
# with none of these is asked about like any other.
_OTHER_POSTURE = re.compile(r"\b(?:carried(?!\s+on(?:\s*(?:$|[,.;])|\s+\w+ing\b))|cradled|piggybacks?|(?:held|lifted|hoisted|picked)\s+(?:up|aloft|upside|off)|suspended|dangl(?:es|ing)|hang(?:s|ing)|hung"
                            r"|float(?:s|ing)|hover(?:s|ing)|crouch(?:es|ed|ing)?|squat(?:s|ted|ting)?|on\s+all\s+fours|crawl(?:s|ed|ing)?)\b"
                            r"|(?<![가-힣])(?:안겨|안긴|업혀|업힌|매달려|매달린|웅크리|웅크려|웅크린|쪼그리|쪼그려|쪼그린|기어(?:가|간|오|온|서))", re.IGNORECASE)


def _beyond_events(note: str) -> bool:
    """Whether the note tells one of those and no posture an event brings about, whoever's it is."""
    from app.core import rc3_scene_entry

    return bool(_OTHER_POSTURE.search(note)) and not any(pattern.search(note) for _, pattern in rc3_scene_entry._SAID)


def _posture_of(state: dict[str, Any], who: Any) -> str | None:
    from app.core import rc3_scene_entry

    return rc3_scene_entry._STAGED.get(str((state["characters"].get(who) or {}).get("posture")))


def _recorded(state: dict[str, Any], who: Any, attribute: str) -> Any:
    """What the state has for that fact of that person, thing, opening or part of the place; None when it has nothing."""
    if who in state["characters"]:
        person = state["characters"][who]
        keys = {"place": ("zone", DOORWAY), "presence": ("present",), "posture": ("posture",), "condition": ("conditions",)}.get(attribute)
        if attribute == "holder":
            return sorted(k for k, p in state["props"].items() if p.get("holder") == who)
        return {k: person.get(k) for k in keys or ("present", "zone", "posture") if person.get(k) is not None}
    if who in state["props"]:
        thing = state["props"][who]
        if attribute == "holder" and thing.get(UNPLACED) == TAKEN:
            return {UNPLACED: TAKEN}
        keys = {"place": ("zone", "holder", "contained_in"), "holder": ("holder",), "condition": ("condition",)}.get(attribute)
        return {k: thing.get(k) for k in keys or ("zone", "holder", "contained_in", "condition") if thing.get(k)}
    if who in state["openings"]:
        return {k: v for k, v in state["openings"][who].items() if k in ("position", "blockedBy")}
    return {"condition": state["place"].get("condition")} if attribute == "condition" else None


def against_state(shot: dict[str, Any], start: dict[str, Any], end: dict[str, Any]) -> list[dict[str, Any]]:
    """``{rule, who, attribute, message, evidence}`` for each note the recorded state does not hold. The state is as it was, whatever
    the note says. ``NOTE_AGAINST_STATE``, held for a person: the reply itself says that the note makes a recorded fact untrue, of
    whomever and whenever; or it surely tells another posture than the recorded one. ``NOTE_WITHOUT_FIELD``, held as well: it makes a
    posture untrue and tells one no event brings about ("carried"); or it makes a person's place untrue and says the text leaves that
    place open (``why``: "unclear"). Somebody who is there always has one zone, so asked again the model could only choose again; whether
    the choice will do, or they are not there at all, a person sees. Of a thing the model is asked: "taken by nobody knows whom" can be
    written. ``NOTE_UNVERIFIED``, recorded: it tells a posture of somebody who is away, or perhaps another posture, or something of a
    thing that no event of its shot touches. A note is read against the picture its ``timing`` is of."""
    out: list[dict[str, Any]] = []
    touched = {e.get(k) for e in shot.get("events") or [] if isinstance(e, dict) for k in ("target", "to")}
    for n, note in enumerate(shot.get(NOT_STAGED) or []):
        timing, replaces, what, who = note.get(TIMING), note.get(REPLACES), note["what"], note.get("entity_id")
        state = end if timing == DURING else start
        person = state["characters"].get(who)
        said, sure, rule, attribute = None, False, None, replaces or "state"
        left_open = replaces == "place" and person is not None and note.get("why") == UNCLEAR
        if person is not None:
            said, sure = _posture(what, [c["name"] for k, c in state["characters"].items() if k != who and c.get("name")])
        if replaces:
            holds = replaces == "posture" and said and said == _posture_of(state, who)
            nowhere = replaces == "place" and who in state["props"] and not _recorded(state, who, "place")  # its place is recorded as not known
            nowhere = nowhere or replaces == "holder" and _taken(state, who, what)
            beyond = left_open or replaces == "posture" and person is not None and _beyond_events(what)
            rule = None if holds or nowhere else NO_FIELD if beyond else AGAINST_STATE
        elif timing not in (BEFORE, UNDER_WAY, DURING):
            continue
        elif person is not None:
            attribute = "posture"
            if said and not person.get("present"):
                rule = "NOTE_UNVERIFIED"
            elif said and _posture_of(state, who) and said != _posture_of(state, who):
                rule = AGAINST_STATE if sure else "NOTE_UNVERIFIED"
        elif (who in state["props"] or who in state["openings"]) and who not in touched:
            rule = "NOTE_UNVERIFIED"
        if rule:
            recorded = _recorded(state, who, attribute)
            answer = "The text leaves the place open and no field here says so, so a person decides" if left_open else \
                "No posture here says it, so a person decides" if rule == NO_FIELD else \
                "A note changes nothing: write the change as an event or a field, with its source"
            if rule == AGAINST_STATE and attribute in ("place", "holder", "condition"):
                answer += (f'. When the text does not tell who did it, that event\'s actor is "{UNKNOWN}"; when no person did, "{NOBODY}"; '
                           "never somebody the text does not say it of")
            out.append({"rule": rule, "who": who, "attribute": attribute, "evidence": {
                "staged": what, "recorded": recorded, "note": n, "at": timing, **({"posture": said} if said else {})},
                "message": f"{who or 'the place'} {attribute}: the note says {what!r}, the scene records {recorded!r}. {answer}"})
    return out


def _taken(state: dict[str, Any], who: Any, note: str, lost: Any = None) -> bool:
    """Whether the state has the thing as taken by nobody knows whom and the note leaves that open: it names no person or several. Of one
    that names a single person ("in Mina's hand") that is no record. ``lost``: who had it before, and so is not the one who has it now.
    Only whole names are known: "her hand" names nobody here."""
    names = {c["name"] for k, c in state["characters"].items() if k != lost and c.get("name") and c["name"] in note}
    return (state["props"].get(who) or {}).get(UNPLACED) == TAKEN and len([n for n in names if not any(n != m and n in m for m in names)]) != 1


def _all(state: dict[str, Any], attribute: str) -> dict[Any, Any]:
    return {k: _recorded(state, k, attribute) for k in (*state["characters"], *state["props"], *state["openings"], None)}


def unanswered(first: dict[str, Any], result: dict[str, Any], shot_ids: list[Any]) -> tuple[list[str], list[dict[str, Any]]]:
    """``(why the repair does not settle what a note told against the state, what each settled note told and what is recorded now)``.
    ``first``, ``result``: the two evaluations. The evaluated repair must have the posture the note told, or another value than the
    one the note made untrue, in the picture the note is of; of a note that names nobody, another value for anybody. That nobody knows who took
    a thing answers a note about its holder unless the note names the one who has it (``_taken``). A note that is
    only gone, or put otherwise, is no answer, also where an event of its shot might already say it: that is not known here, so the
    first reply stays, and is held. Nor is it known whether a change is the one the text tells: the note is kept beside whatever
    changed. A note no event could say (``NOTE_WITHOUT_FIELD``) was not asked about, so nothing answers it: the repair has it word for word."""
    why, told_ = [], []

    def same(f: dict[str, Any]) -> tuple[Any, ...]:
        return f.get("shot"), f.get("entity"), (f.get("evidence") or {}).get("staged"), (f.get("evidence") or {}).get("at")
    still = [same(f) for f in result.get("findings") or [] if f.get("rule") == NO_FIELD]
    walks = [(list(x.get("states") or []), ends(x)) for x in (first, result)]
    for f in first.get("findings") or []:
        if f.get("rule") == NO_FIELD:
            if same(f) in still:
                still.remove(same(f))
            else:
                why.append(f"{f.get('shot')}: the note {same(f)[2]!r} about {f.get('entity')} is for a person to decide, and the repair does not keep it")
        if f.get("rule") != AGAINST_STATE:
            continue
        i, had = shot_ids.index(f.get("shot")) if f.get("shot") in shot_ids else -1, f.get("evidence") or {}
        who, attribute = f.get("entity"), str(f.get("attribute"))
        during, now, ok = had.get("at") == DURING, None, False
        if 0 <= i < min(len(w[0]) for w in walks):
            was, is_ = ((last[i] if during else states[i]) for states, last in walks)
            known = who in was["characters"] or who in was["props"] or who in was["openings"]
            had_all, all_ = ({who: _recorded(was, who, attribute)}, {who: _recorded(is_, who, attribute)}) if known else (_all(was, attribute), _all(is_, attribute))
            now = {k or PLACE: v for k, v in all_.items() if v != had_all.get(k)}
            if had.get("posture") and attribute == "posture":
                ok = _posture_of(is_, who) == had["posture"]
            else:
                ok = bool(now)
            if attribute == "holder":  # taken by nobody knows whom is an answer to a note that leaves it open; no longer taken is none
                ok = any(_taken(is_, k, str(had.get("staged") or ""), was["props"][k].get("holder")) if v == {UNPLACED: TAKEN} and k in was["props"]
                         else v != {} or had_all.get(k) != {UNPLACED: TAKEN} for k, v in now.items() if known or k not in is_["characters"])
            if attribute == "posture":  # on their feet because they left: that tells nothing of how they were
                ok = ok and ((((is_.get("prov") or {}).get(f"c:{who}:posture") or {}).get("evidence") or {}).get("verb") != "exit")
        if ok:
            told_.append({"shot": f.get("shot"), "entity": who, "attribute": attribute, "note": had.get("staged"), "now": now})
        else:
            why.append(f"{f.get('shot')}: the note {had.get('staged')!r} speaks against {who or 'the place'} {attribute}, and the repair does not change it")
    return why, told_


def was_asked(scene: dict[str, Any]) -> bool:
    """Whether this staging was asked when each action happens and who is in a doorway: it then always has ``burning``. Without it
    an action has no time of its own, and that nobody is in a doorway says nothing."""
    return isinstance((scene.get("entry") or {}).get(BURNING), list)

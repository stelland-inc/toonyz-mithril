"""Spatial ownership, stage 4A: where Direction and the staging place people and doors differently, as questions for a person
(``rc4_position_review_enabled``, off everywhere and in no profile).

**A question** is one thing ``rc4_intent_mismatch`` found different, told once for all the pictures in a row it is different in
(the end of a shot and the start of the next are two pictures of one moment). It is asked only where Direction wrote its
positions as data (stage 3): read out of sentences, 5 of 8 differences on a new script were none. Each question carries what
Direction says and its sentence, what the staging has, how the scene is just before and after, and the script's own lines.
Nothing is suggested: neither side is the right one by itself.

**One cause, one question** (``_grouped``). Differences that come from one thing are asked together: how one picture is framed, the same
two sides swapped again in a later shot, a door and who stands in it. Each keeps its own values and its own decision, and each still
holds the approval; ``group`` names the first of them. Nothing is left out. A question also carries what Direction says just before
and after (``said`` in ``nearby``), and ``outOfLine``, the side that differs there from both: a sign where to look, never who is right.

**What was not compared** (``unchecked``): both sides say something and it could not be decided, with why. Shown, and holds nothing.

**The options** are the values somebody already told: Direction, the staging, the staging just before or after. Every option
says where it comes from. Anything else is chosen from what the staging can record (``choices``), or told in the person's own
words, which are kept as written and read by nobody here.

**Out of the picture, not gone** (``outOfSight``, on a question of ``place``). Who Direction tells gone at the end of a shot and there in the
very next picture has only left the picture (``rc4_intent_mismatch``). Asked is where they are, never whether they are there, and only
where the staging has them stay; where it has them go too, it is listed under ``unchecked``. "Gone"
would have the staging take them out of a scene that goes on with them. Direction tells no place then, so every place but the staged
one may be corrected in the staging, and once it is there the question is settled,
also when the words of the shot are written again for another decision and still tell them gone.

**One place, one name.** A place Direction names is that spot of the staging where the name is one spot there: by staging's own link
(``rc4_position_names``), or by the place plan. It is then the same option as the staged one, and picking it corrects the staging too.
The page shows a spot by the story's name for it, else by the first words of the staging's description (``in_short``, laid over what is
sent to the page): what is compared, kept and sent to a model stays the whole description.

**A decision** (``decided``) is kept for good, ``directions/{d}/positionDecisions/{id}``; the latest one of each question also
stands on the Direction (``positionReview``), so that the approval and the page read both in one go. It says what is right and
which part is to be corrected, the staging or Direction's words. It corrects nothing and calls no model: that is stage 4B and
4C. It stands for the question it was given for: other words or another staged value there, and the question is open again.

**What holds the approval** (``refusal``): every question that is not settled, and every staged shot whose positions Direction
wrote but nobody can compare now (``unsure``: its words were edited, its staging is of other words, or it cannot be read). A question
is settled when nothing differs any more, or when a person says that both sides mean the same. No written reason lifts either. What
the staging could not record (``notes``) is shown and holds nothing; nor does a shot without the data or never staged.

Pure but for ``on`` (the setting): no store, no clock, no model call.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections.abc import Iterator
from typing import Any

from app.core import (
    rc3_first_picture,
    rc3_handoff_carry,
    rc3_scene_entry,
    rc3_step4_words,
    rc4_direction_positions,
    rc4_doorway_path,
    rc4_position_names,
)
from app.core import rc3_scene_graph as sg
from app.core import rc4_intent_mismatch as mismatch
from app.core import rc4_shot_agreement as agreement
from app.prompts.rc4_direction_positions import DEPTHS, SIDES

logger = logging.getLogger(__name__)

SCHEMA = "rc4.position_review.v1"
FIELD = "positionReview"  # on a Direction
DECISIONS = "positionDecisions"  # the collection under it
APPROVED = "positionsDigest"  # in a Direction's approval

IN_PICTURE, SIDE, DEPTH, PRESENT, PLACE, POSTURE, DOOR = (
    mismatch.IN_PICTURE, mismatch.SIDE, mismatch.DEPTH, mismatch.PRESENT, mismatch.PLACE, mismatch.POSTURE, mismatch.DOOR)
START, END = mismatch.START, mismatch.END
_VALUES = {IN_PICTURE: ("yes", "later", "no"), SIDE: SIDES, DEPTH: DEPTHS, PRESENT: ("yes", "no"),
           POSTURE: ("standing", "sitting", "kneeling", "lying", "fallen"), DOOR: ("open", "ajar", "closed")}
_OF_ONE_PICTURE = frozenset({IN_PICTURE, SIDE, DEPTH})  # these say how a picture is framed, not how the scene is

# --- what a person decides ---
VALUE, WORDS, SAME, LATER = "value", "words", "both_fit", "later"
STAGING, DIRECTION = "staging", "direction"  # the part to correct
OPEN, POSTPONED, OUTDATED, WAITING, SETTLED = "open", "postponed", "outdated", "waiting", "settled"
HOLDS = frozenset({OPEN, POSTPONED, OUTDATED, WAITING})

UNSURE = "positions_not_compared"
UNSURE_MESSAGE = ("The positions of {n} shot(s) can no longer be compared with the staging, because the words or the staging changed. "
                  "Undo the edit, or make the Direction again.")
REFUSED = "positions_open"
REFUSED_MESSAGE = "{n} question(s) about where people and doors are must be settled before the Direction is approved."

_DOOR_WORD = re.compile(r"문(?!제|득|자|서|장|화|의|양|명)|\b(?:door|hatch|gate)\w*\b", re.I)
_MOST_WORDS = 500


class PositionDecisionError(Exception):
    """Why a decision is not taken; nothing is written."""

    def __init__(self, code: str, message: str, status: int = 409):
        self.code, self.status = code, status
        super().__init__(message)

    def detail(self) -> dict[str, Any]:
        return {"code": self.code, "message": str(self), "errors": []}


def on(settings: Any = None) -> bool:
    if settings is None:
        from app.config import get_settings

        settings = get_settings()
    return bool(getattr(settings, "rc4_position_review_enabled", False))


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:24]


def said_names(run: dict[str, Any] | None) -> dict[str, str]:
    """What the story calls its people, to find them in Direction's sentences."""
    entities = ((run or {}).get("storyPack") or {}).get("entities") or []
    return {str(e["entity_id"]): str(e["display_name"]) for e in entities
            if isinstance(e, dict) and e.get("entity_id") and e.get("display_name")}


# --- one scene, read once ------------------------------------------------------------------------------------------------


class _Scene:
    """A staged scene: its shots, and the state at both ends of each."""

    def __init__(self, graph: dict[str, Any], said_names: dict[str, Any] | None = None):
        self.scene = sg._scene(graph)
        self.shots = self.scene.get("shots") or []
        self.ids = [str(s.get("shot_id")) for s in self.shots]
        starts = mismatch.walked(graph)
        self.states = {START: starts, END: [mismatch.walked(sg.up_to_shot(graph, i))[-1] for i in range(len(self.shots))]}
        self.zones, self.openings = sg._zones(self.scene), sg._openings(self.scene)
        self.names = {who: str(c.get("name") or "") for s in starts for who, c in (s.get("characters") or {}).items()}
        self.ways = {w.id: w for w in rc4_doorway_path.ways(self.openings)}
        self.said_names = said_names  # which of them Direction's own names are (``rc4_position_names``)

    def place(self, zone: Any, doorway: Any = None) -> dict[str, Any]:
        way = self.ways.get(doorway)
        return {"zone": zone, "doorway": doorway if way else None,
                "label": (way.name if way else None) or rc3_handoff_carry.described(self.zones, zone) or str(zone or "")}

    def staged(self, index: int, when: str, what: str, who: str) -> Any:
        """What the staging has there; None where it has nothing."""
        shot, state = self.shots[index], self.states[when][index]
        framed = next((i for i in shot.get("in_frame") or [] if str(i.get("entity_id")) == who), None)
        there = mismatch._present(state).get(who)
        if what == IN_PICTURE:
            return "no" if framed is None else "yes" if there else "later"
        if what == PRESENT:
            return "yes" if there else "no"
        if what in (SIDE, DEPTH):
            return (framed or {}).get("screen" if what == SIDE else "depth")
        if what == DOOR:
            return str((state.get("openings") or {}).get(who) or "") or None
        if there is None:
            return None
        return there.get("posture") if what == POSTURE else self.place(there["zone"], there.get(rc3_first_picture.DOORWAY))

    def beside(self, index: int, when: str, what: str) -> list[tuple[str, int, str]]:
        """The pictures next to this one in time, in this scene; for how a picture is framed, the first ones of other shots."""
        order = [(i, w) for i in range(len(self.shots)) for w in ((START,) if what in _OF_ONE_PICTURE else (START, END))]
        at = order.index((index, when))
        return [(name, *order[k]) for name, k in (("before", at - 1), ("after", at + 1)) if 0 <= k < len(order)]


def _spots(said: str, plan: dict[str, Any] | None, scene: _Scene) -> list[str]:
    """The spots of the staging a room name of Direction's is, by the place plan, else by what staging said of the name."""
    if plan is not None:
        return [z for z, room in plan["rooms"].items() if room == said and z in scene.zones]
    return list(((scene.said_names or {}).get(rc4_position_names.ROOMS) or {}).get(said) or [])


def _directed(data: dict[str, Any], scene: _Scene, when: str, what: str, who: str) -> Any:
    """Direction's own value, in the words the staging uses for its own."""
    if what == DOOR:
        return mismatch._told_doors(data[when]["doors"], scene.openings, data["plan"], scene.said_names).get(who)
    p = next((p for p in data[when]["people"] if p["who"] == who), None)
    if p is None:
        return None
    if what == IN_PICTURE:
        return {"partly": "yes"}.get(p["seen"], p["seen"])
    if what == PRESENT:
        return "yes" if p["here"] else "no"
    if what in (SIDE, DEPTH):
        return p["side" if what == SIDE else "depth"]
    if what == POSTURE:
        said = str(p["posture"]).lower()
        return said if said in _VALUES[POSTURE] else next(
            (v for v in _VALUES[POSTURE] if rc3_scene_entry._STAGED.get(v) == rc3_scene_entry._STAGED.get(said)), said)
    way = mismatch._way(p["doorway"], scene.openings, data["plan"], scene.said_names) if p["doorway"] else None
    if p["place"] and not p["doorway"] and len(spots := _spots(p["place"], data["plan"], scene)) == 1:
        return scene.place(spots[0])
    # A room of several spots, or one nobody tied to the staging, is told by its name until somebody picks the spot.
    said = p["doorway"] or p["place"]
    room = said
    if data["plan"] and said:  # there it is an ID of the place plan, which nobody is shown
        room = (data["plan"].get("doors" if p["doorway"] else "names") or {}).get(said) or said.replace("_", " ")
    return {"zone": None, "doorway": way.id if way else None, "label": way.name if way and way.name else str(room or "")}


def _same(what: str, a: Any, b: Any) -> bool:
    if what != PLACE or not a or not b:
        return a == b
    if a["doorway"] or b["doorway"]:
        return a["doorway"] == b["doorway"] and (a["doorway"] is not None)
    return a["zone"] == b["zone"] and a["label"] == b["label"]


def _sentences(shot: dict[str, Any], when: str, what: str, who: str, people: dict[str, dict[str, Any]]) -> list[str]:
    """Direction's sentences about it, else all it wrote of that picture."""
    fields = ("exit_state",) if when == END else ("entry_state", "composition") if what in _OF_ONE_PICTURE else ("entry_state",)
    whole = [str(shot.get(f) or "").strip() for f in fields]
    parts = [s.strip() for text in whole for s in re.split(r"(?<=[.!?。])\s+", text) if s.strip()]
    about = [s for s in parts if (_DOOR_WORD.search(s) if what == DOOR else who in mismatch._names(s, people))]
    return about or [t for t in whole if t][:1]


def _script_lines(run: dict[str, Any] | None, shots: list[dict[str, Any]], what: str, who: str,
                  people: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """The script's lines of those shots, as they are; ``names``: whether a line speaks of who is asked about."""
    scenes = ((run or {}).get("script") or {}).get("scenes") or []
    beats = {b.get("beat_id"): b for s in scenes if isinstance(s, dict) for b in s.get("beats") or [] if isinstance(b, dict)}
    out = []
    for beat_id in dict.fromkeys(b for s in shots for b in s.get("primary_beat_ids") or []):
        beat = beats.get(beat_id) or {}
        if text := str(beat.get("text") or "").strip():
            names = bool(_DOOR_WORD.search(text)) if what == DOOR else \
                who in (beat.get("actor_refs") or []) or who in mismatch._names(text, people)
            out.append({"beatId": beat_id, "text": text, "names": names})
    return out


# --- the questions --------------------------------------------------------------------------------------------------------


def _options(question: dict[str, Any]) -> list[dict[str, Any]]:
    """Each value told by somebody, with who told it."""
    what, out = question["what"], []

    def add(value: Any, source: str) -> None:
        if value is None or value == "" or (what == PLACE and not value["label"]):
            return
        if what == DOOR and value == "moving":  # on its way is no state a picture can start from: it is ajar there
            value = "ajar"
        same = next((o for o in out if _same(what, o["value"], value)), None)
        if same is None:
            out.append({"id": _digest([what, value])[:12], "value": value, "from": [source]})
        elif source not in same["from"]:
            same["from"].append(source)

    add(question["direction"]["value"], "direction")
    add(question["staging"]["value"], "staging")
    if what not in _OF_ONE_PICTURE:
        for near in question["nearby"]:
            add(near["value"], near["at"])
    return out


def _choices(what: str, scene: _Scene) -> list[Any]:
    """Everything the staging can record of this kind in this scene."""
    if what != PLACE:
        return list(_VALUES[what])
    return [scene.place(z) for z in scene.zones] + [scene.place(None, w.id) for w in scene.ways.values() if w.door]


def _data(doc: dict[str, Any], shot_id: str) -> dict[str, Any] | None:
    return rc4_direction_positions.of_shot(doc, shot_id)


def _out_of_line(question: dict[str, Any]) -> str | None:
    """The side that stands alone against what both have just before and just after; None where neither or both do, or where one of the
    two pictures is not there to tell. Who is in the picture, and how near, is chosen anew for every picture: there it means nothing."""
    what, told, staged = question["what"], question["direction"]["value"], question["staging"]["value"]
    if what in (IN_PICTURE, DEPTH) or {n["at"] for n in question["nearby"]} != {"before", "after"}:
        return None

    def both(value: Any) -> bool:
        return value is not None and all(n[key] is not None and _same(what, n[key], value)
                                         for n in question["nearby"] for key in ("said", "value"))
    return DIRECTION if both(staged) else STAGING if both(told) else None


def _question(doc: dict[str, Any], run: dict[str, Any] | None, scene: _Scene, moments: list[tuple[int, str]],
              what: str, who: str, names: dict[str, str], why: str | None = None) -> dict[str, Any]:
    index, when = moments[0]
    shot_ids = [scene.ids[i] for i, _ in moments]
    shots = [rc3_step4_words.shot_of(doc, s) for s in dict.fromkeys(shot_ids)]
    people = agreement.people_of(doc, shot_ids[0], names, scene.names)
    data = _data(doc, shot_ids[0]) or {}
    out_of_sight = why == mismatch.OUT_OF_SIGHT
    told, staged = None if out_of_sight else _directed(data, scene, when, what, who), scene.staged(index, when, what, who)

    def near(at: str, i: int, w: str) -> dict[str, Any]:
        beside = _data(doc, scene.ids[i])
        return {"at": at, "shotId": scene.ids[i], "when": w, "value": scene.staged(i, w, what, who),
                "said": _directed(beside, scene, w, what, who) if beside else None}
    nearby = []
    for at, i, w in scene.beside(index, when, what):
        if at == "after" and (i, w) in moments:  # after the last picture it is about
            continue
        nearby.append(near(at, i, w))
    if len(moments) > 1:
        i, w = moments[-1]
        nearby += [near(at, k, x) for at, k, x in scene.beside(i, w, what) if at == "after"]
    out = {
        "id": _digest([shot_ids[0], when, what, who]), "sceneId": str(shots[0].get("scene_id") or ""), "shotId": shot_ids[0],
        "when": when, "what": what, "who": who, "category": "conflict",
        "label": (scene.ways[who].name if who in scene.ways else "") if what == DOOR else "",  # a person is named by the page
        "moments": [{"shotId": s, "when": w} for s, (_, w) in zip(shot_ids, moments, strict=True)],
        "direction": {"value": told, "words": _sentences(shots[0], when, what, who, people)},
        "staging": {"value": staged}, "nearby": nearby, "script": _script_lines(run, shots, what, who, people),
        **({"outOfSight": True} if out_of_sight else {}),
    }
    out["outOfLine"] = _out_of_line(out)
    out["options"] = [{**o, "targets": targets(out, VALUE, o["value"])} for o in _options(out)]
    out["choices"] = _choices(what, scene)
    out["basis"] = _digest([told, staged, [[s.get("shot_id"), rc4_direction_positions.words_digest(s)] for s in shots],
                            out["moments"]])
    return out


def _grouped(asked: list[dict[str, Any]], doors: dict[str, set[str]]) -> None:
    """Give each question the ``group`` it is asked in: the ID of its first one. ``doors``: the doorways each place question is about.
    One rule after the other, and a question a rule has put into a group is in no other rule's: two rules that share one question
    would join things that have nothing to do with each other."""
    first = {q["id"]: q["id"] for q in asked}

    def root(k: str) -> str:
        while first[k] != k:
            k = first[k]
        return k

    def at_once(a: dict[str, Any], b: dict[str, Any]) -> bool:
        return (a["shotId"], a["when"]) == (b["shotId"], b["when"])

    def sides(a: dict[str, Any], b: dict[str, Any]) -> bool:  # people who stand the other way round
        return at_once(a, b) and a["what"] == b["what"] == SIDE

    def door(a: dict[str, Any], b: dict[str, Any]) -> bool:  # a door, and who is in it
        return at_once(a, b) and a["what"] == PLACE and b["what"] == DOOR and b["who"] in doors.get(a["id"], set())

    def person(a: dict[str, Any], b: dict[str, Any]) -> bool:  # not there, so not in the picture
        kinds = {a["what"], b["what"]}
        return at_once(a, b) and a["who"] == b["who"] and (kinds <= _OF_ONE_PICTURE or kinds == {IN_PICTURE, PRESENT})

    def join(one: list[dict[str, Any]], other: list[dict[str, Any]]) -> None:
        if root(one[0]["id"]) != root(other[0]["id"]):
            first[root(other[0]["id"])] = root(one[0]["id"])

    def groups() -> list[list[dict[str, Any]]]:
        out: dict[str, list[dict[str, Any]]] = {}
        for q in asked:
            out.setdefault(root(q["id"]), []).append(q)
        return list(out.values())

    def swapped(group: list[dict[str, Any]]) -> Any:  # who stands on whose side
        return {(q["sceneId"], q["who"], q["direction"]["value"], q["staging"]["value"]) for q in group}

    def pairs(of: list[list[dict[str, Any]]]) -> Iterator[tuple[list[dict[str, Any]], list[dict[str, Any]]]]:
        return ((a, b) for k, a in enumerate(of) for b in of[k + 1:])
    for a, b in pairs([[q] for q in asked]):
        if sides(a[0], b[0]):
            join(a, b)
    for a, b in pairs([g for g in groups() if all(q["what"] == SIDE for q in g)]):  # the same swap in a later picture
        if swapped(a) == swapped(b):
            join(a, b)
    for rule in (door, person):
        for a, b in pairs([g for g in groups() if len(g) == 1]):
            if rule(a[0], b[0]) or rule(b[0], a[0]):
                join(a, b)
    for q in asked:
        q["group"] = root(q["id"])


def _called(data: dict[str, Any], when: str, what: str, who: str, said: str | None) -> str:
    """The name nobody could tie to the staging, as a person reads it: a door of the place plan by its name there, and a doorway with
    the room it is told from, which is then not compared either."""
    plan = data["plan"] or {}
    if what == DOOR:
        return (plan.get("doors") or {}).get(who) or who
    p = next((p for p in data[when]["people"] if p["who"] == who), None) or {}
    if what == PLACE and not p.get("doorway"):  # its own word, also where that is one spot of the staging
        room = p.get("place") or ""
        said = (plan.get("names") or {}).get(room) or (room.replace("_", " ") if plan else room)
    room = p.get("place") if p.get("doorway") else None
    return ", ".join(x for x in (said, (plan.get("names") or {}).get(room) or room) if x)


#: what of Direction's own data was set aside when it was kept, and leaves something of somebody or of a door untold
_SET_ASIDE = frozenset({rc4_direction_positions.TWICE, rc4_direction_positions.NOT_THERE, rc4_direction_positions.SHUT_DOOR, rc4_direction_positions.NO_VALUE,
                        rc4_direction_positions.UNKNOWN_ROOM, rc4_direction_positions.UNKNOWN_DOOR})
SET_ASIDE = "set_aside"


def _put_aside(scene: _Scene, doc: dict[str, Any]) -> list[dict[str, Any]]:
    """Of whom or of which door something Direction wrote as data was not used, for it contradicts itself or means nothing here."""
    out: dict[tuple[str, str], dict[str, Any]] = {}
    for d in (doc.get(rc4_direction_positions.KEY) or {}).get("dropped") or []:
        shot_id, of = str(d.get("shot")), str(d.get("of"))
        data = _data(doc, shot_id) if shot_id in scene.ids and d.get("why") in _SET_ASIDE else None
        if not data:
            continue
        person = any(p["who"] == of for when in (START, END) for p in data[when]["people"])
        entry = out.setdefault((PRESENT if person else DOOR, of), {
            "sceneId": str(scene.scene.get("scene_id") or ""), "what": PRESENT if person else DOOR, "why": SET_ASIDE, "name": "", "who": [of] if person else [],
            "said": None, "label": "" if person else ((data["plan"] or {}).get("doors") or {}).get(of) or of, "staging": None, "shots": []})
        if shot_id not in entry["shots"]:
            entry["shots"].append(shot_id)
    return list(out.values())


def _unchecked(scene: _Scene, found: dict[str, list[dict[str, Any]] | None], doc: dict[str, Any]) -> list[dict[str, Any]]:
    """What both sides speak of and nobody could decide, once for each thing: a name that is tied to nothing here is told once
    for all it is said of."""
    out: dict[tuple[Any, ...], dict[str, Any]] = {}
    for i, shot_id in enumerate(scene.ids):
        data = _data(doc, shot_id)
        for f in found.get(shot_id) or [] if data else []:
            if f["status"] != mismatch.UNKNOWN or f.get("why") not in mismatch.OPEN_ENDS:
                continue
            what, who, when = f["what"], str(f["who"]), f["when"]
            told = _directed(data, scene, when, what, who)
            said = (told or {}).get("label") if what == PLACE else told
            by_name = f["why"] == mismatch.NAME
            name = _called(data, when, what, who, said) if by_name else ""
            staged = scene.staged(i, when, what, who) if not by_name else None
            staged = staged["label"] if isinstance(staged, dict) else staged
            key = (what, f["why"], name) if by_name else (what, f["why"], who, said, staged)
            entry = out.setdefault(key, {
                "sceneId": str(scene.scene.get("scene_id") or ""), "what": what, "why": f["why"], "name": name, "who": [], "said": said,
                "label": scene.ways[who].name if what == DOOR and who in scene.ways else "", "staging": staged, "shots": []})
            if what != DOOR and who not in entry["who"]:
                entry["who"].append(who)
            if shot_id not in entry["shots"]:
                entry["shots"].append(shot_id)
    return list(out.values())


def _notes(shot_id: str, shot: dict[str, Any]) -> list[dict[str, Any]]:
    """What the staging says it could not record: shown beside its shot, never a question and never a reason to stop."""
    return [{"shotId": shot_id, "who": x.get("entity_id"), "text": str(x.get("what") or "")}
            for x in shot.get(rc3_first_picture.NOT_STAGED) or [] if isinstance(x, dict) and x.get("what")]


def questions(doc: dict[str, Any], run: dict[str, Any] | None = None) -> dict[str, Any]:
    """``{questions, unchecked, notes, compared: [shot], notCompared: [shot], unsure: [shot]}`` of a Direction, in its order. A shot without
    data of its words or without staging anybody can read is not compared: that is said. ``unsure``: those of them that have both
    the data and a staging, so that a difference may be hidden there."""
    names = said_names(run)
    out: dict[str, Any] = {"questions": [], "unchecked": [], "notes": [], "compared": [], "notCompared": [], "unsure": []}
    ids = [str(s.get("shot_id") or "") for s in (doc.get("direction") or {}).get("shots") or []]
    seen: set[str] = set()
    compared: set[str] = set()
    for shot_id in ids:
        graph = sg._current_graph_with(doc, shot_id)
        if graph is None or shot_id in seen:
            continue
        staged = sg._scene(graph).get("shots") or []
        seen |= {str(s.get("shot_id")) for s in staged}
        out["notes"] += [n for s in staged for n in _notes(str(s.get("shot_id")), s)]
        if not any(rc4_direction_positions.of_shot(doc, str(s.get("shot_id"))) for s in staged):
            continue
        try:
            scene = _Scene(graph, rc4_position_names.of_graph(doc, graph))
            found = {s: mismatch.of_shot(doc, s, names) for s in scene.ids if rc4_direction_positions.of_shot(doc, s)}
        except Exception:  # noqa: BLE001 - every reader of this scene goes without it too (``rc4_staging_versions``)
            logger.warning("[RC4-POSITIONS] a staged scene could not be read to compare it with Direction", exc_info=True)
            continue
        compared |= {s for s, facts in found.items() if facts is not None}
        runs: list[tuple[str, str, Any, Any, list[tuple[int, str]], str | None]] = []  # one difference, in pictures in a row
        for i, own in enumerate(scene.ids):
            data = rc4_direction_positions.of_shot(doc, own)
            for when in (START, END):
                for f in found.get(own) or []:
                    if f["when"] != when or f["status"] != mismatch.DIFFER or data is None:
                        continue
                    what, who = f["what"], str(f["who"])
                    told, staged = _directed(data, scene, when, what, who), scene.staged(i, when, what, who)
                    last = (i, START) if when == END else (i - 1, END)
                    same = None if what in _OF_ONE_PICTURE else next(
                        (r for r in runs if r[:2] == (what, who) and r[4][-1] == last and _same(what, r[2], told)
                         and _same(what, r[3], staged)), None)
                    if same:
                        same[4].append((i, when))
                    else:
                        runs.append((what, who, told, staged, [(i, when)], f.get("why")))
        asked = [_question(doc, run, scene, moments, what, who, names, why) for what, who, _, _, moments, why in runs]
        _grouped(asked, {q["id"]: {v["doorway"] for v in (q["direction"]["value"], q["staging"]["value"]) if v and v["doorway"]}
                         for q in asked if q["what"] == PLACE})
        out["questions"] += asked
        out["unchecked"] += _unchecked(scene, found, doc) + _put_aside(scene, doc)
    for shot_id in ids:
        out["compared" if shot_id in compared else "notCompared"].append(shot_id)
    kept = doc.get(rc4_direction_positions.KEY) or {}
    told = set(kept.get("shots") or {}) if kept.get("schema") == rc4_direction_positions.SCHEMA else set()
    staged_once = {str(s.get("shot_id")) for e in (doc.get("sceneGraphs") or {}).values() if (e or {}).get("graph") and not e.get("error")
                   for s in sg._scene(e["graph"]).get("shots") or []}
    out["unsure"] = [s for s in out["notCompared"] if s in told and s in staged_once]
    order = {s: k for k, s in enumerate(ids)}
    out["questions"].sort(key=lambda q: (order.get(q["shotId"], len(ids)), q["when"] == END))
    return out


# --- the decisions ----------------------------------------------------------------------------------------------------------


def _tips(doc: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    kept = (doc or {}).get(FIELD) or {}
    return dict(kept.get("decisions") or {}) if kept.get("schema") == SCHEMA else {}


def state_of(question: dict[str, Any], tip: dict[str, Any] | None) -> str:
    if tip is None:
        return OPEN
    if question.get("outOfSight") and (tip["choice"], tip["target"], tip["what"]) == (VALUE, STAGING, PLACE) and \
            _same(PLACE, tip["value"], question["staging"]["value"]):
        return SETTLED  # the staging has the place that was picked; Direction tells none, so nothing else can end the question
    if tip["basis"] != question["basis"]:
        return OUTDATED
    return {LATER: POSTPONED, SAME: SETTLED}.get(tip["choice"], WAITING)


def review(doc: dict[str, Any], run: dict[str, Any] | None = None) -> dict[str, Any]:
    """What the page shows: the questions with their latest decision, what is noted, and the decisions whose question is gone."""
    found, tips = questions(doc, run), _tips(doc)
    asked = []
    for q in found["questions"]:
        tip = tips.get(q["id"])
        state = state_of(q, tip)
        asked.append({**q, "state": state, "holds": state in HOLDS, "decision": tip})
    here = {q["id"] for q in asked}
    return {**found, "schema": SCHEMA, "directionDigest": doc.get("directionDigest"), "questions": asked,
            "holding": len({q["group"] for q in asked if q["holds"]}), "closed": [{"id": k, **t} for k, t in tips.items() if k not in here and t["choice"] != LATER]}


# --- how a place is called on the page --------------------------------------------------------------------------------------

_LONG = 60  # a description up to this long is shown whole, as is one whose first words are no shorter
# Where what follows only describes it. A comma between two adjectives ("the dim, rounded interior") is no such place.
_CUT = re.compile(r"[;(]|, (?=(?:with|where|which|beyond|in|at|on|under|beside|near|by|just|directly|facing|filled|up|off|through|hung|a little) )"
                  r"|(?: covered| filled| lined| furnished)? (?:with|where|beyond) ", re.IGNORECASE)


def _called_here(doc: dict[str, Any], graph: dict[str, Any]) -> dict[tuple[str, str], tuple[str, bool]]:
    """``{(zone, its description): (what the page calls it, whether that is the story's name)}`` for the spots of one scene that are not shown by their description: by the
    name Direction has for that one spot, else by its first words. No two spots are ever called the same."""
    scene = _Scene(graph, rc4_position_names.of_graph(doc, graph))
    names: dict[str, list[str]] = {}
    for shot_id in scene.ids:
        data = _data(doc, shot_id)
        for p in [p for when in (START, END) for p in data[when]["people"]] if data else []:
            if p["place"] and len(spots := _spots(p["place"], data["plan"], scene)) == 1:
                name = (data["plan"]["names"].get(p["place"]) if data["plan"] else p["place"]) or ""
                if name and name not in names.setdefault(spots[0], []):
                    names[spots[0]].append(name)
    whole = {z: scene.place(z)["label"] for z in scene.zones}
    short = {}
    for z, text in whole.items():
        first = _CUT.split(text, maxsplit=1)[0].strip()
        short[z] = " / ".join(names[z]) if names.get(z) else first if len(text) > _LONG >= len(first) else text
    said = [s.casefold() for s in short.values()]
    return {(z, whole[z]): (s, z in names) for z, s in short.items() if s and s != whole[z] and said.count(s.casefold()) == 1}


def in_short(review: dict[str, Any], doc: dict[str, Any]) -> dict[str, Any]:
    """A copy of what is sent to the page, with ``shown`` on every place that has a shorter name, and ``named`` where the story calls it so.
    A name holds in its own scene only: another scene may stage more of that room. Nothing is read back from it."""
    called: dict[str, dict[tuple[str, str], tuple[str, bool]]] = {}
    for scene_id, entry in (doc.get("sceneGraphs") or {}).items():
        if not (entry or {}).get("graph") or entry.get("error"):
            continue
        try:
            called[scene_id] = _called_here(doc, entry["graph"])
        except Exception:  # noqa: BLE001 - a scene nobody can read has no questions; it is shown as it was written
            continue

    def walk(x: Any, scene_id: Any) -> Any:
        if isinstance(x, list):
            return [walk(i, scene_id) for i in x]
        if not isinstance(x, dict):
            return x
        scene_id = x.get("sceneId") or scene_id
        out = {k: walk(v, scene_id) for k, v in x.items()}
        if {"zone", "doorway", "label"} <= x.keys():
            name = None if x["doorway"] else called.get(scene_id, {}).get((x["zone"], x["label"]))
            return {**out, "shown": name[0], "named": name[1]} if name else out
        return out
    out = walk(review, None)
    for item in out.get("unchecked") or []:  # only told as text, so by the story's name or whole, never by first words
        if item["what"] == PLACE:
            names = {text: name for (_, text), (name, story) in called.get(item["sceneId"], {}).items() if story}
            item.update({k: names.get(item[k], item[k]) for k in ("said", "staging")})
    return out


def refusal(doc: dict[str, Any]) -> tuple[str, str, list[str]] | None:
    """Why this Direction cannot be approved now: ``(code, message, the questions or shots)``, or None."""
    found = review(doc)
    held: dict[str, str] = {}  # one for each group, as the page counts them
    for q in found["questions"]:
        if q["holds"]:
            held.setdefault(q["group"], q["id"])
    if held:
        return REFUSED, REFUSED_MESSAGE.format(n=found["holding"]), list(held.values())
    if found["unsure"]:
        return UNSURE, UNSURE_MESSAGE.format(n=len(found["unsure"])), found["unsure"]
    return None


def targets(question: dict[str, Any], choice: str, value: Any = None) -> list[str]:
    """Which part may be corrected for this answer, the usual one first. Where the staging already has the value only
    Direction's words are wrong; where neither has it the words come first, since the staging follows them."""
    if choice == WORDS:
        return [STAGING, DIRECTION]
    if choice != VALUE:
        return []
    if question.get("outOfSight"):  # Direction tells that they went, not where: only where they were is told otherwise by it
        return [DIRECTION] if _same(question["what"], value, question["staging"]["value"]) else [STAGING, DIRECTION]
    if _same(question["what"], value, question["direction"]["value"]):
        return [STAGING, DIRECTION]
    return [DIRECTION]


def _picked(question: dict[str, Any], value: Any) -> Any:
    """The chosen value as the question itself writes it."""
    known = [o["value"] for o in question["options"]] + question["choices"]
    if question["what"] == PLACE and isinstance(value, dict):
        keys = ("zone", "doorway", "label")
        return next((k for k in known if all(k[x] == value.get(x) for x in keys)), None)
    return next((k for k in known if k == value), None)


def digest_of(tips: dict[str, dict[str, Any]]) -> str | None:
    """Names every decision that counts now, each by its own ID: an answer changed and changed back is another one. What is only
    put off decides nothing."""
    said = {k: t["decisionId"] for k, t in tips.items() if t["choice"] != LATER}
    return _digest(said) if said else None


def decided(doc: dict[str, Any], *, item: str, basis: str, direction_digest: str, choice: str, value: Any = None,
            words: str = "", target: str | None = None, supersedes: str | None = None, decision_id: str, by: dict[str, Any],
            at: str, run: dict[str, Any] | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    """``(the decision to keep, the Direction's fields to write)``, or ``PositionDecisionError``."""
    if doc.get("directionDigest") != direction_digest:
        raise PositionDecisionError("direction_changed", "The Direction changed since it was loaded.")
    tips = _tips(doc)
    question = next((q for q in questions(doc, run)["questions"] if q["id"] == item), None)
    if question is None or question["basis"] != basis:
        raise PositionDecisionError("question_changed", "This question changed since it was loaded. Look at it again.")
    if (tips.get(item) or {}).get("decisionId") != supersedes:
        raise PositionDecisionError("decision_changed", "Somebody answered this question since it was loaded. Look at it again.")
    words = words.strip()
    if choice == VALUE:
        value = _picked(question, value)
        if value is None:
            raise PositionDecisionError("no_such_value", "Choose one of the values listed.", 422)
    elif choice in (WORDS, SAME, LATER):
        value = None
    else:
        raise PositionDecisionError("no_such_choice", "Choose one of the answers listed.", 422)
    if choice == WORDS and not words:
        raise PositionDecisionError("words_needed", "Write what is right.", 422)
    if len(words) > _MOST_WORDS:
        raise PositionDecisionError("words_too_long", f"Keep it under {_MOST_WORDS} characters.", 422)
    may = targets(question, choice, value)
    if (may and target not in may) or (not may and target is not None):
        raise PositionDecisionError("no_such_target", "That part does not need correcting for this answer.", 422)
    tip = {"decisionId": decision_id, "basis": basis, "choice": choice, "value": value, "words": words, "target": target,
           "at": at, "by": by, "what": question["what"], "who": question["who"], "when": question["when"],
           "shotId": question["shotId"], "sceneId": question["sceneId"]}
    kept = {**tip, "schema": SCHEMA, "questionId": item, "supersedes": supersedes, "directionDigest": direction_digest,
            "question": {k: v for k, v in question.items() if k != "choices"}}
    tips[item] = tip
    return kept, {FIELD: {"schema": SCHEMA, "decisions": tips, "digest": digest_of(tips)}}


# --- the approval -------------------------------------------------------------------------------------------------------------


def approved_digest(doc: dict[str, Any] | None) -> str | None:
    """What of the decisions an approval names, and is compared with later."""
    kept = (doc or {}).get(FIELD) or {}
    return kept.get("digest") if kept.get("schema") == SCHEMA else None


def approval_stands(doc: dict[str, Any] | None) -> bool:
    """Whether nothing was decided since the approval. Only stored values are compared, whatever the switch: the page, which
    does not know it, says the same, and a Direction nobody answered a question of has neither value."""
    return ((doc or {}).get("approval") or {}).get(APPROVED) == approved_digest(doc)

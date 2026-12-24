"""Where the Direction's words and staging put people and doors differently, for a person to read (spatial ownership, stage 1).

The words are read only to compare: nothing here decides which side is right, changes a value or is read by a later step. The
readers are the ones the app has already (``rc4_shot_agreement`` who is in the picture and on which side,
``rc4_doorway_words`` doors, thresholds and rooms, ``rc3_scene_entry`` postures). Staging is taken as it is stored, before
``rc4_shot_agreement`` puts the words over it.

Each fact is ``agree``, ``differ`` or ``unknown``. ``unknown``: the words do not say it, or say it in a way that is not read
for sure (two people may be meant, two doors, two states). It is never counted as agreement. The end of a shot is its own end
(``up_to_shot``). Not compared: which way somebody faces, what they hold, how two people stand to each other, and who has
left by the end.

A Direction that wrote its positions as data (``rc4_direction_positions``, stage 3) is compared by those, not by its sentences: whose
they are, when and where need not be guessed. What the data leaves empty is ``unknown``; the sentences are then not asked
instead. Three kinds are compared only so: ``present`` (in the scene at all), ``depth`` and the room by the place plan's IDs.

Pure: no I/O, no settings, no model call.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from app.core import (
    rc3_first_picture,
    rc3_handoff_carry,
    rc3_scene_entry,
    rc3_step4_words,
    rc4_direction_positions,
    rc4_doorway_path,
    rc4_shot_agreement,
)
from app.core import rc3_scene_graph as sg
from app.core import rc3_step45_consistency as gate
from app.core import rc4_doorway_words as words
from app.prompts.rc4_direction_positions import DEPTHS, SIDES

SCHEMA = "rc4.intent_mismatch.v1"
AGREE, DIFFER, UNKNOWN = "agree", "differ", "unknown"
IN_PICTURE, SIDE, PLACE, POSTURE, DOOR = "in_picture", "screen_side", "place", "posture", "door"
PRESENT, DEPTH = "present", "depth"  # compared only where Direction wrote its positions as data
WORDS, DATA = "words", "data"
START, END = "start", "end"

_SENTENCE = re.compile(r"[.;!?。\n]+")
_THRESHOLD = re.compile(r"문턱|문지방|\b(?:threshold|doorway|doorstep)\b", re.I)
_PAUSES = re.compile(r"멈춰\s*(?:서|선)(?:\s*있)?")  # "멈춰 서 있는 얼굴": stops, sitting or not
_OUT_OF_A_THING = re.compile(r"(?:침대|이불|의자|소파|품|화면|프레임|가방|주머니)\s*(?:밖|바깥)(?:으로|에)?|\bout\s+of\s+(?:the\s+)?(?:bed|frame|shot|view)\b", re.I)
# the door is on its way as the picture is taken: closed a moment before and open a moment after, or the other way round, so
# either state fits, and nobody is through it yet
_DOOR_MOVES = re.compile(
    r"문[^.。,]{0,24}?(?:(?:열|닫)(?:며|면서|(?:으)?려(?=고\s|는|\s*(?:하|한|했))|던|고\s*있(?!는\s*채))|(?:열리|닫히)(?:며|면서|려(?=고\s|는|\s*(?:하|한|했))|던|기\s*(?:직전|시작)|는\s*(?:순간|중)|고\s*있)|"
    r"(?:여|닫)는\s*(?:순간|중))|(?:열리|닫히)(?:던|기\s*직전의?)\s*(?:[가-힣]+\s*){0,4}?문|"
    r"\b(?:opening|closing)\s+(?:[\w'’-]+\s+){0,3}?door\b|\bdoor\s+(?:(?:is|was)\s+)?(?:opening|closing|swinging|about\s+to)\b|"
    r"\b(?:push|pull|swing|slid|eas)\w*ing\s+(?:[\w'’-]+\s+){0,3}?door\s+(?:open|shut|closed)\b", re.I)
#: postures the Direction names and staging has no word for
_NO_STAGED_WORD = {"leaning": re.compile(r"(?<![가-힣])(?:몸을\s*)?기(?:대|댄)(?!하|한|했)|\blean(?:s|ing|t|ed)?\s+(?:back|against|on)\b", re.I)}
# "화면 오른쪽에서 왼쪽 하늘을 향해 손을 뻗는": a way across the picture names two sides, and she is on one of them
_ACROSS = re.compile(r"(?:왼|오른|좌|우)(?:쪽|측|편)에서\s*(?:화면\s*)?(?:왼|오른|좌|우)(?:쪽|측|편)(?!에)|"
                     r"\bfrom\s+(?:the\s+)?(?:left|right)\b[^.,;]{0,24}\bto\s+(?:the\s+)?(?:left|right)\b", re.I)
# "복도 쪽으로 천천히 몸을 돌린다": turned that way, not there
_TURNED_TO = re.compile(r"(?:[가-힣]+\s+)?[가-힣]+(?:으로|로|쪽을|를|을)\s*(?:[가-힣]+\s+){0,2}?(?:몸|고개|시선|얼굴|상체|눈길)(?:을|를)?\s*(?:돌|향)|"
                        r"\bturn(?:s|ed|ing)?\s+(?:[\w'’-]+\s+){0,2}?(?:to|toward|towards|back)\b[^.,;]*", re.I)
_LOOKED_AT = re.compile(r"(?:의\s*(?:[가-힣]+\s*){1,2})?(?:을|를|쪽을)?\s*(?:[가-힣]+\s+){0,2}?(?:올려다|내려다|바라|쳐다|돌아|훑어|노려|쏘아|응시)")
_SUBJECT = re.compile(r"(?:이|가|은|는|도)(?=[\s,])")
_AND = re.compile(r"\s*(?:와|과|이랑|랑|하고|and)\s*(?:[가-힣]+\s+)?")
_OF_THEM = re.compile(r"(?:는|은|린|운|선|진)\s+(?:채\s+)?(?:(?!채)[가-힣]+\s+){0,2}$")  # "서 있는 [어린] 미나"


def _fact(what: str, when: str, status: str, said: Any = None, staged: Any = None, who: str | None = None,
          text: str | None = None) -> dict[str, Any]:
    return {"what": what, "when": when, "status": status, "who": who, "direction": said, "staging": staged, "words": text}


def _names(text: str, people: dict[str, dict[str, Any]]) -> set[str]:
    return {who for _start, _end, who in rc4_shot_agreement.mentions(text, people)}


def _sentence(text: str, people: dict[str, dict[str, Any]], who: str) -> str:
    """The first sentence that names them, else the whole text."""
    return next((s.strip() for s in re.split(r"(?<=[.!?。])\s+", text) if who in _names(s, people)), text.strip())


def _pictures(shot: dict[str, Any], staged: dict[str, Any], state: dict[str, Any],
              people: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Who is in the first picture, and on which side of it."""
    _, changes, gone = rc4_shot_agreement._frame_of(shot, staged, state, people)
    placed = rc4_shot_agreement.placed(shot, rc4_shot_agreement._settled(rc4_shot_agreement._all_words(shot), people))
    sides = {i.get("entity_id"): i.get("screen") for i in staged.get("in_frame") or []}
    text = f"{shot.get('entry_state') or ''} {shot.get('composition') or ''}"
    opens = str(shot.get("entry_state") or "")
    composition = str(shot.get("composition") or opens)
    out, told = [], set()
    for who in gone:
        out.append(_fact(IN_PICTURE, START, DIFFER, "in the picture", "not in the scene yet", who, _sentence(text, people, who)))
    for c in changes:
        who = c["who"]
        if c["what"] == "put_in":
            only_looked_at = who not in _names(composition, people) and all(
                _LOOKED_AT.match(opens, end) for _start, end, k in rc4_shot_agreement.mentions(opens, people) if k == who)
            out.append(_fact(IN_PICTURE, START, UNKNOWN if only_looked_at else DIFFER, "looked at" if only_looked_at else "in the picture",
                             "left out of the picture", who, _sentence(text, people, who)))
        elif c["what"] == "left_out":  # not named at all is not "should not be there"
            heard = who in _names(rc4_shot_agreement._all_words(shot), people)
            out.append(_fact(IN_PICTURE, START, DIFFER if heard else UNKNOWN, "only heard" if heard else "not named", "in the picture", who))
        elif c["from"].get("screen") != c["to"]["screen"]:
            side = placed[who]["screen"] if (placed.get(who) or {}).get("group") else c["to"]["screen"]
            words_of = _sentence(composition, people, who)
            status = AGREE if side == c["from"].get("screen") else UNKNOWN if _ACROSS.search(words_of) else DIFFER
            out.append(_fact(SIDE, START, status, side, c["from"].get("screen"), who, words_of))
        told.add(who)
    for who in sides:
        if who in people and who not in told and who not in _present(state) and who in _names(opens, people):
            out.append(_fact(IN_PICTURE, START, DIFFER, "in the picture", "comes in during the shot", who, _sentence(opens, people, who)))
            told.add(who)
    for who, side in sides.items():
        said = placed.get(str(who))
        if who in told:
            continue
        same = said and not said.get("group") and said["screen"] == side
        out.append(_fact(SIDE, START, AGREE if same else UNKNOWN, said["screen"] if said else None, side, str(who)))
    return out


def _whose(sentence: str, start: int, end: int, named: list[tuple[int, int, str]]) -> set[str]:
    """Whom a posture in a sentence is said of: the one it stands before ("서 있는 미나"), else the subject before it with
    those joined to it, else the only one the sentence names."""
    after = next((n for n in named if n[0] >= end), None)
    if after and re.search(r"[가-힣]", sentence[start:end]) and _OF_THEM.search(sentence[start:after[0]]):
        return {after[2]}
    before = [n for n in named if n[1] <= start]
    korean = [k for k, n in enumerate(before) if _SUBJECT.match(sentence, n[1])]
    if korean:
        k = korean[-1]
        who = {before[k][2]}
        while k and _AND.fullmatch(sentence[before[k - 1][1]:before[k][0]]):
            k -= 1
            who.add(before[k][2])
        return who
    if before and re.search(r"[a-z]", sentence[start:end], re.I):
        return {before[-1][2]}
    return {n[2] for n in named} if len({n[2] for n in named}) == 1 else set()


def _postures(text: str, state: dict[str, Any], people: dict[str, dict[str, Any]], when: str) -> list[dict[str, Any]]:
    said: dict[str, dict[str, str]] = {}
    for sentence in _SENTENCE.split(text):
        plain = _PAUSES.sub(lambda m: "·" * len(m.group(0)), sentence)
        named = rc4_shot_agreement.mentions(plain, people)
        for posture, pattern in (*rc3_scene_entry._SAID, *_NO_STAGED_WORD.items()):
            for m in pattern.finditer(plain):
                if gate._negated_after_ko(plain, m.end()) or gate._negated_before(plain, m.start()):
                    continue
                for who in _whose(plain, m.start(), m.end(), named):
                    said.setdefault(who, {}).setdefault(posture, sentence.strip())
    out = []
    for who, c in _present(state).items():
        read, staged = said.get(who) or {}, c.get("posture")
        known = rc3_scene_entry._STAGED.get(str(staged))
        if len(read) != 1 or known is None or set(read) & set(_NO_STAGED_WORD):
            word = next((w for w in _NO_STAGED_WORD if w in read), None)
            out.append(_fact(POSTURE, when, UNKNOWN, word, staged, who, read.get(word) if word else None))
            continue
        posture, sentence = next(iter(read.items()))
        out.append(_fact(POSTURE, when, AGREE if posture == known else DIFFER, posture, staged, who, sentence))
    return out


def _present(state: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {k: c for k, c in (state.get("characters") or {}).items() if c.get("present", True) and c.get("zone")}


def _places(text: str, state: dict[str, Any], people: dict[str, dict[str, Any]], zones: dict[str, Any],
            openings: dict[str, Any], when: str) -> list[dict[str, Any]]:
    """On a threshold, outside, inside or in a room by the words, against the zone staging has them in."""
    said = [(w, where) for w, where in words.places(_TURNED_TO.sub(" ", _OUT_OF_A_THING.sub(" ", text)), people)
            if len(w) == 1 and where not in (words.BEYOND, words.BEYOND_FROM)]
    if not any(w.door for w in rc4_doorway_path.ways(openings)):
        said = [(w, where) for w, where in said if where not in (words.OUTSIDE, words.INSIDE)]  # of what? no door leads there
    # "미나 앞으로 복도 쪽의 준호가": either may be on the threshold, and one of them is told elsewhere
    placed = {who for w, _where in said for who in w}
    threshold = [w if len(w) == 1 else w - placed for w, _kinds in words.on_the_threshold(text, people)]
    threshold = [w for w in threshold if len(w) == 1]
    here = rc4_doorway_path.Doorways(ways=rc4_doorway_path.ways(openings), zones=zones, camera=None, states={}, staged={},
                                     said=[], threshold=threshold, places=said, widths={})
    out = []
    for who, c in _present(state).items():
        zone = c["zone"]
        about = rc3_handoff_carry.described(zones, zone) or str(zone)
        where = [place for w, place in said if who in w]
        elsewhere = [place for place, _zones in here._put_elsewhere(who, zone)]
        if any(who in w for w in threshold) and _DOOR_MOVES.search(text):
            status, read = UNKNOWN, None
        elif any(who in w for w in threshold):
            status, read = (AGREE if c.get(rc3_first_picture.DOORWAY) or _THRESHOLD.search(about) else DIFFER), "on the threshold"
        elif len(set(where)) == 1:
            status, read = (AGREE if not elsewhere else UNKNOWN if _DOOR_MOVES.search(text) else DIFFER), where[0]
        else:
            status, read = UNKNOWN, None
        out.append(_fact(PLACE, when, status, read, about, who, _sentence(text, people, who) if read else None))
    return out


def _doors(text: str, state: dict[str, Any], openings: dict[str, Any], when: str) -> list[dict[str, Any]]:
    ways = [w for w in rc4_doorway_path.ways(openings) if w.door]
    states = {k: str(v or "") for k, v in (state.get("openings") or {}).items()}
    said = words.between_rooms(words.said_doors(text), [w.name for w in ways])
    out = []
    for w in ways:
        mine = {d.state for d in said if words.means(d.kinds, w.name)}
        several = any(len([x for x in ways if words.means(d.kinds, x.name)]) > 1 for d in said if words.means(d.kinds, w.name))
        staged = states.get(w.id)
        if len(mine) != 1 or words.UNCLEAR in mine or several or not staged:
            out.append(_fact(DOOR, when, UNKNOWN, None, staged, w.id))
            continue
        read = next(iter(mine))
        same = (read == words.CLOSED) == (staged == "closed")
        out.append(_fact(DOOR, when, AGREE if same else UNKNOWN if _DOOR_MOVES.search(text) else DIFFER, read, staged, w.id, text.strip()))
    return out


# --- by Direction's own data (stage 3) -----------------------------------------------------------------------------------------


def _compared(what: str, when: str, said: Any, staged: Any, who: str) -> dict[str, Any]:
    return _fact(what, when, UNKNOWN if said is None or staged is None else AGREE if said == staged else DIFFER, said, staged, who)


def _apart(what: str, order: tuple[str, ...], said: Any, staged: Any, who: str) -> dict[str, Any]:
    """Two steps apart is another place in the picture; one step is not told apart: two people who hug are both in its center."""
    fact = _compared(what, START, said, staged, who)
    near = said in order and staged in order and abs(order.index(said) - order.index(staged)) == 1
    return {**fact, "status": UNKNOWN} if near else fact


def _there(p: dict[str, Any], when: str, states: dict[str, dict[str, Any]], zones: dict[str, Any]) -> dict[str, Any]:
    """On their way in at the start, or on their way out at the end, somebody may be called there or not; so may one whom
    staging has out in the corridor."""
    who, now, then = p["who"], _present(states[when]), _present(states[END if when == START else START])
    fact = _compared(PRESENT, when, p["here"], who in now, who)
    if fact["status"] != DIFFER:
        return fact
    if p["here"]:
        passing = who in then
    else:
        zone = now[who]["zone"]
        passing = (who in then and then[who]["zone"] != zone) or words.kind_of(rc3_handoff_carry.described(zones, zone) or "") == words.OUTSIDE
    return {**fact, "status": UNKNOWN} if passing else fact


def _seen(p: dict[str, Any], framed: dict[str, Any] | None, there: bool) -> dict[str, Any]:
    """``in_frame`` holds whoever is seen at any time of the shot; somebody in it who is not there yet comes in later, and of
    somebody already there it does not say from when on they are seen."""
    said = p["seen"]
    staged = "not in the picture" if framed is None else "in the picture" if there else "comes in during the shot"
    if said is None or (said == "later" and framed is not None and there):
        status = UNKNOWN
    elif said == "later":
        status = DIFFER if framed is None else AGREE
    elif said == "no":
        status = AGREE if framed is None else DIFFER
    else:
        status = AGREE if framed is not None and there else DIFFER
    return _fact(IN_PICTURE, START, status, said, staged, p["who"])


def _way(said: str, openings: dict[str, Any], plan: dict[str, Any] | None) -> Any:
    """The scene's opening a door of the data is: by its ID, else the only one its name can mean. Where staging names its
    openings by the plan too, a door of the plan it does not list is not one of those it lists."""
    ways = rc4_doorway_path.ways(openings)
    same = next((w for w in ways if w.id == said), None)
    planned = (plan or {}).get("doors") or {}
    if same or (said in planned and any(w.id in planned for w in ways)):
        return same
    name = planned.get(said) or said
    if words.is_window(None, name):
        return None
    kinds = words.kinds(name)
    could = [w for w in ways if w.door and words.means(kinds, w.name)]
    return could[0] if len(could) == 1 else None


def _told_doors(said: list[dict[str, Any]], openings: dict[str, Any], plan: dict[str, Any] | None) -> dict[str, str | None]:
    """Each door the data tells of, once, by its opening (by its own name where it is none of them): two names may be one door.
    None where they tell it differently, as for a door told twice (``rc4_direction_positions``)."""
    out: dict[str, str | None] = {}
    for d in said:
        way = _way(d["door"], openings, plan)
        name = way.id if way else d["door"]
        out[name] = d["state"] if out.get(name, d["state"]) == d["state"] else None
    return out


def _where(p: dict[str, Any], c: dict[str, Any], zones: dict[str, Any], openings: dict[str, Any], plan: dict[str, Any] | None,
           when: str, moving: set[str]) -> dict[str, Any]:
    zone, said = c["zone"], p["place"]
    about = rc3_handoff_carry.described(zones, zone) or str(zone)
    room = UNKNOWN
    if said is not None and plan is not None:
        here = plan["rooms"].get(str(zone))
        room = UNKNOWN if here is None else AGREE if here == said else DIFFER
    elif said is not None:
        kind = words.kind_of(said) or next(iter(words.rooms(said)), None)
        ways, own = rc4_doorway_path.ways(openings), words.kind_of(about)
        if kind and kind == own and kind not in (words.OUTSIDE, words.INSIDE):
            room = AGREE
        elif kind and any(w.door for w in ways) and words.OUTSIDE in (kind, own):
            # Without the plan only in and out of a door are two places for sure: a dining area is in the kitchen, and a
            # street and a corridor are both outside.
            read = rc4_doorway_path.Doorways(ways=ways, zones=zones, camera=None, states={}, staged={}, said=[],
                                             threshold=[], places=[(frozenset({p["who"]}), kind)], widths={})
            room = DIFFER if read._put_elsewhere(p["who"], zone) else UNKNOWN
    if p["doorway"] is None:
        return _fact(PLACE, when, room, said, about, p["who"])
    door, stands = _way(p["doorway"], openings, plan), c.get(rc3_first_picture.DOORWAY)
    told = f"in the doorway of {p['doorway']}" + (f", from {said}" if said else "")
    if (stands and door and stands == door.id) or (not stands and _THRESHOLD.search(about)):
        status = AGREE  # which of its two rooms somebody in a doorway is counted to is no difference
    else:
        status = UNKNOWN if door is None or door.id in moving else DIFFER
    return _fact(PLACE, when, status, told, about, p["who"])


def _by_data(data: dict[str, Any], staged: dict[str, Any], states: dict[str, dict[str, Any]], zones: dict[str, Any],
             openings: dict[str, Any]) -> list[dict[str, Any]]:
    out, framed, plan = [], {str(i.get("entity_id")): i for i in staged.get("in_frame") or []}, data["plan"]
    for who, i in framed.items():
        if who not in {p["who"] for p in data[START]["people"]} and who in (states[START].get("characters") or {}):
            out.append(_fact(IN_PICTURE, START, UNKNOWN, None, "in the picture", who))
    for when in (START, END):
        there, state = _present(states[when]), states[when]
        doors = _told_doors(data[when]["doors"], openings, plan)
        moving = {door for door, told in doors.items() if told == "moving"}
        for p in data[when]["people"]:
            who, c = p["who"], there.get(p["who"])
            if who not in (state.get("characters") or {}) and who not in framed:
                if p["here"]:  # staging does not know them at all
                    out.append(_fact(PRESENT, when, DIFFER, True, False, who))
                continue
            pictured = _seen(p, framed.get(who), c is not None) if when == START else None
            if pictured:
                out.append(pictured)
                if pictured["status"] == AGREE and p["seen"] in ("yes", "partly"):
                    i = framed[who]
                    out.append(_apart(SIDE, SIDES, p["side"], i.get("screen"), who))
                    out.append(_apart(DEPTH, DEPTHS, p["depth"], i.get("depth"), who))
            if not (pictured and pictured["status"] == DIFFER and c is None and p["here"]):  # told already
                out.append(_there(p, when, states, zones))
            if c is None or not p["here"]:
                continue
            out.append(_where(p, c, zones, openings, plan, when, moving))
            said = rc3_scene_entry._STAGED.get(str(p["posture"]).lower())  # its own words for another one are not read
            posture = _compared(POSTURE, when, said, rc3_scene_entry._STAGED.get(str(c.get("posture"))), who)
            out.append({**posture, "direction": p["posture"], "staging": c.get("posture")})
        now = state.get("openings") or {}
        ways = {w.id for w in rc4_doorway_path.ways(openings)}  # a window of the plan has a state too, and is no door
        for door, told in doors.items():
            is_now = str(now.get(door) or "") if door in ways else None
            # open and ajar are not told apart; a door on its way fits either
            status = AGREE if told == is_now else UNKNOWN if not is_now or told in (None, "moving") or "closed" not in (told, is_now) else DIFFER
            out.append(_fact(DOOR, when, status, told, is_now or None, door))
    return out


def walked(graph: dict[str, Any]) -> list[dict[str, Any]]:
    """The scene's states from the engine that owns the graph (``rc3_blocking._engine``): the readers' registry is filled in
    worker processes only, and the review page asks from the API."""
    from app.core import rc3_blocking

    return rc3_blocking._engine(graph)[1](graph)[0]


def of_shot(direction_doc: dict[str, Any], shot_id: str, said_names: dict[str, str] | None = None) -> list[dict[str, Any]] | None:
    """Every fact compared in one shot, by Direction's own data where the shot has it, else by its words; None where the
    shot has no words or no staging of its own."""
    shot = rc3_step4_words.shot_of(direction_doc, shot_id)
    graph = sg._current_graph_with(direction_doc, shot_id)
    if graph is None or not rc3_step4_words.has_words(shot):
        return None
    scene = sg._scene(graph)
    index = next((i for i, s in enumerate(scene.get("shots") or []) if str(s.get("shot_id")) == shot_id), None)
    if index is None:
        return None
    states = walked(sg.up_to_shot(graph, index))
    if data := rc4_direction_positions.of_shot(direction_doc, shot_id):
        return _by_data(data, scene["shots"][index], {START: states[index], END: states[index + 1]}, sg._zones(scene), sg._openings(scene))
    people = rc4_shot_agreement.people_of(direction_doc, shot_id, said_names)
    people = rc4_shot_agreement._settled(rc4_shot_agreement._all_words(shot), people)
    zones, openings = sg._zones(scene), sg._openings(scene)
    out = _pictures(shot, scene["shots"][index], states[index], people)
    for when, field, state in ((START, "entry_state", states[index]), (END, "exit_state", states[index + 1])):
        text = str(shot.get(field) or "")
        out += _places(text, state, people, zones, openings, when) + _postures(text, state, people, when)
        out += _doors(text, state, openings, when)
    seen = {i.get("entity_id") for i in scene["shots"][index].get("in_frame") or []}
    seen |= _names(rc4_shot_agreement._all_words(shot), people)
    return [f for f in out if f["what"] == DOOR or f["who"] in seen]


def report(direction_doc: dict[str, Any], said_names: dict[str, str] | None = None) -> dict[str, Any]:
    """``{schema, directionDigest, shots: {shot_id: facts}, unread: [shot_id], counts}`` in the Direction's order."""
    shots: dict[str, list[dict[str, Any]]] = {}
    unread: list[str] = []
    read = {}
    for shot in (direction_doc.get("direction") or {}).get("shots") or []:
        shot_id = str(shot.get("shot_id") or "")
        facts = of_shot(direction_doc, shot_id, said_names)
        if facts is None:
            unread.append(shot_id)
        else:
            shots[shot_id] = facts
            read[shot_id] = DATA if rc4_direction_positions.of_shot(direction_doc, shot_id) else WORDS
    return {"schema": SCHEMA, "directionDigest": direction_doc.get("directionDigest"), "shots": shots, "unread": unread, "readFrom": read,
            "counts": {"shots": len(shots), "shotsThatDiffer": sum(any(f["status"] == DIFFER for f in s) for s in shots.values()),
                       **Counter(f["status"] for s in shots.values() for f in s)}}

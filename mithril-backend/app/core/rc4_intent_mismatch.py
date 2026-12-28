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
instead. Three kinds are compared only so: ``present`` (in the scene at all), ``depth`` and the room by IDs, the place plan's or
those staging gave Direction's own names (``rc4_position_names``).

By the data, two values that differ can still be one moment: an action staging wrote as begun and not over in the first picture
(``timing`` "under_way", ``_begun``). How it was and how it becomes are then both true, of that person or door only. An action staging
does not time, or puts later in the shot, excuses nothing. ``why`` says what a fact rests on where that is not plain.

"Not there" can mean two things in Direction's data: gone from the scene, or only out of the picture (``_back_at_once``). The end of a
shot and the first picture of the next are one moment, so who is told gone in the one and there in the other has not left. Whether
they are there is then nothing to ask; that staging has them stay where they were is, as a difference of ``place``.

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
    rc4_position_names,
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
#: why a fact of the data is ``unknown``: one side says nothing; a step apart in the picture; a name nobody can tie to one place or
#: door of the staging; staging has them come or go through a door in the shot; staging does not say from when on they are seen; it
#: was written without the field; the door is moving and staging does not time it
NOT_TOLD, NEAR, NAME, PASSING, WHEN_SEEN, NO_FIELD, MOVING = "not_told", "near", "name", "passing", "when_seen", "no_field", "moving"
OWN_WORDS, TWICE = "own_words", "told_twice"  # a posture in other words than staging has; a door told open and shut at once
BEYOND = "outside"  # staging has them there, in a zone outside where the scene is played
WHICH_DOOR = "which_door"  # staging has them go through one of several doors and does not say which
HALF_TOLD = "half_told"  # where or how somebody is, without whether they are there
OUT_OF_SIGHT = "out_of_sight"  # told gone at the end of a shot, and there again in the next picture: ``_back_at_once``
#: why it is ``agree`` though the values differ: the action is under way; "fallen" says how somebody got down, not how they are there
UNDER_WAY, FALLEN = "under_way", "fallen"
#: both sides say something, and it could not be decided: what a person may have to look at themselves
OPEN_ENDS = frozenset({NEAR, NAME, PASSING, BEYOND, WHEN_SEEN, NO_FIELD, MOVING, OWN_WORDS, TWICE, WHICH_DOOR, HALF_TOLD, OUT_OF_SIGHT})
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
    if said is None or staged is None:
        return {**_fact(what, when, UNKNOWN, said, staged, who), "why": NOT_TOLD}
    return _fact(what, when, AGREE if said == staged else DIFFER, said, staged, who)


def _apart(what: str, order: tuple[str, ...], said: Any, staged: Any, who: str) -> dict[str, Any]:
    """Two steps apart is another place in the picture; one step is not told apart: two people who hug are both in its center."""
    fact = _compared(what, START, said, staged, who)
    near = said in order and staged in order and abs(order.index(said) - order.index(staged)) == 1
    return {**fact, "status": UNKNOWN, "why": NEAR} if near else fact


Begun = dict[tuple[str, str], set[Any]]
_POSTURE_OF = {"sit": "sitting", "stand": "standing", "lie": "lying", "fall": "fallen", rc3_first_picture.KNEEL: "kneeling"}
_THROUGH = frozenset({"enter", "exit", "cross", "appear", "disappear"})
_BY_A_DOOR = frozenset({"enter", "exit", "cross"})
#: postures somebody who fell may be in; on their feet is none of them
_DOWN = frozenset({"sitting", "kneeling", "lying"})
_ONE_OF = "one_of_the_doors"  # they are in a doorway, and staging does not say of which of these doors


def _held_back(direction_doc: dict[str, Any], scene: dict[str, Any], shot_id: str) -> frozenset[int]:
    """Which of the shot's staged events the engine did not apply: they wait for the owner's answer, or were declined."""
    from app.core import rc3_blocking

    entry = (direction_doc.get("sceneGraphs") or {}).get(str(scene.get("scene_id"))) or {}
    return frozenset(index for shot, index in rc3_blocking._held_back(entry) if str(shot) == shot_id)


def _begun(staged: dict[str, Any], people: dict[str, dict[str, Any]], openings: dict[str, Any], held: frozenset[int]) -> Begun:
    """What becomes true by the actions staging has under way in the first picture, by kind and by whom or which door. Only these:
    what an action that is over changed is in the state already, one that has not begun is not in the picture, and one the engine
    did not apply (``held``) happens nowhere."""
    out: Begun = {}

    def add(what: str, who: Any, *values: Any) -> None:
        out.setdefault((what, str(who)), set()).update(v for v in values if v is not None)
    ways = rc4_doorway_path.ways(openings)
    called = {str(o.get("description") or "").strip().lower(): k for k, o in openings.items() if isinstance(o, dict)}
    for index, e in enumerate(staged.get("events") or []):
        if index in held or not isinstance(e, dict) or e.get(rc3_first_picture.TIMING) != rc3_first_picture.UNDER_WAY:
            continue
        verb, actor, to = e.get("verb"), e.get("actor"), e.get("to")
        target = e.get("target") if e.get("target") in openings else called.get(str(e.get("target") or "").strip().lower())
        if verb in _POSTURE_OF:
            add(POSTURE, actor, _POSTURE_OF[verb])
        elif verb in ("open", "close"):
            add(DOOR, target, "open" if verb == "open" else "closed")
            if verb == "open" and rc3_first_picture.ARRIVES in e:  # coming in by it, one act
                add(PRESENT, actor, True)
                add(PLACE, actor, (e[rc3_first_picture.ARRIVES] or {}).get("to"))
                add(rc3_first_picture.DOORWAY, actor, target)
        elif verb in _THROUGH:
            add(PRESENT, actor, verb not in ("exit", "disappear"))
            add(PLACE, actor, to)
            beside = to if verb == "enter" else (people.get(str(actor)) or {}).get("zone") if verb == "exit" else None
            could = [w.id for w in ways if target is None and beside in (w.a, w.b)]
            add(rc3_first_picture.DOORWAY if len(could) < 2 else _ONE_OF, actor, target, *could)
        elif verb == "move":
            add(PLACE, actor, to)
            add(rc3_first_picture.DOORWAY, actor, e.get(rc3_first_picture.DOORWAY))
    return out


def _there(p: dict[str, Any], people: dict[str, dict[str, Any]], other: dict[str, Any] | None, when: str,
           states: dict[str, dict[str, Any]], zones: dict[str, Any], staged: dict[str, Any], begun: Begun,
           held: frozenset[int], in_room: Any) -> dict[str, Any]:
    """In the scene or not. Not told apart is only somebody staging has go through a door in this shot, on their feet by Direction's
    words, or whom it has in a zone outside it: when they begin to be there is then a matter of words. Who only walks about in the room is there,
    and an outside where Direction has somebody else, or had them just before, is no outside: the scene is played there. Who is told at
    the end in the very room staging has them leave, and in no doorway, has not left it (``in_room``: whether a zone is where they are told)."""
    who, now, then = p["who"], _present(states[when]), _present(states[END if when == START else START])
    fact = _compared(PRESENT, when, p["here"], who in now, who)
    if p["here"] is None and (p["place"] or p["doorway"] or p["posture"]):
        return {**fact, "why": HALF_TOLD}
    if fact["status"] != DIFFER:
        return fact
    if when == START and p["here"] in begun.get((PRESENT, who), set()):
        return {**fact, "status": AGREE, "why": UNDER_WAY}
    verbs = {e.get("verb") for k, e in enumerate(staged.get("events") or []) if isinstance(e, dict) and e.get("actor") == who and k not in held}
    outside = False
    if p["here"]:  # behind the door they come in by, or walking off, still seen, where staging has them gone; nobody sits or lies there
        settled = rc3_scene_entry._STAGED.get(str(p["posture"]).lower()) in _DOWN or (
            when == END and who in then and p["doorway"] is None and in_room(p, then[who]["zone"]))
        passing = who in then and bool(verbs & _BY_A_DOOR) and not settled
    else:
        through = bool(verbs & _THROUGH)
        zone = now[who]["zone"]
        played = any(q["here"] and x != who and x in now and now[x]["zone"] == zone for x, q in people.items())
        played = played or (when == END and bool((other or {}).get("here")) and who in then and then[who]["zone"] == zone)
        outside = not played and words.kind_of(rc3_handoff_carry.described(zones, zone) or "") == words.OUTSIDE
        passing = through and who in then and then[who]["zone"] != zone and bool((other or {}).get("here"))
    return {**fact, "status": UNKNOWN, "why": PASSING if passing else BEYOND} if passing or outside else fact


def _back_at_once(direction_doc: dict[str, Any], scene: dict[str, Any], index: int, data: dict[str, Any]) -> dict[str, list[Any]]:
    """Whom Direction has there at the start of this shot and in the first picture of the next, whatever it says of the end between them,
    and where to staging has them on their way in that picture. Not where time passes or a dream begins or ends between the two shots,
    nor who is in a doorway in the next (also one that was set aside) or comes into view only later in it: they can have
    left and be coming back."""
    shots = scene["shots"]
    after = shots[index + 1] if index + 1 < len(shots) else None
    if after is None or (after.get("transition_in") or {}).get("kind") in rc3_first_picture._APART:
        return {}
    then = rc4_direction_positions.of_shot(direction_doc, str(after.get("shot_id")))
    here = {p["who"] for p in data[START]["people"] if p["here"]}
    here -= {d.get("of") for d in (direction_doc.get(rc4_direction_positions.KEY) or {}).get("dropped") or []
             if (d.get("shot"), d.get("when")) == (after.get("shot_id"), START) and (
                 d.get("why") in (rc4_direction_positions.SHUT_DOOR, rc4_direction_positions.UNKNOWN_DOOR)
                 or d.get("why") == rc4_direction_positions.TWICE and d.get("value") == "doorway")}
    held, going = _held_back(direction_doc, scene, str(after.get("shot_id"))), {}
    for k, e in enumerate(after.get("events") or []) if rc3_first_picture.was_asked(scene) else ():
        if isinstance(e, dict) and k not in held and e.get("verb") in ("move", *_THROUGH) and \
                e.get(rc3_first_picture.TIMING) == rc3_first_picture.UNDER_WAY:
            going.setdefault(e.get("actor"), []).append(e.get("to"))
    return {p["who"]: going.get(p["who"], []) for p in (then or {START: {"people": []}})[START]["people"]
            if p["who"] in here and p["here"] and p["doorway"] is None and p.get("seen") != "later"}


def _out_of_sight(who: str, states: dict[str, dict[str, Any]], zones: dict[str, Any], going: list[Any]) -> dict[str, Any]:
    """Out of the picture by the end, and staging has them there: where, is the question. Where staging has them go somewhere else in
    the shot, or on their way (``going``) in the picture that follows at once, both have them walk off, and only how far is open. Not a step on the
    spot, nor who sits or lies down there: they have come to stay."""
    was, now = _present(states[START]).get(who), _present(states[END])[who]
    walks = any(to != now["zone"] for to in going) or (was is not None and was["zone"] != now["zone"])
    walks = walks and rc3_scene_entry._STAGED.get(str(now.get("posture"))) not in _DOWN
    about = rc3_handoff_carry.described(zones, now["zone"]) or str(now["zone"])
    return {**_fact(PLACE, END, UNKNOWN if walks else DIFFER, None, about, who), "why": OUT_OF_SIGHT}


def _seen(p: dict[str, Any], framed: dict[str, Any] | None, there: bool, begun: Begun) -> dict[str, Any]:
    """``in_frame`` holds whoever is seen at any time of the shot; somebody in it who is not there yet comes in later, or is just
    coming in, and of somebody already there it does not say from when on they are seen."""
    said = p["seen"]
    staged = "not in the picture" if framed is None else "in the picture" if there else "comes in during the shot"
    why = None
    if said is None:
        status, why = UNKNOWN, NOT_TOLD
    elif said == "later" and framed is not None and there:
        status, why = UNKNOWN, WHEN_SEEN
    elif said == "later":
        status = DIFFER if framed is None else AGREE
    elif said == "no":
        status = AGREE if framed is None else DIFFER
    elif framed is not None and not there and True in begun.get((PRESENT, p["who"]), set()):
        status, why = AGREE, UNDER_WAY
    else:
        status = AGREE if framed is not None and there else DIFFER
    fact = _fact(IN_PICTURE, START, status, said, staged, p["who"])
    return {**fact, "why": why} if why else fact


def _way(said: str, openings: dict[str, Any], plan: dict[str, Any] | None, names: dict[str, Any] | None = None) -> Any:
    """The scene's opening a door of the data is: by its ID, else the one staging said this name is, else the only one its name can
    mean. Where staging names its openings by the plan too, a door of the plan it does not list is not one of those it lists."""
    ways = rc4_doorway_path.ways(openings)
    same = next((w for w in ways if w.id == said), None)
    planned = (plan or {}).get("doors") or {}
    if same or (said in planned and any(w.id in planned for w in ways)):
        return same
    if said in (linked := (names or {}).get("doors") or {}):
        return next((w for w in ways if w.id == linked[said]), None)
    name = planned.get(said) or said
    if words.is_window(None, name):
        return None
    kinds = words.kinds(name)
    # Where staging was asked, a name it gave no door is taken only for one of the same kind: "뒷문" is not the one door there is.
    could = [w for w in ways if w.door and (words.means(kinds, w.name) if names is None else kinds & words.kinds(w.name))]
    return could[0] if len(could) == 1 else None


def _told_doors(said: list[dict[str, Any]], openings: dict[str, Any], plan: dict[str, Any] | None,
                names: dict[str, Any] | None = None) -> dict[str, str | None]:
    """Each door the data tells of, once, by its opening (by its own name where it is none of them): two names may be one door.
    None where they tell it differently, as for a door told twice (``rc4_direction_positions``)."""
    out: dict[str, str | None] = {}
    for d in said:
        way = _way(d["door"], openings, plan, names)
        name = way.id if way else d["door"]
        out[name] = d["state"] if out.get(name, d["state"]) == d["state"] else None
    return out


def _room(p: dict[str, Any], zone: Any, zones: dict[str, Any], openings: dict[str, Any], plan: dict[str, Any] | None,
          names: dict[str, Any] | None) -> tuple[str, str | None]:
    """Whether a zone is in the room the data names: by the plan's IDs, else by the zones staging said the name is, else by its words."""
    said = p["place"]
    if said is None:
        return UNKNOWN, NOT_TOLD
    if plan is not None:
        here = plan["rooms"].get(str(zone))
        return (UNKNOWN, NAME) if here is None else (AGREE if here == said else DIFFER, None)
    if said in (linked := (names or {}).get("rooms") or {}):
        return AGREE if zone in linked[said] else DIFFER, None
    same = rc4_position_names.by_words(said, zone, zones, openings)
    return (UNKNOWN, NAME) if same is None else (AGREE if same else DIFFER, None)


def _where(p: dict[str, Any], c: dict[str, Any], zones: dict[str, Any], openings: dict[str, Any], plan: dict[str, Any] | None,
           when: str, moving: set[str], begun: Begun, names: dict[str, Any] | None, timed: bool) -> dict[str, Any]:
    zone, said, who = c["zone"], p["place"], p["who"]
    about = rc3_handoff_carry.described(zones, zone) or str(zone)
    going = {z for z in begun.get((PLACE, who), set()) if z != zone} if when == START else set()
    if p["doorway"] is None:
        status, why = _room(p, zone, zones, openings, plan, names)
        if status == DIFFER and any(_room(p, z, zones, openings, plan, names)[0] == AGREE for z in going):
            status, why = AGREE, UNDER_WAY
        fact = _fact(PLACE, when, status, said, about, who)
        return {**fact, "why": why} if why else fact
    door, stands = _way(p["doorway"], openings, plan, names), c.get(rc3_first_picture.DOORWAY)
    told, why = f"in the doorway of {p['doorway']}" + (f", from {said}" if said else ""), None
    if (stands and door and stands == door.id) or (not stands and _THRESHOLD.search(about)):
        status = AGREE  # which of its two rooms somebody in a doorway is counted to is no difference
    elif door is None:
        status, why = UNKNOWN, NAME
    elif when == START and door.id in begun.get((rc3_first_picture.DOORWAY, who), set()):
        status, why = AGREE, UNDER_WAY
    elif when == START and door.id in begun.get((_ONE_OF, who), set()):
        status, why = UNKNOWN, WHICH_DOOR
    elif door.id in moving and zone in (door.a, door.b):
        status, why = UNKNOWN, MOVING
    elif not timed and not stands and zone in (door.a, door.b):
        status, why = UNKNOWN, NO_FIELD  # beside that very door; right in it could not be written
    else:
        status = DIFFER
    fact = _fact(PLACE, when, status, told, about, who)
    return {**fact, "why": why} if why else fact


def _held(p: dict[str, Any], c: dict[str, Any], when: str, begun: Begun) -> dict[str, Any]:
    read = rc3_scene_entry._STAGED
    said, now = read.get(str(p["posture"]).lower()), str(c.get("posture"))  # its own words for another posture are not read
    fact = {**_compared(POSTURE, when, said, read.get(now), p["who"]), "direction": p["posture"], "staging": c.get("posture")}
    if p["posture"] is not None and said is None and c.get("posture"):
        return {**fact, "why": OWN_WORDS}
    becomes = {read.get(v) for v in begun.get((POSTURE, p["who"]), set())} if when == START else set()
    if fact["status"] == DIFFER and said in becomes:
        return {**fact, "status": AGREE, "why": UNDER_WAY}
    if fact["status"] == DIFFER and now == "fallen" and said in _DOWN:
        return {**fact, "status": AGREE, "why": FALLEN}
    return fact


def _by_data(data: dict[str, Any], staged: dict[str, Any], states: dict[str, dict[str, Any]], zones: dict[str, Any],
             openings: dict[str, Any], names: dict[str, Any] | None = None, timed: bool = False,
             held: frozenset[int] = frozenset(), back: dict[str, list[Any]] | None = None) -> list[dict[str, Any]]:
    out, framed, plan = [], {str(i.get("entity_id")): i for i in staged.get("in_frame") or []}, data["plan"]
    begun = _begun(staged, _present(states[START]), openings, held) if timed else {}
    people = {when: {p["who"]: p for p in data[when]["people"]} for when in (START, END)}

    def in_room(p: dict[str, Any], zone: Any) -> bool:
        return _room(p, zone, zones, openings, plan, names)[0] == AGREE
    for who in framed:
        if who not in people[START] and who in (states[START].get("characters") or {}):
            out.append({**_fact(IN_PICTURE, START, UNKNOWN, None, "in the picture", who), "why": NOT_TOLD})
    for when in (START, END):
        there, state = _present(states[when]), states[when]
        doors = _told_doors(data[when]["doors"], openings, plan, names)
        moving = {door for door, told in doors.items() if told == "moving"}
        for who, p in people[when].items():
            c = there.get(who)
            if who not in (state.get("characters") or {}) and who not in framed:
                if p["here"]:  # staging does not know them at all
                    out.append(_fact(PRESENT, when, DIFFER, True, False, who))
                continue
            pictured = _seen(p, framed.get(who), c is not None, begun) if when == START else None
            if pictured:
                out.append(pictured)
                if pictured["status"] == AGREE and p["seen"] in ("yes", "partly"):
                    i = framed[who]
                    out.append(_apart(SIDE, SIDES, p["side"], i.get("screen"), who))
                    out.append(_apart(DEPTH, DEPTHS, p["depth"], i.get("depth"), who))
            if not (pictured and pictured["status"] == DIFFER and c is None and p["here"]):  # told already
                fact = _there(p, people[when], people[END if when == START else START].get(who), when, states, zones, staged, begun, held, in_room)
                gone = when == END and p["here"] is False and fact["status"] == DIFFER
                out.append(_out_of_sight(who, states, zones, back[who]) if gone and who in (back or {}) else fact)
            if c is None or not p["here"]:
                continue
            out.append(_where(p, c, zones, openings, plan, when, moving, begun, names, timed))
            out.append(_held(p, c, when, begun))
        now = state.get("openings") or {}
        ways = {w.id for w in rc4_doorway_path.ways(openings)}  # a window of the plan has a state too, and is no door
        for door, told in doors.items():
            is_now = str(now.get(door) or "") if door in ways else None
            # open and ajar are not told apart; a door on its way fits either
            status = AGREE if told == is_now else UNKNOWN if not is_now or told in (None, "moving") or "closed" not in (told, is_now) else DIFFER
            fact = _fact(DOOR, when, status, told, is_now or None, door)
            if status == UNKNOWN:
                fact["why"] = TWICE if told is None else NAME if not is_now else MOVING if told == "moving" else NEAR
            if when == START and begun.get((DOOR, door)):  # it is ajar there, was shut or open, and goes on to be the other
                fact.update({"status": AGREE, "why": UNDER_WAY} if status != AGREE and told is not None else {})
            out.append(fact)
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
        return _by_data(data, scene["shots"][index], {START: states[index], END: states[index + 1]}, sg._zones(scene), sg._openings(scene),
                        rc4_position_names.of_graph(direction_doc, graph), rc3_first_picture.was_asked(scene), _held_back(direction_doc, scene, shot_id),
                        _back_at_once(direction_doc, scene, index, data))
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

"""The approved Direction's own words for a shot's first picture (owner, 2026-12-19: "the Step 5 prompt comes from the Step 4
direction, and every character, background and prop from Step 3").

The keyframe was asked for in the storyboard model's retelling of the Direction, and the retelling changed it: the hug two
children are in became "do not depict any hug yet", a woman in the foreground of a two-shot was left out, a phone nobody
mentions stayed in a hand for six shots. So the picture is now asked for in the words a person approved, as they stand, and
what they name is found in the approved place plan: the camera is chosen so that it shows, and what this camera cannot see
is said to be left out.

Read from a shot of the Direction: ``entry_state`` (what the first picture shows), ``composition`` and ``focus``. Only
places with a Step 3 plan. Pure: no I/O, no settings, no model call.
"""

from __future__ import annotations

import re
from typing import Any

from app.core import english_text as en

FIRST = ("entry_state", "composition")  # the fields that say what the picture shows
ITEM = "ITEM:"
_JOINED = re.compile(r"(?<=[가-힣]{2})(?:와|과)\s+|\s+(?:및|그리고|and|with)\s+|\s*[,&/+]\s*", re.I)  # one card for two things
_OTHER_NAMES = {"번호판": ("호수판",), "그루터기": ("나무 밑동",)}  # one thing, two everyday words
_OTHER_NAMES_EN = {frozenset(words): words for words in (
    ("kitchenette", "kitchen"), ("wardrobe", "closet"), ("refrigerator", "fridge"), ("couch", "sofa"),
    ("nightstand", "bedside table"), ("television", "tv"), ("shoe rack", "shoe cabinet", "shoe shelf"),
    ("trash can", "bin", "wastebasket"), ("stove", "cooktop"), ("rug", "carpet"), ("curtain", "drapes"),
    ("bookshelf", "bookcase"), ("lamp", "light stand"), ("stump", "tree stump"), ("nameplate", "number plate"),
)}
_TOUCH = re.compile(r"끌어안|껴안|안고 있|안겨|안긴|품에|업고|업혀|"
                    r"\b(?:hug(?:s|ging|ged)?|embrac\w+|cuddl\w+|cradl\w+|cling(?:s|ing)? to|piggyback|in (?:[\w'’-]+\s+){1,3}arms|arms? (?:[\w-]+\s+)?around)\b", re.I)
_EYES_SHUT = re.compile(r"눈을\s*(?:꼭\s*|지그시\s*)?감|\beyes?\b(?:\s+(?:are|is|still|both|tightly|gently|squeezed|lightly))*\s+(?:closed|shut)\b|"
                        r"(?<!open )(?<!opens )(?<!opening )(?<!her )(?<!his )(?<!their )\bclosed eyes\b|\b(?:with|behind) (?:his |her |their )?closed eyes\b|"
                        r"잠든|잠들어\s*있|자고\s*있|\b(?<!not )(?<!half )(?<!half-)asleep\b|\b(?:is|are|lies|lie|lying|still|soundly) sleeping\b|\bsleeps\b", re.I)
_HAND = re.compile(r"손|\b(?:hands?|fingers?|fists?|palms?|knuckles|thumbs?|fingertips?)\b", re.I)
# ... which a door handle, a guest, a wrist watch and hands that stay out of the picture are not
_NO_HAND = re.compile(r"손(?:잡이|님|목시계|수건|전등|수레|거울)|\bsecond hands?\b|\b(?:clock|watch)(?:'s)? hands?\b|\bhands? of (?:a|the) (?:clock|watch)\b|"
                      r"\bno hands?\b|\bon the other hand\b|\bhands?\b[^.,;]{0,20}\b(?:out of (?:the )?(?:frame|picture|shot)|never shows?|hidden|not (?:shown|seen|visible))|손[은이]?[^.,]{0,8}(?:보이지 않|안 보|화면 밖)", re.I)
_OPENS = re.compile(r"문(?:을|짝을|이|짝이)?\s*(?:[가-힣]+\s+){0,3}?(?:밀어|당겨|벌컥|활짝|살짝)?\s*열(?:며|고|면서|어|린|려|리[는며고])|열린\s*(?:현관)?문|"
                    r"(?<!not )(?<!n't )(?<!never )(?<!without )(?<!to )\b(?:half-)?open(?:s|ing|ed)?\s+(?:(?!(?:at|by|in|near|on|to|and|behind|through|with|beside)\b)[\w'’-]+\s+){0,4}?door\b|"
                    r"\bdoor\b(?:(?!\b(?:not|never|eyes?|mouth)\b|n't)[^.,;]){0,30}?\b(?:open(?:s|ed)?|ajar)\b", re.I)
_DOORWAY = re.compile(r"문턱(?:에|에서)\s*(?:[가-힣]+\s+){0,2}?(?:서\s*있|서\s*서|선\s|멈춰)|(?:문턱|현관문)[^.。]{0,60}?발(?:자국|걸음|짝)?을?\s*(?:내딛|내디디)|"
                      r"\b(?:stand(?:s|ing)?|stop(?:s|ped)?) (?:\w+ )?(?:on|at|in) the (?:threshold|doorway)\b|"
                      r"\b(?:step|hurr|walk|com|rush)(?:s|ies|es|ping|ying|ing)? (?:out )?(?:over|across|through|onto) the (?:threshold|doorway)\b|\bcross(?:es|ing)? the threshold\b", re.I)
_FLOOR = re.compile(r"(?:바닥|지면)\s*(?:높이|레벨|시점)|\b(?:floor|ground)[- ](?:level|height)\b|\bat the height of the floor\b", re.I)
_LEAF_FROM = re.compile(r"(?:화면\s*)?(왼쪽|오른쪽)(?:에서)\s*(?:서서히\s*|빠르게\s*)?(?:닫혀|열려)\s*(?:오는|드는|들어오는)\s*(?:현관\s*)?문|"
                        r"\bdoor\b[^.]{0,40}\b(?:clos|swing)(?:ing|es|s) (?:[\w-]+ )?(?:in )?from the (left|right)\b", re.I)
# "closes from the right toward the left jamb": its free end comes from the right, so the words have its hinges there
_LEAF_WAY = re.compile(r"문(?:짝)?(?:이|은)\s*(왼쪽|오른쪽)에서\s*(?:왼쪽|오른쪽)\s*(?:문틀|문설주)?(?:을|를|으로|쪽)?[^.。]{0,16}?닫|"
                       r"\bdoor\b[^.]{0,40}\b(?:clos|swing|sweep)(?:ing|es|s)\b[^.]{0,20}\bfrom (?:the )?(left|right) (?:to|toward|towards) ", re.I)
_LIT = re.compile(r"^(?:으로|에서|로)?\s*(?:들어온|들어오는|비쳐|비치는|쏟아지는|스며드는)")  # "the light coming from the window": not the window
# The same in English, where the light comes first: "sunlight coming in through the window".
_LIT_EN = re.compile(r"\b(?:light|\w*light|sun|glow|glare|rays?|beams?)\b[^.,;]{0,40}?\b(?:from|through|of)\s+(?:the\s+)?(?:[\w-]+\s+){0,2}$", re.I)
_WALL = re.compile(r"(왼쪽|오른쪽)\s*벽(?:의|에|면의|면에)|\b(?:on|against|along|at) the (left|right)(?:-hand)? wall\b", re.I)
_BOTH_FACES = re.compile(r"두\s*사람의\s*(?:[^.。]{0,20}?)?(?:얼굴|표정)[^.。]{0,40}?(?:보이|담|잡|선명|초점)|"
                         r"\b(?:both (?:of their )?|the (?:two )?|their )(?:faces|expressions)(?: of both)?\b[^.]{0,40}\b(?:visible|clear|sharp|seen|focus)", re.I)
# In English of a door, not of eyes or a mouth.
_SHUT = re.compile(r"닫(?:힌|혀\s*있)|\bdoor\b(?:(?!\b(?:not|eyes?|mouth|lips)\b)[^.,;]){0,30}?\b(?:closed|shut)\b|\b(?:closed|shut)\s+(?:[\w-]+\s+){0,3}?door\b", re.I)


def shot_of(direction_doc: dict[str, Any] | None, shot_id: Any) -> dict[str, Any]:
    shots = ((direction_doc or {}).get("direction") or {}).get("shots") or []
    return next((s for s in shots if isinstance(s, dict) and s.get("shot_id") == shot_id), {})


def _text(shot: dict[str, Any], fields: tuple[str, ...] = FIRST) -> str:
    return "\n".join(str(shot.get(f) or "") for f in fields)


def has_words(shot: dict[str, Any] | None) -> bool:
    return bool(str((shot or {}).get("entry_state") or "").strip())


def as_directed(direction_doc: dict[str, Any] | None, frame: dict[str, Any]) -> dict[str, Any]:
    """The storyboard frame with everybody and everything the Direction puts in the shot: the storyboard model dropped one
    of two people, and her picture and her place went with her. Who staging does not show is still left out later."""
    directed = [a for a in shot_of(direction_doc, frame.get("shot_id")).get("asset_ids") or [] if isinstance(a, str)]
    own = list(frame.get("asset_ids") or [])
    return {**frame, "asset_ids": [*own, *(a for a in directed if a not in own)]} if set(directed) - set(own) else frame


# --- what Step 3 made, as the words name it ------------------------------------------------------------------------


def _pattern(name: str) -> str:
    body = r"\s*".join(re.escape(w) for w in name.split())
    return body if re.search(r"[가-힣]", name) else rf"(?<![A-Za-z]){body}s?(?![A-Za-z])"


def _names(record: dict[str, Any]) -> list[tuple[str, str]]:
    """``[(pattern, id)]``, the longest name first: each thing's Korean and English name, and its last word alone where only
    one thing has it ("침대" for "싱글 침대"; "창문" names neither of two windows)."""
    things = [*((o.get("objectId"), o) for o in record.get("objects") or []),
              *((o.get("openingId"), o) for o in record.get("openings") or [])]
    whole: list[tuple[str, str]] = []
    last: dict[str, set[str]] = {}
    for key, thing in things:
        for name in (str(thing.get("labelKo") or "").strip(), str(thing.get("label") or "").strip()):
            if not key or not name:
                continue
            whole.append((name, str(key)))
            parts = [x.strip() for x in _JOINED.split(name) if len(x.strip()) > 1]  # "책상과 의자": either word names it
            if en.is_english(name):
                low = name.lower()
                for same in _OTHER_NAMES_EN:
                    if any(re.search(rf"(?:^|\s){w}$", low) for w in same):
                        for word in same:
                            last.setdefault(word, set()).add(str(key))
            for tail in dict.fromkeys([name.split()[-1], *(w for x in parts for w in (x, x.split()[-1]) if x != name)]):
                for word in (tail, *_OTHER_NAMES.get(tail, ())):
                    last.setdefault(word.lower(), set()).add(str(key))
    # "the window" in English is the one the plan calls just that ("창문" beside "복도 창문"), as it is in Korean
    plain = {str(key) for key, thing in things if len(str(thing.get("labelKo") or "").split()) == 1}
    short = [(w, next(iter(ids))) for w, every in last.items() if len(w) > 1
             and len(ids := every if len(every) == 1 or re.search(r"[가-힣]", w) else every & plain) == 1]
    return [(_pattern(n), key) for n, key in sorted([*whole, *short], key=lambda x: -len(x[0]))]


_SCREEN = re.compile(r"(?:화면|프레임)(?:의)?\s*(왼쪽|오른쪽)|\b(?:on|at) the (left|right)(?: side)? of the (?:frame|screen|picture)\b", re.I)


# A side said right before the thing: "오른쪽 느티나무 앞", "오른편의 낡은 벤치". Not the left of somebody ("나린의 왼쪽 침대").
_BESIDE_KO = re.compile(r"(?<![가-힣]의 )(?<![가-힣])(왼쪽|왼편|좌측|오른쪽|오른편|우측)(?:의|에|에는|에\s*있는)?\s+(?!벽|손|발|팔|어깨|다리|무릎|뺨|볼|귀|눈)"
                        r"(?:[가-힣]+(?:은|는|인|한|된|진|린|른|큰|운|의)\s+)?$")
_KO_SIDES = {"왼쪽": "left", "왼편": "left", "좌측": "left", "오른쪽": "right", "오른편": "right", "우측": "right"}


def _wall_side(m: re.Match[str]) -> str:
    return {"왼쪽": "left", "오른쪽": "right"}.get(m.group(1) or "", (m.group(2) or "").lower())


def named(shot: dict[str, Any] | None, record: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """``{id: {"side": the side of the picture it is on, or None, "first": bool}}`` of every thing of the place plan the
    shot's words name. ``first``: named by ``entry_state``, not only by a composition that tells the whole shot."""
    out: dict[str, dict[str, Any]] = {}
    names = _names(record)
    parts = [(p, field == "entry_state") for field in FIRST
             for p in re.split(r"(?<=[.!?。,;])\s+|\n+", str((shot or {}).get(field) or ""))]
    # "the mirror on the right wall ... the wardrobe on the left wall": both said, so it is the picture that is described
    walls = len({_wall_side(w) for w in _WALL.finditer(str((shot or {}).get("entry_state") or ""))}) == 2
    if en.is_english(_text(shot or {})):
        return _named_english(shot or {}, names, walls)
    for part, first in parts:
        rest = part
        for pattern, key in names:
            m = re.search(pattern, rest, re.I)
            if not m:
                continue
            rest = rest[:m.start()] + " " * (m.end() - m.start()) + rest[m.end():]
            sides = [x for x in _SCREEN.finditer(part) if x.start() < m.start()]
            side = None
            beside = _BESIDE_KO.search(part[:m.start()])
            if (sides or beside) and not re.match(r"[^\s]*\s*(?:틈\s*)?너머", part[m.end():]):  # "beyond the door": not where the door is
                if beside and (not sides or beside.start() >= sides[-1].end()):  # the nearer of two sides is the thing's
                    side = _KO_SIDES[beside.group(1)]
                else:
                    word = (sides[-1].group(1) or sides[-1].group(2) or "").lower()
                    side = {"왼쪽": "left", "오른쪽": "right"}.get(word, word)
            if not side and walls and (wall := list(_WALL.finditer(part[:m.start()]))):
                side = _wall_side(wall[-1])
            known = out.setdefault(key, {"side": None, "first": first and not _LIT.match(part[m.end():])})
            known["side"] = known["side"] or side
    return out


def without_measures(shot: dict[str, Any] | None) -> dict[str, Any] | None:
    """``shot`` for looking up what its words name: "chest-deep" water names no chest, nor "table-high" a table (paid test 5D-4)."""
    return shot and {k: re.sub(r"\b[A-Za-z]+-(?:deep|high|low|level|length|long|wide|sized?|shaped|like)\b", " ", v) if isinstance(v, str) else v
                     for k, v in shot.items()}


def _named_english(shot: dict[str, Any], names: list[tuple[str, str]], walls: bool) -> dict[str, dict[str, Any]]:
    """``named`` from English words, read a sentence at a time: "The front door and the shoe cabinet are on the left"."""
    out: dict[str, dict[str, Any]] = {}
    for field in FIRST:
        for part in re.split(r"(?<=[.!?;])\s+|\n+", str(shot.get(field) or "")):
            found: list[tuple[int, int, str]] = []
            rest = part
            for pattern, key in names:
                m = re.search(pattern, rest, re.I)
                if m:
                    rest = rest[:m.start()] + " " * (m.end() - m.start()) + rest[m.end():]
                    found.append((m.start(), m.end(), key))
            found.sort()
            placed: dict[str, str] = {}
            for key, side, _depth in en.on_a_side(part, found, things=True):
                placed.setdefault(key, side)
                i = next(i for i, x in enumerate(found) if x[2] == key)
                for (_, e, a), (s, _, b) in zip(found, found[1:]):  # "the door and the shoe cabinet are on the left"
                    if (b == key or a == key) and re.fullmatch(r"\s*(?:,|,?\s*and)\s+(?:the\s+)?(?:[\w-]+\s+)?", part[e:s]) and (
                            (b == key) == (i > 0 and found[i - 1][2] == a)):
                        placed.setdefault(a if b == key else b, side)
            for s, _e, key in found:
                side = placed.get(key)
                if not side and walls and (wall := [w for w in _WALL.finditer(part)]):
                    side = _wall_side(min(wall, key=lambda w: abs(w.start() - s)))
                first = field == "entry_state" and not _LIT_EN.search(part[:s])
                known = out.setdefault(key, {"side": None, "first": first})
                known["side"] = known["side"] or (side if side in ("left", "right") else None)
    return out


def doors(shot: dict[str, Any] | None, record: dict[str, Any], staged: dict[str, Any]) -> dict[str, Any]:
    """The doors as the first picture shows them: staging had the place's one door closed while the Direction's first words
    are "pushes the door open, and beyond the gap ...". Only a door staging calls closed, only the one door there is."""
    closed = [k for k, v in staged.items() if str(v or "") == "closed"]
    only = [o for o in record.get("openings") or [] if o.get("kind") == "door"]
    entry = str((shot or {}).get("entry_state") or "")
    if len(staged) == 1 and closed and len(only) == 1 and _OPENS.search(entry) and not _SHUT.search(entry):
        return {closed[0]: "open"}
    return staged


_HALF_OPEN = re.compile(r"(?:반쯤|절반(?:쯤|정도)?|반만|반 정도)\s*(?:만\s*)?(?:열|벌어)|\bhalf(?:[- ]|way )open(?:ed)?\b|\bopen(?:ed)? half(?:way)?\b", re.I)


def half_open(shot: dict[str, Any] | None) -> bool:
    """Whether the first picture's words have a door half open: more than the narrow gap staging's "ajar" stands for."""
    return bool(_HALF_OPEN.search(str((shot or {}).get("entry_state") or "")))


def camera_hints(shot: dict[str, Any] | None) -> dict[str, Any]:
    """What the words say of where the camera and the people stand that no staging field holds, for the solver: ``doorway``
    (someone stands in, or steps over, the threshold in the first picture), ``floor`` (the camera is at floor height) and
    ``leafFrom`` (the side of the picture the door's leaf comes from). Only what is said."""
    entry = str((shot or {}).get("entry_state") or "")
    words = _text(shot or {})
    leaf = _LEAF_FROM.search(words)
    return {**({"doorway": True} if _DOORWAY.search(entry) else {}), **({"floor": True} if _FLOOR.search(words) else {}),
            **({"leafFrom": {"왼쪽": "left", "오른쪽": "right"}.get(leaf.group(1) or leaf.group(2), (leaf.group(2) or "").lower())}
               if leaf else {})}


def leaf_side(shot: dict[str, Any] | None) -> str | None:
    """The side of the picture the words have a closing door's leaf come from: the side its hinges would be on."""
    words = _text(shot or {})
    m = _LEAF_FROM.search(words) or _LEAF_WAY.search(words)
    said = next((g for g in m.groups() if g), "") if m else ""
    return {"왼쪽": "left", "오른쪽": "right"}.get(said, said.lower()) or None


def both_faces(shot: dict[str, Any] | None) -> bool:
    """Whether the words want both people's faces seen: no line may then turn one of them away from the camera."""
    return bool(_BOTH_FACES.search(_text(shot or {}, (*FIRST, "focus"))))


# --- people and what they hold --------------------------------------------------------------------------------------


def touching(shot: dict[str, Any] | None) -> bool:
    """Whether two people are in each other's arms in the first picture: no line may stand them a metre apart then."""
    return bool(_TOUCH.search(str((shot or {}).get("entry_state") or "")))


def eyes_shut(shot: dict[str, Any] | None) -> bool:
    if re.search(r"\bopen(?:s|ed|ing)?\b[^.]{0,14}\beyes\b", str((shot or {}).get("entry_state") or ""), re.I):
        return False  # "opens her closed eyes"
    return bool(_EYES_SHUT.search(str((shot or {}).get("entry_state") or "")))


def hands_shown(shot: dict[str, Any] | None, focus: bool = False) -> bool:
    """Whether the camera's own words have a hand in the picture; ``focus``: what they put in focus counts too."""
    told = _HAND.search(str((shot or {}).get("composition") or ""))
    return bool(told or (focus and _HAND.search(_NO_HAND.sub(" ", str((shot or {}).get("focus") or "")))))


def _mentions(shot: dict[str, Any], name: str) -> bool:
    said = _text(shot, (*FIRST, "focus", "exit_state")) + "\n" + "\n".join(
        str(a.get("instruction") or "") for a in shot.get("acting") or [] if isinstance(a, dict))
    tail = (name.split() or [""])[-1].strip(".,")
    return len(tail) > 1 and bool(re.search(_pattern(tail), said, re.I))


def unnamed_items(direction_doc: dict[str, Any] | None, shot_id: str, spec: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The Step 3 objects staging leaves in a hand in a shot whose Direction neither lists nor names them: the alarm phone
    stayed in her hand for six shots while the Direction has her take it out of her bag in the seventh."""
    shot = shot_of(direction_doc, shot_id)
    if not has_words(shot):
        return []
    listed = {str(a) for a in shot.get("asset_ids") or []}
    items = {str(a.get("asset_id")): str(a.get("description") or "") for a in (direction_doc or {}).get("assets") or []
             if isinstance(a, dict) and str(a.get("asset_id") or "").startswith(ITEM)}
    out = []
    for prop in (spec or {}).get("props") or []:
        asset_id = f"{ITEM}{prop.get('entityId')}"
        if asset_id in items and asset_id not in listed and not any(
                _mentions(shot, name) for name in (items[asset_id], str(prop.get("description") or ""))):
            out.append(prop)
    return out


def directed_spec(direction_doc: dict[str, Any] | None, shot_id: str, spec: dict[str, Any] | None) -> dict[str, Any] | None:
    gone = unnamed_items(direction_doc, shot_id, spec)
    return {**spec, "props": [p for p in spec.get("props") or [] if p not in gone]} if spec and gone else spec


# --- the request ----------------------------------------------------------------------------------------------------


WHOLE_SHOT = "How the whole shot is framed, from its start to its end; what somebody does or where they go in it comes later, and is not drawn:"
FIRST_MOMENT = "This picture is the first moment, before any of that. Draw exactly this, with everybody in the pose it gives them:"


# Only a plain word for bringing to light, and the thing itself what comes to it: "the bench appears at the left" tells where it stands,
# "revealing her smile near the table" is about a smile, and 드러눕다 is to lie down (review N1)
_KO_COMES = r"(?:이|가)\s(?:[가-힣]+(?:히|이|게)\s){0,2}(?:모습을\s)?드러(?:나|난|날|났|내|낸|낼|냈)(?!지\s*(?:않|못|마))"
_KO_COME = r"드러난\s"
_EN_COMES = r"\s(?:(?:is|are) (?:(?:finally|slowly|suddenly|at last) )?revealed\b|comes? into (?:view|sight)\b)"
_EN_COME = (r"(?<!not )(?<!never )(?<!without )\breveal(?:s|ing|ed)?\s(?:the|an?|his|her|their)\s"
            r"(?:(?!(?:by|near|with|at|in|on|under|behind|beside|and|of|from|to|as|that|over|against)\b)[\w-]+\s){0,2}?")


# what may follow the name, so that "the bed sheets" and "침대 시트" are not the bed
_KO_AFTER = r"(?=[이가을를은는에로도과와]|\s(?:앞|뒤|옆|위|아래|안|속|쪽)|\s*(?:[.,;:!?\n)]|$))"
_EN_AFTER = (r"(?=\s*(?:[.,;:!?\n)]|$)|\s(?:by|near|with|at|in|inside|on|under|behind|beside|beyond|and|from|to|as|that|which|standing|"
             r"lying|leaning|hidden)\b)")


def comes_to_light(direction: dict[str, Any] | None, shot_id: str, record: dict[str, Any]) -> set[str]:
    """The things of the place that this shot itself brings to light, by its approved words after the opening ("he parts the branches, and
    the carrier shows"), never those of the framing, which tell what is in plain sight: its first picture has them hidden still.
    Never what its opening, or any words of a shot of the scene before it, name."""
    shots = (direction or {}).get("shots") or []
    shot = next((s for s in shots if s.get("shot_id") == shot_id), None)
    if not shot:
        return set()
    told = "\n".join(str(x) for x in (*(shot.get(k) or "" for k in ("camera_movement", "exit_state")),
                                      *(a.get("instruction") or "" for a in shot.get("acting") or [] if isinstance(a, dict))))
    out = {key for pattern, key in _names(record)
           if re.search(f"(?:{pattern}){_KO_COMES}|{_KO_COME}(?:{pattern}){_KO_AFTER}|(?:{pattern}){_EN_COMES}|{_EN_COME}(?:{pattern}){_EN_AFTER}", told, re.I)}
    if out:
        out -= {k for k, v in named({"entry_state": shot.get("entry_state")}, record).items() if v["first"]}
        for s in shots[:shots.index(shot)]:
            if s.get("scene_id") == shot.get("scene_id"):
                out -= set(named({"entry_state": " ".join(str(s.get(k) or "") for k in (*FIRST, "focus", "exit_state"))}, record))
    return out


def lines(shot: dict[str, Any], left_out: list[str], opening_last: bool = False) -> list[str]:
    """The Direction's words for the request. ``left_out``: what they name that this camera does not see. ``opening_last``: the opening
    has the last word: where the framing tells the whole shot, its end was drawn (paid test 5D-4, 2026-12-29: two who crouch by the
    water walked home already)."""
    def quoted(field: str) -> str:
        return " ".join(str(shot.get(field) or "").split())

    out = [f"“{quoted('entry_state')}”"]
    framed = " ".join(x for x in (quoted("composition"), quoted("focus")) if x)
    if framed:
        out.append(f"Framing and focus; whatever moves or changes here comes later and is not in this picture yet: “{framed}”")
    if left_out:
        out.append(f"Named there, but out of this camera's view, so leave it out: {', '.join(left_out)}.")
    if opening_last and framed:
        out = [f"{WHOLE_SHOT} “{framed}”", *out[2:], f"{FIRST_MOMENT} {out[0]}"]
    return out

"""One truth for each shot: the approved Direction (story check of 2026-12-19, cause 1; ``rc4_shot_agreement_enabled``).

The Direction's words, staging's scene graph and the storyboard's text were written by three model calls, and where they
differed nothing decided: the words had a woman large in the left foreground while staging left her out of the picture, the
words had a door wide open while staging started the shot with it closed, the words put a man on the left and staging put him
on the right. The picture was then asked for in both.

``agreed`` puts what the words plainly say onto the loaded scene graphs (never stored; every reader of the scene then sees
one shot): who is in the picture, on which side of it and how near, and a door that stands open in the first picture.
``findings`` is what still differs afterwards, which Step 4 shows and which keeps the Direction from being approved without
a reason.

Sure cases only. A name two people share is read with its qualifier ("the present-day", "young"), and without one it says
nothing about either. Words that say something is out of the picture never put it in. Staging stays as it is wherever the
words are silent.

Pure: no I/O, no settings, no model call.
"""

from __future__ import annotations

import re
from typing import Any

from app.core import (
    english_text,
    rc3_camera_side,
    rc3_first_picture,
    rc3_key_shots,
    rc3_step4_words,
    rc4_card_needed,
    rc4_frame_words,
    rc4_shot_contract,
    rc4_start_state,
)
from app.core import rc3_scene_graph as sg
from app.core import rc3_step45_consistency as consistency

SCHEMA = "rc4.shot_agreement.v1"
PREFIX = "AGREE:"  # ``AGREE:<code>:<shot>`` in a Direction's ``checkErrors``
PERSON_NOT_THERE = "PERSON_NOT_THERE"  # the words have somebody in the picture whom the staged scene does not have there
DOOR_STATE = "DOOR_STATE"  # the words have the door open and the scene closed at the first picture, or the reverse
CAMERA_SIDE = "CAMERA_SIDE"  # the words put the camera on both sides of a door
START_STATE = "START_STATE"  # the first words already show what the shot's acting makes happen (``rc4_start_state``)
CODES = (PERSON_NOT_THERE, DOOR_STATE, CAMERA_SIDE, START_STATE, rc4_card_needed.ITEM_NO_CARD, rc4_card_needed.OUTFIT_UNFIT)
AT_CUT = "at_cut"  # on a staged event: it has happened when the shot's first picture is taken (``rc3_state_v2``)
DOOR_AT_START = "door_at_start"  # on a staged shot: {door: "ajar"}, part open in the first picture, then opened by the shot
LAID_AT_START = "laid_at_start"  # on a staged shot: [thing], beside its holder in the first picture and in their hand after it
SAID_NAMES = "saidNames"  # on the loaded Direction: {entity ID: the name its words use}
DETAIL = "detail"  # on a staged camera: the words have this close-up on a thing or a part of somebody, with no face in it

_YOUNG = re.compile(r"\b(?:young|little|child(?:hood)?|kid|preteen|teen|boy|girl|baby|toddler)\b|어린|꼬마|어릴|아기", re.I)
_YOUNG_BEFORE = re.compile(r"(?:어린|꼬마|어릴\s*적|어린\s*시절(?:의)?|소녀|소년|과거(?:의)?|\b(?:young|little|child|the\s+child))\s*$", re.I)
_GROWN_BEFORE = re.compile(r"(?:현재(?:의)?|지금(?:의)?|어른(?:이\s*된)?|다\s*자란|성인(?:이\s*된)?|\b(?:present[- ]day|adult|grown(?:[- ]up)?|older|present))\s*$", re.I)
# What a name is in its sentence. Only whom the sentence is about, whose figure it describes, or whom it places, is placed by
# it; somebody looked at, talked to or held is not.
_SUBJECT = re.compile(r"^\s?(?:님|씨)?(?:이|가|은|는|도|만)(?![가-힣])")
_FIGURE = re.compile(r"^(?:의|['’]s)\s+(?:[^\s.。,]+\s+){0,4}?(?:얼굴|옆얼굴|앞모습|옆모습|뒷모습|모습|전신|상반신|하반신|상체|어깨|뒤통수|등|가슴|가슴팍|머리|실루엣|"
                     r"표정|입술|눈|눈동자|몸|이목구비|측면|측후면|프로필|체구|체형|뒷머리|뒤태|머리칼|옆머리|윤곽|바스트|눈가|눈매|face|profile|figure|silhouette|shoulders?|back|head|body|eyes|upper body|expression)(?![가-힣A-Za-z]{3})", re.I)
_PLACED = re.compile(r"^(?:을|를)\s*(?:,|(?:[^\s.。,]+\s+){0,3}?(?:배치|두고|두어|둔|둬|놓|담|세우|세워|앉히|앉혀|잡|포착|보여|채우|채워))")
# "... Mina on the left, and at the right Jun ...": the name closes its own half of the sentence
_THEN_A_SIDE = re.compile(r"^\s*(?:와|과|,)\s*(?:화면(?:의)?\s*)?(?:왼쪽|왼편|좌측|오른쪽|오른편|우측|중앙|가운데|상단|하단)")
_ENDS = re.compile(r"^\s*(?:[.。,;)]|$)")
_WITH = re.compile(r"^\s*(?:와|과|랑|하고|,|and|&)\s*")
_EN_OBJECT = re.compile(r"\b(?:at|to|toward|towards|for|past|from|behind|beside|over|of|facing|watch(?:es|ing)?|see(?:s|ing)?|hug(?:s|ging)?|"
                        r"hold(?:s|ing)?|meet(?:s|ing)?|with|by|near|against|follow(?:s|ing)?)\s+(?:the\s+)?(?:(?!(?:and|while|as|then|but)\b)[\w-]+\s+)?$", re.I)
_ALONE = re.compile(r"단독|싱글\s*(?:샷|숏|쇼트)|원\s*(?:샷|숏|쇼트)|혼자만|"
                    r"\b(?:single(?:\s+shot|(?=\s*(?:[.,;]|$|of\b|on\b)))|one[- ]shot|solo|alone in (?:the )?frame)\b", re.I)
_GROUP = re.compile(r"두\s*(?:아이|사람|남녀|소년|소녀|인물)|아이들|\bboth\s+(?:children|people|of them|kids|figures)\b|"
                    r"\b(?:the\s+)?two\s+(?:[\w-]+\s+){0,2}?(?:children|people|kids|friends|men|women|boys|girls|figures|of them)\b|"
                    r"\bthe\s+(?:children|kids|couple|pair)\b", re.I)
_OUT = re.compile(r"(?:화면|프레임|카메라|시야)\s*(?:밖|바깥)|보이지\s*않|빠져\s*있|목소리만|\boff[- ]?(?:screen|camera)\b|\b(?:out of|outside|beyond) (?:the )?(?:frame|shot|view|picture)\b|"
                  r"\b(?:not|never) (?:seen|shown|visible)\b|\bonly (?:his|her|their) voice\b|\bcannot be seen\b", re.I)
_FRAMED_OUT_PART = re.compile(r"(?:얼굴|머리|눈|다리|발|하반신|상반신|손)[은는이가을를의]?[^.。,]{0,16}?(?:화면|프레임)[^.。,]{0,6}?(?:밖|바깥|위|상단)|"
                              r"\b(?:face|head|eyes|legs?|feet|foot|lower body|upper body|hands?|screen|display)\b[^.,;]{0,30}?\b(?:out of|outside|beyond|above|"
                              r"cut off|cropped|not (?:seen|shown|visible)|cannot be seen)\b", re.I)
_SIDE = re.compile(r"(?:(?:화면|프레임)(?:의)?\s*)?(?:(?P<ko_before>전경|중경|후경|배경)(?:의)?\s+)?(?P<ko>왼쪽|왼편|좌측|오른쪽|오른편|우측|중앙|가운데|한가운데)(?P<ko_depth>\s*(?:의\s*)?"
                   r"(?:앞쪽|앞|전경|뒤쪽|뒤|후경|배경|중경|안쪽|바깥))?|"
                   r"\b(?:on|at|in)\s+the\s+(?:(?P<en_depth>foreground|background)\s+)?(?P<en>left|right|cent(?:er|re)|middle)\b", re.I)
_THING_SIDE = re.compile(r"^\s*(?:벽|가장자리|문틀|어깨|손|팔|발|볼|뺨|귀|눈|다리|무릎|허리|으로\s*(?:향|돌|몸|고개|시선)|을\s|를\s|에서\s*(?:왼쪽|오른쪽))|"
                         r"^\s*(?:wall|edge|shoulder|hand|arm|foot|side of (?:his|her|the (?!frame|screen|picture)))", re.I)
# The far end of a way across the picture is where somebody reaches, looks or goes, never where they are: "오른쪽에서 왼쪽 하늘을
# 향해 손을 뻗는 미나" has her on the right (S01_SH05 of two Directions of 2026-12-16 was moved to the side she reached for).
_FROM_A_SIDE = r"(?:왼쪽|왼편|좌측|오른쪽|오른편|우측|중앙|가운데)(?:\s*(?:끝|가장자리|구석|위|아래|상단|하단|앞|뒤|전경|후경|배경))?(?:에서|으?로?부터)"
_WAY_BEFORE = re.compile(_FROM_A_SIDE + r"\s*$")
_WAY_STARTED = re.compile(_FROM_A_SIDE + r"\s")
_GOES_THERE = re.compile(r"^으로\s+(?:[가-힣]+\s+){0,2}?(?:달려|달리|뛰|걸어|걷|날아|건너|나아|질주|이동|움직)")
_TOWARD = re.compile(r"^(?:의)?\s+(?:(?![가-힣]*(?:에|에서|이|가|로|고|며)\s)[가-힣]+\s+){0,2}?[가-힣]+(?:을|를)\s*향|"
                     r"^으로\s+(?:[가-힣]+\s+)?(?:손|팔|상체)(?:을|를)\s")
# ... unless the far end is said to be somebody's own place: "빛이 왼쪽에서 오른쪽에 선 미나의 얼굴을 비춘다"
_OWN_PLACE = re.compile(r"^(?:\s+(?:(?:어린|현재의)\s+)?|(?:에|의)\s+(?:(?![가-힣]*(?:을|를|로|게|서)\s)[가-힣]+\s+){0,3})$")
_STILL_EN = r"\b(?:stand|stood|sit|sat|seat|wait|kneel|crouch|lie|lying|is|are)\w*\b"
_WAY_EN = re.compile(rf"(\bfrom\s+(?:the\s+)?(?:far\s+)?(?:(?:screen|frame)[- ])?(?:left|right|cent(?:er|re))\b(?:(?!{_STILL_EN})[^.,;]){{0,40}}?)"
                     r"(\b(?:to|toward|towards)\s+(?:the\s+)?(?:far\s+)?(?:(?:screen|frame)[- ])?(?:left|right|cent(?:er|re))\b)", re.I)
# Before a side: the side of the picture ("화면 왼쪽", "전경 왼쪽", "나린은 왼쪽에"), or of a thing in it ("가슴 중앙", "문의 왼쪽").
_OF_THE_PICTURE = re.compile(r"(?:^|[\s.,;:(]|화면\s?|프레임\s?|(?:전경|중경|후경|배경|구도|앵글|샷|숏|쇼트|클로즈업)(?:으로|로|에|의)?\s|[가-힣](?:은|는|이|가|을|를|에|에서|로|고|며|면|게|해)\s)$")
_SIDES = {"왼쪽": "left", "왼편": "left", "좌측": "left", "오른쪽": "right", "오른편": "right", "우측": "right",
          "중앙": "center", "가운데": "center", "한가운데": "center", "left": "left", "right": "right", "center": "center",
          "centre": "center", "middle": "center"}
_DEPTHS = (("fore", re.compile(r"앞|전경|foreground", re.I)), ("back", re.compile(r"뒤|후경|배경|background", re.I)),
           ("mid", re.compile(r"중경|\bmid", re.I)))
# English: whose figure is named, and not only a shoe or a hand of theirs.
_FIGURE_EN = re.compile(r"^['’]s\s+(?:[\w-]+\s+){0,4}?(?:face|profile|figure|silhouette|outline|shape|shoulders?|back(?!\s+(?:away|off|up|to|toward))|head|body|eyes|chest|"
                        r"expression|front|hair|lips|mouth|tears?|smile|gaze|grin)\b", re.I)
_FIGURE_OF_EN = re.compile(r"\b(?:face|profile|figure|silhouette|outline|shape|shoulders?|back|head|body|eyes|chest)\s+of\s+(?:the\s+)?(?:[\w-]+\s+)?$", re.I)
_CLAUSE = re.compile(r"(?<=[.!?。,;])\s+|(?<=고)\s+(?=(?:화면|프레임|왼|오른|중앙)|$)|\n+")
_AJAR = re.compile(r"반쯤|조금|살짝|빼꼼|틈|\bajar\b|\bhalf[- ]open\b|\bslightly\b|\bcracked\b", re.I)


# --- whom the words name ----------------------------------------------------------------------------------------------


def people_of(direction_doc: dict[str, Any] | None, shot_id: str, said_names: dict[str, str] | None,
              english: dict[str, str] | None = None) -> dict[str, dict[str, Any]]:
    """``{entity ID: {"names", "young", "shared"}}`` of everybody in the shot's staged scene. ``shared``: another of them has
    the same name, so only a qualifier tells who is meant. ``english``: staging's names for them, for a caller that has them
    (the API has no reader for a stamped scene)."""
    english = sg.names_for_shot(direction_doc, shot_id) or {} if english is None else english
    shot = rc3_step4_words.shot_of(direction_doc, shot_id) or {}
    cast = {str(a.get("actor_ref")) for a in shot.get("acting") or [] if isinstance(a, dict)}
    cast |= {str(a)[5:] for a in shot.get("asset_ids") or [] if str(a).startswith("CHAR:")}
    out: dict[str, dict[str, Any]] = {}
    for key, name in english.items():
        own = [n for n in ((said_names or {}).get(key), name) if n]
        out[key] = {"names": own, "cast": key in cast, "young": bool(_YOUNG.search(" ".join([str(name), str((said_names or {}).get(key) or "")])))}
    for key, person in out.items():
        mine = {_bare(n) for n in person["names"]}
        person["shared"] = [k for k, other in out.items() if k != key and mine & {_bare(n) for n in other["names"]}]
    return out


_QUALIFIED = re.compile(r"(?:young|little|old|older|adult|present-day|어린|현재의?|과거의?)\s+", re.I)


def _bare(name: str) -> str:
    return re.sub(r"^(?:young|little|old|older|the)\s+", "", name.strip(), flags=re.I).lower()


def _spellings(name: str) -> list[str]:
    """A name and its last word ("꿈속 남자아이": "남자아이"), and a Korean full name without its family name."""
    words = name.split()
    out = [name, *([words[-1]] if len(words) > 1 and len(words[-1]) > 1 and re.search(r"[가-힣]", name) else [])]
    if re.fullmatch(r"[가-힣]{3}", name):
        out.append(name[1:])
    if first := english_text.first_name(name):  # "Elena" and "Cross" for "Elena Cross"
        out += [first, words[-1]]
    return out


def _called(name: str) -> str | None:
    """What an English story calls somebody who has no name: "the boy" for "Dream Boy" or "Boy in the dream"."""
    if not english_text.is_english(name):
        return None
    words = re.split(r"\s+(?:in|of|from|with|at|on|who)\s", name)[0].split()
    return words[-1].lower() if words and words[-1].lower() in english_text.ROLES else None


def mentions(text: str, people: dict[str, dict[str, Any]]) -> list[tuple[int, int, str]]:
    """``[(start, end, entity ID)]`` in order, each place of the text read once, the longest name first."""
    found: list[tuple[int, int, str]] = []
    taken = [False] * len(text)
    names = sorted(((s, key) for key, p in people.items() for n in p["names"] for s in _spellings(n)), key=lambda x: -len(x[0]))
    called = {key: {c for n in p["names"] if (c := _called(n))} for key, p in people.items()}
    roles = [(word, key) for key, words in called.items() for word in words
             if not any(word in other for k, other in called.items() if k != key)]
    bodies = [(re.escape(s) if re.search(r"[가-힣]", s) else rf"(?<![A-Za-z]){re.escape(s)}(?![A-Za-z])", key) for s, key in names]
    bodies += [(rf"(?<=\bthe ){re.escape(word)}(?![A-Za-z])", key) for word, key in roles]
    for body, key in bodies:
        for m in re.finditer(body, text, re.I):
            if any(taken[m.start():m.end()]):
                continue
            own = _QUALIFIED.match(m.group(0))  # "Young Mina": the name itself says which of the two it is
            who = _which(text, m.start() + (own.end() if own else 0), key, people)
            taken[m.start():m.end()] = [True] * (m.end() - m.start())
            if who:
                found.append((m.start(), m.end(), who))
    return sorted(found)


def _which(text: str, start: int, key: str, people: dict[str, dict[str, Any]]) -> str | None:
    """The one person a name at ``start`` means. A shared name needs its qualifier, unless the shot has only one of them."""
    group = [key, *people[key]["shared"]]
    if len(group) == 1:
        return key
    young, grown = [k for k in group if people[k]["young"]], [k for k in group if not people[k]["young"]]
    before = text[max(0, start - 14):start]
    if _YOUNG_BEFORE.search(before):
        return young[0] if len(young) == 1 else None
    if _GROWN_BEFORE.search(before):
        return grown[0] if len(grown) == 1 else None
    cast = [k for k in group if people[k]["cast"]]
    return cast[0] if len(cast) == 1 else None  # one person in two states, of whom the shot has one ("Mira", now blind)


def _settled(text: str, people: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """``people`` with a shared name that the shot qualifies one way only ("the present-day Narin ... Narin reaches out")
    read as that person."""
    meant = {who for _, _, who in mentions(text, people) if people[who]["shared"]}
    out = dict(people)
    for who in meant:
        if not meant & set(people[who]["shared"]):
            for other in people[who]["shared"]:
                out[other] = {**out[other], "shared": [k for k in out[other]["shared"] if k != who], "names": [
                    n for n in out[other]["names"] if n.strip().lower() != _bare(n)]}
            out[who] = {**out[who], "shared": []}
    return out


# --- what the words say of the picture ----------------------------------------------------------------------------------


def _clauses(text: Any) -> list[str]:
    return [c for c in _CLAUSE.split(str(text or "")) if c and c.strip()]


def _left_out(clause: str) -> bool:
    """Whether the clause says somebody is out of the picture, and not only their head or their feet."""
    return bool(_OUT.search(clause)) and not _FRAMED_OUT_PART.search(clause)


def placed(shot: dict[str, Any], people: dict[str, dict[str, Any]]) -> dict[str, dict[str, str]]:
    """``{entity ID: {"screen", "depth"}}``: where in the picture the composition (then the first words) puts each person.
    The first thing said of somebody counts; a side goes with the next person it can mean, else with the one before it."""
    out: dict[str, dict[str, str]] = {}
    for field in ("composition", "entry_state"):
        if english_text.is_english(str(shot.get(field) or "")):
            _placed_english(str(shot[field]), people, out)
            continue
        for clause in _clauses(shot.get(field)):
            if _left_out(clause):
                continue
            names = [(s, e, k) for s, e, k in mentions(clause, people)]
            groups = [(m.start(), m.end()) for m in _GROUP.finditer(clause)]
            sides = [m for m in _SIDE.finditer(clause) if not _THING_SIDE.match(clause[m.end():]) and (
                _of_the_picture(clause, m) or any(re.fullmatch(r"(?:와|과)\s", clause[e:m.start()]) for _s, e, _k in names if e < m.start()))]
            placed_here = [(s, e, k) for s, e, k in names if _is_placed(clause, s, e, names)]
            for i, m in enumerate(sides):
                until = sides[i + 1].start() if i + 1 < len(sides) else len(clause)
                if _far_end(clause, m, placed_here):
                    continue
                side = _SIDES[(m.group("ko") or m.group("en")).lower()]
                depth = next((d for d, p in _DEPTHS if p.search(m.group("ko_before") or m.group("ko_depth") or m.group("en_depth") or "")), "")
                after = [(s, e, k) for s, e, k in placed_here if m.end() <= s < until]
                group = next((g for g in groups if m.end() <= g[0] < until), None)
                before = [(s, e, k) for s, e, k in placed_here if s < m.start() and m.start() - e <= 12]
                if group and (not after or group[0] < after[0][0]):
                    for k in people:
                        out.setdefault(k, {"screen": side, "depth": depth, "group": "yes"})
                elif after:
                    _say(out, after[0][2], side, depth)
                elif before and (i == 0 or sides[i - 1].end() <= before[-1][0]):
                    _say(out, before[-1][2], side, depth)
    return out


def _placed_english(text: str, people: dict[str, dict[str, Any]], out: dict[str, dict[str, str]]) -> None:
    """The same from English sentences, where a side stands before whom it places or after them."""
    for sentence in re.split(r"(?<=[.!?;])\s+|\n+", text):
        names = [(s, e, k) for s, e, k in mentions(sentence, people) if not _left_out(_around(sentence, s))
                 and (not re.match(r"['’]s\s", sentence[e:]) or _FIGURE_EN.match(sentence[e:]))]  # a hand of hers is not where she is
        groups = [(m.start(), m.end(), "") for m in _GROUP.finditer(sentence)]
        sentence = _WAY_EN.sub(lambda m: m.group(1) + "~" * len(m.group(2)), sentence)  # "leans from the right to the left of the frame"
        for who, side, depth in english_text.on_a_side(sentence, sorted([*names, *groups])):
            if who:
                _say(out, who, side, depth)
            else:
                for k in people:
                    out.setdefault(k, {"screen": side, "depth": depth, "group": "yes"})


def _far_end(clause: str, m: re.Match[str], people_here: list[tuple[int, int, str]]) -> bool:
    """Whether a side is only where a way across the picture leads: where somebody reaches or goes, not where they are."""
    before, after = clause[:m.start()], clause[m.end():]
    next_one = next((s for s, _e, _k in people_here if s >= m.end()), None)
    if _WAY_BEFORE.search(before):
        return next_one is None or not _OWN_PLACE.match(clause[m.end():next_one])
    if _WAY_STARTED.search(before) and _GOES_THERE.match(after):
        return True
    toward = _TOWARD.match(after)
    return bool(toward) and (next_one is None or next_one >= m.end() + toward.end())


def _around(sentence: str, at: int) -> str:
    """The part of a sentence between commas that holds ``at``."""
    return sentence[sentence.rfind(",", 0, at) + 1:(sentence.find(",", at) + 1 or len(sentence) + 1) - 1]


def _of_the_picture(clause: str, m: re.Match[str]) -> bool:
    """Whether a side is a side of the picture, and not of something in it."""
    if m.group("en"):
        return True
    if re.match(r"(?:화면|프레임)", m.group(0)) or m.group("ko_before"):
        return True
    if re.search(r"(?:화면|프레임|구도|투\s*샷|클로즈업)", clause[:m.start()][-6:]):
        return True
    return bool(_OF_THE_PICTURE.search(clause[:m.start()][-8:])) and not re.search(r"[가-힣]\s$", clause[:m.start()][-2:]) or \
        bool(re.search(r"(?:은|는|이|가|을|를|에|에서|로|고|며|면|게|해)\s$", clause[:m.start()][-4:]))


def _is_placed(clause: str, start: int, end: int, names: list[tuple[int, int, str]]) -> bool:
    """Whether the sentence is about the person named at ``start``, describes their figure, or puts them somewhere."""
    rest = clause[end:]
    if not re.search(r"[가-힣]", clause[start:end]) or english_text.is_english(clause):
        if re.match(r"['’]s\s", rest):
            return bool(_FIGURE_EN.match(rest))
        if _FIGURE_OF_EN.search(clause[:start]):
            return True
        if _EN_OBJECT.search(clause[:start]):
            return False
        return True
    if _SUBJECT.match(rest) or _FIGURE.match(rest) or _PLACED.match(rest) or _ENDS.match(rest) or _THEN_A_SIDE.match(rest):
        return True
    joined = _WITH.match(rest)
    if joined:
        following = next(((s, e) for s, e, _ in names if 0 <= s - (end + joined.end()) <= 12), None)
        return bool(following) and _is_placed(clause, *following, names)
    return False


def _say(out: dict[str, dict[str, str]], who: str, side: str, depth: str) -> None:
    if who not in out or out[who].get("group"):
        out[who] = {"screen": side, "depth": depth}
    elif depth and not out[who]["depth"] and out[who]["screen"] == side:
        out[who] = {"screen": side, "depth": depth}


# Whoever watches a dream from outside it is its camera (``rc3_watchers``): "화면에 나오지 않고 카메라 자리에서", "얼굴과 몸은 나오지
# 않고 오른손만", "off screen", "only her hand comes into the frame".
_NOT_SEEN = re.compile(
    r"화면(?:에는?|에서는?)\s*(?:나오지|보이지|등장하지|드러나지)\s*않|화면\s*(?:밖|바깥)에서|(?:얼굴|몸|모습)[^.。]{0,10}(?:나오지|보이지|드러나지)\s*않"
    r"|\b(?:off[- ]?(?:screen|camera)|out of (?:the )?(?:frame|picture|shot|view)|unseen)\b"
    r"|(?<!screen )(?<!display )(?<!letter )\b(?:is|are|stays?|remains?)\s+(?:not|never)\s+(?:seen|shown|in (?:the )?(?:frame|picture|shot))\b"
    r"|\bonly (?:her|his|their|[\w’']+[’']s) (?:own )?(?:right |left )?(?:hands?|arms?|forearms?|hand and forearm)\b[^.]{0,40}\b(?:frame|picture|shot|edge)\b", re.I)


def _seen_acting(shot: dict[str, Any]) -> set[str]:
    """Who acts in the shot where the camera sees them: not somebody all of whose acting is said to be out of the picture
    (shot 1-4, 2026-12-20: the dream is seen through her eyes; her voice and her hand alone do not put her in it)."""
    said: dict[str, list[str]] = {}
    for act in shot.get("acting") or []:
        if isinstance(act, dict):
            said.setdefault(str(act.get("actor_ref")), []).append(str(act.get("instruction") or ""))
    return {who for who, texts in said.items() if not all(_NOT_SEEN.search(t) for t in texts)}


def shown(shot: dict[str, Any], people: dict[str, dict[str, Any]]) -> tuple[set[str], set[str], bool]:
    """``(in the picture, named anywhere in the shot, whether a group word is used)``. In the picture: whom the first words
    are about, or whom the composition is about while they also act in the shot; nobody is put beside somebody whom the
    composition has alone."""
    acts = _seen_acting(shot)
    first, framed, anywhere = set(), set(), set()
    group = False
    for field in ("entry_state", "composition", "focus", "exit_state"):
        for clause in _clauses(shot.get(field)):
            names = mentions(clause, people)
            anywhere |= {k for _, _, k in names}
            group = group or bool(_GROUP.search(clause))
            if _left_out(clause) or field not in ("entry_state", "composition"):
                continue
            who = {k for s, e, k in names if _is_placed(clause, s, e, names)}
            if field == "entry_state":
                first |= who
            else:
                framed |= who
    for a in shot.get("acting") or []:
        if isinstance(a, dict):
            anywhere |= {k for _, _, k in mentions(str(a.get("instruction") or ""), people)}
    if _ALONE.search(str(shot.get("composition") or "")) and len(framed) == 1:
        return framed, anywhere | (acts & set(people)), False
    return first | (framed & acts), anywhere | (acts & set(people)), group


# Beside which thing of the place somebody stands: "낮은 나무 울타리 옆에 나린이 서서", "Jun waits in front of the old tree".
_BY_KO = re.compile(r"^\s*(?:바로\s*)?(?:앞|옆|곁|밑|아래)(?:쪽)?(?:에|에서|의)?(?=\s)")
_STANDS_KO = re.compile(r"^[^.。]{0,24}?(?:서\s*있|서서|섰|선\s|서\s|앉|기대|멈|기다|$)")
_PUT_THERE_KO = re.compile(r"놓|걸린|걸려|있던\s|있는\s(?:[가-힣]+(?:을|를)\s)|(?:을|를)\s")
_BY_EN = r"(?:in front of|beside|next to|by|near|under|beneath|against|before)\s+(?:the|a|an|his|her|their)\s+(?:[\w'’-]+\s+){0,3}?$"
_BY_AFTER_EN = re.compile(r"^(?:['’]s\s+(?:silhouette|figure|outline|shape))?(?:\s+(?!and\b|who\b|looks?\b|runs?\b|walks?\b|points?\b|sees?\b)[\w'’-]+){0,6}?\s+" + _BY_EN, re.I)
_BY_FIRST_EN = re.compile(r"(?:^|[.;]\s+|\band\s+|,\s+)" + _BY_EN, re.I)


def stands_by(shot: dict[str, Any] | None, record: dict[str, Any], people: dict[str, dict[str, Any]]) -> dict[str, str]:
    """``{entity ID: the ID of the thing they stand by}`` when the shot opens, as its first words, then its composition, say
    it. Things of the place only, never a door (its sides are staging's); the first thing said of somebody counts."""
    doors = {str(o.get("openingId")) for o in record.get("openings") or []}
    names = [(p, k) for p, k in rc3_step4_words._names(record) if k not in doors]
    out: dict[str, str] = {}
    for field in ("entry_state", "composition"):
        for clause in re.split(r"(?<=[.!?。;])\s+|\n+" if english_text.is_english(str((shot or {}).get(field) or "")) else r"(?<=[.!?。;,])\s+|\n+",
                               str((shot or {}).get(field) or "")):
            english, rest = english_text.is_english(clause), clause
            who = [x for x in mentions(clause, people) if _is_placed(clause, x[0], x[1], mentions(clause, people))]
            for pattern, key in names:
                m = re.search(pattern, rest, re.I)
                if not m:
                    continue
                rest = rest[:m.start()] + " " * (m.end() - m.start()) + rest[m.end():]
                found = _by_english(clause, m, who) if english else _by_korean(clause, m, who) or _whose_place(clause, m, mentions(clause, people))
                if found:
                    out.setdefault(found, key)
    return out


def _by_korean(clause: str, m: re.Match[str], who: list[tuple[int, int, str]]) -> str | None:
    by = _BY_KO.match(clause[m.end():])
    if not by:
        return None
    end = m.end() + by.end()
    after = next((x for x in who if x[0] >= end), None)
    if after:  # "느티나무 앞 역광 속에서 남자아이의 실루엣이"
        return None if _PUT_THERE_KO.search(clause[end:after[0]]) or after[0] - end > 30 else after[2]
    before = next((x for x in reversed(who) if x[1] <= m.start()), None)  # "미나가 신발장 옆에 서 있다"
    if before and not re.search(r"[가-힣](?:고|며|면서|자)\s|(?:을|를)\s", clause[before[1]:m.start()]) and _STANDS_KO.match(clause[end:]):
        return before[2]
    return None


def _whose_place(clause: str, m: re.Match[str], named: list[tuple[int, int, str]]) -> str | None:
    """"책상 앞의 준호를 바라본다", "책상 앞에 선 준호에게": where they stand, whatever the sentence does with them."""
    by = re.match(r"\s*(?:바로\s*)?(?:앞|옆|곁|밑|아래)(?:의|에\s*(?:선|앉은|서\s*있는|앉아\s*있는|기대어?\s*선))\s+", clause[m.end():])
    return next((k for s, _e, k in named if by and s == m.end() + by.end()), None)


def _by_english(clause: str, m: re.Match[str], who: list[tuple[int, int, str]]) -> str | None:
    before = next((x for x in reversed(who) if x[1] <= m.start()), None)
    if before and _BY_AFTER_EN.match(clause[before[1]:m.start()]):
        return before[2]
    after = next((x for x in who if x[0] >= m.end()), None)
    if after and _BY_FIRST_EN.search(clause[:m.start()]) and re.match(r"^(?:,)?\s+(?:(?:stands?|waits?|sits?|is)\s+)?(?:the\s+)?(?:[\w-]+\s+)?$", clause[m.end():after[0]]):
        return after[2]
    return None


# --- one shot ------------------------------------------------------------------------------------------------------------


def _all_words(shot: dict[str, Any]) -> str:
    return "\n".join([*(str(shot.get(f) or "") for f in ("entry_state", "composition", "focus", "exit_state")),
                      *(str(a.get("instruction") or "") for a in shot.get("acting") or [] if isinstance(a, dict))])


def _frame_of(shot: dict[str, Any], staged: dict[str, Any], state: dict[str, Any],
              people: dict[str, dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """``(in_frame as the words have it, what changed, who they want that the scene does not have there)``."""
    people = _settled(_all_words(shot), people)
    wanted, named, group = shown(shot, people)
    where = placed(shot, people)
    characters = state.get("characters") or {}
    present = {k for k, c in characters.items() if c.get("present", True) and c.get("zone")}
    before = [dict(i) for i in staged.get("in_frame") or []]
    ids = [i.get("entity_id") for i in before]
    heard = {str(a.get("actor_ref")) for a in shot.get("acting") or [] if isinstance(a, dict)} - _seen_acting(shot)
    heard -= {k for f in ("entry_state", "composition") for c in _clauses(shot.get(f)) if not _left_out(c)
              for s, e, k in mentions(c, people) if _is_placed(c, s, e, mentions(c, people))}
    changed: list[dict[str, Any]] = []
    out: list[dict[str, Any]] = []
    for item in before:
        who = item.get("entity_id")
        others = [i for i in ids if i != who]
        if (who in people and others and who in heard) or (
                who in people and who not in named and not group and any(o in wanted for o in others)):
            changed.append({"what": "left_out", "who": who})
            continue
        out.append(item)
    missing = [k for k in people if k in wanted and k not in ids]
    for who in missing:
        if who in present:
            out.append({"entity_id": who, "depth": "mid", "screen": "center"})
            changed.append({"what": "put_in", "who": who})
    crowd = [i for i in out if (where.get(i.get("entity_id")) or {}).get("group")
             and (where.get(i.get("entity_id")) or {}).get("screen") in ("left", "right")]
    sided = {k for k, w in where.items() if w["screen"] != "center"}
    for item in out:
        said = where.get(item.get("entity_id"))
        if not said or (said["screen"] == "center" and len(out) > 1 and not said.get("group")
                        and not sided & {i.get("entity_id") for i in out if i is not item}):
            continue  # "in the middle" beside somebody whose side is not said: both may be there, so staging's sides stay
        new = {"screen": said["screen"], **({"depth": said["depth"]} if said["depth"] else {})}
        if said.get("group"):
            if len(crowd) != 2 or len(out) < 3:
                continue  # a group on one side says something only beside somebody else
            outer = max(crowd, key=lambda i: ({"left": 0, "center": 1, "right": 2}.get(str(i.get("screen")), 1)) *
                        (1 if said["screen"] == "right" else -1))
            new["screen"] = said["screen"] if item is outer else "center"
        old = {k: item.get(k) for k in new}
        if old != new:
            item.update(new)
            if not any(c["who"] == item["entity_id"] and c["what"] == "put_in" for c in changed):
                changed.append({"what": "moved", "who": item["entity_id"], "from": old, "to": new})
    if len({i.get("screen") for i in out}) < len(out) == 2 and out[0].get("screen") == out[1].get("screen") \
            and any(c["what"] in ("moved", "put_in") for c in changed) and out[0].get("screen") != "center":
        return before, [], [k for k in missing if k not in present]  # two on one side: not read surely
    return out, changed, [k for k in missing if k not in present]


def _opened(shot: dict[str, Any], staged: dict[str, Any], state: dict[str, Any]) -> tuple[int, str] | None:
    """``(event index, position)`` of the one door the shot's first words have open while staging opens it only during the
    shot. Only its first physical event, so nothing else of the scene moves; None for anything less sure."""
    entry = str(shot.get("entry_state") or "")
    if not rc3_step4_words._OPENS.search(entry) or rc3_step4_words._SHUT.search(entry):
        return None
    events = staged.get("events") or []
    doors = state.get("openings") or {}
    opens = [i for i, e in enumerate(events) if e.get("verb") == "open" and e.get("target") in doors]
    if len(opens) != 1 or str(doors.get(events[opens[0]]["target"]) or "") != "closed":
        return None
    if any(e.get("verb") not in ("reblock", "change_outfit") for e in events[:opens[0]]):
        return None
    return opens[0], "ajar" if _AJAR.search(entry) else "open"


# A thing the first words lay down somewhere: it is what lies, rests or has been put there, and never on a hand.
_LIES_KO = r"(?:놓여|놓인|올려져|올려진|얹혀|얹힌|떨어져|뒹굴)"
_LAID_KO = re.compile(r"^(?:이|가|은|는|도)(?![가-힣])(?P<where>[^.。,]{0,40}?)" + _LIES_KO)
_LAID_BEFORE_KO = re.compile(r"(?P<where>[^.。,]{0,30}?)(?:놓인|놓여\s*있는|올려진|얹힌|떨어져\s*있는)\s+(?:[가-힣]+\s+){0,2}?$")
_LAID_EN = re.compile(r"^(?P<where>\s+(?:(?:is|was|still|just|now|face[- ](?:up|down))\s+){0,2}(?:lies|lying|rests|resting|sits|sitting|left|placed|put|buzzes|rings|"
                      r"buzzing|ringing|vibrates|vibrating)\s+(?:[\w'-]+\s+){0,4}?(?:on|beside|by|next to|near|under|at)\s+(?:[\w'-]+\s*){1,3})", re.I)
_CARRIED_EN = re.compile(r"(?:\b(?:with|hold\w*|grip\w*|clutch\w*|clasp\w*|carr\w+|to|at|of)|(?<=\w )and)\s+(?:(?:the|a|an|her|his|their)\s+)?(?:[\w'-]+\s+){0,2}$", re.I)
_A_HAND = re.compile(r"손(?!잡이|목시계|수건|전등|거울|님|가방)|품|\b(?:hands?|palms?|fingers?|fists?|arms?|lap)\b", re.I)


def _item_words(names: list[str]) -> list[str]:
    """What the words may call a thing: its names' last word, and the other plain words for the same thing."""
    out: list[str] = []
    for name in names:
        tail = (str(name).split(",")[0].split() or [""])[-1].strip(".")
        concept = rc4_shot_contract._CONCEPT_OF.get(tail.lower())
        out += [tail, *(rc4_shot_contract.CONCEPTS[concept] if concept else ())]
    return [w for w in dict.fromkeys(out) if len(w) > 1]


def laid_down(entry: str, names: list[str]) -> bool:
    """Whether the first words have this thing lying somewhere, not in a hand: "베개 옆에는 휴대폰이 놓여 있다", "her phone lies beside
    the pillow". Nothing is guessed from a thing that is only named."""
    words = sorted(_item_words(names), key=len, reverse=True)
    if not words:
        return False
    for m in re.finditer("|".join(rf"(?<![가-힣A-Za-z]){re.escape(w)}(?![A-Za-z])" for w in words), entry, re.I):
        before, after = entry[:m.start()], entry[m.end():]
        here = re.split(r"[.。,]", before)[-1]
        if (ko := _LAID_KO.match(after)) and not _A_HAND.search(f"{here} {ko['where']}"):
            return True
        if (ko := _LAID_BEFORE_KO.search(before)) and not _A_HAND.search(ko["where"]):
            return True
        if (en := _LAID_EN.match(after)) and not _CARRIED_EN.search(here) and not _A_HAND.search(en["where"]):
            return True
    return False


def _laid(shot: dict[str, Any], state: dict[str, Any], direction_doc: dict[str, Any]) -> list[tuple[str, str]]:
    """``[(thing, whose hand)]``: what staging has in a hand when the shot opens and the first words have lying somewhere."""
    entry = str(shot.get("entry_state") or "")
    described = {str(a.get("asset_id"))[len("ITEM:"):]: str(a.get("description") or "") for a in direction_doc.get("assets") or []
                 if isinstance(a, dict) and str(a.get("asset_id") or "").startswith("ITEM:")}
    return [(pid, str(p["holder"])) for pid, p in (state.get("props") or {}).items()
            if p.get("holder") and (p.get("carry") or "hand") == "hand"
            and laid_down(entry, [n for n in (described.get(pid), p.get("description")) if n])]


def _with_laid(staged: dict[str, Any], laid: list[tuple[str, str]]) -> dict[str, Any]:
    """The staged shot whose first picture has these things beside the person, not in their hand. Nothing staged moves: the
    walk goes on from staging's own state, so every later moment stays as it was."""
    return {**staged, LAID_AT_START: [pid for pid, _ in laid]}


def _with_door(staged: dict[str, Any], index: int, position: str) -> dict[str, Any]:
    if position == "ajar":
        return {**staged, DOOR_AT_START: {staged["events"][index]["target"]: "ajar"}}
    return {**staged, "events": [{**e, AT_CUT: True} if i == index else e for i, e in enumerate(staged["events"])]}


# Where a thing was kept, at the end of its name in English and before it in Korean: "Narin's smartphone kept in her pocket".
_KEPT_EN = re.compile(
    r"[\s,]+(?:(?:kept|tucked|stored|stowed|stashed|stuffed|slipped|carried|hidden|held|placed|left|lying|resting|sitting)\s+(?:\w+\s+)?"
    r"(?:in|inside|into|on|under|beneath|beside|by|near|next to|between|at)\b[^,;()]*|"
    r"(?:in|inside)\s+(?:his|her|their|the|a)\s+(?:[\w'’-]+\s+){0,3}(?:pocket|bag|backpack|purse|handbag|drawer|hand)s?)\s*\.?$", re.I)
_KEPT_KO = re.compile(
    r"^(?:[^\s,]+\s+){0,3}?[^\s,]+에\s+(?:넣어\s*(?:둔|놓은)|넣은|들어\s*있는|놓아\s*둔|놓인|놓여\s*있는|꽂아\s*둔|꽂힌|숨겨\s*둔|숨긴|보관(?:한|된|하는)|둔)\s+|"
    r"^(?:[^\s,]+\s+){0,2}?(?:[^\s,]*(?:주머니|호주머니|가방|배낭|서랍|손))\s*(?:속|안)(?:의|에\s*있는)?\s+")


def plain_name(description: Any) -> str:
    """A thing's name without where it was kept: the phone "kept in her pocket" is in her hand now, and the request asked for
    both. What somebody wears keeps its words ("worn on her shoulder")."""
    text = str(description or "").strip()
    bare = _KEPT_EN.sub("", _KEPT_KO.sub("", text)).strip(" ,")
    return bare if len(bare) > 1 else text


def _in_a_hand(graphs: dict[str, Any]) -> set[str]:
    """The things somebody has in a hand at some moment of some scene: where they were kept is not their name."""
    out: set[str] = set()
    for entry in graphs.values():
        graph = (entry or {}).get("graph") if isinstance(entry, dict) else None
        if not graph or entry.get("error"):
            continue
        try:
            states = sg.walk(graph)[0]  # the last one is how the scene ends
        except Exception:  # noqa: BLE001 - that scene is left as it is
            continue
        out |= {pid for state in states for pid, p in ((state or {}).get("props") or {}).items()
                if p.get("holder") and (p.get("carry") or "hand") == "hand"}
    return out


def _renamed(graph: dict[str, Any], held: set[str]) -> dict[str, Any]:
    """The graph with ``plain_name`` for the things in ``held``, in staging's entry and in the verified one its readers walk
    from; the graph itself when no name says where its thing was kept."""
    def props(entry: Any) -> Any:
        mine = entry.get("props") if isinstance(entry, dict) else None
        if not isinstance(mine, dict):
            return entry
        new = {k: {**p, "description": plain_name(p["description"])} if k in held and isinstance(p, dict) and p.get("description")
               and plain_name(p["description"]) != p["description"] else p for k, p in mine.items()}
        return {**entry, "props": new} if new != mine else entry

    def listed(entry: Any) -> Any:
        mine = entry.get("props") if isinstance(entry, dict) else None
        if not isinstance(mine, list):
            return props(entry)
        new = [{**p, "description": plain_name(p["description"])} if isinstance(p, dict) and p.get("prop_id") in held and p.get("description")
               else p for p in mine]
        return {**entry, "props": new} if new != mine else entry

    out = graph
    scene = sg._scene(graph)
    for key in ("entry_state", "entry"):
        if isinstance(scene.get(key), dict) and (new := listed(scene[key])) is not scene[key]:
            scene = {**scene, key: new}
    if scene is not sg._scene(graph):
        out = {**out, "scene": scene}
    for key, stamp in graph.items():
        reader = stamp.get("reader") if isinstance(stamp, dict) else None
        if isinstance(reader, dict) and (new := props(reader.get("entry"))) is not reader.get("entry"):
            out = {**out, key: {**stamp, "reader": {**reader, "entry": new}}}
    return out


# A close-up of something that is nobody's face: the words name a part of somebody, or of a thing, and no face at all.
_A_FACE = re.compile(r"얼굴|표정|눈(?:빛|매|가|동자|썹|꺼풀|물|을|이|은|망울|길)|시선|응시|미간|이마|입(?:술|가|꼬리|을|이|매)|미소|뺨|볼(?:이|을|에|우물)|옆모습|앞모습|뒷모습|모습|상체|상반신|전신|바스트|"
                     r"\b(?:faces?|eyes?|eyebrows?|brows?|gaz\w+|star(?:e|es|ing)|looks?|looking|expression\w*|lips?|mouth|smil\w+|frown\w*|cheeks?|forehead|tears?|portrait|"
                     r"profile|head|bust|upper body|torso|shoulders?)\b", re.I)
_A_PART = re.compile(r"발(?:이|을|등|끝|목|뒤꿈치|자국|로|과|은|에)|신발(?!장)|운동화|구두|부츠|슬리퍼|손(?:이|을|가락|끝|목|잡이|바닥|등|과|은|에|으로)|바닥|문턱|문틈|하단|밑단|소매|화면만|"
                     r"\b(?:shoes?|boots?|sneakers?|heels?|foot|feet|toes?|hands?|fingers?|fingertips?|wrists?|sleeves?|hem|floor|threshold|handle|doorknob|knob|gap|keyhole|insert(?: shot)?)\b", re.I)


def names_a_face(words: str) -> bool:
    """Whether these words name a face, what it does or the upper body."""
    return bool(_A_FACE.search(words))


def on_a_detail(shot: dict[str, Any], staged: dict[str, Any], state: dict[str, Any]) -> bool:
    """Whether the words have a close-up of a thing or of a part of somebody (shoes at a threshold, a hand on a handle): the
    camera looks at nobody, the words name such a part, and no face is named anywhere in the shot's first picture or acting.
    The size alone asked for a face that "fills most of the frame" in a picture of a door's lower edge."""
    camera = staged.get("camera") or {}
    toward = camera.get("toward")
    if str(camera.get("size") or "").upper() not in ("CU", "ECU") or not toward or toward in (state.get("characters") or {}):
        return False
    words = "\n".join([*(str(shot.get(f) or "") for f in ("entry_state", "composition", "focus")),
                       *(str(a.get("instruction") or "") for a in shot.get("acting") or [] if isinstance(a, dict))])
    return bool(_A_PART.search(words)) and not _A_FACE.search(words)


def _door_at(graph: dict[str, Any], shots: list[dict[str, Any]], index: int, door: str) -> str | None:
    """Where the walk of these shots has the door at the start of one of them (None: they cannot be walked)."""
    try:
        state = sg.walk({**graph, "scene": {**sg._scene(graph), "shots": shots}})[0][index]
    except Exception:  # noqa: BLE001 - the scene then stays as staged
        return None
    return str((state.get("openings") or {}).get(door) or "")


def _is_agreed(direction_doc: dict[str, Any]) -> bool:
    """Whether ``agreed`` made this copy. The record stored on a checked Direction (``summary``, with its schema) is not that:
    read as if it were, every Direction checked since would have been drawn as staged, against its own words."""
    made = direction_doc.get("shotAgreement")
    return isinstance(made, dict) and "schema" not in made


def _looks_at_those_left(staged: dict[str, Any], changes: list[dict[str, Any]], state: dict[str, Any]) -> str | None:
    """What the camera looks at once whom it was turned to is out of the picture: where the others stand, or the first of
    them. A shot's subject counts as seen (``rc3_shot_spec``), so she came back into the dream as it (shot 1-4)."""
    gone = {c["who"] for c in changes if c.get("what") == "left_out"}
    if (staged.get("camera") or {}).get("toward") not in gone:
        return None
    who = [str(i.get("entity_id")) for i in staged.get("in_frame") or []]
    zones = {((state.get("characters") or {}).get(w) or {}).get("zone") for w in who}
    return (next(iter(zones)) if len(zones) == 1 else None) or (who[0] if who else None)


def _side_by_side(in_frame: list[dict[str, Any]], state: dict[str, Any]) -> list[dict[str, Any]]:
    """Those left, who stand at one spot: how far back each was drawn was told beside whoever is gone (a child in the boy's
    arms was "far back")."""
    zones = {((state.get("characters") or {}).get(i.get("entity_id")) or {}).get("zone") for i in in_frame}
    return [{**i, "depth": "mid"} for i in in_frame] if len(zones) == 1 and len(in_frame) > 1 else in_frame


def agreed(direction_doc: dict[str, Any] | None, said_names: dict[str, str] | None = None) -> dict[str, Any] | None:
    """The loaded Direction whose scene graphs say what its words say (a copy along the changed path; never stored), with
    ``shotAgreement``: ``{shot_id: [what was changed]}``. The document itself when they agree already, and for a Direction
    whose staging is not its own (``graph_is_current``)."""
    if not isinstance(direction_doc, dict) or _is_agreed(direction_doc) or not sg.graph_is_current(direction_doc):
        return direction_doc
    record: dict[str, list[dict[str, Any]]] = {}
    graphs = dict(direction_doc.get("sceneGraphs") or {})
    held, renamed = _in_a_hand(graphs), False
    for key, entry in graphs.items():
        graph = (entry or {}).get("graph")
        if not graph or entry.get("error"):
            continue
        if (named := _renamed(graph, held)) is not graph:
            graphs[key] = entry = {**entry, "graph": named}
            graph, renamed = named, True
        shots = list(sg._scene(graph).get("shots") or [])
        try:
            states = sg.walk(graph)[0]
        except Exception:  # noqa: BLE001 - a scene nobody could walk is left as it is; its own errors say so
            continue
        new_shots, touched = [], False
        for staged, state in zip(shots, states, strict=False):
            shot_id = str(staged.get("shot_id"))
            shot = rc3_step4_words.shot_of(direction_doc, shot_id)
            if not rc3_step4_words.has_words(shot):
                new_shots.append(staged)
                continue
            # Stage 5: the picture approved in Step 4 says who is in it, where, and how the doors are; the words are not asked again
            picture = (direction_doc.get(rc3_first_picture.PICTURES) or {}).get(shot_id)
            if picture is not None:
                from app.core import (
                    rc4_approved_picture,  # noqa: PLC0415 - it reads the comparison, which reads this module
                )

                new, changes = rc4_approved_picture.staged_as(staged, picture), []
            else:
                frame, changes, _ = _frame_of(shot, staged, state, people_of(direction_doc, shot_id, said_names))
                new = {**staged, "in_frame": frame} if changes else staged
            if aim := _looks_at_those_left(new, changes, state):
                new = {**new, "camera": {**(staged.get("camera") or {}), "toward": aim}}
                new["in_frame"] = _side_by_side(new["in_frame"], state)
            # A continuous shot begins as the one before it ends, so no door opens between them: it opens in the shot, as staged,
            # and ``findings`` asks a person about the words.
            goes_on = bool(new_shots) and (staged.get("transition_in") or {}).get("kind") == "continuous"
            door = None if goes_on or picture is not None else _opened(shot, staged, state)
            if door:
                opened = _with_door(new, *door)
                target = staged["events"][door[0]]["target"]
                if _door_at(graph, [*new_shots, opened, *shots[len(new_shots) + 1:]], len(new_shots), target) == door[1]:
                    new, changes = opened, [*changes, {"what": "door_open", "door": target, "to": door[1]}]
            if laid := _laid(shot, state, direction_doc):
                # the words lay down what staging has in a hand: the picture, its check and the clip's first frame then agree
                new = _with_laid(new, laid)
                changes = [*changes, *({"what": "laid_down", "item": pid, "from": who} for pid, who in laid)]
            if on_a_detail(shot, staged, state):
                new = {**new, "camera": {**((new if picture is not None else staged).get("camera") or {}), DETAIL: True}}
                changes = [*changes, {"what": "on_a_detail"}]
            if picture is not None and new is not staged:
                changes = [*changes, {"what": "approved_picture"}]
            if changes:
                record[shot_id], touched = changes, True
            new_shots.append(new)
        if touched:
            graphs[key] = {**entry, "graph": {**graph, "scene": {**sg._scene(graph), "shots": new_shots}}}
    return {**direction_doc, "sceneGraphs": graphs, "shotAgreement": record} if record or renamed else direction_doc


def loaded(direction_doc: dict[str, Any] | None, storyboard_doc: dict[str, Any] | None,
           said_names: dict[str, str] | None, approved: bool | set[str] = False) -> dict[str, Any] | None:
    """The Direction every step after Step 4 reads: a person's edits of the shown words, then ``agreed``, with the names the
    words use (``SAID_NAMES``, for the place plan's camera; never stored). ``approved`` (stage 5, a picture's readers only): with the
    first pictures approved in Step 4, read before those edits: words changed on the storyboard page move nobody. A set (stage 6, a
    clip's readers): those of these shots only."""
    pictures: dict[str, Any] = {}
    if approved:
        from app.core import rc4_approved_picture  # noqa: PLC0415 - as above

        pictures = rc4_approved_picture.of_direction(direction_doc)
        if approved is not True:
            pictures = {k: p for k, p in pictures.items() if k in approved}
    direction_doc = rc4_frame_words.with_edits(direction_doc, storyboard_doc)
    made = agreed({**direction_doc, rc3_first_picture.PICTURES: pictures} if pictures else direction_doc, said_names)
    return {**made, SAID_NAMES: said_names} if isinstance(made, dict) and said_names else made


def enabled(settings: Any) -> bool:
    """Where the words win, the place plan draws the rest; without it the keyframe is asked for in the storyboard's text."""
    return bool(settings.rc4_shot_agreement_enabled and settings.rc3_place_plan_enabled)


# --- what still differs -------------------------------------------------------------------------------------------------


def findings(direction_doc: dict[str, Any] | None, said_names: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """``[{code, shotId, ...}]`` in the Direction's order: what no rule above can settle, from the Direction as it is
    stored. Each needs a person: the shot read with another scene, or a reason to go on."""
    if not isinstance(direction_doc, dict) or not sg.graph_is_current(direction_doc):
        return []
    doc = rc3_camera_side.with_stands(agreed(direction_doc, said_names)) or direction_doc
    out: list[dict[str, Any]] = []
    for shot in (doc.get("direction") or {}).get("shots") or []:
        shot_id = str(shot.get("shot_id") or "")
        graph = sg._current_graph_with(doc, shot_id)
        if graph is None or not rc3_step4_words.has_words(shot):
            continue
        shots = sg._scene(graph).get("shots") or []
        index = next(i for i, s in enumerate(shots) if s.get("shot_id") == shot_id)
        try:
            state = sg.walk(graph)[0][index]
        except Exception:  # noqa: BLE001 - as above
            continue
        english = sg.names_for_shot(doc, shot_id) or {}
        out += [{"code": START_STATE, "shotId": shot_id, "who": english.get(f["who"]) or f["who"], "change": f["change"],
                 "words": f["said"]} for f in rc4_start_state.found(shot, said_names or english)]
        _, _, gone = _frame_of(shot, shots[index], state, people_of(doc, shot_id, said_names))
        out += [{"code": PERSON_NOT_THERE, "shotId": shot_id, "who": english.get(k) or k} for k in gone]
        door = _door_differs(shot, state)
        if door:
            out.append({"code": DOOR_STATE, "shotId": shot_id, **door})
        if set((state.get("openings") or {}).values()) & {"open", "ajar"} and rc3_camera_side.said_both(shot):
            out.append({"code": CAMERA_SIDE, "shotId": shot_id})
    return out


def _door_differs(shot: dict[str, Any], state: dict[str, Any]) -> dict[str, str] | None:
    """The first words against the one door of the scene: ``{"words", "scene"}``, or None when they agree or are unsure."""
    doors = {k: str(v or "") for k, v in (state.get("openings") or {}).items()}
    if len(doors) != 1:
        return None
    position = next(iter(doors.values()))
    said = {cls for _, cls, _ in consistency._door_states(str(shot.get("entry_state") or ""), [{"door": "door"}])}
    entry = str(shot.get("entry_state") or "")
    opened = bool(said & {"open", "open_full", "ajar", "not_closed"}) or bool(rc3_step4_words._OPENS.search(entry))
    shut = "closed" in said
    if opened == shut:
        return None
    if opened and position == "closed":
        return {"words": "open", "scene": "closed"}
    if shut and position in ("open", "ajar"):
        return {"words": "closed", "scene": position}
    return None


def codes(found: list[dict[str, Any]]) -> list[str]:
    return list(dict.fromkeys(f"{PREFIX}{f['code']}:{f['shotId']}" for f in found))


def summary(direction_doc: dict[str, Any] | None, said_names: dict[str, str] | None = None,
            outfits: dict[str, dict[str, str]] | None = None) -> dict[str, Any]:
    """The Direction's ``shotAgreement`` record: what was read from the words (``followed``), and what still differs or
    has no card (``rc4_card_needed``, with the approved ``outfits`` of each scene)."""
    made = agreed(direction_doc, said_names) or {}
    return {"schema": SCHEMA, "directionDigest": (direction_doc or {}).get("directionDigest"),
            "followed": made.get("shotAgreement") if made is not direction_doc else {},
            "open": [*findings(direction_doc, said_names), *rc4_card_needed.findings(made or direction_doc, outfits)]}


def framing_differs(shot: dict[str, Any], camera: dict[str, Any]) -> dict[str, Any] | None:
    """How far the composition's size and angle are from staging's camera: ``{"size", "angle"}`` steps, or None unsaid."""
    size, angle = rc3_key_shots.framing(shot)
    staged_size = consistency.STAGING_SIZE_CLASS.get(str(camera.get("size") or "").upper())
    staged_angle = consistency.STAGING_ANGLE.get(str(camera.get("angle") or ""))
    out = {**({"size": size - staged_size} if size is not None and staged_size is not None else {}),
           **({"angle": angle - staged_angle} if angle is not None and staged_angle is not None else {})}
    return out or None

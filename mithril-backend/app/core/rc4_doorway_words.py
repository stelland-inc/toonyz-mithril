"""What a shot's first picture says about a door, for the shot record's "is this person seen through the doorway"
(``rc4_shot_record_v2``): the doors it has open or closed and how wide, and who stands on a threshold.

Only to notice that the words and staging may differ, never to decide which is right, and nothing else reads it. So it is
wider than the readers that move people and doors (``rc3_step4_words``, ``rc4_shot_agreement``): a question too many costs
a look, one too few settles something nobody decided. It is still words: a sentence it does not know is not seen.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from app.core import rc4_shot_agreement

OPEN, CLOSED = "open", "closed"
WIDE, HALF, NARROW = "wide", "half", "narrow"

# which door: a word of the sentence and a word of the door's own name that mean one kind of door
_KINDS: dict[str, re.Pattern[str]] = {k: re.compile(v, re.I) for k, v in {
    "front": r"현관|대문|\b(?:front|entrance|entry|apartment|main)\b",
    "bath": r"욕실|화장실|\b(?:bath|bathroom|toilet|restroom|washroom)\b",
    "bed": r"침실|안방|방문|\bbedroom\b",
    "closet": r"옷장|벽장|붙박이|\b(?:closet|wardrobe|cupboard|cabinet)\b",
    "balcony": r"베란다|발코니|\b(?:balcony|terrace|veranda)\b",
    "class": r"교실|\bclassroom\b",
    "lift": r"엘리베이터|승강기|\b(?:elevator|lift)\b",
    "roof": r"옥상|\broof(?:top)?\b",
    "car": r"차\s?문|\bcar\b",
    "fridge": r"냉장고|\b(?:fridge|refrigerator|freezer|oven)\b"}.items()}

# a door in Korean: a word that ends in 문 and is one ("창문", "질문", "때문" are not)
_DOOR_KO = (r"(?<![가-힣])(?:현관|철|대|방|안방|뒷|앞|유리|욕실|화장실|침실|교실|옥상|자동|미닫이|여닫이|옷장|베란다|차|냉장고|엘리베이터)?"
            r"문(?:짝|들)?(?:틈|밖|앞|안)?(?:이|가|은|는|을|를|도|의|에|에서|으로|과|와)?(?![가-힣])")
# words that may stand between the door and what is said of it; never another thing that opens and shuts
_BETWEEN_KO = r"(?:(?!창문|입|눈|가방|서랍|상자|옆|앞에|뒤에)[가-힣]+\s+)"
_OPEN_KO = r"(?:열려\s*있|열린\s*채|열린다|열리[며고는면]|열렸|열며|열고|열면서|열어(?!\s*달)|연\s|여는\s|벌어져\s*있)"
_CLOSED_KO = r"(?:(?:닫혀|잠겨)\s*있|(?:닫힌|잠긴)\s*채|닫혔|잠겼)"
# "열린 문", "닫혀 있지 않은 문"
_KO_OF = re.compile(
    rf"(?:(?P<open>열린|열려\s*있는|벌어진|(?:닫혀|잠겨)\s*있지\s*않은|닫히지\s*않은)|"
    rf"(?P<closed>닫힌|닫혀\s*있는|잠긴|잠겨\s*있는|열려\s*있지\s*않은|열리지\s*않은))\s+{_BETWEEN_KO}{{0,3}}?{_DOOR_KO}")
# "문이 열려 있다", "문을 밀어 열며", "문이 닫혀 있지 않다"
_KO_IS = re.compile(rf"{_DOOR_KO}\s*{_BETWEEN_KO}{{0,5}}?(?:(?P<open>{_OPEN_KO})|(?P<closed>{_CLOSED_KO}))(?P<not>지\s*(?:는\s*)?않)?")

_DOOR_EN = r"door(?:s|way)?\b"
_BREAK_EN = r"(?:at|by|in|near|on|to|and|but|behind|through|with|beside|from|while|as|eyes?|mouth|lips|windows?)\b"
_BETWEEN_EN = rf"(?:(?!{_BREAK_EN})[\w'’-]+\s+)"
# "the open front door"; not "to open the door", "doesn't open the door"
_EN_OF = re.compile(rf"(?P<not>\b(?:not|never|without|to|cannot)\s+|n['’]t\s+)?(?:\b(?:half|wide|fully|slightly|partly|partially)[- ]*)?"
                    rf"\b(?:(?P<open>open(?:s|ed|ing)?|ajar)|(?P<closed>closed|shut|locked))\s+{_BETWEEN_EN}{{0,4}}?{_DOOR_EN}", re.I)
# "the door is slightly ajar", "the door is not closed"
_EN_IS = re.compile(rf"\b{_DOOR_EN}\s+(?P<verb>(?:(?!{_BREAK_EN}|not\b)[\w'’-]+\s+){{0,4}}?)(?P<not>not\s+(?:\w+\s+)?)?"
                    rf"(?:(?:half|wide|fully|slightly|partly|partially)[- ]*)?\b(?:(?P<open>open(?:s|ed)?|ajar)|(?P<closed>closed|shut|locked))\b", re.I)

_WIDTHS = ((HALF, re.compile(r"반쯤|절반|반만|반\s?정도|\bhalf", re.I)),
           (NARROW, re.compile(r"살짝|조금|약간|빼꼼|좁은|좁게|\b(?:slightly|partly|partially|ajar|narrow|a crack)\b", re.I)),
           (WIDE, re.compile(r"활짝|완전히|\b(?:wide|fully)\b", re.I)))


@dataclass(frozen=True)
class SaidDoor:
    """One thing the words say of a door: ``state``, ``width`` (None: not said) and ``kinds`` of door it names."""
    state: str
    width: str | None
    kinds: frozenset[str]


def kinds(text: str) -> frozenset[str]:
    return frozenset(k for k, p in _KINDS.items() if p.search(text))


def means(said: frozenset[str], door: str) -> bool:
    """Whether words that name these kinds of door can mean the door of this name: always, unless both name a kind and
    none is shared ("욕실 문" is not the steel front door)."""
    own = kinds(door)
    return not said or not own or bool(said & own)


_DOORWAY = re.compile(r"\b(?:doors?|door\s?ways?|gates?|entrances?|exits?|hatch)\b|(?<!창)문(?![가-힣])|현관|출입구|입구", re.I)


def is_doorway(opening_id: Any, name: Any) -> bool:
    """Whether an opening of the scene is a door or a doorway, by its name or its ID's words: staging also calls a window, or
    a gap between two trees, an opening."""
    return bool(_DOORWAY.search(f"{name or ''} {str(opening_id or '').replace('_', ' ')}"))


def said_doors(entry: str) -> list[SaidDoor]:
    """Every door the words have open or closed, in their order. "Not closed" is open and "not open" closed; a door
    somebody is about to open, and a window, a mouth or a bag, are not read."""
    found: dict[tuple[int, str], SaidDoor] = {}

    def add(m: re.Match[str], state: str) -> None:
        near = entry[max(0, m.start() - 8):m.end() + 3]
        near = re.split(r"[.,;!?。]", near[:near.index(m.group(0))])[-1] + near[near.index(m.group(0)):]
        width = next((w for w, p in _WIDTHS if p.search(near)), None) if state == OPEN else None
        found.setdefault((m.start(), state), SaidDoor(state, width, kinds(near)))

    for m in _KO_OF.finditer(entry):
        add(m, OPEN if m.group("open") else CLOSED)
    for m in _EN_OF.finditer(entry):
        if not m.group("not"):
            add(m, OPEN if m.group("open") else CLOSED)
    for m in [*_KO_IS.finditer(entry), *_EN_IS.finditer(entry)]:
        if m.re is _EN_IS and re.match(r"door\s+(?:are|were)\b", m.group(0), re.I):
            continue  # "her eyes on the door are closed": something else is
        add(m, OPEN if bool(m.group("open")) != bool(m.group("not")) else CLOSED)
    return [found[k] for k in sorted(found)]


# --- who stands on a threshold ------------------------------------------------------------------------------------------

_STANDS_KO = (r"(?<![가-힣])(?:한\s*발|두\s*발|발)?\s*(?:을|를|만)?\s*(?:서\s*있|서서|서\s|선\s|섰|멈|기대|기댄|밟|걸치|걸친|걸터|딛|디디|디딘|내딛|내디|넘|앉|버티|버틴|머뭇|망설)")
_THRESHOLD_KO = re.compile(
    rf"(?:문턱|문간|문지방|문틀)(?!\s*너머)\s*(?:위|안|한가운데)?\s*(?:에서|에|을|를|으로|로)?\s*(?:[가-힣]+\s+){{0,3}}?{_STANDS_KO}(?!\s*(?:있)?지\s*않)|"
    r"(?:문턱|현관문)(?:(?!안쪽으로|방으로)[^.。]){0,60}?발(?:자국|걸음|짝)?을?\s*(?:내딛|내디디)")
_THRESHOLD_EN = re.compile(
    r"(?<!not )(?<!n't )(?:\bstraddl\w+|\b(?:on|in|at|over|across|astride|onto|against)\b|\bcross\w*|\b(?:step|walk|hurr|rush|com|lean|stumbl)\w*\s+(?:out\s+|half\s+)?through)\s+"
    r"(?:the|a|an|his|her|their|its)\s+(?:(?!of\b)[\w'’-]+\s+){0,3}?(?:threshold|door\s?way|door\s?frame|door\s?sill|door\s?jamb)\b", re.I)
_NOT_THERE_EN = re.compile(r"\b(?:not|never|no longer|n['’]t)\b[^.,;]{0,24}$", re.I)
_PART, _SENTENCE = re.compile(r"[.,;:!?。\n]"), re.compile(r"[.!?。\n]")
_OTHER_ROLE_KO = re.compile(r"\s*(?:을|를|에게|한테|와|과|의|보다|쪽|앞|뒤|옆)")
_PRONOUN = re.compile(r"(?<![가-힣])(?:그녀|그는|그가|그도)|\b(?:he|she|they)\b", re.I)


def _around(pattern: re.Pattern[str], text: str, begin: int, end: int) -> tuple[int, int]:
    before = [x.end() for x in pattern.finditer(text, 0, begin)]
    after = pattern.search(text, end)
    return (before[-1] if before else 0), (after.start() if after else len(text))


def on_the_threshold(entry: str, people: dict[str, dict[str, Any]]) -> list[tuple[frozenset[str], frozenset[str]]]:
    """``[(who, kinds of door)]`` for every place where the words have somebody on a threshold. The one the same part of the
    sentence names, when the sentence starts with them and they are who acts; whenever that is not sure (another name comes
    first, a pronoun, nobody named, a name that is only looked at) everybody it may be. A foot in the door's gap is not
    this: the person stands on their own side."""
    out = []
    for m in [*_THRESHOLD_KO.finditer(entry), *_THRESHOLD_EN.finditer(entry)]:
        english = m.re is _THRESHOLD_EN
        s0, s1 = _around(_SENTENCE, entry, m.start(), m.end())
        p0, p1 = _around(_PART, entry, m.start(), m.end())
        if english and _NOT_THERE_EN.search(entry[p0:m.start()]):
            continue
        named = [(s, e, k) for s, e, k in rc4_shot_agreement.mentions(entry[s0:s1], people)]
        part = [(s, e, k) for s, e, k in named if p0 - s0 <= s < p1 - s0]
        if english:
            acts = [k for s, _e, k in part if s < m.start() - s0]
        else:
            acts = [k for _s, e, k in part if not _OTHER_ROLE_KO.match(entry[s0:s1], e)]
        if not acts or _PRONOUN.search(entry[p0:p1]):
            who = set(people)
        elif named[0][2] not in {k for _s, _e, k in part}:
            who = {k for _s, _e, k in named}
        else:
            who = {k for _s, _e, k in part}
        out.append((frozenset(who), kinds(entry[max(p0, m.start() - 8):m.end()])))
    return out

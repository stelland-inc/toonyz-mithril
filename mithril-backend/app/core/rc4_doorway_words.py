"""What a shot's first picture says about its doors, for the shot record's "is this person seen through the doorway"
(``rc4_shot_record_v2``): which door is open or closed and how wide, who stands on a threshold, and on which side the words
put somebody.

Only to notice that the words and staging may differ, never to decide which is right, and nothing else reads it. So every
doubt is kept: a word for opening or closing in a sentence about a door that cannot be tied to the door or to another thing
is ``UNCLEAR`` (it may be either), and somebody who may be meant is meant. A question too many costs a look, one too few
settles something nobody decided. It is still words: what they say without any of the words below is not seen.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from app.core import rc4_shot_agreement

OPEN, CLOSED, UNCLEAR = "open", "closed", "unclear"
WIDE, HALF, NARROW = "wide", "half", "narrow"
OUTSIDE, INSIDE, BEYOND = "outside", "inside", "beyond_the_door"
BEYOND_FROM = "beyond_the_door_from_somebody"  # another person looks at them, or calls them: beyond it for that one

People = dict[str, dict[str, Any]]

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

_SENTENCE = re.compile(r"[.!?;。\n]")
_PART = re.compile(r"[.,;:!?。\n]")

# --- a door in the sentence ---------------------------------------------------------------------------------------------

_NO_DOOR_KO = (r"(?:창문|질문|때문|소문|주문|신문|논문|전문|의문|가문|작문|지문|영문|한문|본문|방문객|방문하|문제|문득|문자|문장|"
               r"문턱|문간|문지방|문틀|문가|문학|문화)")
_DOOR_KO = rf"(?<![가-힣])(?!{_NO_DOOR_KO})(?:[가-힣]{{0,5}}(?<!창)문(?![가-힣]*(?:제|득|자|장|학|화)(?![가-힣]))|현관(?!문)|출입구)"
_DOOR_WORD_KO = re.compile(rf"{_DOOR_KO}(?:짝|들|틈)?(?:밖|앞|옆|안|뒤)?"
                           r"(?P<particle>이|가|은|는|을|를|도|의|에서는?|에는|에도|에|으로|로|과|와|만|까지)?(?![가-힣])")
_DOOR_EN = re.compile(r"\bdoor(?:s|ways?)?\b", re.I)
_BREAK_EN = re.compile(r"\b(?:at|by|in|near|on|to|and|but|behind|through|with|beside|from|while|as|is|are|was|were|for|into|of)\b", re.I)

# what else opens and closes
_OTHER_KO = re.compile(r"(?:창문|창|입술?|눈꺼풀|눈|가방|서랍|상자|목소리|책|편지|봉투|뚜껑|지퍼|커튼|손|주먹|우산|노트|노트북|지갑|병|가게|셔츠|단추|"
                       r"문자|문제|신문)(?:이|가|은|는|을|를|도)?$")
_OTHER_EN = re.compile(r"\b(?:windows?|mouths?|lips|eyes?|eyelids|bags?|drawers?|box(?:es)?|books?|letters?|envelopes?|curtains?|hands?|"
                       r"arms?|fists?|palms?|umbrellas?|laptop|jacket|coat|shirt|lid|blinds)\b", re.I)

_STEM_KO = re.compile(r"(?<![가-힣])(?:(?P<open>열(?=[려린릴렸렬리고며면어었자던지게]|기\s*(?:직전|전|시작))|여는|연(?=다(?![가-힣])|\s|$)|벌어(?=[져진])|(?P<push>젖(?=[히혀힌혔])|밀(?=[고어며친쳐])))|(?P<closed>닫(?=[가-힣])|(?!잠긴\s+목소리)잠(?=[그가긴겨겼기궜근])|(?P<knock>두드(?=[리려린렸])|노크)))"
                      r"(?P<rest>[가-힣]*(?:\s*있(?:는|던|지)[가-힣]*)?)")
_STEM_EN = re.compile(r"\b(?:(?P<open>open(?:s|ed|ing)?|ajar|crack(?:s|ed)|(?P<push>sw(?:ings?|ung|inging)|fl(?:ings?|ung)))|"
                      r"(?P<closed>clos(?:es|ed|ing)|close(?=\s+(?:the|a|an|his|her|their|its|that|this)\b)|(?<=\bto )close\b|shut(?:s|ting)?|lock(?:s|ed)?|"
                      r"slam(?:s|med|ming)?|bolted|(?P<knock>knock(?:s|ed|ing)?(?=\s+(?:on|at)\b))))\b", re.I)
_PASSIVE_KO = re.compile(r"^(?:열려(?!고|는$|다|던)|열[리린릴렸렬]|벌어|젖혀[져진졌]|닫[히혀힌혔힐]|잠[긴겨겼기])")

_HALF = r"반쯤|절반|반만|반\s?정도|\bhalf(?:way)?\b"
_NARROW = (r"살짝|조금|약간|빼꼼|좁은|좁게|한\s?뼘|손가락|[\d.]+\s?(?:cm|센티|㎝)|"
           r"\b(?:slightly|partly|partially|barely|ajar|narrow\w*|crack(?:ed)?|slit|inch(?:es)?|a\s+little|a\s+bit)\b")
_WIDE = r"활짝|완전히|훤히|\b(?:wide|fully|all\s+the\s+way)\b"
_WIDTH = re.compile(rf"(?P<half>{_HALF})|(?P<narrow>{_NARROW})|(?P<wide>{_WIDE})", re.I)

_GAP = re.compile(r"문\s?틈|\b(?:gap|crack|slit)\b[^.!?;,]{0,24}?\bdoors?\b|\bdoors?(?:['’]s)?\s+(?:narrow\s+)?(?:gap|crack|slit)\b", re.I)
_BEYOND = re.compile(rf"{_DOOR_KO}\s*(?:너머|사이로)|\b(?:beyond|past|through)\s+(?:the|a|an|his|her|their)\s+(?:[\w'’-]+\s+){{0,3}}?door(?:way)?\b", re.I)


@dataclass(frozen=True)
class SaidDoor:
    """One thing the words say of a door: ``state`` (``UNCLEAR``: they may say either), ``width`` (None: not said) and
    ``kinds`` of door it names."""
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


_DOORWAY = re.compile(r"\b(?:doors?|door\s?(?:ways?|frames?)|gates?|entrances?|exits?|hatch|elevators?|shoji|shutters?|"
                      r"(?:sliding|folding)\s+\w+)\b|(?<!창)문(?![가-힣])|현관|출입구|입구|미닫이|여닫이|셔터", re.I)
_WINDOW = re.compile(r"\bwindows?\s*$|창문?\s*$", re.I)
_AFTER_HEAD = re.compile(r"[,(]|\b(?:beside|near|by|next\s+to|above|in|of|on|at|with|behind|between|leading|to|from|over)\b", re.I)


def is_doorway(opening_id: Any, name: Any) -> bool:
    """Whether an opening of the scene is a door or a doorway, by its name or its ID's words: staging also calls a window, or
    a gap between two trees, an opening."""
    return not is_window(opening_id, name) and bool(_DOORWAY.search(_label(opening_id, name)))


def is_window(opening_id: Any, name: Any) -> bool:
    """By what the name itself is ("large window beside the front door"), or the ID where there is no name."""
    head = _AFTER_HEAD.split(str(name or ""))[0].strip() or str(name or "").strip()
    return bool(_WINDOW.search(head or re.sub(r"[_\d]+", " ", str(opening_id or ""))))


def _label(opening_id: Any, name: Any) -> str:
    return f"{name or ''} {str(opening_id or '').replace('_', ' ')}"


def _sentences(text: str) -> list[str]:
    return [s for s in _SENTENCE.split(text) if s.strip()]


def said_doors(entry: str) -> list[SaidDoor]:
    """Every door the words have open or closed, in their order, once per width they say. "Half closed" is open, "not
    closed" too; somebody about to open a door finds it closed, and one that starts to close is still open."""
    out: list[SaidDoor] = []
    for sentence in _sentences(entry):
        has_door = bool(_DOOR_WORD_KO.search(sentence) or _DOOR_EN.search(sentence))
        found: list[tuple[int, SaidDoor]] = []
        for m in _STEM_KO.finditer(sentence):
            found += _read_stem(sentence, m, _owner_ko(sentence, m), _state_ko(sentence, m), has_door)
        for m in _STEM_EN.finditer(sentence):
            found += _read_stem(sentence, m, _owner_en(sentence, m), _state_en(sentence, m), has_door)
        gap = _GAP.search(sentence)
        if gap and not any(d.state == CLOSED for _at, d in found):
            found.append((gap.start(), SaidDoor(OPEN, NARROW, _kinds_at(sentence, gap.start(), gap.end()))))
        beyond = _BEYOND.search(sentence)
        if beyond and not found:
            found.append((beyond.start(), SaidDoor(OPEN, None, kinds(beyond.group(0)))))
        out += [d for _at, d in sorted(found, key=lambda x: x[0])]
    return list(dict.fromkeys(out))


_DOUBT, _ELSE = "doubt", "else"  # what a word for opening belongs to when it is not a door: not known, or another thing


def _read_stem(sentence: str, m: re.Match[str], owner: frozenset[str] | str, state: str,
               has_door: bool) -> list[tuple[int, SaidDoor]]:
    if owner == _ELSE or (owner == _DOUBT and not has_door):
        return []
    weak = m.groupdict().get("push") or m.groupdict().get("knock")  # "pushes", "knocks": of a door, or nothing
    if isinstance(owner, str) and weak:
        return []
    if isinstance(owner, str):
        return [(m.start(), SaidDoor(UNCLEAR, None, frozenset()))]
    widths = _widths_at(sentence, m)
    if state == CLOSED and widths & {HALF, NARROW}:
        state = OPEN  # "반쯤 닫힌 문"
    if state != OPEN or not widths:
        return [(m.start(), SaidDoor(state, None, owner))]
    return [(m.start(), SaidDoor(OPEN, w, owner)) for w in sorted(widths)]


#: doors of a thing, not between two rooms: they mean an opening of the scene only where one is named so
_OF_A_THING = frozenset({"fridge", "closet", "car"})


def between_rooms(said: list[SaidDoor], names: list[str]) -> list[SaidDoor]:
    """Without the fridge's door, or the car's, unless the scene has such an opening."""
    own = frozenset().union(*(kinds(n) for n in names))
    return [d for d in said if not d.kinds or d.kinds - _OF_A_THING or d.kinds & own]


def _widths_at(sentence: str, m: re.Match[str]) -> set[str]:
    """The widths said of this opening: before it with nothing but adverbs between, or (English) right after it."""
    out = {NARROW} if m.group(0).lower() in ("ajar", "cracked", "cracks") else set()
    for w in _WIDTH.finditer(sentence):
        if w.end() <= m.start():
            between = sentence[w.end():m.start()]
            near = len(between.split()) <= 2 and not re.search(r"(?:을|를|이|가|채|고|며)(?:\s|$)|[,.]", between) \
                and not any(_ends_as_adnominal(x) for x in between.split() if not _DOOR_WORD_KO.fullmatch(x))
        else:
            between = sentence[m.end():w.start()]
            near = m.re is _STEM_EN and len(between.split()) <= 3 and not re.search(r"[,.]|\b(?:her|his|their|and|while|as)\b", between)
        if near:
            out.add(w.lastgroup or "")
    return out


def _kinds_at(sentence: str, begin: int, end: int) -> frozenset[str]:
    """The kind of door a door's own words name: itself, the bare word before it ("욕실 문"; never "침실이 어둡고 문이"), the
    English words before it, and "door to the bathroom"."""
    before = sentence[:begin]
    bare = re.search(r"([가-힣]+)\s+$", before)
    own = sentence[begin:end]
    if bare and not re.search(r"(?:이|가|은|는|을|를|에|에서|의|로)$", bare.group(1)):
        own = f"{bare.group(1)} {own}"
    english = _BREAK_EN.split(before)[-1] if _DOOR_EN.search(own) else ""
    after = re.match(r"\s+(?:to|of)\s+(?:the|a|an|his|her|their)\s+[\w'’-]+", sentence[end:]) if english or _DOOR_EN.search(own) else None
    return kinds(f"{' '.join(english.split()[-3:])} {own}{after.group(0) if after else ''}")


def _owner_ko(sentence: str, m: re.Match[str]) -> frozenset[str] | str:
    """What opens or closes: the kinds of the door, ``_ELSE`` (another thing) or ``_DOUBT``."""
    word = m.group(0)
    then = re.match(r"\s+([가-힣]+)", sentence[m.end():])
    chained = bool(then) and word[-1] in "려혀겨져어아지" and _ends_as_adnominal(then.group(1))  # "닫혀 멈춘 문", "닫혀 있지 않은 문"
    if chained or re.search(r"(?:[린힌긴진근는던]|^연|은)$", word):  # "닫힌 …": the thing it stands before
        at = m.end()
        for _ in range(4):
            nxt = re.match(r"\s*([가-힣]+)", sentence[at:])
            if not nxt or nxt.group(1) in ("채", "상태", "상태로", "상태다", "상태에서", "순간", "듯", "뒤", "후", "사이"):
                break
            begin, end = at + nxt.start(1), at + nxt.end(1)
            door = _DOOR_WORD_KO.match(sentence, begin)
            if door:
                return _kinds_at(sentence, begin, door.end())
            if _OTHER_KO.search(nxt.group(1)):
                return _ELSE
            at = end
    before = sentence[:m.start()]
    marks = "이|가|은|는|도" if _PASSIVE_KO.match(word) else "을|를"
    for noun in reversed(list(re.finditer(rf"[가-힣]+(?:{marks})(?=\s)", before))):
        door = _DOOR_WORD_KO.match(before, noun.start())
        if door:
            return _kinds_at(before, noun.start(), door.end())
        of_door = re.search(rf"{_DOOR_KO}\s+$", before[:noun.start()])  # "현관문 하단이"
        if of_door:
            return _kinds_at(before, of_door.start(), of_door.end())
        if marks == "을|를" or _OTHER_KO.search(noun.group(0)):
            return _ELSE
        if _DOOR_WORD_KO.search(before[noun.end():]):
            break
    bare = list(_DOOR_WORD_KO.finditer(before))
    if bare and not before[bare[-1].end():].strip() and not bare[-1].group("particle"):
        return _kinds_at(before, bare[-1].start(), bare[-1].end())  # "문 열며"
    return _DOUBT


def _state_ko(sentence: str, m: re.Match[str]) -> str:
    opens, word, after = bool(m.group("open")), m.group(0), sentence[m.end():]
    if re.search(r"지(?:는|도|를)?$", word) and re.match(r"\s*(?:않|못)", after) or re.search(r"지(?:는|도|를)?(?:않|못)", word) \
            or re.search(r"(?<![가-힣])(?:안|못)\s+$", sentence[:m.start()]):
        opens = not opens  # "닫혀 있지 않은"
    elif re.search(r"(?:열|닫으|열리|닫히|잠그|잠기)려(?:고|는|다|던|든)", word) or re.match(r"\s*(?:하|든)", after) and word.endswith("려") \
            or re.search(r"기$", word) and re.match(r"\s*(?:직전|전)", after):
        opens = not opens  # about to: still the other way
    elif re.search(r"기$", word) and re.match(r"\s*시작", after):
        return OPEN if not opens else UNCLEAR
    elif not opens and re.search(r"[혀가]$", word) and re.match(r"\s*(?:오|온|가|간)", after):
        return OPEN  # "닫혀 오고": on its way
    return OPEN if opens else CLOSED


def _owner_en(sentence: str, m: re.Match[str]) -> frozenset[str] | str:
    before, after = sentence[:m.start()], sentence[m.end():]
    if m.groupdict().get("knock"):
        after = re.sub(r"^\s+(?:on|at)\b", "", after)
    ahead = re.match(r"(?:\s+(?!(?:at|by|in|near|on|to|and|but|behind|through|with|beside|from|while|as|is|are|for|into)\b)[\w'’-]+){1,5}", after)
    if ahead:
        door = _DOOR_EN.search(ahead.group(0)) or re.search(r"\bentrance\b", ahead.group(0), re.I)
        other = _OTHER_EN.search(ahead.group(0))
        if door and not (other and other.start() < door.start()):
            begin = len(sentence) - len(after)
            return _kinds_at(sentence, begin + door.start(), begin + door.end())
        if other or (re.match(r"\s+(?:the|a|an|his|her|their|its)\b", ahead.group(0)) and not _WIDTH.search(ahead.group(0))):
            return _ELSE
    doors, others = list(_DOOR_EN.finditer(before)), list(_OTHER_EN.finditer(before))
    if not doors:
        return _ELSE if others else _DOUBT
    if re.search(r"\bdoor\s+(?:are|were)\s+(?:\w+\s+)?$", before, re.I):
        return _ELSE  # "her eyes on the door are closed"
    if re.fullmatch(r"(?:['’]s)?\W+(?:(?:is|was|stands?|hangs?|remains?|still|now|half|wide|fully|slightly|not|isn['’]t|already|just)\W+){0,4}",
                    before[doors[-1].end():], re.I):
        others = [o for o in others if re.search(r"\bon\s+the\s+(?:\w+\s+)?$", before[o.end():doors[-1].start()], re.I)
                  or re.search(r"\b(?:by|on|at|near|beside)\b", before[o.end():doors[-1].start()], re.I)]
        doors = doors[-1:]
    if others or len(doors) > 1 and kinds(_near(before, doors[-1])) != kinds(_near(before, doors[0])) and "," not in before:
        return _DOUBT
    return _kinds_at(before, doors[-1].start(), doors[-1].end())


def _near(text: str, door: re.Match[str]) -> str:
    return text[max(0, door.start() - 20):door.end()]


def _state_en(sentence: str, m: re.Match[str]) -> str:
    opens, before = bool(m.group("open")), sentence[:m.start()]
    if re.search(r"(?:\b(?:not|never|without|no\s+longer|cannot)|n['’]t)\s+(?:\w+\s+)?$", before, re.I):
        opens = not opens
    elif re.search(r"\b(?:begins?|starts?|beginning|starting)\s+(?:to\s+)?(?:\w+ly\s+)?$", before, re.I):
        return OPEN if not opens else UNCLEAR
    elif re.search(r"\bto\s+(?:\w+ly\s+)?$", before, re.I):
        opens = not opens  # about to: still the other way
    elif m.group(0).lower() == "closing":
        return OPEN
    return OPEN if opens else CLOSED


# --- a door that is opened, not one that stands open --------------------------------------------------------------------

_A_DOOR = re.compile(rf"(?<![가-힣])(?!말문|포문){_DOOR_KO}|손잡이|문고리|미닫이|여닫이|셔터|엘리베이터|승강기|"
                     r"\b(?:doors?|doorways?|gates?|hatch|shutters?|elevators?)\b", re.I)
_NOT_A_DOOR = re.compile(rf"{_OTHER_KO.pattern}|(?:눈동자|동공|시야|말문|포문|마음|냉장고|옷장|휴대폰|핸드폰|전화기|파일|앱|트렁크|캐비닛|지도|통|팔|품)"
                         r"(?:이|가|은|는|을|를|도)?$")
_NOUN_KO = re.compile(r"[가-힣]+(?:이|가|은|는|을|를|도)(?=\s)")
# "열린 문", "열려 있다", "열어 둔 채", "연 채": how it stands; "문이 열린 뒤" and "열린다" are the opening itself
_STANDS_KO = re.compile(r"(?:열|벌어|젖혀)[린진](?!다)(?!\s*(?:뒤|후|순간|직후|다음|찰나))|(?:열려|벌어져|젖혀져)\s*있|열려진|열어\s*(?:둔(?!다)|놓은|놓인)|연\s*채")
_NOT_OPENED_KO = re.compile(r"[가-힣]*지(?:는|도|를|조차)?\s*(?:않|못|마)")
_OPENS_KO = re.compile(r"(?<![가-힣])열(?=더|도록|듯|다(?![가-힣])|\s+(?:때|듯|수))")  # said of an act, and not in ``_STEM_KO``
_PUSHED_KO = re.compile(r"(?<![가-힣])(?:밀(?=[고어며친쳐치])|민다|당[기겨긴]|박차|걷어차)")
_SHUTS = re.compile(r"닫|잠[그가긴겨]|\b(?:clos(?:e|es|ed|ing)|shut(?:s|ting)?)\b", re.I)
_THE_EN = r"(?:the|a|an|his|her|their|its|this|that|another|both)"
_MOVES_EN = (r"(?:push|pull|shov|kick|sw[iu]ng|slid|fl[iu]ng|throw|threw|yank|eas|burst|forc|pr[yi]|crack|fl(?:y|ies|ew)|creak|jerk|wrench|"
             r"tug|nudg|com|cam|blow|blew|slam|drift|haul|drag|roll|part)\w*")
_OPENS_EN = re.compile(rf"\bopens\b|(?<!-)\bopening\b|(?<!-)\bopened\b|\bopen\s+(?:up\s+)?(?={_THE_EN}\b)|"
                       rf"\b{_MOVES_EN}\s+(?:[\w'’-]+\s+){{0,6}}?(?:open|ajar|apart)\b|\b(?:begins?|starts?)\s+to\s+(?:\w+ly\s+)?open\b|"
                       r"\bdoors\s+(?:\w+ly\s+)?(?:open|part)\b", re.I)
_OPENING_NOUN = re.compile(rf"\b(?:{_THE_EN}|narrow|wide)\s+(?:door(?:way)?\s+)?$", re.I)
_PUSHES_EN = re.compile(rf"\b(?:push|pull|shov|kick|swing|slid|fling|throw|yank)(?:e?s|ing)?\s+{_THE_EN}\s+(?:[\w'’-]+\s+){{0,3}}?doors?\b", re.I)
_NOT_OPENED_EN = re.compile(r"(?:\b(?:not|never|without|cannot|no\s+longer)|n['’]t)\s+(?:\w+\s+)?$", re.I)


def opened_in(text: str) -> bool:
    """Whether these words have somebody open a door, or a door open: the act ("문을 연다", "pushes the door open"), not how
    it stands ("열린 문 너머", "the open door"). One who only means to counts, and so does a word for opening that cannot be
    tied to anything else where the words name a door: a clip that is told too much beats one told that nothing new comes
    into view beside an opening door. Eyes, mouths, bags and windows are not doors."""
    return bool(_A_DOOR.search(text)) and any(_opens_ko(s) or _opens_en(s) for s in _sentences(text))


def _opens_ko(sentence: str) -> bool:
    for m in (*(x for x in _STEM_KO.finditer(sentence) if x.group("open") and x.group("push") != "밀"), *_OPENS_KO.finditer(sentence)):
        if _STANDS_KO.match(sentence, m.start()):
            continue
        before = sentence[:m.start()]
        if _NOT_OPENED_KO.match(sentence, m.start()) or re.search(r"(?<![가-힣])(?:안|못)\s+$", before):
            continue
        nouns = _NOUN_KO.findall(before)
        if not nouns or not _NOT_A_DOOR.search(nouns[-1]):
            return True
    for m in _PUSHED_KO.finditer(sentence):  # pushed, and not said to be shut by it
        nouns = _NOUN_KO.findall(sentence[:m.start()])
        if nouns and _A_DOOR.match(nouns[-1]) and not _SHUTS.search(sentence, m.end()):
            return True
    return False


def _opens_en(sentence: str) -> bool:
    for m in _OPENS_EN.finditer(sentence):
        before, after = sentence[:m.start()], sentence[m.end():]
        if _NOT_OPENED_EN.search(before) or m.group(0).lower() in ("opening", "opened") and _OPENING_NOUN.search(before) \
                and not re.match(rf"\s+{_THE_EN}\b", after):
            continue
        said = m.group(0) if _A_DOOR.search(m.group(0)) or _OTHER_EN.search(m.group(0)) else ""
        thing = said or re.split(r"[,:]", _BREAK_EN.split(after)[0])[0]  # what it opens, or else what opens
        if not _A_DOOR.search(thing) and not _OTHER_EN.search(thing):
            named = [*_A_DOOR.finditer(before), *_OTHER_EN.finditer(before)]
            thing = max(named, key=lambda x: x.start()).group(0) if named else ""
        if _A_DOOR.search(thing) or not _OTHER_EN.search(thing):
            return True
    return any(not _SHUTS.search(sentence, m.end()) and not _NOT_OPENED_EN.search(sentence[:m.start()]) for m in _PUSHES_EN.finditer(sentence))


# --- who the words may mean ---------------------------------------------------------------------------------------------

_SOMEBODY = re.compile(r"(?:남자|여자|사람|소년|소녀|아이|상대|누군가|둘|모두|그들|서로)|(?<![가-힣])(?:그녀|그는|그가|그도|그를)|"
                       r"\b(?:he|she|they|him|her(?=\s+(?:standing|in|on)\b)|them|both|(?:wo)?m[ae]n|boys?|girls?|figures?|persons?|people|"
                       r"somebody|someone|strangers?|visitors?|two\s+of|everyone)\b", re.I)
_OTHER_ROLE_KO = re.compile(r"\s*(?:을|를|에게|한테|의|보다|쪽|앞|뒤|옆)")


def _around(pattern: re.Pattern[str], text: str, begin: int, end: int) -> tuple[int, int]:
    before = [x.end() for x in pattern.finditer(text, 0, begin)]
    after = pattern.search(text, end)
    return (before[-1] if before else 0), (after.start() if after else len(text))


# --- who stands on a threshold ------------------------------------------------------------------------------------------

_THRESHOLD = re.compile(
    r"문턱|문간|문지방|문가(?![가-힣]*족)|문틀|문설주|현관문(?:(?!안쪽으로|방으로)[^.。]){0,60}?발(?:자국|걸음|짝)?을?\s*(?:내딛|내디디)|"
    r"\bthresholds?\b|\bdoor\s?(?:ways?|frames?|sills?|jambs?|steps?)\b|\bout\s+(?:of\s+)?the\s+(?:[\w'’-]+\s+){0,2}?door\b|"
    r"\b(?:step|walk|com|go|run|rush|lean|burst|lung|hurr|stumbl|squeez|slip|peek|pok)\w*\s+(?:\w+\s+){0,2}?(?:through|in)\s+the\s+(?:[\w'’-]+\s+){0,2}?door\b", re.I)
#: the threshold is looked at, past, or towards: nobody stands on it
_NOT_ON_KO = re.compile(r"\s*(?:너머|쪽|(?:을|를)\s*(?:[가-힣]+\s+){0,2}?(?:바라|내려다|올려다|비춘|비추|보며|보고|본다|가리|노려))|"
                        r"[^.。,]{0,20}?지\s*(?:는\s*)?않")
_NOT_ON_EN = re.compile(r"(?:\b(?:beyond|past|toward|towards|opposite|facing|behind|beside|near|by)\s+(?:the|a|an|his|her|their|its)\s+(?:[\w'’-]+\s+){0,3}|"
                        r"\b(?:look|looks|looking|star\w+|glanc\w+|gaz\w+)\s+(?:at|through)\s+(?:the|a|an)\s+(?:[\w'’-]+\s+){0,3}|"
                        r"\b(?:not|never|no\s+longer)\b[^.,;]{0,24}|n['’]t\b[^.,;]{0,24})$", re.I)


def on_the_threshold(entry: str, people: People) -> list[tuple[frozenset[str], frozenset[str]]]:
    """``[(who, kinds of door)]`` for every place where the words may have somebody on a threshold: a sentence that names a
    threshold and a person. The one that part of the sentence names, when nobody else can be meant there; everybody
    otherwise ("Mina looks up at the man in the doorway"). A foot in the door's gap is not this: the person stands on their
    own side."""
    out = []
    for m in _THRESHOLD.finditer(entry):
        s0, s1 = _around(_SENTENCE, entry, m.start(), m.end())
        p0, p1 = _around(_PART, entry, m.start(), m.end())
        if _NOT_ON_KO.match(entry, m.end()) or _NOT_ON_EN.search(entry[s0:m.start()]):
            continue
        named = rc4_shot_agreement.mentions(entry[s0:s1], people)
        if not named and not _SOMEBODY.search(entry[s0:s1]):
            continue  # a cat, the light, a pair of shoes
        part = [(s, e, k) for s, e, k in named if p0 - s0 <= s < p1 - s0]
        english = bool(re.search(r"[a-z]", m.group(0), re.I))
        acts = [k for s, e, k in part if (s < m.start() - s0 if english else not _OTHER_ROLE_KO.match(entry[s0:s1], e))]
        who = {k for _s, _e, k in part}
        if not english:
            who = _on_it_ko(entry, m.end(), s0, part, acts) or who
        if not acts or _SOMEBODY.search(entry[p0:p1]):
            who = set(people)
        elif named[0][2] not in who:
            who = {k for _s, _e, k in named}
        out.append((frozenset(who), _kinds_at(entry, m.start(), m.end())))
    return out


def _on_it_ko(entry: str, at: int, s0: int, part: list[tuple[int, int, str]], acts: list[str]) -> set[str]:
    """Not the one who is only looked at after it: "준호가 문틀에 기대어 미나를 본다" (but "문턱에 선 미나를" is Mina)."""
    later = [(s, k) for s, _e, k in part if s + s0 >= at]
    earlier = {k for s, _e, k in part if s + s0 < at}
    if not later or len(earlier) != 1 or not earlier <= set(acts):
        return set()
    words = entry[at:later[0][0] + s0].split()
    describes = not words or _ends_as_adnominal(words[-1]) or words[0] == "의"
    return set() if describes or {k for _s, k in later} & set(acts) else earlier


# --- where the words put somebody ---------------------------------------------------------------------------------------

_ROOMS: dict[str, re.Pattern[str]] = {k: re.compile(v, re.I) for k, v in {
    "bedroom": r"침실|안방|\bbedroom\b", "living room": r"거실|\bliving\s?room\b", "kitchen": r"부엌|주방|\bkitchen\b",
    "bathroom": r"욕실|화장실|\b(?:bathroom|restroom|washroom)\b", "balcony": r"베란다|발코니|\bbalcony\b",
    "classroom": r"교실|\bclassroom\b", "office": r"사무실|\boffice\b", "meeting room": r"회의실|\bmeeting\s?room\b",
    "hospital room": r"병실|\bhospital\s?room\b"}.items()}

_ROOM_EN = r"bedroom|living\s?room|kitchen|bathroom|balcony|classroom|office|meeting\s?room|hospital\s?room"
_PLACE_KO = re.compile(
    r"(?<![가-힣])(?:(?P<out>(?:(?:원룸|건물|아파트|집|방|현관문?|문)\s*)?(?:바깥|밖)(?:\s*복도)?|(?:아파트\s*|건물\s*)?복도|길거리|거리|길가|골목길?|계단(?:참)?|엘리베이터(?:\s*(?:앞|옆|안))?)|"
    r"(?P<in>(?:(?:원룸|집|방|현관문?|문|아파트|카페|가게|식당)\s*)?안쪽|(?:원룸|집|방|현관문?|문|아파트|카페|가게|식당)\s*안|(?<!품 )안(?=으로\s+들어)|실내|(?:원룸|집)\s*내부|(?:집|현관|카페|가게|식당)(?=(?:에(?:서|는)?|으?로)\s))|"
    rf"(?P<beyond>{_DOOR_KO}\s*(?:틈\s*)?(?:너머|사이로))|"
    r"(?P<room>침실|안방|거실|부엌|주방|욕실|화장실|베란다|발코니|교실|사무실|회의실|병실)(?:(?:\s*(?:소파|침대|의자|바닥|식탁|테이블|책상|창가|자리|카운터|옆|앞|위|안쪽?|내부))+(?=에|으로|의|,))?)\s*(?P<side>쪽|한가운데|구석|끝)?\s*(?P<particle>에서|에|의|으로|로|까지)?(?:까지|는|도|선|만)?(?=\s|$|[,.])")
_CAMERA_KO = re.compile(r"(?:바라본|바라보는|비춘|비추는|담은|잡은|내다본|들여다본|올려다본|내려다본)\s*(?:[가-힣]+\s*){0,3}?(?:화면|모습|구도|투?\s?샷|장면|앵글|컷|클로즈업)")
_PLACE_EN = re.compile(
    r"\b(?:(?P<out>(?:(?:in|into|from|at|on|onto|out\s+to|down|along)\s+(?:the|a)\s+(?:[\w'’-]+\s+){0,2}?(?:corridor|hallway|hall|landing|stairs|stairwell|staircase|street|sidewalk|pavement)|"
    r"(?:against|along|on)\s+the\s+(?:corridor|hallway|hall)\s+(?:wall|floor)|(?:by|near|before|beside|at|in\s+front\s+of)\s+the\s+(?:elevator|lift)s?)|outside|outdoors)|"
    r"(?P<in>(?:in|into|from)\s+(?:the|a|her|his|their|[\w]+['’]s)\s+(?:[\w'’-]+\s+){0,1}?(?:flat|apartment|entryway|studio|cafe|café|shop|restaurant|house)|"
    rf"inside(?!\s+(?:the|a|her|his|their)\s+(?:[\w'’-]+\s+){{0,2}}?(?:{_ROOM_EN})\b)|indoors|(?:come|comes|came|walks|walked)\s+in(?!\s+(?:from|through|the|a|to)\b))|"
    r"(?P<beyond>(?:beyond|through|past)\s+(?:the|a|an|his|her|their)\s+(?:[\w'’-]+\s+){0,3}?door(?:way)?)|"
    rf"(?P<room>(?:in|into|from|inside)\s+(?:the|a|her|his|their)\s+(?:[\w'’-]+\s+){{0,2}}?(?:{_ROOM_EN})|on\s+(?:the|a|her|his|their)\s+(?:\w+\s+)?balcony|"
    rf"(?:on|at|onto|against)\s+(?:the|a|her|his|their)\s+(?:[\w'’-]+\s+){{0,2}}?(?:{_ROOM_EN})"
    r"\s+(?:couch|sofa|bed|chair|stool|floor|rug|carpet|table|counter|wall)))\b"
    r"(?!\s+(?:window|wall|light|lamp|door|ceiling)s?\b)", re.I)
_CAMERA_EN = re.compile(r"\bcamera\b[^.!?;,]{0,40}$|\b(?:shot|seen|viewed|filmed|framed|view|looking)\s+(?:\w+\s+){0,2}$", re.I)
_JOINED_KO = re.compile(r"(?<=[가-힣])(?<!그리)(?<!냉장)(?<!창)(?<!최)(?<!하)고\s+|(?:지만|는데|으며)\s+")  # "…서 있고 복도에 미나가": another clause
_CLAUSE_EN = re.compile(r"[.,;:!?\n]|\b(?:while|whereas|but|as)\b", re.I)


_PLACE_ALONE = re.compile(rf"\s*(?:(?:the|a)\s+)?(?:(?:\w+\s+)?(?P<out>복도|거리|골목|corridor|hallway|street)|침실|안방|거실|부엌|주방|욕실|베란다|발코니|교실|사무실|회의실|병실|{_ROOM_EN})"
                          r"(?:\s*,\s*(?:낮|밤|아침|저녁|새벽|day|night|morning|evening))?\s*", re.I)  # "복도. 미나와 준호가 …": where the shot is


_LINK_EN = re.compile(r"(?P<part>\b(?:(?<!in )(?:front|back|rear|side|corner|end|middle|part|area)\s+)?(?:of|in|inside|within)(?!\s+front\b)\b)|[,;(.]|"
                      r"\bin\s+front\s+of\b|\b(?:next\s+to|beside|near|by|off|with|facing|leading|opposite|across|behind|outside|beyond|overlooking|"
                      r"adjoining|adjacent|connected|connecting|between|from|to|where|just|seen|through|towards?|that|which|on|onto|opening|opens|"
                      r"past|before|after|over|under|above|below|at|and|around|for|along|against)\b", re.I)
_KIND = re.compile(r"(?P<out>복도|골목|거리|길가|계단|엘리베이터|\b(?:corridor|hallway|hall|landing|stairs|stairwell|stairway|staircase|lobby|elevator|"
                   r"porch|yard|courtyard|rooftop|parking|walkway|street|alley|sidewalk|pavement)\b)|"
                   r"(?P<in>현관(?!문)|원룸|아파트(?!\s*(?:밖|바깥))|카페|가게|식당|스튜디오|\b(?:entryway|entry|foyer|vestibule|genkan|flat|apartment|studio|cafe|café|shop|store|"
                   r"restaurant|house)\b)|(?P<room>" + "|".join(p.pattern for p in _ROOMS.values()) + ")", re.I)


_BEFORE_IT = re.compile(r"\s*(?:(?:in|at\s+the|the)\s+)?front\s+of\s+(?:the|a|an|[\w'’]+['’]s)\s+(?:\w+\s+){0,2}?"
                        r"(?:shop|store|cafe|café|restaurant|house|flat|apartment|building)\b", re.I)


def _head_en(description: str) -> str:
    """The first part that names a place, from the left ("Corridor of the apartment floor"), through "of" and "in" only
    ("the far corner of the bedroom"): behind any other word is a neighbour."""
    text = re.sub(r"^\s*(?:just\s+)?(?:inside|in(?!\s+front\b)|at)\s+", "", description, flags=re.I)
    while True:
        link = _LINK_EN.search(text)
        head = text[:link.start()] if link else text
        a_side = link and re.match(r"(?:side|end|corner|part|area)\s+of\b", link.group(0), re.I)  # "Bedroom side of the living room"
        if not a_side and _KIND.search(head) or not link or not link.group("part"):
            return head
        text = text[link.end():]


def kind_of(description: str) -> str | None:
    """What a zone is: ``OUTSIDE``, ``INSIDE`` or a room, by the place word its description ends on before it says what is
    beside it ("병실 복도" and "Hospital room corridor" are corridors, "Living room next to the bedroom" a living room). None
    where that part names no place, or only one the zone is next to ("침실 앞", "Just outside the shop")."""
    if _BEFORE_IT.match(description):
        return OUTSIDE
    head = re.split(r"[,;(.]", description.strip(" ."))[0] if re.search(r"[가-힣]", description) else _head_en(description)
    found = list(_KIND.finditer(head))
    if not found or re.match(r"\s*(?:문\s*)?(?:밖|바깥|앞|옆|너머|맞은편|근처|쪽)", head[found[-1].end():]):
        return None
    last = found[-1]
    return OUTSIDE if last.group("out") else INSIDE if last.group("in") else next(iter(rooms(last.group(0))))


def rooms(text: str) -> frozenset[str]:
    return frozenset(k for k, p in _ROOMS.items() if p.search(text))


def places(entry: str, people: People) -> list[tuple[frozenset[str], str]]:
    """``[(who, where)]``: ``OUTSIDE``, ``INSIDE`` or a room, for every place where the words may put somebody. Where the
    camera stands, what somebody looks at and a thing of that place ("복도 창문") are not this."""
    out: list[tuple[frozenset[str], str]] = []
    for sentence in _sentences(entry):
        named = rc4_shot_agreement.mentions(sentence, people)
        alone = _PLACE_ALONE.fullmatch(sentence)
        if alone:
            out.append((frozenset(people), OUTSIDE if alone.group("out") else next(iter(rooms(sentence)))))
            continue
        for m in _PLACE_KO.finditer(sentence):
            who = _placed_ko(sentence, m, named, people)
            out += [(who, where) for where in _where(m, who, named)] if who else []
        for m in _PLACE_EN.finditer(sentence):
            who = _placed_en(sentence, m, named, people)
            out += [(who, where) for where in _where(m, who, named)] if who else []
    return out


def _where(m: re.Match[str], who: frozenset[str], named: list[tuple[int, int, str]]) -> Iterable[str]:
    if m.group("beyond"):
        others = {k for _s, _e, k in named} - who
        done_to = any(k in who and (_OBJECT_KO.match(m.string, e) or _OBJECT_EN.search(m.string[:s])) for s, e, k in named)
        return [BEYOND_FROM if others and done_to else BEYOND]
    return [OUTSIDE] if m.group("out") else [INSIDE] if m.group("in") else sorted(rooms(m.group("room")))


def _ends_as_adnominal(word: str) -> bool:
    """A Korean word ending in ㄴ: "선", "있는", "물러선" stand before the one they describe."""
    return bool(word) and "가" <= word[-1] <= "힣" and (ord(word[-1]) - 0xAC00) % 28 == 4


def _placed_ko(sentence: str, m: re.Match[str], named: list[tuple[int, int, str]], people: People) -> frozenset[str]:
    particle, side = m.group("particle"), m.group("side")
    if side == "쪽" and particle in ("으로", "로"):
        return frozenset()  # towards it
    ahead = next((n for n in named if n[0] >= m.end()), None)
    if m.group("beyond"):
        return _across_it(sentence, m, named, people, _PART)
    if particle is None and (side and side != "쪽" or re.match(r"\s*,", sentence[m.end():]) and re.search(r"안쪽?$", m.group(0).strip())):
        particle = "에"  # "복도 한가운데 서 있다", "가게 안, 준호가 …"
    if ahead:
        words = sentence[m.end():ahead[0]].split()
        if (not words and particle in (None, "의")) or (
                words and len(words) <= 4 and _ends_as_adnominal(words[-1]) and particle != "의"
                and not any(re.search(r"(?:이|가|을|를)$", w) for w in words)):
            return frozenset({ahead[2]})
    if particle is None or particle == "의" or (particle == "에서" and _CAMERA_KO.search(sentence, m.end())):
        return frozenset()  # a thing of the place, or the camera's
    acting = [n for n in named if not _OTHER_ROLE_KO.match(sentence, n[1])]
    before, after = [n for n in acting if n[1] <= m.start()], [n for n in acting if n[0] >= m.end()]
    p0, p1 = _around(_PART, sentence, m.start(), m.end())
    j0, j1 = _around(_JOINED_KO, sentence, m.start(), m.end())
    if any(j0 <= n[0] < j1 for n in after):  # the clause names its own person
        p0, p1 = max(p0, j0), min(p1, j1)
    if after and after[0][0] < p1 and not any(n[0] >= p0 for n in before) and not _SOMEBODY.search(sentence[p0:m.start()]):
        return frozenset({after[0][2]})  # "…, 복도에 준호가 서 있다"
    if _SOMEBODY.search(sentence[:m.start()]):
        return frozenset(people)
    if before:
        who = {before[-1][2]}
        for a, b in zip(reversed(before[:-1]), reversed(before[1:]), strict=True):
            if not re.fullmatch(r"\s*(?:와|과|이랑|랑|하고|,)\s*(?:[가-힣]+\s+)?", sentence[a[1]:b[0]]):
                break
            who.add(a[2])
        return frozenset(who)
    if after:
        return frozenset({after[0][2]})
    return frozenset(k for _s, _e, k in named) or (frozenset(people) if _SOMEBODY.search(sentence) else frozenset())


def _placed_en(sentence: str, m: re.Match[str], named: list[tuple[int, int, str]], people: People) -> frozenset[str]:
    if m.group("beyond"):
        return _across_it(sentence, m, named, people, _CLAUSE_EN)
    if (m.group(0).lower().startswith("from") or "camera" in sentence[:m.start()].lower()) and _CAMERA_EN.search(sentence[:m.start()]) or re.search(r"(?:\b(?:not|never)|n['’]t)\s+(?:\w+\s+)?$", sentence[:m.start()], re.I):
        return frozenset()
    c0, c1 = _around(_CLAUSE_EN, sentence, m.start(), m.end())
    for a in re.finditer(r"\band\s+", sentence):  # "Jun waits in the corridor and Mina stands in the entryway"
        if any(n[0] == a.end() for n in named) and _PLACE_EN.search(sentence, c0, a.start()) and _PLACE_EN.search(sentence, a.end(), c1):
            c0, c1 = (a.end(), c1) if a.end() <= m.start() else (c0, min(c1, a.start())) if a.start() >= m.end() else (c0, c1)
    part = [k for s, _e, k in named if c0 <= s < c1]
    told = [n for n in named if n[1] <= m.start() and re.match(r",?\s*who\b(?!.*\bwho\b)", sentence[n[1]:m.start()], re.I)]
    there = re.match(r",?\s*where\s+", sentence[m.end():], re.I)
    if told:
        return frozenset({told[-1][2]})  # "… at Jun, who stands in the hallway"
    if there and any(n[0] == m.end() + there.end() for n in named):
        return frozenset({n[2] for n in named if n[0] == m.end() + there.end()})  # "into the bedroom, where Mina …"
    if _SOMEBODY.search(sentence[c0:c1]):
        return frozenset(people)
    before, after = [n for n in named if n[1] <= c0], [n for n in named if n[0] >= c1]
    if not part and before and sentence[before[-1][1]:c0].strip() == ",":
        return frozenset({before[-1][2]})  # "Mina, standing in the hallway, watches Jun"
    if not part and after and m.group(0).lower().startswith("from"):
        return frozenset({after[0][2]})  # "From the living room, Mina sees Jun"
    return frozenset(part or [k for _s, _e, k in named])


_LOOKS_EN = re.compile(r"\b(?:look|peek|peer|star|gaz|glanc|glar|squint|watch|lean)\w*\s+(?:\w+\s+){0,3}$", re.I)
_OBJECT_KO, _OBJECT_EN = re.compile(r"\s*(?:을|를|에게|한테)"), re.compile(r"\b(?:at|to|towards?|for|calls?|sees?|watch(?:es|ing)?)\s+$", re.I)
_LOOKS_KO = re.compile(r"(?:로|를)?\s*(?:[가-힣]+(?:을|를)?\s+){0,2}?(?:들여다|내다|바라|쳐다|건너다|넘겨다|훔쳐|엿|노려|살펴)\s?(?:보|본|봤|봐)")


def _across_it(sentence: str, m: re.Match[str], named: list[tuple[int, int, str]], people: People,
               clause: re.Pattern[str]) -> frozenset[str]:
    """Whom the words show beyond the door: the one named next, else the last one before ("Jun waits beyond the door")."""
    after = [n for n in named if n[0] >= m.end()]
    if m.groupdict().get("particle") == "에":  # "너머에 서서 미나를 부른다": she is only called
        after = [n for n in after if not _OTHER_ROLE_KO.match(sentence, n[1])]
    c0, c1 = _around(clause, sentence, m.start(), m.end())
    before = [n for n in named if c0 <= n[0] < m.start()]
    shown = after and after[0][0] < c1
    korean = "particle" in m.groupdict()
    if korean and m.group("particle") == "에서" or re.search(r"\bfrom\s+$", sentence[:m.start()], re.I):  # who acts from there
        acts = [n for n in before if not _OTHER_ROLE_KO.match(sentence, n[1])]
        if acts:
            return frozenset({acts[-1 if korean else 0][2]})
    stands_there = korean and m.group("particle") == "에"
    if before and not shown and not stands_there and (
            _LOOKS_EN.search(sentence, before[-1][1], m.start()) or _LOOKS_KO.match(sentence, m.end())):
        return frozenset(people) - {n[2] for n in before}  # they look through it: whoever is there is one of the others
    if after and (after[0][0] < c1 or not before):
        return frozenset({after[0][2]})
    if before:
        return frozenset({before[-1][2]})
    return frozenset(people) if _SOMEBODY.search(sentence) else frozenset()

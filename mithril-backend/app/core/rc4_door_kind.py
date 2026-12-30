"""How a door is made, read from what is written of it, for any story: told as hinged only where the words name one door and nothing beside it.

A wrong kind is dear: a door told and asked as something it is not sends a right picture back, twice, and holds the clip. An unread one only
goes without its own questions. So the door is the noun of the description ("a steel door leading to the lift lobby" is a steel door, "a
curtain in place of a door" is none), and any word of another mechanism, wherever it stands, leaves the kind unsure.

Pure: words in, a kind out. English and Korean, the languages a story is written in here.
"""

from __future__ import annotations

import re

HINGED, SLIDES, UNSURE = "hinged", "slides", "unsure"

# Where the noun of a description ends and what is said of it begins. Not inside a compound ("outward-opening door").
_REST = re.compile(r"(?<![-\w])(?:with(?:out)?|of|in(?:to|side)?|on(?:to)?|to|at|by|for|from|through|between|beside|behind|beyond|below|above|under|over|near|next|"
                   r"across|along|against|facing|leading|opening|opens|connecting|connects|joining|joins|separating|separates|giving|set|hung|hanging|covered|"
                   r"painted|made|built|that|which|whose|where|when|and|or|as|is|was|has|stands|standing)(?![-\w])|[;:(\[–—]|\s-\s|\.(?:\s|$)", re.I)
_ONE = re.compile(r"\b(?:door|gate)$", re.I)
_MANY = re.compile(r"\b(?:doors|gates)$", re.I)
_ONE_KO = re.compile(r"(?:문|도어|게이트)$")
_NO_DOOR_KO = re.compile(r"(?:창문|창호문|들창문|신문|질문|소문|주문|지문|논문|안내문|항문)$")
_SLIDING = re.compile(r"\b(?:sliding|pocket|shoji|fusuma)\s+(?:[\w-]+\s+){0,2}(?:doors?|gates?)$|\b(?:elevator|lift)\s+doors?$|\b(?:shoji|fusuma)$|"
                      r"(?:미닫이|미서기|슬라이딩|슬라이드)\s*(?:[가-힣]+\s*){0,2}(?:문|도어|게이트)$|(?:엘리베이터|승강기)\s*(?:문|도어)$|(?:미닫이|미서기)$", re.I)
_MADE_SLIDING = re.compile(r"\b(?:sliding|pocket|shoji|fusuma|elevator|lift|rails?|tracks?|rollers|wheels|"
                           r"(?:two|three|four|multi|\d)[- ]?panel)\b|미닫이|미서기|슬라이딩|슬라이드|엘리베이터|승강기|레일|바퀴", re.I)
# Another way of moving, more leaves than one, or a kind of door that is made in several ways. Anywhere in the words: which part they speak of is not read.
_OTHER = re.compile(
    r"\b(?:sliding|slides?|slid|pocket|automatic|electric|motori[sz]ed|elevators?|lifts?|escalators?|shutters?|roll(?:er|ing|s|-?up|-?down)?|revolving|rotating|revolves|pivot(?:s|ing)?|"
    r"turnstiles?|bi-?fold(?:ing)?|fold(?:s|ing)?|accordion|concertina|double|twin|two|both|pair\s+of|paired|leaves|leafs|half|halves|split|dutch|stable|french|saloon|batwing|swinging|barn|"
    r"garage|hangar|beaded|overhead|up-and-over|trap-?doors?|hatch(?:es)?|flaps?|drawbridge|portcullis|tent|train|subway|metro|tram|bus|van|lorry|truck|platform|screen\s+doors?|cell|prison|jail|"
    r"airlock|blast|temple|church|palace|castle|city|cathedral|rails?|tracks?|rollers|wheels|casters|barrier|boom|toll|crossing|torii|canvas|cloth|fabric|vinyl|plastic|curtain\s+doors?|"
    r"(?:two|three|four|multi|\d)[- ]?(?:leaf|panel|wing))\b(?!\s+(?:of|vestry))|\btrap\s+doors?\b|"
    r"레일|바퀴|연동|(?:세|네|\d)\s*짝|위로|벽\s*(?:속|안)으로|톨게이트|차단|수문|갑문|홍살문|비닐|캔버스|천\s*(?:으로|문)|거적|"
    r"미닫이|미서기|슬라이[드딩]|자동|전동|엘리베이터|승강기|에스컬레이터|셔터|회전|피벗|접이|접히|폴딩|자바라|아코디언|양여닫|쌍여닫|양문|양쪽|양개|쌍문|두\s*짝|두\s*개|여러|한\s*쌍|반문|차고|격납|"
    r"해치|뚜껑|덮개|텐트|천막|발\s*문|주렴|지하철|전철|열차|기차|버스|트럭|승강장|스크린|감방|감옥|옆으로|성문|대문|정문|교문|솟을|한옥|궁|성당|사찰", re.I)
# Doors that most often slide where nothing is said of it; hinged only where the words say so.
_OFTEN_SLIDES = re.compile(r"\b(?:verandas?|balcony|balconies|patio|terrace|deck|closet|wardrobe|supermarket|mall|airport|hospital|operating|showroom|shower)\b|"
                           r"베란다|발코니|테라스|벽장|붙박이|옷장|중문|수술실|마트|백화점|공항|병원|샤워", re.I)
_ON_HINGES = re.compile(r"\bhinge[sd]?\b|(?<![양쌍])여닫이|경첩", re.I)
_CLOTH = re.compile(r"\b(?:curtains?|drapes?|blinds?|beads?)\b|커튼|장막|휘장|가림막", re.I)


def noun(words: str) -> str:
    """The door itself in a description: "Thick steel vault door" of "Thick steel vault door with a wheel handle, the only way in"."""
    said = " ".join(str(words or "").split())
    head = said[:m.start()] if (m := _REST.search(said)) and not re.search(r"[가-힣]", said) else re.split(r"[;:(\[–—.]", said)[0]
    parts = [p.strip() for p in head.split(",") if p.strip()]
    return next((p for p in parts if _is_door(p)), parts[-1] if parts else "")


def _is_door(part: str) -> bool:
    return bool(_ONE.search(part) or _MANY.search(part) or _SLIDING.search(part) or _ONE_KO.search(part) and not _NO_DOOR_KO.search(part))


def kind(*said: str) -> str | None:
    """HINGED, SLIDES or UNSURE of a door by everything written of it (its name, its look); None where none of it names a door."""
    words = [w for x in said if (w := " ".join(str(x or "").split()))]
    if (one := _as_one(words)) != words and kind(*one) == HINGED:
        return HINGED
    nouns = [n for w in words if _is_door(n := noun(w))]
    if not nouns:
        return None
    if cloth(*words):
        return UNSURE
    slides = [n for n in nouns if _SLIDING.search(n)]
    others = [o for w in words for o in _others(w)]
    if not slides and not any(_ON_HINGES.search(w) for w in words):
        others += [o for w in words for o in _OFTEN_SLIDES.findall(w)]
    if slides:
        return SLIDES if not others else UNSURE
    return HINGED if not others and not any(_SLIDING.search(noun(w)) or _MANY.search(n) for w in words for n in nouns) else UNSURE


# The words for a door of two leaves. They are read past: each leaf hangs as a single door does, and how many there are is told and asked by the
# picture alone ("the office door opposite the double doors" has one, and a "glass door" was drawn with two).
_PAIR = re.compile(r"\b(?:a\s+)?pair\s+of\s+(?=(?:[\w-]+\s+){0,3}(?:doors|gates)\b)|\b(?:double|twin|paired)\s+(?=(?:[\w-]+\s+){0,3}(?:doors?|gates?)\b)|"
                   r"\b(?:double|twin|two)[- ]lea(?:f|ves|ved)\s+|\bdouble-(?=(?:doors?|gates?)\b)|\bfrench\s+(?=(?:[\w-]+\s+){0,2}doors?\b)|"
                   r"(?<![가-힣])[쌍양](?=여닫이)|(?<![가-힣])[쌍양](?=문(?![가-힣]))|두\s*짝(?:짜리|으로\s*된|의)?\s*(?=(?:[가-힣]+\s*){0,2}(?:문|도어|게이트))", re.I)


def _as_one(words: list[str]) -> list[str]:
    return [re.sub(r"\b(door|gate)s\b", r"\1", _PAIR.sub("", w), flags=re.I) if _PAIR.search(w) else w for w in words]


def cloth(*said: str) -> bool:
    """Whether one of these texts is of a curtain or the like and names no door: a low door with a red curtain over its glass is a door."""
    return any(_CLOTH.search(w) and not _is_door(noun(w)) for w in said if w)


def _others(words: str) -> list[str]:
    """The words of another mechanism, but for those that make a sliding door one."""
    rest = _MADE_SLIDING.sub(" ", words) if _SLIDING.search(noun(words)) else words
    return _OTHER.findall(rest)

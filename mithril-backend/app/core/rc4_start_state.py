"""A shot's first picture is the moment before anything in it happens (demo 2026-12-19, shot 2-1).

The approved acting had a woman open the eyes she had closed, and the same shot's ``entry_state`` already had them open:
the picture was drawn from the second, and nobody saw her wake. The rule that a waking shot starts asleep existed behind
the fact gate only, and only as a hold.

``found`` names each person whose own acting changes how they are (waking, falling asleep, standing up, sitting down)
where the ``entry_state`` shows them after that change, or does not say the closed eyes the acting starts from. The
Direction's editor is told (``fact``), so it is put right before anybody is asked; what is left is shown at Step 4
(``rc4_shot_agreement``).

Sure cases only: the first change in somebody's acting, and words that are plainly of the same person.

Pure: no I/O, no settings, no model call.
"""

from __future__ import annotations

import re
from typing import Any

from app.core import rc3_step4_words
from app.core.rc4_direction_facts import TRANSITIONS

CODE = "START_AFTER_CHANGE"

_SLEEP = {t["id"]: t for t in TRANSITIONS}
# "눈을 뜨고 지켜본다" keeps them open; it opens them only beside a word of how, of closed eyes or of sleep
_JUST_OPEN = re.compile(r"^눈(?:꺼풀)?(?:을|이|도)?\s*(?:뜨(?:며|면서|고|는|자)|떠)")
_WERE_SHUT = re.compile(r"감(?:고\s*있던|았던|은|긴)|잠|자던|자고|꿈|깨|깬|\bclosed\b|\bshut\b|\basleep\b|\bsleep", re.I)
_STARTS_SHUT = re.compile(r"(?:감고\s*있던|감았던|감겨\s*있던|감긴)\s*(?:두\s*)?눈|잠들어\s*있던|자고\s*있던|"
                          r"\b(?:closed|shut)\s+eyes\s+(?:\w+\s+)?open|\bopens?\s+(?:her|his|their)\s+(?:closed|shut)\s+eyes", re.I)
_SHUT = re.compile(r"감|잠|자고|자는|\bclosed\b|\bshut\b|\basleep\b|\bsleep", re.I)

_NO_RISE = r"(?<!일이\s)(?<!일\s)(?<!사건이\s)(?<!변화가\s)(?<!소동이\s)(?<!바람이\s)(?<!먼지가\s)(?<!불길이\s)(?<!파도가\s)(?<!싸움이\s)"
# The English of it: "snaps her closed eyes open", "her eyes flutter open"; "opens her eyes wide" is surprise (눈을 크게 뜬다)
_EN_WAKES = (r"\b(?:snaps?|blinks?|flutters?|forces?|pries|cracks?)\s+(?:her|his|their)\s+(?:\w+\s+)?eyes\s+open\b|"
             r"\beyes\s+(?:\w+ly\s+)?(?:flutter|snap|fly|blink|drift|crack|shoot|pop)\s+open\b|"
             r"\bopens?\s+(?:her|his|their)\s+(?:closed|shut|sleepy|heavy)\s+eyes\b|\b(?:jolts?|starts?|comes?|snaps?)\s+awake\b")
_EN_SURPRISED = r"(?<!\w)opens?\s+(?:her|his|their)\s+eyes\s+(?:wide|wider)\b"
_EN_AWAKE = r"\b(?:wide[- ])?open\s+eyes\b|\beyes\s+(?:\w+\s+){0,2}open\b"
_FEET = r"(?:\s+(?:back|up))?\s+to\s+(?:her|his|their)\s+feet\b"
_SEAT = r"(?:chair|sofa|couch|bench|seat|stool|armchair|bed|floor|ground|step|steps|stairs|swing|throne|pew)\b"


def _either(a: re.Pattern[str], b: str) -> re.Pattern[str]:
    return re.compile(f"{a.pattern}|{b}", re.I)


CHANGES: tuple[dict[str, Any], ...] = (
    {"id": "waking", "doing": _either(_SLEEP["waking"]["doing"], _EN_WAKES), "result": _either(_SLEEP["waking"]["result"], _EN_AWAKE),
     "start": "눈을 감은 모습", "does": "눈을 뜬다"},
    {"id": "falling_asleep", "doing": _SLEEP["falling_asleep"]["doing"], "result": _SLEEP["falling_asleep"]["result"],
     "start": "눈을 뜬 모습", "does": "눈을 감거나 잠든다"},
    {"id": "standing_up",
     "doing": re.compile(_NO_RISE + r"일어(?:선다|서며|서고|서서|나며|나고|난다|나서(?!지))|\b(?:stands|gets|rises)\s+up\b|"
                         r"\b(?:rises?|jumps?|leaps?|springs?|gets?|scrambles?|struggles?|staggers?|climbs?)" + _FEET + r"|"
                         r"\b(?:rises?|jumps?\s+up|springs?\s+up|gets?\s+up)\s+(?:\w+ly\s+)?from\s+(?:the|a|an|her|his|their)\s+(?:\w+\s+)?" + _SEAT, re.I),
     "result": re.compile(r"일어\s*서\s*있|일어나\s*(?:서|선)|일어선|(?<![가-힣])(?:서\s*있|선\s*채)|\bstanding\b|\bstands\b(?!\s+up)|\bon\s+(?:her|his|their)\s+feet\b", re.I),
     "start": "일어서기 전의 모습", "does": "일어선다"},
    {"id": "sitting_down",
     "doing": re.compile(r"(?:주저|털썩\s*|풀썩\s*|천천히\s*|조심스럽게\s*|조심스레\s*|슬며시\s*)앉(?:는다|으며|고(?!\s*있)|아\s*버)|(?<![가-힣])앉는다|"
                         r"\bsits?\s+(?:back\s+)?down\b|\btakes?\s+(?:a|her|his|their)\s+seat\b|"
                         r"\b(?:sinks?|drops?|slumps?|collapses?|settles?|flops?)\s+(?:\w+ly\s+)?(?:back\s+)?(?:down\s+)?(?:into|onto|in|on|to)\s+"
                         r"(?:the|a|an|her|his|their)\s+(?:\w+\s+)?" + _SEAT, re.I),
     "result": re.compile(r"앉아\s*있|앉은|\bsitting\b|\bseated\b", re.I),
     "start": "앉기 전의 모습", "does": "앉는다"},
)
# The same in English: how it starts, and what they do.
_EN = {"waking": ("eyes still closed", "opens their eyes"), "falling_asleep": ("eyes still open", "closes their eyes or falls asleep"),
       "standing_up": ("not standing yet", "stands up"), "sitting_down": ("not seated yet", "sits down")}
_THERE_AND_BACK = re.compile(r"감았다|떴다\s*감|깜[빡박]|앉았다|일어섰다|일어났다가|\bblink", re.I)  # changed and changed back: nothing sure
_HALF = re.compile(r"(?:반쯤|엉거주춤|막)\s*$")
_SENTENCE = re.compile(r"(?<=[.!?。;])\s+|\n+")
_NAMES_IT = re.compile(r"^(?:[가-힣]*\s+){0,2}?$")  # "눈을 번쩍 뜬 [잠옷 차림의] 나린"
_OBJECT = re.compile(r"^(?:을|를|에게|한테|의|과|와)(?![가-힣])|^['’]s\b")


def people(shot: dict[str, Any], names: dict[str, str] | None) -> dict[str, list[str]]:
    """``{entity ID: what the words call them}`` of everybody the shot has."""
    ids = [str(a.get("actor_ref")) for a in shot.get("acting") or [] if isinstance(a, dict) and a.get("actor_ref")]
    ids += [str(a)[5:] for a in shot.get("asset_ids") or [] if str(a).startswith("CHAR:")]
    return {i: _spelled(str((names or {}).get(i) or "")) for i in dict.fromkeys(ids)}


def starts_asleep(shot: dict[str, Any] | None) -> bool:
    """Whether the first picture has the shot's one person with closed eyes: they open later, or never."""
    return bool(shot) and len(people(shot, None)) == 1 and rc3_step4_words.eyes_shut(shot)


def _spelled(name: str) -> list[str]:
    words = name.split()
    out = [name, *([words[-1]] if len(words) > 1 and len(words[-1]) > 1 else []), *([words[0]] if len(words) > 1 and not re.search("[가-힣]", name) else [])]
    if re.fullmatch(r"[가-힣]{3}", name):
        out.append(name[1:])
    return [n for n in dict.fromkeys(out) if n]


def _whose(text: str, start: int, end: int, cast: dict[str, list[str]]) -> str | None:
    """Whose state the words at ``start`` tell: the one they run on to ("눈을 뜬 나린"), else the last one named before
    them in the sentence who is not its object; the only person of the shot where nobody is named. None: not sure."""
    if len(cast) == 1:
        return next(iter(cast))
    if not all(cast.values()):
        return None
    said = [n for ns in cast.values() for n in ns]
    if len(set(said)) < len(said):
        return None  # two go by one name (somebody and their younger self)
    found = sorted((m.start(), m.end(), k) for k, ns in cast.items() for n in ns for m in re.finditer(re.escape(n), text, re.I))
    if re.search(r"[뜬은선깬든]$", text[start:end]):
        near = next((f for f in found if f[0] >= end), None)
        if near and _NAMES_IT.match(text[end:near[0]].lstrip(" ")):
            return near[2]
    before = [f for f in found if f[1] <= start and not _OBJECT.match(text[f[1]:])]
    if before:
        return before[-1][2]
    return None


def _first_change(said: list[str]) -> tuple[dict[str, Any], str] | None:
    """The first change somebody's acting makes, and the words that say it."""
    for text in said:
        if _THERE_AND_BACK.search(text):
            return None
        here = []
        for change in CHANGES:
            for m in change["doing"].finditer(text):
                if change["id"] == "waking" and re.match(_EN_SURPRISED, text[m.start():], re.I):
                    continue
                if change["id"] == "waking" and _JUST_OPEN.match(m.group(0)) and not _WERE_SHUT.search(text):
                    continue
                here.append((m.start(), change, text))
                break
        if here:
            _at, change, text = min(here, key=lambda x: x[0])
            return change, text
    return None


def found(shot: dict[str, Any], names: dict[str, str] | None = None, unsaid: bool = False) -> list[dict[str, Any]]:
    """``[{"who": entity ID, "change", "said": the words of the first picture, or "" where it leaves the start out}]``.
    ``unsaid``: somebody who wakes is named too where the first words only leave out that their eyes are still closed (the
    editor can say it; a person is asked only where the acting itself names the closed eyes)."""
    entry = str(shot.get("entry_state") or "")
    if not entry.strip():
        return []
    cast = people(shot, names)
    acts: dict[str, list[str]] = {}
    for a in shot.get("acting") or []:
        if isinstance(a, dict) and isinstance(a.get("instruction"), str):
            acts.setdefault(str(a.get("actor_ref")), []).append(a["instruction"])
    out = []
    for who, said in acts.items():
        first = _first_change(said)
        if first is None:
            continue
        change, text = first
        hit = None
        for sentence in _SENTENCE.split(entry):
            for m in change["result"].finditer(sentence):
                if not _HALF.search(sentence[:m.start()]) and _whose(sentence, m.start(), m.end(), cast) == who:
                    hit = m.group(0).strip()
                    break
            if hit:
                break
        if hit:
            out.append({"who": who, "change": change["id"], "said": hit})
        elif change["id"] == "waking" and len(cast) == 1 and (unsaid or _STARTS_SHUT.search(text)) and not _SHUT.search(entry):
            out.append({"who": who, "change": change["id"], "said": ""})
    return out


HELD = "ASLEEP_HOLDING"
_GRIPS = re.compile(r"쥐(?:고|여|인|어)|쥔|움켜|들고\s*있|든\s*채|들려\s*있|잡혀\s*있|붙잡고|\b(?:grip|hold|held|clutch|clasp)\w*\b", re.I)
_ARM_UP = re.compile(r"치켜|들어\s*올|천장을\s*향해|허공|위로\s*(?:뻗|들)|들려\s*있|\b(?:raised|lifted|outstretched|held\s+(?:up|high|out)|reaching\s+up)\b|"
                     r"\b(?:toward|towards|to)\s+the\s+ceiling\b|\bin(?:to)?\s+the\s+air\b", re.I)
_EMPTY = re.compile(r"빈\s*(?:오른|왼|두\s*)?손|빈손|\bempty\b", re.I)


def holds_asleep(shot: dict[str, Any]) -> str | None:
    """The only person of the shot, when it opens on them asleep (or they wake in it) with something held up in a raised
    hand: nobody sleeps like that (owner, 2026-12-20). A book or a doll in a sleeper's arms is left alone."""
    entry, cast = str(shot.get("entry_state") or ""), people(shot, None)
    if len(cast) != 1 or _EMPTY.search(entry) or not (_GRIPS.search(entry) and _ARM_UP.search(entry)):
        return None
    who = next(iter(cast))
    first = _first_change([str(a.get("instruction") or "") for a in shot.get("acting") or [] if isinstance(a, dict)])
    return who if rc3_step4_words.eyes_shut(shot) or (first and first[0]["id"] == "waking") else None


def facts(direction: dict[str, Any], names: dict[str, str] | None = None, english: bool = False) -> list[dict[str, Any]]:
    """``found`` of every shot, as the Direction's editor is told what code measured."""
    by_id = {c["id"]: c for c in CHANGES}
    out = []
    for shot in direction.get("shots") or []:
        if who := holds_asleep(shot):
            name = (names or {}).get(who) or who
            out.append({"shot_id": shot.get("shot_id"), "code": HELD, "detail": (
                f"{name} is asleep as this shot opens, yet holds something up in a raised hand; a sleeper does not. In entry_state the thing "
                "lies within reach (beside the pillow, on a table) and the hand is empty; it is picked up in acting, after they wake. A hand that "
                "reaches out of a dream is empty, and the face shows the dream.") if english else (
                f"이 샷은 {name}이(가) 자고 있을 때 시작하는데, 무언가를 쥔 손을 들고 있다. 자는 사람은 그러지 않는다. entry_state에서 그 물건은 손이 닿는 "
                "곳(베개 옆, 탁자 위)에 놓고 손은 비운다. 물건은 깨어난 뒤 acting에서 집는다. 꿈 때문에 손을 뻗고 있다면 빈손이고, 얼굴에 그 꿈이 보인다.")})
        for f in found(shot, names, unsaid=True):
            change = by_id[f["change"]]
            if english:
                says = f"entry_state already says '{f['said']}'" if f["said"] else "entry_state does not say how they were before it"
                out.append({"shot_id": shot.get("shot_id"), "code": CODE,
                            "detail": f"In this shot's acting {(names or {}).get(f['who']) or f['who']} {_EN[change['id']][1]}, but {says}. The "
                                      f"first picture is the moment right before it happens. Write entry_state as {_EN[change['id']][0]}, "
                                      "and the change only in acting and exit_state."})
                continue
            says = f"entry_state에 이미 '{f['said']}'라고 쓰여 있다" if f["said"] else "entry_state가 그 전의 모습을 쓰지 않았다"
            out.append({"shot_id": shot.get("shot_id"), "code": CODE,
                        "detail": f"이 샷의 연기에서 {(names or {}).get(f['who']) or f['who']}이(가) {change['does']}. 그런데 {says}. "
                                  f"첫 화면은 그 일이 일어나기 직전이다. entry_state를 {change['start']}으로 고치고, 바뀐 모습은 "
                                  "acting과 exit_state에만 쓴다."})
    return out

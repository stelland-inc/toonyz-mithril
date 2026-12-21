"""RC3 integrity checks and evidence map (audit P2; folds in RC3-06 and RC3-13).

R1's StoryPack and R2's script, checked against the source paragraphs, the glossary and R2's own declared changes.

Deterministic and warn-only.
- Nothing here calls a model, touches ``checkErrors``, or blocks approval or Direction.
- The findings go to the run as ``sourceChecks`` for the reader to look at before approving.

Two layers:
- **integrity** (L0): references, IDs, ID drift, and the declared-changes ledger (a change R2 declares but did not
  make, or a paragraph declared left out that a beat still uses);
- **evidence** (L1): what the text supports. That is:
  - characters named or only inferred (RC3-13);
  - scene places (RC3-06);
  - events and the ending (RC3-13);
  - beat order against the declared changes;
  - dialogue against the quoted lines;
  - key lines R2 dropped;
  - a hidden identity named on screen;
  - kinship words;
  - gender.

Output: ``{version, rules, purpose, findings, counts, coverage, evidence, candidates, failed}``.
- A finding is ``{code, severity, layer, stage, subject, beats, paragraphs, detail}``:
  - ``severity`` is ``warn`` or ``info``;
  - ``stage`` is ``story`` (R1) or ``script`` (R2);
  - ``subject`` is the ID, scene, paragraph or ``change:<n>`` the finding is about;
  - ``detail`` holds names and text for the message, so the page never has to show an ID.
- ``evidence`` maps each beat to what supports it: place status, dialogue class, a backward jump, unsupported actors.
- ``candidates`` are weaker signals that are not shown to the producer. They tell a later semantic check where to read
  first.
- ``failed`` names the checks that crashed on this input. Each check runs on its own, so one bad field costs only that
  check.

A declared change may cite an R1 event ID instead of paragraphs; it is read as that event's paragraphs everywhere.

The caller stamps the result with the script and glossary it was made from (``stamp``), so a page can tell when a
later edit made it stale.

What counts as evidence, in the paragraphs R1 and R2 were given:
- An ID token in the text, written there by span tagging or the legacy tagger.
- A glossary name form. Span tagging's word-and-particle rule applies (``span_tagging._form_at``), so "자취방에서" names
  "나린의 자취방" and "자취방촌" does not.
- Whether that mention sits inside quotation marks or a dash-led line (dialogue).
- R1's own ``source_refs`` for a place. This is weaker evidence: a wrong citation by R1 is not caught.
- The quoted lines of the source, for dialogue: kept (contained, or near-identical), changed, or not in the source.

What this cannot judge, left to the reader and to a later semantic check:
- whether an inference is right;
- tone;
- invented actions or details in a visual beat;
- a changed relationship or speaker without a name to check;
- cause and effect;
- the meaning of narration;
- a place named only to say it is not there, or seen on a screen.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any, TypeVar

from app.core import english_text as en
from app.core import rc3_fidelity as fid
from app.core import span_tagging as st
from app.core import tag_fidelity as tf
from app.prompts.rc3_place_ids import NEW_PLACE_PREFIX

logger = logging.getLogger(__name__)
_T = TypeVar("_T")

VERSION = 2
RULES = "2.3"  # the rule set; measurements name it (docs/audit/rc3_golden_pilot/P2_MEASUREMENT_METHOD.md)
WARN, INFO = "warn", "info"
STORY, SCRIPT = "story", "script"
INTEGRITY, EVIDENCE = "integrity", "evidence"
TRAILER = "trailer"

_INTEGRITY_CODES = frozenset({
    "STORY_DUPLICATE_ID", "STORY_UNKNOWN_SOURCE", "STORY_ID_WRONG_KIND", "STORY_ID_DRIFT", "STORY_ID_NOT_IN_GLOSSARY",
    "SCRIPT_UNKNOWN_SOURCE", "SCRIPT_UNKNOWN_ID", "CHANGE_UNKNOWN_SOURCE", "CHANGE_NOT_APPLIED", "CHANGE_CONTRADICTED",
})

# A closing marker is not story content: "(계속)", "- 끝 -", "다음 화에서", "To be continued".
_MARKER = re.compile(
    r"^[\s(\[<〈《「『\-–—~*=]*(계속|끝|완결?|다음\s*화(?:에서)?|(?:to be )?continued|tbc|fin|the end|end|(?:in the )?next (?:episode|chapter|time))"
    r"[\s)\]>〉》」』\-–—~*=.!…]*$",
    re.IGNORECASE,
)

# Declared changes that show a paragraph in this script (so a beat should cite it), and those that move material.
# ``defer`` is not among the shown: R2 uses it for material kept for a later episode as often as for later in this one,
# so a deferral no beat shows is a note, not a warning.
_SHOWN_OPS = frozenset({"visualize", "merge", "compress", "keep", "reorder"})
_MOVING_OPS = frozenset({"reorder", "defer", "merge", "compress", "visualize"})
_LOOSE_OPS = frozenset({"merge", "compress"})  # the words of a line may change under these
_NOT_HERE_OPS = frozenset({"omit", "defer"})  # declared not shown in this script

# Dialogue: a sentence is kept when it sits inside a quoted line, or is near-identical to one.
_KEPT_RATIO = 0.97
_NEW_BELOW = 0.5  # share of the sentence found in the cited lines, below which the sentence is new
_FLIP_RATIO = 0.4  # how close a sentence must be to a source sentence before a negation difference counts
_VOICED_NARRATION = 0.8  # share of a sentence found in the nearby narration for it to count as voiced narration
_SENTENCE_END = re.compile(r"(?<=[.!?…~])" + en.NOT_AN_END + r"\s+")
# A "no" that negates a predicate. "말고" after a noun ("커피 말고 차") means "instead of" and is not one; after -지
# ("가지 말고") it is.
_NEGATION = re.compile(r"않|못|없|아니|절대|지\s*(?:마|말)")
# A "no" said on its own before the line goes on ("아니, 그게 아니라", "아뇨! 저는…"): an interjection or an answer,
# not a negation of what follows. It is masked before a line is compared.
_INTERJECTION = re.compile(r"(?:^|(?<=[.!?…~,]))[\s“\"'‘「『]*(?:아니요|아니야|아니|아뇨)\s*[,.!?…~]+")
# A negation that comes before the predicate it negates ("못 가", "절대 가지"); the others come after it.
_PRE_NEGATION = re.compile(r"못|절대")

# Kinship words, by relation. "<name>의 <word>" in R1 or R2 needs a word of the same relation, or of its reverse
# ("나린의 동생" is supported by the sibling calling 나린 "누나"), as a word of its own in the source.
_KIN = {
    "father": ("아버지", "아빠", "부친", "아버님", "아바마마", "부왕"),
    "mother": ("어머니", "엄마", "모친", "어머님", "어마마마", "모후"),
    "older_brother": ("형", "형님", "오빠", "오라버니"),
    "older_sister": ("누나", "누님", "언니"),
    "younger_sibling": ("동생", "남동생", "여동생"),
    "son": ("아들",),
    "daughter": ("딸",),
    "grandfather": ("할아버지",),
    "grandmother": ("할머니",),
    "grandchild": ("손자", "손녀"),
    "spouse": ("남편", "아내", "부인"),
    "fiance": ("약혼자", "약혼녀"),
    "uncle_aunt": ("삼촌", "이모", "고모", "숙부", "숙모"),
    "nephew_niece": ("조카",),
}
_KIN_WORD = {w: rel for rel, words in _KIN.items() for w in words}
_KIN_REVERSE = {
    "father": ("son", "daughter"),
    "mother": ("son", "daughter"),
    "son": ("father", "mother"),
    "daughter": ("father", "mother"),
    "older_brother": ("younger_sibling",),
    "older_sister": ("younger_sibling",),
    "younger_sibling": ("older_brother", "older_sister"),
    "grandfather": ("grandchild",),
    "grandmother": ("grandchild",),
    "grandchild": ("grandfather", "grandmother"),
    "spouse": ("spouse",),
    "fiance": ("fiance",),
    "uncle_aunt": ("nephew_niece",),
    "nephew_niece": ("uncle_aunt",),
}
_PARTICLE_AFTER = r"(?=$|[\s.,!?'\"”’)]|이|가|은|는|을|를|의|와|과|에게|께|도|만|로|으로)"
# A kinship word as a word of its own: "형사" and "딸기" are not 형 and 딸. A few prefixes still make one ("큰형",
# "친오빠", "새엄마"), and so do vocative and plural endings ("언니야", "형님들").
_KIN_BEFORE = r"(?:(?<![가-힣])|(?<=[친큰외새])|(?<=작은)|(?<=막내)|(?<=의붓))"
_KIN_AFTER = (r"(?=$|[^가-힣]|이|가|은|는|을|를|의|와|과|에게|한테|께|도|만|로|으로|랑|하고|야|아|들|처럼|보다|였|이었|이다"
              r"|인)")

# The same relations in English. "Brother" and "sister" do not say who is older: ``sibling`` stands for all three.
_KIN_EN = {
    "father": ("father", "dad", "daddy", "papa"),
    "mother": ("mother", "mom", "mum", "mommy", "mummy", "mama"),
    "older_brother": ("older brother", "elder brother", "big brother"),
    "older_sister": ("older sister", "elder sister", "big sister"),
    "younger_sibling": tuple(f"{a} {b}" for a in ("younger", "little", "kid", "baby")
                             for b in ("brother", "sister", "sibling")),
    "sibling": ("brother", "sister", "sibling", "twin"),
    "son": ("son",),
    "daughter": ("daughter",),
    "grandfather": ("grandfather", "grandpa", "granddad", "grandad"),
    "grandmother": ("grandmother", "grandma", "granny"),
    "grandchild": ("grandson", "granddaughter", "grandchild"),
    "spouse": ("husband", "wife", "spouse"),
    "fiance": ("fiancé", "fiancée", "fiance", "fiancee"),
    "uncle_aunt": ("uncle", "aunt", "auntie"),
    "nephew_niece": ("nephew", "niece"),
}
_KIN_EN_WORD = {w: rel for rel, words in _KIN_EN.items() for w in words}
_KIN_EN_WORDS = "|".join(sorted(_KIN_EN_WORD, key=len, reverse=True))
_SIBLINGS = ("older_brother", "older_sister", "younger_sibling", "sibling")

# Gender words. A pronoun at the start of a sentence that names no one refers to the one person named just before.
_FEMALE_WORDS = frozenset({"여자", "여성", "소녀", "여자아이", "아가씨", "아줌마", "할머니", "여학생", "어머니", "엄마", "딸",
                           "누나", "언니", "여동생", "아내", "부인", "그녀"})
_MALE_WORDS = frozenset({"남자", "남성", "소년", "남자아이", "청년", "아저씨", "할아버지", "남학생", "아버지", "아빠", "아들",
                         "형", "오빠", "남동생", "남편"})
_PRONOUN_START = re.compile(r"^\s*(그녀|그)(는|가)(?=\s|$)")  # a subject; 그를/그의 at the start mean someone else
_FEMALE_EN = frozenset({"woman", "girl", "lady", "female", "schoolgirl", "mother", "mom", "mum", "daughter", "sister", "wife",
                        "grandmother", "grandma", "aunt", "niece", "girlfriend", "queen", "princess", "waitress", "actress",
                        "widow", "bride"})
_MALE_EN = frozenset({"man", "boy", "guy", "gentleman", "male", "schoolboy", "father", "dad", "son", "brother", "husband",
                      "grandfather", "grandpa", "uncle", "nephew", "boyfriend", "king", "prince", "waiter", "actor",
                      "widower", "groom"})
# The first noun phrase of an English sentence ends where what the person does, has or is called begins.
_HEAD_END = re.compile(
    r"[,;:(.!?]|\s(?:who|whom|whose|that|which|with|without|in|of|from|at|on|to|for|by|near|and|is|was|has|had|wearing|"
    r"dressed|named|called|aged|living|working|about|around)\s", re.I)
_PRONOUN_EN = re.compile(r"^[\s“\"'‘]*(She|He)(?=\s)")
_SOMEBODY_EN = re.compile(r"\b(?:" + "|".join(sorted(_FEMALE_EN | _MALE_EN, key=len, reverse=True))
                          + r"|stranger|someone|somebody|figure|voice|person)s?\b", re.I)
_COPULA = re.compile(r"(이었다|였다|이다|이야|다|인)$")


# --- the glossary and the mentions ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Named:
    """Something whose name can be looked for in the text: a glossary entity, or an R1 character the glossary lacks."""

    key: str  # the glossary name, or the R1 ID
    type: str  # CHARACTER | LOCATION | ITEM | …
    ids: tuple[str, ...]
    variant: Any  # span_tagging._Variant: carries the name forms
    phrase: re.Pattern[str] | None = None  # a person named in several words: only the whole name names them


@dataclass(frozen=True)
class _Mention:
    key: str
    vid: str | None  # the ID token, when the mention is one
    quoted: bool


def _phrase(name: str, kind: str, shared: frozenset[str] = frozenset()) -> re.Pattern[str] | None:
    """A person whose name is several words ("나린 엄마", "수아의 할아버지", "마법 통신부 기사들") is named by the whole
    name (with or without 의 after a word) or by its last word, the head noun ("엄마가", "기사들은"), but never by the
    other words alone: "나린" names 나린, not 나린 엄마.

    Span tagging's forms take each word alone, so it would count "나린" for "나린 엄마"."""
    if en.is_english(name):
        return _english_phrase(tf.normalize(name), kind, shared)
    words = [w[:-1] if w.endswith("의") and len(w) > 1 else w for w in tf.normalize(name).split()]
    if kind != "CHARACTER" or len(words) < 2:
        return None
    head = words[-1][:-1] if words[-1].endswith("들") and len(words[-1]) > 1 else words[-1]
    whole = r"(?:의)?\s*".join(map(re.escape, words[:-1])) + r"(?:의)?\s*" + re.escape(head)
    return re.compile(rf"(?<![가-힣])(?:{whole}|{re.escape(head)})(?:들)?{_PARTICLE_AFTER}")


def _english_phrase(name: str, kind: str, shared: frozenset[str] = frozenset()) -> re.Pattern[str] | None:
    """An English name as a story writes it, with a possessive or a Korean particle after it.

    - A person of several words: the whole name, its last word, and the first one when it is a name of its own ("Elena"
      for "Elena Cross"). A name that says what somebody is ("Narin's Mother", "Night Watchman") is found in lower case
      too, and its first words never alone.
    - A place, which a story seldom writes with capitals: the whole name ("the convenience store"), or its last word
      pointed at ("her studio" for "Narin's Studio") when no other place ends in it (``shared``)."""
    parts = [w for w in name.split() if w.lower() not in en.ARTICLES] or name.split()
    if not parts or kind not in ("CHARACTER", "LOCATION") or (kind == "CHARACTER" and len(parts) < 2):
        return None
    words = [re.escape(re.sub(r"['’]s?$", "", w)) for w in parts[:-1]] + [re.escape(parts[-1])]
    whole, head = r"(?:['’]s?)?\s+".join(words), words[-1]
    if kind == "CHARACTER":
        first = en.first_name(" ".join(parts))
        small = en.describes(name)
        forms = [f"(?i:{whole}|{head})" if small else f"{whole}|{head}", *([re.escape(first)] if first else [])]
    else:
        forms = [f"(?i:{whole})" if len(words) > 1 else whole]
        if parts[-1].lower() not in shared:
            forms.append(rf"(?i:(?:the|her|his|their|our|my|this|that)\s+{head})")
    return re.compile(rf"(?<![A-Za-z가-힣_])(?:{'|'.join(forms)})(?:s(?![A-Za-z]))?(?![A-Za-z_])")


def _glossary(glossary: Any) -> tuple[dict[str, _Named], list[_Named]]:
    variants = st._variants(glossary)
    by_id: dict[str, _Named] = {}
    named: list[_Named] = []
    places = [str(e.get("name") or "").lower().split()[-1:] for e in glossary or []
              if isinstance(e, dict) and str(e.get("type") or "").upper() == "LOCATION"]
    shared = frozenset(w[0] for w in places if places.count(w) > 1 and w)
    for entity in glossary or []:
        if not isinstance(entity, dict):
            continue
        ids = tuple(str(v["id"]) for v in entity.get("variants") or [] if isinstance(v, dict) and v.get("id"))
        if not ids:
            continue
        kind = str(entity.get("type") or "").upper() or {"C_": "CHARACTER"}.get(ids[0][:2], "")
        phrase = _phrase(str(entity.get("name") or ""), kind, shared)
        item = _Named(
            key=str(entity.get("name") or ids[0]),
            type=str(entity.get("type") or "").upper(),
            ids=ids,
            variant=None if phrase else next((variants[i] for i in ids if i in variants), None),
            phrase=phrase,
        )
        named.append(item)
        for vid in ids:
            by_id.setdefault(vid, item)
    return by_id, named


def _genders(glossary: Any) -> dict[str, str | None]:
    """Each variant ID's gender, ``female``/``male`` or None when unknown or missing."""
    out: dict[str, str | None] = {}
    for entity in glossary or []:
        if not isinstance(entity, dict):
            continue
        for v in entity.get("variants") or []:
            if isinstance(v, dict) and v.get("id"):
                g = str(v.get("gender") or "").lower()
                out[str(v["id"])] = g if g in ("female", "male") else None
    return out


def _type_of(item: _Named) -> str:
    """The glossary type; an older glossary without one is read from the ID prefix."""
    if item.type:
        return item.type
    prefix = item.ids[0][:2] if item.ids else ""
    return {"C_": "CHARACTER", "L_": "LOCATION", "I_": "ITEM"}.get(prefix, "")


def _full_names(item: _Named) -> set[str]:
    """The glossary name, and a person's given name ("은호" for "백은호"); not the single words of a longer name."""
    name = tf.normalize(item.key).strip()
    given = (tf._given_name(name) or en.first_name(name)) if _type_of(item) == "CHARACTER" else None
    return {n for n in (name, given) if n}


def _drift_target(entity: dict[str, Any], named: list[_Named]) -> _Named | None:
    """The glossary entry an R1 entity not in the glossary stands for, by its display name.

    That is the glossary name or a person's given name, alone or after a modifier ("어린 나린"). "수아 엄마" is not 수아.
    """
    eid = str(entity.get("entity_id"))
    display = tf.normalize(str(entity.get("display_name") or "")).strip()
    words = display.split()
    kind = "CHARACTER" if eid.startswith("C_") else "ITEM" if eid.startswith("I_") else None
    for item in named:
        if (kind is None or _type_of(item) == kind) and _type_of(item) != "LOCATION":
            if display in _full_names(item) or (words and words[-1] in _full_names(item)):
                return item
    return None


def _r1_character(entity: dict[str, Any]) -> _Named:
    """An R1 character the glossary does not have, looked for by its display name."""
    vid = str(entity.get("entity_id"))
    display = str(entity.get("display_name") or "")
    phrase = _phrase(display, "CHARACTER")
    if phrase:
        return _Named(key=vid, type="CHARACTER", ids=(vid,), variant=None, phrase=phrase)
    forms = tf._entity_forms("CHARACTER", display)
    forms = tf._Entity(type=forms.type, names=forms.names, forms=forms.names, pronouns=frozenset())
    return _Named(key=vid, type="CHARACTER", ids=(vid,), variant=st._Variant(vid, "CHARACTER", None, forms))


def _mentions(text: str, named: list[_Named], by_id: dict[str, _Named]) -> list[_Mention]:
    found: list[_Mention] = []
    for line in (text or "").split("\n"):
        quoted = st._quoted_ranges(line)

        def inside(position: int) -> bool:
            return any(a <= position < b for a, b in quoted)

        for match in st._ID_TOKEN.finditer(line):
            owner = by_id.get(match.group(0))
            found.append(_Mention(owner.key if owner else match.group(0), match.group(0), inside(match.start())))
        for item in named:
            if item.phrase is not None:
                found += [_Mention(item.key, None, inside(m.start())) for m in item.phrase.finditer(line)]
        for word, start in st._words(line):
            # Strip opening brackets, dashes and quotation marks: "“한겨울은" names 한겨울, inside the quote.
            lead = len(word) - len(word.lstrip("".join(st._OPENING) + "".join(st._QUOTES) + st._INVISIBLE))
            for item in named:
                if item.variant is not None and st._form_at(word[lead:], item.variant, "name") is not None:
                    found.append(_Mention(item.key, None, inside(start + lead)))
    return found


# --- small helpers -------------------------------------------------------------------------------------------------


def _short(facts: Any) -> str:
    text = str(facts or "").strip()
    first = re.split(r"(?<=[.。!?])\s", text, maxsplit=1)[0].rstrip(".。")
    return first if len(first) <= 40 else first[:39] + "…"


def _clip(text: Any, limit: int = 160) -> str:
    text = str(text or "").strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _place_name(place: str, locations: dict[str, dict[str, Any]], by_id: dict[str, _Named]) -> str:
    if place in by_id:
        return by_id[place].key
    return _short((locations.get(place) or {}).get("facts")) or place


def _finding(
    code: str,
    severity: str,
    stage: str,
    subject: str,
    *,
    beats: Any = (),
    paragraphs: Any = (),
    **detail: Any,
) -> dict[str, Any]:
    return {
        "code": code,
        "severity": severity,
        "layer": INTEGRITY if code in _INTEGRITY_CODES else EVIDENCE,
        "stage": stage,
        "subject": subject,
        "beats": list(beats),
        "paragraphs": list(paragraphs),
        "detail": detail,
    }


def _scenes(script: dict[str, Any] | None) -> list[dict[str, Any]]:
    return [sc for sc in (script or {}).get("scenes") or [] if isinstance(sc, dict)]


def _scene_beats(scene: dict[str, Any]) -> list[dict[str, Any]]:
    return [b for b in scene.get("beats") or [] if isinstance(b, dict)]


def _beats(script: dict[str, Any] | None) -> list[tuple[str, dict[str, Any]]]:
    """``(scene_id, beat)`` in script order."""
    return [(str(sc.get("scene_id")), b) for sc in _scenes(script) for b in _scene_beats(sc)]


def _strs(value: Any) -> list[str]:
    """A list field as its strings; anything else (None, a string, a number) as nothing."""
    return [str(x) for x in value if isinstance(x, str)] if isinstance(value, list) else []


def _records(value: Any) -> list[dict[str, Any]]:
    """A list of records (``story_pack.get("events")``) as its dicts; anything else as nothing."""
    return [x for x in value if isinstance(x, dict)] if isinstance(value, list) else []


_SPAN_GAP = 8  # an event citing just two paragraphs this close is read as the stretch from one to the other


def _event_paragraphs(story_pack: dict[str, Any], order: list[str]) -> dict[str, list[str]]:
    """Each R1 event's paragraphs. Some R1 replies cite an event as its first and last paragraph; two refs at most
    ``_SPAN_GAP`` paragraphs apart are read as that stretch."""
    position = {pid: i for i, pid in enumerate(order)}
    out: dict[str, list[str]] = {}
    for event in _records(story_pack.get("events")):
        refs = [p for p in _strs(event.get("source_refs")) if p in position]
        if len(refs) == 2 and 1 < abs(position[refs[1]] - position[refs[0]]) <= _SPAN_GAP:
            lo, hi = sorted(position[p] for p in refs)
            refs = order[lo: hi + 1]
        out[str(event.get("event_id"))] = refs
    return out


@dataclass(frozen=True)
class _Change:
    index: int
    op: str
    refs: tuple[str, ...]  # paragraphs: an event ID is read as that event's paragraphs
    declared: tuple[str, ...]  # the refs as R2 wrote them
    reason: str


def _changes(script: dict[str, Any] | None, events: dict[str, list[str]] | None = None) -> list[_Change]:
    """Each declared change. A ref that is an R1 event ID stands for the event's paragraphs."""
    events = events or {}
    out = []
    for i, ch in enumerate((script or {}).get("adaptation_changes") or []):
        if isinstance(ch, dict):
            declared = tuple(_strs(ch.get("source_refs")))
            refs = tuple(dict.fromkeys(p for r in declared for p in (events[r] if r in events else [r])))
            out.append(_Change(i, str(ch.get("operation") or "").lower(), refs, declared, str(ch.get("reason") or "")))
    return out


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE_END.split(text or "") if len(fid.normalise(s)) >= 2]


def _trimmed(line: str, source: str) -> bool:
    """Words taken out, nothing added: the line's characters appear in order in the source. A cut that takes out the
    only "no" is not a trim ("그건 내가 한 일이 아니야" → "그건 내가 한 일이야"): it is left for the flip check."""
    if en.is_english(line) and en.is_english(source):
        short, full = en.words(line), en.words(source)
        return (len(short) >= max(1, 0.4 * len(full)) and en.in_order(short, full)
                and (_says_no(line) or not _says_no(source)))
    a, b = fid.normalise(line), fid.normalise(source)
    if len(a) < max(2, 0.4 * len(b)) or (_says_no(source) and not _says_no(line)):
        return False
    rest = iter(b)
    return all(ch in rest for ch in a)


def _unjected(text: str) -> str:
    """The text without a "no" said on its own before the line goes on (``_INTERJECTION``)."""
    return _INTERJECTION.sub(" ", text or "")


def _says_no(text: str) -> bool:
    if en.is_english(text):
        return en.says_no(text)
    return bool(_NEGATION.search(_unjected(text)))


def _cut_off_no(line: str, source: str) -> bool:
    """The line is a piece of the source sentence, and a "no" of the source that negates the piece sits right at its
    edge: the cut took the negation away ("절대 혼자서 그 길로 가지 마" → "혼자서 그 길로 가").

    Korean puts most negations after the predicate they negate, so a "no" right after the piece counts; right before
    it, only one that comes before its predicate (못, 절대) does. A "no" ending the clause before ("가지 말고 여기
    있어" → "여기 있어") or said on its own ("아니, 그건 내가 할게" → "그건 내가 할게") stays with what it negated."""
    if en.is_english(line) and en.is_english(source):
        return _cut_off_no_en(line, source)
    a, b = fid.normalise(line), fid.normalise(_unjected(source))
    if not a or _says_no(line) or a not in b:
        return False
    start = b.find(a)
    end = start + len(a)
    before = any(start - 1 <= m.end() <= start for m in _PRE_NEGATION.finditer(b))
    after = any(end <= m.start() <= end + 1 for m in _NEGATION.finditer(b))
    return before or after


def _cut_off_no_en(line: str, source: str) -> bool:
    """The same in English, where the "no" comes first and within a few words: "Don't leave the house" → "leave the
    house", "I don't think you should go" → "you should go". A comma ends what it negates ("I don't care, go")."""
    if en.says_no(line):
        return False
    mine = en.words(line)
    for clause in re.split(r"[,;:.!?…—–]+", en.INTERJECTION.sub(" ", source)):
        whole = en.words(clause)
        for start in range(1, len(whole) - len(mine) + 1):
            if whole[start:start + len(mine)] == mine and en.says_no(" ".join(whole[max(0, start - 3):start])):
                return True
    return False


def _alike(a: str, b: str) -> float:
    """How close two lines are. English lines are compared word by word: their letters alone always look alike."""
    return en.closeness(a, b) if en.is_english(a) and en.is_english(b) else fid.ratio(a, b)


def _same_line(a: str, b: str) -> bool:
    """Near-identical, and neither says no where the other does not ("I can" / "I can't" differ by one letter)."""
    return fid.ratio(a, b) >= _KEPT_RATIO and (not en.is_english(a) or _says_no(a) == _says_no(b))


def _covered(part: str, whole: str) -> float:
    """Share of ``part`` (normalised) found in ``whole`` in runs of two or more characters; for English lines the share
    of its meaningful words."""
    if en.is_english(part) and en.is_english(whole):
        mine, there = en.content(part), set(en.content(whole)) | set(en.words(whole))
        return sum(1 for w in mine if w in there) / len(mine) if mine else 0.0
    a, b = fid.normalise(part), fid.normalise(whole)
    if not a or not b:
        return 0.0
    blocks = SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks()
    return sum(m.size for m in blocks if m.size >= 2) / len(a)


# --- L0: R1 references and IDs (RC3-13) ----------------------------------------------------------------------------

_SECTIONS = (("entity", "entities", "entity_id"), ("location", "locations", "location_id"), ("event", "events", "event_id"))


def _story_references(story_pack: dict[str, Any], paragraph_ids: set[str]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for kind, key, id_key in _SECTIONS:
        seen: set[str] = set()
        for entry in _records(story_pack.get(key)):
            sid = str(entry.get(id_key))
            name = entry.get("display_name") or _short(entry.get("facts")) or _clip(entry.get("result"), 60)
            if sid in seen:
                out.append(_finding("STORY_DUPLICATE_ID", WARN, STORY, sid, kind=kind, name=name))
            seen.add(sid)
            bad = [p for p in _strs(entry.get("source_refs")) if p not in paragraph_ids]
            if bad:
                out.append(_finding("STORY_UNKNOWN_SOURCE", WARN, STORY, sid, paragraphs=bad, kind=kind, name=name))
    return out


def _story_ids(
    story_pack: dict[str, Any], by_id: dict[str, _Named], named: list[_Named], used: set[str]
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for entity in _records(story_pack.get("entities")):
        eid = str(entity.get("entity_id"))
        known = by_id.get(eid)
        if (known and _type_of(known) == "LOCATION") or (not known and eid.startswith("L_")):
            out.append(_finding("STORY_ID_WRONG_KIND", WARN, STORY, eid, kind="entity",
                                name=entity.get("display_name") or (known.key if known else None),
                                glossaryType=_type_of(known) if known else None))
        elif not known:
            # The same person or thing under a new ID gets a second design sheet.
            same = _drift_target(entity, named)
            if same:
                out.append(_finding("STORY_ID_DRIFT", WARN, STORY, eid, name=entity.get("display_name"),
                                    glossaryName=same.key, glossaryIds=list(same.ids)))
            else:
                out.append(_finding("STORY_ID_NOT_IN_GLOSSARY", INFO, STORY, eid, kind="entity",
                                    name=entity.get("display_name"), usedInScript=eid in used))
    for location in _records(story_pack.get("locations")):
        lid = str(location.get("location_id"))
        known = by_id.get(lid)
        if (known and _type_of(known) in ("CHARACTER", "ITEM")) or (not known and lid[:2] in ("C_", "I_")):
            out.append(_finding("STORY_ID_WRONG_KIND", WARN, STORY, lid, kind="location",
                                name=known.key if known else _short(location.get("facts")) or None,
                                glossaryType=_type_of(known) if known else None))
        elif not known and not lid.startswith(NEW_PLACE_PREFIX):
            out.append(_finding("STORY_ID_NOT_IN_GLOSSARY", INFO, STORY, lid, kind="location",
                                name=_short(location.get("facts")), usedInScript=lid in used))
    return out


# --- L0: R2 references, IDs and the declared-changes ledger ----------------------------------------------------------


def _script_references(
    script: dict[str, Any], story_pack: dict[str, Any], paragraph_ids: set[str], by_id: dict[str, _Named]
) -> list[dict[str, Any]]:
    """Every reference in the script resolves: paragraphs, and the StoryPack's characters, places and events.

    ``names`` carries the glossary name of an unknown ID the glossary has, so the page need not show the ID."""
    entity_ids = {str(e.get("entity_id")) for e in _records(story_pack.get("entities"))}
    location_ids = {str(x.get("location_id")) for x in _records(story_pack.get("locations"))}
    event_ids = {str(e.get("event_id")) for e in _records(story_pack.get("events"))}

    def names(ids: list[str]) -> list[str]:
        return [by_id[i].key for i in ids if i in by_id]

    out: list[dict[str, Any]] = []
    for sc in _scenes(script):
        place = str(sc.get("location_ref"))
        if place not in location_ids:
            out.append(_finding("SCRIPT_UNKNOWN_ID", WARN, SCRIPT, str(sc.get("scene_id")), kind="place", ids=[place],
                                names=names([place])))
    for _, beat in _beats(script):
        bid = str(beat.get("beat_id"))
        bad = [p for p in _strs(beat.get("source_refs")) if p not in paragraph_ids]
        if bad:
            out.append(_finding("SCRIPT_UNKNOWN_SOURCE", WARN, SCRIPT, bid, beats=[bid], paragraphs=bad))
        actors = [a for a in _strs(beat.get("actor_refs")) if a not in entity_ids]
        if actors:
            out.append(_finding("SCRIPT_UNKNOWN_ID", WARN, SCRIPT, bid, beats=[bid], kind="actor", ids=actors,
                                names=names(actors)))
        events = [e for e in _strs(beat.get("event_refs")) if e not in event_ids]
        if events:
            out.append(_finding("SCRIPT_UNKNOWN_ID", WARN, SCRIPT, bid, beats=[bid], kind="event", ids=events,
                                names=[]))
    for ch in _changes(script):
        bad = [r for r in ch.declared if r not in paragraph_ids and r not in event_ids]
        if bad:
            out.append(_finding("CHANGE_UNKNOWN_SOURCE", WARN, SCRIPT, f"change:{ch.index}", paragraphs=bad,
                                operation=ch.op, reason=_clip(ch.reason)))
    return out


def _ledger(
    script: dict[str, Any], paragraph_ids: set[str], events: dict[str, list[str]], purpose: str
) -> list[dict[str, Any]]:
    """R2's declared changes against what the beats do.

    - Declared shown (visualised, merged, compressed, kept, reordered) but cited by no beat: not shown (warn).
    - Deferred and cited by no beat: a note. R2 defers to a later episode as often as to later in this one.
    - Declared left out but cited by a beat: a warning when every paragraph it names is still used, or in a trailer
      (where "left out" is what keeps the ending hidden). When only some are used it is a note: R2 often leaves out
      part of a stretch and keeps a line of it, or leaves a paragraph out and replaces it with its own beat.
    """
    cited_by: dict[str, list[str]] = {}
    for _, beat in _beats(script):
        for p in _strs(beat.get("source_refs")):
            cited_by.setdefault(p, []).append(str(beat.get("beat_id")))
    out: list[dict[str, Any]] = []
    for ch in _changes(script, events):
        refs = [r for r in ch.refs if r in paragraph_ids]
        if not refs:
            continue
        users = list(dict.fromkeys(b for p in refs for b in cited_by.get(p, [])))
        used = [p for p in refs if p in cited_by]
        if ch.op == "omit" and users:
            whole = len(used) == len(refs)
            out.append(_finding("CHANGE_CONTRADICTED", WARN if whole or purpose == TRAILER else INFO, SCRIPT,
                                f"change:{ch.index}", beats=users, paragraphs=used, operation=ch.op,
                                reason=_clip(ch.reason), declaredCount=len(refs), usedCount=len(used),
                                **({} if whole else {"variant": "partial"})))
        elif ch.op == "defer" and not users:
            out.append(_finding("CHANGE_NOT_APPLIED", INFO, SCRIPT, f"change:{ch.index}", paragraphs=refs,
                                operation=ch.op, reason=_clip(ch.reason), variant="defer"))
        elif ch.op in _SHOWN_OPS and not users:
            out.append(_finding("CHANGE_NOT_APPLIED", WARN, SCRIPT, f"change:{ch.index}", paragraphs=refs,
                                operation=ch.op, reason=_clip(ch.reason)))
    return out


# --- L1: R1 characters: named in the text, only in dialogue, or not at all (RC3-13) -----------------------------------


def _characters(
    story_pack: dict[str, Any],
    script: dict[str, Any] | None,
    order: list[str],
    index: dict[str, list[_Mention]],
    by_id: dict[str, _Named],
    named: list[_Named],
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for entity in _records(story_pack.get("entities")):
        eid = str(entity.get("entity_id"))
        known = by_id.get(eid)
        if (known and _type_of(known) != "CHARACTER") or (not known and not eid.startswith("C_")):
            continue
        target = known or _drift_target(entity, named)
        key = target.key if target else eid

        def hits(paragraph: str, key: str = key, eid: str = eid) -> list[_Mention]:
            # Any ID or name of the same person counts: which life stage R1 picked is not checked here.
            return [m for m in index.get(paragraph, []) if m.key == key or m.vid == eid]

        narration = [p for p in order if any(not m.quoted for m in hits(p))]
        dialogue = [p for p in order if p not in narration and hits(p)]
        cited = [p for p in _strs(entity.get("source_refs")) if p in index]
        cited_named = [p for p in cited if hits(p)]
        beats = [str(b.get("beat_id")) for _, b in _beats(script) if eid in _strs(b.get("actor_refs"))]
        severity = WARN if beats else INFO
        detail = {
            "name": entity.get("display_name") or key,
            "glossaryName": target.key if target else None,
            "namedInNarration": narration[:5],
            "namedInDialogue": dialogue[:5],
        }
        if narration:
            continue  # named in the narration of this part: R1 linking a description to them is ordinary reading
        if not dialogue:
            out.append(_finding("CHARACTER_NOT_NAMED", severity, STORY, eid, beats=beats, paragraphs=cited, **detail))
        elif target and cited and not cited_named:
            # Named only in dialogue, and not in any paragraph R1 cites: who they are there is R1's inference.
            out.append(_finding("CHARACTER_IDENTITY_INFERRED", severity, STORY, eid, beats=beats, paragraphs=cited,
                                **detail))
        else:
            out.append(_finding("CHARACTER_NAMED_ONLY_IN_DIALOGUE", severity, STORY, eid, beats=beats,
                                paragraphs=dialogue, **detail))
    return out


def _revealed(
    script: dict[str, Any], inferred: set[str], by_id: dict[str, _Named], named: list[_Named]
) -> list[dict[str, Any]]:
    """A character whose identity the text only implies, named in a beat that shows them: the reveal comes early."""
    out: list[dict[str, Any]] = []
    for eid in sorted(inferred):
        target = by_id.get(eid)
        if not target:
            continue
        beats = [
            str(b.get("beat_id"))
            for _, b in _beats(script)
            if eid in _strs(b.get("actor_refs"))
            and any(m.key == target.key for m in _mentions(str(b.get("text") or ""), named, by_id))
        ]
        if beats:
            out.append(_finding("REVEAL_IN_TEXT", WARN, SCRIPT, eid, beats=beats, glossaryName=target.key))
    return out


# --- L1: R2 places (RC3-06) ----------------------------------------------------------------------------------------


def _is_dialogue(text: str) -> bool:
    """Every line is speech: inside quotation marks, or a dash-led line (only punctuation and spaces outside)."""
    lines = [line for line in (text or "").split("\n") if line.strip()]
    if not lines:
        return False
    for line in lines:
        covered = st._quoted_ranges(line)
        outside = "".join(ch for i, ch in enumerate(line) if not any(a <= i < b for a, b in covered))
        if any(not (ch.isspace() or ch in st._PUNCTUATION) for ch in outside):
            return False
    return True


def _places(
    script: dict[str, Any],
    story_pack: dict[str, Any],
    paragraphs: list[dict[str, str]],
    index: dict[str, list[_Mention]],
    by_id: dict[str, _Named],
    named: list[_Named],
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """RC3-06. Each beat is ``named`` when one of its paragraphs names the scene's place outside quotes or is one R1
    cites for that place; ``elsewhere`` when it names only another glossary place; ``speech`` when its paragraphs are
    all dialogue; else ``silent``.

    A scene with no ``named`` beat is looked at once more, together with the 3 paragraphs before its first beat and
    the 1 after its last: a scene that opens one line after the place is named is supported. The opening-beat check
    stays strict, so a title line naming the place does not cover the next paragraph.

    Returns the findings and each beat's status.
    """
    locations = {str(x.get("location_id")): x for x in _records(story_pack.get("locations"))}
    place_keys = {n.key for n in named if _type_of(n) == "LOCATION"}
    order = [p["id"] for p in paragraphs]
    position = {pid: i for i, pid in enumerate(order)}
    speech = {p["id"] for p in paragraphs if _is_dialogue(p.get("text") or "")}
    out: list[dict[str, Any]] = []
    status_of: dict[str, str] = {}
    previous: str | None = None
    for scene in _scenes(script):
        place = str(scene.get("location_ref"))
        sid = str(scene.get("scene_id"))
        if place not in locations:
            previous = place
            continue  # an unknown place is reported as SCRIPT_UNKNOWN_ID
        key = by_id[place].key if place in by_id and _type_of(by_id[place]) == "LOCATION" else None
        r1_refs = set(locations[place].get("source_refs") or [])

        def supports(refs: list[str], key: str | None = key, r1_refs: set[str] = r1_refs) -> bool:
            in_text = key is not None and any(m.key == key and not m.quoted for p in refs for m in index[p])
            return in_text or any(p in r1_refs for p in refs)

        statuses: list[tuple[str, str, list[str]]] = []  # (beat, status, other places)
        beat_refs: dict[str, list[str]] = {}
        for beat in _scene_beats(scene):
            refs = [p for p in _strs(beat.get("source_refs")) if p in index]
            beat_refs[str(beat.get("beat_id"))] = refs
            others = sorted({m.key for p in refs for m in index[p] if not m.quoted and m.key in place_keys} - {key})
            if supports(refs):
                status = "named"
            elif others:
                status = "elsewhere"
            elif refs and all(p in speech for p in refs):
                status = "speech"
            else:
                status = "silent"
            statuses.append((str(beat.get("beat_id")), status, others))
            status_of[str(beat.get("beat_id"))] = status
        place_name = _place_name(place, locations, by_id)

        def paragraphs_of(beats: list[str], beat_refs: dict[str, list[str]] = beat_refs) -> list[str]:
            return list(dict.fromkeys(p for b in beats for p in beat_refs.get(b, [])))

        if not any(s == "named" for _, s, _ in statuses):
            cited = [position[p] for refs in beat_refs.values() for p in refs]
            window = order[max(0, min(cited) - 3): max(cited) + 2] if cited else []
            if place != previous and not supports(window):
                beats = [b for b, _, _ in statuses]
                out.append(_finding("SCENE_PLACE_UNSUPPORTED", WARN, SCRIPT, sid, beats=beats,
                                    paragraphs=paragraphs_of(beats), place=place_name, placeId=place))
        else:
            first = next(i for i, (_, s, _) in enumerate(statuses) if s == "named")
            opening = [b for b, s, _ in statuses[:first] if s == "silent"]
            if opening:
                out.append(_finding("SCENE_OPENS_UNPLACED", WARN, SCRIPT, sid, beats=opening,
                                    paragraphs=paragraphs_of(opening), place=place_name, placeId=place))
        elsewhere = [(b, others) for b, s, others in statuses if s == "elsewhere"]
        if elsewhere:
            beats = [b for b, _ in elsewhere]
            out.append(_finding("SCENE_PLACE_MISMATCH", WARN, SCRIPT, sid, beats=beats, paragraphs=paragraphs_of(beats),
                                place=place_name, placeId=place,
                                otherPlaces=sorted({o for _, others in elsewhere for o in others})))
        previous = place
    return out, status_of


# --- L1: R2 coverage: events and the ending (RC3-13) ----------------------------------------------------------------


def _coverage(
    script: dict[str, Any],
    story_pack: dict[str, Any],
    paragraphs: list[dict[str, str]],
    purpose: str,
    events_at: dict[str, list[str]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Which story events and how much of the ending the script shows.

    An event is shown when a beat cites one of its paragraphs, or when a beat that names the event in ``event_refs``
    cites a paragraph next to them. Naming the event alone does not show it: a beat that names it while citing other
    text is listed in ``linkedBeats``. In a trailer, leaving events out is the point, so a dropped event is a note.
    An event not shown is left out on purpose (``EVENT_LEFT_OUT``) only when an ``omit`` or ``defer`` change covers it;
    any other change on its paragraphs leaves it ``EVENT_DROPPED``.
    """
    out: list[dict[str, Any]] = []
    order = [p["id"] for p in paragraphs]
    position = {pid: i for i, pid in enumerate(order)}
    beats = [b for _, b in _beats(script)]
    cited = {p for b in beats for p in _strs(b.get("source_refs")) if p in position}
    changes = _changes(script, events_at)
    declared = {p for ch in changes for p in ch.refs if p in position}
    content = [p["id"] for p in paragraphs if (p.get("text") or "").strip() and not _MARKER.match(p["text"].strip())]
    events = _records(story_pack.get("events"))

    def changes_for(refs: set[str]) -> list[dict[str, str]]:
        # Only a change that says the material is not in this script (omit, defer) declares it left out. A merge,
        # compression, keep, visualisation or reorder touching the same paragraphs says how they are shown, not that
        # they were left out, so it must not turn a dropped event into a declared one (rules 2.3).
        # A change that names the event by ID already stands for its paragraphs (``_changes``).
        return [{"operation": ch.op, "reason": ch.reason} for ch in changes
                if ch.op in _NOT_HERE_OPS and refs & set(ch.refs)]

    last_cited = max((position[p] for p in cited), default=-1)
    tail = [p for p in content if position[p] > last_cited] if cited else []
    tail_set = set(tail)
    tail_events = [e for e in events if tail_set & set(events_at.get(str(e.get("event_id")), []))]
    if purpose == TRAILER:
        if cited and not tail and content:
            out.append(_finding("TRAILER_SHOWS_ENDING", INFO, SCRIPT, content[-1], paragraphs=[content[-1]]))
    elif tail:
        story_relevant = bool(tail_events) or bool(tail_set & declared)
        last_event = tail_events[-1] if tail_events else None
        out.append(_finding(
            "ENDING_LEFT_OUT", WARN if story_relevant else INFO, SCRIPT,
            str(last_event.get("event_id")) if last_event else tail[0],
            paragraphs=tail,
            events=[str(e.get("event_id")) for e in tail_events],
            eventResult=_clip(last_event.get("result")) if last_event else None,
            declared=changes_for(tail_set),
        ))

    for event in events:
        eid = str(event.get("event_id"))
        refs = set(events_at.get(eid, []))
        if not refs or refs <= tail_set:
            continue  # unknown refs are reported as STORY_UNKNOWN_SOURCE; the ending has its own finding
        if refs & cited:
            continue
        lo, hi = min(position[p] for p in refs), max(position[p] for p in refs)
        linked = [b for b in beats if eid in _strs(b.get("event_refs"))]
        if any(lo - 1 <= position[p] <= hi + 1 for b in linked for p in _strs(b.get("source_refs")) if p in position):
            continue  # a beat that names the event shows the paragraph next to it
        found = changes_for(refs)
        severity = INFO if found or purpose == TRAILER else WARN
        out.append(_finding(
            "EVENT_LEFT_OUT" if found else "EVENT_DROPPED", severity, SCRIPT, eid,
            paragraphs=sorted(refs, key=position.get), eventResult=_clip(event.get("result")), declared=found,
            linkedBeats=[str(b.get("beat_id")) for b in linked],
        ))
    summary = {
        "contentParagraphs": len(content),
        "citedByBeats": len([p for p in content if p in cited]),
        "declaredOnly": len([p for p in content if p not in cited and p in declared]),
        "neither": len([p for p in content if p not in cited and p not in declared]),
    }
    return out, summary


# --- L1: beat order ------------------------------------------------------------------------------------------------


def _order(script: dict[str, Any], paragraphs: list[dict[str, str]], events: dict[str, list[str]]) -> list[dict[str, Any]]:
    """A beat that tells an earlier part of the text after a later one, with no change declared to explain it.

    Each beat's earliest cited paragraph is compared with the latest paragraph of the beat before it, so one beat out
    of place is reported once and does not make every later beat look moved. A step back of one paragraph is
    tolerated (a line and the narration around it are often cited in either order).

    A beat citing a paragraph a declared reorder, deferral, merge, compression or visualisation names is excused. It
    still sets where the story is, except when a declared reorder or deferral jumps ahead: after a cold open (the
    ending shown first) the story starts again from the top without the next beat looking moved back.
    """
    order = [p["id"] for p in paragraphs]
    position = {pid: i for i, pid in enumerate(order)}
    changes = _changes(script, events)
    excused = {r for ch in changes if ch.op in _MOVING_OPS for r in ch.refs}
    moved = {r for ch in changes if ch.op in ("reorder", "defer") for r in ch.refs}
    out: list[dict[str, Any]] = []
    last, last_beat = -1, None
    for _, beat in _beats(script):
        bid = str(beat.get("beat_id"))
        refs = [p for p in _strs(beat.get("source_refs")) if p in position]
        if not refs:
            continue
        first = min(position[p] for p in refs)
        if set(refs) & excused:
            if set(refs) & moved and first > last + 1:
                continue  # moved ahead on purpose: the story has not got there yet
        elif last_beat is not None and first < last - 1:
            out.append(_finding("ORDER_CHANGED", WARN, SCRIPT, bid, beats=[last_beat, bid], paragraphs=refs,
                                after=last_beat, afterParagraph=order[last]))
        last, last_beat = max(position[p] for p in refs), bid
    return out


# --- L1: dialogue against the quoted lines -------------------------------------------------------------------------


_DOUBLE_QUOTED = re.compile(r"[“\"「『]([^“”\"「」『』\n]{1,400})[”\"」』]")
_SINGLE_QUOTED = re.compile(
    r"(?:(?<![A-Za-z])|(?=[‘'’][가-힣]))[‘'’]((?:[^‘’'\n]|(?<=[A-Za-z])['’](?=[A-Za-z])){2,400})[’'‘](?![A-Za-z])")  # novels close a thought with ‘ as often as with ’
_OPEN_TO_END = re.compile(r"[“\"「『]([^“”\"「」『』\n]{2,})$")  # a quote that runs on into the next paragraph
_CLOSE_ONLY = re.compile(r"^([^“”\"「」『』\n]{2,})[”」』]")  # the end of a quote opened in an earlier paragraph
_DASH_LINE = re.compile(r"^\s*[-―—–]\s*(.+)$")
_MIN_COMPARABLE = 4  # dialogue sentences shorter than this ("어?", "그래서...") are not compared


def _speech(text: str) -> list[str]:
    """The spoken parts of a paragraph: double-quoted lines (single quotes inside them stay part of the line), then
    single-quoted thoughts and dash-led lines (phone calls, messages) in what is left."""
    out = []
    for line in (text or "").split("\n"):
        dash = _DASH_LINE.match(line)
        if dash:
            out.append(dash.group(1).strip())
            continue
        out += [m.group(1).strip() for m in _DOUBLE_QUOTED.finditer(line)]
        rest = _DOUBLE_QUOTED.sub(" ", line)
        for pattern in (_OPEN_TO_END, _CLOSE_ONLY):
            hanging = pattern.search(rest)
            if hanging:
                out.append(hanging.group(1).strip())
                rest = rest[: hanging.start()] + rest[hanging.end():]
        out += [m.group(1).strip() for m in _SINGLE_QUOTED.finditer(rest)]
    return [part for part in out if len(fid.normalise(part)) >= 2]


def _narration(text: str) -> str:
    """A paragraph without its spoken parts."""
    kept = []
    for line in (text or "").split("\n"):
        if _DASH_LINE.match(line):
            continue
        rest = _DOUBLE_QUOTED.sub(" ", line)
        for pattern in (_OPEN_TO_END, _CLOSE_ONLY):
            rest = pattern.sub(" ", rest)
        kept.append(_SINGLE_QUOTED.sub(" ", rest))
    return " ".join(kept)


def _readable(paragraphs: list[dict[str, str]], by_id: dict[str, _Named], story_pack: dict[str, Any]) -> list[dict[str, str]]:
    """The paragraphs with each ID token turned back into a name, for comparing words with the script.

    A token the glossary lacks is read as the R1 entity of that ID, or as the glossary entity whose ID shares its
    stem (``C_HANGYEOUL_BEFORE_ACCIDENT`` → 한겨울); one with no match stays as it is.
    """
    shown = {str(e.get("entity_id")): str(e.get("display_name") or "") for e in _records(story_pack.get("entities"))}
    stems = {"_".join(i.split("_")[:2]): item.key for i, item in by_id.items()}

    def name(match: re.Match[str]) -> str:
        token = match.group(0)
        if token in by_id:
            return by_id[token].key
        return shown.get(token) or stems.get("_".join(token.split("_")[:2])) or token

    return [{"id": p["id"], "text": st._ID_TOKEN.sub(name, p.get("text") or "")} for p in paragraphs]


def _source_lines(paragraphs: list[dict[str, str]]) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """Per paragraph: its spoken lines, and the sentences of those lines."""
    spans: dict[str, list[str]] = {}
    sentences: dict[str, list[str]] = {}
    for paragraph in paragraphs:
        for part in _speech(paragraph.get("text") or ""):
            spans.setdefault(paragraph["id"], []).append(part)
            sentences.setdefault(paragraph["id"], []).extend(_sentences(part) or [part])
    return spans, sentences


def _dialogue(
    script: dict[str, Any], paragraphs: list[dict[str, str]], events: dict[str, list[str]]
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Each sentence of a dialogue beat against the quoted lines of its paragraphs (and the one before and after).

    - kept: inside a quoted line, or near-identical to one, or the same words with some taken out;
    - narration: the words are the narration of those paragraphs, now spoken (a note: voicing narration is a choice);
    - from another paragraph: kept, but only against a line the beat does not cite;
    - flipped: close to a source sentence, one says no and the other does not, and no nearby line says it the same way;
    - new: under half of it is found in the cited lines;
    - changed: the rest.

    ``paragraphs`` are read with names in place of ID tokens. Sentences under four characters are not compared.
    Changes under a declared merge or compression are notes; elsewhere they are warnings.
    Returns the findings and each dialogue beat's class: ``kept | narration | changed | new | other | unquoted``.
    """
    order = [p["id"] for p in paragraphs]
    position = {pid: i for i, pid in enumerate(order)}
    text_of = {p["id"]: p.get("text") or "" for p in paragraphs}
    spans, sentences = _source_lines(paragraphs)
    loose = {r for ch in _changes(script, events) if ch.op in _LOOSE_OPS for r in ch.refs}
    out: list[dict[str, Any]] = []
    classes: dict[str, str] = {}
    for _, beat in _beats(script):
        if beat.get("kind") != "dialogue":
            continue
        bid = str(beat.get("beat_id"))
        refs = [p for p in _strs(beat.get("source_refs")) if p in position]
        if not refs:
            continue
        near = {order[j] for p in refs for j in range(position[p] - 1, position[p] + 2) if 0 <= j < len(order)}
        near_spans = [s for p in order if p in near for s in spans.get(p, [])]
        near_sentences = [s for p in order if p in near for s in sentences.get(p, [])]
        far = [(p, s) for p in order if p not in near for s in spans.get(p, [])]
        narration = " ".join(_narration(text_of[p]) for p in order if p in near)
        found: dict[str, list[Any]] = {"other": [], "flipped": [], "new": [], "changed": [], "narration": []}
        beat_sentences = _sentences(str(beat.get("text") or ""))
        for sentence in beat_sentences:
            mine = fid.normalise(sentence)
            if len(mine) < _MIN_COMPARABLE:
                continue
            says_no = _says_no(sentence)
            cut_no = next((s for s in near_sentences if _cut_off_no(sentence, s)), None)
            if cut_no is not None:  # "혼자서 그 길로 가" cut out of "절대 혼자서 그 길로 가지 마"
                found["flipped"].append({"line": sentence, "source": cut_no})
                continue
            if (
                any(mine in fid.normalise(s) for s in near_spans)
                or any(_same_line(sentence, s) for s in near_sentences)
                or any(_trimmed(sentence, s) for s in near_sentences)
            ):
                continue
            best = max(near_sentences, key=lambda s: _alike(sentence, s), default=None)
            close = best is not None and _alike(sentence, best) >= _FLIP_RATIO
            same_way = any(_alike(sentence, s) >= _FLIP_RATIO and _says_no(s) == says_no for s in near_sentences)
            # A "no" the beat says in another sentence ("상황에선... 사람도 없거든.") is not lost.
            elsewhere_no = not says_no and any(_says_no(x) for x in beat_sentences if x != sentence)
            if close and says_no != _says_no(best) and not same_way and not elsewhere_no:
                found["flipped"].append({"line": sentence, "source": best})
                continue
            if _covered(sentence, narration) >= _VOICED_NARRATION:
                found["narration"].append({"line": sentence})
                continue
            elsewhere = [p for p, s in far if (len(mine) >= 6 and mine in fid.normalise(s))
                         or _same_line(sentence, s)]
            if elsewhere:
                found["other"].append({"line": sentence, "paragraph": elsewhere[0]})
                continue
            if _covered(sentence, " ".join(near_spans)) < _NEW_BELOW:
                found["new"].append({"line": sentence})
            else:
                found["changed"].append({"line": sentence, "source": best})
        declared = bool(set(refs) & loose)
        if found["other"]:
            out.append(_finding("DIALOGUE_FROM_OTHER_PARAGRAPH", WARN, SCRIPT, bid, beats=[bid],
                                paragraphs=list(dict.fromkeys(x["paragraph"] for x in found["other"])), cited=refs,
                                lines=found["other"]))
        if found["flipped"]:
            out.append(_finding("DIALOGUE_MEANING_FLIPPED", WARN, SCRIPT, bid, beats=[bid], paragraphs=refs,
                                lines=found["flipped"]))
        if found["new"]:
            out.append(_finding("DIALOGUE_NOT_IN_SOURCE", WARN, SCRIPT, bid, beats=[bid], paragraphs=refs,
                                lines=found["new"], declared=declared))
        if found["changed"]:
            out.append(_finding("DIALOGUE_CHANGED", INFO if declared else WARN, SCRIPT, bid, beats=[bid],
                                paragraphs=refs, lines=found["changed"], declared=declared))
        if found["narration"]:
            out.append(_finding("DIALOGUE_FROM_NARRATION", INFO, SCRIPT, bid, beats=[bid], paragraphs=refs,
                                lines=found["narration"]))
        if not near_spans:
            classes[bid] = ("other" if found["other"] else "new" if found["new"] or found["flipped"]
                            else "narration" if found["narration"] else "unquoted")
        elif found["new"] or found["flipped"]:
            classes[bid] = "new"
        elif found["changed"]:
            classes[bid] = "changed"
        elif found["other"]:
            classes[bid] = "other"
        elif found["narration"]:
            classes[bid] = "narration"
        else:
            classes[bid] = "kept"
    return out, classes


def _dropped_lines(
    script: dict[str, Any],
    story_pack: dict[str, Any],
    paragraphs: list[dict[str, str]],
    by_id: dict[str, _Named],
    named: list[_Named],
    events: dict[str, list[str]],
) -> list[dict[str, Any]]:
    """A key source line that no dialogue beat carries and no change declares left out or deferred.

    Key lines are lines R1 quotes word for word in an event, and lines in which someone states a person's name. A
    line under ``_MIN_COMPARABLE`` characters ("응.", "어?") is never a key line.
    """
    characters = [n for n in named if _type_of(n) == "CHARACTER"]
    quoted_by_r1 = [
        fid.normalise(q)
        for e in _records(story_pack.get("events"))
        for field in ("result", "cause", "knowledge_state")
        for q in re.findall(r"[\"“]([^\"”]{4,})[\"”]", str(e.get(field) or ""))
        if len(fid.normalise(q)) >= 6
    ]
    omitted = {r for ch in _changes(script, events) if ch.op in _NOT_HERE_OPS for r in ch.refs}
    spoken = [s for _, b in _beats(script) if b.get("kind") == "dialogue" for s in _sentences(str(b.get("text") or ""))]
    out: list[dict[str, Any]] = []
    for paragraph in paragraphs:
        pid = paragraph["id"]
        if pid in omitted:
            continue
        for span in fid.quoted_spans([paragraph]):
            for line in _sentences(span["text"]) or [span["text"]]:
                mine = fid.normalise(line)
                if len(mine) < _MIN_COMPARABLE:
                    continue
                if any(mine in q or q in mine or fid.ratio(line, q) >= 0.85 for q in quoted_by_r1):
                    why = "story"
                elif _NAME_SAID.search(line) and any(m.key in {c.key for c in characters} for m in _mentions(line, named, by_id)):
                    why = "name"
                else:
                    continue
                carried = any(
                    fid.normalise(s) in mine or mine in fid.normalise(s) or _alike(s, line) >= 0.6 for s in spoken
                )
                if not carried:
                    out.append(_finding("LINE_DROPPED", WARN, SCRIPT, pid, paragraphs=[pid], line=_clip(line),
                                        why=why))
    return out


_NAME_SAID = re.compile(r"이름|\bnam(?:e|es|ed)\b|\bcalled\b", re.I)


# --- L1: kinship and gender ----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Text:
    stage: str
    subject: str
    field: str
    beats: list[str]
    text: str
    about: str  # what the text is about, for the page: an entity's or place's name, or an event's result


def _texts(story_pack: dict[str, Any], script: dict[str, Any] | None, by_id: dict[str, _Named]) -> list[_Text]:
    """R1 facts and event fields, and R2 beat texts."""
    out: list[_Text] = []
    for entity in _records(story_pack.get("entities")):
        eid = str(entity.get("entity_id"))
        about = str(entity.get("display_name") or (by_id[eid].key if eid in by_id else ""))
        out.append(_Text(STORY, eid, "facts", [], str(entity.get("facts") or ""), about))
    for location in _records(story_pack.get("locations")):
        lid = str(location.get("location_id"))
        about = by_id[lid].key if lid in by_id else _short(location.get("facts"))
        out.append(_Text(STORY, lid, "facts", [], str(location.get("facts") or ""), about))
    for event in _records(story_pack.get("events")):
        for field in ("result", "cause", "knowledge_state"):
            out.append(_Text(STORY, str(event.get("event_id")), field, [], str(event.get(field) or ""),
                             _clip(event.get("result"), 80)))
    for _, beat in _beats(script):
        bid = str(beat.get("beat_id"))
        out.append(_Text(SCRIPT, bid, "text", [bid], str(beat.get("text") or ""), ""))
    return out


def _kin_in(source: str) -> set[str]:
    """The relations the source has a kinship word for, each as a word of its own, and their reverses."""
    present = {
        rel for rel, words in _KIN.items()
        if any(re.search(_KIN_BEFORE + re.escape(w) + _KIN_AFTER, source) for w in words)
    } | {_KIN_EN_WORD[m.group(1).lower()] for m in re.finditer(rf"(?i)(?<![A-Za-z])(?:step)?({_KIN_EN_WORDS})s?(?![A-Za-z]|-in-law)",
                                                             source)}
    if present & set(_SIBLINGS):
        present |= {"sibling"} if "sibling" not in present else set(_SIBLINGS)
    return present | {back for rel in present for back in _KIN_REVERSE.get(rel, ())}


def _relations(texts: list[_Text], paragraphs: list[dict[str, str]], named: list[_Named]) -> list[dict[str, Any]]:
    """"<name>의 <kinship word>" where the source has no word for that relation or its reverse."""
    names = sorted({n for item in named if _type_of(item) == "CHARACTER" for n in _full_names(item)}, key=len,
                   reverse=True)
    if not names:
        return []
    supported = _kin_in(tf.normalize(" ".join(p.get("text") or "" for p in paragraphs)))
    kin = "|".join(sorted(_KIN_WORD, key=len, reverse=True))
    pattern = re.compile(rf"({'|'.join(map(re.escape, names))})의\s*({kin}){_PARTICLE_AFTER}")
    # "Junho's older sister", "the mother of Junho".
    who = "|".join(map(re.escape, names))
    english = re.compile(rf"(?<![A-Za-z가-힣])(?:({who})['’]s\s+(?:step)?((?i:{_KIN_EN_WORDS}))"
                         rf"|((?i:{_KIN_EN_WORDS}))\s+of\s+({who}))(?![A-Za-z가-힣]|-in-law)")
    out: list[dict[str, Any]] = []
    for t in texts:
        text = tf.normalize(t.text)
        claims = [(m.group(1), m.group(2), _KIN_WORD[m.group(2)]) for m in pattern.finditer(text)]
        claims += [(m.group(1) or m.group(4), m.group(2) or m.group(3), _KIN_EN_WORD[(m.group(2) or m.group(3)).lower()])
                   for m in english.finditer(text)]
        for name, word, relation in claims:
            if relation not in supported:
                out.append(_finding("RELATION_UNSUPPORTED", WARN, t.stage, t.subject, beats=t.beats, field=t.field,
                                    about=t.about, name=name, relation=word, relationKey=relation))
    return out


def _gender_of(item: _Named | None, genders: dict[str, str | None]) -> str | None:
    if item is None:
        return None
    found = {genders.get(i) for i in item.ids} - {None}
    return found.pop() if len(found) == 1 else None


def _head_word(facts: Any) -> str:
    """The last word of the first sentence of an entity's facts, without a copula ("역의 야간 근무자." → 근무자)."""
    first = _sentences(str(facts or ""))[:1]
    if first and en.is_english(first[0]):  # "A young woman who runs the shop." → woman; "The man's driver" → driver
        words = en.words(_HEAD_END.split(first[0] + " ", maxsplit=1)[0])
        return words[-1] if words else ""
    words = first[0].rstrip(".。!? ").split() if first else []
    return _COPULA.sub("", words[-1]) if words else ""


def _english_pronouns(
    t: _Text, characters: dict[str, _Named], by_id: dict[str, _Named], named: list[_Named], genders: dict[str, str | None],
) -> list[dict[str, Any]]:
    """English says "she" and "he" in almost every sentence, often of somebody two sentences back. So a sentence that
    opens with one is flagged only when nobody the text has named so far (nor, in their own facts, the person it
    describes) can be meant, and no unnamed person ("a man", "the stranger") was spoken of."""
    own = by_id.get(t.subject) if t.field == "facts" else None
    meant = {own.key} if own is not None and own.key in characters else set()
    for sentence in _sentences(t.text):
        pronoun = _PRONOUN_EN.match(sentence)
        here = {m.key for m in _mentions(sentence, named, by_id) if m.key in characters}
        if pronoun and meant:
            said = "female" if pronoun.group(1) == "She" else "male"
            known = {_gender_of(characters[k], genders) for k in meant}
            if None not in known and said not in known:
                return [_finding("GENDER_CONFLICT", WARN, t.stage, t.subject, beats=t.beats, field=t.field, about=t.about,
                                 word=pronoun.group(1), name=", ".join(sorted(meant)),
                                 glossaryGender=known.pop() if len(known) == 1 else None)]
        meant |= here
        rest = sentence
        for item in characters.values():
            if item.phrase is not None:
                rest = item.phrase.sub(" ", rest)
        if _SOMEBODY_EN.search(rest):
            return []
    return []


def _gender(
    story_pack: dict[str, Any],
    script: dict[str, Any] | None,
    texts: list[_Text],
    by_id: dict[str, _Named],
    named: list[_Named],
    genders: dict[str, str | None],
) -> list[dict[str, Any]]:
    """Gender words that contradict a person's known gender, and people on screen whose gender the glossary lacks.

    - An R1 entity's facts open with what the entity is ("역의 야간 근무자."); a gender word heading that sentence must
      agree with the glossary.
    - A sentence that opens with 그는/그녀는 and names no one refers to someone the sentence before named, its subject
      or its object ("나린은 은호를 밀어낸다. 그는 놀란다." means 은호). That sentence must name someone as its subject
      ("수아에게 편지가 왔다. 그는…" may mean the sender). It is flagged only when no one named there (and, in an
      entity's own facts, not the entity either) can be meant by that pronoun.
    """
    out: list[dict[str, Any]] = []
    characters = {n.key: n for n in named if _type_of(n) == "CHARACTER"}
    for entity in _records(story_pack.get("entities")):
        eid = str(entity.get("entity_id"))
        known = _gender_of(by_id.get(eid), genders) if eid in by_id else None
        head = _head_word(entity.get("facts"))
        if not known or not head:
            continue
        said = ("female" if head in _FEMALE_WORDS | _FEMALE_EN else "male" if head in _MALE_WORDS | _MALE_EN else None)
        if said and said != known:
            name = entity.get("display_name") or by_id[eid].key
            out.append(_finding("GENDER_CONFLICT", WARN, STORY, eid, field="facts", word=head, name=name, about=name,
                                glossaryGender=known))
    subject_forms = {
        key: re.compile(rf"(?<![가-힣])({'|'.join(map(re.escape, sorted(_full_names(item), key=len, reverse=True)))})"
                        r"(은|는|이|가)(?=\s|$)")
        for key, item in characters.items()
        if _full_names(item)
    }
    for t in texts:
        if en.is_english(t.text):
            out += _english_pronouns(t, characters, by_id, named, genders)
            continue
        own = by_id.get(t.subject) if t.field == "facts" else None
        always = {own.key} if own is not None and own.key in characters else set()
        previous: set[str] = set()  # everyone the last sentence that named someone named
        had_subject = False  # whether that sentence named someone as its subject
        for sentence in _sentences(t.text):
            named_here = {m.key for m in _mentions(sentence, named, by_id) if m.key in characters}
            pronoun = _PRONOUN_START.match(sentence)
            meant = previous | always
            if pronoun and not named_here and (had_subject or always):
                said = "female" if pronoun.group(1) == "그녀" else "male"
                known = {_gender_of(characters[k], genders) for k in meant}
                if None not in known and said not in known:
                    out.append(_finding("GENDER_CONFLICT", WARN, t.stage, t.subject, beats=t.beats, field=t.field,
                                        about=t.about, word=pronoun.group(0).strip(), name=", ".join(sorted(meant)),
                                        glossaryGender=known.pop() if len(known) == 1 else None))
            if named_here:
                previous = named_here
                had_subject = any(form.search(sentence) for form in subject_forms.values())
    shown_as = {str(e.get("entity_id")): str(e.get("display_name") or "") for e in _records(story_pack.get("entities"))}
    used: dict[str, list[str]] = {}
    for _, beat in _beats(script):
        for actor in _strs(beat.get("actor_refs")):
            used.setdefault(actor, []).append(str(beat.get("beat_id")))
    for vid, beats in used.items():
        item = by_id.get(vid)
        if item is not None and _type_of(item) == "CHARACTER" and vid in genders and genders[vid] is None:
            out.append(_finding("GENDER_UNKNOWN", INFO, STORY, vid, beats=beats[:6], name=shown_as.get(vid) or item.key))
    return out


# --- candidates: weaker signals for a later semantic check -----------------------------------------------------------

_KEEP = re.compile(r"[가-힣A-Za-z0-9]")


def _bigrams(text: str) -> set[str]:
    if en.is_english(text):  # pairs of letters say nothing in English: its meaningful words do
        return set(en.content(text))
    chars = "".join(ch for ch in text if _KEEP.match(ch))
    return {chars[i:i + 2] for i in range(len(chars) - 1)}


def _candidates(
    script: dict[str, Any],
    paragraphs: list[dict[str, str]],
    index: dict[str, list[_Mention]],
    by_id: dict[str, _Named],
) -> list[dict[str, Any]]:
    """Actors the cited text does not mention, and visual beats whose words sit in some other paragraph."""
    order = [p["id"] for p in paragraphs]
    position = {pid: i for i, pid in enumerate(order)}
    grams = {p["id"]: _bigrams(p.get("text") or "") for p in paragraphs}
    df: dict[str, int] = {}
    for g in grams.values():
        for x in g:
            df[x] = df.get(x, 0) + 1
    common = {x for x, n in df.items() if n > max(2, len(paragraphs) // 10)}
    out: list[dict[str, Any]] = []
    for _, beat in _beats(script):
        bid = str(beat.get("beat_id"))
        refs = [p for p in _strs(beat.get("source_refs")) if p in position]
        if not refs:
            continue
        lo, hi = min(position[p] for p in refs), max(position[p] for p in refs)
        window = order[max(0, lo - 2): hi + 2]
        for actor in _strs(beat.get("actor_refs")):
            item = by_id.get(actor)
            if item is None or _type_of(item) != "CHARACTER":
                continue
            if not any(m.key == item.key or m.vid == actor for p in window for m in index.get(p, [])):
                out.append(_finding("ACTOR_UNEVIDENCED", INFO, SCRIPT, bid, beats=[bid], paragraphs=refs, actor=actor))
        if beat.get("kind") == "dialogue":
            continue
        mine = _bigrams(st._ID_TOKEN.sub("", str(beat.get("text") or ""))) - common
        if len(mine) < 4:
            continue
        near = set(order[max(0, lo - 1): hi + 2])
        cited = max((len(mine & grams[p]) / len(mine) for p in near), default=0.0)
        other, best = max(((len(mine & grams[p]) / len(mine), p) for p in order if p not in near),
                          default=(0.0, None))
        if cited < 0.15 and other >= 0.3:
            out.append(_finding("CITATION_WEAK", INFO, SCRIPT, bid, beats=[bid], paragraphs=refs, betterParagraph=best,
                                cited=round(cited, 2), better=round(other, 2)))
    return out


# --- entry point ---------------------------------------------------------------------------------------------------


def glossary_digest(glossary: Any) -> str:
    """A digest of the glossary a result was made with: a later recheck uses the same glossary or none."""
    body = json.dumps(glossary or [], ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def stamp(result: dict[str, Any], script_digest: str | None, glossary: Any) -> dict[str, Any]:
    """``result`` with what it was made from: the script's digest (``views.scriptDigest``; None without a script) and
    the glossary's. A page shows the findings only while the run's script digest still matches."""
    return {**result, "scriptDigest": script_digest, "glossaryDigest": glossary_digest(glossary)}


def check(
    story_pack: dict[str, Any] | None,
    script: dict[str, Any] | None,
    paragraphs: list[dict[str, str]],
    glossary: Any,
    brief: Any = None,
    *,
    adaptation_rules: bool = False,
    contract: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The integrity checks and the evidence map for one run. ``script`` is None when R2 stopped (blocked).

    Each check runs on its own: one that crashes on a malformed field is named in ``failed`` and the rest still run.

    F1-02 (``rc3_adaptation_rules``): with ``adaptation_rules`` the result also carries that module's findings and an
    ``adaptation`` record (None without a script); ``contract`` is the fidelity contract that applies to the run, if
    any. Without it the result is exactly what it was before F1-02: the module is not even imported.
    """
    story_pack = story_pack if isinstance(story_pack, dict) else {}
    script = script if isinstance(script, dict) else None
    paragraphs = [p for p in paragraphs or [] if isinstance(p, dict) and p.get("id")]
    purpose = ((brief or {}).get("purpose") if isinstance(brief, dict) else None) or "series_regular"
    failed: list[str] = []

    def run(name: str, step: Callable[[], _T], default: _T) -> _T:
        try:
            return step()
        except Exception:
            logger.warning("[RC3-SOURCE-CHECKS] the %s check failed; the others still run", name, exc_info=True)
            failed.append(name)
            return default

    by_id, named = run("glossary", lambda: _glossary(glossary), ({}, []))
    genders = run("glossary", lambda: _genders(glossary), {})
    extra = run("glossary", lambda: [
        _r1_character(e)
        for e in _records(story_pack.get("entities"))
        if str(e.get("entity_id")) not in by_id and str(e.get("entity_id")).startswith("C_")
        and _drift_target(e, named) is None
    ], [])
    order = [str(p["id"]) for p in paragraphs]
    paragraph_ids = set(order)
    events_at = run("events", lambda: _event_paragraphs(story_pack, order), {})
    index = run("mentions", lambda: {p["id"]: _mentions(p.get("text") or "", named + extra, by_id) for p in paragraphs},
                {pid: [] for pid in order})
    used = {
        ref
        for sc in _scenes(script)
        for ref in [str(sc.get("location_ref"))] + [a for b in _scene_beats(sc) for a in _strs(b.get("actor_refs"))]
    }
    texts = run("texts", lambda: _texts(story_pack, script, by_id), [])

    findings = run("story_references", lambda: _story_references(story_pack, paragraph_ids), [])
    findings += run("story_ids", lambda: _story_ids(story_pack, by_id, named, used), [])
    findings += run("characters", lambda: _characters(story_pack, script, order, index, by_id, named), [])
    findings += run("relations", lambda: _relations(texts, paragraphs, named), [])
    findings += run("gender", lambda: _gender(story_pack, script, texts, by_id, named, genders), [])
    coverage: dict[str, Any] | None = None
    evidence: dict[str, Any] = {}
    candidates: list[dict[str, Any]] = []
    adaptation: dict[str, Any] | None = None
    if script:
        inferred = {f["subject"] for f in findings if f["code"] == "CHARACTER_IDENTITY_INFERRED"}
        findings += run("script_references", lambda: _script_references(script, story_pack, paragraph_ids, by_id), [])
        findings += run("ledger", lambda: _ledger(script, paragraph_ids, events_at, purpose), [])
        found, place_status = run("places", lambda: _places(script, story_pack, paragraphs, index, by_id, named),
                                  ([], {}))
        findings += found
        more, coverage = run("coverage", lambda: _coverage(script, story_pack, paragraphs, purpose, events_at),
                             ([], None))
        findings += more
        ordered = run("order", lambda: _order(script, paragraphs, events_at), [])
        findings += ordered
        words = run("readable", lambda: _readable(paragraphs, by_id, story_pack), paragraphs)
        spoken, dialogue_class = run("dialogue", lambda: _dialogue(script, words, events_at), ([], {}))
        findings += spoken
        if purpose != TRAILER:
            findings += run("dropped_lines", lambda: _dropped_lines(script, story_pack, words, by_id, named, events_at),
                            [])
        findings += run("reveal", lambda: _revealed(script, inferred, by_id, named), [])
        if adaptation_rules:
            from app.core import rc3_adaptation_rules

            base = list(findings)
            more, adaptation = run("adaptation", lambda: rc3_adaptation_rules.check(
                script=script, story_pack=story_pack, paragraphs=paragraphs, index=index, named=named + extra,
                by_id=by_id, events_at=events_at, purpose=purpose, brief=brief, contract=contract, findings=base,
            ), ([], None))
            findings += more
        candidates = run("candidates", lambda: _candidates(script, paragraphs, index, by_id), [])
        moved = {f["subject"] for f in ordered}
        unevidenced: dict[str, list[str]] = {}
        for c in candidates:
            if c["code"] == "ACTOR_UNEVIDENCED":
                unevidenced.setdefault(c["subject"], []).append(c["detail"]["actor"])
        for _, beat in _beats(script):
            bid = str(beat.get("beat_id"))
            evidence[bid] = {
                "refs": [p for p in _strs(beat.get("source_refs")) if p in paragraph_ids],
                "place": place_status.get(bid),
                "dialogue": dialogue_class.get(bid),
                "orderBack": bid in moved,
                "actorsUnevidenced": unevidenced.get(bid, []),
            }
    findings.sort(key=lambda f: (f["severity"] != WARN, f["layer"] != INTEGRITY, f["stage"] != STORY))
    return {
        "version": VERSION,
        "rules": RULES,
        "purpose": purpose,
        "findings": findings,
        "counts": {
            WARN: sum(1 for f in findings if f["severity"] == WARN),
            INFO: sum(1 for f in findings if f["severity"] == INFO),
            "candidate": len(candidates),
        },
        "coverage": coverage,
        "evidence": evidence,
        "candidates": candidates,
        "failed": list(dict.fromkeys(failed)),
        **({"adaptation": adaptation} if adaptation_rules else {}),
    }

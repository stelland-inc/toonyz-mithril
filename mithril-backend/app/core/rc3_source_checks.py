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

Output: ``{version, purpose, findings, counts, coverage, evidence, candidates}``.
- A finding is ``{code, severity, layer, stage, subject, beats, paragraphs, detail}``:
  - ``severity`` is ``warn`` or ``info``;
  - ``stage`` is ``story`` (R1) or ``script`` (R2);
  - ``subject`` is the ID, scene, paragraph or ``change:<n>`` the finding is about;
  - ``detail`` holds names and text for the message.
- ``evidence`` maps each beat to what supports it: place status, dialogue class, a backward jump, unsupported actors.
- ``candidates`` are weaker signals that are not shown to the producer. They tell a later semantic check where to read
  first.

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

import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any

from app.core import rc3_fidelity as fid
from app.core import span_tagging as st
from app.core import tag_fidelity as tf
from app.prompts.rc3_place_ids import NEW_PLACE_PREFIX

VERSION = 2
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
    r"^[\s(\[<〈《「『\-–—~*=]*(계속|끝|완결?|다음\s*화(?:에서)?|to be continued|tbc|fin|the end|end)"
    r"[\s)\]>〉》」』\-–—~*=.!…]*$",
    re.IGNORECASE,
)

# Declared changes that show a paragraph somewhere (so a beat should cite it), and those that move material.
_SHOWN_OPS = frozenset({"defer", "visualize", "merge", "compress", "keep", "reorder"})
_MOVING_OPS = frozenset({"reorder", "defer", "merge", "compress", "visualize"})
_LOOSE_OPS = frozenset({"merge", "compress"})  # the words of a line may change under these

# Dialogue: a sentence is kept when it sits inside a quoted line, or is near-identical to one.
_KEPT_RATIO = 0.97
_NEW_BELOW = 0.5  # share of the sentence found in the cited lines, below which the sentence is new
_FLIP_RATIO = 0.4  # how close a sentence must be to a source sentence before a negation difference counts
_VOICED_NARRATION = 0.8  # share of a sentence found in the nearby narration for it to count as voiced narration
_SENTENCE_END = re.compile(r"(?<=[.!?…~])\s+")
_NEGATION = re.compile(r"않|못|없|아니|절대|지\s*마|말아|말고|마라")

# Kinship words, by relation. "<name>의 <word>" in R1 or R2 needs some word of the same relation in the source.
_KIN = {
    "father": ("아버지", "아빠", "부친", "아버님", "아바마마", "부왕"),
    "mother": ("어머니", "엄마", "모친", "어머님", "어마마마", "모후"),
    "older_brother": ("형", "오빠"),
    "older_sister": ("누나", "언니"),
    "younger_sibling": ("동생", "남동생", "여동생"),
    "son": ("아들",),
    "daughter": ("딸",),
    "grandfather": ("할아버지",),
    "grandmother": ("할머니",),
    "spouse": ("남편", "아내", "부인"),
    "fiance": ("약혼자", "약혼녀"),
    "uncle_aunt": ("삼촌", "이모", "고모", "숙부", "숙모"),
}
_KIN_WORD = {w: rel for rel, words in _KIN.items() for w in words}
_PARTICLE_AFTER = r"(?=$|[\s.,!?'\"”’)]|이|가|은|는|을|를|의|와|과|에게|께|도|만|로|으로)"

# Gender words. A pronoun at the start of a sentence that names no one refers to the one person named just before.
_FEMALE_WORDS = frozenset({"여자", "여성", "소녀", "여자아이", "아가씨", "아줌마", "할머니", "여학생", "어머니", "엄마", "딸",
                           "누나", "언니", "여동생", "아내", "부인", "그녀"})
_MALE_WORDS = frozenset({"남자", "남성", "소년", "남자아이", "청년", "아저씨", "할아버지", "남학생", "아버지", "아빠", "아들",
                         "형", "오빠", "남동생", "남편"})
_PRONOUN_START = re.compile(r"^\s*(그녀|그)(는|가)(?=\s|$)")  # a subject; 그를/그의 at the start mean someone else
_COPULA = re.compile(r"(이었다|였다|이다|이야|다|인)$")


# --- the glossary and the mentions ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Named:
    """Something whose name can be looked for in the text: a glossary entity, or an R1 character the glossary lacks."""

    key: str  # the glossary name, or the R1 ID
    type: str  # CHARACTER | LOCATION | ITEM | …
    ids: tuple[str, ...]
    variant: Any  # span_tagging._Variant: carries the name forms


@dataclass(frozen=True)
class _Mention:
    key: str
    vid: str | None  # the ID token, when the mention is one
    quoted: bool


def _glossary(glossary: Any) -> tuple[dict[str, _Named], list[_Named]]:
    variants = st._variants(glossary)
    by_id: dict[str, _Named] = {}
    named: list[_Named] = []
    for entity in glossary or []:
        if not isinstance(entity, dict):
            continue
        ids = tuple(str(v["id"]) for v in entity.get("variants") or [] if isinstance(v, dict) and v.get("id"))
        if not ids:
            continue
        item = _Named(
            key=str(entity.get("name") or ids[0]),
            type=str(entity.get("type") or "").upper(),
            ids=ids,
            variant=next((variants[i] for i in ids if i in variants), None),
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
    given = tf._given_name(name) if _type_of(item) == "CHARACTER" else None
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
    forms = tf._entity_forms("CHARACTER", str(entity.get("display_name") or ""))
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


def _beats(script: dict[str, Any] | None) -> list[tuple[str, dict[str, Any]]]:
    """``(scene_id, beat)`` in script order."""
    return [
        (str(sc.get("scene_id")), b)
        for sc in (script or {}).get("scenes") or []
        for b in sc.get("beats") or []
        if isinstance(b, dict)
    ]


def _changes(script: dict[str, Any] | None) -> list[tuple[int, str, list[str], str]]:
    """``(index, operation, source_refs, reason)`` for each declared change."""
    out = []
    for i, ch in enumerate((script or {}).get("adaptation_changes") or []):
        if isinstance(ch, dict):
            refs = [str(r) for r in ch.get("source_refs") or [] if isinstance(r, str)]
            out.append((i, str(ch.get("operation") or "").lower(), refs, str(ch.get("reason") or "")))
    return out


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE_END.split(text or "") if len(fid.normalise(s)) >= 2]


def _trimmed(line: str, source: str) -> bool:
    """Words taken out, nothing added: the line's characters appear in order in the source. A cut that drops a "no"
    is caught first, as a flip (``_dialogue``)."""
    a, b = fid.normalise(line), fid.normalise(source)
    if len(a) < max(2, 0.4 * len(b)):
        return False
    rest = iter(b)
    return all(ch in rest for ch in a)


def _cut_off_no(line: str, source: str) -> bool:
    """The line is a piece of the source sentence, and a "no" of the source sits right at the edge of the piece: the
    cut took the negation away ("절대 혼자서 그 길로 가지 마" → "혼자서 그 길로 가"). A "no" in another clause, a few
    words away, stays with that clause."""
    a, b = fid.normalise(line), fid.normalise(source)
    if not a or _NEGATION.search(line) or a not in b:
        return False
    start = b.find(a)
    end = start + len(a)
    return any(m.end() >= start - 1 and m.end() <= start or m.start() >= end and m.start() <= end + 1
               for m in _NEGATION.finditer(b))


def _covered(part: str, whole: str) -> float:
    """Share of ``part`` (normalised) found in ``whole`` in runs of two or more characters."""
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
        for entry in story_pack.get(key) or []:
            sid = str(entry.get(id_key))
            if sid in seen:
                out.append(_finding("STORY_DUPLICATE_ID", WARN, STORY, sid, kind=kind))
            seen.add(sid)
            bad = [p for p in entry.get("source_refs") or [] if p not in paragraph_ids]
            if bad:
                out.append(_finding("STORY_UNKNOWN_SOURCE", WARN, STORY, sid, paragraphs=bad, kind=kind))
    return out


def _story_ids(
    story_pack: dict[str, Any], by_id: dict[str, _Named], named: list[_Named], used: set[str]
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for entity in story_pack.get("entities") or []:
        eid = str(entity.get("entity_id"))
        known = by_id.get(eid)
        if (known and _type_of(known) == "LOCATION") or (not known and eid.startswith("L_")):
            out.append(_finding("STORY_ID_WRONG_KIND", WARN, STORY, eid, kind="entity",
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
    for location in story_pack.get("locations") or []:
        lid = str(location.get("location_id"))
        known = by_id.get(lid)
        if (known and _type_of(known) in ("CHARACTER", "ITEM")) or (not known and lid[:2] in ("C_", "I_")):
            out.append(_finding("STORY_ID_WRONG_KIND", WARN, STORY, lid, kind="location",
                                glossaryType=_type_of(known) if known else None))
        elif not known and not lid.startswith(NEW_PLACE_PREFIX):
            out.append(_finding("STORY_ID_NOT_IN_GLOSSARY", INFO, STORY, lid, kind="location",
                                name=_short(location.get("facts")), usedInScript=lid in used))
    return out


# --- L0: R2 references, IDs and the declared-changes ledger ----------------------------------------------------------


def _script_references(
    script: dict[str, Any], story_pack: dict[str, Any], paragraph_ids: set[str]
) -> list[dict[str, Any]]:
    """Every reference in the script resolves: paragraphs, and the StoryPack's characters, places and events."""
    entity_ids = {str(e.get("entity_id")) for e in story_pack.get("entities") or []}
    location_ids = {str(x.get("location_id")) for x in story_pack.get("locations") or []}
    event_ids = {str(e.get("event_id")) for e in story_pack.get("events") or []}
    out: list[dict[str, Any]] = []
    for sc in script.get("scenes") or []:
        place = str(sc.get("location_ref"))
        if place not in location_ids:
            out.append(_finding("SCRIPT_UNKNOWN_ID", WARN, SCRIPT, str(sc.get("scene_id")), kind="place", ids=[place]))
    for _, beat in _beats(script):
        bid = str(beat.get("beat_id"))
        bad = [p for p in beat.get("source_refs") or [] if p not in paragraph_ids]
        if bad:
            out.append(_finding("SCRIPT_UNKNOWN_SOURCE", WARN, SCRIPT, bid, beats=[bid], paragraphs=bad))
        actors = [a for a in beat.get("actor_refs") or [] if a not in entity_ids]
        if actors:
            out.append(_finding("SCRIPT_UNKNOWN_ID", WARN, SCRIPT, bid, beats=[bid], kind="actor", ids=actors))
        events = [e for e in beat.get("event_refs") or [] if e not in event_ids]
        if events:
            out.append(_finding("SCRIPT_UNKNOWN_ID", WARN, SCRIPT, bid, beats=[bid], kind="event", ids=events))
    for i, op, refs, _ in _changes(script):
        bad = [r for r in refs if r not in paragraph_ids and r not in event_ids]
        if bad:
            out.append(_finding("CHANGE_UNKNOWN_SOURCE", WARN, SCRIPT, f"change:{i}", paragraphs=bad, operation=op))
    return out


def _ledger(script: dict[str, Any], paragraph_ids: set[str]) -> list[dict[str, Any]]:
    """R2's declared changes against what the beats do.

    A paragraph declared shown (deferred, visualised, merged, compressed, kept, reordered) that no beat cites was not
    shown. A paragraph declared left out that a beat cites was not left out.
    """
    cited_by: dict[str, list[str]] = {}
    for _, beat in _beats(script):
        for p in beat.get("source_refs") or []:
            cited_by.setdefault(p, []).append(str(beat.get("beat_id")))
    out: list[dict[str, Any]] = []
    for i, op, refs, reason in _changes(script):
        refs = [r for r in refs if r in paragraph_ids]
        if not refs:
            continue
        users = list(dict.fromkeys(b for p in refs for b in cited_by.get(p, [])))
        if op == "omit" and users:
            out.append(_finding("CHANGE_CONTRADICTED", WARN, SCRIPT, f"change:{i}", beats=users,
                                paragraphs=[p for p in refs if p in cited_by], operation=op, reason=_clip(reason)))
        elif op in _SHOWN_OPS and not users:
            out.append(_finding("CHANGE_NOT_APPLIED", WARN, SCRIPT, f"change:{i}", paragraphs=refs, operation=op,
                                reason=_clip(reason)))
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
    for entity in story_pack.get("entities") or []:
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
        cited = [p for p in entity.get("source_refs") or [] if p in index]
        cited_named = [p for p in cited if hits(p)]
        beats = [str(b.get("beat_id")) for _, b in _beats(script) if eid in (b.get("actor_refs") or [])]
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
            if eid in (b.get("actor_refs") or [])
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
    locations = {str(x.get("location_id")): x for x in story_pack.get("locations") or []}
    place_keys = {n.key for n in named if _type_of(n) == "LOCATION"}
    order = [p["id"] for p in paragraphs]
    position = {pid: i for i, pid in enumerate(order)}
    speech = {p["id"] for p in paragraphs if _is_dialogue(p.get("text") or "")}
    out: list[dict[str, Any]] = []
    status_of: dict[str, str] = {}
    previous: str | None = None
    for scene in script.get("scenes") or []:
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
        for beat in scene.get("beats") or []:
            refs = [p for p in beat.get("source_refs") or [] if p in index]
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
    script: dict[str, Any], story_pack: dict[str, Any], paragraphs: list[dict[str, str]], purpose: str
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    out: list[dict[str, Any]] = []
    order = [p["id"] for p in paragraphs]
    position = {pid: i for i, pid in enumerate(order)}
    beats = [b for sc in script.get("scenes") or [] for b in sc.get("beats") or []]
    cited = {p for b in beats for p in b.get("source_refs") or [] if p in position}
    beat_events = {e for b in beats for e in b.get("event_refs") or []}
    changes = script.get("adaptation_changes") or []
    declared = {p for ch in changes for p in ch.get("source_refs") or [] if p in position}
    content = [p["id"] for p in paragraphs if (p.get("text") or "").strip() and not _MARKER.match(p["text"].strip())]
    events = story_pack.get("events") or []

    def changes_for(refs: set[str], event_id: Any = None) -> list[dict[str, str]]:
        # Some R2 replies cite the event ID itself in a change's source_refs.
        keys = refs | ({str(event_id)} if event_id else set())
        return [
            {"operation": str(ch.get("operation")), "reason": str(ch.get("reason") or "")}
            for ch in changes
            if keys & set(ch.get("source_refs") or [])
        ]

    last_cited = max((position[p] for p in cited), default=-1)
    tail = [p for p in content if position[p] > last_cited] if cited else []
    tail_set = set(tail)
    tail_events = [e for e in events if tail_set & set(e.get("source_refs") or [])]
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
        refs = {p for p in event.get("source_refs") or [] if p in position}
        if not refs or refs <= tail_set:
            continue  # unknown refs are reported as STORY_UNKNOWN_SOURCE; the ending has its own finding
        if event.get("event_id") in beat_events or refs & cited:
            continue
        found = changes_for(refs, event.get("event_id"))
        out.append(_finding(
            "EVENT_LEFT_OUT" if found else "EVENT_DROPPED", INFO if found else WARN, SCRIPT,
            str(event.get("event_id")), paragraphs=sorted(refs, key=position.get),
            eventResult=_clip(event.get("result")), declared=found,
        ))
    summary = {
        "contentParagraphs": len(content),
        "citedByBeats": len([p for p in content if p in cited]),
        "declaredOnly": len([p for p in content if p not in cited and p in declared]),
        "neither": len([p for p in content if p not in cited and p not in declared]),
    }
    return out, summary


# --- L1: beat order ------------------------------------------------------------------------------------------------


def _order(script: dict[str, Any], paragraphs: list[dict[str, str]]) -> list[dict[str, Any]]:
    """A beat that tells an earlier part of the text after a later one, with no change declared to explain it.

    Each beat's earliest cited paragraph is compared with the latest paragraph of the beat before it, so one beat out
    of place is reported once and does not make every later beat look moved. A step back of one paragraph is
    tolerated (a line and the narration around it are often cited in either order). Declared reorders, deferrals,
    merges, compressions and visualisations excuse the paragraphs they name.
    """
    order = [p["id"] for p in paragraphs]
    position = {pid: i for i, pid in enumerate(order)}
    excused = {r for _, op, refs, _ in _changes(script) if op in _MOVING_OPS for r in refs}
    out: list[dict[str, Any]] = []
    last, last_beat = -1, None
    for _, beat in _beats(script):
        bid = str(beat.get("beat_id"))
        refs = [p for p in beat.get("source_refs") or [] if p in position]
        if not refs:
            continue
        first = min(position[p] for p in refs)
        if last_beat is not None and first < last - 1 and not set(refs) & excused:
            out.append(_finding("ORDER_CHANGED", WARN, SCRIPT, bid, beats=[last_beat, bid], paragraphs=refs,
                                after=last_beat, afterParagraph=order[last]))
        last, last_beat = max(position[p] for p in refs), bid
    return out


# --- L1: dialogue against the quoted lines -------------------------------------------------------------------------


_DOUBLE_QUOTED = re.compile(r"[“\"「『]([^“”\"「」『』\n]{1,400})[”\"」』]")
_SINGLE_QUOTED = re.compile(r"[‘'’]([^‘’'\n]{2,400})[’'‘]")  # novels close a thought with ‘ as often as with ’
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
    shown = {str(e.get("entity_id")): str(e.get("display_name") or "") for e in story_pack.get("entities") or []}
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
    script: dict[str, Any], paragraphs: list[dict[str, str]]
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
    loose = {r for _, op, refs, _ in _changes(script) if op in _LOOSE_OPS for r in refs}
    out: list[dict[str, Any]] = []
    classes: dict[str, str] = {}
    for _, beat in _beats(script):
        if beat.get("kind") != "dialogue":
            continue
        bid = str(beat.get("beat_id"))
        refs = [p for p in beat.get("source_refs") or [] if p in position]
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
            says_no = bool(_NEGATION.search(sentence))
            cut_no = next((s for s in near_sentences if _cut_off_no(sentence, s)), None)
            if cut_no is not None:  # "혼자서 그 길로 가" cut out of "절대 혼자서 그 길로 가지 마"
                found["flipped"].append({"line": sentence, "source": cut_no})
                continue
            if (
                any(mine in fid.normalise(s) for s in near_spans)
                or any(fid.ratio(sentence, s) >= _KEPT_RATIO for s in near_sentences)
                or any(_trimmed(sentence, s) for s in near_sentences)
            ):
                continue
            best = max(near_sentences, key=lambda s: fid.ratio(sentence, s), default=None)
            close = best is not None and fid.ratio(sentence, best) >= _FLIP_RATIO
            same_way = any(fid.ratio(sentence, s) >= _FLIP_RATIO and bool(_NEGATION.search(s)) == says_no
                           for s in near_sentences)
            # A "no" the beat says in another sentence ("상황에선... 사람도 없거든.") is not lost.
            elsewhere_no = not says_no and any(_NEGATION.search(x) for x in beat_sentences if x != sentence)
            if close and says_no != bool(_NEGATION.search(best)) and not same_way and not elsewhere_no:
                found["flipped"].append({"line": sentence, "source": best})
                continue
            if _covered(sentence, narration) >= _VOICED_NARRATION:
                found["narration"].append({"line": sentence})
                continue
            elsewhere = [p for p, s in far if (len(mine) >= 6 and mine in fid.normalise(s))
                         or fid.ratio(sentence, s) >= _KEPT_RATIO]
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
                                paragraphs=[x["paragraph"] for x in found["other"]], cited=refs, lines=found["other"]))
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
) -> list[dict[str, Any]]:
    """A key source line that no dialogue beat carries and no change declares left out.

    Key lines are lines R1 quotes word for word in an event, and lines in which someone states a person's name.
    """
    characters = [n for n in named if _type_of(n) == "CHARACTER"]
    quoted_by_r1 = [
        fid.normalise(q)
        for e in story_pack.get("events") or []
        for field in ("result", "cause", "knowledge_state")
        for q in re.findall(r"[\"“]([^\"”]{4,})[\"”]", str(e.get(field) or ""))
        if len(fid.normalise(q)) >= 6
    ]
    omitted = {r for _, op, refs, _ in _changes(script) if op == "omit" for r in refs}
    spoken = [s for _, b in _beats(script) if b.get("kind") == "dialogue" for s in _sentences(str(b.get("text") or ""))]
    out: list[dict[str, Any]] = []
    for paragraph in paragraphs:
        pid = paragraph["id"]
        if pid in omitted:
            continue
        for span in fid.quoted_spans([paragraph]):
            for line in _sentences(span["text"]) or [span["text"]]:
                mine = fid.normalise(line)
                if not mine:
                    continue
                if any(mine in q or q in mine or fid.ratio(line, q) >= 0.85 for q in quoted_by_r1):
                    why = "story"
                elif "이름" in line and any(m.key in {c.key for c in characters} for m in _mentions(line, named, by_id)):
                    why = "name"
                else:
                    continue
                carried = any(
                    fid.normalise(s) in mine or mine in fid.normalise(s) or fid.ratio(s, line) >= 0.6 for s in spoken
                )
                if not carried:
                    out.append(_finding("LINE_DROPPED", WARN, SCRIPT, pid, paragraphs=[pid], line=_clip(line),
                                        why=why))
    return out


# --- L1: kinship and gender ----------------------------------------------------------------------------------------


def _texts(story_pack: dict[str, Any], script: dict[str, Any] | None) -> list[tuple[str, str, str, list[str], str]]:
    """``(stage, subject, field, beats, text)`` for R1 facts and event fields, and R2 beat texts."""
    out: list[tuple[str, str, str, list[str], str]] = []
    for entity in story_pack.get("entities") or []:
        out.append((STORY, str(entity.get("entity_id")), "facts", [], str(entity.get("facts") or "")))
    for location in story_pack.get("locations") or []:
        out.append((STORY, str(location.get("location_id")), "facts", [], str(location.get("facts") or "")))
    for event in story_pack.get("events") or []:
        for field in ("result", "cause", "knowledge_state"):
            out.append((STORY, str(event.get("event_id")), field, [], str(event.get(field) or "")))
    for _, beat in _beats(script):
        bid = str(beat.get("beat_id"))
        out.append((SCRIPT, bid, "text", [bid], str(beat.get("text") or "")))
    return out


def _relations(
    texts: list[tuple[str, str, str, list[str], str]], paragraphs: list[dict[str, str]], named: list[_Named]
) -> list[dict[str, Any]]:
    """"<name>의 <kinship word>" where the source never uses a word for that relation."""
    names = sorted({n for item in named if _type_of(item) == "CHARACTER" for n in _full_names(item)}, key=len,
                   reverse=True)
    if not names:
        return []
    source = " ".join(p.get("text") or "" for p in paragraphs)
    present = {rel for rel, words in _KIN.items() if any(w in source for w in words)}
    kin = "|".join(sorted(_KIN_WORD, key=len, reverse=True))
    pattern = re.compile(rf"({'|'.join(map(re.escape, names))})의\s*({kin}){_PARTICLE_AFTER}")
    out: list[dict[str, Any]] = []
    for stage, subject, field, beats, text in texts:
        for match in pattern.finditer(tf.normalize(text)):
            if _KIN_WORD[match.group(2)] not in present:
                out.append(_finding("RELATION_UNSUPPORTED", WARN, stage, subject, beats=beats, field=field,
                                    name=match.group(1), relation=match.group(2)))
    return out


def _gender_of(item: _Named | None, genders: dict[str, str | None]) -> str | None:
    if item is None:
        return None
    found = {genders.get(i) for i in item.ids} - {None}
    return found.pop() if len(found) == 1 else None


def _gender(
    story_pack: dict[str, Any],
    script: dict[str, Any] | None,
    texts: list[tuple[str, str, str, list[str], str]],
    by_id: dict[str, _Named],
    named: list[_Named],
    genders: dict[str, str | None],
) -> list[dict[str, Any]]:
    """Gender words that contradict a person's known gender, and people on screen whose gender the glossary lacks.

    - An R1 entity's facts open with what the entity is ("역의 야간 근무자."); a gender word heading that sentence must
      agree with the glossary.
    - A sentence that opens with 그는/그녀는 and names no one refers to the one person the sentence before named.
    """
    out: list[dict[str, Any]] = []
    characters = {n.key: n for n in named if _type_of(n) == "CHARACTER"}
    for entity in story_pack.get("entities") or []:
        eid = str(entity.get("entity_id"))
        known = _gender_of(by_id.get(eid), genders) if eid in by_id else None
        first = _sentences(str(entity.get("facts") or ""))[:1]
        if not known or not first:
            continue
        head = _COPULA.sub("", first[0].rstrip(".。!? ").split()[-1]) if first[0].strip() else ""
        said = "female" if head in _FEMALE_WORDS else "male" if head in _MALE_WORDS else None
        if said and said != known:
            out.append(_finding("GENDER_CONFLICT", WARN, STORY, eid, field="facts", word=head,
                                name=entity.get("display_name") or by_id[eid].key, glossaryGender=known))
    subject_forms = {
        key: re.compile(rf"(?<![가-힣])({'|'.join(map(re.escape, sorted(_full_names(item), key=len, reverse=True)))})"
                        r"(은|는|이|가)(?=\s|$)")
        for key, item in characters.items()
        if _full_names(item)
    }
    for stage, subject, field, beats, text in texts:
        # In a character's own facts a pronoun means that character; elsewhere, the subject of the sentence before.
        own = by_id.get(subject) if field == "facts" else None
        previous: str | None = own.key if own is not None and own.key in characters else None
        for sentence in _sentences(text):
            named_here = {m.key for m in _mentions(sentence, named, by_id) if m.key in characters}
            subjects = {key for key, form in subject_forms.items() if form.search(sentence)}
            pronoun = _PRONOUN_START.match(sentence)
            if pronoun and not named_here and previous:
                known = _gender_of(characters[previous], genders)
                said = "female" if pronoun.group(1) == "그녀" else "male"
                if known and said != known:
                    out.append(_finding("GENDER_CONFLICT", WARN, stage, subject, beats=beats, field=field,
                                        word=pronoun.group(0).strip(), name=previous, glossaryGender=known))
            if len(subjects) == 1:
                previous = next(iter(subjects))
            elif subjects:
                previous = None
    shown_as = {str(e.get("entity_id")): str(e.get("display_name") or "") for e in story_pack.get("entities") or []}
    used: dict[str, list[str]] = {}
    for _, beat in _beats(script):
        for actor in beat.get("actor_refs") or []:
            used.setdefault(actor, []).append(str(beat.get("beat_id")))
    for vid, beats in used.items():
        item = by_id.get(vid)
        if item is not None and _type_of(item) == "CHARACTER" and vid in genders and genders[vid] is None:
            out.append(_finding("GENDER_UNKNOWN", INFO, STORY, vid, beats=beats[:6], name=shown_as.get(vid) or item.key))
    return out


# --- candidates: weaker signals for a later semantic check -----------------------------------------------------------

_KEEP = re.compile(r"[가-힣A-Za-z0-9]")


def _bigrams(text: str) -> set[str]:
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
        refs = [p for p in beat.get("source_refs") or [] if p in position]
        if not refs:
            continue
        lo, hi = min(position[p] for p in refs), max(position[p] for p in refs)
        window = order[max(0, lo - 2): hi + 2]
        for actor in beat.get("actor_refs") or []:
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


def check(
    story_pack: dict[str, Any] | None,
    script: dict[str, Any] | None,
    paragraphs: list[dict[str, str]],
    glossary: Any,
    brief: Any = None,
) -> dict[str, Any]:
    """The integrity checks and the evidence map for one run. ``script`` is None when R2 stopped (blocked)."""
    story_pack = story_pack or {}
    purpose = ((brief or {}).get("purpose") if isinstance(brief, dict) else None) or "series_regular"
    by_id, named = _glossary(glossary)
    genders = _genders(glossary)
    extra = [
        _r1_character(e)
        for e in story_pack.get("entities") or []
        if str(e.get("entity_id")) not in by_id and str(e.get("entity_id")).startswith("C_")
        and _drift_target(e, named) is None
    ]
    order = [p["id"] for p in paragraphs]
    paragraph_ids = set(order)
    index = {p["id"]: _mentions(p.get("text") or "", named + extra, by_id) for p in paragraphs}
    used = {
        ref
        for sc in (script or {}).get("scenes") or []
        for ref in [sc.get("location_ref")] + [a for b in sc.get("beats") or [] for a in b.get("actor_refs") or []]
    }
    texts = _texts(story_pack, script)

    findings = _story_references(story_pack, paragraph_ids)
    findings += _story_ids(story_pack, by_id, named, used)
    findings += _characters(story_pack, script, order, index, by_id, named)
    findings += _relations(texts, paragraphs, named)
    findings += _gender(story_pack, script, texts, by_id, named, genders)
    coverage: dict[str, Any] | None = None
    evidence: dict[str, Any] = {}
    candidates: list[dict[str, Any]] = []
    if script:
        inferred = {f["subject"] for f in findings if f["code"] == "CHARACTER_IDENTITY_INFERRED"}
        findings += _script_references(script, story_pack, paragraph_ids)
        findings += _ledger(script, paragraph_ids)
        found, place_status = _places(script, story_pack, paragraphs, index, by_id, named)
        findings += found
        more, coverage = _coverage(script, story_pack, paragraphs, purpose)
        findings += more
        ordered = _order(script, paragraphs)
        findings += ordered
        words = _readable(paragraphs, by_id, story_pack)
        spoken, dialogue_class = _dialogue(script, words)
        findings += spoken
        findings += _dropped_lines(script, story_pack, words, by_id, named) if purpose != TRAILER else []
        findings += _revealed(script, inferred, by_id, named)
        candidates = _candidates(script, paragraphs, index, by_id)
        moved = {f["subject"] for f in ordered}
        unevidenced: dict[str, list[str]] = {}
        for c in candidates:
            if c["code"] == "ACTOR_UNEVIDENCED":
                unevidenced.setdefault(c["subject"], []).append(c["detail"]["actor"])
        for _, beat in _beats(script):
            bid = str(beat.get("beat_id"))
            evidence[bid] = {
                "refs": [p for p in beat.get("source_refs") or [] if p in paragraph_ids],
                "place": place_status.get(bid),
                "dialogue": dialogue_class.get(bid),
                "orderBack": bid in moved,
                "actorsUnevidenced": unevidenced.get(bid, []),
            }
    findings.sort(key=lambda f: (f["severity"] != WARN, f["layer"] != INTEGRITY, f["stage"] != STORY))
    return {
        "version": VERSION,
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
    }

"""C-06 (S3-205, M7): a character's look text from its approved Step 3 record, per state, in one language, for the LOOK
block of keyframes and clips.

The Step 3 proposal, sections 5.3 to 5.5 and 9.4 ("each state's approved look text in one language, with shared traits
already filled in and overrides applied"); the master plan's C-06 row (acceptance: "No approved version: byte-identical;
approved: the record's text, with the correction").

**From the package (K-3, A-19), approved facts only.** A script ID stands for one record and one state of it in the
package's ``lookup``; only an ID the package marks ``approved`` counts. Its look is composed (``compose``) in layers,
each overriding the one before field by field: the record's shared traits (``shared``), then the ID's own state (an age
state), then at most one state that applies in the shot's scene by its paragraphs (an outfit, a transformation or a
condition that ``modifies`` that age state; the scene's cast in the package names it). Two such states are a question for
the owner (proposal 5.4), so the character keeps today's line. A fact counts as the package counts it
(``rc3_step3_facts.value``): an override (the owner's correction) where there is one, else a story fact or a design. A
field whose fact does not count at a more specific layer (a suggestion, what is not known, a disagreement) is left
unstated there: the less specific layer is not used in its place, so a disagreement on a state never falls back to a
shared value. A list (marks, accessories) is taken whole from the most specific layer that has one.

**One language (Question B, proposed by the owner, not confirmed).** ``LOOK_LANGUAGE`` and ``model_text`` are the one
place the language is chosen: a fact's English form only. A character whose composed look has a fact with no English
form has no usable approved look and keeps today's line. Confirming or changing Question B changes only these two.

**The hidden-face rule wins (S3-208a, C-01).** For a character whose face is hidden (the source's face-hidden
constraint, or any visibility rule the package applies in the scene), nothing of the face is said: no ``eyes``, ``face``
or ``marks`` (a mark may be on the face; the record does not say where).

**The line** (``line``) has the card line's form (``rc3_sheet_cards.look_line``): ``"Name: hair …; eyes …; …."``, so
a keyframe and its clip say the same words for one character. An approved gender (coordinator decision C4, an optional
fact of the record, ``records.GENDERS``) comes first, as its one English word, next to the age: ``"Name: female; age
…; hair …."``; it is layered as every field is, and a hidden face keeps it. A look without one is the line it was. ``costume`` False leaves the outfit and accessories out,
exactly where the card line leaves them out (the scene changes the outfit).

**Marks are a phrase (PV12-F3).** The marks are said as they are written ("a long scar on the left cheek"), with no field
name before them; every composed look (05's, the LOOK lines, C-12's sheet text) is ``body``'s.

**A carried thing follows staging (PV12-F1).** A record keeps a carried thing as its own ``accessories`` item that
begins with a carrying word (``CARRY_WORDS``: "carries a silver sword"); an older record may say it inside the outfit
("black cloak; carries a silver sword"), which stays valid and is read the same way (``carried``: a piece of the text
that starts, at its beginning or after a ``;`` or ``,``, with a carrying word). ``body`` says a carried accessory as its
own clause after the other accessories; carried words go with the costume. ``follow_staging`` makes a look follow the
walked staging states it is given: a carrying clause that names a prop staging tracks (``names``: the last word of the
prop's ID) stays only while the person holds that prop in every given state; otherwise it is left out, and when it
names one prop that one other person with a look holds in every given state, that person is given it (``HELD``). No
model is called. The design is ``docs/audit/pv12-f1-2026-12-06/01-design.md``.

**Traits by class (CC-5, G-07/G-16/G-17).** ``TRAIT_CLASSES`` sorts the look fields: ``ANCHOR`` (who the person is at
every age: gender, eyes, face, skin, hair colour, build, marks, height), ``STATE_ANCHOR`` (what one age fixes: apparent
age, hairstyle), ``COSTUME`` (what a state wears) and ``SHOT`` (what a shot chooses; never a record's). A look marked
``classed`` (the service marks it only with ``rc4_trait_classes_enabled``) is said in two lines: the identity line
(anchors and state anchors) and the wearing line (``"wearing …"``, the costume and carried things), so the line form
becomes two lines per character. An unmarked look is said exactly as before, byte for byte.

Pure: no I/O, no clock, no settings. The reads are ``app.services.rc4_approved_look``.
"""

from __future__ import annotations

import re
from typing import Any

from app.core import rc3_step3_records as records

SCHEMA = "rc4.approved_look.v1"

# Question B (proposed, not confirmed): the one language of the text a model is sent. See ``model_text``.
LOOK_LANGUAGE = "en"

# Why a character keeps today's line.
NO_RECORD = "no_record"  # no link holds the ID
NOT_APPROVED = "not_approved"  # the record or the ID's state is not approved
NOT_A_PERSON = "not_a_person"  # a record of a kind with no states (a group, a prop, the narrator)
NO_SCENE = "no_scene"  # the shot's scene is not in the package
NOT_IN_SCENE = "not_in_scene"  # the record is not in the scene's cast
NO_BASE_STATE = "no_base_state"  # the ID's state modifies a state the approved version does not have (CD-71)
STATES_AMBIGUOUS = "states_ambiguous"  # two states apply by paragraphs in the scene: the owner's question
NO_LANGUAGE = "no_language"  # a fact of the look has no form in LOOK_LANGUAGE
EMPTY = "empty"  # the approved look states nothing, or nothing but a gender (C4 review GEN-R-M2: ``gender_only``)

# Why nothing was looked up (besides the package's own refusals: OFF, NOT_OPTED_IN, SCRIPT, PARAGRAPHS, and C-07's
# source_unavailable and read_failed).
IDENTITY_UNREADABLE = "identity_unreadable"  # the face-hidden constraints could not be read
BUILD_FAILED = "build_failed"  # the looks could not be made from what was read

RECORD_KEYS = ("schema", "imageKey", "jobId", "refused", "language", "looks", "fallback", "sent")

# apparentAge, hairColour, hairStyle, eyes, build, outfit, face, skin; then C4's gender (``records.IDENTITY``)
# World builder (review H1): a height is a fact of the world, never look words: it is read by ``height_of`` and kept
# out of a look's parts, so a look holding only a gender stays no look (GEN-R-M2), and no line says a height.
FIELDS = (*records.APPEARANCE, *(f for f in records.IDENTITY if f != records.HEIGHT))
LISTS = records.APPEARANCE_LISTS  # marks, accessories
FACE = ("eyes", "face", "marks")
COSTUME = ("outfit", "accessories")
# CC-5 (character consistency audit 2026-12-11, section 6.1, G-07): every look fact in one trait class, a constant table
# and no data migration. ANCHOR: who the person is, the same in every shot (a height is a world fact: never said in a
# look, read by ``height_of``). STATE_ANCHOR: fixed within one age state, may differ at another age. COSTUME (above):
# what the person wears, which an outfit state changes. SHOT: what each shot decides and a record never holds.
ANCHOR = (records.GENDER, "eyes", "face", "skin", "hairColour", "build", "marks", records.HEIGHT)
STATE_ANCHOR = ("apparentAge", "hairStyle")
SHOT = ("expression", "pose", "gaze", "camera", "lighting", "position")
TRAIT_CLASSES = {"anchor": ANCHOR, "stateAnchor": STATE_ANCHOR, "costume": COSTUME, "shot": SHOT}
# CC-5: a look marked so (``classed``, with ``rc4_trait_classes_enabled``) is said in two lines, its identity (anchors,
# then state anchors) and what it wears (``body``). An unmarked look is said exactly as before.
CLASSED = "classed"


def trait_class(field: str) -> str | None:
    """CC-5: the class of one look field (``TRAIT_CLASSES``' name), or None for a field of no class."""
    return next((name for name, fields in TRAIT_CLASSES.items() if field in fields), None)


def classed(look: dict[str, Any]) -> dict[str, Any]:
    """CC-5: the look marked to be said in two lines by class (a new map; the given look is not changed)."""
    return {**look, CLASSED: True}
# PV12-F1: a carried clause given by ``follow_staging`` to the person who holds it now; never a record's field. Said
# with the costume, left out with it.
HELD = "held"
# PV12-F1: the words that start a clause saying something is carried (English, the model's language). The page's list,
# with its Korean words, is ``rc4_carry_words.json``; a test pins the two.
CARRY_WORDS = ("carries", "carrying", "holds", "holding", "wields", "wielding", "grips", "gripping", "clutches",
               "clutching")
CARRIED = ("outfit", "accessories")  # where a record may say that something is carried
_PIECES = re.compile(r"(\s*[;,]\s*)")
_MOST_FORMS = 4  # ``sent_ids`` tries every subset of at most this many carrying clauses of one look


def model_text(text: Any) -> str | None:
    """Question B: the form of a fact's text a model is sent (its ``LOOK_LANGUAGE`` form, else its Korean form: the card
    is what a person is drawn from, so a value the owner typed in Korean only is sent as typed rather than the whole
    look dropped for the older description, owner decision 2026-12-19; every run of whitespace one
    space, so a line break can never split the one-line-per-character LOOK block or start a line of its own; review
    C06-R-L2), or None when the fact has none, or nothing but whitespace."""
    forms = [text.get(lang) for lang in (LOOK_LANGUAGE, "ko")] if isinstance(text, dict) else []
    return next((said for value in forms if isinstance(value, str) and (said := " ".join(value.split()))), None)


def scene_of(direction_doc: Any, shot_id: str) -> str | None:
    """The scene ID the direction gives the shot, or None."""
    shots = ((direction_doc or {}).get("direction") or {}).get("shots") or []
    return next((s.get("scene_id") for s in shots if isinstance(s, dict) and s.get("shot_id") == shot_id), None)


def _layer(entry: dict[str, Any], layer: str) -> tuple[dict[str, Any], dict[str, list[Any]]]:
    """What one layer (``shared`` or ``states.<key>``) says: ``{field: text}`` for the fields whose fact counts or None
    for those whose fact does not; ``{list: [text, ...]}`` for each list it has (counting items, in order)."""
    counted, omitted = entry.get("facts") or {}, set(entry.get("omitted") or [])
    said: dict[str, Any] = {}
    for field in FIELDS:
        place = f"{layer}.{field}"
        if place in counted:
            said[field] = counted[place]
        elif place in omitted:
            said[field] = None
    lists: dict[str, list[Any]] = {}
    for name in LISTS:
        item = re.compile(re.escape(f"{layer}.{name}") + r"\[([0-9]+)\]")
        items = sorted((int(m.group(1)), t) for p, t in counted.items() if (m := item.fullmatch(p)))
        if items or any(item.fullmatch(p) for p in omitted):
            lists[name] = [t for _, t in items]
    return said, lists


def compose(entry: dict[str, Any], layers: list[str]) -> dict[str, Any]:
    """The look of ``layers`` (least specific first), each overriding the one before: ``{field: text}`` and
    ``{list: [text, ...]}`` in one map, only what counts, texts as stored (every language)."""
    look: dict[str, Any] = {}
    for layer in layers:
        said, lists = _layer(entry, layer)
        look.update(said)
        look.update(lists)
    return {k: v for k, v in look.items() if v}


def parts_of(composed: dict[str, Any]) -> tuple[dict[str, str] | None, str | None]:
    """``(parts, None)``: a composed look (``compose``) in ``LOOK_LANGUAGE``, ``{field: text}`` (a list's items joined
    with ", ", in order); or ``(None, NO_LANGUAGE)`` when a fact of it has no form in that language, ``(None, EMPTY)``
    when it states nothing. Shared by C-06's look of a shot and C-12's look of a sheet (``rc4_sheet_from_record``)."""
    parts: dict[str, str] = {}
    for field, value in composed.items():
        texts = [model_text(t) for t in (value if isinstance(value, list) else [value])]
        if None in texts:
            return None, NO_LANGUAGE
        parts[field] = ", ".join(texts)
    if not parts:
        return None, EMPTY
    return parts, None


def gender_only(parts: dict[str, Any], face_hidden: bool) -> bool:
    """C4 review GEN-R-M2: whether a look holds a gender and, once a hidden face's words are left out, nothing else. Such
    a look is no look (``EMPTY``): today's card line, which says more, is kept, as at the base (coordinator decision C9's
    reading: an empty line loses identity). A look without a gender is never this, so it is drawn as at the base."""
    if records.GENDER not in parts:
        return False
    return not [f for f in parts if f != records.GENDER and not (face_hidden and f in FACE)]


def _member(scene: dict[str, Any], key: str) -> dict[str, Any] | None:
    return next((m for m in scene.get("cast") or [] if isinstance(m, dict) and m.get("recordKey") == key), None)


def look_of(package: dict[str, Any], script_id: str, scene_id: str | None,
            face_hidden: bool = False) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """``(look, source)`` for one script ID in one scene, or ``(None, {id, reason})`` when it has no usable approved
    look. ``look``: ``{"parts": {field: text}, "faceHidden": bool}``, texts in ``LOOK_LANGUAGE`` (lists joined with
    ", "); ``source``: the record key, the ID's state, the states composed, the approved version and its digest."""
    item = (package.get("lookup") or {}).get(script_id)
    if not isinstance(item, dict) or not item.get("recordKey"):
        return None, {"id": script_id, "reason": NO_RECORD}
    key, age = item["recordKey"], item.get("stateKey")
    entry = (package.get("entries") or {}).get(key)
    if item.get("approved") is not True or not isinstance(entry, dict):
        return None, {"id": script_id, "reason": NOT_APPROVED}
    if entry.get("kind") not in records.WITH_STATES or age not in (entry.get("states") or {}):
        return None, {"id": script_id, "reason": NOT_A_PERSON}
    scene = (package.get("scenes") or {}).get(scene_id) if isinstance(scene_id, str) else None
    if not isinstance(scene, dict):
        return None, {"id": script_id, "reason": NO_SCENE}
    member = _member(scene, key)
    if member is None:
        return None, {"id": script_id, "reason": NOT_IN_SCENE}
    layers, why = _layers(entry, member, age)
    if layers is None:
        return None, {"id": script_id, "reason": why}
    parts, why = parts_of(compose(entry, ["shared", *(f"states.{s}" for s in layers)]))
    if parts is None:
        return None, {"id": script_id, "reason": why}
    hidden = bool(face_hidden or member.get("visibility"))
    if gender_only(parts, hidden):
        return None, {"id": script_id, "reason": EMPTY}
    source = {"id": script_id, "recordKey": key, "stateKey": age, "states": layers,
              "version": entry.get("version"), "digest": entry.get("digest"), "faceHidden": hidden}
    return {"parts": parts, "faceHidden": hidden}, source


def _layers(entry: dict[str, Any], member: dict[str, Any], age: str) -> tuple[list[str] | None, str | None]:
    """The states composed for one ID in one scene, least specific first, or ``(None, reason)``."""
    states = entry["states"]
    # CD-71 (C-12 review C12-R-M1, the keyframe side): an ID whose state modifies another (an outfit, a transformation
    # or a condition applied by ID) is drawn on top of the age state it names, which supplies everything it does not
    # change; an age state modifies nothing. The same rule as the sheet (``rc4_sheet_from_record.look_of``).
    own = states[age]
    base = own.get("modifies") if isinstance(own, dict) else None
    if base is not None and (base == age or base not in states):
        return None, NO_BASE_STATE

    def cited(over: str | None) -> list[str]:
        """The states the scene applies by paragraphs (by moments) that modify ``over``."""
        return [s for s in member.get("states") or [] if s not in (age, base) and (states.get(s) or {}).get(
            "appliesTo") == records.BY_MOMENTS and states[s].get("modifies") == over]

    # CD-71 (review CD71-R-M1): a by-ID state is drawn over its base as the base would be drawn in this scene, so a
    # by-paragraph state of the base (pyjamas on waking) is layered too, before the ID's own state, whose facts win.
    extra, over_base = cited(age), cited(base) if base is not None else []
    if len(extra) > 1 or len(over_base) > 1:
        return None, STATES_AMBIGUOUS
    return [*([base] if base is not None else []), *over_base, age, *extra], None


def height_of(package: dict[str, Any], script_id: str, scene_id: str | None) -> str | None:
    """World builder (W6): one ID's approved height in one scene ("<n> cm"), composed through the same states as its
    look (a transformation of this scene overrides the shared height), or None: no record, not approved, no height, or
    states that do not settle (never a guess)."""
    item = (package.get("lookup") or {}).get(script_id)
    if not isinstance(item, dict) or item.get("approved") is not True or not item.get("recordKey"):
        return None
    entry = (package.get("entries") or {}).get(item["recordKey"])
    age = item.get("stateKey")
    if not isinstance(entry, dict) or entry.get("kind") not in records.WITH_STATES or age not in (entry.get("states") or {}):
        return None
    scene = (package.get("scenes") or {}).get(scene_id) if isinstance(scene_id, str) else None
    member = _member(scene, item["recordKey"]) if isinstance(scene, dict) else None
    if member is None:
        return None
    layers, _why = _layers(entry, member, age)
    if layers is None:
        return None
    counted, omitted = entry.get("facts") or {}, set(entry.get("omitted") or [])
    text: Any = None
    for layer in ["shared", *(f"states.{s}" for s in layers)]:
        place = f"{layer}.{records.HEIGHT}"
        if place in counted:
            text = counted[place]
        elif place in omitted:
            text = None
    return model_text(text) if text else None


def looks_of(package: dict[str, Any], script_ids: Any, scene_id: str | None,
             face_hidden: Any = ()) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """``(looks by ID, sources, fallback)`` for each ID, in sorted order: the usable approved looks, where each came
    from, and why each other ID keeps today's line."""
    hidden = set(face_hidden or ())
    looks: dict[str, dict[str, Any]] = {}
    sources: list[dict[str, Any]] = []
    fallback: list[dict[str, Any]] = []
    for script_id in sorted({i for i in script_ids or () if isinstance(i, str) and i}):
        look, source = look_of(package, script_id, scene_id, script_id in hidden)
        if look is None:
            fallback.append(source)
        else:
            looks[script_id] = look
            sources.append(source)
    return looks, sources, fallback


# Story-world audit (2026-12-17): approved hair written in Korean only ("hair colour 검은색") reached the image model with
# no English word for it, and one of three keyframes drew both people's hair in other colours from the same pictures.
# The English words are added beside the approved ones, never in their place ("검은색 (black)"). Every Korean hair
# word ``rc3_visual_qa`` and ``rc4_visual_facts`` read has its English word here (a test keeps them in step).
HAIR_EN = (("짙은", "dark"), ("어두운", "dark"), ("밝은", "light"), ("검은", "black"), ("검정", "black"), ("흑발", "black"),
           ("까만", "black"), ("갈색", "brown"), ("밤색", "chestnut brown"), ("금발", "blonde"), ("노란", "blonde"),
           ("은발", "silver"), ("은색", "silver"), ("회색", "grey"), ("백발", "white"), ("흰", "white"),
           ("하얀", "white"), ("붉은", "red"), ("빨간", "red"), ("적발", "red"), ("장발", "long"), ("긴", "long"),
           ("어깨", "shoulder-length"), ("중간", "medium-length"), ("중단발", "medium-length"), ("단발", "short bob"), ("짧은", "short"),
           ("곱슬", "curly"), ("생머리", "straight"), ("웨이브", "wavy"), ("묶은", "tied"), ("포니테일", "ponytail"))
_HANGUL_RE = re.compile(r"[가-힣]")
# A colour word right after a mark: the mark is the colour's shade ("중간 갈색"), not a length
_SHADE_NEXT = re.compile(r"\s*(?:톤의?\s*)?(?:갈색|밤색|검|까만|흑|금발|금색|노란|회색|은|흰|하얀|백|붉|빨간|적|색)")


def english_hair(words: Any) -> str:
    """The English words for approved hair written in Korean, in the order they are written ("은발에 가까운 회색" →
    "silver grey"); "" when the words are not Korean, already carry English, or name nothing ``HAIR_EN`` knows."""
    text = str(words or "")
    if not _HANGUL_RE.search(text) or re.search(r"[A-Za-z]", text):
        return ""
    from app.core import korean_marks  # the L5 rule: 긴 is no mark inside 넘긴, nor 은색 in 붉은색

    found: list[tuple[int, str]] = []
    taken: list[tuple[int, int]] = []
    for mark, english in sorted(HAIR_EN, key=lambda m: -len(m[0])):  # 장발 before 긴, 은발 before 발
        for m in korean_marks.korean_pattern(mark).finditer(text):
            if mark == "중간" and _SHADE_NEXT.match(text, m.end()):
                continue  # review M-5: 중간 갈색 is a mid brown, not medium-length hair
            if not any(m.start() < b and a < m.end() for a, b in taken):  # review M-5: no overlap at all
                found.append((m.start(), english))
                taken.append((m.start(), m.end()))
    said = list(dict.fromkeys(e for _, e in sorted(found)))
    return " ".join(said)


def _glossed(words: Any) -> str:
    english = english_hair(words)
    return f"{words} ({english})" if english else str(words)


def label_with_hair(label: str, look: dict[str, Any] | None) -> str:
    """A character picture's label with the person's approved hair after it ("Mina's face (approved hair: 검은색
    (black), 어깨 길이 (shoulder-length))"); the label as it was when the look states no hair."""
    parts = (look or {}).get("parts") or {}
    hair = ", ".join(_glossed(parts[f]) for f in ("hairColour", "hairStyle") if parts.get(f))
    return f"{label} (approved hair: {hair})" if hair and label else label


def body(look: dict[str, Any], costume: bool = True) -> str:
    """The words of one approved look, in the card line's order and form; "" when nothing is left to say."""
    parts = dict(look.get("parts") or {})
    if look.get("faceHidden"):
        for field in FACE:
            parts.pop(field, None)
    if not costume:
        for field in (*COSTUME, HELD):
            parts.pop(field, None)
    if look.get(CLASSED):
        return "\n".join(line_ for line_ in (_identity(parts), "; ".join(_wearing(parts))) if line_)
    hair = ", ".join(_glossed(parts[f]) for f in ("hairColour", "hairStyle") if parts.get(f))
    # C4: the gender word first, next to the age ("female; age early 20s"); never a face word, so a hidden face keeps it.
    out = [parts[records.GENDER]] if parts.get(records.GENDER) else []
    out += [f"age {parts['apparentAge']}"] if parts.get("apparentAge") else []
    out += [f"hair {hair}"] if hair else []
    out += [f"{label} {parts[f]}" for f, label in (("eyes", "eyes"), ("face", "face"), ("skin", "skin"),
                                                   ("build", "build")) if parts.get(f)]
    out += [parts["marks"]] if parts.get("marks") else []  # PV12-F3: a phrase, never "marks …"
    return "; ".join(out + _wearing(parts))


def worn(look: dict[str, Any]) -> str:
    """The outfit an approved look says, in its own words; "" when it says none."""
    return str((look.get("parts") or {}).get("outfit") or "")


def _wearing(parts: dict[str, Any]) -> list[str]:
    """The costume clauses of a look's parts, in the card line's order: the outfit, the other accessories, each carried
    accessory, then a carried thing staging gave (PV12-F1)."""
    out = [f"wearing {parts['outfit']}"] if parts.get("outfit") else []
    # PV12-F1: a carried accessory is its own clause, after the others ("accessories a ring; carries a silver sword").
    held = carried(parts.get("accessories"))
    rest = without(parts["accessories"], held) if held else parts.get("accessories")
    out += [f"accessories {rest}"] if rest else []
    out += held
    out += [parts[HELD]] if parts.get(HELD) else []
    return out


# CC-5: the identity line's clauses, anchors first (``ANCHOR``'s order, the height left out), then the state anchors.
_IDENTITY_WORDS = ((records.GENDER, "{}"), ("hairColour", "hair colour {}"), ("eyes", "eyes {}"), ("face", "face {}"),
                   ("skin", "skin {}"), ("build", "build {}"), ("marks", "{}"), ("apparentAge", "age {}"),
                   ("hairStyle", "hairstyle {}"))


def _identity(parts: dict[str, Any]) -> str:
    """CC-5: a classed look's identity line: who the person is in every shot (anchors), then what holds for this age
    (state anchors). A mark is said as a phrase (PV12-F3); a hidden face's words are already gone."""
    return "; ".join(words.format(_glossed(parts[field]) if field in ("hairColour", "hairStyle") else parts[field])
                     for field, words in _IDENTITY_WORDS if parts.get(field))


def line(name: str, look: dict[str, Any], costume: bool = True) -> str:
    """One character's LOOK line from its approved look, in the card line's form; "" when nothing is left to say."""
    said = body(look, costume)
    return f"{name}: {said}." if said else ""


def _staged_forms(look: dict[str, Any]) -> list[dict[str, Any]]:
    """PV12-F1: the look, then the look with each subset of its first ``_MOST_FORMS`` carrying clauses left out."""
    parts = look.get("parts") or {}
    clauses = [(field, c) for field in CARRIED for c in carried(parts.get(field))][:_MOST_FORMS]
    forms = []
    for n in range(1 << len(clauses)):
        dropped = [clauses[i] for i in range(len(clauses)) if n >> i & 1]
        forms.append({**look, "parts": _dropped(parts, dropped)})
    return forms


def _said_in(block: str, words: str) -> bool:
    """``words`` end a line's look in ``block``, or are followed only by carrying clauses (PV12-F1's ``HELD``)."""
    if f": {words}." in block:
        return True
    start = f": {words}; "
    at = block.find(start)
    while at >= 0:
        rest = block[at + len(start):].split("\n", 1)[0]
        if rest.endswith(".") and all(_is_carried(piece) for piece in rest[:-1].split("; ")):
            return True
        at = block.find(start, at + 1)
    return False


def sent_ids(block: str | None, looks: dict[str, dict[str, Any]]) -> list[str]:
    """The IDs whose approved words are in ``block`` (with or without the costume, and, PV12-F1, as staging left them:
    a carried clause left out or one given), sorted."""
    if not block:
        return []
    return sorted(i for i, look in looks.items()
                  if any(b and _said_in(block, b) for form in _staged_forms(look) for b in (body(form, True),
                                                                                           body(form, False))))


# --- PV12-F1: a carried thing follows staging --------------------------------------------------------------------------


def _is_carried(piece: str) -> bool:
    words = piece.split()
    if words and words[0].lower() == "and":
        words = words[1:]
    return bool(words) and words[0].lower() in CARRY_WORDS


def carried(text: Any) -> list[str]:
    """The carrying clauses of an English outfit or accessories text, in order, as written: each piece that starts (at
    the text's beginning, or after a ``;`` or ``,``) with a carrying word, optionally after "and", up to the next ``;``
    or ``,``. ``"black cloak; carries a silver sword"`` gives ``["carries a silver sword"]``."""
    if not isinstance(text, str) or not text:
        return []
    return [piece.strip() for piece in _PIECES.split(text)[::2] if _is_carried(piece)]


def without(text: str, clauses: Any) -> str:
    """``text`` with the carrying clauses ``clauses`` (as ``carried`` gives them) left out, each with the separator
    before it (after it, for the first piece); everything else byte for byte. "" when nothing is left."""
    split = _PIECES.split(text)
    pieces, separators = split[::2], split[1::2]
    gone = set(clauses)
    kept = [(separators[i - 1] if i else "", piece) for i, piece in enumerate(pieces)
            if not (piece.strip() in gone and _is_carried(piece))]
    if not kept:
        return ""
    return kept[0][1] + "".join(separator + piece for separator, piece in kept[1:])


def _dropped(parts: dict[str, Any], dropped: list[tuple[str, str]]) -> dict[str, Any]:
    """``parts`` with the ``(field, clause)`` carrying clauses left out; a field left with nothing is removed."""
    out = dict(parts)
    for field in CARRIED:
        gone = [c for f, c in dropped if f == field]
        if gone:
            text = without(out[field], gone)
            if text:
                out[field] = text
            else:
                del out[field]
    return out


def names(clause: Any, prop_id: Any) -> bool:
    """Whether a carrying clause names a prop: it holds the last word of the prop's ID (``I_SILVER_SWORD``: "sword"),
    as a whole word, in any case, also with a plural ``s`` or ``es``. A last word of fewer than three letters, or not
    only letters, names nothing."""
    if not isinstance(clause, str) or not isinstance(prop_id, str):
        return False
    head = prop_id.rsplit("_", 1)[-1].lower()
    if len(head) < 3 or not head.isalpha():
        return False
    # Review F1R-3: a whole word, not part of a hyphenated one ("sword-belt" does not name a sword).
    return re.search(rf"(?<![-\w]){re.escape(head)}(?:s|es)?(?![-\w])", clause, re.IGNORECASE) is not None


def _id_words(prop_id: str) -> list[str]:
    """The words of a prop's script ID that can be told apart in a clause: every part of three or more letters after
    the leading kind (``I_WOODEN_SWORD``: "wooden", "sword")."""
    return [w.lower() for w in prop_id.split("_")[1:] if len(w) >= 3 and w.isalpha()]


def _resolve(clause: str, named: list[str]) -> list[str]:
    """Review F1R-1: the props a carrying clause names, told apart when it names several of one kind (``I_SILVER_SWORD``
    and ``I_WOODEN_SWORD`` both name "carries a silver sword" by its last word). Kept: the props all of whose ID words
    are in the clause. When that leaves none, the clause cannot be told apart, and ``[]`` is returned, so it is kept as
    written (today's behaviour) rather than taken from someone who may hold it."""
    if len(named) < 2:
        return named
    text = clause.lower()
    return [p for p in named
            if all(re.search(rf"(?<![-\w]){re.escape(w)}(?:s|es)?(?![-\w])", text) for w in _id_words(p))]


def _without_and(clause: str) -> str:
    """Review F1R-4: a clause given to someone else as their own ``HELD`` part, without the "and" that joined it to the
    previous piece of its first owner's text ("and holds a lantern": "holds a lantern")."""
    words = clause.split(maxsplit=1)
    return words[1] if len(words) == 2 and words[0].lower() == "and" else clause


def follow_staging(looks: dict[str, dict[str, Any]], *states: dict[str, Any],
                   give: bool = True) -> dict[str, dict[str, Any]]:
    """PV12-F1: the looks (by script ID, as ``looks_of`` gives them) as staging has them in ``states`` (walked states in
    the v1 shape: ``characters[id].holding``, ``props``). For each person every state knows, a carrying clause of the
    outfit or accessories that names a prop a state tracks stays only when the person holds every prop it names in
    every state; otherwise it is left out. With ``give``, a clause left out that names exactly one prop goes to the
    first other person (by ID) with a look who holds that prop in every state and whose look does not name it yet, as
    that look's ``HELD`` part. A look that nothing changes is returned as given; the given looks are never changed."""
    out = dict(looks or {})
    if not out or not states:
        return out
    tracked = sorted({p for state in states for p in (state.get("props") or {})})

    def known(script_id: str) -> bool:
        return all(script_id in (state.get("characters") or {}) for state in states)

    def holds(script_id: str, prop_id: str) -> bool:
        return all(prop_id in ((state.get("characters") or {}).get(script_id) or {}).get("holding") or []
                   for state in states)

    given: dict[str, list[tuple[str, str]]] = {}
    for script_id in sorted(out):
        if not known(script_id):
            continue
        parts = out[script_id].get("parts") or {}
        dropped: list[tuple[str, str]] = []
        for field in CARRIED:
            for clause in carried(parts.get(field)):
                named = _resolve(clause, [p for p in tracked if names(clause, p)])
                if not named or all(holds(script_id, p) for p in named):
                    continue
                dropped.append((field, clause))
                holder = next((other for other in sorted(out) if other != script_id and known(other)
                               and holds(other, named[0])), None) if len(named) == 1 else None
                if give and holder is not None:
                    given.setdefault(holder, []).append((named[0], _without_and(clause)))
        if dropped:
            out[script_id] = {**out[script_id], "parts": _dropped(parts, dropped)}
    for holder, items in given.items():
        parts = out[holder].get("parts") or {}
        own = [c for field in (*CARRIED, HELD) for c in carried(parts.get(field))]
        add: list[tuple[str, str]] = []
        for prop_id, clause in items:
            if not any(names(c, prop_id) for c in own) and all(p != prop_id for p, _ in add):
                add.append((prop_id, clause))
        if add:
            out[holder] = {**out[holder], "parts": {**parts, HELD: "; ".join(c for _, c in add)}}
    return out


def record(*, image_key: str | None = None, job_id: str | None = None, refused: str | None = None,
           sources: list[dict[str, Any]] | None = None, fallback: list[dict[str, Any]] | None = None,
           sent: list[str] | None = None) -> dict[str, Any]:
    """What a keyframe or clip records of its approved looks (``approvedLook``): every key of ``RECORD_KEYS``, lists not
    maps, so a merge write never keeps another draw's (C05-R-M1)."""
    return {"schema": SCHEMA, "imageKey": image_key, "jobId": job_id, "refused": refused, "language": LOOK_LANGUAGE,
            "looks": list(sources or []), "fallback": list(fallback or []), "sent": list(sent or [])}

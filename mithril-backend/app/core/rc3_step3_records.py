"""Step 3 M1 (S3-101): the shape of a Step 3 record and of its episode link. Pure: no I/O, and wired into nothing.

The Step 3 proposal (revision 3, 2026-11-22), sections 5.2, 5.4, 5.5, 5.9, 6.2, 8.3 and 9.1 to 9.3. Two documents:

- a **record** is what a person, a group or a prop *is*. It is shared: a series' episodes read the same one. Its versions
  and their approval are ``rc3_step3_versions``;
- an **episode link** is how one episode uses a record: the IDs its glossary and script know it by, the paragraphs where
  a state or a visibility rule applies, where an unnamed entry appears, and the owner's confirmation of a series record.

Rules, kept by these checks:
- **a story paragraph belongs to one episode's text** (confirmed by the owner's correction of Q13, 2026-11-22). A record
  never carries a list of where something applies. Its only paragraph is the one a quote was found in, which names its
  episode. The shape is closed at every level, and a paragraph, an episode and a fingerprint have one form, so such a
  list has no field to be in. (Words a person writes, a rule's hint for example, are only words.);
- every value is a fact (``rc3_step3_facts``), a visibility rule's statement too: a model never writes a design, a story
  fact has its quote. An alias is a word of the story, inside its own quote;
- a script ID stands for one record, and one state of it, in an episode. A second record that claims it is listed for
  the owner and never settled here;
- a picture is a card's (section 4.5): a record names the card that holds its sheet, and never the picture, so a redraw
  changes no record (section 9.3).

Not decided here: where a record is stored (Q13: the shape is the same under a series and under a project).

**Places (owner decision D-2, CD-81).** A place has no record in M1: its record stays in the Background Bible / M4. An
episode has a **place link** instead: the script IDs it knows one place by, under a stable place key (``plc_…``), each
with the name the glossary gave it, which is what identity matching reads and no fact. ``place_link_errors`` keeps its
shape; ``rc3_step3_resolver`` makes and matches place keys.

How the shape changes: a stored document keeps the ``schema`` it was written with, for good. A milestone that adds a
field adds a schema and its own set of fields; it never changes the set of this one. One exception, decided with C4
(2026-12-05): ``gender``, an optional fact where every fact may be absent (``IDENTITY``). A document without it is the
document it was, with the digest it had; only a document that holds one needs this code to be read.

Left out on purpose; each is added by the item that needs it: a corrected role (Q7); a reveal, a promoted member and
how prominent a group is (M11, and open choices of Q6 and Q12); a voice pointer (M12); a prop's owner, words, states and
place (M5); the version a sheet was drawn from (M2) and the face it was anchored to (M3).

Where this differs from the proposal's examples: ``recordKey`` for every kind (``characterKey``, ``itemKey``); a prop's
names like a person's; ``hairColour`` and ``hairStyle`` (a dot in a field name is a path to Firestore); a role's origin is
the glossary, which gives no quote; a rule's origin, evidence, writer and time are one fact, ``stated``; a sheet without
its picture; an alias with its writer and time.
"""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from collections.abc import Iterable
from typing import Any

from app.core import rc3_step3_facts as facts
from app.core.voice_bible import AGE_ORDER

RECORD_SCHEMA = "rc3.step3.record.v1"
LINK_SCHEMA = "rc3.step3.link.v1"
PLACE_LINK_SCHEMA = "rc3.step3.placeLink.v1"
PLACE_PREFIX = "plc_"  # a place key's, and nothing else's: record keys begin chr_, grp_ or itm_

PERSON, CREATURE, PLACEHOLDER, NARRATOR, GROUP, PROP = "person", "creature", "placeholder", "narrator", "group", "prop"
KINDS = (PERSON, CREATURE, PLACEHOLDER, NARRATOR, GROUP, PROP)
WITH_STATES = (PERSON, CREATURE, PLACEHOLDER)

ROLES = ("main", "supporting", "extra")
# The glossary says a role; it carries no quote, so it is never called a story fact.
ROLE_ORIGIN = "glossary"

AGE, OUTFIT, TRANSFORMATION, CONDITION = "age", "outfit", "transformation", "condition"
STATE_KINDS = (AGE, OUTFIT, TRANSFORMATION, CONDITION)
BY_IDS, BY_MOMENTS = "ids", "moments"
APPLIES_TO = (BY_IDS, BY_MOMENTS)

# Section 5.5. Any of them may be shared across a person's ages; which ones are by default is Q4 (M3).
APPEARANCE = ("apparentAge", "hairColour", "hairStyle", "eyes", "build", "outfit", "face", "skin")
APPEARANCE_LISTS = ("marks", "accessories")
# Coordinator decision C4 (2026-12-05): who a person is drawn as, so a look made from a record keeps the gender word a
# card line carried (C-12's C12-A10 / C12-D1). An optional fact like the others, shared or a state's own, approved the
# same way; its every text is one of ``GENDERS`` exactly, both languages, so a model is always sent one clear English
# word (``rc4_approved_look.body``). Kept out of ``APPEARANCE``: that set is section 5.5's, which the Store's bench and
# the page's readiness count.
GENDER = "gender"
GENDERS = ({"ko": "여성", "en": "female"}, {"ko": "남성", "en": "male"})
# World builder (W6, coordinator decision 2026-12-10): a person's height, an optional fact like gender, shared or a
# state's own. Every text is "<n> cm" in both languages (``HEIGHT_TEXT``), so the world reads one number; a state that
# changes a person's size (a ``transformation``) overrides it for the moments it applies to. Never estimated from words.
HEIGHT = "height"
HEIGHT_TEXT = re.compile(r"[1-9][0-9]{0,2}(\.[0-9])? cm")
IDENTITY = (GENDER, HEIGHT)
BEHAVIOUR = ("personality", "speech")
GROUP_LOOK = ("who", "dress")
PROP_LOOK = ("kind", "colour", "material", "sizeClass")
PROP_LOOK_LISTS = ("marks",)

RULE_WHAT = ("face", "figure")
RULE_SHOWN = ("hidden", "silhouette", "part")
RULE_SCOPES = (BY_MOMENTS, "until_reveal", "always")

ID_FROM = ("glossary", "script", "step3")

# The link's own fields: on a record they are refused by name.
EPISODE_FIELDS = frozenset({"ids", "stateMoments", "visibilityMoments", "appearsIn", "seriesRecord"})

_NAMES = frozenset({"display", "aliases"})
_STATE = frozenset({"stateKey", "kind", "label", "ageCategory", "modifies", "appearance", "appliesTo", "sheet"})
_RULE = frozenset({"ruleKey", "what", "shown", "part", "scope", "how", "stated"})
_ALIAS = frozenset({"text", "evidence", "by", "at"})
_COMMON = ("schema", "recordKey", "kind", "names")
_FIELDS: dict[str, frozenset[str]] = {
    **dict.fromkeys(WITH_STATES, frozenset(
        {*_COMMON, "role", "shared", "visualReference", "states", "behaviour", "visibility"})),
    NARRATOR: frozenset(_COMMON),
    GROUP: frozenset({*_COMMON, "look", "size"}),
    PROP: frozenset({*_COMMON, "look", "sheet"}),
}
_LINK = frozenset({"schema", "recordKey", *EPISODE_FIELDS})
_PLACE_LINK = frozenset({"schema", "placeKey", "ids"})
_PLACE_ID = frozenset({"id", "name", "from", "by"})
PLACE_FROM = ("glossary", "script")

# A key is a document's name and a map's key in Firestore: a plain word, and not one of its reserved ``__names__``.
_KEY = re.compile(r"(?!__.*__$)[A-Za-z][A-Za-z0-9_]{0,79}")


class RecordError(ValueError):
    """A refused change. ``code`` names the rule."""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code


# --- a new record and a new link -----------------------------------------------------------------


def new_record(kind: str, key: str, display: dict[str, str]) -> dict[str, Any]:
    """An empty record of a kind, with the name the story gives it."""
    if kind not in KINDS:
        raise RecordError("KIND", f"unknown kind {kind!r}")
    record: dict[str, Any] = {"schema": RECORD_SCHEMA, "recordKey": key, "kind": kind,
                              "names": {"display": dict(display) if isinstance(display, dict) else display,
                                        "aliases": []}}
    if kind in WITH_STATES:
        record.update(role=None, shared={}, visualReference=None, states=[],
                      behaviour={name: [] for name in BEHAVIOUR}, visibility=[])
    elif kind == GROUP:
        record.update(look={}, size=None)
    elif kind == PROP:
        record.update(look={}, sheet=None)
    found = record_errors(record)
    if found:
        raise RecordError("SHAPE", ", ".join(found))
    return record


def alias(text: Any, *, quote: Any, paragraph: Any, episode: Any, paragraphs: list[dict[str, str]], by: str,
          at: str) -> dict[str, Any]:
    """A word the story calls someone by, with the quote it stands in. The quote is checked as a fact's is."""
    if not facts.filled(text):
        raise RecordError("ALIAS", "an alias is a word")
    stated = facts.source({"ko": text}, quote=quote, paragraph=paragraph, episode=episode, paragraphs=paragraphs, by=by,
                          at=at)
    made = {"text": stated["text"]["ko"], "evidence": stated["evidence"], "by": by, "at": at}
    if not _alias_ok(made):
        raise RecordError("ALIAS", "an alias is a word of the story, in a quote that is found there")
    return made


def new_link(key: str) -> dict[str, Any]:
    """An episode link that says nothing yet."""
    if not _is_key(key):
        raise RecordError("SHAPE", "KEY:$.recordKey")
    return {"schema": LINK_SCHEMA, "recordKey": key, "ids": [], "stateMoments": {}, "visibilityMoments": {},
            "appearsIn": [], "seriesRecord": None}


def new_place_link(key: str) -> dict[str, Any]:
    """A place's episode link that holds no ID yet (D-2)."""
    if not _is_place_key(key):
        raise RecordError("SHAPE", "KEY:$.placeKey")
    return {"schema": PLACE_LINK_SCHEMA, "placeKey": key, "ids": []}


# --- small checks --------------------------------------------------------------------------------


def _alias_ok(entry: Any) -> bool:
    return (isinstance(entry, dict) and set(entry) == _ALIAS and facts.filled(entry["text"])
            and facts.is_evidence(entry["evidence"]) and facts.plain(entry["text"]) in facts.plain(entry["evidence"]["quote"])
            and facts.writer_kind(entry["by"]) in (facts.OWNER, facts.MODEL) and facts.is_time(entry["at"]))


def _is_key(value: Any) -> bool:
    return isinstance(value, str) and _KEY.fullmatch(value) is not None


def _is_place_key(value: Any) -> bool:
    return _is_key(value) and value.startswith(PLACE_PREFIX) and len(value) > len(PLACE_PREFIX)


def _composed(value: Any) -> bool:
    """A word as the resolver stores one: something shown, composed (NFC), with no space at either end."""
    return facts.filled(value) and value == unicodedata.normalize("NFC", value.strip())


def _closed(value: Any, keys: frozenset[str], at: str, out: list[str]) -> bool:
    """Whether ``value`` is an object with exactly ``keys``; what is not is reported."""
    if not isinstance(value, dict):
        out.append(f"NOT_AN_OBJECT:{at}")
        return False
    out.extend(f"MISSING:{at}.{key}" for key in sorted(keys - set(value)))
    for key in sorted((k for k in value if k not in keys), key=str):
        out.append(f"{'EPISODE_ONLY' if key in EPISODE_FIELDS else 'FIELDS'}:{at}.{key}")
    return set(value) == keys


def _listed(value: Any, at: str, out: list[str]) -> list[Any]:
    if isinstance(value, list):
        return value
    out.append(f"NOT_A_LIST:{at}")
    return []


def _fact_errors(fact: Any, at: str) -> list[str]:
    return [f"{code}:{at}" for code in facts.errors(fact)]


def _fact_fields(value: Any, single: tuple[str, ...], several: tuple[str, ...], at: str, out: list[str]) -> None:
    """An object of facts. A field nobody stated may be absent; a field that is not one of these may not be there."""
    if not isinstance(value, dict):
        out.append(f"NOT_AN_OBJECT:{at}")
        return
    for key in sorted(value, key=str):
        if key in single:
            out.extend(_fact_errors(value[key], f"{at}.{key}"))
        elif key in several:
            for i, fact in enumerate(_listed(value[key], f"{at}.{key}", out)):
                out.extend(_fact_errors(fact, f"{at}.{key}[{i}]"))
        else:
            out.append(f"{'EPISODE_ONLY' if key in EPISODE_FIELDS else 'FIELDS'}:{at}.{key}")


def _gender_errors(holder: Any, at: str, out: list[str]) -> None:
    """C4: every text a gender fact holds (its own, an override's, each of ``others``) is one of ``GENDERS`` exactly. A
    fact that is broken otherwise is reported as such already (``_fact_fields``)."""
    if not isinstance(holder, dict) or facts.errors(holder.get(GENDER)):  # absent is no fact: nothing to check
        return
    fact = holder[GENDER]
    texts = [fact["text"], *([fact["override"]["text"]] if fact["override"] else []),
             *(other["value"]["text"] for other in fact["others"])]
    if any(text is not None and text not in GENDERS for text in texts):
        out.append(f"GENDER:{at}.{GENDER}")


def _height_errors(holder: Any, at: str, out: list[str]) -> None:
    """W6: every text a height fact holds is "<n> cm", the same in every language."""
    if not isinstance(holder, dict) or facts.errors(holder.get(HEIGHT)):  # absent is no fact: nothing to check
        return
    fact = holder[HEIGHT]
    texts = [fact["text"], *([fact["override"]["text"]] if fact["override"] else []),
             *(other["value"]["text"] for other in fact["others"])]
    for text in texts:
        if text is None:
            continue
        values = set(text.values()) if isinstance(text, dict) else {None}
        if len(values) != 1 or not all(isinstance(v, str) and HEIGHT_TEXT.fullmatch(v) for v in values):
            out.append(f"HEIGHT:{at}.{HEIGHT}")
            return


def height_metres(text: Any) -> float | None:
    """A height fact's text as metres, or None."""
    value = next(iter(text.values()), None) if isinstance(text, dict) else text
    if not isinstance(value, str) or not HEIGHT_TEXT.fullmatch(value):
        return None
    return float(value[:-3]) / 100


def _unique(keys: list[Any], at: str, out: list[str]) -> None:
    """Each key once. Keys that are no keys are reported where they stand."""
    known = [k for k in keys if _is_key(k)]
    out.extend(f"TWICE:{at}.{key}" for key in sorted({k for k in known if known.count(k) > 1}))


def _sheet_errors(sheet: Any, at: str, out: list[str]) -> None:
    """The card that holds the picture, when there is one."""
    if sheet is not None and _closed(sheet, frozenset({"cardId"}), at, out) and not facts.filled(sheet["cardId"]):
        out.append(f"CARD:{at}.cardId")


# --- a record ------------------------------------------------------------------------------------


def _name_errors(names: Any, at: str, out: list[str]) -> None:
    if not _closed(names, _NAMES, at, out):
        return
    if not facts.is_text(names["display"]):
        out.append(f"TEXT:{at}.display")
    aliases = _listed(names["aliases"], f"{at}.aliases", out)
    out.extend(f"ALIAS:{at}.aliases[{i}]" for i, entry in enumerate(aliases) if not _alias_ok(entry))
    words = [facts.plain(entry["text"]) for entry in aliases if _alias_ok(entry)]
    out.extend(f"TWICE:{at}.aliases.{word}" for word in sorted({w for w in words if words.count(w) > 1}))


def _state_errors(states: list[Any], at: str, out: list[str]) -> None:
    ages = {s["stateKey"] for s in states
            if isinstance(s, dict) and s.get("kind") == AGE and _is_key(s.get("stateKey"))}
    for i, state in enumerate(states):
        here = f"{at}[{i}]"
        if not _closed(state, _STATE, here, out):
            continue
        if not _is_key(state["stateKey"]):
            out.append(f"KEY:{here}.stateKey")
        if state["kind"] not in STATE_KINDS:
            out.append(f"STATE_KIND:{here}.kind")
        if not facts.is_text(state["label"]):
            out.append(f"TEXT:{here}.label")
        if state["appliesTo"] not in APPLIES_TO:
            out.append(f"APPLIES_TO:{here}.appliesTo")
        if state["kind"] == AGE:
            # The glossary's age categories; a glossary that states none leaves it open.
            if state["ageCategory"] is not None and state["ageCategory"] not in AGE_ORDER:
                out.append(f"AGE_CATEGORY:{here}.ageCategory")
            if state["modifies"] is not None:
                out.append(f"MODIFIES:{here}.modifies")
            if state["appliesTo"] == BY_MOMENTS:
                out.append(f"APPLIES_TO:{here}.appliesTo")
        else:
            if state["ageCategory"] is not None:
                out.append(f"AGE_CATEGORY:{here}.ageCategory")
            if not _is_key(state["modifies"]) or state["modifies"] not in ages:
                out.append(f"MODIFIES:{here}.modifies")
        _fact_fields(state["appearance"], (*APPEARANCE, *IDENTITY), APPEARANCE_LISTS, f"{here}.appearance", out)
        _gender_errors(state["appearance"], f"{here}.appearance", out)
        _height_errors(state["appearance"], f"{here}.appearance", out)
        _sheet_errors(state["sheet"], f"{here}.sheet", out)


def _rule_errors(rules: list[Any], at: str, out: list[str]) -> None:
    for i, rule in enumerate(rules):
        here = f"{at}[{i}]"
        if not _closed(rule, _RULE, here, out):
            continue
        if not _is_key(rule["ruleKey"]):
            out.append(f"KEY:{here}.ruleKey")
        for key, allowed in (("what", RULE_WHAT), ("shown", RULE_SHOWN), ("scope", RULE_SCOPES)):
            if rule[key] not in allowed:
                out.append(f"RULE:{here}.{key}")
        # What may be seen is said only where a part is.
        if facts.filled(rule["part"]) != (rule["shown"] == "part") or not (
                rule["part"] is None or facts.filled(rule["part"])):
            out.append(f"RULE:{here}.part")
        if rule["how"] is not None and not facts.filled(rule["how"]):
            out.append(f"RULE:{here}.how")
        # A rule is stated, decided or proposed as any fact is. One that was rejected is not known again.
        out.extend(_fact_errors(rule["stated"], f"{here}.stated"))


def record_errors(record: Any) -> list[str]:
    """What is wrong with a shared record, each as ``CODE:$.path``, or []. Never raises, whatever it is given."""
    if not isinstance(record, dict):
        return ["NOT_AN_OBJECT:$"]
    kind = record.get("kind")
    if record.get("schema") != RECORD_SCHEMA:
        return ["SCHEMA:$.schema"]
    if kind not in KINDS:
        return ["KIND:$.kind"]
    out: list[str] = []
    if not _closed(record, _FIELDS[kind], "$", out):
        return out
    if not _is_key(record["recordKey"]):
        out.append("KEY:$.recordKey")
    _name_errors(record["names"], "$.names", out)
    if kind in WITH_STATES:
        role = record["role"]
        if role is not None and _closed(role, frozenset({"value", "origin"}), "$.role", out) and (
                role["value"] not in ROLES or role["origin"] != ROLE_ORIGIN):
            out.append("ROLE:$.role")
        _fact_fields(record["shared"], (*APPEARANCE, *IDENTITY), APPEARANCE_LISTS, "$.shared", out)
        _gender_errors(record["shared"], "$.shared", out)
        _height_errors(record["shared"], "$.shared", out)
        states = _listed(record["states"], "$.states", out)
        _state_errors(states, "$.states", out)
        keys = [s.get("stateKey") for s in states if isinstance(s, dict)]
        _unique(keys, "$.states", out)
        if record["visualReference"] is not None and record["visualReference"] not in keys:
            out.append("STATE_UNKNOWN:$.visualReference")
        if _closed(record["behaviour"], frozenset(BEHAVIOUR), "$.behaviour", out):
            _fact_fields(record["behaviour"], (), BEHAVIOUR, "$.behaviour", out)
        rules = _listed(record["visibility"], "$.visibility", out)
        _rule_errors(rules, "$.visibility", out)
        _unique([r.get("ruleKey") for r in rules if isinstance(r, dict)], "$.visibility", out)
    elif kind == GROUP:
        _fact_fields(record["look"], GROUP_LOOK, (), "$.look", out)
        if record["size"] is not None:
            out.extend(_fact_errors(record["size"], "$.size"))
    elif kind == PROP:
        _fact_fields(record["look"], PROP_LOOK, PROP_LOOK_LISTS, "$.look", out)
        _sheet_errors(record["sheet"], "$.sheet", out)
    return out


# --- an episode link -----------------------------------------------------------------------------


def _moment_errors(moments: Any, at: str, out: list[str]) -> None:
    """Paragraphs of this link's episode, each with its fingerprint."""
    seen: list[int] = []
    for i, moment in enumerate(_listed(moments, at, out)):
        here = f"{at}[{i}]"
        if not _closed(moment, frozenset({"paragraph", "fingerprint"}), here, out):
            continue
        if not isinstance(moment["paragraph"], str) or not facts.PARAGRAPH.fullmatch(moment["paragraph"]):
            out.append(f"PARAGRAPH:{here}.paragraph")
        else:
            seen.append(int(moment["paragraph"][1:]))  # P0001 and P00001 are one paragraph
        if not isinstance(moment["fingerprint"], str) or not facts.FINGERPRINT.fullmatch(moment["fingerprint"]):
            out.append(f"FINGERPRINT:{here}.fingerprint")
    out.extend(f"TWICE:{at}.{number}" for number in sorted({n for n in seen if seen.count(n) > 1}))


def _moments_by_key(value: Any, allowed: set[str], at: str, out: list[str]) -> None:
    if not isinstance(value, dict):
        out.append(f"NOT_AN_OBJECT:{at}")
        return
    for key in sorted(value, key=str):
        if key not in allowed:
            out.append(f"NOT_BY_MOMENTS:{at}.{key}")
        _moment_errors(value[key], f"{at}.{key}", out)


def is_confirmation(value: Any) -> bool:
    """The owner's confirmation of one version of a series record. Whether that version exists and was approved is
    ``rc3_step3_versions``'s to say."""
    return (isinstance(value, dict) and set(value) == {"confirmedVersion", "by", "at"}
            and type(value["confirmedVersion"]) is int and 0 < value["confirmedVersion"] < 2**31
            and facts.writer_kind(value["by"]) == facts.OWNER and facts.is_time(value["at"]))


def link_errors(link: Any, record: dict[str, Any], *, from_series: bool) -> list[str]:
    """What is wrong with an episode's link to ``record`` (a valid one), each as ``CODE:$.path``, or []. Never raises,
    whatever link it is given. ``from_series``: the record is the series' and not this project's own.

    ``record`` is the record as it stands now (``rc3_step3_versions.current``): an ID can stand for a state whose look
    is not approved yet."""
    out: list[str] = []
    if not _closed(link, _LINK, "$", out):
        return out
    if link["schema"] != LINK_SCHEMA:
        out.append("SCHEMA:$.schema")
    if link["recordKey"] != record["recordKey"]:
        out.append("KEY:$.recordKey")
    states = {s["stateKey"]: s for s in record.get("states") or []}
    rules = {r["ruleKey"]: r for r in record.get("visibility") or []}
    ids: list[str] = []
    made_here = False
    for i, entry in enumerate(_listed(link["ids"], "$.ids", out)):
        here = f"$.ids[{i}]"
        if not _closed(entry, frozenset({"id", "stateKey", "from", "by"}), here, out):
            continue
        if not facts.filled(entry["id"]) or entry["id"] != unicodedata.normalize("NFC", entry["id"].strip()):
            out.append(f"ID:{here}.id")
        else:
            ids.append(entry["id"])
        # An ID of a person stands for one of their states; a group, a prop and a narrator have none.
        known = isinstance(entry["stateKey"], str) and entry["stateKey"] in states
        if (record["kind"] in WITH_STATES and not known) or (
                record["kind"] not in WITH_STATES and entry["stateKey"] is not None):
            out.append(f"STATE_UNKNOWN:{here}.stateKey")
        elif known and states[entry["stateKey"]]["appliesTo"] != BY_IDS:
            out.append(f"STATE_BY_MOMENTS:{here}.stateKey")  # its paragraphs say where it applies, not an ID
        made_here = made_here or entry["from"] == "step3"
        if entry["from"] not in ID_FROM:
            out.append(f"ID_FROM:{here}.from")
        # The resolver (code) or the owner: a model never says who an ID is.
        if facts.writer_kind(entry["by"]) not in (facts.SCRIPT, facts.OWNER):
            out.append(f"WRITER:{here}.by")
    out.extend(f"TWICE:$.ids.{key}" for key in sorted({k for k in ids if ids.count(k) > 1}))
    _moments_by_key(link["stateMoments"], {k for k, s in states.items() if s["appliesTo"] == BY_MOMENTS},
                    "$.stateMoments", out)
    _moments_by_key(link["visibilityMoments"], {k for k, r in rules.items() if r["scope"] == BY_MOMENTS},
                    "$.visibilityMoments", out)
    _moment_errors(link["appearsIn"], "$.appearsIn", out)
    # Where someone the script names appears is read from the script (section 5.11).
    if link["appearsIn"] and record["kind"] not in (PLACEHOLDER, GROUP) and not made_here:
        out.append("NAMED_BY_SCRIPT:$.appearsIn")
    confirmation = link["seriesRecord"]
    if confirmation is not None and (not from_series or not is_confirmation(confirmation)):
        out.append("SERIES_RECORD:$.seriesRecord")
    return out


def place_link_errors(link: Any) -> list[str]:
    """What is wrong with an episode's link to a place (D-2), each as ``CODE:$.path``, or []. Never raises. Closed at every
    level: its key, and each ID once with the name the run gave it, where it came from and who linked it (code or the
    owner, never a model). No fact, no paragraph and no record: the place's record is the Background Bible's (M4)."""
    out: list[str] = []
    if not _closed(link, _PLACE_LINK, "$", out):
        return out
    if link["schema"] != PLACE_LINK_SCHEMA:
        out.append("SCHEMA:$.schema")
    if not _is_place_key(link["placeKey"]):
        out.append("KEY:$.placeKey")
    ids: list[str] = []
    for i, entry in enumerate(_listed(link["ids"], "$.ids", out)):
        here = f"$.ids[{i}]"
        if not _closed(entry, _PLACE_ID, here, out):
            continue
        if _composed(entry["id"]):
            ids.append(entry["id"])
        else:
            out.append(f"ID:{here}.id")
        if not _composed(entry["name"]):
            out.append(f"NAME:{here}.name")
        if entry["from"] not in PLACE_FROM:
            out.append(f"ID_FROM:{here}.from")
        if facts.writer_kind(entry["by"]) not in (facts.SCRIPT, facts.OWNER):
            out.append(f"WRITER:{here}.by")
    out.extend(f"TWICE:$.ids.{key}" for key in sorted({k for k in ids if ids.count(k) > 1}))
    return out


def id_conflicts(links: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """IDs that more than one record claims in one episode's ``links``: ``[{id, recordKeys}]``, never settled here.
    Today the first card to claim an ID wins silently (audit R-01)."""
    claims: dict[str, set[str]] = defaultdict(set)
    for link in links:
        for entry in link["ids"]:
            claims[entry["id"]].add(link["recordKey"])
    return [{"id": script_id, "recordKeys": sorted(keys)} for script_id, keys in sorted(claims.items())
            if len(keys) > 1]

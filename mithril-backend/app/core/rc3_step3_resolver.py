"""Step 3 M1 (S3-102, part a): stable keys, and which record an episode's IDs stand for. Pure: no I/O, wired into nothing.

The Step 3 proposal (revision 3, 2026-11-22), sections 5.12, 9.1 and 11.11. Every ID is written fresh by a model, so a
run of Step 1 or 2 can call the same person by another ID. ``resolve`` reads one run's entries against the records this
episode already uses, and says for each ID:

- ``held``: the episode knew this ID, and nothing contradicts it;
- ``attached``: a new ID whose name is exactly one record's and whose age category is exactly one of its states' (a prop:
  the name), or one that an earlier answer of the owner settles without a doubt;
- ``questions``: everything else. It never matches on a loose name and never settles a doubt;
- ``new``: a named entry that nothing here, in the run itself, or in the series could be the same as, so there is
  nothing to ask.

What this never does: change a record, take an ID away from one, or match across episodes. A record of the series that
this episode does not use yet is only offered in a question.

``answer`` applies the owner's answer to a question, or to some of its IDs: links to write, a new record or new states
where the answer asks for them, and entries for the answer log. It works on the episode it is given: two answers made
from one reading of it, or one answer sent twice, must be resolved again in between (the store's work, M1-6).

The next run reads the log. An ID the owner answered about is not asked again while the run says the same of it (its
type, name and age; a run that states less says nothing new). An answer also counts for another ID of the same name and
age, unless that name only says what someone is, another record or another state could be meant as well, or the answers
differ.

Cases the proposal does not cover are asked rather than matched: the same ID under another name, age category or type
(plan decision D-3), and a name that only says what someone is ("엄마"), which the series registry does not join either.

**Places** (owner decision D-2, CD-81) get no record here: they are still listed in ``skipped`` (M1-5 reads it, D-2
condition 4). They get a stable key (``place_key``) and a per-episode link instead, and ``places`` (the episode's place
links) are matched by the same rules where they apply: the same ID, then the same name, otherwise a question. A place
has no age, no state and, in this slice, no answer of the owner. The report's ``places`` says, for the run's places,
what is ``held``, ``attached``, ``new`` and asked (``questions``). One ID never stands for a person or a prop and a
place: an ID one of them holds is asked when the run types it as the other (``SAME_ID_OTHER_TYPE``).
"""

from __future__ import annotations

import copy
import hashlib
import itertools
import unicodedata
from collections import defaultdict
from collections.abc import Iterable
from typing import Any

from app.core import rc3_step3_facts as facts
from app.core import rc3_step3_records as records
from app.core.character_registry import is_generic_role_name, name_key
from app.core.rc3_step3_records import RecordError
from app.core.voice_bible import AGE_ORDER, AGE_WORDS

RESOLVER = "script:resolver"
CHARACTER, ITEM, PLACE = "CHARACTER", "ITEM", "LOCATION"
# The record kinds an entry of a type can be. A group and a narrator are never made from a glossary.
KINDS_OF: dict[str, tuple[str, ...]] = {CHARACTER: records.WITH_STATES, ITEM: (records.PROP,)}
NEW_KIND = {CHARACTER: records.PERSON, ITEM: records.PROP}
_PREFIX = {records.PERSON: "chr", records.CREATURE: "chr", records.PLACEHOLDER: "chr", records.NARRATOR: "chr",
           records.GROUP: "grp", records.PROP: "itm"}

# Why an ID is a question.
NO_MATCH = "NO_MATCH"
ID_TWICE = "ID_TWICE"  # two entries of this run carry the ID
ID_CONFLICT = "ID_CONFLICT"  # two records of this episode hold the ID
OTHER_TYPE, OTHER_NAME, OTHER_AGE = "SAME_ID_OTHER_TYPE", "SAME_ID_OTHER_NAME", "SAME_ID_OTHER_AGE"  # D-3
SEVERAL_RECORDS, SEVERAL_ENTRIES, SEVERAL_IDS = "SEVERAL_RECORDS", "SEVERAL_ENTRIES", "SEVERAL_IDS"
SEVERAL_STATES, STATE_TAKEN, SIBLING_ELSEWHERE = "SEVERAL_STATES", "STATE_TAKEN", "SIBLING_ELSEWHERE"
AGE_UNKNOWN, AGE_NO_STATE, GENERIC_NAME = "AGE_UNKNOWN", "AGE_NO_STATE", "GENERIC_NAME"
DECLINED, FROM_SERIES = "DECLINED", "FROM_SERIES"
STATE_GONE, NAME_UNKNOWN = "STATE_GONE", "NAME_UNKNOWN"

# Why a record is offered as an answer.
BY_ID, BY_ANSWER, BY_NAME, BY_ALIAS, BY_ENTRY, BY_SERIES = (
    "same_id", "answered", "same_name", "alias", "same_entry", "from_series")

SAME, NEW, NOT_SAME = "same", "new", "not_same"
ANSWERS = (SAME, NEW, NOT_SAME)
_ANSWER_KEYS = frozenset({"id", "name", "type", "ageCategory", "answer", "recordKey", "stateKey", "by", "at"})

GROUPED_APART, GROUPED_TOGETHER = "GROUPED_APART", "GROUPED_TOGETHER"

Known = dict[str, Any]  # {"record", "link"}: a record this episode uses, and its link


# --- stable keys ---------------------------------------------------------------------------------


def _hashed(taken: Iterable[str], prefix: str, length: int, *parts: str) -> str:
    used = set(taken)
    n = 0
    while True:
        try:
            digest = hashlib.sha1("\x1f".join((*parts, str(n))).encode("utf-8")).hexdigest()
        except (UnicodeEncodeError, TypeError) as err:
            raise RecordError("KEY", "an ID that cannot be stored") from err
        key = f"{prefix}_{digest[:length]}"
        if key not in used:
            return key
        n += 1


def record_key(kind: str, project_id: str, first_id: str, taken: Iterable[str]) -> str:
    """The key of a new record: made once, from the project and the ID it was first known by, and different from every
    key in ``taken`` (every key ever used, so a key is never used again). Two saves that make a record from the same
    first ID at the same moment make the same key, so the second one's create fails instead of making a twin."""
    if kind not in _PREFIX:
        raise RecordError("KIND", f"unknown kind {kind!r}")
    return _hashed(taken, _PREFIX[kind], 12, kind, project_id, first_id)


def place_key(project_id: str, first_id: str, taken: Iterable[str]) -> str:
    """D-2: the key of a new place, made as a record's is (``record_key``): once, from the project, the kind and the ID it
    was first known by, and different from every key in ``taken``. A place has no record: the key names its link, and
    whatever later joins rooms to places (a room record's ``placeIds``)."""
    return _hashed(taken, records.PLACE_PREFIX[:-1], 12, "place", project_id, first_id)


def state_key(record_key_: str, first_id: str, taken: Iterable[str]) -> str:
    """The key of a new state of one record, made as a record's is: from the record and the ID it was first known by.
    It says nothing about the state, so a corrected age never makes it wrong. ``taken``: every state key ever used for
    this record, a discarded version's too, so that an ID that stood for a state that is gone never stands for another."""
    return _hashed(taken, "st", 8, record_key_, first_id)


# --- what a run calls its entries ----------------------------------------------------------------


def _age(type_: str, value: Any) -> str | None:
    """A person's life stage, where the glossary states one it knows."""
    return value if type_ == CHARACTER and value in AGE_ORDER else None


def _word(value: Any) -> str:
    """A glossary's word, as it is compared and stored. What is no word, or shows nothing, is none."""
    text = unicodedata.normalize("NFC", value.strip()) if isinstance(value, str) else ""
    return text if facts.filled(text) else ""


def entries(glossary: Any, script_ids: Iterable[dict[str, Any]] = ()) -> list[dict[str, Any]]:
    """One run's entries: ``[{name, type, role, from, ids: [{id, ageCategory}]}]``.

    Each glossary entity is one entry; its variants are its IDs, an ID listed twice once (with no age when the two
    disagree). ``script_ids`` (``{id, type, name}``) are the IDs the script uses that the glossary does not list (audit
    C-03); each is an entry of its own, with no age."""
    out: list[dict[str, Any]] = []
    listed: set[str] = set()
    for entity in glossary if isinstance(glossary, list) else []:
        if not isinstance(entity, dict):
            continue
        type_ = _word(entity.get("type")).upper()
        variants = entity.get("variants")
        ages: dict[str, set[str | None]] = defaultdict(set)
        for v in variants if isinstance(variants, list) else []:
            script_id = _word(v.get("id")) if isinstance(v, dict) else ""
            if script_id:
                ages[script_id].add(_age(type_, v.get("ageCategory")))
        if not ages:
            continue
        role = entity.get("role") if type_ == CHARACTER and entity.get("role") in records.ROLES else None
        ids = [{"id": i, "ageCategory": next(iter(a)) if len(a) == 1 else None} for i, a in ages.items()]
        listed |= set(ages)
        out.append({"name": _word(entity.get("name")), "type": type_, "role": role, "from": "glossary", "ids": ids})
    for used in script_ids:
        script_id = _word(used.get("id")) if isinstance(used, dict) else ""
        if script_id and script_id not in listed:
            listed.add(script_id)
            out.append({"name": _word(used.get("name")), "type": _word(used.get("type")).upper(), "role": None,
                        "from": "script", "ids": [{"id": script_id, "ageCategory": None}]})
    return out


# --- the answer log ------------------------------------------------------------------------------


def answer_errors(entry: Any) -> list[str]:
    """What is wrong with one entry of the answer log, or []. Never raises."""
    if not isinstance(entry, dict) or set(entry) != _ANSWER_KEYS:
        return ["FIELDS"]
    out = [f"TEXT:{k}" for k in ("id", "recordKey") if not facts.filled(entry[k])]
    if not facts.is_time(entry["at"]):
        out.append("AT")
    if not isinstance(entry["name"], str):
        out.append("TEXT:name")
    if not isinstance(entry["type"], str) or entry["type"] not in KINDS_OF:
        out.append("TYPE")
    if entry["ageCategory"] is not None and (entry["ageCategory"] not in AGE_ORDER or entry["type"] != CHARACTER):
        out.append("AGE_CATEGORY")
    if entry["answer"] not in ANSWERS:
        out.append("ANSWER")
    # A state is the record's, whatever type the run took the ID for.
    if entry["stateKey"] is not None and (not facts.filled(entry["stateKey"]) or entry["answer"] == NOT_SAME):
        out.append("STATE")
    if facts.writer_kind(entry["by"]) != facts.OWNER:
        out.append("BY_PERSON")
    return out


class _Log:
    """The owner's answers. About an ID, the last one wins. About a name and age, every ID's last answer is heard, and
    answers that differ settle nothing. Names are read and asked for as ``name_key`` writes them."""

    def __init__(self, answers: Iterable[dict[str, Any]]):
        said = list(answers)
        for n, entry in enumerate(said):
            if found := answer_errors(entry):
                raise RecordError("LOG", f"entry {n} of the answer log: {', '.join(found)}")
        last = {a["id"]: a["recordKey"] for a in said if a["answer"] != NOT_SAME}
        # (id, record) -> (type, name, age) it was confirmed under -> state; and what it was refused under
        self._confirmed: dict[tuple[str, str], dict[tuple, str | None]] = defaultdict(dict)
        self._refused: dict[tuple[str, str], set[tuple]] = defaultdict(set)
        for a in said:
            at, under = (a["id"], a["recordKey"]), (a["type"], name_key(a["name"]), a["ageCategory"])
            if a["answer"] == NOT_SAME:
                self._confirmed.pop(at, None)
                self._refused[at].add(under)
            elif last[a["id"]] == a["recordKey"]:  # else the owner said later that this ID is another record
                self._refused.pop(at, None)
                self._confirmed[at][under] = a["stateKey"]

    def settled(self, script_id: str, key: str, state: str | None, entry: dict[str, Any], age: str | None) -> bool:
        """Whether the owner confirmed this ID as this state, under what the run says of it. A run that states less says
        nothing new; the type of an ID only the script uses is a guess, and says nothing."""
        name, types = name_key(entry["name"]), (entry["type"],) if entry["from"] == "glossary" else tuple(KINDS_OF)
        return any(t in types and name in (n, "") and age in (a, None) and said == state
                   for (t, n, a), said in self._confirmed.get((script_id, key), {}).items())

    def accepted(self, type_: str, name: str, age: str | None) -> list[tuple[str, str | None]]:
        """The records, and states, that IDs of this name and age were said to be."""
        found = {(key, under[type_, name, age]): None for (_, key), under in self._confirmed.items()
                 if name and (type_, name, age) in under}
        return list(found)

    def refused(self, script_id: str, name: str, age: str | None) -> set[str]:
        """The records this ID was said not to be, under this name and age. A run that states less says nothing new."""
        return {key for (i, key), under in self._refused.items()
                if i == script_id and any(name in (n, "") and age in (a, None) for _, n, a in under)}

    def ever_refused(self, script_id: str) -> set[str]:
        """The records this ID was said not to be, under whatever name and age, and not confirmed as since."""
        return {key for i, key in self._refused if i == script_id}

    def refused_as(self, type_: str, name: str, age: str | None) -> set[str]:
        """The records some ID of this name and age was said not to be."""
        return {key for (_, key), under in self._refused.items() if name and (type_, name, age) in under}


# --- resolving -----------------------------------------------------------------------------------


def _names(record: dict[str, Any]) -> set[str]:
    return {name_key(text) for text in record["names"]["display"].values()} - {""}


def _aliases(record: dict[str, Any]) -> set[str]:
    return {name_key(alias["text"]) for alias in record["names"]["aliases"]} - {""}


def _states(record: dict[str, Any]) -> list[dict[str, Any]]:
    return record.get("states") or []


def _states_of_age(record: dict[str, Any], age: str) -> list[str]:
    """Age states only: no other kind of state has an age category."""
    return [s["stateKey"] for s in _states(record) if s["ageCategory"] == age]


def _id_states(record: dict[str, Any]) -> list[str]:
    """Every state an ID can stand for."""
    return [s["stateKey"] for s in _states(record) if s["appliesTo"] == records.BY_IDS]


def _state_age(record: dict[str, Any], key: str | None) -> str | None:
    """The life stage of a state: an outfit's or a condition's is that of the age state it changes."""
    states = {state["stateKey"]: state for state in _states(record)}
    state = states.get(key) or {}
    return states.get(state.get("modifies"), state).get("ageCategory")


def resolve(run: list[dict[str, Any]], known: list[Known], *, offered: Iterable[dict[str, Any]] = (),
            answers: Iterable[dict[str, Any]] = (), places: Iterable[dict[str, Any]] = ()) -> dict[str, Any]:
    """One run's entries (``entries``) against the records this episode uses. See the module's text.

    ``offered``: ``[{record, ids}]``, records of the series this episode does not use yet, with the IDs other episodes
    know them by. ``answers``: the episode's answer log, oldest first. ``places``: the episode's place links
    (``records.place_link_errors``). The result holds only new objects."""
    return _Run(run, known, list(offered), _Log(answers), list(places)).result()


class _Run:
    def __init__(self, run: list[dict[str, Any]], known: list[Known], offered: list[dict[str, Any]], log: _Log,
                 places: list[dict[str, Any]]):
        self.run, self.known, self.offered, self.log, self.places = run, known, offered, log, places
        self.place_of = {entry["id"]: link["placeKey"] for link in places for entry in link["ids"]}
        self.record = {k["record"]["recordKey"]: k["record"] for k in known}
        self.holders: dict[str, list[tuple[str, str | None]]] = defaultdict(list)
        for k in known:
            for entry in k["link"]["ids"]:
                self.holders[entry["id"]].append((k["record"]["recordKey"], entry["stateKey"]))
        self.times: dict[str, int] = defaultdict(int)
        self.entries_named: dict[tuple[str, str], int] = defaultdict(int)
        for entry in run:
            self.entries_named[entry["type"], name_key(entry["name"])] += 1
            for variant in entry["ids"]:
                self.times[variant["id"]] += 1
        # (entry, id) positions -> (record, state), and why not
        self.held: dict[tuple[int, int], tuple[str, str | None]] = {}
        self.attached: dict[tuple[int, int], tuple[str, str | None]] = {}
        self.why: dict[tuple[int, int], str] = {}

    def result(self) -> dict[str, Any]:
        unknown_ids = [
            ((e, v), entry, variant)
            for e, entry in enumerate(self.run) if entry["type"] in KINDS_OF
            for v, variant in enumerate(entry["ids"]) if not self._by_id((e, v), entry, variant)
        ]
        for at, entry, variant in unknown_ids:
            self._by_name(at, entry, variant)
        self._settle()
        return self._report()

    # Rule 1: the same ID as before.
    def _by_id(self, at: tuple[int, int], entry: dict[str, Any], variant: dict[str, Any]) -> bool:
        """Whether the ID itself says who it is, or is in doubt. False: the episode never knew it."""
        script_id, holders = variant["id"], self.holders.get(variant["id"], [])
        if len(holders) > 1:
            doubt = ID_CONFLICT
        elif self.times[script_id] > 1 and not (
                holders and self.log.settled(script_id, *holders[0], entry, variant["ageCategory"])):
            doubt = ID_TWICE
        elif script_id in self.place_of:
            doubt = OTHER_TYPE  # a place holds it (D-2): one ID is never a place and a person or a prop
        elif holders:
            doubt = self._contradiction(entry, variant, *holders[0])
        else:
            return False
        if doubt:
            self.why[at] = doubt
        else:
            self.held[at] = holders[0]
        return True

    def _contradiction(self, entry: dict[str, Any], variant: dict[str, Any], key: str, state: str | None) -> str | None:
        record, name, age = self.record[key], name_key(entry["name"]), variant["ageCategory"]
        if key in self.log.refused(variant["id"], name, age):
            return DECLINED
        if self._gone(key, state):
            return STATE_GONE  # the version that had it was discarded
        # What the owner said about this ID, or about this name and age, is no contradiction.
        if self.log.settled(variant["id"], key, state, entry, age) or (
                (key, state) in self.log.accepted(entry["type"], name, age)):
            return None
        # The glossary types an ID; the type of an ID only the script uses is a guess, so it contradicts nothing.
        if entry["from"] == "glossary" and record["kind"] not in KINDS_OF[entry["type"]]:
            return OTHER_TYPE
        # An alias is a word a model found, so it confirms nobody.
        if name and name not in _names(record):
            return OTHER_NAME
        held_age = _state_age(record, state)
        return OTHER_AGE if age and held_age and age != held_age else None

    def _gone(self, key: str, state: str | None) -> bool:
        record = self.record[key]
        return record["kind"] in records.WITH_STATES and state not in [s["stateKey"] for s in record["states"]]

    # Rule 2: the same name and age category (a prop: the same name), or what the owner answered for them.
    def _by_name(self, at: tuple[int, int], entry: dict[str, Any], variant: dict[str, Any]) -> None:
        target, how = self._target(entry, variant)
        if target is None:
            self.why[at] = how
            return
        if target[0] in self.log.ever_refused(variant["id"]):
            # All the owner ever said of this ID is that it is not this record: it is not attached to it by its name.
            self.why[at] = DECLINED
            return
        held_here = [t for p, t in self.held.items() if p[0] == at[0]]
        if any(t[0] != target[0] for t in held_here):
            self.why[at] = SIBLING_ELSEWHERE
        elif any(t == target and p[0] != at[0] for p, t in self.held.items()):
            self.why[at] = STATE_TAKEN
        elif target in held_here and target[1] is not None and how != BY_ANSWER:
            # Two IDs of one entry can be one prop. They are one state of a person only when the owner said so.
            self.why[at] = STATE_TAKEN
        else:
            self.attached[at] = target

    def _target(self, entry: dict[str, Any], variant: dict[str, Any]) -> tuple[tuple[str, str | None] | None, str]:
        """The record and state, and how they were found; or None, and why not."""
        type_, name, age = entry["type"], name_key(entry["name"]), variant["ageCategory"]
        if entry["from"] != "glossary":
            return None, NO_MATCH
        refused = self.log.refused_as(type_, name, age)
        accepted = [(k, s) for k, s in self.log.accepted(type_, name, age) if self._still(type_, k, s) and k not in refused]
        named = [k for k, r in self.record.items() if r["kind"] in KINDS_OF[type_] and name in _names(r)]
        if not accepted and not set(named) - refused:
            return None, DECLINED if refused & set(self.record) else NO_MATCH
        if type_ == CHARACTER and is_generic_role_name(entry["name"]):
            return None, GENERIC_NAME
        if self.entries_named[type_, name] > 1:
            return None, SEVERAL_ENTRIES
        if type_ == CHARACTER and age is None and not accepted:
            return None, AGE_UNKNOWN
        if type_ == CHARACTER and sum(v["ageCategory"] == age for v in entry["ids"]) > 1:
            return None, SEVERAL_IDS
        if accepted:
            key, state = accepted[0]
            # Another record of this name, with a state of this age, could be meant as well.
            others = [k for k in named if k != key and (age is None or _states_of_age(self.record[k], age))]
            if others or len({k for k, _ in accepted}) > 1:
                return None, SEVERAL_RECORDS
            # So could another state of this one: any other, when the run gives no age.
            states = _id_states(self.record[key]) if age is None else _states_of_age(self.record[key], age)
            if set(states) - {state}:
                return None, AGE_UNKNOWN if age is None else SEVERAL_STATES
            return (key, state), BY_ANSWER
        if len(named) > 1:
            return None, SEVERAL_RECORDS
        if type_ == ITEM:
            return (named[0], None), BY_NAME
        states = _states_of_age(self.record[named[0]], age)
        if len(states) == 1:
            return (named[0], states[0]), BY_NAME
        return None, SEVERAL_STATES if states else AGE_NO_STATE

    def _still(self, type_: str, key: str, state: str | None) -> bool:
        """An earlier answer counts only while its record, and its state, are this episode's."""
        record = self.record.get(key)
        if record is None or record["kind"] not in KINDS_OF[type_]:
            return False
        return state in [s["stateKey"] for s in record["states"]] if type_ == CHARACTER else True

    def _settle(self) -> None:
        """What would be attached, taken together. Two entries of one run on one state (or one prop), and one entry whose
        IDs go to two records, are the owner's to say."""
        claims: dict[tuple[str, str | None], set[int]] = defaultdict(set)
        of_entry: dict[int, set[str]] = defaultdict(set)
        for at, target in self.attached.items():
            claims[target].add(at[0])
            of_entry[at[0]].add(target[0])
        for at, target in list(self.attached.items()):
            if len(claims[target]) > 1:
                self.why[at] = SEVERAL_ENTRIES
            elif len(of_entry[at[0]]) > 1:
                self.why[at] = SIBLING_ELSEWHERE
            else:
                continue
            del self.attached[at]

    # What is offered as an answer.
    def _candidates(self, e: int, entry: dict[str, Any], variant: dict[str, Any]) -> list[dict[str, Any]]:
        type_, name, age = entry["type"], name_key(entry["name"]), variant["ageCategory"]
        refused = self.log.refused(variant["id"], name, age)
        found: dict[str, dict[str, Any]] = {}

        def offer(key: str, state: str | None, why: str) -> None:
            if key not in refused and key not in found:
                found[key] = {"recordKey": key, "stateKey": state, "why": why}

        def state_for(record: dict[str, Any]) -> str | None:
            states = _states_of_age(record, age) if age else []
            return states[0] if len(states) == 1 else None

        for key, state in self.holders.get(variant["id"], []):
            # Whatever the run takes it for: "the same, and the glossary typed it wrong" is an answer.
            offer(key, None if self._gone(key, state) else state, BY_ID)
        said = [t for t in self.log.accepted(type_, name, age) if self._still(type_, *t)]
        for key, state in said:
            offer(key, state if [k for k, _ in said].count(key) == 1 else None, BY_ANSWER)
        own = [(k, r) for k, r in self.record.items() if r["kind"] in KINDS_OF[type_]]
        for key, record in own:
            if name in _names(record):
                offer(key, state_for(record), BY_NAME)
        for key, record in own:
            if name in _aliases(record):
                offer(key, state_for(record), BY_ALIAS)
        for at, (key, _) in (*self.held.items(), *self.attached.items()):
            if at[0] == e and self.record[key]["kind"] in KINDS_OF[type_]:
                offer(key, state_for(self.record[key]), BY_ENTRY)
        for series in self.offered:
            record = series["record"]
            if record["kind"] in KINDS_OF[type_] and (
                    variant["id"] in series["ids"] or name in _names(record) | _aliases(record)):
                offer(record["recordKey"], state_for(record), BY_SERIES)
        return list(found.values())

    def _report(self) -> dict[str, Any]:
        out: dict[str, Any] = {"held": [], "attached": [], "new": [], "questions": [], "absent": [], "notes": [],
                               "skipped": []}
        for e, entry in enumerate(self.run):
            if entry["type"] not in KINDS_OF:
                out["skipped"].extend({"id": v["id"], "type": entry["type"]} for v in entry["ids"])
                continue
            asked: list[dict[str, Any]] = []
            for v, variant in enumerate(entry["ids"]):
                at = (e, v)
                if at in self.held or at in self.attached:
                    key, state = self.held.get(at) or self.attached[at]
                    out["held" if at in self.held else "attached"].append(
                        {"id": variant["id"], "recordKey": key, "stateKey": state, "from": entry["from"]})
                    continue
                offers = self._candidates(e, entry, variant)
                why = self.why[at]
                if why == NO_MATCH and offers and offers[0]["why"] == BY_SERIES:
                    why = FROM_SERIES
                asked.append({**variant, "why": why, "candidates": offers})
            # Nothing to be the same as: no record of this kind here, none offered, and no other entry of the run. Only a
            # whole entry is new: one of its IDs can be a record of another kind (the glossary typed it wrong).
            alone = not any(r["kind"] in KINDS_OF[entry["type"]] for r in self.record.values())
            if len(asked) == len(entry["ids"]) and alone and all(a["why"] == NO_MATCH for a in asked):
                doubt = self._other_entry(entry)
                if doubt is None:
                    out["new"].append(copy.deepcopy(entry))
                    continue
                asked = [{**a, "why": doubt} for a in asked]
            if asked:
                out["questions"].append({**{k: entry[k] for k in ("name", "type", "role", "from")}, "ids": asked})
        self._absent(out)
        self._notes(out)
        out["places"] = self._places()
        return out

    # Places (D-2): the same ID, then the same name, otherwise a question.
    def _places(self) -> dict[str, Any]:
        out: dict[str, Any] = {"held": [], "attached": [], "new": [], "questions": []}
        names = {link["placeKey"]: {name_key(i["name"]) for i in link["ids"]} - {""} for link in self.places}
        mine = [(e, entry) for e, entry in enumerate(self.run) if entry["type"] == PLACE]
        found: dict[tuple[int, int], str] = {}
        why: dict[tuple[int, int], str] = {}
        for e, entry in mine:  # the same ID
            name = name_key(entry["name"])
            for v, variant in enumerate(entry["ids"]):
                script_id, key = variant["id"], self.place_of.get(variant["id"])
                if script_id in self.holders:
                    why[e, v] = OTHER_TYPE  # a person or a prop holds it (D-3)
                elif self.times[script_id] > 1:
                    why[e, v] = ID_TWICE
                elif key is not None and name and name not in names[key]:
                    why[e, v] = OTHER_NAME
                elif key is not None:
                    found[e, v] = key
        held = dict(found)
        for e, entry in mine:  # the same name
            name = name_key(entry["name"])
            named = sorted(k for k, said in names.items() if name in said)
            for v, _ in enumerate(entry["ids"]):
                if (e, v) in found or (e, v) in why:
                    continue
                if entry["from"] != "glossary" or not named:
                    why[e, v] = NO_MATCH
                elif self.entries_named[PLACE, name] > 1:
                    why[e, v] = SEVERAL_ENTRIES
                elif len(named) > 1:
                    why[e, v] = SEVERAL_RECORDS
                elif any(k == named[0] and at[0] != e for at, k in held.items()):
                    why[e, v] = STATE_TAKEN  # another entry of the run holds this place by its ID
                else:
                    found[e, v] = named[0]
        alone = not self.places
        for e, entry in mine:
            asked = []
            for v, variant in enumerate(entry["ids"]):
                if (e, v) in found:
                    out["held" if (e, v) in held else "attached"].append(
                        {"id": variant["id"], "placeKey": found[e, v], "name": entry["name"], "from": entry["from"]})
                else:
                    asked.append({**variant, "why": why[e, v], "candidates": self._place_candidates(e, variant, names, found)})
            if len(asked) == len(entry["ids"]) and alone and all(a["why"] == NO_MATCH for a in asked):
                doubt = self._other_entry(entry)
                if doubt is None:
                    out["new"].append(copy.deepcopy(entry))
                    continue
                asked = [{**a, "why": doubt} for a in asked]
            if asked:
                out["questions"].append({**{k: entry[k] for k in ("name", "type", "role", "from")}, "ids": asked})
        return out

    def _place_candidates(self, e: int, variant: dict[str, Any], names: dict[str, set[str]],
                          found: dict[tuple[int, int], str]) -> list[dict[str, Any]]:
        """The places offered with a place question: the one that holds the ID, those of its name, its entry's."""
        name = name_key(self.run[e]["name"])
        out: dict[str, dict[str, Any]] = {}
        keys = [(self.place_of.get(variant["id"]), BY_ID), *((k, BY_NAME) for k in sorted(names) if name in names[k]),
                *((k, BY_ENTRY) for at, k in sorted(found.items()) if at[0] == e)]
        for key, why in keys:
            if key is not None and key not in out:
                out[key] = {"placeKey": key, "why": why}
        return list(out.values())

    def _other_entry(self, entry: dict[str, Any]) -> str | None:
        """Why a first entry is not simply new: it has no name, or another entry of this very run could be the same."""
        if not name_key(entry["name"]):
            return NAME_UNKNOWN
        if self.entries_named[entry["type"], name_key(entry["name"])] > 1:
            return SEVERAL_ENTRIES
        if entry["from"] != "glossary" and any(
                other is not entry and other["type"] == entry["type"] for other in self.run):
            return NO_MATCH
        return None

    def _absent(self, out: dict[str, Any]) -> None:
        """Records this run does not name, by an ID, by a match or in a question. Nothing about them changes: an ID stays
        in its link (no sheet is orphaned)."""
        used = {v["id"] for entry in self.run for v in entry["ids"]}
        reached = {key for key, _ in self.attached.values()}
        reached |= {c["recordKey"] for q in out["questions"] for i in q["ids"] for c in i["candidates"]}
        for k in self.known:
            ids = [entry["id"] for entry in k["link"]["ids"] if entry["from"] != "step3"]
            known_by = ids or not k["link"]["ids"]  # a record left with no ID at all is absent too
            if known_by and k["record"]["recordKey"] not in reached and not used & set(ids):
                out["absent"].append({"recordKey": k["record"]["recordKey"], "ids": ids})

    def _notes(self, out: dict[str, Any]) -> None:
        """Where the run groups differently than the records do. For the owner to read; nothing is done about it."""
        of_entry: dict[int, list[str]] = defaultdict(list)
        of_record: dict[str, list[int]] = defaultdict(list)
        for (e, _), (key, _) in sorted({**self.held, **self.attached}.items()):
            if key not in of_entry[e]:
                of_entry[e].append(key)
                of_record[key].append(e)
        for e, keys in of_entry.items():
            if len(keys) > 1:
                out["notes"].append({"code": GROUPED_APART, "name": self.run[e]["name"], "recordKeys": keys})
        for key, found in of_record.items():
            if len(found) > 1:
                out["notes"].append({"code": GROUPED_TOGETHER, "recordKey": key,
                                     "names": [self.run[e]["name"] for e in found]})


def attach_place(link: dict[str, Any], attached: Iterable[dict[str, Any]], *, by: str = RESOLVER) -> dict[str, Any]:
    """A place link with the IDs a plan attaches to its place added, each with the name the run gave it. An ID it holds
    already is left as it is."""
    out = copy.deepcopy(link)
    held = {entry["id"] for entry in out["ids"]}
    for item in attached:
        if item["placeKey"] == out["placeKey"] and item["id"] not in held:
            held.add(item["id"])
            out["ids"].append({"id": item["id"], "name": item["name"], "from": item["from"], "by": by})
    return out


def place_from_entry(entry: dict[str, Any], *, project_id: str, taken: Iterable[str], by: str = RESOLVER) -> dict[str, Any]:
    """The link of a new place (D-2): its key, made from its first ID, and each of its IDs with the name the run gave it.
    No record and no fact: the place's record is the Background Bible's."""
    link = records.new_place_link(place_key(project_id, entry["ids"][0]["id"], taken))
    link["ids"] = [{"id": v["id"], "name": entry["name"], "from": entry["from"], "by": by} for v in entry["ids"]]
    return link


def attach(link: dict[str, Any], attached: Iterable[dict[str, Any]], *, by: str = RESOLVER) -> dict[str, Any]:
    """``link`` with the IDs a plan attaches to its record added. An ID it holds already is left as it is."""
    out = copy.deepcopy(link)
    held = {entry["id"] for entry in out["ids"]}
    for item in attached:
        if item["recordKey"] == out["recordKey"] and item["id"] not in held:
            held.add(item["id"])
            out["ids"].append({"id": item["id"], "stateKey": item["stateKey"], "from": item["from"], "by": by})
    return out


# --- a record from an entry ----------------------------------------------------------------------


def age_state(key: str, age: str | None, name: str, labels: Iterable[dict[str, str]] = ()) -> dict[str, Any]:
    """An age state that says nothing about a look yet. Its label is the life stage, or the name where none is known,
    numbered when the record has a state of that label (``labels``) already."""
    language, word = ("en", AGE_WORDS[age]) if age else ("ko", name)
    used = {label.get(language) for label in labels}
    numbered = (f"{word} ({n})" if n > 1 else word for n in itertools.count(1))
    return {"stateKey": key, "kind": records.AGE, "label": {language: next(w for w in numbered if w not in used)},
            "ageCategory": age, "modifies": None, "appearance": {}, "appliesTo": records.BY_IDS, "sheet": None}


def record_from_entry(entry: dict[str, Any], *, project_id: str, taken: Iterable[str], by: str = RESOLVER,
                      display: dict[str, str] | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    """The record and the link an entry stands for, when nothing is the same as it: a person with one age state for
    each ID, or a prop. Nothing about a look is written. ``display``: its name, when it is not the entry's."""
    kind, ids = NEW_KIND[entry["type"]], entry["ids"]
    if not (display or entry["name"]):
        raise RecordError("NAME", "a record has a name")
    record = records.new_record(kind, record_key(kind, project_id, ids[0]["id"], taken), display or {"ko": entry["name"]})
    link = records.new_link(record["recordKey"])
    for variant in ids:
        state = _add_state(record, variant, entry["name"] or variant["id"], ()) if kind == records.PERSON else None
        link["ids"].append({"id": variant["id"], "stateKey": state, "from": entry["from"], "by": by})
    if entry["role"]:
        record["role"] = {"value": entry["role"], "origin": records.ROLE_ORIGIN}
    return record, link


def _add_state(record: dict[str, Any], variant: dict[str, Any], name: str, used: Iterable[str]) -> str:
    key = state_key(record["recordKey"], variant["id"], {*used, *(s["stateKey"] for s in record["states"])})
    record["states"].append(age_state(key, variant["ageCategory"], name, [s["label"] for s in record["states"]]))
    return key


# --- the owner's answer --------------------------------------------------------------------------


def _reply(question: dict[str, Any], reply: Any) -> tuple[str, list[dict[str, Any]]]:
    """The kind of an answer, and the IDs of the question it is about: all of them, or the ones it names."""
    kind = reply.get("answer") if isinstance(reply, dict) else None
    needs = {SAME: {"answer", "recordKey", "states"}, NEW: {"answer"}, NOT_SAME: {"answer", "recordKey"}}
    may = {SAME: set(), NEW: {"ids", "name"}, NOT_SAME: {"ids"}}
    if kind not in ANSWERS or not needs[kind] <= set(reply) <= needs[kind] | may[kind]:
        raise RecordError("ANSWER", "an answer is same, new or not_same, with what it needs")
    named = reply["states"] if kind == SAME else reply.get("ids", [v["id"] for v in question["ids"]])
    if not isinstance(named, dict if kind == SAME else list):
        raise RecordError("IDS", "an answer names IDs of its question")
    about = [v for v in question["ids"] if v["id"] in named]
    if not about or len(about) != len(named):
        raise RecordError("IDS", "an answer names IDs of its question, each once, and no other")
    return kind, about


def answer(question: dict[str, Any], reply: dict[str, Any], known: list[Known], *, by: str, at: str, project_id: str,
           offered: Iterable[dict[str, Any]] = (), taken: Iterable[str] = (), used_states: Iterable[str] = (),
           series_keys: Iterable[str] = ()) -> dict[str, Any]:
    """What the owner's answer changes: ``{links, records, states, answers}``, all new objects.

    ``reply`` is one of:
    - ``{"answer": "same", "recordKey", "states": {id: stateKey}}``: these IDs of the question are this record. ``None``
      for an ID of a person is a new age state (listed in ``states``); for any other record it is always ``None``;
    - ``{"answer": "new"}``: a new person or prop. ``ids`` names some of the question's IDs, when it is about those only;
      ``name`` ({ko, en}) is its name, and is needed when the run gives it none;
    - ``{"answer": "not_same", "recordKey"}``, with ``ids`` as above: not this record. It is not offered again for these
      IDs under this name and age, and the question stays open.

    ``links`` are whole links to write: the IDs are added to one, and taken from any other that held them, since an ID
    stands for one record. ``taken`` and ``used_states``: every record key, and every state key of the record, ever
    used, beyond what ``known`` and ``offered`` show. ``series_keys``: the records in ``known`` that are the series'. A
    new state there is refused (what an episode may change in a series record is M14)."""
    if facts.writer_kind(by) != facts.OWNER:
        raise RecordError("ANSWER_BY_PERSON", "only the owner says who an ID is")
    if not facts.is_time(at):
        raise RecordError("AT", "an answer records when it was given, with its time zone")
    kind, about = _reply(question, reply)
    asked = {v["id"] for v in about}
    by_key = {k["record"]["recordKey"]: k for k in known}
    series = set(series_keys)
    for series_record in offered:
        record = series_record["record"]
        if record["recordKey"] not in by_key:
            series.add(record["recordKey"])
            by_key[record["recordKey"]] = {"record": record, "link": records.new_link(record["recordKey"])}
    out: dict[str, Any] = {"links": [], "records": [], "states": [], "answers": []}

    def log(variant: dict[str, Any], key: str, state: str | None) -> None:
        out["answers"].append({"id": variant["id"], "name": question["name"], "type": question["type"],
                               "ageCategory": variant["ageCategory"], "answer": kind, "recordKey": key,
                               "stateKey": state, "by": by, "at": at})

    if kind == NEW:
        if "name" in reply and not facts.is_text(reply["name"]):
            raise RecordError("NAME", "a name is {ko, en}")
        entry = {**{k: question[k] for k in ("name", "type", "role", "from")},
                 "ids": [{"id": v["id"], "ageCategory": v["ageCategory"]} for v in about]}
        record, link = record_from_entry(entry, project_id=project_id, taken={*taken, *by_key}, by=by,
                                         display=reply.get("name"))
        state_of = {held["id"]: held["stateKey"] for held in link["ids"]}
        for variant in about:
            log(variant, record["recordKey"], state_of[variant["id"]])
        out["records"].append(record)
        out["links"] = [*_without(known, asked, record["recordKey"]), link]
        return _written(out)

    target = by_key.get(reply["recordKey"]) if isinstance(reply["recordKey"], str) else None
    holds = target is not None and asked <= {entry["id"] for entry in target["link"]["ids"]}
    # A record of another kind only where it holds the IDs: "the same, and the glossary typed it wrong".
    if target is None or (target["record"]["kind"] not in KINDS_OF[question["type"]] and not holds):
        raise RecordError("RECORD_UNKNOWN", "the answer names a record this question cannot be about")
    record = copy.deepcopy(target["record"])
    if kind == NOT_SAME:
        for variant in about:
            log(variant, record["recordKey"], None)
        return _written(out)

    with_states = record["kind"] in records.WITH_STATES
    link = copy.deepcopy(target["link"])
    was_from = {entry["id"]: entry["from"] for entry in link["ids"]}
    link["ids"] = [entry for entry in link["ids"] if entry["id"] not in asked]
    said: list[dict[str, Any]] = []
    for variant in about:
        state = reply["states"][variant["id"]]
        if state is None and with_states:
            if question["type"] != CHARACTER:
                raise RecordError("STATES", "an ID taken for a prop stands for a state the person has")
            if record["recordKey"] in series:
                raise RecordError("SERIES_STATE", "an episode does not add a state to a series record")
            used = {*used_states, *(entry["stateKey"] for entry in target["link"]["ids"])}
            state = _add_state(record, variant, question["name"] or variant["id"], used)
            out["states"].append({"recordKey": record["recordKey"], "state": record["states"][-1]})
        said.append({"id": variant["id"], "stateKey": state, "from": was_from.get(variant["id"], question["from"]),
                     "by": by})
        log(variant, record["recordKey"], state)
    # What is said is checked as the store will read it. What the link held before is not the answer's to mend.
    broken = records.record_errors(record) + records.link_errors(
        {**records.new_link(record["recordKey"]), "ids": said}, record, from_series=record["recordKey"] in series)
    if broken:
        raise RecordError("STATES", ", ".join(broken))
    link["ids"] += said
    out["links"] = [*_without(known, asked, record["recordKey"]), link]
    return _written(out)


def _written(out: dict[str, Any]) -> dict[str, Any]:
    """An answer whose log entries the next ``resolve`` can read. One that it could not read is never given out."""
    broken = [code for entry in out["answers"] for code in answer_errors(entry)]
    if broken:
        raise RecordError("LOG", ", ".join(broken))
    return out


def _without(known: list[Known], ids: set[str], but: str) -> list[dict[str, Any]]:
    """The links, other than ``but``'s, that held any of ``ids``, without them. Where an entry appears is kept for an ID
    made in Step 3; while a link says where, that ID does not leave it."""
    out = []
    for k in known:
        link = copy.deepcopy(k["link"])
        leaving = [entry for entry in link["ids"] if entry["id"] in ids]
        if k["record"]["recordKey"] == but or not leaving:
            continue
        if link["appearsIn"] and any(entry["from"] == "step3" for entry in leaving):
            raise RecordError("APPEARS_IN", "the link says where this ID appears")
        link["ids"] = [entry for entry in link["ids"] if entry["id"] not in ids]
        out.append(link)
    return out

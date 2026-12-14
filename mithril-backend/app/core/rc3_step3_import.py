"""Step 3 M1-5 (S3-109): records and links made from what a project already has, planned. Pure: no I/O and no clock, and
wired into nothing.

The plan is ``docs/audit/M1_5_IMPORT_PLAN_2026-11-26.md``. The owner approved it on 2026-11-26, with the 14 choices of its
section 8 as recommended there. ``plan`` reads **copies** of what a project has:

- its Step 1 glossary, and the one before it;
- its Step 3 cards, the sheet links on them ("Use an existing sheet", ``rc3Aliases``) and its background cards;
- its identity records;
- what Step 3 holds already: the records, their links, the owner's answers and every key used.

It says what the Store would write: requests that create records, links that join script IDs to them, the owner's
questions, and what it held back, skipped or could not read.

Rules kept here:

- **nothing given is changed**, and the plan shares no object with what it was given;
- **every record comes from the current glossary**, through M1-4 (``rc3_step3_resolver``) unchanged: the same ID, then the
  same name and age category, otherwise a question. Nothing here compares names;
- **a record is created with no fact at all.** The one fact the import has, an age note, becomes a ``suggest`` operation
  that the Store stamps. So every fact it makes is a suggestion of ``script:import``. Nothing is approved, discarded or
  confirmed;
- **an existing record is never changed**: what the import has for one is held back. Its link still gets the IDs M1-4
  attaches, as any run's link does;
- **a card becomes a record's sheet only where the page and Direction would take the same card**;
- places (decision D-2), series records (Q13) and the frozen evidence project are left out. Whether a project may be
  imported at all (Question C) is the caller's to check.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import unicodedata
from collections.abc import Iterable, Mapping
from typing import Any

from app.core import rc3_step3_facts as facts
from app.core import rc3_step3_records as records
from app.core import rc3_step3_resolver as resolver
from app.core.rc3_step3_records import RecordError

SCHEMA = "rc3.step3.import.v1"
IMPORTER = "script:import"
# The frozen evidence project: never imported, whatever the caller says.
FROZEN = frozenset({"IvPqLgt2BOLTYtxQHMAu"})
# A project's ID, in the one form the Store's addresses take it (the M1-6 planner's ``_ID``).
_PROJECT = re.compile(r"(?!__[^/]*__\Z)[A-Za-z0-9_-]{1,128}")
_HANGUL = re.compile("[ᄀ-ᇿ㄰-㆏가-힣]")

# A card's category, as the page writes it (useRc3Sheets.ts 384-391), and what it can be the sheet of.
CHARACTER_CARD, OBJECT_CARD = "character", "object"
_CARD_TYPE = {CHARACTER_CARD: resolver.CHARACTER, OBJECT_CARD: resolver.ITEM}
_CARD_KINDS = {CHARACTER_CARD: records.WITH_STATES, OBJECT_CARD: (records.PROP,)}

# How an ID came to stand for a record.
HELD, ATTACHED, NEW, SHEET_LINK = "held", "attached", "new", "sheet_link"
# Why a card's ID is asked although M1-4 found nothing to ask: no current glossary lists it.
NOT_IN_GLOSSARY = "NOT_IN_GLOSSARY"
# Why a hint is offered with a question. Only shown: M1-4's candidates are not changed.
BY_SHEET_LINK, BY_IDENTITY_BASE = "sheet_link", "identity_base"
# CC-12: the owner answer an identity base suggests (``rc3_step3_resolver.answer``'s reply form); never given by the plan.
SUGGESTED = "suggested"

# Notes: what the owner may want to know, where nothing was done.
CARD_TWICE = "CARD_TWICE"  # several cards for one state or prop
CARD_SPLIT = "CARD_SPLIT"  # one card whose IDs stand for different records or states
CARD_KIND = "CARD_KIND"  # a character card on a prop, or the other way round
CARD_UNREACHED = "CARD_UNREACHED"  # a card with no picture that no ID reaches: the page offers it nowhere
SHEET_TAKEN = "SHEET_TAKEN"  # an older card for a state that has its sheet already
SHEET_LINK_SPLIT = "SHEET_LINK_SPLIT"  # one ID that two cards link to different states
SHEET_LINK_ANSWERED = "SHEET_LINK_ANSWERED"  # an ID the owner answered about: left to the resolver
IDENTITY_SPLIT = "IDENTITY_SPLIT"  # an identity record's base on another record than the character
ABSENT = "ABSENT"  # a record the glossary no longer names (M1-4's ``absent``)

# Held back: what was not planned, and why.
FACE_HIDDEN, VISUAL_REFERENCE, AGE_NOTE, SHEET = "face_hidden", "visual_reference", "age_note", "sheet"
FOR_M3, OWNER_ONLY, EXISTING_RECORD, NOT_PLACED, DIFFER = "M3", "OWNER_ONLY", "EXISTING_RECORD", "NOT_PLACED", "DIFFER"

# Skipped: what the import is not for.
PLACE, UNKNOWN_TYPE = "place", "unknown_type"
FOR_D2, BY_TYPE = "D-2", "TYPE"

CREATE_REASON = "Made from what this project already had: its glossary and its sheets. Nothing is approved."
SUGGEST_REASON = "Suggested from the age note this project already had. Nothing is approved."

INPUTS = ("glossary", "previous", "cards", "backgrounds", "identity", "known", "answers")


class ImportRefused(ValueError):
    """Nothing is planned. ``code`` names the rule."""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code


# --- reading copies ------------------------------------------------------------------------------


def _word(value: Any) -> str:
    """An ID or a word as M1-4 reads it (``rc3_step3_resolver._word``): composed (NFC), ends trimmed. What shows nothing
    is none."""
    text = unicodedata.normalize("NFC", value.strip()) if isinstance(value, str) else ""
    return text if facts.filled(text) else ""


def _plain_json(value: Any) -> Any:
    """What canonical JSON makes of a value a database copy may hold beside plain JSON: a time, or bytes."""
    if isinstance(value, (bytes, bytearray)):
        return {"bytes": bytes(value).hex()}
    iso = getattr(value, "isoformat", None)
    if callable(iso):
        return {"isoformat": iso()}
    raise TypeError(type(value).__name__)


def digest(value: Any) -> str | None:
    """SHA-256 of a copy as canonical JSON (keys sorted, no spaces), or None when it is no JSON."""
    try:
        text = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=_plain_json)
    except (TypeError, ValueError, RecursionError):
        return None
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


def _mark(value: Any) -> str:
    """How an unreadable entry with no ID of its own is named: by what it holds, never by its place in the input, so the
    order of the input changes nothing."""
    return f"#{(digest(value) or digest(repr(type(value))) or '')[:12]}"


def _keys(own: Any, aliases: Any) -> list[str] | None:
    """A card's own script ID, then every ID the PD linked to it (``rc3Aliases``), without blanks or repeats, as the page
    (``sheets.ts`` 93-96) and Direction (``rc3_direction._keys``) read them. None: the links are no list."""
    if aliases is not None and not isinstance(aliases, list):
        return None
    out: list[str] = []
    for key in (own, *(aliases or [])):
        word = _word(key)
        if word and word not in out:
            out.append(word)
    return out


def _glossary_unread(glossary: Any, source: str) -> list[dict[str, str]]:
    """Where a glossary is not one. M1-4 reads it as far as it is one (``resolver.entries``); this only says where."""
    if glossary is None and source == "previous":
        return []
    if not isinstance(glossary, list):
        return [{"source": source, "at": "", "why": "NOT_A_LIST"}]
    out = []
    for i, entity in enumerate(glossary):
        if not isinstance(entity, dict):
            out.append({"source": source, "at": str(i), "why": "NOT_AN_OBJECT"})
            continue
        variants = entity.get("variants")
        if not isinstance(variants, list):
            out.append({"source": source, "at": str(i), "why": "NO_VARIANTS"})
            continue
        for j, variant in enumerate(variants):
            if not isinstance(variant, dict) or not _word(variant.get("id")):
                out.append({"source": source, "at": f"{i}.{j}", "why": "NO_ID"})
    return out


def _read_cards(cards: Any, source: str, own: str, unread: list[dict[str, str]]) -> list[dict[str, Any]]:
    """The cards that can be read: ``[{cardId, kind, keys, drawn}]``, ordered by their document ID. ``own`` is the field
    that holds a card's own script ID: ``name`` on a prop, ``matchedLocationId`` on a background. A card that is not one is
    listed in ``unread`` and used for nothing."""
    if cards is None:
        return []
    if not isinstance(cards, (list, tuple)):
        unread.append({"source": source, "at": "", "why": "NOT_A_LIST"})
        return []
    read: list[dict[str, Any]] = []
    for card in cards:
        if not isinstance(card, dict):
            unread.append({"source": source, "at": _mark(card), "why": "NOT_AN_OBJECT"})
            continue
        card_id = card.get("id")
        if not isinstance(card_id, str) or not facts.filled(card_id) or card_id != card_id.strip():
            unread.append({"source": source, "at": _mark(card), "why": "NO_ID"})
            continue
        keys = _keys(card.get(own), card.get("rc3Aliases"))
        if keys is None:
            unread.append({"source": source, "at": card_id, "why": "ALIASES"})
            continue
        kind = card.get("category") if source == "card" else None
        if source == "card" and kind not in _CARD_TYPE:
            unread.append({"source": source, "at": card_id, "why": "CATEGORY"})
            continue
        if source == "card" and not keys:
            unread.append({"source": source, "at": card_id, "why": "NO_KEY"})
            continue
        image = card.get("designSheetImageRef")
        read.append({"cardId": card_id, "kind": kind, "keys": keys,
                     "drawn": isinstance(image, str) and image.strip() != ""})
    seen = [c["cardId"] for c in read]
    twice = {i for i in seen if seen.count(i) > 1}
    unread.extend({"source": source, "at": i, "why": "ID_TWICE"} for i in sorted(twice))
    return sorted((c for c in read if c["cardId"] not in twice), key=lambda c: c["cardId"])


def _read_identity(identity: Any, unread: list[dict[str, str]]) -> dict[str, dict[str, Any]]:
    """The identity records that can be read, by script ID: ``{base, ageNote, faceHidden: [note | None]}``. A record that
    is not one in any field is used for nothing (``rc3_identity.clean_record`` writes these fields, ``rc3_identity.py``
    288-309)."""
    if identity is None:
        return {}
    if not isinstance(identity, Mapping):
        unread.append({"source": "identity", "at": "", "why": "NOT_AN_OBJECT"})
        return {}
    read: dict[str, list[dict[str, Any]]] = {}
    for raw in sorted(identity, key=lambda k: (type(k).__name__, str(k))):
        entity, doc = _word(raw), identity[raw]
        at = entity or _mark(raw)
        if not entity:
            unread.append({"source": "identity", "at": at, "why": "NO_ID"})
            continue
        if not isinstance(doc, dict):
            unread.append({"source": "identity", "at": at, "why": "NOT_AN_OBJECT"})
            continue
        base, note, constraints = doc.get("inheritsFrom"), doc.get("ageNote"), doc.get("constraints")
        hidden: list[str | None] = []
        broken = (base is not None and not isinstance(base, str)) or (note is not None and not isinstance(note, str)) or (
            constraints is not None and not isinstance(constraints, list))
        for c in constraints if isinstance(constraints, list) else []:
            said = c.get("note") if isinstance(c, dict) else None
            if not isinstance(c, dict) or c.get("kind") != "face_hidden" or (said is not None and not isinstance(said, str)):
                broken = True
                break
            hidden.append(said.strip() or None if isinstance(said, str) else None)
        if broken:
            unread.append({"source": "identity", "at": at, "why": "FIELDS"})
            continue
        base_id = _word(base)
        read.setdefault(entity, []).append({"base": base_id if base_id != entity else "",
                                            "ageNote": note.strip() if facts.filled(note) else "",
                                            "faceHidden": [h if facts.filled(h) else None for h in hidden]})
    twice = sorted(k for k, v in read.items() if len(v) > 1)
    unread.extend({"source": "identity", "at": k, "why": "ID_TWICE"} for k in twice)
    return {k: v[0] for k, v in read.items() if len(v) == 1}


def _read_known(known: Any) -> list[dict[str, Any]]:
    """What Step 3 holds now, as M1-4 takes it, copied. A record or a link that is not one refuses the whole plan: a plan
    made on a broken record is worth nothing."""
    if not isinstance(known, (list, tuple)):
        raise ImportRefused("KNOWN", "what Step 3 holds is a list of records with their links")
    out, keys = [], set()
    for item in known:
        if not isinstance(item, dict) or set(item) != {"record", "link"}:
            raise ImportRefused("KNOWN", "each of what Step 3 holds is a record and its link")
        record, link = copy.deepcopy(item["record"]), copy.deepcopy(item["link"])
        found = records.record_errors(record)
        if not found:
            # A series record is not this plan's (Q13): its link cannot be read as the project's own.
            found = records.link_errors(link, record, from_series=False)
        if found or record["recordKey"] in keys:
            raise ImportRefused("KNOWN", f"a record or a link of Step 3 is not one: {', '.join(found) or 'TWICE'}")
        keys.add(record["recordKey"])
        out.append({"record": record, "link": link})
    return out


def _read_taken(taken: Any) -> set[str]:
    if isinstance(taken, (str, bytes)) or not isinstance(taken, Iterable):
        raise ImportRefused("TAKEN", "every key ever used is a list of keys")
    out = set()
    for key in taken:
        if not isinstance(key, str):
            raise ImportRefused("TAKEN", "a key is a word")
        out.add(key)
    return out


# --- the plan ------------------------------------------------------------------------------------


def plan(project_id: Any, *, glossary: Any, previous: Any = None, cards: Any = None, backgrounds: Any = None,
         identity: Any = None, known: Any = (), answers: Any = (), taken: Any = (),
         age_variants: bool = False) -> dict[str, Any]:
    """What the Store would write to bring what ``project_id`` has into Step 3 records. See the module's text.

    Every argument is a copy, as it is stored:

    - ``glossary`` and ``previous``: ``glossary`` and ``glossaryPrevious`` of ``projects/{p}/idConverter/data``;
    - ``cards``: the documents of ``propDesigner/settings/props``, each with its document ID as ``id``;
    - ``backgrounds``: those of ``bgSheet/settings/backgrounds``, the same way;
    - ``identity``: ``rc3Identity``, by document ID (``Rc3RunService.list_identity_records``);
    - ``known``: Step 3's records as they stand now (``rc3_step3_versions.current``), each with its link
      (``[{record, link}]``, as M1-4 takes them);
    - ``answers``: the owner's answer log;
    - ``taken``: every record key ever used;
    - ``age_variants`` (CC-12, ``rc4_age_variants_enabled``): a base hint (``inheritsFrom``) also carries its suggested
      owner answer (``SUGGESTED``): the ID is a new age of the base's record. Only a suggestion: nothing is linked or
      approved by it.

    Refused, with nothing planned (``ImportRefused``): a project ID that is not one, the frozen evidence project, and a
    record or link of Step 3, an answer log or a list of keys that is not one."""
    if not isinstance(project_id, str) or not _PROJECT.fullmatch(project_id):
        raise ImportRefused("PROJECT", "a project is named by its ID")
    if project_id in FROZEN:
        raise ImportRefused("FROZEN", "the frozen evidence project is never imported")
    try:
        return _Import(project_id, glossary=glossary, previous=previous, cards=cards, backgrounds=backgrounds,
                       identity=identity, known=known, answers=answers, taken=taken,
                       age_variants=age_variants is True).result()
    except RecordError as err:
        raise ImportRefused(err.code, str(err)) from err


class _Import:
    def __init__(self, project_id: str, *, glossary: Any, previous: Any, cards: Any, backgrounds: Any, identity: Any,
                 known: Any, answers: Any, taken: Any, age_variants: bool = False):
        self.project = project_id
        self.age_variants = age_variants
        self.read = {name: digest(value) for name, value in zip(
            INPUTS, (glossary, previous, cards, backgrounds, identity, known, answers), strict=True)}
        self.unread: list[dict[str, str]] = [{"source": name, "at": "", "why": "NOT_JSON"}
                                             for name, found in self.read.items() if found is None]
        self.unread += _glossary_unread(glossary, "glossary") + _glossary_unread(previous, "previous")
        self.glossary = copy.deepcopy(glossary)
        self.previous = copy.deepcopy(previous) if isinstance(previous, list) else []
        self.cards = _read_cards(copy.deepcopy(cards), "card", "name", self.unread)
        self.backgrounds = _read_cards(copy.deepcopy(backgrounds), "background", "matchedLocationId", self.unread)
        self.identity = _read_identity(copy.deepcopy(identity), self.unread)
        self.known = _read_known(known)
        if isinstance(answers, (str, bytes)) or not isinstance(answers, Iterable):
            raise ImportRefused("LOG", "the answer log is a list")
        self.answers = copy.deepcopy(list(answers))
        self.taken = _read_taken(taken) | {k["record"]["recordKey"] for k in self.known}
        self.previous_ids = {_word(v.get("id")) for e in self.previous if isinstance(e, dict)
                             for v in (e.get("variants") if isinstance(e.get("variants"), list) else [])
                             if isinstance(v, dict)} - {""}
        # The records this plan works on, by key: the ones Step 3 holds and the ones it makes.
        self.work: dict[str, dict[str, Any]] = {}
        self.order: list[str] = []
        for k in self.known:
            key = k["record"]["recordKey"]
            self.work[key] = {"record": k["record"], "link": k["link"], "stored": copy.deepcopy(k["link"]), "new": False}
            self.order.append(key)
        self.conflicts_before = records.id_conflicts(k["link"] for k in self.known)
        self.placed: list[dict[str, Any]] = []
        self.sheets: list[dict[str, Any]] = []
        self.questions: list[dict[str, Any]] = []
        self.held_back: list[dict[str, Any]] = []
        self.skipped: list[dict[str, Any]] = []
        self.notes: list[dict[str, Any]] = []
        self.ops: dict[str, list[dict[str, Any]]] = {}
        self.run_ids: set[str] = set()
        self.hints: dict[str, list[dict[str, Any]]] = {}

    def result(self) -> dict[str, Any]:
        """Each step reads sets that do not depend on what an earlier import wrote: the IDs of the current glossary, the
        cards that hold one of them, and the cards that hold none. So a plan applied and made again plans nothing."""
        self._phase1()
        self._sheet_links()
        self._phase2()
        self._sheets()
        self._unreached()
        self._identity()
        for background in self.backgrounds:
            self.skipped.append({"what": PLACE, "id": background["keys"][0] if background["keys"] else None,
                                 "cardId": background["cardId"], "why": FOR_D2})
        self._wrap_questions()
        out = {"schema": SCHEMA, "project": self.project, "by": IMPORTER, "read": dict(self.read),
               "requests": self._requests(), "links": self._links(), "placed": self.placed, "sheets": self.sheets,
               "questions": self.questions, "heldBack": self.held_back, "skipped": self.skipped,
               "unread": self.unread, "notes": self.notes}
        self._check()
        return copy.deepcopy(out)

    # --- what Step 3 holds, as this plan goes on ---------------------------------------------------

    def _known(self) -> list[dict[str, Any]]:
        """``known`` for M1-4: every record this plan works on, with its link as it stands in the plan."""
        return [{"record": self.work[k]["record"], "link": self.work[k]["link"]} for k in self.order]

    def _holders(self) -> dict[str, set[tuple[str, str | None]]]:
        """For each ID, the records and states the links say it stands for (more than one only where Step 3 held a
        conflict already: M1-4 asks about it)."""
        out: dict[str, set[tuple[str, str | None]]] = {}
        for key in self.order:
            for entry in self.work[key]["link"]["ids"]:
                out.setdefault(entry["id"], set()).add((key, entry["stateKey"]))
        return out

    def _attach(self, items: list[dict[str, Any]], how: str) -> None:
        """IDs added to the links of their records (``resolver.attach``), and said so in ``placed``."""
        for key in self.order:
            mine = [i for i in items if i["recordKey"] == key]
            if mine:
                self.work[key]["link"] = resolver.attach(self.work[key]["link"], mine, by=IMPORTER)
        self.placed.extend({"id": i["id"], "recordKey": i["recordKey"], "stateKey": i["stateKey"], "how": how,
                            "from": i["from"]} for i in items)

    def _note(self, code: str, **said: Any) -> None:
        note = {"code": code, **said}
        if note not in self.notes:
            self.notes.append(note)

    def _skip(self, skipped: Iterable[dict[str, Any]], cards: dict[str, str]) -> None:
        for s in skipped:
            place = s["type"] == "LOCATION"
            self.skipped.append({"what": PLACE if place else UNKNOWN_TYPE, "id": s["id"], "cardId": cards.get(s["id"]),
                                 "why": FOR_D2 if place else BY_TYPE})

    # --- phase 1: the current glossary, by M1-4 --------------------------------------------------------

    def _phase1(self) -> None:
        """What M1-4 says of the current glossary, as it says it. A new entry is made into a record by M1-4's own
        ``record_from_entry``, under ``script:import``."""
        run = resolver.entries(self.glossary)
        self.run_ids = {v["id"] for entry in run for v in entry["ids"]}
        found = resolver.resolve(run, self._known(), answers=self.answers)
        self.placed.extend({"id": i["id"], "recordKey": i["recordKey"], "stateKey": i["stateKey"], "how": HELD,
                            "from": i["from"]} for i in found["held"])
        self._attach(found["attached"], ATTACHED)
        for entry in found["new"]:
            record, link = resolver.record_from_entry(entry, project_id=self.project, taken=self.taken, by=IMPORTER)
            key = record["recordKey"]
            self.taken.add(key)
            self.work[key] = {"record": record, "link": link, "stored": None, "new": True}
            self.order.append(key)
            self.placed.extend({"id": e["id"], "recordKey": key, "stateKey": e["stateKey"], "how": NEW,
                                "from": e["from"]} for e in link["ids"])
        self.questions.extend({"question": q, "source": "glossary", "cardIds": [], "why": None, "hints": []}
                              for q in found["questions"])
        self._skip(found["skipped"], {})
        self.notes.extend({**n, "phase": 1} for n in found["notes"])
        self.notes.extend({"code": ABSENT, "phase": 1, **a} for a in found["absent"])

    # --- cards -------------------------------------------------------------------------------------------

    def _targets(self, card: dict[str, Any], holders: dict[str, set[tuple[str, str | None]]], *,
                 only: set[str] | None = None) -> set[tuple[str, str | None]]:
        """What a card's IDs (or those of them in ``only``) stand for."""
        found: set[tuple[str, str | None]] = set()
        for key in card["keys"]:
            if only is None or key in only:
                found |= holders.get(key, set())
        return found

    def _target(self, card: dict[str, Any], found: set[tuple[str, str | None]], *, say: bool) -> tuple[str, str | None] | None:
        """The one record and state (or prop) a card can be the sheet of; None, said in a note when ``say``, where its IDs
        stand for things of another kind or for more than one."""
        if any(self.work[key]["record"]["kind"] not in _CARD_KINDS[card["kind"]] for key, _ in found):
            if say:
                self._note(CARD_KIND, cardId=card["cardId"], recordKeys=sorted({key for key, _ in found}))
            return None
        if len(found) > 1:
            if say:
                self._note(CARD_SPLIT, cardId=card["cardId"],
                           stands=[{"recordKey": k, "stateKey": s} for k, s in sorted(found, key=_order)])
            return None
        return next(iter(found))

    def _current(self, card: dict[str, Any]) -> bool:
        """Whether a card holds an ID of the current glossary. One that does not is an older card."""
        return bool(set(card["keys"]) & self.run_ids)

    def _sheet_links(self) -> None:
        """Decision 2: an ID the PD linked to a card ("Use an existing sheet") stands for what the card's IDs of the
        current glossary stand for, as phase 1 placed them. Only a card that holds such an ID links: a link never runs on
        through an ID that a link placed, so what one import links the next one does not link further. An ID the
        current glossary lists is M1-4's; one the owner answered about is left alone."""
        holders = self._holders()
        answered = {a.get("id") for a in self.answers if isinstance(a, dict)}
        wanted: dict[str, set[tuple[str, str | None]]] = {}
        linking: dict[str, set[str]] = {}
        for card in self.cards:
            found = self._targets(card, holders, only=self.run_ids)
            target = self._target(card, found, say=False) if found else None
            if target is None:
                continue
            for key in card["keys"]:
                if key in self.run_ids:
                    continue
                if key in answered:
                    self._note(SHEET_LINK_ANSWERED, id=key, cardId=card["cardId"])
                    continue
                wanted.setdefault(key, set()).add(target)
                linking.setdefault(key, set()).add(card["cardId"])
        items = []
        for key in sorted(wanted):
            if len(wanted[key]) > 1:
                self._note(SHEET_LINK_SPLIT, id=key, cardIds=sorted(linking[key]))
                continue
            if key in holders:  # it stands for something already: what an earlier import linked, or the owner's answer
                continue
            record_key, state = next(iter(wanted[key]))
            items.append({"id": key, "recordKey": record_key, "stateKey": state,
                          "from": "glossary" if key in self.previous_ids else "script"})
        self._attach(items, SHEET_LINK)

    def _sheets(self) -> None:
        """Each card whose IDs stand for one state (or prop), as everything is placed now, is offered as its sheet. A
        card of the current glossary comes before an older one."""
        holders = self._holders()
        claims: dict[tuple[str, str | None], dict[str, list[dict[str, Any]]]] = {}
        for card in self.cards:
            found = self._targets(card, holders)
            target = self._target(card, found, say=True) if found else None
            if target is not None:
                ranks = claims.setdefault(target, {"current": [], "older": []})
                ranks["current" if self._current(card) else "older"].append(card)
        for target in sorted(claims, key=_order):
            self._place(target, claims[target])

    def _place(self, target: tuple[str, str | None], ranks: dict[str, list[dict[str, Any]]]) -> None:
        """One card as the sheet of a state, where the page and Direction would take the same one: the only drawn card,
        or the only card when none is drawn. Otherwise none is, and the cards are noted. Older cards are offered only
        where no card of the current glossary is."""
        key, state = target
        cards = ranks["current"] or ranks["older"]
        drawn = [c for c in cards if c["drawn"]]
        chosen = drawn[0] if len(drawn) == 1 else cards[0] if len(cards) == 1 else None
        if len(cards) > 1:
            self._note(CARD_TWICE, recordKey=key, stateKey=state, cardIds=[c["cardId"] for c in cards],
                       placedCardId=chosen["cardId"] if chosen else None)
        if ranks["current"] and ranks["older"]:
            self._note(SHEET_TAKEN, recordKey=key, stateKey=state, cardIds=[c["cardId"] for c in ranks["older"]],
                       sheetCardId=chosen["cardId"] if chosen else None)
        if chosen is None:
            return
        entry = self.work[key]
        holder = entry["record"] if state is None else next(s for s in entry["record"]["states"] if s["stateKey"] == state)
        sheet = {"cardId": chosen["cardId"]}
        if holder["sheet"] == sheet:
            return
        reached = sorted(k for k in chosen["keys"] if target in self._holders().get(k, set()))
        if not entry["new"]:
            self.held_back.append(_held(SHEET, reached[0] if reached else None, key, state, card_id=chosen["cardId"],
                                        why=EXISTING_RECORD))
            return
        holder["sheet"] = sheet
        self.sheets.append({"recordKey": key, "stateKey": state, "cardId": chosen["cardId"], "ids": reached})

    def _unreached(self) -> None:
        """A card with no picture that no ID reaches and the current glossary does not name: the page offers it nowhere."""
        holders = self._holders()
        for card in self.cards:
            if not card["drawn"] and not self._current(card) and not self._targets(card, holders):
                self._note(CARD_UNREACHED, cardId=card["cardId"], ids=card["keys"])

    # --- phase 2: the older cards, by M1-4 again -------------------------------------------------------

    def _phase2(self) -> None:
        """Decision 1 (P1): M1-4's replay "B, then A". The IDs of the older cards (drawn, and holding no ID of the
        current glossary) are resolved by M1-4 a second time, against the records so far. An ID a card of the current
        glossary also holds is that card's sheet link, and is left out. The set is the same whatever an earlier import
        wrote, so M1-4 holds what it placed before.

        M1-4 reads the **whole** glossary before, as in its replay, so the doubts it draws from the rest of an entry or
        of the run hold here too, such as two IDs of one age in one entry (``SEVERAL_IDS``) and two entries of one
        name (``SEVERAL_ENTRIES``). Only what it says of the older cards' IDs is used: any other ID of that glossary is
        not this import's (review 5.7, M-1). An older card's ID
        the glossary before does not list comes in with no name, and M1-4 always asks about it. **Phase 2 never makes
        a record**: what M1-4 would call new is asked, as not in the glossary."""
        linked = {key for card in self.cards if self._current(card) for key in card["keys"]}
        older = [card for card in self.cards if card["drawn"] and not self._current(card)]
        wanted = {key for card in older for key in card["keys"]} - linked
        if not wanted:
            return
        card_of: dict[str, dict[str, Any]] = {}
        for card in older:
            for key in card["keys"]:
                card_of.setdefault(key, card)
        listed = {v["id"] for entry in resolver.entries(self.previous) for v in entry["ids"]}
        unnamed = [{"id": key, "type": _CARD_TYPE[card_of[key]["kind"]], "name": ""} for key in sorted(wanted - listed)]
        found = resolver.resolve(resolver.entries(self.previous, unnamed), self._known(), answers=self.answers)
        self.placed.extend({"id": i["id"], "recordKey": i["recordKey"], "stateKey": i["stateKey"], "how": HELD,
                            "from": i["from"]} for i in found["held"] if i["id"] in wanted)
        self._attach([i for i in found["attached"] if i["id"] in wanted], ATTACHED)
        for entry in found["new"]:
            ids = [v for v in entry["ids"] if v["id"] in wanted]
            if ids:
                question = {**{k: entry[k] for k in ("name", "type", "role", "from")},
                            "ids": [{**v, "why": resolver.NO_MATCH, "candidates": []} for v in ids]}
                self.questions.append({"question": question, "source": "card", "cardIds": [], "why": NOT_IN_GLOSSARY,
                                       "hints": []})
        for q in found["questions"]:
            ids = [v for v in q["ids"] if v["id"] in wanted]
            if ids:
                self.questions.append({"question": {**q, "ids": ids}, "source": "card", "cardIds": [], "why": None,
                                       "hints": []})
        self._skip([s for s in found["skipped"] if s["id"] in wanted], {key: card["cardId"] for key, card in card_of.items()})
        self.notes.extend({**n, "phase": 2} for n in found["notes"])

    # --- identity records ------------------------------------------------------------------------------

    def _identity(self) -> None:
        """What the identity records say, by script ID, once every ID is placed:

        - decision 5: an age note on an ID's state of a record this plan makes is a ``suggest`` of its apparent age,
          in Korean when it has Hangul, else in English. Two notes that differ for one state are both held back;
        - decision 3: "face never shown" is held back for M3. A rule is the whole record's, and this one is one ID's;
        - decision 4: the base (``inheritsFrom``) is held back as a visual reference, which only the owner sets. It is
          a hint on a question about the ID, and a note where base and character stand for two records."""
        holders = self._holders()

        def one(script_id: str) -> tuple[str | None, str | None]:
            at = holders.get(script_id, set())
            return next(iter(at)) if len(at) == 1 else (None, None)

        notes: dict[tuple[str, str], list[tuple[str, str]]] = {}
        for entity, said in sorted(self.identity.items()):
            key, state = one(entity)
            self.held_back.extend(_held(FACE_HIDDEN, entity, key, state, text=hidden, why=FOR_M3)
                                  for hidden in said["faceHidden"])
            if said["base"]:
                base_key, base_state = one(said["base"])
                self.held_back.append(_held(VISUAL_REFERENCE, entity, base_key, base_state, base=said["base"],
                                            why=OWNER_ONLY))
                if key and base_key and base_key != key:
                    self._note(IDENTITY_SPLIT, id=entity, base=said["base"], recordKeys=sorted({key, base_key}))
                if key is None and base_key:
                    hint = {"recordKey": base_key, "stateKey": base_state, "why": BY_IDENTITY_BASE}
                    if self.age_variants:
                        # CC-12: the answer the link suggests, for the owner to give or not: a new age of that person
                        hint[SUGGESTED] = {"answer": "same", "recordKey": base_key, "states": {entity: None}}
                    self.hints.setdefault(entity, []).append(hint)
            if not said["ageNote"]:
                continue
            if key is None or state is None:
                self.held_back.append(_held(AGE_NOTE, entity, key, state, text=said["ageNote"], why=NOT_PLACED))
            else:
                notes.setdefault((key, state), []).append((entity, said["ageNote"]))
        for (key, state), said in sorted(notes.items(), key=lambda item: _order(item[0])):
            if len({facts.plain(note) for _, note in said}) > 1:
                self.held_back.extend(_held(AGE_NOTE, i, key, state, text=note, why=DIFFER) for i, note in said)
                continue
            note = said[0][1]
            text = {"ko" if _HANGUL.search(note) else "en": note}
            entry = self.work[key]
            if entry["new"]:
                self.ops.setdefault(key, []).append({"op": "suggest", "where": f"states.{state}.apparentAge", "text": text})
                continue
            stands = next(s for s in entry["record"]["states"] if s["stateKey"] == state)["appearance"].get("apparentAge")
            if not (stands and stands.get("text") and facts.same_text(stands["text"], text)):
                self.held_back.extend(_held(AGE_NOTE, i, key, state, text=n, why=EXISTING_RECORD) for i, n in said)

    # --- questions -----------------------------------------------------------------------------------

    def _wrap_questions(self) -> None:
        """Each question with the cards its IDs have, and what the cards and identity records hint. M1-4's question is
        kept whole, so M1-9 answers it with ``resolver.answer`` as it is."""
        holders = self._holders()
        for wrapper in self.questions:
            asked = {v["id"] for v in wrapper["question"]["ids"]}
            mine = [c for c in self.cards if set(c["keys"]) & asked]
            wrapper["cardIds"] = sorted({*wrapper["cardIds"], *(c["cardId"] for c in mine)})
            hints = [*wrapper["hints"], *(h for i in sorted(asked) for h in self.hints.get(i, []))]
            for card in mine:
                found = self._targets(card, holders)
                target = self._target(card, found, say=False) if found else None
                if target is not None:
                    hints.append({"recordKey": target[0], "stateKey": target[1], "why": BY_SHEET_LINK})
            wrapper["hints"] = _unique(hints)

    # --- what is handed out ----------------------------------------------------------------------------

    def _requests(self) -> list[dict[str, Any]]:
        """For each record this plan makes: its ``create``, then the ``change`` with its suggestions, back to back. Without
        a ``requestId``: that is the caller's."""
        out: list[dict[str, Any]] = []
        for key in self.order:
            entry = self.work[key]
            if not entry["new"]:
                continue
            out.append({"kind": "create", "recordKey": key, "content": entry["record"], "reason": CREATE_REASON})
            if self.ops.get(key):
                out.append({"kind": "change", "recordKey": key, "decisions": 1, "ops": self.ops[key],
                            "reason": SUGGEST_REASON})
        return out

    def _links(self) -> list[dict[str, Any]]:
        """Whole links, only those that are not as Step 3 holds them."""
        return [self.work[k]["link"] for k in self.order if self.work[k]["new"] or self.work[k]["link"] != self.work[k]["stored"]]

    def _check(self) -> None:
        """What is handed out is checked as M1-2 reads it: each record's shape (``records.record_errors``), each link
        against its record (``records.link_errors``), no fact in a record this plan makes, and no ID conflict the plan
        adds. A plan that fails is never handed out (``ImportRefused("PLAN")``).

        **This is not the Store's check, and a plan handed out is not promised to be one the Store takes.** The Store's
        limits (the Store planner's ``Limits``, owner decision 7) are not applied here; this module may not import the
        Store planner. Among them: a name, label, alias, key or ID of at most 200 characters; at most 50 states in a
        record; a fact's text of at most 1,000 characters; at most 200 IDs in a link; a request of at most 256 KB. An
        entry with a long name or many IDs, a long age note, or a card with many links gives a plan past one of them.

        **M1-7 must check the whole plan against every Store limit before it writes anything**: each request through
        the Store planner, each link through ``store.link_errors``. If any part fails, nothing of the plan is written:
        a partial import is not acceptable (review 5.7, M-2)."""
        broken = []
        for key in self.order:
            entry = self.work[key]
            found = records.record_errors(entry["record"]) + records.link_errors(entry["link"], entry["record"],
                                                                                  from_series=False)
            if entry["new"] and not _no_fact(entry["record"]):
                found.append("FACT")
            broken += [f"{key}:{f}" for f in found]
        conflicts = records.id_conflicts(self.work[k]["link"] for k in self.order)
        broken += [f"ID_CONFLICT:{c['id']}" for c in conflicts if c not in self.conflicts_before]
        if broken:
            raise ImportRefused("PLAN", ", ".join(broken))


def _order(target: tuple[str, str | None]) -> tuple[str, str]:
    return target[0], target[1] or ""


def _unique(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for item in items:
        if item not in out:
            out.append(item)
    return sorted(out, key=lambda i: json.dumps(i, sort_keys=True, ensure_ascii=False))


def _held(what: str, script_id: str | None, key: str | None, state: str | None, *, why: str, text: str | None = None,
          base: str | None = None, card_id: str | None = None) -> dict[str, Any]:
    """One thing held back, in one shape whatever it is."""
    return {"what": what, "id": script_id, "recordKey": key, "stateKey": state, "text": text, "base": base,
            "cardId": card_id, "why": why}


def _no_fact(record: dict[str, Any]) -> bool:
    """A record made here holds no fact: every field of a look, a behaviour and a rule is empty."""
    if record["kind"] in records.WITH_STATES:
        return (record["shared"] == {} and all(v == [] for v in record["behaviour"].values()) and record["visibility"] == []
                and all(s["appearance"] == {} for s in record["states"]))
    return record.get("look", {}) == {} and record.get("size") is None

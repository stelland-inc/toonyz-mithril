"""Step 3 character cards filled from the script (owner decision 2026-12-19). Pure: no I/O.

One paid text call reads the story and the script once for every card that still lacks something, and answers each field
with one of two things (``app/services/rc3_step3_fill.py`` runs it, only after the person confirmed the cost):

- **stated**: the story says it. It comes with its quote. Code checks the quote against the story's own paragraphs
  (``rc3_step3_facts.check_quote``); a quote that is not there makes it a guess, whatever the model called it. A stated
  value is written to the card as a story fact (``state``), in the model's name.
- **guess**: the story does not say it, and the model worked out what fits this person (age, role, how they live, what
  they do, the period). A guess is never written by itself: it is kept beside the cards, and goes on a card, as a
  suggestion, only when the person presses "Let AI fill it in". That press is free: the guess was paid for already.

Nothing here approves anything, and a field that already holds something is never touched. Lists (marks, accessories) are
only ever stated, never guessed: an invented scar is worse than none.
"""

from __future__ import annotations

from typing import Any

from app.core import english_quotes
from app.core import rc3_step3_facts as facts
from app.core import rc3_step3_readiness as readiness
from app.core import rc3_step3_records as records

STAGE = "rc3_character_cards"
TASK = "story_reasoning"
FILE_NAME = "step3_character_cards.json"

STATED, GUESS = "stated", "guess"
OPTIONAL = ("face", "skin")  # asked for, never required: a drawing is better with them
LISTS = records.APPEARANCE_LISTS
FIELDS = (*readiness.REQUIRED, *OPTIONAL, records.GENDER, *LISTS)
_GENDERS = {text["en"]: dict(text) for text in records.GENDERS}
MOST_TEXT = 240  # characters of one value, in one language
MOST_STORY = 90_000  # characters of story sent; past it, only the paragraphs near a person's name
MOST_LIST = 6  # stated marks, or accessories, of one version


def _open(fact: Any) -> bool:
    """Whether a field holds nothing at all: only such a field is filled."""
    return not isinstance(fact, dict) or fact.get("origin") in (None, facts.UNKNOWN)


def where_of(state_key: str, field: str) -> str:
    """The place of a field on a card. Gender is kept once for the person, as the page shows it."""
    return f"shared.{field}" if field == records.GENDER else f"states.{state_key}.{field}"


def wanted(record: dict[str, Any], state: dict[str, Any]) -> list[str]:
    """The fields of one age of a person that hold nothing yet. [] for a version that is no age: an outfit or a condition
    says only what differs, and the person writes that."""
    if state["kind"] != records.AGE:
        return []
    own, shared = state.get("appearance") or {}, record.get("shared") or {}
    out = [field for field in (*readiness.REQUIRED, *OPTIONAL) if _open(own.get(field)) and _open(shared.get(field))]
    if _open(shared.get(records.GENDER)) and _open(own.get(records.GENDER)):
        out.append(records.GENDER)
    return out + [field for field in LISTS if not own.get(field) and not shared.get(field)]


def targets(known: list[dict[str, Any]], only: list[str] | None = None) -> list[dict[str, Any]]:
    """What the call is asked for: each person of the episode (``known``: ``[{record, link}]``) with the ages an ID stands
    for and the fields still open there. ``only``: these records. A person with nothing open is left out."""
    out = []
    for item in known:
        record, link = item["record"], item["link"]
        if record["kind"] not in records.WITH_STATES or (only is not None and record["recordKey"] not in only):
            continue
        versions = []
        for state in record.get("states") or []:
            fields = wanted(record, state)
            if any(field not in LISTS for field in fields):
                versions.append({"stateKey": state["stateKey"], "ageCategory": state["ageCategory"], "fields": fields,
                                 "known": known_values(record, state)})
        if versions:
            out.append({"recordKey": record["recordKey"], "name": dict(record["names"]["display"]),
                        "role": (record.get("role") or {}).get("value"), "ids": [e["id"] for e in link["ids"]],
                        "versions": versions})
    return out


def known_values(record: dict[str, Any], state: dict[str, Any]) -> dict[str, dict[str, str]]:
    """What a card already says of an age, for the model to agree with: its own values, then the person's shared ones."""
    out: dict[str, dict[str, str]] = {}
    for holder in (state.get("appearance") or {}, record.get("shared") or {}):
        for field, fact in holder.items():
            if field in out or isinstance(fact, list) or _open(fact):
                continue
            text = (fact.get("override") or {}).get("text") or fact.get("text")
            if text:
                out[field] = dict(text)
    return out


# --- what is sent -------------------------------------------------------------------------------------------------


def story_of(paragraphs: list[dict[str, str]], people: list[dict[str, Any]], most: int = MOST_STORY) -> list[dict[str, str]]:
    """The story's paragraphs, whole when they fit; else those that name a person asked about and their neighbours, in
    order, up to ``most`` characters."""
    if sum(len(p["text"]) for p in paragraphs) <= most:
        return [{"id": p["id"], "text": p["text"]} for p in paragraphs]
    words = {facts.plain(w) for person in people for w in (*person["name"].values(), *person["ids"]) if w}
    near: set[int] = set()
    for n, paragraph in enumerate(paragraphs):
        if any(word in facts.plain(paragraph["text"]) for word in words):
            near |= {n - 1, n, n + 1}
    out, size = [], 0
    for n, paragraph in enumerate(paragraphs):
        if n in near and size + len(paragraph["text"]) <= most:
            out.append({"id": paragraph["id"], "text": paragraph["text"]})
            size += len(paragraph["text"])
    return out


def build_payload(people: list[dict[str, Any]], paragraphs: list[dict[str, str]], *, glossary: Any = None,
                  story_pack: Any = None) -> dict[str, Any]:
    """The call's input: each person with what is known and what is asked, what Steps 1 and 2 already wrote of them, and
    the story's paragraphs with their numbers."""
    notes: dict[str, list[str]] = {}

    def note(script_id: Any, text: Any) -> None:
        for piece in text if isinstance(text, list) else [text]:
            if isinstance(script_id, str) and isinstance(piece, str) and piece.strip():
                notes.setdefault(script_id, []).append(piece.strip())

    for entity in glossary if isinstance(glossary, list) else []:
        for variant in (entity.get("variants") or []) if isinstance(entity, dict) else []:
            if isinstance(variant, dict):
                note(variant.get("id"), variant.get("description"))
    for entity in (story_pack or {}).get("entities") or [] if isinstance(story_pack, dict) else []:
        if isinstance(entity, dict):
            note(entity.get("entity_id"), entity.get("facts"))
    return {
        "people": [{
            "person_id": person["recordKey"], "name": person["name"], "role": person["role"], "ids_in_story": person["ids"],
            "notes": [text for script_id in person["ids"] for text in notes.get(script_id, [])][:20],
            "versions": [{"version_id": v["stateKey"], "life_stage": v["ageCategory"], "already_on_card": v["known"],
                          "fields": v["fields"]} for v in person["versions"]],
        } for person in people],
        "story": story_of(paragraphs, people),
    }


# --- what comes back ----------------------------------------------------------------------------------------------


def reply_errors(reply: Any) -> list[str]:
    """What is wrong with the shape of a reply ([]: nothing). What it says is judged by ``read_reply``, entry by entry."""
    if not isinstance(reply, dict) or not isinstance(reply.get("people"), list):
        return ["the reply has no people"]
    out = []
    for n, person in enumerate(reply["people"]):
        if not isinstance(person, dict) or not isinstance(person.get("person_id"), str) or not isinstance(
                person.get("versions"), list):
            out.append(f"people[{n}] is no person with versions")
    return out[:20]


def _text(entry: dict[str, Any], field: str) -> dict[str, str] | None:
    """A value as a card stores it: both languages, short, and a gender only in the words the records know."""
    ko, en = (" ".join(str(entry.get(k) or "").split()) for k in ("ko", "en"))
    if field == records.GENDER:
        return _GENDERS.get(en.lower())
    text = {k: v[:MOST_TEXT].strip() for k, v in (("ko", ko), ("en", en)) if v}
    # A drawing is told the English words: a value without them would be no use to it.
    return text if "en" in text and facts.is_text(text) else None


def read_reply(reply: dict[str, Any], people: list[dict[str, Any]], paragraphs: list[dict[str, str]],
               episode: str) -> dict[str, dict[str, dict[str, Any]]]:
    """``{recordKey: {stateKey: {"stated": [{field, text, quote, paragraph}], "guesses": {field: text}}}}``: only what was
    asked, each field once, each stated value with a quote that is in the story (else it counts as a guess)."""
    asked = {p["recordKey"]: {v["stateKey"]: v["fields"] for v in p["versions"]} for p in people}
    out: dict[str, dict[str, dict[str, Any]]] = {}
    for person in reply["people"]:
        versions = asked.get(person["person_id"], {})
        for version in person["versions"]:
            state_key = version.get("version_id") if isinstance(version, dict) else None
            fields = versions.get(state_key)
            if not fields or not isinstance(version.get("fields"), list):
                continue
            kept = out.setdefault(person["person_id"], {}).setdefault(state_key, {"stated": [], "guesses": {}})
            for entry in version["fields"]:
                field = entry.get("field") if isinstance(entry, dict) else None
                text = _text(entry, field) if field in fields else None
                if text is None:
                    continue
                several = field in LISTS
                there = [s for s in kept["stated"] if s["field"] == field]
                if (there and not several) or field in kept["guesses"] or (several and (
                        len(there) >= MOST_LIST or any(facts.same_text(s["text"], text) for s in there))):
                    continue
                evidence = None
                if entry.get("basis") == STATED:
                    said = english_quotes.as_printed(entry.get("quote"), entry.get("paragraph"), paragraphs)
                    evidence, _ = facts.check_quote(said, entry.get("paragraph"), episode, paragraphs)
                if evidence and len(evidence["quote"]) <= 400:
                    kept["stated"].append({"field": field, "text": text, "quote": evidence["quote"],
                                           "paragraph": evidence["paragraph"]})
                elif not several:
                    kept["guesses"][field] = text
    return {key: {s: v for s, v in found.items() if v["stated"] or v["guesses"]} for key, found in out.items()}


# --- what goes on a card ------------------------------------------------------------------------------------------


def _holder(record: dict[str, Any], state_key: str, field: str) -> Any:
    if field == records.GENDER:
        return (record.get("shared") or {}).get(field)
    state = next((s for s in record.get("states") or [] if s["stateKey"] == state_key), None)
    return None if state is None else (state.get("appearance") or {}).get(field)


def _has_state(record: dict[str, Any], state_key: str) -> bool:
    return any(s["stateKey"] == state_key for s in record.get("states") or [])


def stated_ops(record: dict[str, Any], found: dict[str, dict[str, Any]], episode: str) -> list[dict[str, Any]]:
    """The operations that write what the story states on a card as it stands now: only where it still holds nothing."""
    ops, said = [], set()
    for state_key, read in found.items():
        if not _has_state(record, state_key):
            continue
        for item in read["stated"]:
            field, where = item["field"], where_of(state_key, item["field"])
            held = _holder(record, state_key, field)
            if (held if field in LISTS else not _open(held)) or (where in said and field not in LISTS):
                continue
            said.add(where)
            ops.append({"op": "state", "where": f"{where}[+]" if field in LISTS else where, "text": item["text"],
                        "quote": item["quote"], "paragraph": item["paragraph"], "episode": episode})
    return ops


def guess_ops(record: dict[str, Any], guesses: dict[str, dict[str, dict[str, str]]],
              state_key: str | None = None) -> list[dict[str, Any]]:
    """The operations that put the kept guesses on a card as suggestions: only where it still holds nothing, and never
    words the person refused there before. ``state_key``: that version only."""
    ops, said = [], set()
    for key, fields in guesses.items():
        if (state_key is not None and key != state_key) or not _has_state(record, key):
            continue
        for field, text in fields.items():
            where, held = where_of(key, field), _holder(record, key, field)
            if field in LISTS or not _open(held) or where in said:
                continue
            refused = [o["value"]["text"] for o in (held or {}).get("others") or [] if o.get("kind") == facts.REJECTED]
            if any(facts.same_text(text, old) for old in refused if old):
                continue
            said.add(where)
            ops.append({"op": "suggest", "where": where, "text": dict(text)})
    return ops


def open_guesses(record: dict[str, Any], guesses: dict[str, dict[str, dict[str, str]]]) -> dict[str, list[str]]:
    """For the page: per version, the fields a kept guess could fill now."""
    out: dict[str, list[str]] = {}
    for op in guess_ops(record, guesses):
        for key in guesses:
            if op["where"].startswith(f"states.{key}."):
                out.setdefault(key, []).append(op["where"].rsplit(".", 1)[1])
    gender = next((key for key, fields in guesses.items() if records.GENDER in fields), None)
    if gender and any(op["where"] == f"shared.{records.GENDER}" for op in guess_ops(record, guesses)):
        out.setdefault(gender, []).append(records.GENDER)
    return out

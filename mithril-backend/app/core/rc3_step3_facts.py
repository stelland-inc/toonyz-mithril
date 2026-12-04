"""Step 3 M1 (S3-101): one fact of a Step 3 record, and where it came from. Pure: no I/O, and wired into nothing.

The Step 3 proposal (revision 3, 2026-11-22), sections 4.3 and 5.3. A fact is one field of a record (an eye colour, an
outfit) together with its origin. Only the first two origins are canon:

- ``source``: the story says it. It carries a quote that code found in the text of the episode it names;
- ``design``: a person decided it;
- ``suggested``: a model, a read of a picture or a script proposed it. It is shown for review and used by nothing;
- ``unknown``: the story does not say and nobody decided.

Rules, kept by every function here (``rc3_step3_versions`` changes a fact by these functions only):
- a model writes ``suggested``, or ``source`` with a quote that is checked. A ``design`` fact by anything but a person
  is refused. A read of a picture and a script (records made from old data) only ever suggest;
- a story fact whose quote is not found is stored as a suggestion, marked ``unverified`` with what was claimed. A quote
  that is found proves that the words are in the text, not that they support the fact;
- a story fact is never overwritten or erased (confirmed by the owner, 2026-11-22). A design that differs is an
  ``override`` beside it, with a reason. What was once said stays in ``others``: a suggestion that was accepted, edited
  or rejected, an override that was replaced or withdrawn, and every other story statement;
- two story statements that say different things are a conflict until the owner chooses. Until then neither is used;
- a fact has no "applies only here": a moment belongs to the scene, and a list of paragraphs to the episode's link.
  The shape is closed, and evidence names one paragraph of one episode.

Every function returns a new fact and leaves its input alone. Who is asking is the caller's: ``by`` is written by the
server, never taken from a request. Measurements have their own rule (S3-310) and are not checked here. A story fact
found for a field that holds a design or a suggestion is the proposal step's to place (S3-105).

Writers: ``owner:<uid>`` (as ``rc3_bible_bindings.owner_actor`` writes it), ``model:<step>``, ``read:<picture>``,
``script:<name>``. A person is written as ``owner:<uid>``, whoever that person is: which uid may approve is not decided
here (the approver of characters, groups and props is an open decision) and is checked where a version is approved.
"""

from __future__ import annotations

import copy
import hashlib
import re
import unicodedata
from datetime import datetime
from typing import Any

SOURCE, DESIGN, SUGGESTED, UNKNOWN = "source", "design", "suggested", "unknown"
ORIGINS = (SOURCE, DESIGN, SUGGESTED, UNKNOWN)

OWNER, MODEL, READ, SCRIPT = "owner", "model", "read", "script"
WRITERS = (OWNER, MODEL, READ, SCRIPT)
UNKNOWN_WRITER = "unknown"
_SUGGEST_ONLY = (READ, SCRIPT)

LANGUAGES = ("ko", "en")

# Why a claimed quote is not evidence.
QUOTE_MISSING = "QUOTE_MISSING"
QUOTE_NOT_FOUND = "QUOTE_NOT_FOUND"
QUOTE_PARAGRAPH_UNCLEAR = "QUOTE_PARAGRAPH_UNCLEAR"
QUOTE_CODES = (QUOTE_MISSING, QUOTE_NOT_FOUND, QUOTE_PARAGRAPH_UNCLEAR)

# What ``others`` keeps.
ACCEPTED, EDITED, REJECTED = "accepted", "edited", "rejected"
OVERRIDDEN, DISAGREES, REPEATS = "override", "disagrees", "repeats"
OTHER_KINDS = (ACCEPTED, EDITED, REJECTED, OVERRIDDEN, DISAGREES, REPEATS)
_STORY_KINDS = (OVERRIDDEN, DISAGREES, REPEATS)

# One paragraph of one episode's text, as ``rc3_script.split_paragraphs`` numbers it, and its fingerprint.
PARAGRAPH = re.compile(r"P(?!0+$)[0-9]{4,9}")
FINGERPRINT = re.compile(r"[0-9a-f]{64}")
EPISODE = re.compile(r"[A-Za-z0-9_-]{1,128}")
_TIME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,6})?(Z|[+-][0-9]{2}:[0-9]{2})")
# Letters by their category that show nothing.
_INVISIBLE = frozenset("\u115f\u1160\u3164\uffa0\u2800")

_KEPT = ("text", "origin", "evidence", "by", "at", "suggestedBy", "unverified")
_KEYS = frozenset((*_KEPT, "override", "others"))
_EVIDENCE_KEYS = frozenset({"episode", "paragraph", "fingerprint", "quote"})
_CLAIM_KEYS = frozenset({"code", "episode", "paragraph", "quote"})
_OVERRIDE_KEYS = frozenset({"text", "by", "at", "reason"})
_OTHER_KEYS = frozenset({"kind", "value", "by", "at", "reason", "settled", "earlier"})
_DECISION_KEYS = frozenset({"by", "at", "reason"})


class FactError(ValueError):
    """A refused change. ``code`` names the rule."""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code


# --- small checks --------------------------------------------------------------------------------


def storable(text: str) -> bool:
    """Whether a string can be written (a lone surrogate cannot)."""
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def filled(value: Any) -> bool:
    """A string with something to see in it, that can be stored."""
    return isinstance(value, str) and storable(value) and any(
        unicodedata.category(c)[0] in "LNPS" and c not in _INVISIBLE for c in value)


def is_time(value: Any) -> bool:
    """An ISO 8601 moment with its time zone, in the one form the server writes it."""
    if not isinstance(value, str) or not _TIME.fullmatch(value):
        return False
    try:
        datetime.fromisoformat(value)
    except ValueError:
        return False
    return True


def writer_kind(by: Any) -> str:
    """``owner`` | ``model`` | ``read`` | ``script``; ``unknown`` for anything else, and for a writer with no name."""
    kind, _, name = str(by if isinstance(by, str) else "").partition(":")
    return kind if kind in WRITERS and filled(name) else UNKNOWN_WRITER


def plain(text: Any) -> str:
    """The form texts are compared in: NFC, every run of whitespace one space. Nothing else is forgiven."""
    return " ".join(unicodedata.normalize("NFC", text if isinstance(text, str) else "").split())


def is_text(text: Any) -> bool:
    """``{"ko", "en"}``, either or both, no other key, nothing blank."""
    return isinstance(text, dict) and bool(text) and all(k in LANGUAGES and filled(v) for k, v in text.items())


def same_text(a: dict[str, str], b: dict[str, str]) -> bool:
    """Whether two texts say the same: every language they share matches, and they share one."""
    shared = [k for k in LANGUAGES if k in a and k in b]
    return bool(shared) and all(plain(a[k]) == plain(b[k]) for k in shared)


def _differ(a: dict[str, str], b: dict[str, str]) -> bool:
    """Whether two texts contradict each other: a language they share does not match."""
    return any(k in a and k in b and plain(a[k]) != plain(b[k]) for k in LANGUAGES)


def _clean_text(text: Any) -> dict[str, str]:
    """The text as stored: blank languages dropped, ends trimmed. Refused when nothing is left to see."""
    if not isinstance(text, dict) or any(k not in LANGUAGES or not isinstance(v, str) for k, v in text.items()):
        raise FactError("TEXT", "a fact's text is {ko, en}, as strings")
    cleaned = {k: text[k].strip() for k in LANGUAGES if text.get(k, "").strip()}
    if not is_text(cleaned):
        raise FactError("TEXT", "a fact needs a text in Korean or English")
    return cleaned


def _require_writer(by: Any) -> str:
    kind = writer_kind(by)
    if kind == UNKNOWN_WRITER:
        raise FactError("WRITER", f"unknown writer {by!r}")
    return kind


def _require_at(at: Any) -> None:
    if not is_time(at):
        raise FactError("AT", "a fact records when it was written, with its time zone")


def _note(reason: Any) -> str:
    """A reason that may be left out, as it is stored."""
    if reason is None:
        return ""
    if not isinstance(reason, str) or not storable(reason):
        raise FactError("REASON", "a reason is words that can be stored")
    return reason.strip()


def _require_owner(by: Any, code: str, message: str) -> None:
    if writer_kind(by) != OWNER:
        raise FactError(code, message)


def _fact(origin: str, *, text: dict[str, str] | None = None, evidence: dict[str, Any] | None = None,
          by: str | None = None, at: str | None = None, suggested_by: str | None = None,
          unverified: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"text": text, "origin": origin, "evidence": evidence, "by": by, "at": at, "suggestedBy": suggested_by,
            "unverified": unverified, "override": None, "others": []}


def _kept(fact: dict[str, Any]) -> dict[str, Any]:
    """What ``others`` keeps of a fact: the statement itself, without its own override and ``others``."""
    return {k: fact[k] for k in _KEPT}


def _other(kind: str, value: dict[str, Any], *, by: str, at: str, reason: str = "",
           settled: bool = True) -> dict[str, Any]:
    return {"kind": kind, "value": value, "by": by, "at": at, "reason": reason, "settled": settled, "earlier": []}


def _valid(fact: Any) -> dict[str, Any]:
    """A copy of a stored fact, refused when its shape is wrong, so a change never builds on a broken fact."""
    found = errors(fact)
    if found:
        raise FactError("SHAPE", ", ".join(found))
    return copy.deepcopy(fact)


# --- the quote -----------------------------------------------------------------------------------


def paragraph_fingerprint(text: str) -> str:
    """SHA-256 of a paragraph's text, so a reference can be found again after the numbers shift (section 9.2)."""
    return hashlib.sha256(plain(text).encode("utf-8")).hexdigest()


def check_quote(quote: Any, paragraph: Any, episode: Any,
                paragraphs: list[dict[str, str]]) -> tuple[dict[str, str] | None, str | None]:
    """``(evidence, None)`` when ``quote`` is in the text of ``episode``, else ``(None, why)``.

    ``paragraphs`` is that episode's text (``rc3_script.split_paragraphs``) and is the only text looked at; which text
    an episode's is (with or without Step 1's IDs written into it) is the caller's. The quote must stand in one
    paragraph, character for character, anywhere in it (also inside a word), and hold a letter or a digit; how long it
    must be is not decided. A quote that is not in the paragraph it claims but is in exactly one other is kept with the
    paragraph it is really in; in several others, where it is from cannot be told.
    """
    if not isinstance(episode, str) or not EPISODE.fullmatch(episode):
        raise FactError("EPISODE", "a story fact names the episode its quote is from")
    if not isinstance(paragraphs, list) or not all(
            isinstance(p, dict) and isinstance(p.get("id"), str) and PARAGRAPH.fullmatch(p["id"])
            and isinstance(p.get("text"), str) and storable(p["text"]) for p in paragraphs) or (
            len({p["id"] for p in paragraphs}) != len(paragraphs)):
        raise FactError("PARAGRAPHS", "an episode's text is a list of paragraphs, each with its own number")
    wanted = plain(quote)
    if not filled("".join(c for c in wanted if c.isalnum())):
        return None, QUOTE_MISSING
    holding = [p for p in paragraphs if wanted in plain(p["text"])]
    found = next((p for p in holding if p["id"] == paragraph), None)
    if found is None:
        if not holding:
            return None, QUOTE_NOT_FOUND
        if len(holding) > 1:
            return None, QUOTE_PARAGRAPH_UNCLEAR
        found = holding[0]
    return {"episode": episode, "paragraph": found["id"], "fingerprint": paragraph_fingerprint(found["text"]),
            "quote": quote.strip()}, None


# --- making a fact -------------------------------------------------------------------------------


def unknown() -> dict[str, Any]:
    """Not stated, and nobody decided."""
    return _fact(UNKNOWN)


def suggested(text: Any, *, by: str, at: str) -> dict[str, Any]:
    """A proposal for review. Nothing uses it."""
    _require_writer(by)
    _require_at(at)
    return _fact(SUGGESTED, text=_clean_text(text), by=by, at=at)


def design(text: Any, *, by: str, at: str, suggested_by: str | None = None) -> dict[str, Any]:
    """A person's decision. ``suggested_by``: what proposed it, when it began as a suggestion."""
    _require_owner(by, "DESIGN_BY_PERSON", "only a person decides a design; a model or a script suggests")
    _require_at(at)
    if suggested_by is not None:
        _require_writer(suggested_by)
    return _fact(DESIGN, text=_clean_text(text), by=by, at=at, suggested_by=suggested_by)


def source(text: Any, *, quote: Any, paragraph: Any, episode: str, paragraphs: list[dict[str, str]], by: str,
           at: str) -> dict[str, Any]:
    """What the story says, with its quote; a suggestion marked ``unverified`` when the quote is not found."""
    if _require_writer(by) in _SUGGEST_ONLY:
        raise FactError("SUGGESTION_ONLY", "a read of a picture and a script only suggest")
    _require_at(at)
    evidence, why = check_quote(quote, paragraph, episode, paragraphs)
    if evidence:
        return _fact(SOURCE, text=_clean_text(text), evidence=evidence, by=by, at=at)
    claimed = isinstance(paragraph, str) and PARAGRAPH.fullmatch(paragraph) is not None
    claim = {"code": why, "episode": episode, "paragraph": paragraph if claimed else "",
             "quote": quote.strip() if filled(quote) else ""}
    return _fact(SUGGESTED, text=_clean_text(text), by=by, at=at, unverified=claim)


# --- changing a fact -----------------------------------------------------------------------------


def _plain_fact(fact: dict[str, Any], code: str) -> dict[str, Any]:
    """A fact that brings no override and no history of its own, which would be lost where it is put."""
    made = _valid(fact)
    if made["override"] or made["others"]:
        raise FactError(code, "what is added brings no override and no history of its own")
    return made


def fill(fact: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    """A field that is not known gets a value, and keeps what was rejected for it before. A suggestion that was
    rejected is not suggested again."""
    current, made = _valid(fact), _plain_fact(new, "NOT_PLAIN")
    if current["origin"] != UNKNOWN or made["origin"] == UNKNOWN:
        raise FactError("NOT_UNKNOWN", "only a field that is not known is filled, and with a value")
    if made["origin"] == SUGGESTED and any(
            not _differ({k: o["value"]["text"][k]}, made["text"]) for o in current["others"]
            for k in LANGUAGES if k in o["value"]["text"] and k in made["text"]):
        raise FactError("ALREADY_REJECTED", "this was suggested before, in these words, and rejected")
    made["others"] = current["others"]
    return made


def accept(fact: dict[str, Any], *, by: str, at: str, text: Any = None) -> dict[str, Any]:
    """The owner takes a suggestion, as it is or with their own ``text``, which is then stored as they wrote it: it
    becomes their design. The suggestion, and what it claimed, is kept in ``others``."""
    current = _valid(fact)
    if current["origin"] != SUGGESTED:
        raise FactError("NOT_A_SUGGESTION", "only a suggestion is accepted")
    words = current["text"] if text is None else _clean_text(text)
    out = design(words, by=by, at=at, suggested_by=current["by"])
    edited = words != current["text"]
    out["others"] = [*current["others"], _other(EDITED if edited else ACCEPTED, _kept(current), by=by, at=at)]
    return out


def redesign(fact: dict[str, Any], text: Any, *, by: str, at: str) -> dict[str, Any]:
    """The owner changes their own design. An earlier text that was approved stays in the version that held it; one that
    never was is a draft, and is not kept."""
    current = _valid(fact)
    if current["origin"] != DESIGN:
        raise FactError("NOT_A_DESIGN", "only a design is changed; a story fact is overridden")
    out = design(text, by=by, at=at, suggested_by=current["suggestedBy"])
    out["others"] = current["others"]
    return out


def reject(fact: dict[str, Any], *, by: str, at: str, reason: str = "") -> dict[str, Any]:
    """The owner refuses a suggestion: the field is not known again, and the suggestion is kept as rejected."""
    current = _valid(fact)
    if current["origin"] != SUGGESTED:
        raise FactError("NOT_A_SUGGESTION", "only a suggestion is rejected; a story fact is never erased")
    _require_owner(by, "REVIEW_BY_PERSON", "only the owner rejects a suggestion")
    _require_at(at)
    out = unknown()
    out["others"] = [*current["others"], _other(REJECTED, _kept(current), by=by, at=at, reason=_note(reason))]
    return out


def override(fact: dict[str, Any], text: Any, *, by: str, at: str, reason: str) -> dict[str, Any]:
    """The owner decides differently from the story: the story fact stays as it is, and the design goes beside it."""
    current = _valid(fact)
    if current["origin"] != SOURCE:
        raise FactError("OVERRIDE_NEEDS_STORY_FACT", "only a story fact is overridden")
    _require_owner(by, "OVERRIDE_BY_PERSON", "only the owner decides differently from the story")
    _require_at(at)
    if not filled(reason):
        raise FactError("OVERRIDE_NEEDS_REASON", "a design that differs from the story needs a reason")
    cleaned = _clean_text(text)
    if same_text(cleaned, current["text"]):
        raise FactError("OVERRIDE_SAME_AS_STORY", "this is what the story says")
    if current["override"]:
        current["others"].append(_other(OVERRIDDEN, current["override"], by=by, at=at))
    current["override"] = {"text": cleaned, "by": by, "at": at, "reason": reason.strip()}
    return current


def withdraw_override(fact: dict[str, Any], *, by: str, at: str, reason: str) -> dict[str, Any]:
    """The owner goes back to what the story says. The override, and why it was withdrawn, stay in ``others``."""
    current = _valid(fact)
    if not current["override"]:
        raise FactError("NO_OVERRIDE", "nothing differs from the story here")
    _require_owner(by, "OVERRIDE_BY_PERSON", "only the owner withdraws their override")
    _require_at(at)
    if not filled(reason):
        raise FactError("OVERRIDE_NEEDS_REASON", "withdrawing an override needs a reason")
    current["others"].append(_other(OVERRIDDEN, current["override"], by=by, at=at, reason=reason.strip()))
    current["override"] = None
    return current


def add_statement(fact: dict[str, Any], second: dict[str, Any]) -> dict[str, Any]:
    """Another story statement about the same field. Nothing the story says is dropped: only the very same statement
    (its text and its evidence) adds nothing. One that says what is already said is kept as ``repeats``. One that says
    something else is an open conflict, also when the owner settled against the same words on other evidence."""
    current, new = _valid(fact), _plain_fact(second, "NOT_PLAIN")
    if current["origin"] != SOURCE or new["origin"] != SOURCE:
        raise FactError("NOT_STORY_STATEMENTS", "only two story facts can disagree")
    stated = [current, *(o["value"] for o in current["others"] if o["kind"] in (DISAGREES, REPEATS))]
    if any(v["text"] == new["text"] and v["evidence"] == new["evidence"] for v in stated):
        return current
    repeated = [o["value"]["text"] for o in current["others"] if o["kind"] == REPEATS]
    said = [current["text"], *(o["value"]["text"] for o in current["others"] if not o["settled"])]
    # It says the same as one of them, and contradicts nothing that says the same as that one.
    repeats = any(same_text(new["text"], text) and not any(
        same_text(again, text) and _differ(again, new["text"]) for again in repeated) for text in said)
    current["others"].append(_other(REPEATS if repeats else DISAGREES, _kept(new), by=new["by"], at=new["at"],
                                    settled=repeats))
    return current


def open_conflicts(fact: dict[str, Any]) -> list[dict[str, Any]]:
    """The story statements that disagree and were not decided yet (the shape lets nothing else be unsettled)."""
    return [copy.deepcopy(o) for o in fact["others"] if not o["settled"]]


def choose(fact: dict[str, Any], chosen: dict[str, Any] | None, *, by: str, at: str,
           reason: str = "") -> dict[str, Any]:
    """The owner says which story statement holds: ``chosen`` is its text (None: the one shown now). It may be one they
    settled against before. The others stay in ``others``. An override is the owner's design for the field and stays,
    whichever statement holds."""
    current = _valid(fact)
    waiting = [o for o in current["others"] if not o["settled"]]
    statements = [o for o in current["others"] if o["kind"] == DISAGREES]
    if not statements:
        raise FactError("NO_CONFLICT", "no story statements disagree")
    wanted = current["text"] if chosen is None else _clean_text(chosen)
    # The very words of a statement mean that statement. Other words mean the one they say the same as.
    meant = [o for o in [{"value": current}, *statements] if o["value"]["text"] == wanted] or [
        o for o in [{"value": current}, *statements] if same_text(wanted, o["value"]["text"])]
    if not meant:
        raise FactError("NOT_A_STATEMENT", "the chosen text is not one of the story's statements")
    if any(not same_text(o["value"]["text"], meant[0]["value"]["text"]) for o in meant):
        raise FactError("SEVERAL_STATEMENTS", "the chosen text is the same as several statements that differ")
    pick = None if meant[0]["value"] is current else meant[0]
    if pick is None and not waiting:
        raise FactError("NO_CONFLICT", "this statement holds already")
    _require_owner(by, "REVIEW_BY_PERSON", "only the owner settles a conflict")
    _require_at(at)
    note = _note(reason)
    for other in waiting:
        other.update(settled=True, by=by, at=at, reason=note)
    if pick is not None:
        before = _kept(current)
        if pick not in waiting:  # settled before: who decided then, when and why stays
            pick["earlier"].append({k: pick[k] for k in ("by", "at", "reason")})
        current.update(pick["value"])
        pick.update(value=before, by=by, at=at, reason=note)
        for other in statements:
            if other["value"]["text"] == current["text"]:  # the same words, on other evidence
                if other not in waiting:
                    other["earlier"].append({k: other[k] for k in ("by", "at", "reason")})
                other.update(kind=REPEATS, by=by, at=at, reason=note)
    return current


# --- reading a fact ------------------------------------------------------------------------------


def is_canon(fact: dict[str, Any] | None) -> bool:
    """A story fact or a design. Whether the record around it is approved is the record's."""
    return bool(fact) and fact.get("origin") in (SOURCE, DESIGN)


def value(fact: dict[str, Any] | None) -> dict[str, str] | None:
    """The text a later step may use, once the record is approved: the override where there is one, else a story fact
    or a design. None for a suggestion, for what is not known, and while story statements disagree."""
    if not is_canon(fact):
        return None
    if fact["override"]:
        return copy.deepcopy(fact["override"]["text"])
    return None if open_conflicts(fact) else copy.deepcopy(fact["text"])


def differs_from_story(fact: dict[str, Any] | None) -> bool:
    """An override that says something else than the story ("Differs from the story")."""
    return bool(fact and fact.get("override")) and not same_text(fact["override"]["text"], fact["text"])


# --- the shape -----------------------------------------------------------------------------------


def is_evidence(evidence: Any) -> bool:
    """The quote of one paragraph of one episode."""
    return (isinstance(evidence, dict) and set(evidence) == _EVIDENCE_KEYS and filled(evidence["quote"])
            and all(isinstance(evidence[k], str) and pattern.fullmatch(evidence[k]) is not None
                    for k, pattern in (("episode", EPISODE), ("paragraph", PARAGRAPH), ("fingerprint", FINGERPRINT))))


def _claim_ok(claim: Any) -> bool:
    return (isinstance(claim, dict) and set(claim) == _CLAIM_KEYS and claim["code"] in QUOTE_CODES
            and isinstance(claim["episode"], str) and EPISODE.fullmatch(claim["episode"]) is not None
            and isinstance(claim["paragraph"], str) and (claim["paragraph"] == "" or bool(
                PARAGRAPH.fullmatch(claim["paragraph"]))) and (claim["quote"] == "" or filled(claim["quote"])))


def _override_ok(override_: Any) -> bool:
    return (isinstance(override_, dict) and set(override_) == _OVERRIDE_KEYS and is_text(override_["text"])
            and writer_kind(override_["by"]) == OWNER and is_time(override_["at"]) and filled(override_["reason"]))


def _is_note(reason: Any) -> bool:
    return isinstance(reason, str) and storable(reason)


def _other_ok(other: Any) -> bool:
    if not isinstance(other, dict) or set(other) != _OTHER_KEYS:
        return False
    if other["kind"] not in OTHER_KINDS or not _is_note(other["reason"]) or not is_time(other["at"]):
        return False
    if not isinstance(other["settled"], bool) or writer_kind(other["by"]) == UNKNOWN_WRITER:
        return False
    if not isinstance(other["earlier"], list) or not all(
            isinstance(d, dict) and set(d) == _DECISION_KEYS and writer_kind(d["by"]) == OWNER and is_time(d["at"])
            and _is_note(d["reason"]) for d in other["earlier"]):
        return False
    # Only a statement that disagrees waits for a decision, and only a person decides or puts a statement aside. One
    # that repeats needs no decision.
    if not other["settled"] and other["kind"] != DISAGREES:
        return False
    if other["settled"] and other["kind"] != REPEATS and writer_kind(other["by"]) != OWNER:
        return False
    kept = other["value"]
    if other["kind"] == OVERRIDDEN:
        return _override_ok(kept)
    if not isinstance(kept, dict) or set(kept) != set(_KEPT):
        return False
    expected = SOURCE if other["kind"] in _STORY_KINDS else SUGGESTED
    return kept["origin"] == expected and not errors({**kept, "override": None, "others": []})


def errors(fact: Any) -> list[str]:
    """What is wrong with a stored fact, or []. Never raises, whatever it is given."""
    if not isinstance(fact, dict):
        return ["NOT_AN_OBJECT"]
    if set(fact) != _KEYS:
        return ["FIELDS"]
    origin = fact["origin"]
    if origin not in ORIGINS:
        return ["ORIGIN"]
    out: list[str] = []
    kind = writer_kind(fact["by"])
    if origin == UNKNOWN:
        if fact["text"] is not None or fact["by"] is not None or fact["at"] is not None:
            out.append("UNKNOWN_HAS_VALUE")
    else:
        if not is_text(fact["text"]):
            out.append("TEXT")
        if kind == UNKNOWN_WRITER:
            out.append("WRITER")
        if not is_time(fact["at"]):
            out.append("AT")
    if origin == DESIGN and kind != OWNER:
        out.append("DESIGN_BY_PERSON")
    if origin == SOURCE:
        if not is_evidence(fact["evidence"]):
            out.append("SOURCE_NEEDS_QUOTE")
        if kind in _SUGGEST_ONLY:
            out.append("SUGGESTION_ONLY")
    elif fact["evidence"] is not None:
        out.append("EVIDENCE_ONLY_ON_STORY_FACT")
    if fact["suggestedBy"] is not None and (origin != DESIGN or writer_kind(fact["suggestedBy"]) == UNKNOWN_WRITER):
        out.append("SUGGESTED_BY")
    if fact["unverified"] is not None and (origin != SUGGESTED or not _claim_ok(fact["unverified"])):
        out.append("UNVERIFIED")
    if fact["override"] is not None and (origin != SOURCE or not _override_ok(fact["override"])):
        out.append("OVERRIDE")
    if not isinstance(fact["others"], list) or not all(_other_ok(o) for o in fact["others"]):
        out.append("OTHERS")
    elif origin != SOURCE and any(o["kind"] in _STORY_KINDS for o in fact["others"]):
        out.append("STORY_ONLY_ON_STORY_FACT")
    return out

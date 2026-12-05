"""Step 3 M1-6 (S3-101), phase 1: what the store of records will write, planned. Pure: no I/O, and wired into nothing.

A caller sends a **request** (what is wanted, never a result). The store reads what it needs, asks ``plan`` here, and
writes what comes back. ``plan`` calls M1-3 (``rc3_step3_versions``), which decides; here are only the things a store
adds to it: addresses, the form of a stored document, a request done once, and the **limits** (owner decision 7,
2026-11-25). Reading and writing are phase 2; links and the resolver phase 3.

**Nothing here settles an open decision.** Where records live (Q13) is ``root``, given by the caller, either kind of it.
Who may decide (the approver) is ``owner_id``, given by the caller. The text a quote is checked against (D-1) is
``texts``, given by the caller; with none, M1-3 refuses every quote. The episode that is confirmed and where its link is
kept are ``episode`` and ``episode_root``, given by the caller. **An episode is a project** (U-2, confirmed by the owner on
2026-11-26): ``episode_root`` is ``projects/{id}`` and ``episode`` is exactly that ID, and the two are checked against each
other. None of them has a default, and a request cannot say any of them: what a quote in it names is only looked up in
``texts``.

**The form of a stored document** is ``{"doc", "meta"}``. ``doc`` is M1-3's document, exactly: one more field in it would
make the history unreadable. ``meta`` is the store's. Nothing is changed on reading, a number neither.

**Limits are refused, never cut**, and the answer names the field or the sum, the limit and the value. They are asked
here only, and never when a log is done again, so a limit that is changed later leaves every record readable. Three kinds
of writers meet them:

- *machines* (``model:``, ``script:``, ``read:``) stop first, at every line of a record: its documents, history and replay
  work (owner decision 7), and its fields and entries (lines of their own since owner decision C, 2026-11-26). They make a
  record grow;
- *people* go on deciding beyond that line. Every ``owner:<uid>`` writer gets the people's lines, not only the record's
  owner. That is no approver rule: who may decide is still open. This sorting of writers is to be revisited when the
  approver rule is decided, and reviewed before machine writes are enabled in M2 (owner decision C);
- *approve, discard and confirm are never refused for the size of a record, of its history or for its replay*, whoever
  holds the record up (owner condition 2). What a request itself says (its reason) is held to its limits;
- *settling a conflict* (owner decision A, 2026-11-26): the record's owner may settle open conflicts beyond the lines of
  size, history and replay, so that what M1-3 holds back for a conflict can be approved. Only a change by the owner that
  does nothing else: each place it touches holds an open conflict, is chosen once (``choose``) and may be overridden once
  beside it (``override``, which alone leaves the conflict open). A settle that opens a new version (nothing was pending)
  is allowed once after each approval, so that settling and discarding cannot go round without end. Firestore's own
  limits hold for it, and for the approval or the discard that can come after it.

A replay costs about 15 microseconds for each statement of a record at each entry of its log, whatever its bytes. So the
**work** of a history is summed: for every entry the statements in the record after it, and those in the fact each of its
operations touched. The sum a store keeps is shown and compared, and never trusted: it is made again from the log every
time. It is no bound of the time in every case: what is added to a list is compared with each item of it, a statement that
was chosen and chosen again keeps every time it was, and aliases and empty states cost a little; all of it counts nothing
(measured 2026-11-25: up to about 200 times as long).

**The three work limits are provisional** until phase 2 has measured the backend's machine (owner condition 1).
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.core import rc3_step3_facts as facts
from app.core import rc3_step3_records as records
from app.core import rc3_step3_versions as versions

# Raised when a rule of M1-1 to M1-4 changes: a store that meets a higher one only reads. 2: coordinator decision C4 adds
# the optional gender fact to a record (``rc3_step3_records.IDENTITY``), which code of rules 1 does not know. 3: planned
# links (CD-81, D-2) add places' links to an episode (``rc3_step3_records.place_link_errors``, matched by the resolver),
# which code of rules 2 does not know. Its reach (review PLR-1): every document code of rules 3 writes is stamped 3, so
# code of rules 2 refuses EVERY episode such code touched, a place-free one too (any link stamped 3: no questions, no
# resolve, no answer, no plan), and every write to a record holding a document stamped 3; it still reads records. Fail
# closed, nothing lost: a rollback leaves those projects read-only until the code is rolled forward. Every backend on one
# Firestore must run rules 3 or later (the register's switch facts).
RULES = 3
KB, MB = 1024, 1024 * 1024
FIRESTORE_DOCUMENT = MB  # what Firestore itself refuses
FIRESTORE_FIELDS = 20_000  # 40,000 index entries, two for each field counted the worst way, while ``doc`` is indexed
SETTLING = ("choose", "override")
_BYTES_PER_CHARACTER = 12  # the most one character takes as UTF-8, in any form it is equal to (U+1D160, decomposed)
_LONGEST_AT = "0000-00-00T00:00:00.000000+00:00"  # the longest time M1-1 takes
# What settling a conflict may go beyond: the lines of the application. Firestore's own (FIRESTORE_LIMIT) are never.
BEYOND = frozenset({"DOCUMENT_SIZE", "LEAVES", "HISTORY_SIZE", "WORK", "ENTRIES"})

CREATE, CHANGE, APPROVE, DISCARD, CONFIRM = "create", "change", "approve", "discard", "confirm"
CLOSING = (APPROVE, DISCARD, CONFIRM)


@dataclass(frozen=True)
class Limits:
    """Owner decision 7 (2026-11-25). Characters are counted in the composed form (NFC), so the same words count the same
    however they are typed; bytes are UTF-8; a document is counted as Firestore counts it."""

    text: int = 1000  # a fact's words, in each language, and what a rule says
    reason: int = 1000
    quote: int = 500
    word: int = 200  # names, labels, aliases, keys, IDs, writers, and whatever else is words
    operations: int = 100
    request: int = 256 * KB
    document_machine: int = 500 * KB
    document: int = 700 * KB
    history_machine: int = 6 * MB
    history: int = 10 * MB
    history_closing_note: int = 12 * MB  # a notice
    entries_machine: int = 900  # owner decision C (2026-11-26): room is left for people after machines stop
    entries: int = 1000
    work_machine: int = 25_000  # provisional
    work: int = 60_000  # provisional
    work_note: int = 15_000
    work_closing_note: int = 100_000  # provisional. A notice: nothing that closes is refused
    items: int = 200
    states: int = 50
    rules: int = 50
    aliases: int = 100
    link_ids: int = 200
    leaves_machine: int = 16_000  # owner decision C
    leaves: int = 18_000


LIMITS = Limits()
PROVISIONAL = ("work_machine", "work", "work_closing_note")  # until phase 2 has measured the backend's machine


def _short(value: Any, most: int = 600) -> Any:
    """What an answer says of a request or of a read, which may be anything: never long, and always JSON. Of a list its
    first 20 words or numbers; of anything else only what it is."""
    if isinstance(value, str):
        text = value.encode("utf-8", "replace").decode("utf-8")
        return text if len(text) <= most else f"{text[:most]}… and {len(text) - most} characters more"
    if value is None or isinstance(value, bool) or (isinstance(value, int) and abs(value) < 2**63):
        return value
    if isinstance(value, list):
        return [type(v).__name__ if isinstance(v, list) else _short(v, 100) for v in value[:20]]
    return type(value).__name__


class PlanError(ValueError):
    """A request that is not planned. ``code`` names the rule (M1-3's own codes are passed on), ``detail`` what it is about.
    ``notes``: what was found out on the way, as a stored sum that is not the log's."""

    def __init__(self, code: str, message: str, *, most: int = 1000, **detail: Any):
        super().__init__(f"{code}: {_short(message, most)}")
        self.code, self.detail = code, {name: _short(value) for name, value in detail.items()}
        self.notes: list[dict[str, Any]] = []


# --- addresses -----------------------------------------------------------------------------------

# Firestore keeps IDs of the form ``__…__`` for itself. A key begins with a letter.
_ID = r"(?!__[^/]*__(?:/|\Z))[A-Za-z0-9_-]{1,128}"
_ROOT = re.compile(rf"(?:series|projects)/{_ID}")
# An episode's own place, which the caller says: its project (U-2, confirmed 2026-11-26: an episode is a project, and a
# part of one is never an episode of its own).
_EPISODE_ROOT = re.compile(rf"projects/{_ID}")
_KEY = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,79}")
_REQUEST_ID = re.compile(r"(?!__[^/]*__\Z)[A-Za-z0-9_-]{8,128}")
PROP_KEY = "itm_"  # M1-4's keys say what they are of: a prop's, and nothing else's, begin so


def _segment(value: Any, pattern: re.Pattern[str], what: str) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise PlanError("ADDRESS", f"this is no {what}", what=what)
    return value


def from_series(root: str) -> bool:
    """Whether a root's records are the series'."""
    return _segment(root, _ROOT, "root").startswith("series/")


def record_path(root: str, key: str) -> str:
    _segment(root, _ROOT, "root")
    return f"{root}/{'rc3Items' if _segment(key, _KEY, 'record key').startswith(PROP_KEY) else 'rc3Characters'}/{key}"


def _numbered(number: int) -> str:
    if type(number) is not int or not 0 < number < 10**6:
        raise PlanError("ADDRESS", "this is no number of a document", what="number")
    return f"{number:06d}"  # so that they are read in their order


def version_path(root: str, key: str, number: int) -> str:
    return f"{record_path(root, key)}/versions/{_numbered(number)}"


def decision_path(root: str, key: str, number: int) -> str:
    return f"{record_path(root, key)}/decisions/{_numbered(number)}"


def request_path(root: str, key: str, request_id: str) -> str:
    return f"{record_path(root, key)}/requests/{_segment(request_id, _REQUEST_ID, 'request ID')}"


def _episode_root(episode_root: Any) -> str:
    """An episode's place, ``projects/{id}``, as a plain string: no subclass of one can say another place than its text."""
    if type(episode_root) is not str:
        raise PlanError("ADDRESS", "this is no place of an episode", what="place of an episode")
    return _segment(episode_root, _EPISODE_ROOT, "place of an episode")


def link_path(episode_root: str, key: str) -> str:
    return f"{_episode_root(episode_root)}/rc3Links/{_segment(key, _KEY, 'record key')}"


def confirmation_path(episode_root: str, key: str, number: int) -> str:
    return f"{link_path(episode_root, key)}/confirmations/{_numbered(number)}"


def confirm_request_path(episode_root: str, key: str, request_id: str) -> str:
    return f"{link_path(episode_root, key)}/requests/{_segment(request_id, _REQUEST_ID, 'request ID')}"


def episode_of(episode_root: str) -> str:
    """The episode whose place ``episode_root`` is: its project's ID (U-2)."""
    return _episode_root(episode_root).split("/")[1]


def is_store_path(path: Any, *, root: str, key: str, episode_root: str | None) -> bool:
    """Whether a write stays in this record's documents, or in this episode's link to it."""
    if not isinstance(path, str):
        return False
    if episode_root is None:
        own = rf"{re.escape(record_path(root, key))}(?:/(?:versions|decisions)/[0-9]{{6}}|/requests/[A-Za-z0-9_-]{{8,128}})?"
    else:
        own = rf"{re.escape(link_path(episode_root, key))}(?:/confirmations/[0-9]{{6}}|/requests/[A-Za-z0-9_-]{{8,128}})?"
    return bool(re.fullmatch(own, path))


# --- the form of a stored document ---------------------------------------------------------------


def wrap(doc: dict[str, Any], **meta: Any) -> dict[str, Any]:
    return {"doc": copy.deepcopy(doc), "meta": {"rules": RULES, **meta}}


def read_doc(stored: Any) -> dict[str, Any]:
    """M1-3's document, as it is stored, whichever rules it was written with. Nothing is repaired or converted."""
    if not isinstance(stored, dict) or set(stored) != {"doc", "meta"} or not isinstance(stored["doc"], dict) or (
            not isinstance(stored["meta"], dict)):
        raise PlanError("STORED", "this is no document of the store")
    rules = stored["meta"].get("rules")
    if type(rules) is not int or rules < 1 or _too_deep(stored["meta"]):
        raise PlanError("STORED", "a stored document says which rules it was written with")
    return stored["doc"]


def unwrap(stored: Any) -> dict[str, Any]:
    """M1-3's document, of a record that is going to be written."""
    doc, rules = read_doc(stored), stored["meta"]["rules"]
    if rules > RULES:
        raise PlanError("NEWER_RULES", "written by newer code: this one only reads", stored=rules, here=RULES)
    return doc


def history_of(stored: Any) -> versions.History | None:
    """M1-3's history of what was read: ``{"head", "versions", "decisions"}``, each as it is stored. None: no record."""
    if not isinstance(stored, dict) or set(stored) != {"head", "versions", "decisions"} or not all(
            isinstance(stored[k], list) for k in ("versions", "decisions")):
        raise PlanError("STORED", "a history is read as its head, its versions and its decisions")
    if stored["head"] is None:
        if stored["versions"] or stored["decisions"]:
            raise PlanError("STORED", "a record without its head")
        return None
    return {"head": unwrap(stored["head"]), "versions": [unwrap(d) for d in stored["versions"]],
            "decisions": [unwrap(d) for d in stored["decisions"]]}


# --- sizes ---------------------------------------------------------------------------------------


def _bytes(text: Any) -> int:
    try:
        return len(text.encode("utf-8"))
    except (AttributeError, UnicodeEncodeError) as err:
        raise PlanError("STORED", "a document's names and words are words") from err


def value_size(value: Any) -> int:
    """What Firestore counts for a value (its documented rule, 2026-11-25), and 1 byte for an empty list or an empty map,
    as the emulator counts it (step 2.5 finding S25-1, measured; owner decision of 2026-11-26, phase 2.5a). A list or a map
    that holds something is what it holds, as documented."""
    if isinstance(value, str):
        return _bytes(value) + 1
    if value is None or isinstance(value, bool):
        return 1
    if isinstance(value, (int, float, datetime)):  # a store's own time, in its part of a document
        return 8
    if isinstance(value, dict):
        return sum(_bytes(k) + 1 + value_size(v) for k, v in value.items()) if value else 1
    if isinstance(value, list):
        return sum(value_size(v) for v in value) if value else 1
    raise PlanError("STORED", "a document holds words, numbers, lists and objects")


def document_size(path: str, data: dict[str, Any]) -> int:
    """What Firestore counts for a document: its name, its fields, and 32 bytes. A document's fields are not a map value:
    a document with none adds nothing for them (S25-1 is about the lists and maps inside it)."""
    fields = 0 if isinstance(data, dict) and not data else value_size(data)
    return sum(len(part.encode("utf-8")) + 1 for part in path.split("/")) + 16 + fields + 32


def leaves(value: Any) -> int:
    """The fields that hold no others. Firestore indexes at most 40,000 entries of a document, two for each in a map."""
    if isinstance(value, dict):
        return sum(leaves(v) for v in value.values()) if value else 1
    if isinstance(value, list):
        return sum(leaves(v) for v in value) if value else 1
    return 1


# --- the work of a history -----------------------------------------------------------------------


def statements(content: dict[str, Any]) -> int:
    """The facts of a record, and everything that was said besides in each."""
    return sum(1 + len(fact["others"]) for fact in versions.facts_of(content).values())


_PLACE = re.compile(r"\[0+(?=[0-9])")  # M1-3 reads ``[7]`` and ``[0007]`` as one place: here it has one name


def _entry_work(state: dict[str, Any], entry: dict[str, Any]) -> int:
    """Each operation counts the fact it touched, also when another of the same change touched it: both are done again. A
    new item of a list is one statement; a rule's fact is what the rule says."""
    content = _current(state)
    held = versions.facts_of(content)
    touched = [_PLACE.sub("[", op.get("where", f"visibility.{op.get('ruleKey')}")) for op in entry["detail"].get("ops", [])
               if "where" in op or "ruleKey" in op]
    return statements(content) + sum(1 + len(held[where]["others"]) if where in held else 1 for where in touched)


def _current(state: dict[str, Any]) -> dict[str, Any]:
    head = state["head"]
    return state["versions"][head["pendingVersion"] or head["approvedVersion"]]["content"]


def _log_again(decisions: Iterable[dict[str, Any]]) -> tuple[dict[str, Any], list[int]]:
    """The state a log makes, and the work of each entry. It goes through M1-3's own step, the one place where a version is
    made (``versions._step``): a test holds it to ``history_errors`` and ``applied``."""
    state, work = versions._start(), []
    for entry in decisions:
        state = versions._step(state, entry, True)
        work.append(_entry_work(state, entry))
    return state, work


def work_of(history: versions.History) -> list[int]:
    """The work of each entry of a history, made from its log."""
    return _read_again(history)[1]


def _read_again(history: versions.History) -> tuple[dict[str, Any], list[int]]:
    try:
        return _log_again(history["decisions"])
    except versions.VersionError as err:
        raise PlanError("HISTORY", str(err)) from err
    except (KeyError, IndexError, TypeError, AttributeError, ValueError, RecursionError) as err:  # what is no log at all
        raise PlanError("HISTORY", "the log of this record cannot be done again") from err


# --- what a request says -------------------------------------------------------------------------

_COMMON = frozenset({"requestId", "kind", "recordKey", "reason"})
_FIELDS = {CREATE: frozenset({"content"}), CHANGE: frozenset({"decisions", "ops"}),
           APPROVE: frozenset({"decisions", "version", "named"}), DISCARD: frozenset({"decisions", "version"}),
           CONFIRM: frozenset({"version", "confirmations"})}


def _once(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out = dict(pairs)
    if len(out) != len(pairs):
        raise PlanError("REQUEST", "a field is given twice")
    return out


def _no_constant(name: str) -> Any:
    raise PlanError("REQUEST", f"{name} is no number")


def read_request(raw: bytes, limits: Limits = LIMITS) -> dict[str, Any]:
    """A request, as it was received. Its size is what arrived, and is asked before anything is read in it."""
    if not isinstance(raw, bytes):
        raise PlanError("REQUEST", "a request is received as bytes")
    if len(raw) > limits.request:
        raise PlanError("REQUEST_SIZE", "the request is too large", limit=limits.request, value=len(raw))
    try:
        request = json.loads(raw.decode("utf-8"), object_pairs_hook=_once, parse_constant=_no_constant)
    except PlanError:
        raise
    except (ValueError, RecursionError) as err:
        raise PlanError("REQUEST", "this is no JSON") from err
    _require_shape(request)
    _require_depth(request)
    return request


def _require_shape(request: Any) -> None:
    """The fields of a request, and no other: not who asks, when, in whose place, or what comes of it."""
    if not isinstance(request, dict) or not isinstance(request.get("kind"), str) or request["kind"] not in _FIELDS:
        raise PlanError("REQUEST", "unknown request")
    needs = _COMMON | _FIELDS[request["kind"]]
    if set(request) != needs:
        raise PlanError("REQUEST", "a request has its own fields and no others",
                        missing=sorted(needs - set(request)), unknown=sorted(k if isinstance(k, str) else type(k).__name__
                                                                             for k in set(request) - needs))
    _segment(request["requestId"], _REQUEST_ID, "request ID")
    _segment(request["recordKey"], _KEY, "record key")


def request_hash(request: dict[str, Any]) -> str:
    """What a repeat of a request must match: all of it but its ID."""
    asked = {k: v for k, v in request.items() if k != "requestId"}
    try:
        text = json.dumps(asked, sort_keys=True, ensure_ascii=True)
    except (TypeError, ValueError, RecursionError) as err:
        raise PlanError("REQUEST", "this is no JSON") from err
    return hashlib.sha256(text.encode("ascii")).hexdigest()


_DEPTH = 24


def _too_deep(value: Any) -> bool:
    """M1-3 allows a document as many levels. A value that holds itself has no end."""
    level = [value]
    for _ in range(_DEPTH):
        level = [inner for outer in level if isinstance(outer, (dict, list))
                 for inner in (outer.values() if isinstance(outer, dict) else outer)]
        if not level:
            return False
    return True


def _require_depth(value: Any) -> None:
    if _too_deep(value):
        raise PlanError("REQUEST", "this is too deep for a request", limit=_DEPTH)


# --- the limits of a request ---------------------------------------------------------------------

# The operations whose ``text`` is what a fact or a rule says. An alias is a word.
_SAYING = frozenset({"suggest", "state", "design", "accept", "override", "choose", "addRule"})


def length(text: str) -> int:
    return len(unicodedata.normalize("NFC", text))


def _require_length(text: str, limit: int, name: str, where: str) -> None:
    if length(text) > limit:
        raise PlanError("TOO_LONG", f"{where}: more than {limit} characters", field=where, limit=limit, value=length(text),
                        name=name)


def _require_words(value: Any, where: str, name: str, limits: Limits, of_content: bool = False) -> None:
    """Every word in a value, against the limit (``name``) of where it stands. What is no word is M1-3's to refuse. In the
    content of a new record the words of a fact, ``text`` by language, are texts, and everything else is words."""
    if isinstance(value, str):
        _require_length(value, getattr(limits, name), name, where)
    elif isinstance(value, dict):
        for field, inner in value.items():
            _require_words(inner, f"{where}.{_short(field, 100)}", "text" if of_content and field == "text" and isinstance(
                inner, dict) else name, limits, of_content)
    elif isinstance(value, list):
        for i, inner in enumerate(value):
            _require_words(inner, f"{where}[{i}]", name, limits, of_content)


def _require_operation(op: Any, where: str, limits: Limits) -> None:
    if not isinstance(op, dict):
        return _require_words(op, where, "word", limits)
    says = isinstance(op.get("op"), str) and op["op"] in _SAYING
    for field, value in op.items():
        name = field if field in ("quote", "reason") else "text" if field == "text" and says else "word"
        _require_words(value, f"{where}.{_short(field, 100)}", name, limits)


def _require_request(request: dict[str, Any], by: str, limits: Limits) -> None:
    """What a request says. What closes says a reason and what M1-3 knows (the parts of the record), and is the owner's: of
    it only the reason is asked here (and by ``read_request`` the size of what arrived), and never anything of the record."""
    if request["kind"] not in CLOSING:
        _require_length(by, limits.word, "word", "by")
        # ``read_request`` asks it of the bytes that arrived. Here it is asked of any request, however it came.
        size = len(json.dumps(request, ensure_ascii=False, separators=(",", ":")).encode("utf-8", "surrogatepass"))
        if size > limits.request:
            raise PlanError("REQUEST_SIZE", "the request is too large", limit=limits.request, value=size)
    if isinstance(request["reason"], str):
        _require_length(request["reason"], limits.reason, "reason", "reason")
    if request["kind"] == CHANGE and isinstance(request["ops"], list):
        if len(request["ops"]) > limits.operations:
            raise PlanError("TOO_MANY", "a change has too many operations", field="ops", limit=limits.operations,
                            value=len(request["ops"]))
        for i, op in enumerate(request["ops"]):
            _require_operation(op, f"ops[{i}]", limits)
    elif request["kind"] == CREATE:
        _require_words(request["content"], "content", "word", limits, of_content=True)


# --- the limits of a record and its history ------------------------------------------------------


def is_machine(by: str) -> bool:
    return facts.writer_kind(by) != facts.OWNER


def _tier(by: str, machine: int, person: int) -> int:
    return machine if is_machine(by) else person


def counts(content: dict[str, Any]) -> dict[str, int]:
    """How many items each list of a record has, its states, its rules and its aliases."""
    out = {"states": len(content.get("states") or []), "visibility": len(content.get("visibility") or []),
           "names.aliases": len(content["names"]["aliases"])}
    holders = {"shared": content.get("shared"), "behaviour": content.get("behaviour"), "look": content.get("look")}
    holders.update({f"states.{s['stateKey']}": s["appearance"] for s in content.get("states") or []})
    for where, holder in holders.items():
        out.update({f"{where}.{name}": len(items) for name, items in (holder or {}).items() if isinstance(items, list)})
    return out


def _require_counts(before: dict[str, Any] | None, after: dict[str, Any], limits: Limits) -> None:
    """No list grows beyond its limit. One that is beyond it already may stay as it is."""
    was = counts(before) if before else {}
    special = {"states": limits.states, "visibility": limits.rules, "names.aliases": limits.aliases}
    for where, number in counts(after).items():
        limit = special.get(where, limits.items)
        if number > limit and number > was.get(where, 0):
            raise PlanError("TOO_MANY", f"{where}: more than {limit}", field=where, limit=limit, value=number)


def link_errors(link: dict[str, Any], limits: Limits = LIMITS) -> list[str]:
    """What of a link is beyond its limits, or []. Links are written from phase 3 on."""
    ids = link.get("ids") if isinstance(link, dict) else None
    if not isinstance(ids, list):
        return []
    out = [f"ids: {len(ids)} of {limits.link_ids}"] if len(ids) > limits.link_ids else []
    for i, entry in enumerate(ids):
        word = entry.get("id") if isinstance(entry, dict) else None
        if isinstance(word, str) and length(word) > limits.word:
            out.append(f"ids[{i}].id: {length(word)} of {limits.word}")
    return out


def _wider(base: dict[str, Any] | None, pending: dict[str, Any]) -> tuple[int, int]:
    """How much larger than the pending version the widest version is that an approval of it can make, in bytes and in fields.
    An approval names at least one of the parts that wait, and holds the others as they were approved, or not at all if
    they never were: one that is smaller than it was makes that version wider when it is not named."""
    was, now = versions.parts(base) if base else {}, versions.parts(pending)
    waits = [name for name in now if name not in was or versions.digest(was[name]) != versions.digest(now[name])]

    def widest(count: Callable[[Any], int]) -> int:
        more = [count(was[name]) - count(now[name]) if name in was else -count(now[name]) for name in waits]
        left = [n for n in more if n > 0]
        return sum(left) - (min(left) if left and len(left) == len(more) else 0)

    return widest(value_size), widest(leaves)


def _closing_room(base: dict[str, Any] | None, pending: dict[str, Any], by: str, limits: Limits) -> tuple[int, int]:
    """What an approval or a discard adds to the widest version it can write, in bytes and in fields: an approval of each part
    (the one there, or one by ``by``, the owner who settles), who decided, when (in its longest form), and why (a reason at
    its limit, in the longest form it may take). Another approver's name is not known here (who approves is open)."""
    kept = (base or {}).get("approvals") or {}
    now = {"version": 999_999, "by": by, "at": _LONGEST_AT}
    entries = [max(value_size({part: kept[part]}) if part in kept else 0, value_size({part: now}))
               for part in versions.parts(pending["content"])]
    decided = value_size(by) + value_size(_LONGEST_AT) + limits.reason * _BYTES_PER_CHARACTER + 64
    return sum(entries) + decided, 3 * len(entries)


def _document_faults(kind: str, by: str, writes: list[dict[str, Any]], wider: dict[str, tuple[int, int]], limits: Limits,
                     settles: bool = False) -> list[PlanError]:
    """Each document that is written, as Firestore counts it, and the widest version an approval can then make of it
    (``wider``, by its address). What closes is held to Firestore's own limit only; a change within the limits leaves no
    approval that comes near it, by an owner whose name is a name. Settling a conflict (``settles``) is held to Firestore's
    own limits, of bytes and of fields, with room for the approval or the discard that comes after it (``wider`` holds
    that room then)."""
    line, out = _tier(by, limits.document_machine, limits.document), []
    for write in writes:
        size, fields = document_size(write["path"], write["data"]), leaves(write["data"])
        more, more_fields = wider.get(write["path"], (0, 0))
        asked = [("FIRESTORE_LIMIT", size, more, FIRESTORE_DOCUMENT - KB - 1)]  # room for what Firestore adds, as the time
        if settles:
            asked.append(("FIRESTORE_LIMIT", fields, more_fields, FIRESTORE_FIELDS))
        elif kind not in CLOSING:
            asked += [("DOCUMENT_SIZE", size, more, line),
                      ("LEAVES", fields, more_fields, _tier(by, limits.leaves_machine, limits.leaves))]
        for code, value, added, limit in asked:
            if value + added > limit:
                which = "a document" if value > limit else "what an approval of some of its parts makes"
                out.append(PlanError(code, f"{which} would be too large", field=write["path"], limit=limit, value=value + added))
    return out


def _require_documents(kind: str, by: str, writes: list[dict[str, Any]], wider: dict[str, tuple[int, int]], limits: Limits,
                       settles: bool = False) -> None:
    faults = _document_faults(kind, by, writes, wider, limits, settles)
    if faults:
        raise faults[0]


def history_size(root: str, key: str, stored: dict[str, Any], writes: Iterable[dict[str, Any]] = ()) -> int:
    """What Firestore counts for all that is read of a record, once these are written."""
    documents = {} if stored["head"] is None else {record_path(root, key): stored["head"]}
    documents.update({version_path(root, key, d["doc"]["version"]): d for d in stored["versions"]})
    documents.update({decision_path(root, key, d["doc"]["n"]): d for d in stored["decisions"]})
    documents.update({w["path"]: w["data"] for w in writes})
    return sum(document_size(path, data) for path, data in documents.items())


def _room_faults(by: str, work: int, size: int, entries: int, limits: Limits) -> list[PlanError]:
    """The limits of a history as it would be after a change (or as it is, when that is too much already). Nothing that
    closes is asked."""
    return [PlanError(code, "this record's history is too long for a change by this writer; nothing that closes is refused "
                            "for it, nor settling its conflicts by its owner", limit=limit, value=value)
            for code, value, limit in (("WORK", work, _tier(by, limits.work_machine, limits.work)),
                                       ("HISTORY_SIZE", size, _tier(by, limits.history_machine, limits.history)),
                                       ("ENTRIES", entries, _tier(by, limits.entries_machine, limits.entries))) if value > limit]


def _require_room(by: str, work: int, size: int, entries: int, limits: Limits) -> None:
    faults = _room_faults(by, work, size, entries, limits)
    if faults:
        raise faults[0]


def settles(request: dict[str, Any], by: str, owner_id: str | None, state: dict[str, Any], log: list[dict[str, Any]]) -> bool:
    """Whether a change only settles open conflicts, and is the record's owner's (owner decision A). Every place it touches
    holds an open conflict now, and gets one ``choose`` and at most one ``override`` beside it; a place is one however
    its number is written. When nothing is pending the settle opens a new version, and a discard would bring the conflict
    back: that is allowed once after each approval (``log``). Anything else, or anyone else, is a change like any other."""
    if request["kind"] != CHANGE or not isinstance(owner_id, str) or not facts.filled(owner_id) or (
            by != f"{facts.OWNER}:{owner_id}") or not isinstance(request["ops"], list):
        return False
    if state["head"]["pendingVersion"] is None and _opened_since_approval(log):
        return False
    held, done = versions.facts_of(_current(state)), {}
    for op in request["ops"]:
        if not isinstance(op, dict) or op.get("op") not in SETTLING or not isinstance(op.get("where"), str):
            return False
        where = _PLACE.sub("[", op["where"])
        if where not in held or not facts.open_conflicts(held[where]):
            return False
        done.setdefault(where, []).append(op["op"])
    return bool(done) and all(sorted(kinds) in (["choose"], ["choose", "override"]) for kinds in done.values())


def _opened_since_approval(log: list[dict[str, Any]]) -> bool:
    """Whether a settle has opened a version since the last approval."""
    for entry in reversed(log):
        if entry["kind"] == APPROVE:
            return False
        if entry["kind"] == versions.PROPOSE and all(op.get("op") in SETTLING for op in entry["detail"]["ops"]):
            return True
    return False


def _beyond(settling: bool, notes: list[dict[str, Any]], faults: list[PlanError]) -> None:
    """Lines of the application: refused at the first, or, when a conflict is settled, each gone beyond and noted."""
    for err in faults:
        if not settling or err.code not in BEYOND:
            raise err
        notes.append({"code": "SETTLED_BEYOND", "rule": err.code, "limit": err.detail.get("limit"),
                      "value": err.detail.get("value"), **({"field": err.detail["field"]} if "field" in err.detail else {})})


# --- planning ------------------------------------------------------------------------------------


def plan(request: dict[str, Any], *, root: str, stored: dict[str, Any], by: str, at: str, owner_id: str | None,
         links: list[dict[str, Any]], texts: versions.Texts | None, episode_root: str | None, episode: str | None,
         repeat: dict[str, Any] | None, limits: Limits = LIMITS, marks: dict[str, str] | None = None) -> dict[str, Any]:
    """What a request writes: ``{"outcome": "write", "writes", "answer", "notes"}``, or ``{"outcome": "repeat", "answer"}``
    for one that was done before. Refused with a ``PlanError`` that names the rule.

    ``marks`` (phase 5, A-08): what an approve, discard or confirmation carries beside M1-3's document, in its entry's
    ``meta`` (the approver rule's identity mark and AR-b's session reference, ``{"identity", "session"}``); None for every
    other request. M1-3's documents are never changed by them.

    Everything but ``request`` is the store's, read by the server. ``stored``: the record as it was read
    (``history_of``); for a confirmation also its ``link`` and ``confirmations``. ``links``: every episode's link to the
    record, each as it is stored. ``repeat``: the stored request of the same ID, if there is one. ``episode_root`` and
    ``episode``: of a confirmation, else None; ``episode`` is the project ID of ``episode_root`` (U-2)."""
    notes: list[dict[str, Any]] = []
    try:
        return _plan(request, root, stored, by, at, owner_id, links, texts, episode_root, episode, repeat, limits, notes,
                     marks)
    except PlanError as err:
        err.notes = notes
        raise


def _plan(request: dict[str, Any], root: str, stored: Any, by: str, at: str, owner_id: str | None, links: list[dict[str, Any]],
          texts: versions.Texts | None, episode_root: str | None, episode: str | None, repeat: dict[str, Any] | None,
          limits: Limits, notes: list[dict[str, Any]], marks: dict[str, str] | None = None) -> dict[str, Any]:
    if facts.writer_kind(by) == facts.UNKNOWN_WRITER:
        raise PlanError("WRITER", "the server says who asks")
    _require_shape(request)
    _require_depth(request)
    kind, key, asked = request["kind"], request["recordKey"], request_hash(request)
    _require_marks(kind, marks, limits)
    place = {"root": root, "episodeRoot": episode_root, "episode": episode}
    # U-2: an episode is the project of its place, named by that project's ID, as a plain string. Checked whenever either is
    # given, before a request sent again is looked at.
    if (episode_root is not None or episode is not None) and (
            episode_root is None or type(episode) is not str or episode != episode_of(episode_root)):
        raise PlanError("ADDRESS", "an episode is a project: its name is the project ID of its place", what="episode")
    if repeat is not None:
        return _repeated(repeat, request["requestId"], asked, by, place)
    _require_request(request, by, limits)
    if {episode_root is not None, episode is not None} != {kind == CONFIRM}:
        raise PlanError("ADDRESS", "a confirmation, and nothing else, is of an episode", what="episode")
    wider: dict[str, tuple[int, int]] = {}
    room: tuple[int, int] | None = None
    if kind == CONFIRM:
        at_path = confirm_request_path(episode_root, key, request["requestId"])
        writes, answer = _plan_confirm(request, root, stored, by, at, owner_id, episode_root, episode, limits, notes,
                                       marks)
    else:
        at_path = request_path(root, key, request["requestId"])
        writes, answer, wider, room = _plan_record(request, root, stored, by, at, owner_id, links, texts, limits, notes,
                                                   marks)
    writes.append({"op": "create", "path": at_path, "data": wrap(
        {"requestId": request["requestId"], "hash": asked, "kind": kind, "recordKey": key, "by": by, "at": at,
         "place": place, "answer": answer})})
    if room is not None:  # settling: Firestore's own lines, with room for what closes after it; the application's noted
        closing = {path: (more + room[0], more_fields + room[1]) for path, (more, more_fields) in wider.items()}
        _require_documents(kind, by, writes, closing, limits, settles=True)
    _beyond(room is not None, notes, _document_faults(kind, by, writes, wider, limits))
    outside = [w["path"] for w in writes if not is_store_path(w["path"], root=root, key=key, episode_root=episode_root)]
    if outside or len({w["path"] for w in writes}) != len(writes):
        raise PlanError("PATH", "a request writes its own record's documents, each once", paths=outside)
    return {"outcome": "write", "writes": writes, "answer": answer, "notes": notes}


MARKS = frozenset({"identity", "session"})


def _require_marks(kind: str, marks: Any, limits: Limits) -> None:
    """Marks are of what closes, and only of that; each is a word (phase 5)."""
    if marks is None:
        return
    if kind not in CLOSING or not isinstance(marks, dict) or set(marks) != MARKS or not all(
            facts.filled(marks[name]) and length(marks[name]) <= limits.word for name in MARKS):
        raise PlanError("MARKS", "an approve, discard or confirmation, and nothing else, carries its marks", kind=kind)


def _repeated(repeat: Any, request_id: str, asked: str, by: str, place: dict[str, Any]) -> dict[str, Any]:
    """The answer of a request that was done before. Another request under its ID, another writer's, or the same one for
    another root or episode is refused."""
    done = read_doc(repeat)
    if (done.get("requestId"), done.get("hash"), done.get("by"), done.get("place")) != (request_id, asked, by, place):
        raise PlanError("REQUEST_MISMATCH", "this request ID was used for another request")
    answer = done.get("answer")
    if not isinstance(answer, dict) or not all(v is None or type(v) in (str, int) for v in answer.values()):
        raise PlanError("STORED", "this is no answer")
    return {"outcome": "repeat", "answer": dict(answer)}


def _ruled(call: Callable[[], Any]) -> Any:
    """A call of M1-3, its refusals passed on as they are."""
    try:
        return call()
    except versions.VersionError as err:
        message = str(err).removeprefix(f"{err.code}: ").removeprefix(f"{err.code}: ")  # M1-3 says it once, or twice
        # Each open conflict is named, and each is needed to settle them. Anything else may be the request's own words.
        raise PlanError(err.code, message, most=64 * KB if err.code == "OPEN_CONFLICT" else 4000) from err


def _plan_record(request: dict[str, Any], root: str, stored: Any, by: str, at: str, owner_id: str | None,
                 links: list[dict[str, Any]], texts: versions.Texts | None, limits: Limits,
                 notes: list[dict[str, Any]], marks: dict[str, str] | None = None,
                 ) -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, tuple[int, int]], tuple[int, int] | None]:
    kind, key = request["kind"], request["recordKey"]
    history = history_of(stored)
    said = {"by": by, "at": at, "reason": request["reason"]}
    if kind == CREATE:
        if history is not None:
            raise PlanError("EXISTS", "there is a record of this key")
        _require_own_content(request["content"], key)
        result = _ruled(lambda: versions.create(request["content"], **said))
        state, work = versions._start(), []
    else:
        if history is None:
            raise PlanError("UNKNOWN_RECORD", "there is no record of this key")
        if history["head"].get("recordKey") != key:
            raise PlanError("STORED", "what was read is another record's")
        _require_read(history, request["decisions"])
        state, work = _read_again(history)
        if state["head"] != history["head"]:  # asked here, before anything is read in it; M1-3 asks it again
            raise PlanError("HISTORY", "the log does not make the head that was read")
        notes += _sum_notes(stored["head"], history, work)
    settling = kind == CHANGE and settles(request, by, owner_id, state, history["decisions"])
    if kind == CHANGE:
        # before it is planned, when it is too late anyhow
        _beyond(settling, [], _room_faults(by, sum(work), 0, len(work) + 1, limits))
        result = _ruled(lambda: versions.change(history, request["ops"], decisions=request["decisions"],
                                                links=_given_links(links, root), texts=texts, **said))
    elif kind in (APPROVE, DISCARD):
        decide = {"version": request["version"], "decisions": request["decisions"], "owner_id": owner_id, **said}
        if kind == APPROVE:
            result = _ruled(lambda: versions.approve(history, named=request["named"], **decide))
        else:
            result = _ruled(lambda: versions.discard(history, links=_given_links(links, root), **decide))
    after = _checked(state, result)
    work = [*work, _entry_work(after, result["decision"])]
    writes = _record_writes(root, key, history, result, work, marks)
    size, wider, room = history_size(root, key, stored, writes), {}, None
    if kind not in CLOSING:
        _require_counts(_current(state) if history is not None else None, _current(after), limits)
        _beyond(settling, notes, _room_faults(by, sum(work), size, len(work), limits))
        base = after["versions"].get(after["head"]["approvedVersion"])
        pending = after["versions"][after["head"]["pendingVersion"]]
        wider[version_path(root, key, pending["version"])] = _wider(base["content"] if base else None, pending["content"])
        if settling:
            room = _closing_room(base, pending, by, limits)
    notes += _notes(kind, sum(work), size, limits)
    head = result["head"]
    answer = {"recordKey": key, "kind": kind, **{k: head[k] for k in ("decisions", "approvedVersion", "pendingVersion",
                                                                     "lastVersion")}}
    return writes, answer, wider, room


def _given_links(links: Any, root: str) -> list[dict[str, Any]]:
    """Every episode's link to the record, as M1-3 takes them. Whether the record is the series' is the root's to say."""
    if not isinstance(links, (list, tuple)):
        raise PlanError("LINKS", "the links of every episode are given, as a list")
    return [{"link": unwrap(link), "fromSeries": from_series(root)} for link in links]


def _require_own_content(content: Any, key: str) -> None:
    if not isinstance(content, dict) or content.get("recordKey") != key:
        raise PlanError("RECORD_KEY", "a record is created under its own key")
    if (content.get("kind") == records.PROP) != key.startswith(PROP_KEY):
        raise PlanError("RECORD_KEY", f"a prop's key, and no other, begins with {PROP_KEY}")


def _require_read(history: versions.History, read: Any) -> None:
    if type(read) is not int or read != history["head"].get("decisions"):
        raise PlanError("STALE", "the record was changed since it was read", decisions=history["head"].get("decisions"))


def _checked(state: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    """What ``versions.applied`` checks, on the state the log has just made: the documents are what the decision makes."""
    after = _ruled(lambda: versions._step(state, copy.deepcopy(result["decision"]), True))
    made = {"head": after["head"], "versions": sorted(versions._new_docs(state, after), key=versions.digest)}
    if versions.digest(made) != versions.digest({"head": result["head"],
                                                 "versions": sorted(result["versions"], key=versions.digest)}):
        raise PlanError("RESULT", "the documents are not what the decision makes")
    return after


def _record_writes(root: str, key: str, history: versions.History | None, result: dict[str, Any],
                   work: list[int], marks: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """The writes of a decision. An entry is created, never written over; a decided version is not written again."""
    head, decision = result["head"], result["decision"]
    was = {d["version"]: d["state"] for d in history["versions"]} if history is not None else {}
    if any(was.get(d["version"], versions.PENDING) != versions.PENDING for d in result["versions"]):
        raise PlanError("IMMUTABLE", "a decided version does not change")
    summed = {"work": sum(work), "workFor": head["lastDecision"]}
    out = [{"op": "create" if history is None else "set", "path": record_path(root, key), "data": wrap(head, **summed)}]
    out += [{"op": "set" if d["version"] in was else "create", "path": version_path(root, key, d["version"]),
             "data": wrap(d)} for d in result["versions"]]
    out.append({"op": "create", "path": decision_path(root, key, decision["n"]),
                "data": wrap(decision, work=work[-1], **(marks or {}))})
    return out


def _sum_notes(stored_head: dict[str, Any], history: versions.History, work: list[int]) -> list[dict[str, Any]]:
    """Whether the sum the store kept is the log's. It decides nothing: the log's does."""
    meta = stored_head["meta"]
    kept, made = meta.get("work"), sum(work)
    if type(kept) is int and kept == made and meta.get("workFor") == history["head"].get("lastDecision"):
        return []
    return [{"code": "WORK_SUM", "stored": _short(kept) if type(kept) is int else None, "made": made}]


def _notes(kind: str, work: int, size: int, limits: Limits) -> list[dict[str, Any]]:
    """What is worth knowing, and refuses nothing. The last two lines were proposed as limits of what closes; owner condition 2
    makes them notices."""
    lines = [("WORK_NOTE", work, limits.work_note)]
    if kind in CLOSING:
        lines += [("WORK_CLOSING", work, limits.work_closing_note), ("HISTORY_CLOSING", size, limits.history_closing_note)]
    return [{"code": code, "limit": limit, "value": value} for code, value, limit in lines if value > limit]


def _plan_confirm(request: dict[str, Any], root: str, stored: Any, by: str, at: str, owner_id: str | None, episode_root: str,
                  episode: str, limits: Limits, notes: list[dict[str, Any]],
                  marks: dict[str, str] | None = None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The owner confirms a version of a series record for one episode: the entry of the episode's log, and its link with one
    field changed."""
    key = request["recordKey"]
    if not from_series(root):
        raise PlanError("NOT_A_SERIES", "only a series' record is confirmed for an episode")
    if not isinstance(stored, dict) or set(stored) != {"head", "versions", "decisions", "link", "confirmations"} or (
            not isinstance(stored["confirmations"], list)):
        raise PlanError("STORED", "a confirmation reads the record, the episode's link and its confirmations")
    history = history_of({k: stored[k] for k in ("head", "versions", "decisions")})
    if history is None or stored["link"] is None:
        raise PlanError("UNKNOWN_RECORD", "there is no such record, or the episode has no link to it")
    if history["head"].get("recordKey") != key:
        raise PlanError("STORED", "what was read is another record's")
    link, log = unwrap(stored["link"]), [unwrap(c) for c in stored["confirmations"]]
    work = _read_again(history)[1]
    notes += _sum_notes(stored["head"], history, work)
    done = _ruled(lambda: versions.confirm_series(
        history, link, log, episode=episode, version=request["version"], confirmations=request["confirmations"],
        owner_id=owner_id, by=by, at=at, reason=request["reason"]))
    number = done["decision"]["n"]
    writes = [{"op": "create", "path": confirmation_path(episode_root, key, number),
               "data": wrap(done["decision"], **(marks or {}))},
              {"op": "set", "path": link_path(episode_root, key),
               "data": {"doc": {**copy.deepcopy(link), "seriesRecord": done["seriesRecord"]},
                        "meta": {**copy.deepcopy(stored["link"]["meta"]), "rules": RULES}}}]
    answer = {"recordKey": key, "kind": CONFIRM, "episode": episode, "version": done["decision"]["version"],
              "confirmations": number}
    notes += _notes(CONFIRM, sum(work), history_size(root, key, stored), limits)
    return writes, answer

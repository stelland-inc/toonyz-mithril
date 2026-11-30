"""Step 3 M1 (S3-101): the versions of a record, their approval and their history. Pure: no I/O, and wired into nothing.

The Step 3 proposal (revision 3, 2026-11-22), sections 5.4, 9.3 and 12.15, in the way ``rc3_bible_decisions`` does it for
rooms. A record's **history** is three things:

- ``decisions``: the append-only log, and the truth. Each entry says who, when, why, and what exactly was done, names the
  digest of the entry before it and of the content it made, and where the record stood before and after;
- ``versions``: what the log makes, numbered. At most one is ``pending``; the others are ``approved`` or ``discarded`` and
  never change again. A number is never used twice, a discarded one neither;
- ``head``: the approved version, the pending one, the last number, the digest of the last entry, and every state and rule
  key ever used (an ID that stood for a state never stands for another, ``rc3_step3_resolver.state_key``).

**A history is checked in two ways.** Its *seal* (``seal_errors``) is the chain of the log, the numbers, who decided what,
and that each stored content is the one its entry made and holds what was approved. The seal depends on no rule of what a
record may hold, what an operation does or who may do it, so whoever only *reads* (``approved``, ``for_episode``,
``current``, ``waiting``) goes by it: a version that was approved stays readable when such a rule changes later (9.3).
Whatever *changes or decides* does everything the log says *again* first, with the rules of today (``history_errors``), and
refuses a history in which something was done that no change could have done. So a rule that is tightened, an operation
that does something else, or another word in what an entry says of itself (``changed``, ``left``) leaves the records of
before readable and unchangeable until they are migrated: such a change comes with a new ``DECISION_SCHEMA`` and the way the
entries of the old one are read. A rule that is only widened mostly does not: a new word, field, operation or writer leaves
what was done as it was. But **not every one**: texts compared more leniently refuse, done again, what stood side by side
before (two items of a list that then read the same). And what newer code wrote, older code may refuse: a rollback can leave
it unchangeable too. An episode's link is no history: it is read with the rules of today. The seal says which parts a
version holds, not whether a value in one could ever have been written: whoever builds on values, a package for one, requires
``history_errors`` to be empty first. After a rule changed it may name an honest history too; what a package does then is not
decided here (S3-107).
Whoever can rewrite every document can rewrite the log too: that is the store's to prevent. **The order is the log's.**
``at`` is what a server's clock said, and is compared with nothing.

**A change is a list of operations** (``change``), never a document. Each is done here, in the name of who asks: the facts
are made by ``rc3_step3_facts``, so a quote is checked against the text the caller gives, nobody writes in another's name,
and nothing that was said or decided can be dropped. The log keeps every operation as it was done. When a version is
pending it is changed; when none is, the change opens one on the approved version. All operations of a change are done or
none: who has several to offer, of which one may be refused, sends several changes.

Every change and decision names ``decisions``, the number of entries its caller read. When more were added since, it is
``STALE``: nobody changes or approves something else than they read, and a request sent twice is done once.

**What is approved** is named, part by part: the record's own part (``record``: names, shared traits, behaviour), each
state (``state_<key>``) and each visibility rule (``rule_<key>``). The proposal asks for approval by state (5.4, 9.3), for
a rule one by one (11.10), and pins versions by record (5.2, 9.4); which one the owner works with is theirs, since an
approval can name one part or all of them. **An approved version holds approved parts only.** Everything else, a part that
was never approved as well as a change to one that was, goes on as the next pending version. Suggestions inside a part, and
open conflicts in a field that had no approved value, are approved as what they are, and nothing uses them
(``rc3_step3_facts.value``); how many there were is written in the decision. An open conflict in a field that has an
approved value is not approved (``OPEN_CONFLICT``): that value would count no more. It is settled first (``choose``).

**Who approves** is an argument, never a name in here: ``owner_id``, the uid the caller says may decide (the approver of
characters, groups and props is an open decision). With none, nothing is approved, discarded or confirmed. Who could approve
was checked when they did, and is not checked again. A role is the glossary's: correcting one is Q7, so no person writes it
here. Nothing depends on where the documents are stored (Q13).

Not here, each with the item that needs it: removing or joining a state, a rule, an alias or an item of a list, and
emptying a field (M2); changing or dismissing a rule the story states (S3-401, M3: leave it unapproved, and design one
beside it); a story statement for a field that holds somebody else's suggestion or a design (S3-105); what an episode may
change in a series record (M14). A pending version that was changed back to what is approved waits for nothing: the owner
discards it, or it is changed further. A discard gives up everything since the last approval, rejections too.
"""

from __future__ import annotations

import copy
import hashlib
import itertools
import json
import re
from collections.abc import Iterable
from typing import Any

from app.core import rc3_bible_bindings as bindings
from app.core import rc3_step3_facts as facts
from app.core import rc3_step3_records as records

HEAD_SCHEMA = "rc3.step3.head.v1"
VERSION_SCHEMA = "rc3.step3.version.v1"
DECISION_SCHEMA = "rc3.step3.decision.v1"
CONFIRMATION_SCHEMA = "rc3.step3.confirmation.v1"

PENDING, APPROVED, DISCARDED = "pending", "approved", "discarded"
CREATE, PROPOSE, EDIT, APPROVE, DISCARD = "create", "propose", "edit", "approve", "discard"

RECORD_PART = "record"

_DECISION = frozenset({"schema", "n", "previous", "kind", "recordKey", "version", "digest", "by", "at", "reason", "before",
                       "after", "detail"})
_DETAIL = {CREATE: frozenset({"content"}), PROPOSE: frozenset({"ops", "changed"}), EDIT: frozenset({"ops", "changed"}),
           APPROVE: frozenset({"parts", "next", "left"}), DISCARD: frozenset()}
_STANDING = ("approvedVersion", "pendingVersion", "lastVersion")
_CONFIRMATION = frozenset({"schema", "n", "previous", "episode", "recordKey", "version", "decisions", "by", "at", "reason"})
_OWNERS = "owner:"  # how a person is named in a log, whatever facts.writer_kind says later
_DEPTH = 24

History = dict[str, Any]  # {"head", "versions", "decisions"}
Texts = dict[str, list[dict[str, str]]]  # episode -> its paragraphs


class VersionError(ValueError):
    """A refused change. ``code`` names the rule."""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code


# --- small things --------------------------------------------------------------------------------


def _plain(value: Any, depth: int = 0) -> bool:
    """Whether a value is a document: objects with words as names, lists, storable words, whole numbers of 64 bits,
    true, false and nothing, and not endlessly deep."""
    if depth > _DEPTH:
        return False
    if isinstance(value, str):
        return facts.storable(value)
    if value is None or type(value) is bool:
        return True
    if type(value) is int:
        return -(2**63) <= value < 2**63
    if type(value) is list:
        return all(_plain(inner, depth + 1) for inner in value)
    return type(value) is dict and all(
        type(k) is str and facts.storable(k) and _plain(inner, depth + 1) for k, inner in value.items())


def digest(document: Any) -> str:
    """SHA-256 of a document, the same whatever order its fields were written in."""
    text = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _same(a: Any, b: Any) -> bool:
    """Whether two documents are the same, ``1`` and ``true`` not being so."""
    return digest(a) == digest(b)


def _is_number(value: Any) -> bool:
    return type(value) is int and 0 < value < 2**31


def _require_document(value: Any, code: str) -> None:
    if not _plain(value):
        raise VersionError(code, "this is no document that can be stored")


def _require_decision(by: Any, at: Any, reason: Any) -> None:
    """Every change says who, when and why."""
    if facts.writer_kind(by) == facts.UNKNOWN_WRITER:
        raise VersionError("WRITER", "unknown writer")
    if not facts.is_time(at):
        raise VersionError("AT", "a change records when it was made, with its time zone")
    if not facts.filled(reason):
        raise VersionError("REASON", "every change carries a reason")


def _require_owner(by: str, owner_id: Any) -> None:
    """T1, the rooms' rule, with the owner the caller names."""
    if not facts.filled(owner_id):
        raise VersionError("OWNER_UNKNOWN", "no owner is named, so no decision can be made")
    try:
        bindings.require_owner(by, owner_id)
    except bindings.BindingError as err:
        raise VersionError(err.code, "only the owner named by the caller decides") from err


# --- the parts of a record -----------------------------------------------------------------------


def state_part(key: str) -> str:
    return f"state_{key}"  # a plain word: it is a map's key


def rule_part(key: str) -> str:
    return f"rule_{key}"


def parts(content: dict[str, Any]) -> dict[str, Any]:
    """What can be approved, each with its content: the record itself, each of its states, each of its rules. Other parts
    come with a new ``DECISION_SCHEMA``: ``_sealed_parts`` says what the ones of this one are."""
    out: dict[str, Any] = {RECORD_PART: {k: v for k, v in content.items() if k not in ("states", "visibility")}}
    out.update({state_part(s["stateKey"]): s for s in content.get("states") or []})
    out.update({rule_part(r["ruleKey"]): r for r in content.get("visibility") or []})
    return out


def _approved_content(pending: dict[str, Any], named: Iterable[str], base: dict[str, Any] | None) -> dict[str, Any]:
    """What an approval of the ``named`` parts of ``pending`` makes: those parts, and every part of ``base`` that was
    approved, as it is there. Nothing else."""
    chosen = parts(pending)
    chosen = {p: chosen[p] for p in named}
    held = {**(parts(base["content"]) if base else {}), **chosen}
    out = dict(held[RECORD_PART])
    for name, part, key in (("states", state_part, "stateKey"), ("visibility", rule_part, "ruleKey")):
        if name in pending:
            out[name] = [held[part(x[key])] for x in pending[name] if part(x[key]) in held]
    return copy.deepcopy(out)


# --- where the facts of a record stand -----------------------------------------------------------


def facts_of(content: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Every fact of a record, by where it stands. An item of a list is known by its place in it."""
    out: dict[str, dict[str, Any]] = {}

    def walk(where: str, value: Any) -> None:
        for name, inner in (value or {}).items():
            if isinstance(inner, list):
                out.update({f"{where}.{name}[{i}]": fact for i, fact in enumerate(inner)})
            else:
                out[f"{where}.{name}"] = inner

    walk("shared", content.get("shared"))
    walk("behaviour", content.get("behaviour"))
    walk("look", content.get("look"))
    if content.get("size"):
        out["size"] = content["size"]
    for state in content.get("states") or []:
        walk(f"states.{state['stateKey']}", state["appearance"])
    for rule in content.get("visibility") or []:
        out[f"visibility.{rule['ruleKey']}"] = rule["stated"]
    return out


def _structure(content: dict[str, Any]) -> dict[str, Any]:
    """What is no fact, by where it stands."""
    out = {k: content[k] for k in ("kind", "role", "visualReference", "sheet") if k in content}
    out.update({"names.display": content["names"]["display"], "names.aliases": content["names"]["aliases"]})
    for state in content.get("states") or []:
        out.update({f"states.{state['stateKey']}.{k}": v for k, v in state.items() if k not in ("stateKey", "appearance")})
    for rule in content.get("visibility") or []:
        out.update({f"visibility.{rule['ruleKey']}.{k}": v for k, v in rule.items() if k not in ("ruleKey", "stated")})
    return out


def changed(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    """Where two contents of a record differ, as words for the log."""
    out: set[str] = set()
    for read in (facts_of, _structure):
        was, now = read(before), read(after)
        out |= {w for w in {*was, *now} if was.get(w) != now.get(w)}
    return sorted(out)


# --- operations ----------------------------------------------------------------------------------

_LISTS = {"shared": records.APPEARANCE_LISTS, "behaviour": records.BEHAVIOUR, "look": records.PROP_LOOK_LISTS,
          "states": records.APPEARANCE_LISTS}
_WHERE = re.compile(r"(size)|(shared|behaviour|look)\.([A-Za-z]+)(\[(?:[0-9]{1,4}|\+)\])?|"
                    r"states\.([A-Za-z0-9_]+)\.([A-Za-z]+)(\[(?:[0-9]{1,4}|\+)\])?|visibility\.([A-Za-z0-9_]+)")

_PERSON, _CODE = (facts.OWNER,), (facts.SCRIPT,)
_ANYONE = (facts.OWNER, facts.MODEL, facts.READ, facts.SCRIPT)
_READERS = (facts.OWNER, facts.MODEL)  # who may say what the story says
_NOT_PICTURES = (facts.OWNER, facts.MODEL, facts.SCRIPT)

# op -> (the fields it must have, the fields it may have, who may do it)
OPERATIONS: dict[str, tuple[frozenset[str], frozenset[str], tuple[str, ...]]] = {
    "suggest": (frozenset({"where", "text"}), frozenset(), _ANYONE),
    "state": (frozenset({"where", "text", "quote", "paragraph", "episode"}), frozenset(), _READERS),
    "design": (frozenset({"where", "text"}), frozenset(), _PERSON),
    "accept": (frozenset({"where"}), frozenset({"text"}), _PERSON),
    "reject": (frozenset({"where"}), frozenset({"reason"}), _PERSON),
    "override": (frozenset({"where", "text", "reason"}), frozenset(), _PERSON),
    "withdraw": (frozenset({"where", "reason"}), frozenset(), _PERSON),
    "choose": (frozenset({"where"}), frozenset({"text", "reason"}), _PERSON),
    "name": (frozenset({"display"}), frozenset(), _PERSON),  # all of it: every language it is to have
    "kind": (frozenset({"kind"}), frozenset(), _PERSON),
    "role": (frozenset({"value"}), frozenset(), _CODE),  # a person's correction is Q7
    "visualReference": (frozenset({"stateKey"}), frozenset(), _PERSON),
    "sheet": (frozenset({"cardId"}), frozenset({"stateKey"}), (facts.OWNER, facts.SCRIPT)),
    "alias": (frozenset({"text", "quote", "paragraph", "episode"}), frozenset(), _READERS),
    # A state as a record holds it, and as rc3_step3_resolver makes a new one: {"op": "addState", **state}.
    "addState": (frozenset({"stateKey", "kind", "label", "ageCategory", "modifies", "appearance", "appliesTo", "sheet"}),
                 frozenset(), _NOT_PICTURES),
    "stateIs": (frozenset({"stateKey"}), frozenset({"label", "ageCategory"}), _PERSON),
    "addRule": (frozenset({"ruleKey", "what", "shown", "part", "scope", "how", "text"}),
                frozenset({"quote", "paragraph", "episode"}), _NOT_PICTURES),
    "ruleIs": (frozenset({"ruleKey"}), frozenset({"what", "shown", "part", "scope", "how"}), _PERSON),
}
# What the log keeps of an operation that checked a quote: the fact, or the alias, it made.
_DONE = {"state": frozenset({"where", "fact"}), "alias": frozenset({"alias"}),
         "addRule": frozenset({"ruleKey", "what", "shown", "part", "scope", "how", "fact"})}


def _op_fields(op: Any, done: bool) -> str:
    """The name of an operation that has the fields it needs, as it is asked for or (``done``) as the log keeps it."""
    name = op.get("op") if isinstance(op, dict) else None
    if not isinstance(name, str) or name not in OPERATIONS:
        raise VersionError("OPERATION", "unknown operation")
    needs, may, _ = OPERATIONS[name]
    if done and name in _DONE:
        needs, may = _DONE[name], frozenset()
    if not needs | {"op"} <= set(op) <= needs | may | {"op"}:
        raise VersionError("OPERATION", f"{name} has not the fields it needs, or others")
    return name


def _text_of(texts: Texts, episode: Any) -> list[dict[str, str]]:
    if not isinstance(texts, dict) or not isinstance(episode, str) or episode not in texts:
        raise VersionError("TEXT_UNKNOWN", "the text of this episode was not given, so no quote from it can be checked")
    return texts[episode]


def _done(op: dict[str, Any], by: str, at: str, texts: Texts) -> dict[str, Any]:
    """An operation as the log keeps it: a quote is checked now, and what it made is kept."""
    name = _op_fields(op, done=False)
    if facts.writer_kind(by) not in OPERATIONS[name][2]:
        raise VersionError("NOT_THEIRS", f"{name} is not for {facts.writer_kind(by)}")
    claim = {k: op.get(k) for k in ("quote", "paragraph", "episode")}
    if name == "addRule" and {k in op for k in claim} == {True, False}:
        raise VersionError("OPERATION", "a quote comes with its paragraph and its episode")
    if name == "state":
        fact = facts.source(op["text"], **claim, paragraphs=_text_of(texts, op["episode"]), by=by, at=at)
        return {"op": name, "where": op["where"], "fact": fact}
    if name == "alias":
        made = records.alias(op["text"], **claim, paragraphs=_text_of(texts, op["episode"]), by=by, at=at)
        return {"op": name, "alias": made}
    if name == "addRule":
        kind = facts.writer_kind(by)
        if "quote" in op:
            fact = facts.source(op["text"], **claim, paragraphs=_text_of(texts, op.get("episode")), by=by, at=at)
        elif kind == facts.OWNER:
            fact = facts.design(op["text"], by=by, at=at)
        else:
            fact = facts.suggested(op["text"], by=by, at=at)
        return {"op": name, **{k: op[k] for k in _DONE[name] if k != "fact"}, "fact": fact}
    return copy.deepcopy(op)


def _of_key(items: list[dict[str, Any]], name: str, key: Any) -> dict[str, Any]:
    found = next((x for x in items if x[name] == key), None)
    if found is None:
        raise VersionError("UNKNOWN", f"this record has no such {name}")
    return found


def _place(content: dict[str, Any], where: Any) -> tuple[Any, Any, dict[str, Any]]:
    """Where a fact stands: what holds it, its name or number there, and the fact as it is (not known, when it is not
    there). The shape of the record (``record_errors``) says which fields there may be."""
    match = _WHERE.fullmatch(where) if isinstance(where, str) else None
    if not match:
        raise VersionError("WHERE", "this is no place of a fact")
    size, group, name, item, state, field, state_item, rule = match.groups()
    if size:
        if "size" not in content:
            raise VersionError("WHERE", "this record has no size")
        return content, "size", content["size"] or facts.unknown()
    if rule:
        holder = _of_key(content.get("visibility") or [], "ruleKey", rule)
        return holder, "stated", holder["stated"]
    if state:
        holder, name, item, kind = _of_key(content.get("states") or [], "stateKey", state), field, state_item, "states"
        holder = holder["appearance"]
    else:
        holder, kind = content.get(group), group
        if holder is None:
            raise VersionError("WHERE", f"this record has no {group}")
    if (item is not None) != (name in _LISTS[kind]):
        raise VersionError("WHERE", "an item of a list is named by its place, and nothing else is")
    if item is None:
        return holder, name, holder.get(name) or facts.unknown()
    items = holder.setdefault(name, [])
    if item == "[+]":
        return items, len(items), facts.unknown()
    index = int(item[1:-1])
    if index >= len(items):
        raise VersionError("UNKNOWN", "the list has no such item")
    return items, index, items[index]


def _fact_after(name: str, was: dict[str, Any], op: dict[str, Any], by: str, at: str) -> dict[str, Any]:
    made = _fact_made(name, was, op, by, at)
    again = name in ("suggest", "state", "design") and {**made, "at": was["at"]} == was
    claimed = name == "suggest" and (was["origin"], was["by"], was["text"]) == (made["origin"], by, made["text"])
    return was if again or claimed else made  # the same words of the same writer again, whatever they claimed then


def _fact_made(name: str, was: dict[str, Any], op: dict[str, Any], by: str, at: str) -> dict[str, Any]:
    origin = was["origin"]
    if name in ("suggest", "state") and origin == facts.SUGGESTED and was["by"] == by:
        was, origin = {**facts.unknown(), "others": was["others"]}, facts.UNKNOWN  # their own, and not decided yet
    if name == "suggest":
        return facts.fill(was, facts.suggested(op["text"], by=by, at=at))
    if name == "state":
        if op["fact"]["origin"] == facts.SOURCE and origin == facts.SOURCE:
            return facts.add_statement(was, op["fact"])
        return facts.fill(was, op["fact"])
    if name == "design":
        if origin == facts.DESIGN:
            return facts.redesign(was, op["text"], by=by, at=at)
        return facts.fill(was, facts.design(op["text"], by=by, at=at))
    if name == "accept":
        return facts.accept(was, by=by, at=at, text=op.get("text"))
    if name == "reject":
        return facts.reject(was, by=by, at=at, reason=op.get("reason"))
    if name == "override":
        return facts.override(was, op["text"], by=by, at=at, reason=op["reason"])
    if name == "withdraw":
        return facts.withdraw_override(was, by=by, at=at, reason=op["reason"])
    return facts.choose(was, op.get("text"), by=by, at=at, reason=op.get("reason"))


def _require_unsaid(said: dict[str, dict[str, Any]], new: dict[str, Any]) -> None:
    """What is added to a list, or as a rule, is not there already: what was rejected, or stands there, is not suggested
    again in another place (``facts.fill``), and a story statement that is there is stated again where it stands. A person
    may want the same thing twice. ``said``: what is there, by where it stands."""
    for where, fact in said.items():
        before = [o for o in fact["others"] if o["kind"] in (facts.REJECTED, facts.EDITED, facts.ACCEPTED)]
        texts: list[Any] = []
        if new["origin"] == facts.SUGGESTED:
            facts.fill({**facts.unknown(), "others": [o for o in before if o["kind"] == facts.REJECTED]}, new)
            texts = [fact["text"], *(o["value"]["text"] for o in before)]
        elif new["origin"] == facts.SOURCE and fact["origin"] == facts.SOURCE:
            texts = [fact["text"]]
        if any(text is not None and facts.same_text(text, new["text"]) for text in texts):
            raise VersionError("ALREADY_SAID", f"this is there already, in these words: {where}")


def _made_by(made: Any, by: str, at: str) -> bool:
    """Whether what the log keeps of a checked quote was made in this change, and brings nothing else."""
    return isinstance(made, dict) and made.get("by") == by and made.get("at") == at and not (
        made.get("override") or made.get("others"))


def _apply(content: dict[str, Any], op: dict[str, Any], by: str, at: str, used: dict[str, set[str]]) -> None:
    """Do one operation, as the log keeps it, to ``content``. ``used``: every state and rule key ever used."""
    name = _op_fields(op, done=True)
    if facts.writer_kind(by) not in OPERATIONS[name][2]:
        raise VersionError("NOT_THEIRS", f"{name} is not for {facts.writer_kind(by)}")
    if name in _DONE:
        made = op.get("fact") if "fact" in op else op["alias"]
        if not _made_by(made, by, at) or ("fact" in op and facts.errors(made)) or (
                name == "state" and made["origin"] not in (facts.SOURCE, facts.SUGGESTED)):
            raise VersionError("NOT_THEIRS", f"{name} brings what was not made in this change")
    if "where" in op:
        holder, key, was = _place(content, op["where"])
        fact = _fact_after(name, was, op, by, at)
        if isinstance(holder, list) and key == len(holder):
            _require_unsaid({f"{op['where'][:-3]}[{i}]": there for i, there in enumerate(holder)}, fact)
            holder.append(fact)
        else:
            holder[key] = fact
    elif name == "name":
        content["names"]["display"] = copy.deepcopy(op["display"])
    elif name == "kind":
        if content["kind"] not in records.WITH_STATES or op["kind"] not in records.WITH_STATES:
            raise VersionError("KIND", "a person, a creature and a placeholder can be one another, and nothing else")
        content["kind"] = op["kind"]
    elif name == "role":
        _require_field(content, "role")
        content["role"] = None if op["value"] is None else {"value": op["value"], "origin": records.ROLE_ORIGIN}
    elif name == "visualReference":
        _require_field(content, name)
        content[name] = op["stateKey"]
    elif name == "sheet":
        holder = _of_key(content.get("states") or [], "stateKey", op["stateKey"]) if "stateKey" in op else content
        _require_field(holder, "sheet")
        holder["sheet"] = None if op["cardId"] is None else {"cardId": op["cardId"]}
    elif name == "alias":
        content["names"]["aliases"].append(copy.deepcopy(op["alias"]))
    elif name == "addState":
        _require_field(content, "states")
        _require_new(op["stateKey"], used["states"], "state")
        if op["appearance"] != {} or op["sheet"] is not None:
            raise VersionError("STATE", "a new state brings no fact and no card: each is added by its own operation")
        content["states"].append({k: copy.deepcopy(op[k]) for k in OPERATIONS[name][0]})
    elif name == "stateIs":
        state = _of_key(content.get("states") or [], "stateKey", op["stateKey"])
        if state["kind"] != records.AGE and "ageCategory" in op:
            raise VersionError("STATE", "only an age state has an age category")
        state.update({k: copy.deepcopy(op[k]) for k in ("label", "ageCategory") if k in op})
    elif name == "addRule":
        _require_field(content, "visibility")
        _require_new(op["ruleKey"], used["rules"], "rule")
        _require_unsaid({f"visibility.{r['ruleKey']}": r["stated"] for r in content["visibility"]
                         if all(r[k] == op[k] for k in OPERATIONS["ruleIs"][1])}, op["fact"])
        content["visibility"].append({**{k: op[k] for k in ("ruleKey", "what", "shown", "part", "scope", "how")},
                                      "stated": copy.deepcopy(op["fact"])})
    else:
        rule = _of_key(content.get("visibility") or [], "ruleKey", op["ruleKey"])
        if rule["stated"]["origin"] != facts.DESIGN:
            raise VersionError("NOT_A_DESIGN", "a rule the story states is not changed, and a suggested one is accepted first")
        new = {k: op[k] for k in OPERATIONS[name][1] if k in op}
        if any(rule[k] != v for k, v in new.items()):  # it is now the rule of who changes it
            rule.update(new, stated=facts.redesign(rule["stated"], rule["stated"]["text"], by=by, at=at))


def _require_field(content: dict[str, Any], name: str) -> None:
    if name not in content:
        raise VersionError("WHERE", f"this has no {name}")


def _require_new(key: Any, used: set[str], what: str) -> None:
    if not isinstance(key, str) or key in used:
        raise VersionError("KEY_USED", f"a {what}'s key is a word that was never used")
    used.add(key)


def _changed_content(content: dict[str, Any], ops: Any, by: str, at: str, used: dict[str, set[str]]) -> dict[str, Any]:
    """``content`` after a list of done operations, as a valid record."""
    if not isinstance(ops, list) or not ops:
        raise VersionError("OPERATION", "a change is a list of operations")
    out = copy.deepcopy(content)
    for op in ops:
        try:
            _apply(out, op, by, at, used)
        except facts.FactError as err:
            raise VersionError(err.code, str(err)) from err
    found = records.record_errors(out)
    if found:
        raise VersionError("CONTENT", ", ".join(found))
    if not changed(content, out):
        raise VersionError("NO_CHANGE", "nothing is changed")
    return out


# --- a history, made from its log ----------------------------------------------------------------

_NOTHING: dict[str, Any] = {"approvedVersion": None, "pendingVersion": None, "lastVersion": 0}


def _start() -> dict[str, Any]:
    return {"head": None, "versions": {}, "used": {"states": set(), "rules": set()}}


def _pending_doc(number: int, based_on: int | None, content: Any, entry: dict[str, Any]) -> dict[str, Any]:
    return {"schema": VERSION_SCHEMA, "recordKey": entry["recordKey"], "version": number, "basedOn": based_on,
            "state": PENDING, "revision": 1, "content": content, "digest": entry["digest"], "approvals": {},
            "createdBy": entry["by"], "createdAt": entry["at"], "updatedBy": entry["by"], "updatedAt": entry["at"],
            "decidedBy": None, "decidedAt": None, "reason": None}


def _require_first_content(content: Any, by: str, at: str) -> None:
    """A new record brings suggestions of who creates it, made now, and nothing else: no quote was checked and nothing
    decided."""
    found = records.record_errors(content)
    if found:
        raise VersionError("CONTENT", ", ".join(found))
    for where, fact in facts_of(content).items():
        theirs = fact["origin"] == facts.SUGGESTED and fact["by"] == by and fact["at"] == at
        silent = fact["origin"] == facts.UNKNOWN and not where.startswith("visibility.")
        if not (theirs or silent) or fact["others"] or fact["unverified"]:
            raise VersionError("FIRST", f"a new record brings suggestions of its own writer only: {where}")
    if content["names"]["aliases"]:
        raise VersionError("FIRST", "an alias is added with its quote")
    kind = facts.writer_kind(by)
    sheets = [content.get("sheet"), *(s["sheet"] for s in content.get("states") or [])]
    if kind == facts.READ or (kind == facts.MODEL and any(sheets)) or (
            kind != facts.SCRIPT and content.get("role")) or (kind != facts.OWNER and content.get("visualReference")):
        raise VersionError("NOT_THEIRS", "what is no fact is written by those who may")


def _part_of(where: str) -> str:
    """The part a fact belongs to, by where it stands (``facts_of``)."""
    head, _, rest = where.partition(".")
    return {"states": state_part, "visibility": rule_part}.get(head, lambda _: RECORD_PART)(rest.split(".")[0])


def _left(content: dict[str, Any], named: Iterable[str]) -> dict[str, int]:
    """What the named parts still hold that nothing will use: statements that disagree, and suggestions."""
    out = {"conflicts": 0, "suggestions": 0}
    for where, fact in facts_of(content).items():
        if _part_of(where) in named:
            out["conflicts"] += len(facts.open_conflicts(fact))
            out["suggestions"] += fact["origin"] == facts.SUGGESTED
    return out


def _waiting(pending: dict[str, Any], base: dict[str, Any] | None) -> list[str]:
    before = parts(base["content"]) if base else {}
    return [p for p, held in parts(pending["content"]).items() if p not in before or not _same(before[p], held)]


def _step(state: dict[str, Any], entry: dict[str, Any], again: bool) -> dict[str, Any]:
    """The state a log entry makes of the one before it: the one place where a version is made or decided. ``again``: what
    the entry did is done again, so each content is there, and is the one the entry names. Without it, the contents are
    left out (None) and only what they must be is known."""
    head, versions = state["head"], dict(state["versions"])
    stands = {k: head[k] for k in _STANDING} if head else dict(_NOTHING)
    number, kind, detail, by, at = entry["version"], entry["kind"], entry["detail"], entry["by"], entry["at"]
    if (entry["n"] != (head["decisions"] if head else 0) + 1 or entry["previous"] != (head["lastDecision"] if head else None)
            or (head is not None and entry["recordKey"] != head["recordKey"]) or not _same(entry["before"], stands)):
        raise VersionError("ORDER", f"entry {entry['n']} does not follow the one before it")
    base = versions.get(stands["approvedVersion"])
    pending = versions.get(stands["pendingVersion"])
    if kind == CREATE:
        if head is not None or number != 1:
            raise VersionError("TRANSITION", "a record is created once")
        _require_said(entry["digest"], digest(detail["content"]))
    elif kind == PROPOSE:
        if base is None or pending is not None or number != stands["lastVersion"] + 1:
            raise VersionError("TRANSITION", "a change opens a version only on an approved one, when none is pending")
    elif pending is None or number != pending["version"]:
        raise VersionError("TRANSITION", "this version is not pending")
    elif kind == DISCARD and base is None:
        raise VersionError("NOTHING_APPROVED", "no version was approved before, so there is nothing to go back to")
    content = _made(state, base, pending, entry) if again else None
    if kind in (CREATE, PROPOSE):
        versions[number] = _pending_doc(number, stands["approvedVersion"], content, entry)
        stands.update(pendingVersion=number, lastVersion=number)
    elif kind == EDIT:
        versions[number] = {**pending, "content": content, "digest": entry["digest"], "revision": pending["revision"] + 1,
                            "updatedBy": by, "updatedAt": at}
    elif kind == DISCARD:
        _require_said(entry["digest"], pending["digest"])
        versions[number] = {**pending, "state": DISCARDED, "decidedBy": by, "decidedAt": at, "reason": entry["reason"]}
        stands.update(pendingVersion=None)
    else:
        given = {part: {"version": number, "by": by, "at": at} for part in _names(detail["parts"])}
        versions[number] = {**pending, "state": APPROVED, "content": content, "digest": entry["digest"],
                            "approvals": {**(base["approvals"] if base else {}), **given}, "decidedBy": by, "decidedAt": at,
                            "reason": entry["reason"]}
        stands.update(approvedVersion=number, pendingVersion=None)
        following = None
        if entry["digest"] != pending["digest"]:  # what was not approved goes on, as who wrote it wrote it
            following = stands["lastVersion"] + 1
            versions[following] = {**pending, "version": following, "basedOn": number, "revision": 1}
            stands.update(pendingVersion=following, lastVersion=following)
        _require_said(detail["next"], following)
    _require_said(entry["after"], stands)
    used = _used_after(state["used"], entry)
    return {"versions": versions, "used": used, "head": {
        "schema": HEAD_SCHEMA, "recordKey": entry["recordKey"], **stands, "decisions": entry["n"],
        "lastDecision": digest(entry), "usedStates": sorted(used["states"]), "usedRules": sorted(used["rules"])}}


def _used_after(used: dict[str, set[str]], entry: dict[str, Any]) -> dict[str, set[str]]:
    """The state and rule keys that were ever used, with those an entry brings."""
    def brought(items: Any, key: str, op: str | None) -> set[str]:
        return {x[key] for x in (items if isinstance(items, list) else []) if isinstance(x, dict)
                and x.get("op") == op and isinstance(x.get(key), str)}

    content, ops = entry["detail"].get("content"), entry["detail"].get("ops")
    made = content if isinstance(content, dict) else {}
    return {"states": used["states"] | brought(made.get("states"), "stateKey", None) | brought(ops, "stateKey", "addState"),
            "rules": used["rules"] | brought(made.get("visibility"), "ruleKey", None) | brought(ops, "ruleKey", "addRule")}


def _made(state: dict[str, Any], base: dict[str, Any] | None, pending: dict[str, Any] | None,
          entry: dict[str, Any]) -> dict[str, Any]:
    """What an entry did, done again with the rules of today: the content of its version. Refused when no change could
    have done it, or when it made something else."""
    kind, detail, by, at = entry["kind"], entry["detail"], entry["by"], entry["at"]
    _require_decision(by, at, entry["reason"])
    if kind == CREATE:
        content = detail["content"]
        _require_first_content(content, by, at)
        _require_said(content["recordKey"], entry["recordKey"])
    elif kind in (PROPOSE, EDIT):
        before = (pending or base)["content"]
        content = _changed_content(before, detail["ops"], by, at, {n: set(k) for n, k in state["used"].items()})
        _require_said(detail["changed"], changed(before, content))
    elif kind == DISCARD:
        content = pending["content"]
    else:
        _require_parts(pending, base, detail["parts"])
        content = _approved_content(pending["content"], detail["parts"], base)
        _require_alone(content)
        _require_said(detail["left"], _left(content, detail["parts"]))
    _require_said(entry["digest"], digest(content))
    return copy.deepcopy(content)


def _require_alone(content: dict[str, Any]) -> None:
    found = records.record_errors(content)
    if found:
        raise VersionError("CONTENT", f"what is approved does not stand by itself: {', '.join(found)}")


def _require_said(said: Any, made: Any) -> None:
    if not _same(said, made):
        raise VersionError("ORDER", "an entry says something else than what was done")


def _names(named: Any) -> list[str]:
    if not isinstance(named, list) or not named or not all(isinstance(p, str) for p in named) or (
            len(set(named)) != len(named)):
        raise VersionError("PARTS", "an approval names the parts it is about, each once")
    return named


def _require_parts(pending: dict[str, Any], base: dict[str, Any] | None, named: Any) -> None:
    there, waits = parts(pending["content"]), _waiting(pending, base)
    if not set(_names(named)) <= set(there):
        raise VersionError("PART_UNKNOWN", ", ".join(p for p in named if p not in there))
    if not set(named) <= set(waits):
        raise VersionError("PART_APPROVED", f"approved, and not changed since: {', '.join(p for p in named if p not in waits)}")
    if base is None and RECORD_PART not in named:
        raise VersionError("RECORD_FIRST", "a state or a rule is approved with its record, or after it")
    before = facts_of(base["content"]) if base else {}
    torn = [where for where, fact in facts_of(pending["content"]).items() if _part_of(where) in named
            and facts.open_conflicts(fact) and facts.value(before.get(where)) is not None]
    if torn:
        raise VersionError("OPEN_CONFLICT", f"story statements disagree where a value was approved: {', '.join(torn)}")


def _decision_errors(entry: Any) -> bool:
    """Whether a log entry is no entry. Of who, when and why it needs only that they are said: the rest, and what it did,
    is checked by doing it again."""
    if not isinstance(entry, dict) or set(entry) != _DECISION or entry["schema"] != DECISION_SCHEMA:
        return True
    if not isinstance(entry["kind"], str) or entry["kind"] not in _DETAIL or not isinstance(entry["detail"], dict) or (
            set(entry["detail"]) != _DETAIL[entry["kind"]]):
        return True
    if not _is_number(entry["n"]) or not _is_number(entry["version"]) or not isinstance(entry["recordKey"], str):
        return True
    if not isinstance(entry["digest"], str) or not facts.FINGERPRINT.fullmatch(entry["digest"]):
        return True
    return not _said(entry) or (entry["kind"] in (APPROVE, DISCARD) and not entry["by"].startswith(_OWNERS))


def _said(entry: dict[str, Any]) -> bool:
    return all(isinstance(entry[k], str) and entry[k] for k in ("by", "at", "reason"))


def _is_content(content: Any, record_key: str) -> bool:
    """Whether a content has what its readers need, whatever else a record may hold, now or later: whose it is, what it is,
    and the states and the rules by their keys, each with how it applies."""
    if not isinstance(content, dict) or content.get("recordKey") != record_key or not isinstance(content.get("kind"), str):
        return False
    for name, key, applies in (("states", "stateKey", "appliesTo"), ("visibility", "ruleKey", "scope")):
        items = content.get(name, [])
        if not isinstance(items, list) or not all(isinstance(x, dict) and isinstance(x.get(key), str)
                                                  and isinstance(x.get(applies), str) for x in items):
            return False
        if len({x[key] for x in items}) != len(items):
            return False
    return True


def _sealed_parts(content: dict[str, Any]) -> set[str]:
    """The parts of a content as this ``DECISION_SCHEMA`` names them, whatever ``parts`` says later."""
    return {"record", *(f"state_{s['stateKey']}" for s in content.get("states", [])),
            *(f"rule_{r['ruleKey']}" for r in content.get("visibility", []))}


def _read(decisions: Any, again: bool) -> dict[str, Any]:
    """What a log makes. Refused where an entry does not follow from the ones before it."""
    if not isinstance(decisions, list) or not decisions or not _plain(decisions):
        raise VersionError("LOG", "a history has a log of decisions")
    state = _start()
    for n, entry in enumerate(decisions, start=1):
        if _decision_errors(entry):
            raise VersionError("LOG", f"entry {n} is no decision")
        try:
            state = _step(state, entry, again)
        except VersionError as err:
            raise VersionError(err.code, f"entry {n}: {err}") from err
    return state


def _load(history: Any, again: bool) -> tuple[list[str], dict[str, Any] | None]:
    """What is wrong with a history, and the state it is in when nothing is."""
    if not isinstance(history, dict) or set(history) != {"head", "versions", "decisions"} or not _plain(history) or (
            not isinstance(history["versions"], list)):
        return ["SHAPE"], None
    try:
        state = _read(history["decisions"], again)
    except VersionError as err:
        return [str(err)], None
    out = [] if _same(history["head"], state["head"]) else ["HEAD"]
    stored = {doc.get("version"): doc for doc in history["versions"] if isinstance(doc, dict)
              and _is_number(doc.get("version"))}
    if len(stored) != len(history["versions"]) or set(stored) != set(state["versions"]):
        out.append("VERSIONS")
        return out, None
    for n, made in sorted(state["versions"].items()):
        full = {**made, "content": stored[n].get("content")}  # the seal: whatever it is, it has the digest the log names
        fits = _same(stored[n], full) and digest(full["content"]) == made["digest"] and (
            _is_content(full["content"], made["recordKey"])) and _holds_parts(full, state["versions"].get(made["basedOn"]))
        if not fits:
            return [*out, f"VERSION:{n}"], None
        state["versions"][n] = full
    return out, None if out else state


def _holds_parts(doc: dict[str, Any], base: dict[str, Any] | None) -> bool:
    """Whether an approved version holds exactly the parts that were approved, and one that is not holds at least those of
    the version it is based on."""
    held, approved_before = _sealed_parts(doc["content"]), set(base["approvals"]) if base else set()
    return held == set(doc["approvals"]) if doc["state"] == APPROVED else approved_before <= held


def seal_errors(history: Any) -> list[str]:
    """What is wrong with the seal of a history, or []. Never raises. See above."""
    return _load(history, again=False)[0]


def history_errors(history: Any) -> list[str]:
    """What is wrong with a history, or []. Never raises. Everything it did is done again with the rules of today, and must
    make what is stored."""
    return _load(history, again=True)[0]


def _valid(history: Any, *, again: bool = False) -> dict[str, Any]:
    """The state of a history. ``again``: for whatever changes or decides."""
    found, state = _load(history, again)
    if state is None:
        raise VersionError("HISTORY", ", ".join(found))
    return state


# --- reading -------------------------------------------------------------------------------------


def current(history: History) -> dict[str, Any]:
    """The record as it stands now: its pending version where there is one, else what was approved. What an episode's
    link is checked against."""
    return copy.deepcopy(_current(_valid(history)))


def _current(state: dict[str, Any]) -> dict[str, Any]:
    return state["versions"][state["head"]["pendingVersion"] or state["head"]["approvedVersion"]]["content"]


def approved(history: History, number: int) -> dict[str, Any]:
    """An approved version: ``{content, parts, digest}``. Every part in it was approved. Who pins it keeps the digest.

    **Approved is not the same as counting.** ``rc3_step3_facts.value(fact)`` says whether a fact counts, and what with:
    None for a suggestion, for what is not known, and while story statements disagree, also inside an approved part. What
    a rule says (``what``, ``shown``, ``part``, ``scope``, ``how``) counts only when the value of its ``stated`` is not None.

    This goes by the seal: the content is the one the log names, and no rule is asked whether a change could have made it.
    So whoever builds on it, a package for one, first requires ``history_errors(history) == []``."""
    return copy.deepcopy(_approved(_valid(history), number))


def _approved(state: dict[str, Any], number: Any) -> dict[str, Any]:
    doc = state["versions"].get(number) if _is_number(number) else None
    if doc is None or doc["state"] != APPROVED:
        raise VersionError("NOT_APPROVED", "this is not an approved version of this record")
    return {"content": doc["content"], "parts": sorted(doc["approvals"]), "digest": doc["digest"]}


def waiting(history: History) -> list[str]:
    """The parts of the pending version that an approval can name: not approved yet, or changed since."""
    state = _valid(history)
    pending = state["versions"].get(state["head"]["pendingVersion"])
    return _waiting(pending, state["versions"].get(pending["basedOn"])) if pending else []


# --- changing ------------------------------------------------------------------------------------


def _read_now(history: Any, read: Any) -> dict[str, Any]:
    """The state of a history, when it is the one the caller read."""
    state = _valid(history, again=True)
    if type(read) is not int or read != state["head"]["decisions"]:
        raise VersionError("STALE", f"the record was changed since it was read: {state['head']['decisions']} decisions")
    return state


def _written(state: dict[str, Any], kind: str, number: int, content: dict[str, Any], detail: dict[str, Any], by: str,
             at: str, reason: str, record_key: str, stands: dict[str, Any]) -> dict[str, Any]:
    """What a decision writes: ``{head, versions, decision}``, the versions being those that are new or changed."""
    head = state["head"]
    entry = {"schema": DECISION_SCHEMA, "n": (head["decisions"] if head else 0) + 1,
             "previous": head["lastDecision"] if head else None, "kind": kind, "recordKey": record_key, "version": number,
             "digest": digest(content), "by": by, "at": at, "reason": reason.strip(),
             "before": {k: head[k] for k in _STANDING} if head else dict(_NOTHING), "after": stands, "detail": detail}
    made = _step(state, entry, again=True)
    return copy.deepcopy({"head": made["head"], "versions": _new_docs(state, made), "decision": entry})


def _new_docs(state: dict[str, Any], made: dict[str, Any]) -> list[dict[str, Any]]:
    """The versions a step wrote: every other one is the very one that was there."""
    return [doc for n, doc in sorted(made["versions"].items()) if state["versions"].get(n) is not doc]


def create(content: dict[str, Any], *, by: str, at: str, reason: str) -> dict[str, Any]:
    """A new record: version 1, pending. Nothing of it counts before it is approved. It brings suggestions of its writer
    and nothing else: what the story says, and what a person decides, is added by ``change``. A record made from the
    glossary, with the role it states, is created by the code that made it (``script:…``), also when it answers the owner's
    "new": ``reason`` says so, and the link names them."""
    _require_decision(by, at, reason)
    _require_document(content, "CONTENT")
    _require_first_content(content, by, at)
    return _written(_start(), CREATE, 1, content, {"content": content}, by, at, reason, content["recordKey"],
                    {"approvedVersion": None, "pendingVersion": 1, "lastVersion": 1})


def change(history: History, ops: list[dict[str, Any]], *, decisions: int, by: str, at: str, reason: str,
           links: Iterable[dict[str, Any]], texts: Texts | None = None) -> dict[str, Any]:
    """Change a record by operations (``OPERATIONS``): its pending version, or a new one on what is approved. All of them
    are done, or none. ``texts``: the paragraphs of every episode a quote is taken from. ``links``: every episode's link
    to the record (``{link, fromSeries}``); a change that would leave one without a state or a rule it uses is refused, and
    so is one when a link cannot be read. That every link is given, and that nothing is written meanwhile, is the store's."""
    _require_decision(by, at, reason)
    state = _read_now(history, decisions)
    _require_document(ops, "OPERATION")
    if not isinstance(ops, list) or not ops:
        raise VersionError("OPERATION", "a change is a list of operations")
    head = state["head"]
    before = _current(state)
    try:
        done = [_done(op, by, at, {} if texts is None else texts) for op in ops]
    except (facts.FactError, records.RecordError) as err:
        raise VersionError(err.code, str(err)) from err
    after = _changed_content(before, done, by, at, {n: set(k) for n, k in state["used"].items()})
    _require_links(links, before, after)
    stands = {k: head[k] for k in _STANDING}
    detail = {"ops": done, "changed": changed(before, after)}
    if head["pendingVersion"] is not None:
        return _written(state, EDIT, head["pendingVersion"], after, detail, by, at, reason, head["recordKey"], stands)
    number = head["lastVersion"] + 1
    return _written(state, PROPOSE, number, after, detail, by, at, reason, head["recordKey"],
                    {**stands, "pendingVersion": number, "lastVersion": number})


def _require_pending(state: dict[str, Any], version: Any) -> dict[str, Any]:
    pending = state["versions"].get(state["head"]["pendingVersion"])
    if pending is None:
        raise VersionError("NO_PENDING", "no version of this record is pending")
    if not _is_number(version) or version not in state["versions"]:
        raise VersionError("VERSION_UNKNOWN", "this record has no such version")
    if version != pending["version"]:
        raise VersionError("IMMUTABLE", f"version {version} is {state['versions'][version]['state']} and does not change")
    return pending


def approve(history: History, *, version: int, named: list[str], decisions: int, owner_id: str | None, by: str, at: str,
            reason: str) -> dict[str, Any]:
    """The owner approves the ``named`` parts of the pending version. That version then holds them, and the parts that
    were approved before, and never changes again. Whatever else the pending version held goes on as the next one.

    Refused (``OPEN_CONFLICT``, naming each field) when a named part holds an open conflict in a field that has an approved
    value: approving it would take that value away. The conflict is settled first (``choose``)."""
    _require_decision(by, at, reason)
    _require_owner(by, owner_id)
    state = _read_now(history, decisions)
    pending = _require_pending(state, version)
    _require_document(named, "PARTS")
    base = state["versions"].get(pending["basedOn"])
    _require_parts(pending, base, named)
    content = _approved_content(pending["content"], named, base)
    following = None if _same(content, pending["content"]) else state["head"]["lastVersion"] + 1
    stands = {"approvedVersion": version, "pendingVersion": following,
              "lastVersion": following or state["head"]["lastVersion"]}
    _require_alone(content)
    detail = {"parts": list(named), "next": following, "left": _left(content, named)}
    return _written(state, APPROVE, version, content, detail, by, at, reason, pending["recordKey"], stands)


def discard(history: History, *, version: int, decisions: int, owner_id: str | None, by: str, at: str, reason: str,
            links: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """The owner gives up the pending version: the record is again what was approved, all of it and nothing else. The
    version is kept as it was, and its number is not used again. Refused when nothing was approved before, and when an
    episode's link uses a state or a rule that only the pending version has."""
    _require_decision(by, at, reason)
    _require_owner(by, owner_id)
    state = _read_now(history, decisions)
    pending = _require_pending(state, version)
    base = state["versions"].get(state["head"]["approvedVersion"])
    if base is None:
        raise VersionError("NOTHING_APPROVED", "no version was approved before, so there is nothing to go back to")
    _require_links(links, pending["content"], base["content"])
    return _written(state, DISCARD, version, pending["content"], {}, by, at, reason, pending["recordKey"],
                    {**{k: state["head"][k] for k in _STANDING}, "pendingVersion": None})


# What of a link depends on what the record holds. Everything else is the link itself.
_OF_THE_RECORD = ("STATE_UNKNOWN:", "STATE_BY_MOMENTS:", "NOT_BY_MOMENTS:", "NAMED_BY_SCRIPT:")


def _link_errors(link: Any, content: dict[str, Any], from_series: bool) -> tuple[list[str], list[str]]:
    """What is wrong with a link itself, and what in it does not fit the record."""
    if not _plain(link):
        return ["SHAPE"], []
    found = records.link_errors(link, content, from_series=from_series)
    unfit = [e for e in found if e.startswith(_OF_THE_RECORD)]
    broken = [e for e in found if e not in unfit]
    if not broken and not all(entry["stateKey"] is None or isinstance(entry["stateKey"], str) for entry in link["ids"]):
        broken = ["STATE_KEY"]
    return broken, unfit


def _uses(link: dict[str, Any], content: dict[str, Any]) -> set[tuple[str, str]]:
    """The states and rules of a record that a link uses, in the way it uses them."""
    by_ids = {s["stateKey"] for s in content.get("states") or [] if s["appliesTo"] == records.BY_IDS}
    by_moments = {s["stateKey"] for s in content.get("states") or []} - by_ids
    rules = {r["ruleKey"] for r in content.get("visibility") or [] if r["scope"] == records.BY_MOMENTS}
    used = {("id", entry["stateKey"]) for entry in link["ids"] if isinstance(entry["stateKey"], str)}
    used |= {("moments", key) for key in link["stateMoments"]} | {("rule", key) for key in link["visibilityMoments"]}
    there = {("id", k) for k in by_ids} | {("moments", k) for k in by_moments} | {("rule", k) for k in rules}
    return used & there


def _require_links(links: Any, before: dict[str, Any], after: dict[str, Any]) -> None:
    """No episode's link is left without something of the record that it uses. A link that cannot be read is refused:
    what it uses cannot be told."""
    if not isinstance(links, (list, tuple)):
        raise VersionError("LINKS", "the links of every episode are given, as a list")
    for used in links:
        if not isinstance(used, dict) or set(used) != {"link", "fromSeries"} or type(used["fromSeries"]) is not bool:
            raise VersionError("LINKS", "an episode's link comes with whether its record is the series'")
        broken, unfit = _link_errors(used["link"], before, used["fromSeries"])
        if broken:
            raise VersionError("LINKS", f"a link that is none: {', '.join(broken)}")
        lost = _uses(used["link"], before) - _uses(used["link"], after)
        new = [e for e in _link_errors(used["link"], after, used["fromSeries"])[1] if e not in unfit]
        if lost or new:
            raise VersionError("LINK", ", ".join([*new, *sorted(key for _, key in lost)]))


def extends(old: History, new: History) -> list[str]:
    """Why ``new`` is not ``old`` with more decisions added to it, or []: both are whole, and every decision of ``old``
    stands where it stood. A decided version is then as it was, since the log makes it."""
    broken = [f"OLD:{e}" for e in seal_errors(old)] + [f"NEW:{e}" for e in history_errors(new)]
    if broken:
        return broken
    kept = new["decisions"][: len(old["decisions"])]
    return [] if len(kept) == len(old["decisions"]) and _same(kept, old["decisions"]) else ["DECISIONS"]


def applied(history: History | None, result: Any) -> History:
    """``history`` (None: there is none yet) with what a change writes. What the decision did is done again: refused when
    no change could have done it, or when the documents written are not what it makes. (A quote was checked when it was
    added, against a text that is not here. So a store takes operations from a caller, never a result.)"""
    if not isinstance(result, dict) or set(result) != {"head", "versions", "decision"} or not _plain(result) or (
            not isinstance(result["versions"], list)):
        raise VersionError("NOT_APPLICABLE", "this is no result of a change")
    state = _valid(history, again=True) if history is not None else _start()
    if _decision_errors(result["decision"]):
        raise VersionError("LOG", "this is no decision")
    made = _step(state, result["decision"], again=True)
    if not _same(result["head"], made["head"]) or not _same(
            sorted(result["versions"], key=digest), sorted(_new_docs(state, made), key=digest)):
        raise VersionError("NOT_APPLICABLE", "the documents are not what the decision makes")
    return copy.deepcopy({"head": made["head"], "versions": [doc for _, doc in sorted(made["versions"].items())],
                          "decisions": [*(history["decisions"] if history is not None else []), result["decision"]]})


# --- a series record in an episode ---------------------------------------------------------------


def _log_state(log: Any, state: dict[str, Any], episode: Any, again: bool) -> dict[str, Any] | None:
    """The last confirmation of one episode, None when there is none. Refused when the log does not fit together, names
    another episode or record, or a version that was not approved yet when it was confirmed. ``again``: each must also be
    one that could be made today."""
    if not isinstance(episode, str) or (again and not facts.EPISODE.fullmatch(episode)):
        raise VersionError("EPISODE", "a confirmation is for one episode")
    if not isinstance(log, list) or not _plain(log):
        raise VersionError("LOG", "the confirmations of an episode are a list")
    head = state["head"]
    last: dict[str, Any] | None = None
    for n, entry in enumerate(log, start=1):
        if not isinstance(entry, dict) or set(entry) != _CONFIRMATION or entry["schema"] != CONFIRMATION_SCHEMA or (
                not _is_number(entry["n"]) or not _is_number(entry["version"]) or not _is_number(entry["decisions"])):
            raise VersionError("LOG", f"entry {n} is no confirmation")
        if not _said(entry) or not entry["by"].startswith(_OWNERS) or (again and (
                facts.writer_kind(entry["by"]) != facts.OWNER or not facts.is_time(entry["at"]) or (
                    not facts.filled(entry["reason"])))):
            raise VersionError("LOG", f"entry {n} is not the owner's")
        if entry["n"] != n or entry["previous"] != (digest(last) if last else None) or entry["episode"] != episode or (
                entry["recordKey"] != head["recordKey"]):
            raise VersionError("LOG", f"entry {n} does not follow the one before it, or is another's")
        if not (last["decisions"] if last else 0) <= entry["decisions"] <= head["decisions"] or (
                entry["decisions"] < state["approvedAt"].get(entry["version"], head["decisions"] + 1)):
            raise VersionError("LOG", f"entry {n} confirms a version that was not approved then")
        last = entry
    return last


def _with_approvals(history: Any, *, again: bool) -> dict[str, Any]:
    """The state of a history, with the entry that approved each version. The order is the log's, not a clock's."""
    state = _valid(history, again=again)
    return {**state, "approvedAt": {e["version"]: e["n"] for e in history["decisions"] if e["kind"] == APPROVE}}


def confirmation_errors(log: Any, history: History, *, episode: str) -> list[str]:
    """What is wrong with the confirmations of one episode, oldest first, or []. Who may confirm is ``for_episode``'s."""
    try:
        _log_state(log, _with_approvals(history, again=False), episode, again=True)
    except VersionError as err:
        return [str(err)]
    return []


def confirm_series(history: History, link: dict[str, Any], log: list[dict[str, Any]], *, episode: str, version: int,
                   confirmations: int, owner_id: str | None, by: str, at: str, reason: str) -> dict[str, Any]:
    """The owner confirms one approved version of a series record for one episode: ``{seriesRecord, decision}``, the
    field of the link to write and the entry to add to the episode's log. ``confirmations``: how many of them the caller
    read, as ``decisions`` elsewhere; a request that is late or sent twice is STALE.

    Refused when that version has not every state and rule the link uses. Confirming again is also how a link that lost
    its confirmation, or holds something else there, gets it back."""
    _require_decision(by, at, reason)
    _require_owner(by, owner_id)
    state = _with_approvals(history, again=True)
    last = _log_state(log, state, episode, again=True)
    if type(confirmations) is not int or confirmations != len(log):
        raise VersionError("STALE", f"the episode was confirmed since it was read: {len(log)} confirmations")
    content = _approved(state, version)["content"]
    kept = {**link, "seriesRecord": None} if isinstance(link, dict) and "seriesRecord" in link else link
    broken = [*itertools.chain(*_link_errors(kept, content, True))]
    if broken:
        raise VersionError("LINK", ", ".join(broken))
    there = link["seriesRecord"]
    if last and last["version"] == version and _plain(there) and _same(there, _series_record(last)):
        raise VersionError("ALREADY_CONFIRMED", f"version {version} is confirmed for this episode")
    entry = {"schema": CONFIRMATION_SCHEMA, "n": len(log) + 1, "previous": digest(last) if last else None,
             "episode": episode, "recordKey": state["head"]["recordKey"], "version": version,
             "decisions": state["head"]["decisions"], "by": by, "at": at, "reason": reason.strip()}
    return {"seriesRecord": _series_record(entry), "decision": entry}


def _series_record(entry: dict[str, Any]) -> dict[str, Any]:
    return {"confirmedVersion": entry["version"], "by": entry["by"], "at": entry["at"]}


def for_episode(history: History, link: Any, *, from_series: bool, episode: str | None = None, log: Any = (),
                owners: Iterable[str] = ()) -> dict[str, Any] | None:
    """What of a record counts as approved in one episode: ``{version, missing, unfit}``, or None when nothing does.
    ``missing`` is what the link uses and this version does not have: the IDs that stand for no state of it, the states and
    the rules that apply by moments. Nothing of those is approved. ``unfit``: what else of the link does not fit it.

    **What is not ``missing`` is approved, and need not count.** A state or a rule that is there may hold suggestions, fields
    that are not known or statements that disagree, and nothing else. ``rc3_step3_facts.value(fact)`` says whether a fact
    counts, and a rule counts only when the value of its ``stated`` is not None (``approved``). This goes by the seal too:
    whoever builds on it, a package for one, first requires ``history_errors(history) == []``.

    A project's own record counts at its approved version. A series' record counts only once the owner confirmed it for
    this episode, and at the version they confirmed: a newer approved version changes nothing here until it is confirmed
    too. It counts for nothing when the episode's ``log`` does not fit together, the link says something else than its
    last entry, or that entry is not of one of ``owners`` (the uids that may decide, and those that could before)."""
    state = _with_approvals(history, again=False)
    if type(from_series) is not bool:
        raise VersionError("LINK", "whether a record is the series' is said")
    number = state["head"]["approvedVersion"]
    if from_series:
        try:
            last = _log_state(list(log) if isinstance(log, tuple) else log, state, episode, again=False)
        except VersionError:
            return None
        if last is None or not isinstance(owners, (list, tuple, set, frozenset)) or last["by"] not in {
                bindings.owner_actor(uid) for uid in owners if isinstance(uid, str) and uid.strip()}:
            return None
        if not isinstance(link, dict) or not _plain(link) or not _same(link.get("seriesRecord"), _series_record(last)):
            return None
        number, link = last["version"], {**link, "seriesRecord": None}  # it is what the log says: not read again
    if number is None:
        return None
    content = state["versions"][number]["content"]
    broken, unfit = _link_errors(link, content, from_series)
    if broken:
        return None
    there = _uses(link, content)
    missing = {"ids": [entry["id"] for entry in link["ids"] if ("id", entry["stateKey"]) not in there and (
                   entry["stateKey"] is not None or "states" in content)],
               "states": sorted(k for k in link["stateMoments"] if ("moments", k) not in there),
               "rules": sorted(k for k in link["visibilityMoments"] if ("rule", k) not in there)}
    return {"version": number, "missing": missing, "unfit": [
        e for e in unfit if not e.startswith(("STATE_", "NOT_BY_MOMENTS:"))]}

"""Step 3 S3-107 (A-19, contract K-3): the package, ``rc3.step3.package.v2``. What a later step reads of the approved
Step 3 records of one episode, built at one moment from one read of the store. Read only.

The Step 3 proposal (revision 3, 2026-11-22), sections 5.11, 5.12, 9.4 and 10.5; the master plan's K-3 row and A-19 row.

**What is in it.**

- ``lookup``: each script ID of the episode's links -> its record key, the state it stands for, and whether both are
  approved;
- ``entries``: each approved record (one entry per record key): its approved version, the version's digest, the parts
  that were approved, the identity marks its approvals carry, its display name, every fact that **counts** by its place
  (``facts``, ``rc3_step3_facts.value``: an override where there is one, else a story fact or a design), the places of the
  facts that do not count (``omitted``: a suggestion, what is not known, story statements that disagree; never their
  text), its approved states and the visibility rules whose statement counts;
- ``scenes``: each scene of the script, with its cast: the records its lines name by ID (in the order the lines name
  them), then the records whose ``appearsIn`` paragraphs the scene cites (placeholders, groups and members made in
  Step 3: ``rc3_step3_records.link_errors`` allows ``appearsIn`` for no one else); for each member the IDs it is
  in the scene by, the states that apply there and the visibility rules that apply there;
- ``pins``: each approved record's version and digest, and the sheet each approved state (or prop) names; ``rooms`` is
  None: approved rooms are pinned once K-4 can be read (K-4b);
- ``notApproved``: everything left out, each with its reason (below);
- ``roles`` and ``kinds`` (E-04b, CD-66, the A-19 amendment; schema v2): each linked record's role (``main``,
  ``supporting``, ``extra``) and kind, **approved or not**, from the record's **current** version (its pending version
  where there is one), so a role corrected in Step 3 counts at once, without a new approval. Structure only: no text,
  outside ``entries``. None where it is not known: the record cannot be read, is missing, its history does not hold, or
  it carries no role (a kind without one, or a role the glossary never gave). For the readiness gate before Direction
  (S3-110, ``rc3_step3_gate``) and nothing else: the planning reads (``rc3_step3_planning``) never read either map, so
  no role reaches a model (Q7; pinned by ``tests/test_rc3_step3_gate_package.py``). ``role_of`` and ``kind_of`` read
  them; a package of schema v1 (stored by E-03 before the amendment) has neither, and reads as role and kind unknown;
- ``undecidedRules`` (E-04b fix pass MC-2, the same amendment): for each approved record, the keys of the visibility
  rules of its approved version that the tool raised and nobody decided (still a suggestion, or story statements that
  still disagree). A dismissed rule is decided and is not listed. Rule keys only, no text; for the gate's visibility
  row (section 12.5), never read by the planning reads; ``undecided_rules_of`` reads it (a package without it, v1 or
  v2 before the fix pass, reads as **not known**: the gate then treats every rule in ``omitted`` as undecided);
- ``digest``: SHA-256 of the rest, in one fixed form. The same read, script and paragraphs give the same package, byte
  for byte.

**Approved only, fail closed.** A record counts only when all of this holds; otherwise it has no entry, its IDs stand in
the lookup as not approved, and ``notApproved`` names it with the first reason that holds, in this order:
``UNREADABLE`` (its documents are not as the store writes them, or an approval carries a mark the approver rule never
writes; a document at an address it does not belong to, or a link the store would not write, refuses the whole read), ``MISSING`` (no record of its key in the project),
``SERIES`` (the link carries a series confirmation: series records are not read here, Q13), ``HISTORY`` (its history does
not hold: ``rc3_step3_versions.history_errors``, which ``approved`` requires of a package), ``LINK`` (the link does not fit
the record as it stands now: ``rc3_step3_records.link_errors``), ``NOT_APPROVED`` (no approved version), ``NO_MARK`` (an
approval that made the approved version carries no identity mark). Within an approved record, an ID whose state is not
an approved state applied by ID is ``STATE_NOT_APPROVED``; the moments (``stateMoments``, ``visibilityMoments``) of a
state or a rule that is not approved (or whose statement does not count) are left out as ``STATE_NOT_APPROVED`` or
``RULE_NOT_APPROVED``; a moment (those, and ``appearsIn``) whose paragraph the given text does not have with the same
fingerprint is ``MOMENT_NOT_FOUND``. A record that is not approved is in a scene's cast only where a line names it. A script ID no link holds is ``NO_RECORD``. A suggestion's text is never
in a package.

**What it decides nothing about.** Who may approve, and what the identity marks mean (condition 4: an approval marked
``unverified`` is re-confirmed before it is trusted for production use) are the approver rule's; the marks are carried
as stored. How a state's look text is composed in one language from shared traits and its own (Q4) is the reader's
(S3-205, E-04). Whether a reveal has happened (M11) is not known here: an ``until_reveal`` rule is listed with its scope.
The gate (S3-110) is not here: what is not approved is listed, never let in.

**A later change.** A package is a value: a change to a record never changes one. ``changed_records`` says which records
of an earlier package a newer one sees differently (the direction is then "not current", E-04's to mark). A change of
role or kind alone is not one of them: no planning step reads either (the digest still changes).

**Switch and opt-in.** ``build_for_episode`` and ``records_changed_since`` read only when the K-2 routes would: the one
shared rule ``rc3_step3_access`` (A-19 review H1). The Step 3 records switch, together with the foundation switch, or they
refuse ``OFF``; then the project must be on the server's opt-in list and never the frozen evidence project (Question C,
conditions 3, 7 and 9), or they refuse ``NOT_OPTED_IN``. Both refusals come before anything is read. The switches stay off
everywhere until the A-09 rules are deployed (G-5, SA-4).

**Its callers** (pinned by ``tests/test_rc3_step3_package.py::test_only_the_direction_handler_calls_the_package``), each
through ``build_for_episode`` only, with no ``settings`` argument, and each checking the person first (C2):

- the direction handler (E-03, ``app/workers/handlers/rc3_direction_generation.py``), once per direction, in the worker;
- the render pins (C-07, ``app/services/rc4_render_pins.py``);
- the K-2 cast route (S3-207, ``GET /rc3-step3-records/cast`` in ``app/api/routes/rc3_step3_records.py``), from the API:
  **one build per cast read** (once per page load of the character page, and again after its records change shape or an
  approval or answer is taken), with the run's script and no paragraphs, only to say who shares which scene;
- the readiness gate before Direction (E-04b, S3-110, ``app/services/rc3_step3_gate.py``), from the API: one build per
  Direction submit while ``rc3_step3_planning_enabled`` is on, after the route's person check
  (``require_project_access``), with the run's script and no paragraphs (what it decides does not depend on them).

**Off the event loop.** ``build`` runs in the default executor (``asyncio.to_thread``), not in the store's planning
threads: this module may not import the store (the store's users are pinned to the K-2 routes by a test). Like the
store's planning, a build is **not bounded in time** (it replays each linked record's history once); for the cast route
this cost is paid per request, on the API's default thread pool (S3-207 DF-6: no cache yet).

Pure but for those two: no provider, no clock, no Firestore client of its own (the store is given), no write.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import unicodedata
from typing import Any

from app.core import rc3_step3_access as access
from app.core import rc3_step3_facts as facts
from app.core import rc3_step3_records as records
from app.core import rc3_step3_versions as versions
from app.core import rc4_picture_pins as picture_pins

SCHEMA = "rc3.step3.package.v2"
# Stored by E-03 before the A-19 amendment (E-04b): no ``roles`` or ``kinds``; read as role and kind unknown.
SCHEMA_V1 = "rc3.step3.package.v1"

# Why something is not in the package, in the order a record's reasons are asked.
UNREADABLE, MISSING, SERIES, HISTORY, LINK, NOT_APPROVED, NO_MARK = (
    "UNREADABLE", "MISSING", "SERIES", "HISTORY", "LINK", "NOT_APPROVED", "NO_MARK")
STATE_NOT_APPROVED, RULE_NOT_APPROVED = "STATE_NOT_APPROVED", "RULE_NOT_APPROVED"
MOMENT_NOT_FOUND, NO_RECORD = "MOMENT_NOT_FOUND", "NO_RECORD"

OFF = "OFF"  # the switch is off: nothing was read
NOT_OPTED_IN = "NOT_OPTED_IN"  # the project is not opted in, or is the frozen evidence project: nothing was read
SCRIPT = "SCRIPT"  # a script the package cannot be built from
PARAGRAPHS = "PARAGRAPHS"  # paragraphs the package cannot be built from

# Where a fact that counts may come from: what is no fact is the record's structure, and only these parts of it go in.
_STATE_FIELDS = ("kind", "label", "ageCategory", "modifies", "appliesTo", "sheet")
_RULE_FIELDS = ("what", "shown", "part", "scope", "how")
_ALWAYS = ("always", "until_reveal")  # a rule not tied to paragraphs: it applies in every scene


class PackageError(ValueError):
    """A package that is not built. ``code``: ``OFF``, ``NOT_OPTED_IN``, ``SCRIPT`` or ``PARAGRAPHS``."""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code


# --- what the package is given -----------------------------------------------------------------------------------------


def _number(paragraph: Any) -> int | None:
    """A paragraph's number: ``P0007`` and ``P00007`` are one paragraph. None for what is no paragraph ID."""
    if isinstance(paragraph, str) and facts.PARAGRAPH.fullmatch(paragraph):
        return int(paragraph[1:])
    return None


def _ids(value: Any, what: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
        raise PackageError(SCRIPT, f"{what} is a list of IDs")
    return value


def scenes_of(script: Any) -> list[tuple[str, list[str], list[int]]]:
    """Each scene of a script, in its order: its ID, the actor IDs its beats name (trimmed and in NFC, as a link holds an
    ID; first seen, no repeats) and the
    paragraphs it cites (its own ``source_refs``, then each beat's; first seen, no repeats). Refused, never read
    leniently, when a scene, a beat or a reference is not of the script's form, or a scene ID is used twice."""
    scenes = script.get("scenes") if isinstance(script, dict) else None
    if not isinstance(scenes, list):
        raise PackageError(SCRIPT, "a script is a map with a list of scenes")
    out: list[tuple[str, list[str], list[int]]] = []
    for scene in scenes:
        if not isinstance(scene, dict) or not isinstance(scene.get("scene_id"), str) or not scene["scene_id"]:
            raise PackageError(SCRIPT, "a scene is a map with its ID")
        beats = scene.get("beats", [])
        if not isinstance(beats, list) or not all(isinstance(b, dict) for b in beats):
            raise PackageError(SCRIPT, f"scene {scene['scene_id']}: its beats are maps")
        actors: list[str] = []
        cited: list[int] = []
        refs = [*_ids(scene.get("source_refs", []), "source_refs")]
        for beat in beats:
            for given in _ids(beat.get("actor_refs", []), "actor_refs"):
                # CD-103 second fix pass (FP-Low-1): an actor ID is read as the resolver stores a link's ID (trimmed, NFC)
                actor = unicodedata.normalize("NFC", given).strip()
                if not actor:
                    raise PackageError(SCRIPT, f"scene {scene['scene_id']}: an actor ID is blank")
                if actor not in actors:
                    actors.append(actor)
            refs += _ids(beat.get("source_refs", []), "source_refs")
        for ref in refs:
            number = _number(ref)
            if number is None:
                raise PackageError(SCRIPT, f"scene {scene['scene_id']}: {ref!r} is no paragraph ID")
            if number not in cited:
                cited.append(number)
        out.append((scene["scene_id"], actors, cited))
    if len({scene_id for scene_id, _, _ in out}) != len(out):
        raise PackageError(SCRIPT, "a scene ID is used twice")
    return out


def fingerprints_of(paragraphs: Any) -> dict[int, str]:
    """Each paragraph's fingerprint, by its number, from the episode's text as ``rc3_script.split_paragraphs`` cuts it."""
    if not isinstance(paragraphs, list):
        raise PackageError(PARAGRAPHS, "the paragraphs are a list")
    out: dict[int, str] = {}
    for paragraph in paragraphs:
        number = _number(paragraph.get("id")) if isinstance(paragraph, dict) else None
        if number is None or not isinstance(paragraph.get("text"), str):
            raise PackageError(PARAGRAPHS, "a paragraph is its ID and its text")
        if number in out:
            raise PackageError(PARAGRAPHS, f"paragraph {paragraph['id']} is given twice")
        out[number] = facts.paragraph_fingerprint(paragraph["text"])
    return out


# --- one record --------------------------------------------------------------------------------------------------------


def _why_not(key: str, read: Any) -> str | None:
    """Why a linked record does not count, or None (the module's docstring: the first reason that holds)."""
    if key in read.unreadable:
        return UNREADABLE
    history = read.histories.get(key)
    if history is None:
        return MISSING
    if read.links[key].get("seriesRecord") is not None:
        return SERIES
    if versions.history_errors(history):
        return HISTORY
    if records.link_errors(read.links[key], versions.current(history), from_series=False):
        return LINK
    if history["head"]["approvedVersion"] is None:
        return NOT_APPROVED
    if _identities(history, read.marks.get(key, {})) is None:
        return NO_MARK
    return None


def _structure(key: str, read: Any) -> tuple[str | None, str | None]:
    """``(role, kind)`` of a linked record from its **current** version (E-04b, CD-66), approved or not; None for what
    is not known: a record that cannot be read or is missing, a history that does not hold, a kind or role of no known
    value. A role is structure (the glossary's, correctable in Step 3: Q7), never a fact, and carries no text."""
    history = read.histories.get(key)
    if key in read.unreadable or history is None or versions.history_errors(history):
        return None, None
    content = versions.current(history)
    kind = content.get("kind") if content.get("kind") in records.KINDS else None
    role = content.get("role")
    value = role.get("value") if isinstance(role, dict) else None
    return (value if value in records.ROLES else None), kind


def role_of(package: dict[str, Any], key: Any) -> str | None:
    """A linked record's role as the package says it (``main``, ``supporting``, ``extra``), or None: not known, also for
    every record of a package without ``roles`` (schema v1, stored before the A-19 amendment)."""
    roles = package.get("roles") if isinstance(package, dict) else None
    value = roles.get(key) if isinstance(roles, dict) and isinstance(key, str) else None
    return value if value in records.ROLES else None


def undecided_rules_of(package: dict[str, Any], key: Any) -> list[str] | None:
    """The rule keys of an approved record's undecided visibility rules ([] when none), or None when the package does
    not say (it has no ``undecidedRules``)."""
    found = package.get("undecidedRules") if isinstance(package, dict) else None
    if not isinstance(found, dict) or not isinstance(key, str):
        return None
    rules = found.get(key, [])
    return [r for r in rules if isinstance(r, str)] if isinstance(rules, list) else None


def kind_of(package: dict[str, Any], key: Any) -> str | None:
    """A linked record's kind as the package says it, or None (not known; a package of schema v1 has no ``kinds``)."""
    kinds = package.get("kinds") if isinstance(package, dict) else None
    value = kinds.get(key) if isinstance(kinds, dict) and isinstance(key, str) else None
    return value if value in records.KINDS else None


def _identities(history: dict[str, Any], marks: dict[int, str | None]) -> list[str] | None:
    """The identity marks of every approval that made a part of the approved version (a part approved earlier is carried
    in it with the version that approved it), sorted, once each. None when one of those approvals carries none."""
    number = history["head"]["approvedVersion"]
    doc = next(d for d in history["versions"] if d["version"] == number)
    found = [marks.get(approval["version"]) for approval in doc["approvals"].values()]
    return None if None in found else sorted(set(found))


def _entry(key: str, history: dict[str, Any], marks: dict[int, str | None],
           undecided: list[str] | None = None) -> dict[str, Any]:
    """An approved record as the package carries it: only what counts (the module's docstring)."""
    number = history["head"]["approvedVersion"]
    approved = versions.approved(history, number)
    content = approved["content"]
    counted: dict[str, Any] = {}
    omitted: list[str] = []
    for where, fact in sorted(versions.facts_of(content).items()):
        text = facts.value(fact)
        if text is None:
            omitted.append(where)
            # E-04b (MC-2): a rule the tool raised that nobody decided (a suggestion, or story statements that still
            # disagree); a dismissed one (rejected: no longer a suggestion) is decided.
            if undecided is not None and where.startswith("visibility.") and (
                    fact.get("origin") == facts.SUGGESTED or facts.open_conflicts(fact)):
                undecided.append(where.partition(".")[2])
        else:
            counted[where] = text
    rules = {rule["ruleKey"]: {k: rule[k] for k in _RULE_FIELDS} for rule in content.get("visibility") or []
             if f"visibility.{rule['ruleKey']}" in counted}
    entry = {"recordKey": key, "kind": content["kind"], "version": number, "digest": approved["digest"],
             "parts": approved["parts"], "identities": _identities(history, marks),
             "display": copy.deepcopy(content["names"]["display"]), "facts": counted, "omitted": omitted,
             "states": {s["stateKey"]: {k: copy.deepcopy(s[k]) for k in _STATE_FIELDS} for s in content.get("states") or []},
             "visibility": rules}
    if "sheet" in content:
        entry["sheet"] = copy.deepcopy(content["sheet"])
    return entry


def _moments(entries: Any, prints: dict[int, str]) -> tuple[set[int], list[str]]:
    """The paragraphs of ``entries`` (moments) whose fingerprint the given text has, and the ones it has not."""
    found: set[int] = set()
    lost: list[str] = []
    for moment in entries:
        number = _number(moment["paragraph"])
        if prints.get(number) == moment["fingerprint"]:
            found.add(number)
        else:
            lost.append(moment["paragraph"])
    return found, lost


def _missing(reason: str, *, key: str | None = None, script_id: str | None = None, state: str | None = None,
             paragraph: str | None = None) -> dict[str, Any]:
    return {"recordKey": key, "id": script_id, "stateKey": state, "paragraph": paragraph, "reason": reason}


# --- the package -------------------------------------------------------------------------------------------------------


def build(read: Any, *, episode: str, script: Any, paragraphs: Any) -> dict[str, Any]:
    """The package of one episode, from ``read`` (the store's ``read_for_package``), the episode's script (its scenes,
    beats, actor IDs and cited paragraphs) and its paragraphs (``[{id, text}]``). Nothing given is changed; nothing
    handed out is shared with what was given. Refused (``SCRIPT``, ``PARAGRAPHS``) for a script or paragraphs it cannot
    read: then there is no package, never a partial one."""
    if not isinstance(episode, str) or not facts.EPISODE.fullmatch(episode):
        raise PackageError(SCRIPT, "an episode is its project's ID")
    scenes = scenes_of(script)
    prints = fingerprints_of(paragraphs)
    left_out: list[dict[str, Any]] = []
    entries: dict[str, dict[str, Any]] = {}
    lookup: dict[str, dict[str, Any]] = {}
    ids_state: dict[str, str | None] = {}  # an approved ID's state (None for a record without states)
    moments: dict[str, dict[str, dict[str, set[int]]]] = {}  # an approved record's applied moments, by field and key
    appears: dict[str, set[int]] = {}  # where an approved record appears without a line naming it
    roles: dict[str, str | None] = {}  # E-04b: every linked record's role and kind, approved or not (current version)
    kinds: dict[str, str | None] = {}
    undecided_rules: dict[str, list[str]] = {}  # E-04b MC-2: an approved record's rules nobody decided

    for key in sorted(read.links):
        link = read.links[key]
        roles[key], kinds[key] = _structure(key, read)
        reason = _why_not(key, read)
        if reason is not None:
            left_out.append(_missing(reason, key=key))
            for item in link.get("ids") or []:
                lookup[item["id"]] = {"recordKey": key, "stateKey": item.get("stateKey"), "approved": False}
            continue
        undecided_here: list[str] = []
        entry = entries[key] = _entry(key, read.histories[key], read.marks.get(key, {}), undecided_here)
        if undecided_here:
            undecided_rules[key] = sorted(undecided_here)
        states, rules = entry["states"], entry["visibility"]
        for item in link["ids"]:
            state_key = item["stateKey"]
            fits = state_key is None if entry["kind"] not in records.WITH_STATES else (
                state_key in states and states[state_key]["appliesTo"] == records.BY_IDS)
            lookup[item["id"]] = {"recordKey": key, "stateKey": state_key, "approved": fits}
            if fits:
                ids_state[item["id"]] = state_key
            else:
                left_out.append(_missing(STATE_NOT_APPROVED, key=key, script_id=item["id"], state=state_key))
        moments[key] = {}
        for field, known, why in (
                ("stateMoments", {k for k, s in states.items() if s["appliesTo"] == records.BY_MOMENTS}, STATE_NOT_APPROVED),
                ("visibilityMoments", {k for k, r in rules.items() if r["scope"] == records.BY_MOMENTS}, RULE_NOT_APPROVED)):
            applied = moments[key][field] = {}
            left_out += [_missing(why, key=key, state=name) for name in sorted(set(link[field]) - known)]
            for name in sorted(set(link[field]) & known):
                applied[name], lost = _moments(link[field][name], prints)
                left_out += [_missing(MOMENT_NOT_FOUND, key=key, state=name, paragraph=p) for p in lost]
        appears[key], lost = _moments(link["appearsIn"], prints)  # placeholders, groups, members made in Step 3
        left_out += [_missing(MOMENT_NOT_FOUND, key=key, paragraph=p) for p in lost]

    out_scenes: dict[str, dict[str, Any]] = {}
    for scene_id, actors, cited in scenes:
        members: dict[str | None, dict[str, Any]] = {}
        cast: list[dict[str, Any]] = []
        for script_id in actors:
            key = lookup[script_id]["recordKey"] if script_id in lookup else None
            if key is None:
                left_out.append(_missing(NO_RECORD, script_id=script_id))
                cast.append({"recordKey": None, "ids": [script_id], "approved": False, "by": "line", "states": [],
                             "visibility": []})
                continue
            if key not in members:
                members[key] = {"recordKey": key, "ids": [], "approved": key in entries, "by": "line", "states": [],
                                "visibility": []}
                cast.append(members[key])
            members[key]["ids"].append(script_id)
            if script_id in ids_state and ids_state[script_id] is not None and (
                    ids_state[script_id] not in members[key]["states"]):
                members[key]["states"].append(ids_state[script_id])
        for key in sorted(appears):
            if key not in members and appears[key] & set(cited):
                members[key] = {"recordKey": key, "ids": [], "approved": True, "by": "appearsIn", "states": [],
                                "visibility": []}
                cast.append(members[key])
        for key, member in members.items():
            if key not in entries:
                continue
            states_here = {name for name, found in moments[key]["stateMoments"].items() if found & set(cited)}
            rules_here = {name for name, found in moments[key]["visibilityMoments"].items() if found & set(cited)}
            member["states"] += sorted(states_here - set(member["states"]))
            member["visibility"] = sorted(
                rules_here | {name for name, rule in entries[key]["visibility"].items() if rule["scope"] in _ALWAYS})
        out_scenes[scene_id] = {"cited": [f"P{n:04d}" for n in cited], "cast": cast}

    pins = {"records": {key: {"version": e["version"], "digest": e["digest"]} for key, e in entries.items()},
            # A version without a card of its own is drawn on the card of the age it changes (``sheet_of``).
            "sheets": {key: {**{s: sheet for s in e["states"] if (sheet := picture_pins.sheet_of(e, s)) is not None},
                             **({"record": e["sheet"]} if e.get("sheet") is not None else {})}
                       for key, e in entries.items()},
            "rooms": None}
    pins["sheets"] = {key: sheets for key, sheets in pins["sheets"].items() if sheets}
    unique = {json.dumps(m, sort_keys=True): m for m in left_out}
    package = {"schema": SCHEMA, "episode": episode, "lookup": dict(sorted(lookup.items())), "entries": entries,
               "scenes": out_scenes, "pins": pins,
               "notApproved": [unique[k] for k in sorted(unique)], "roles": roles, "kinds": kinds, "undecidedRules": undecided_rules}
    package["digest"] = digest(package)
    return copy.deepcopy(package)


def digest(package: dict[str, Any]) -> str:
    """SHA-256 of a package without its own digest, in one fixed form (sorted keys, no spaces, UTF-8)."""
    body = {k: v for k, v in package.items() if k != "digest"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def _view(package: dict[str, Any], key: str) -> Any:
    """All a package says of one record: its entry, the IDs that stand for it, what was left out of it, and where it is
    in each scene's cast with the states and rules that apply there (so a changed moment is seen)."""
    return (package["entries"].get(key),
            sorted((i, v["stateKey"], v["approved"]) for i, v in package["lookup"].items() if v["recordKey"] == key),
            [m for m in package["notApproved"] if m["recordKey"] == key],
            [(scene_id, member) for scene_id, scene in package["scenes"].items() for member in scene["cast"]
             if member["recordKey"] == key])


def changed_records(earlier: dict[str, Any], newer: dict[str, Any]) -> list[str]:
    """The record keys a newer package of the same episode sees differently from an earlier one: a new approved version, a
    record that no longer counts or now counts, a changed link (its IDs, or moments that change a scene's cast, states or
    rules). [] when nothing changed; then the direction built on the earlier one is still current."""
    keys = {*earlier["entries"], *newer["entries"],
            *(v["recordKey"] for p in (earlier, newer) for v in p["lookup"].values()),
            *(m["recordKey"] for p in (earlier, newer) for m in p["notApproved"] if m["recordKey"] is not None),
            *(m["recordKey"] for p in (earlier, newer) for scene in p["scenes"].values() for m in scene["cast"]
              if m["recordKey"] is not None)}
    return sorted(k for k in keys if _view(earlier, k) != _view(newer, k))


def only_approved(earlier: dict[str, Any], newer: dict[str, Any], key: str) -> bool:
    """True when all that happened to a record is that somebody approved it, and the approved version states nothing: it was
    left out of the earlier package for waiting for its approval, this is its first version, with no fact, state or rule,
    under the same IDs in the same scenes. Nothing a direction could have read differently (2026-12-19: the page asked for
    Narin's phone to be approved before a drawing, and that approval then asked for a new, paid direction)."""
    entry = newer["entries"].get(key)
    if entry is None or earlier["entries"].get(key) is not None or entry.get("version") != 1:
        return False
    if any(entry.get(part) for part in ("facts", "states", "visibility", "omitted")):
        return False
    left = [m for m in earlier["notApproved"] if m["recordKey"] == key]
    if not left or any(m["reason"] != "NOT_APPROVED" for m in left) or any(m["recordKey"] == key for m in newer["notApproved"]):
        return False

    def linked(package: dict[str, Any]) -> Any:
        _, ids, _, cast = _view(package, key)
        return ([(i, state) for i, state, _ in ids],
                [(scene, {k: v for k, v in member.items() if k != "approved"}) for scene, member in cast])
    return linked(earlier) == linked(newer)


# --- through the store, behind the switch ----------------------------------------------------------------------------


def _require_open(settings: Any, root: Any) -> str:
    """The project of ``root``, once the shared rule allows it to be read (``rc3_step3_access``); refused before any read."""
    if not access.enabled(settings):
        raise PackageError(OFF, "the Step 3 records switch is off: nothing is read")
    project_id = root.split("/", 1)[1] if isinstance(root, str) and root.startswith("projects/") else None
    if not access.opted_in(project_id, settings):
        raise PackageError(NOT_OPTED_IN, "the project is not opted in: nothing is read")
    return project_id


def _settings(settings: Any) -> Any:
    if settings is not None:
        return settings
    from app.config import get_settings

    return get_settings()


async def build_for_episode(store: Any, root: str, *, script: Any, paragraphs: Any, settings: Any = None) -> dict[str, Any]:
    """The package of the episode at ``root`` (``projects/{id}``, set by the server), read through the store in one
    read-only transaction and built off the event loop. Refused before anything is read while the switch is off (``OFF``)
    or the project is not opted in (``NOT_OPTED_IN``); a refused read is the store's (``PlanError``)."""
    project_id = _require_open(_settings(settings), root)
    script, paragraphs = copy.deepcopy(script), copy.deepcopy(paragraphs)
    read = await store.read_for_package(root)
    return await asyncio.to_thread(build, read, episode=project_id, script=script, paragraphs=paragraphs)


async def records_changed_since(store: Any, root: str, package: dict[str, Any], *, script: Any, paragraphs: Any,
                                settings: Any = None) -> list[str]:
    """The records that changed since ``package`` was built (``changed_records`` of it and a package built now from the
    same script and paragraphs). Behind the switch and the opt-in, as ``build_for_episode``."""
    newer = await build_for_episode(store, root, script=script, paragraphs=paragraphs, settings=settings)
    return changed_records(package, newer)

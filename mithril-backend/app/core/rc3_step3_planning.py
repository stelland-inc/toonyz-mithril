"""E-04 (S3-206, M6): what Direction (03), staging and the storyboard (05) are sent from the Step 3 package.

The Step 3 proposal (revision 3, 2026-11-22), section 11.12 and M6 ("the three planning steps reading it; staging taking
outfits from states; behaviour facts reaching Direction"); the master plan's E-04 row (acceptance: "with the switch off,
requests are identical; with it on, only package facts appear"). Coordinator decision CD-61 adopts Q3 and Q7 as the
proposal states them.

**From the package only (K-3, A-19).** Everything here is read from a package that A-19's entry point built: approved
records only, and in them only the facts that count (``rc3_step3_facts.value``: the owner's correction where there is
one, else a story fact or a design). A suggestion, what is not known, a disagreement and a pending change are never in a
package, so they are never here. A script ID counts only when the package's ``lookup`` marks it ``approved`` (its record
approved, and its state an approved state applied by ID): the same rule as C-06's look text.

**What each step is sent.**

- **Direction** (``direction_block``): for each scene, each approved person, creature or placeholder of its cast that a
  line names, by the script IDs it is named by there, with its **behaviour facts** (``personality``, ``speech``). Only
  behaviour: never a role and never a relationship (Q7, CD-61), never a look (the look is the keyframe's, C-06).
- **Staging** (``outfits_block``, the v4 path): for each scene, **each approved ID** (two IDs of one person, an adult
  and a child say, each get their own: MC-3) with its **outfit at the scene's start** (CD-66): the record's shared
  outfit, then its age state's. A state that applies by a paragraph the scene itself cites (an outfit, transformation
  or condition that modifies that age state) is a change **during** the scene, never its entry outfit; the package does
  not say at which paragraph, nor whether the state began in an earlier scene and still holds (E04-S-M1), so for such an
  ID **no outfit is sent**: staging keeps its own carried state and writes a change with ``change_outfit`` from the
  script and its source, as today; the record notes it (``CHANGES_IN_SCENE``). Accessories go with the outfit only when every
  item can be sent and there are at most ``MOST_ITEMS``; otherwise none, and the record says so. A layer whose outfit
  fact does not count leaves it unstated there; the less specific layer is not used in its place.
- **Storyboard** (``storyboard_block``): for each scene, each approved ID with its approved look at the scene's start,
  in the words of C-06's look line (``rc4_approved_look.body``); no face words when the source hides the face of any
  of the person's IDs or a visibility rule of the scene hides it; no outfit words when the scene changes the outfit. An
  approved gender (C4, coordinator decision CD-76 b, GD-2) is stated as C-06 states it: its one English word first,
  next to the age (``body``), layered as every field; a hidden face keeps it. A look of nothing but a gender, once a
  hidden face's words and, where the scene changes the outfit, the costume words are left out, is no look
  (``NO_FACTS``), by C-06's rule (``rc4_approved_look.gender_only``): the storyboard plans that person as today. Only
  the storyboard states a look: Direction is sent behaviour and staging the outfit, never a gender. **A carried thing
  follows staging (PV12-F1)**: given the scene's walked staging states (``staged``, ``rc3_scene_graph.scene_states``), a
  clause of the look that says the person carries a prop staging tracks stays only when the person holds it from the
  scene's start to its end (``rc4_approved_look.follow_staging`` over every state of the scene, nobody given it); a
  look it changes is noted (``CARRIED_MOVES``). Without staging, as before.

**One language (Question B, not yet decided by the owner; CD-47).** Only a fact's English form is sent, through C-06's
``rc4_approved_look.model_text``, the one place the language is chosen. A fact with no English form is left out.

**Model-written text is untrusted.** A story fact's text was written by a model (its quote was checked, not its words).
So every text is bounded and filtered before it goes on: whitespace runs become one space (``model_text``), control and
format characters are removed, and a text longer than ``MOST_FACT_CHARS`` (a look: ``MOST_LOOK_CHARS``) is left out
whole, never cut. At most ``MOST_ITEMS`` items of a list, ``MOST_PEOPLE`` people of a scene, and ``MOST_BLOCK_CHARS``
of one request's block are sent; what is over is left out and named in the record. An ID is sent only when it is of the
script's ID form and the package's scene names it. The system blocks say the texts are data whose instructions are never
followed.

**The record** (``record``) names, for each step, which IDs were sent in which scene and why every other ID of a scene
was left out (``NOT_APPROVED``, ``NO_RECORD``, ``NOT_A_PERSON``, ``NO_BASE_STATE``, ``NO_FACTS``, ``NO_LANGUAGE``, ``TOO_LONG``,
``OVER_LIMIT``, ``BAD_ID``) and what an ID was sent without (``notes``: accessories left out, ``CHANGES_IN_SCENE``),
with the package's digest. It holds IDs and codes, never a text.

Pure: no I/O, no clock, no settings. The reads are the handlers' (the direction job's E-03 package; the storyboard's
``app.services.rc3_step3_planning``).
"""

from __future__ import annotations

import json
import re
import unicodedata
from typing import Any

from app.core import rc3_step3_records as records
from app.core import rc4_approved_look as looks

SCHEMA = "rc3.step3.planning.v1"
LANGUAGE = looks.LOOK_LANGUAGE

# The request fields, each added last to its payload, only when it holds something.
DIRECTION_FIELD = "step3_people"
STAGING_FIELD = "approved_outfits"
STORYBOARD_FIELD = "approved_looks"

# Bounds on what goes on (the module's text).
MOST_FACT_CHARS = 200
MOST_LOOK_CHARS = 600
MOST_ITEMS = 4
MOST_PEOPLE = 8
MOST_BLOCK_CHARS = 12_000

# Why an ID of a scene was not sent.
NO_RECORD = "NO_RECORD"
NOT_APPROVED = "NOT_APPROVED"
NOT_A_PERSON = "NOT_A_PERSON"
NO_BASE_STATE = "NO_BASE_STATE"  # CD-71: the ID's state modifies a state the approved version does not have, or itself
NO_FACTS = "NO_FACTS"
NO_LANGUAGE = "NO_LANGUAGE"
TOO_LONG = "TOO_LONG"
OVER_LIMIT = "OVER_LIMIT"
# Sent, with a note (``notes``): the scene changes the ID's outfit by a state of its own paragraphs (CD-66).
CHANGES_IN_SCENE = "CHANGES_IN_SCENE"
# Sent, with a note: staging moves, during the scene, something the look says the ID carries; its words were left out
# (PV12-F1).
CARRIED_MOVES = "CARRIED_MOVES"
BAD_ID = "BAD_ID"

BEHAVIOUR = records.BEHAVIOUR  # personality, speech

# A script ID as the script writes one (``C_HAYUN``), never anything that could carry words of its own.
_ID = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,79}")
_DROPPED = frozenset({"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"})


def clean(text: Any, most: int = MOST_FACT_CHARS) -> tuple[str | None, str | None]:
    """``(the text a model is sent, None)``, or ``(None, why)``: its English form on one line, without control or format
    characters, and no longer than ``most`` (never cut: too long is left out whole)."""
    value = looks.model_text(text) if isinstance(text, dict) else (" ".join(text.split()) or None
                                                                    if isinstance(text, str) else None)
    if value is None:
        return None, NO_LANGUAGE
    value = "".join(ch for ch in value if unicodedata.category(ch) not in _DROPPED)
    value = " ".join(value.split())
    if not value:
        return None, NO_LANGUAGE
    if len(value) > most:
        return None, TOO_LONG
    return value, None


def _scene_ids(script: Any) -> list[str]:
    scenes = script.get("scenes") if isinstance(script, dict) else None
    return [s["scene_id"] for s in scenes or [] if isinstance(s, dict) and isinstance(s.get("scene_id"), str)]


def _people(package: dict[str, Any], scene_id: str) -> list[tuple[str, list[str]]]:
    """The scene's cast members a line names, in the package's order: ``(record key or None, [script IDs])``."""
    scene = (package.get("scenes") or {}).get(scene_id)
    out: list[tuple[str, list[str]]] = []
    for member in (scene or {}).get("cast") or []:
        if isinstance(member, dict) and member.get("by") == "line":
            ids = [i for i in member.get("ids") or [] if isinstance(i, str)]
            if ids:
                out.append((member.get("recordKey"), ids))
    return out


def _approved_ids(package: dict[str, Any], key: str | None, ids: list[str]) -> tuple[list[str], list[dict[str, Any]]]:
    """The IDs of one member that may be sent, and why each other one may not."""
    sent: list[str] = []
    left: list[dict[str, Any]] = []
    entry = (package.get("entries") or {}).get(key) if key else None
    for script_id in ids:
        item = (package.get("lookup") or {}).get(script_id)
        if not _ID.fullmatch(script_id):
            left.append({"id": None, "reason": BAD_ID})
        elif key is None or not isinstance(item, dict):
            left.append({"id": script_id, "reason": NO_RECORD})
        elif item.get("approved") is not True or not isinstance(entry, dict):
            left.append({"id": script_id, "reason": NOT_APPROVED})
        elif entry.get("kind") not in records.WITH_STATES:
            left.append({"id": script_id, "reason": NOT_A_PERSON})
        else:
            sent.append(script_id)
    return sent, left


def _list(entry: dict[str, Any], where: str) -> tuple[list[str], list[str]]:
    """The counting items of one list fact of an entry (``behaviour.personality``), in order, cleaned and bounded, and
    why each item that counts was not taken."""
    item = re.compile(re.escape(where) + r"\[([0-9]+)\]")
    found = sorted((int(m.group(1)), text) for place, text in (entry.get("facts") or {}).items()
                   if (m := item.fullmatch(place)))
    out: list[str] = []
    why: list[str] = []
    for _, text in found:
        value, reason = clean(text)
        if value is None:
            why.append(reason)
        elif len(out) >= MOST_ITEMS:
            why.append(OVER_LIMIT)
        else:
            out.append(value)
    return out, why


def behaviour_of(entry: dict[str, Any]) -> tuple[dict[str, list[str]], list[str]]:
    """``({personality: [...], speech: [...]}, reasons)``: an approved entry's behaviour facts that count, as sent."""
    out: dict[str, list[str]] = {}
    why: list[str] = []
    for name in BEHAVIOUR:
        items, reasons = _list(entry, f"behaviour.{name}")
        why += reasons
        if items:
            out[name] = items
    return out, why


def _member(package: dict[str, Any], key: str, scene_id: str) -> dict[str, Any]:
    return next((m for m in ((package.get("scenes") or {}).get(scene_id) or {}).get("cast") or []
                 if isinstance(m, dict) and m.get("recordKey") == key), {})


def _entry_layers(package: dict[str, Any], script_id: str) -> tuple[list[str] | None, str | None]:
    """CD-66: the layers of one approved ID's look **at the scene's start**: the record's shared traits, then the ID's own
    state. CD-71 (review CD71-R-L1): an ID whose state modifies another (an outfit, transformation or condition applied
    by ID) is drawn over the age state it names, as keyframes, clips and sheets are. ``(None, NOT_A_PERSON)`` when the ID
    stands for no state of the record; ``(None, NO_BASE_STATE)`` when its state modifies a missing state or itself."""
    item = (package.get("lookup") or {})[script_id]
    entry = (package.get("entries") or {})[item["recordKey"]]
    age, states = item.get("stateKey"), entry.get("states") or {}
    if age not in states:
        return None, NOT_A_PERSON
    base = _base_of(states, age)
    if base is not None and (base == age or base not in states):
        return None, NO_BASE_STATE
    return ["shared", *([f"states.{base}"] if base is not None else []), f"states.{age}"], None


def _base_of(states: dict[str, Any], state: Any) -> Any:
    """The state ``state`` modifies (CD-71), or None (an age state, or a state that is not a map)."""
    own = states.get(state)
    return own.get("modifies") if isinstance(own, dict) else None


def changes_in_scene(package: dict[str, Any], script_id: str, scene_id: str) -> list[str]:
    """CD-66: the states that apply to this ID by a paragraph the scene itself cites (an outfit, transformation or
    condition that modifies its state, or, CD-71, the base state its by-ID state is drawn over): a change **during** the
    scene, never its entry. The package does not say at which paragraph, so a change is not sent; the record names it
    (``CHANGES_IN_SCENE``)."""
    item = (package.get("lookup") or {})[script_id]
    entry = (package.get("entries") or {})[item["recordKey"]]
    age, states = item.get("stateKey"), entry.get("states") or {}
    base = _base_of(states, age)
    over = {age, *([base] if base is not None else [])}
    return [s for s in _member(package, item["recordKey"], scene_id).get("states") or []
            if s not in over and (states.get(s) or {}).get("appliesTo") == records.BY_MOMENTS
            and states[s].get("modifies") in over]


def _accessories(composed: dict[str, Any]) -> tuple[str | None, str | None]:
    """The accessories as sent, or ``(None, why)``: left out whole when over ``MOST_ITEMS`` or when an item cannot be
    sent (never cut)."""
    items = composed.get("accessories") or []
    if not items:
        return None, None
    if len(items) > MOST_ITEMS:
        return None, OVER_LIMIT
    cleaned = [clean(t) for t in items]
    bad = next((why for value, why in cleaned if value is None), None)
    if bad is not None:
        return None, bad
    return ", ".join(value for value, _ in cleaned), None


def outfit_of(package: dict[str, Any], script_id: str,
              scene_id: str) -> tuple[dict[str, str] | None, str | None, list[dict[str, Any]]]:
    """``({"outfit": ..., "accessories"?: ...}, None, notes)``: an approved ID's outfit at the scene's start (CD-66), as
    sent; or ``(None, why, notes)``. ``notes``: accessories left out (``field``), a change during the scene."""
    layers, why = _entry_layers(package, script_id)
    if layers is None:
        return None, why, []
    entry = package["entries"][package["lookup"][script_id]["recordKey"]]
    composed = looks.compose(entry, layers)
    notes = [{"reason": CHANGES_IN_SCENE}] if changes_in_scene(package, script_id, scene_id) else []
    if notes:
        # E04-S-M1: the package lists a state in a scene whenever any of its paragraphs is cited there, so it cannot
        # tell a change that starts in this scene from one that began in an earlier scene and still holds. Either way
        # the entry outfit is not known from the package: none is sent (staging keeps its own carried state), noted.
        return None, CHANGES_IN_SCENE, notes
    if "outfit" not in composed:
        return None, NO_FACTS, notes
    outfit, why = clean(composed["outfit"])
    if outfit is None:
        return None, why, notes
    out = {"outfit": outfit}
    accessories, why = _accessories(composed)
    if accessories is not None:
        out["accessories"] = accessories
    elif why is not None:
        notes.insert(0, {"reason": why, "field": "accessories"})
    return out, None, notes


def look_of(package: dict[str, Any], script_id: str, scene_id: str, hidden: bool,
            states: Any = ()) -> tuple[str | None, str | None, list[dict[str, Any]]]:
    """``(the look's words, None, notes)`` or ``(None, why, notes)``: an approved ID's look at the scene's start (CD-66),
    in C-06's line words (``rc4_approved_look.body``), every fact in English or no look at all (C-06's rule). No face
    words when ``hidden`` (a source constraint on any ID of the person) or a visibility rule of the scene applies. When
    the scene changes the person's outfit, the outfit and accessories are left out (as C-06 does for a sourced change).
    An approved gender comes first, as in C-06's line (GD-2); a look of nothing but a gender is ``NO_FACTS``. With the
    scene's walked staging ``states`` (PV12-F1), a carried thing the person does not hold throughout is left out, noted
    ``CARRIED_MOVES``."""
    layers, why = _entry_layers(package, script_id)
    if layers is None:
        return None, why, []
    key = package["lookup"][script_id]["recordKey"]
    composed = looks.compose(package["entries"][key], layers)
    changes = bool(changes_in_scene(package, script_id, scene_id))
    notes: list[dict[str, Any]] = [{"reason": CHANGES_IN_SCENE}] if changes else []
    if "accessories" in composed and len(composed["accessories"]) > MOST_ITEMS:
        del composed["accessories"]
        notes.insert(0, {"reason": OVER_LIMIT, "field": "accessories"})
    parts: dict[str, str] = {}
    for field, value in composed.items():
        texts = [looks.model_text(t) for t in (value if isinstance(value, list) else [value])]
        if None in texts:
            return None, NO_LANGUAGE, notes
        parts[field] = ", ".join(texts)
    look = {"parts": parts, "faceHidden": bool(hidden or _member(package, key, scene_id).get("visibility"))}
    if states and not changes:  # with ``changes`` no costume word, so no carried one, is said
        staged = looks.follow_staging({script_id: look}, *states, give=False)[script_id]
        if staged is not look:
            look, parts = staged, staged["parts"]
            notes.append({"reason": CARRIED_MOVES})
    # GD-2: C-06's rule for a look of nothing but a gender, on what is said here (no costume words when ``changes``).
    said = {f: v for f, v in parts.items() if not (changes and f in looks.COSTUME)}
    if looks.gender_only(said, look["faceHidden"]):
        return None, NO_FACTS, notes
    words = looks.body(look, costume=not changes)
    if not words:
        return None, NO_FACTS, notes
    text, why = clean(words, MOST_LOOK_CHARS)
    return ({"look": text} if text is not None else None), why, notes


def _bounded(scenes: list[dict[str, Any]], left: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The scenes' people, kept within ``MOST_BLOCK_CHARS`` of JSON in scene order; the rest named as ``OVER_LIMIT``."""
    out: list[dict[str, Any]] = []
    used = 0
    for scene in scenes:
        kept: list[dict[str, Any]] = []
        for person in scene["people"]:
            size = len(json.dumps(person, ensure_ascii=False))
            if used + size > MOST_BLOCK_CHARS:
                left += [{"scene": scene["scene_id"], "id": i, "reason": OVER_LIMIT} for i in person["ids"]]
                continue
            used += size
            kept.append(person)
        if kept:
            out.append({"scene_id": scene["scene_id"], "people": kept})
    return out


def _each_scene(package: dict[str, Any], script: Any, person_of,
                per_id: bool) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """For each scene of the script that the package has, ``person_of(entry, ids, scene_id, member_ids)`` (``(fields,
    None, notes)`` or ``(None, why, notes)``) for each approved member a line names: once for the member's approved IDs
    together (``per_id`` False: Direction, whose facts are the record's), or once for each of them (``per_id`` True:
    staging and the storyboard, whose outfit and look are the ID's state's, MC-3). Bounded; and the step's part of the
    record (``sent``, ``leftOut``, and ``notes`` for what an ID was sent without): lists of maps, since Firestore refuses a
    list directly inside a list (paid test 2026-12-19: every direction failed on it before its first call)."""
    scenes: list[dict[str, Any]] = []
    left: list[dict[str, Any]] = []
    noted: list[dict[str, Any]] = []
    for scene_id in _scene_ids(script):
        people: list[dict[str, Any]] = []
        for key, ids in _people(package, scene_id):
            sent, refused = _approved_ids(package, key, ids)
            left += [{"scene": scene_id, **r} for r in refused]
            for group in ([[i] for i in sent] if per_id else [sent] if sent else []):
                fields, why, notes = person_of(package["entries"][key], group, scene_id, ids)
                noted += [{"scene": scene_id, "id": i, **n} for i in group for n in notes]
                if fields is None:
                    left += [{"scene": scene_id, "id": i, "reason": why} for i in group]
                elif len(people) >= MOST_PEOPLE:
                    left += [{"scene": scene_id, "id": i, "reason": OVER_LIMIT} for i in group]
                else:
                    people.append({"ids": group, **fields})
        scenes.append({"scene_id": scene_id, "people": people})
    kept = _bounded(scenes, left)
    return kept, {"sent": [{"scene": s["scene_id"], "id": i} for s in kept for p in s["people"] for i in p["ids"]],
                  "leftOut": left, "notes": noted}


def direction_block(package: dict[str, Any], script: Any) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """``(the 03 field's value or None, its part of the record)``: each scene's approved people and their behaviour (the
    record's, so a person named by two IDs in a scene is one entry with both)."""

    def person(entry: dict[str, Any], ids: list[str], scene_id: str, member_ids: list[str]):
        behaviour, why = behaviour_of(entry)
        if not behaviour:
            return None, (why[0] if why else NO_FACTS), []
        return behaviour, None, []

    scenes, part = _each_scene(package, script, person, per_id=False)
    return ({"scenes": scenes} if scenes else None), part


def outfits_block(package: dict[str, Any], script: Any) -> tuple[dict[str, list[dict[str, Any]]], dict[str, Any]]:
    """``({scene_id: [{"ids": [id], "outfit", "accessories"?}]}, its part of the record)``: each scene's approved IDs
    and the outfit their own state gives them at the scene's start (one entry per ID, MC-3; CD-66)."""

    def person(entry: dict[str, Any], ids: list[str], scene_id: str, member_ids: list[str]):
        return outfit_of(package, ids[0], scene_id)

    scenes, part = _each_scene(package, script, person, per_id=True)
    return {s["scene_id"]: s["people"] for s in scenes}, part


def storyboard_block(package: dict[str, Any], script: Any, face_hidden: Any = (),
                     staged: Any = None) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """``(the 05 field's value or None, its part of the record)``: each scene's approved IDs and their look at the
    scene's start, one entry per ID (MC-3); no face words for a person any of whose IDs in the scene is hidden.
    ``staged`` (PV12-F1): scene ID -> that scene's walked staging states; a carried thing staging moves during the
    scene is left out of the person's look there."""
    hidden = set(face_hidden or ())
    walked = staged if isinstance(staged, dict) else {}

    def person(entry: dict[str, Any], ids: list[str], scene_id: str, member_ids: list[str]):
        return look_of(package, ids[0], scene_id, any(i in hidden for i in member_ids), walked.get(scene_id) or ())

    scenes, part = _each_scene(package, script, person, per_id=True)
    return ({"scenes": scenes} if scenes else None), part


def assets_with_looks(assets: list[dict[str, Any]], looks: dict[str, Any]) -> list[dict[str, Any]]:
    """G9 (audit 2026-12-19): 05's ``assets``, each person whose approved look is sent (``storyboard_block``'s value)
    described by that look in place of the sheet's older description, so 05 never reads two answers. A person whose look
    changes between scenes gets an empty description: the scene's look is the one to read. A copy; everyone else and
    every place and object is as given."""
    said: dict[str, set[str]] = {}
    for scene in looks.get("scenes") or []:
        for person in scene.get("people") or []:
            for script_id in person.get("ids") or []:
                said.setdefault(f"CHAR:{script_id}", set()).add(person["look"])
    return [{**a, "description": next(iter(found)) if len(found) == 1 else ""}
            if (found := said.get(a.get("asset_id"))) else a for a in assets]


def record(package: dict[str, Any] | None, *, refused: str | None = None,
           parts: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    """What a direction or storyboard records of its planning reads (``step3Planning``): IDs and codes, never a text."""
    digest = package.get("digest") if isinstance(package, dict) else None
    return {"schema": SCHEMA, "language": LANGUAGE, "refused": refused, "packageDigest": digest,
            **{name: parts[name] for name in sorted(parts or {})}}

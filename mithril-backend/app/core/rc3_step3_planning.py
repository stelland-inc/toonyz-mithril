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
- **Staging** (``outfits_block``, the v4 path): for each scene, each such person's **outfit from their state in that
  scene**: the record's shared outfit, then its age state's, then at most one outfit, transformation or condition state
  that applies in the scene by its paragraphs and modifies that age state (two such states are the owner's question,
  proposal 5.4: no outfit is sent). Accessories with it, taken whole from the most specific layer that has them. A
  layer whose outfit fact does not count leaves it unstated there; the less specific layer is not used in its place.
- **Storyboard** (``storyboard_block``): for each scene, each such person's approved look in the words of C-06's look
  line (``rc4_approved_look.body``), with no face words for a face the source hides or a visibility rule of the scene
  hides.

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
was left out (``NOT_APPROVED``, ``NO_RECORD``, ``NOT_A_PERSON``, ``NO_FACTS``, ``NO_LANGUAGE``, ``TOO_LONG``,
``STATES_AMBIGUOUS``, ``OVER_LIMIT``, ``BAD_ID``), with the package's digest. It holds IDs and codes, never a text.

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
NO_FACTS = "NO_FACTS"
NO_LANGUAGE = "NO_LANGUAGE"
TOO_LONG = "TOO_LONG"
STATES_AMBIGUOUS = "STATES_AMBIGUOUS"
OVER_LIMIT = "OVER_LIMIT"
BAD_ID = "BAD_ID"

BEHAVIOUR = records.BEHAVIOUR  # personality, speech
OUTFIT = ("outfit", "accessories")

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


def _layers(package: dict[str, Any], script_id: str, scene_id: str) -> tuple[list[str] | None, str | None]:
    """The layers of one approved ID's look in one scene (C-06's rule): shared, its age state, then at most one state
    that applies there by paragraphs and modifies that age state. ``(None, STATES_AMBIGUOUS)`` for two."""
    item = (package.get("lookup") or {})[script_id]
    entry = (package.get("entries") or {})[item["recordKey"]]
    age = item.get("stateKey")
    states = entry.get("states") or {}
    if age not in states:
        return None, NOT_A_PERSON
    member = next((m for m in ((package.get("scenes") or {}).get(scene_id) or {}).get("cast") or []
                   if isinstance(m, dict) and m.get("recordKey") == item["recordKey"]), None)
    extra = [s for s in (member or {}).get("states") or [] if s != age and (states.get(s) or {}).get("appliesTo") ==
             records.BY_MOMENTS and states[s].get("modifies") == age]
    if len(extra) > 1:
        return None, STATES_AMBIGUOUS
    return ["shared", f"states.{age}", *(f"states.{s}" for s in extra)], None


def outfit_of(package: dict[str, Any], script_id: str, scene_id: str) -> tuple[dict[str, str] | None, str | None]:
    """``({"outfit": ..., "accessories": ...}, None)``: an approved ID's outfit from its state in the scene, as sent; or
    ``(None, why)``."""
    layers, why = _layers(package, script_id, scene_id)
    if layers is None:
        return None, why
    entry = package["entries"][package["lookup"][script_id]["recordKey"]]
    composed = looks.compose(entry, layers)
    if "outfit" not in composed:
        return None, NO_FACTS
    outfit, why = clean(composed["outfit"])
    if outfit is None:
        return None, why
    out = {"outfit": outfit}
    # Accessories go with it only when every item can be sent (at most ``MOST_ITEMS``); otherwise the outfit alone.
    items = [clean(t) for t in (composed.get("accessories") or [])[:MOST_ITEMS]]
    if items and all(value is not None for value, _ in items):
        out["accessories"] = ", ".join(value for value, _ in items)
    return out, None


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


def _each_scene(package: dict[str, Any], script: Any, person_of) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """For each scene of the script that the package has, ``person_of(entry, ids, scene_id)`` for each approved member a
    line names (``(fields, None)`` or ``(None, why)``), bounded; and the step's part of the record."""
    scenes: list[dict[str, Any]] = []
    left: list[dict[str, Any]] = []
    for scene_id in _scene_ids(script):
        people: list[dict[str, Any]] = []
        for key, ids in _people(package, scene_id):
            sent, refused = _approved_ids(package, key, ids)
            left += [{"scene": scene_id, **r} for r in refused]
            if not sent:
                continue
            fields, why = person_of(package["entries"][key], sent, scene_id)
            if fields is None:
                left += [{"scene": scene_id, "id": i, "reason": why} for i in sent]
            elif len(people) >= MOST_PEOPLE:
                left += [{"scene": scene_id, "id": i, "reason": OVER_LIMIT} for i in sent]
            else:
                people.append({"ids": sent, **fields})
        scenes.append({"scene_id": scene_id, "people": people})
    kept = _bounded(scenes, left)
    return kept, {"sent": [[s["scene_id"], i] for s in kept for p in s["people"] for i in p["ids"]],
                  "leftOut": left}


def direction_block(package: dict[str, Any], script: Any) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """``(the 03 field's value or None, its part of the record)``: each scene's approved people and their behaviour."""

    def person(entry: dict[str, Any], ids: list[str], scene_id: str):
        behaviour, why = behaviour_of(entry)
        if not behaviour:
            return None, (why[0] if why else NO_FACTS)
        return behaviour, None

    scenes, part = _each_scene(package, script, person)
    return ({"scenes": scenes} if scenes else None), part


def outfits_block(package: dict[str, Any], script: Any) -> tuple[dict[str, list[dict[str, Any]]], dict[str, Any]]:
    """``({scene_id: [{"ids", "outfit", "accessories"?}]}, its part of the record)``: each scene's approved people and
    the outfit their state gives them there (the first of a member's IDs whose outfit can be told)."""

    def person(entry: dict[str, Any], ids: list[str], scene_id: str):
        why = NO_FACTS
        for script_id in ids:
            outfit, why = outfit_of(package, script_id, scene_id)
            if outfit is not None:
                return outfit, None
        return None, why

    scenes, part = _each_scene(package, script, person)
    return {s["scene_id"]: s["people"] for s in scenes}, part


def storyboard_block(package: dict[str, Any], script: Any,
                     face_hidden: Any = ()) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """``(the 05 field's value or None, its part of the record)``: each scene's approved people and their approved look
    in C-06's words, with no face words for a hidden face."""
    hidden = set(face_hidden or ())

    def person(entry: dict[str, Any], ids: list[str], scene_id: str):
        why = NO_FACTS
        for script_id in ids:
            look, source = looks.look_of(package, script_id, scene_id, script_id in hidden)
            if look is None:
                why = {looks.NO_LANGUAGE: NO_LANGUAGE, looks.STATES_AMBIGUOUS: STATES_AMBIGUOUS,
                       looks.EMPTY: NO_FACTS, looks.NOT_A_PERSON: NOT_A_PERSON}.get(source.get("reason"), NOT_APPROVED)
                continue
            text, why = clean(looks.body(look), MOST_LOOK_CHARS)
            if text is not None:
                return {"look": text}, None
        return None, why

    scenes, part = _each_scene(package, script, person)
    return ({"scenes": scenes} if scenes else None), part


def record(package: dict[str, Any] | None, *, refused: str | None = None,
           parts: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    """What a direction or storyboard records of its planning reads (``step3Planning``): IDs and codes, never a text."""
    digest = package.get("digest") if isinstance(package, dict) else None
    return {"schema": SCHEMA, "language": LANGUAGE, "refused": refused, "packageDigest": digest,
            **{name: parts[name] for name in sorted(parts or {})}}

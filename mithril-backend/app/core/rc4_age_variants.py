"""CC-12 (character consistency audit 2026-12-11, G-12; owner decision D-CC-2, 2026-12-14; ``rc4_age_variants_enabled``):
one person at two ages is one identity in pictures, read from the approved Step 3 record, never from ``inheritsFrom``.

**Why.** Three models of an age variant lived side by side with no sync: the record's age states, the identity record's
``inheritsFrom`` link (``rc3Identity``) and the voice keys. A variant's sheet was anchored on the ``inheritsFrom`` base, a
link the owner sets by hand outside the record; a keyframe of a variant never got the base person's face at all.

**The base state** (``base_state``): of a person's approved age states with a known life stage (``AGE_ORDER``), the
oldest one is the base, the age the others are variants of (the legacy links pointed the same way: a younger ID to the
main one). An outfit, a transformation or a condition has the base of the age it modifies. There is none when the record
has one age only, when two approved ages share the oldest stage (the owner must say which is the person), when the
state's own age has no known stage, or when the state is the base itself.

**The shared anchors** (``SHARED_ANCHORS``, D-CC-2 as proposed and accepted): eye colour, skin tone, face-shape words, the
marks that predate the younger age, and the hair colour unless the record says otherwise. Read from the record:

- the marks are the person's shared marks (``shared.marks``): a mark on one age state is that age's own, so it is not
  known to predate the younger age and is never shared;
- the hair colour is not shared when the variant's own age states a hair colour (``states.<age>.hairColour``) that is not
  the base's (an explicit change in the record);
- eyes, skin and face are always shared.

**What a variant carries** (``variant_of``): ``{recordKey, stateKey, baseState, baseIds, sharedAnchors}``: the approved
script IDs that stand for the base state, and the shared anchors. It is what the cast context (CC-4) carries on the
``draw`` and ``qa`` profiles, what a variant's sheet is anchored on (the base state's approved face crop, CC-2), and what a
keyframe of a variant adds (``ANCHOR_LABEL``), when the budget allows. CC-9's questions are not built here.

**Variant findings by record** (``findings``): the colours the crop call read from each variant's sheet against those of a
sheet of its base state, as ``rc3_identity.variant_findings`` compares them along ``inheritsFrom``; hair only while the
hair colour is shared. Warn-only, like those.

**An ``inheritsFrom`` link** becomes, at most, a suggested owner answer on the resolver (the import's base hint carries
it): never an approval and never a base.

Pure: no I/O, no clock, no settings. The reads are ``app.services.rc4_age_variants``.
"""

from __future__ import annotations

from typing import Any

from app.core import rc3_step3_facts as facts
from app.core import rc3_step3_records as records
from app.core import rc4_picture_pins as pins_core
from app.core.voice_bible import AGE_ORDER

SCHEMA = "rc4.age_variants.v1"

SHARED_ANCHORS = ("eyes", "skin", "face", "marks", "hairColour")
HAIR, MARKS = "hairColour", "marks"
# The label of a keyframe's other-age face (the audit's words); never an ID, never a name the record does not hold.
ANCHOR_LABEL = "same person at another age: keep face shape and eye colour"
ASSET_PREFIX = "AGE:"  # a keyframe reference of another age's face: no CHAR: asset, so no reader takes it for the person

# Crop colours (``rc3_identity.variant_findings``' codes and the crop fields they compare).
VARIANT_HAIR, VARIANT_EYES = "VARIANT_HAIR_COLOUR", "VARIANT_EYE_COLOUR"
_COLOURS = ((VARIANT_HAIR, "hairColour", HAIR), (VARIANT_EYES, "eyeColour", "eyes"))


def _states(entry: Any) -> dict[str, dict[str, Any]]:
    states = entry.get("states") if isinstance(entry, dict) else None
    return {k: s for k, s in (states or {}).items() if isinstance(k, str) and isinstance(s, dict)}


def _approved(entry: dict[str, Any], state_key: str) -> bool:
    return f"state_{state_key}" in (entry.get("parts") or ())


def age_of(entry: Any, state_key: Any) -> str | None:
    """The age state ``state_key`` is (an age) or modifies (any other kind), or None."""
    states = _states(entry)
    state = states.get(state_key) if isinstance(state_key, str) else None
    if state is None:
        return None
    if state.get("kind") == records.AGE:
        return state_key
    under = states.get(state.get("modifies"))
    return state.get("modifies") if isinstance(under, dict) and under.get("kind") == records.AGE else None


def base_state(entry: Any, state_key: Any) -> str | None:
    """The base age state of ``state_key`` in an approved record entry (the module's docstring), or None."""
    if not isinstance(entry, dict) or entry.get("kind") not in records.WITH_STATES:
        return None
    states = _states(entry)
    age = age_of(entry, state_key)
    if age is None or not _approved(entry, age) or states[age].get("ageCategory") not in AGE_ORDER:
        return None
    ranked = sorted(((AGE_ORDER.index(s["ageCategory"]), key) for key, s in states.items()
                     if s.get("kind") == records.AGE and s.get("ageCategory") in AGE_ORDER and _approved(entry, key)),
                    reverse=True)
    if len(ranked) < 2 or ranked[0][0] == ranked[1][0]:
        return None
    base = ranked[0][1]
    return None if base == age else base


def _said(entry: dict[str, Any], layer: str, field: str) -> Any:
    return (entry.get("facts") or {}).get(f"{layer}.{field}")


def shared_anchors(entry: dict[str, Any], state_key: str, base: str) -> list[str]:
    """The shared anchors of a variant (``state_key``) and its base, in ``SHARED_ANCHORS``' order."""
    age = age_of(entry, state_key)
    out = []
    for field in SHARED_ANCHORS:
        if field == MARKS and not any(where.startswith(f"shared.{MARKS}[") for where in entry.get("facts") or {}):
            continue
        if field == HAIR:
            # Review L-2: the colour each age is drawn with (its own, else the shared one), compared; nothing said on
            # one side keeps it shared, unless the variant's own age states a colour the base does not
            own = _said(entry, f"states.{age}", HAIR)
            mine = own or _said(entry, "shared", HAIR)
            theirs = _said(entry, f"states.{base}", HAIR) or _said(entry, "shared", HAIR)
            if mine is not None and theirs is not None:
                if not facts.same_text(mine, theirs):
                    continue
            elif own is not None:
                continue
        out.append(field)
    return out


def variant_of(package: Any, script_id: Any) -> dict[str, Any] | None:
    """What a script ID that stands for a variant carries (the module's docstring), or None for any other ID."""
    lookup = (package or {}).get("lookup") if isinstance(package, dict) else None
    item = (lookup or {}).get(script_id) if isinstance(script_id, str) else None
    if not isinstance(item, dict) or item.get("approved") is not True:
        return None
    key, state = item.get("recordKey"), item.get("stateKey")
    entry = ((package.get("entries") or {}).get(key)) if isinstance(key, str) else None
    base = base_state(entry, state)
    if base is None:
        return None
    base_ids = sorted(i for i, v in lookup.items() if isinstance(v, dict) and v.get("recordKey") == key
                      and v.get("stateKey") == base and v.get("approved") is True)
    return {"schema": SCHEMA, "recordKey": key, "stateKey": state, "baseState": base, "baseIds": base_ids,
            "sharedAnchors": shared_anchors(entry, state, base)}


def variants(package: Any, script_ids: Any = None) -> dict[str, dict[str, Any]]:
    """``variant_of`` of every approved script ID of the package (or of ``script_ids``) that stands for a variant."""
    lookup = (package or {}).get("lookup") if isinstance(package, dict) else None
    ids = sorted(i for i in (script_ids if script_ids is not None else (lookup or {})) if isinstance(i, str))
    return {i: v for i in ids if (v := variant_of(package, i)) is not None}


def findings(package: Any, crops_by_entity: dict[str, dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Variant findings by record (the module's docstring): ``[{entityId, recordKey, inheritsFrom, code, detail}]``,
    ``inheritsFrom`` being the base state's script ID compared with (the page's field). Warn-only."""
    out = []
    crops = crops_by_entity or {}
    for entity_id, variant in sorted(variants(package).items()):
        mine = crops.get(entity_id) or {}
        base_id = next((i for i in variant["baseIds"] if crops.get(i)), None)
        if not mine or base_id is None:
            continue
        theirs = crops[base_id]
        for code, field, anchor in _COLOURS:
            a, b = mine.get(field), theirs.get(field)
            if anchor in variant["sharedAnchors"] and a and b and "other" not in (a, b) and a != b:
                out.append({"entityId": entity_id, "recordKey": variant["recordKey"], "inheritsFrom": base_id,
                            "code": code, "detail": f"{b} → {a}"})
    return out


def anchor_reference(script_id: str, image_ref: str, sheet_ref: str, name: str | None) -> dict[str, Any]:
    """A keyframe's reference of a variant's base face (the base state's approved face crop): optional, left out first
    when the budget is short (``rc3_reference_budget.AGE_ANCHOR``), labelled with no ID."""
    label = f"{name}, {ANCHOR_LABEL}" if isinstance(name, str) and name.strip() else ANCHOR_LABEL
    return {"assetId": f"{ASSET_PREFIX}{script_id}", "imageRef": image_ref, "sheetImageRef": sheet_ref, "role": "sheet",
            "crop": "face", "name": label, "ageAnchor": True}


def base_face(pin: Any, package: Any, variant: dict[str, Any]) -> tuple[str, str, str] | None:
    """``(address, SHA-256, sheet address)`` of the base state's approved face crop (CC-2) for a variant (``variant_of``),
    the sheet being the pinned picture it was cut from, or None: the
    base state's pin under the record's current approved version and digest, for the card the base state names, with
    crops the owner approved (``rc4_picture_pins.approved_crops``) that hold a face."""
    entry = ((package or {}).get("entries") or {}).get(variant.get("recordKey")) if isinstance(package, dict) else None
    if not isinstance(entry, dict) or not isinstance(pin, dict) or pin.get("schema") != pins_core.SCHEMA:
        return None
    if (pin.get("recordKey"), pin.get("stateKey")) != (variant.get("recordKey"), variant.get("baseState")):
        return None
    if pin.get("version") != entry.get("version") or pin.get("digest") != entry.get("digest"):
        return None
    card = (_states(entry).get(variant["baseState"], {}).get("sheet") or {})
    if not isinstance(card, dict) or card.get("cardId") is None or pin.get("cardId") != card.get("cardId"):
        return None
    if pins_core.approved_crops(pin) is None:
        return None
    face = pins_core.approved_crops(pin)["crops"].get("face")
    sha = (pin[pins_core.CROPS].get("sha256") or {}).get("face")
    return (face, sha, pin["imageRef"]) if isinstance(face, str) and face and isinstance(sha, str) else None

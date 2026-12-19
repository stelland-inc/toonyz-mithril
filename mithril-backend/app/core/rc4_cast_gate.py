"""G1a (Direction and storyboard audit 2026-12-19): the people part of the fact gate, for a project whose places and objects
are not approved yet. Behind ``rc4_cast_gate_enabled``, and only while the whole gate (``rc4_fact_gate_enabled``, which
checks the people too) is off.

A shot is held, before anything is paid for, when a person in it (a ``CHAR:`` asset of its frame, or of its Direction
shot before 05):

- has no approved Step 3 card, or the approved one does not cover the version used here;
- has no drawn sheet picture, or the draw would use another sheet than the one the card names;
- has a sheet picture that shows another version (``rc4_sheet_version``), or another one than the owner pinned;
- is dressed by the text in something the approved outfit does not have (only where the staged scene says which outfits a
  story event changed; without it nothing is claimed).

An extra or a group that is not approved does not hold, as the check before Direction treats them (``rc3_step3_gate``). A
sheet drawn again after the Direction was approved is not a hold here either: drawing it again is how a version gets its
picture. The rules are the fact gate's own functions, not copies. Pure: no I/O, no settings.
"""

from __future__ import annotations

from typing import Any

from app.core import rc3_handoff_carry, rc3_step3_gate, rc4_picture_pins
from app.core import rc3_place_plan as place_plan
from app.core import rc3_step3_package as package_module
from app.core import rc4_fact_gate as gate
from app.core import rc4_sheet_version as sheet_version

SCHEMA = "rc4.cast_gate.v1"
PERSON, PLACE, ITEM = "CHAR:", "BG:", "ITEM:"
# A project that does not use the Step 3 cards has nothing to hold its people to.
NOT_USED = frozenset({package_module.OFF, package_module.NOT_OPTED_IN})
# A pin that names another picture or card than the draw's. No pin is no hold: the approved card and the version checks
# above already say what the picture must be, and a pin is the owner's extra word on it.
_PINNED_ELSEWHERE = frozenset({rc4_picture_pins.PIN_OTHER_CARD, rc4_picture_pins.PIN_OTHER_PICTURE})


def people(direction_doc: dict[str, Any], shot_id: str, frame: dict[str, Any] | None = None) -> list[str]:
    """The ``CHAR:`` assets of a shot: its frame's, or the Direction shot's before there is a frame."""
    ids = (frame or gate._shot(direction_doc, shot_id)).get("asset_ids") or []
    return [a for a in dict.fromkeys(ids) if isinstance(a, str) and a.startswith(PERSON)]


def _name(package: dict[str, Any], script_id: str) -> str:
    item = (package.get("lookup") or {}).get(script_id) or {}
    entry = (package.get("entries") or {}).get(item.get("recordKey")) or {}
    display = entry.get("display") if isinstance(entry.get("display"), dict) else {}
    return str(display.get("en") or display.get("ko") or script_id)


def _not_approved(package: dict[str, Any], script_id: str) -> bool | None:
    """True: the card must be approved first. None: an extra or a group, which does not wait for an approval."""
    item = gate._lookup(package, script_id) or {}
    if item.get("approved") is True:
        return False
    key = item.get("recordKey")
    required = rc3_step3_gate.class_of(package_module.kind_of(package, key), package_module.role_of(package, key))
    return True if required == rc3_step3_gate.REQUIRED else None


def check_cast(direction_doc: dict[str, Any], shot_id: str, *, package: dict[str, Any] | None, refused: Any,
               sources: dict[str, Any] | None, sheets: dict[str, dict[str, Any]] | None = None,
               pins: dict[str, Any] | None = None, frame: dict[str, Any] | None = None,
               spec: dict[str, Any] | None = None) -> dict[str, Any]:
    """One shot's record, in the fact gate's shape. ``sheets``: each person's sheet document as read now, by asset ID;
    ``pins``: the owner's picture pins by asset ID (None: pins are off); ``spec``: the staged scene's shot, when it can
    be read."""
    cast = people(direction_doc, shot_id, frame)
    found: list[dict[str, Any]] = []
    if package is None and refused not in NOT_USED and cast:
        found.append(gate._finding(gate.SOURCE_UNAVAILABLE, "step3", gate.NO_PACKAGE,
                                   "The character cards could not be read, so nobody in this shot is shown approved. "
                                   "Try again."))
    for asset_id in cast if package is not None else []:
        script_id = asset_id[len(PERSON):]
        name = _name(package, script_id)
        waits = _not_approved(package, script_id)
        if waits is None:
            continue
        if waits:
            found.append(gate._finding(gate.CAST_NOT_APPROVED, "step3", script_id,
                                       f"{name} is in {shot_id}, but their card is not approved. Approve it in Step 3 "
                                       "(Characters & Places).", name=name))
            continue
        picture = gate._picture(sources, asset_id)
        if not picture:
            found.append(gate._finding(gate.CAST_NO_REFERENCE, "step3", script_id,
                                       f"{name} in {shot_id} has no sheet picture. Draw it in Step 3 (Characters & "
                                       "Places).", name=name))
            continue
        other_card = gate.card_findings(package, sources, [asset_id], shot_id)
        found += other_card
        pin = (pins or {}).get(asset_id)
        why = rc4_picture_pins.judge(pin, package, script_id, gate.card_of(package, script_id), picture) if pin else None
        if why in _PINNED_ELSEWHERE:
            found.append(gate._finding(gate.PICTURE_NOT_APPROVED, "step3", asset_id,
                                       rc4_picture_pins.message(why, asset_id, shot_id), name=name))
        elif not other_card:
            other = sheet_version.other_version(package, script_id, (sheets or {}).get(asset_id), pin)
            if other is not None:
                found.append(gate._finding(sheet_version.SHEET_OTHER_VERSION, "step3", script_id,
                                           sheet_version.message(other, name), name=name))
    # Only people whose outfit the staged scene traces: without it, a change of clothes in the story is not known.
    dressed = [c for c in (spec or {}).get("visibleCast") or []
               if isinstance(c, dict) and (c.get("outfit") or {}).get("source")]
    if package is not None and dressed:
        found += gate.outfit_conflicts(direction_doc, shot_id, frame, {"visibleCast": dressed}, package)
    result = {"schema": SCHEMA, "shotId": shot_id, "status": gate.PASS, "findings": [], "tasks": [], "versions": {}}
    return gate.with_findings(result, found)


def objects(direction_doc: dict[str, Any], shot_id: str, package: dict[str, Any] | None, frame: dict[str, Any] | None = None,
            spec: dict[str, Any] | None = None) -> list[str]:
    """The ``ITEM:`` assets a shot's request shows: the shot's own, and what the staged scene puts in it (a phone in a hand
    is sent as a picture in every shot it is carried through, listed there or not)."""
    ids = (frame or gate._shot(direction_doc, shot_id)).get("asset_ids") or []
    staged = [str(p["entityId"]) for p in (spec or {}).get("props") or [] if isinstance(p, dict) and p.get("entityId")]
    return list(dict.fromkeys([*(a for a in ids if isinstance(a, str) and a.startswith(ITEM)),
                               *(ITEM + i for i in staged if gate._lookup(package, i)),
                               *rc3_handoff_carry.item_links(spec, direction_doc.get("assetSources")).values()]))


def object_name(direction_doc: dict[str, Any], package: dict[str, Any] | None, asset_id: str) -> str:
    """Its card's name, or, while there is no approved card, the Direction's own words for it. Never an ID where either says."""
    script_id = asset_id[len(ITEM):]
    name = _name(package or {}, script_id)
    asset = next((a for a in direction_doc.get("assets") or [] if isinstance(a, dict) and a.get("asset_id") == asset_id), {})
    return name if name != script_id else str(asset.get("description") or script_id)


def check_sources(direction_doc: dict[str, Any], shot_id: str, *, package: dict[str, Any] | None,
                  places: dict[str, dict[str, Any] | None], frame: dict[str, Any] | None = None,
                  spec: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """The places and the objects of a shot that the person has not approved in Step 3 (owner, 2026-12-19). ``places``: each
    ``BG:`` asset's place record. What has no card or no plan to approve does not hold: there would be no way out."""
    ids = [a for a in dict.fromkeys((frame or gate._shot(direction_doc, shot_id)).get("asset_ids") or []) if isinstance(a, str)]
    found = []
    for asset_id in ids:
        record = places.get(asset_id)
        if record is not None and place_plan.approval_of(record, asset_id[len(PLACE):]) is None:
            room = next((r for r in record.get("rooms") or [] if r.get("roomId") == asset_id[len(PLACE):]), {})
            name = str(room.get("label") or asset_id[len(PLACE):])
            found.append(gate._finding(gate.PLACE_NOT_APPROVED, "step3", asset_id,
                                       f"{name} is in {shot_id}, but this place is not approved as it is now. Approve it in "
                                       "Step 3 (Characters & Places).", name=name))
    for asset_id in objects(direction_doc, shot_id, package, frame, spec):
        item = gate._lookup(package, asset_id[len(ITEM):])
        if item and item.get("recordKey") and item.get("approved") is not True:
            name = object_name(direction_doc, package, asset_id)
            found.append(gate._finding(gate.PROP_NOT_APPROVED, "step3", asset_id,
                                       f"{name} is in {shot_id}, but it is not approved. Approve it in Step 3 (Characters & "
                                       "Places).", name=name))
    return found


def episode(results: dict[str, dict[str, Any]]) -> dict[str, Any]:
    return {**gate.episode(results), "schema": SCHEMA}

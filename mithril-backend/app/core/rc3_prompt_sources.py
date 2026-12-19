"""Where each part of a keyframe's request comes from (owner, 2026-12-19: the storyboard is made from what was approved in
Step 3 and Step 4, and the system must know which).

``of_shot`` lists, for one shot, every source its request is made of: the people, the places and the objects (Step 3, with
whether the person approved them as they are now), the camera side, what happens and the light (Step 4, the approved
Direction), and the person's own sentences on the storyboard (Step 5). It is a record for the page and for later: it changes
no request, and what is not approved is held by ``rc4_cast_gate``, not here. Pure: no I/O.
"""

from __future__ import annotations

from typing import Any

from app.core import rc3_camera_side
from app.core import rc3_place_plan as place_plan
from app.core import rc4_cast_gate as cast_gate
from app.core import rc4_fact_gate as gate

SCHEMA = "rc3.prompt.sources.v1"
STEP3, STEP4, STEP5 = "step3", "step4", "step5"


def _entry(package: dict[str, Any] | None, script_id: str) -> dict[str, Any]:
    item = gate._lookup(package, script_id) or {}
    entry = ((package or {}).get("entries") or {}).get(item.get("recordKey")) or {}
    # an object without a Step 3 card has nothing to approve: ``approved`` is None, as the hold leaves it alone
    return {"name": cast_gate._name(package or {}, script_id),
            "approved": item.get("approved") is True if item.get("recordKey") else None,
            **({"version": entry["version"]} if entry.get("version") else {})}


def of_shot(direction_doc: dict[str, Any], shot_id: str, *, package: dict[str, Any] | None,
            places: dict[str, dict[str, Any] | None], frame: dict[str, Any] | None = None,
            own: list[str] | None = None, spec: dict[str, Any] | None = None) -> dict[str, Any]:
    """``{schema, items: [{part, step, id?, name?, version?, approved, said?}]}`` in the order the request says them."""
    shot = gate._shot(direction_doc, shot_id)
    ids = [a for a in dict.fromkeys((frame or shot).get("asset_ids") or []) if isinstance(a, str)]
    direction = {"step": STEP4, "approved": isinstance(direction_doc.get("approval"), dict)}
    items: list[dict[str, Any]] = []
    stand = (direction_doc.get(rc3_camera_side.STANDS) or {}).get(shot_id)
    said = (stand or rc3_camera_side.said_side(shot) or {}).get("said") or shot.get("camera_movement")
    if said:
        items.append({"part": "camera", **direction, "said": str(said)})
    for asset_id in ids:
        if asset_id.startswith(cast_gate.PERSON):
            items.append({"part": "person", "step": STEP3, "id": asset_id, **_entry(package, asset_id[len(cast_gate.PERSON):])})
    for field, part in (("entry_state", "action"), ("composition", "framing")):
        words = [str(shot[f]).strip() for f in ((field, "focus") if part == "framing" else (field,)) if shot.get(f)]
        if words:
            items.append({"part": part, **direction, "said": " ".join(words)})
    for asset_id in ids:
        if asset_id.startswith(cast_gate.PLACE):
            place, record = asset_id[len(cast_gate.PLACE):], places.get(asset_id)
            room = next((r for r in (record or {}).get("rooms") or [] if r.get("roomId") == place), {})
            items.append({"part": "place", "step": STEP3, "id": asset_id, "name": str(room.get("label") or place),
                          "approved": place_plan.approval_of(record, place) is not None if record else None,
                          **({"version": record["version"]} if record and record.get("version") else {})})
    for asset_id in cast_gate.objects(direction_doc, shot_id, package, frame, spec):
        items.append({"part": "object", "step": STEP3, "id": asset_id, **_entry(package, asset_id[len(cast_gate.ITEM):]),
                      "name": cast_gate.object_name(direction_doc, package, asset_id)})
    items += [{"part": "own", "step": STEP5, "approved": True, "said": text} for text in own or []]
    return {"schema": SCHEMA, "items": items}

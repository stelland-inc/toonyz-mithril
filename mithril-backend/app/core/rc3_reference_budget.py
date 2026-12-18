"""R0.4 of the room audit (owner 2026-11-19: "Approve all, build R0"): references fitted to the provider maximum.

A keyframe could be sent more images than the image model takes (identity crops double each character, effect sheets,
the previous shot or both neighbours): the request then failed as ``invalid_request``. Nothing said which images it
would have needed, and nothing chose which to leave out.

Every reference gets a ``kind`` and a ``tier``:
- **mandatory**, never left out: the shot's background (the first one), one image per character in frame (the body or
  torso crop, or the whole sheet when there is no crop), and an item in frame;
- **optional**, left out in this order when the budget is short: ``neighbour_after`` (the next shot),
  ``neighbour_before`` / ``previous_shot``, ``sheet_not_in_frame`` (a character or item the shot spec does not put in
  frame), ``background_extra`` (a second place's background), ``effect`` (an ability's effect sheet), and last
  ``crop_face`` (decision D12; the last character's face first, as ``rc3_identity.fit_limit``). CC-12: before all of
them, ``age_anchor`` (a variant's base face, the same person at another age).
When the mandatory references alone exceed the budget the draw fails before anything is paid, with
``REFERENCE_BUDGET_EXCEEDED`` naming them. The budget is the provider maximum less the style anchors (decision D9: they
are counted until a probe shows the provider does not count them). Every reference left out is recorded with a reason.

Pure: no I/O, no settings.
"""

from __future__ import annotations

from typing import Any

MANDATORY, OPTIONAL = "mandatory", "optional"
REFERENCE_BUDGET_EXCEEDED = "REFERENCE_BUDGET_EXCEEDED"
BUDGET, DUPLICATE = "budget", "duplicate"
BACKGROUND, BACKGROUND_EXTRA = "background", "background_extra"
# CD-109 C (``rc3_step45_consistency_enabled``): the place's interior picture in a shot whose camera stands outside its
# door (a reference marked ``behindDoor``): optional, left out just before a second place's background.
BACKGROUND_BEHIND_DOOR = "background_behind_door"
BEHIND_DOOR_MARK = "behindDoor"
CROP_FACE, CROP_BODY, SHEET, ITEM, EFFECT = "crop_face", "crop_body", "sheet", "item", "effect"
SHEET_NOT_IN_FRAME = "sheet_not_in_frame"
NEIGHBOUR_BEFORE, NEIGHBOUR_AFTER, PREVIOUS_SHOT = "neighbour_before", "neighbour_after", "previous_shot"
# CC-12 (``rc4_age_variants_enabled``): a variant's base face, the same person at another age (a reference marked
# ``ageAnchor``): optional, and the first left out, so it is sent only when the budget allows.
AGE_ANCHOR, AGE_ANCHOR_MARK = "age_anchor", "ageAnchor"
# Left out first to last.
DROP_ORDER = (AGE_ANCHOR, NEIGHBOUR_AFTER, NEIGHBOUR_BEFORE, PREVIOUS_SHOT, SHEET_NOT_IN_FRAME, BACKGROUND_BEHIND_DOOR,
              BACKGROUND_EXTRA, EFFECT, CROP_FACE)
CONTINUITY = (NEIGHBOUR_BEFORE, NEIGHBOUR_AFTER, PREVIOUS_SHOT)


def _entity(asset_id: Any) -> str:
    text = str(asset_id or "")
    return text.split(":", 1)[1] if ":" in text else text


def classify(references: list[dict[str, Any]], spec: dict[str, Any] | None,
             linked: set[str] | frozenset[str] | None = None) -> list[dict[str, Any]]:
    """Each sheet reference with ``kind`` and ``tier`` (the reference itself is kept under ``ref``). Without a shot
    spec, every character and item counts as in frame (nothing can be told apart, so nothing is called optional).
    ``linked`` (CD-106 F-7): the item asset IDs a held prop of the spec links to (``rc3_handoff_carry.item_links``),
    counted as items in frame (by asset ID, so an ID with a colon is matched whole). CD-109 C: a background marked
    ``behindDoor`` is ``background_behind_door`` (optional) and does not count as the shot's background."""
    visible = None if spec is None else {c.get("entityId") for c in spec.get("visibleCast") or []}
    props = None if spec is None else {p.get("entityId") for p in spec.get("props") or []}
    linked = set(linked or ())
    out: list[dict[str, Any]] = []
    background_seen = False
    for slot, ref in enumerate(references):
        asset_id = str(ref.get("assetId") or "")
        entity = _entity(asset_id)
        if ref.get(AGE_ANCHOR_MARK) is True:
            kind = AGE_ANCHOR
        elif ref.get("role") == "background" and ref.get(BEHIND_DOOR_MARK):
            kind = BACKGROUND_BEHIND_DOOR
        elif ref.get("role") == "background":
            kind = BACKGROUND_EXTRA if background_seen else BACKGROUND
            background_seen = True
        elif asset_id.startswith("FX:"):
            kind = EFFECT
        elif asset_id.startswith("CHAR:"):
            in_frame = visible is None or entity in visible
            if not in_frame:
                kind = SHEET_NOT_IN_FRAME
            elif ref.get("crop") == "face":
                kind = CROP_FACE
            else:
                kind = CROP_BODY if ref.get("crop") else SHEET
        elif asset_id.startswith("ITEM:"):
            kind = ITEM if props is None or entity in props or asset_id in linked else SHEET_NOT_IN_FRAME
        else:
            kind = SHEET
        tier = OPTIONAL if kind in DROP_ORDER else MANDATORY
        out.append({"slot": slot, "kind": kind, "tier": tier, "ref": ref})
    # A character in frame keeps at least one image: when its face crop is all it has (an outfit change sends the face
    # alone, P1.3), that crop is mandatory. Seen on 사방신 ep.1 direction #7, shots 06 to 10.
    covered = {_entity(e["ref"].get("assetId")) for e in out if e["kind"] in (CROP_BODY, SHEET) and e["tier"] == MANDATORY}
    for e in out:
        entity = _entity(e["ref"].get("assetId"))
        if e["kind"] == CROP_FACE and entity not in covered:
            e["tier"] = MANDATORY
            covered.add(entity)
    return out


def fit(entries: list[dict[str, Any]], budget: int) -> dict[str, Any]:
    """``{keep, omitted, exceeded}``: ``entries`` (``classify`` results, or continuity entries of the same shape)
    fitted to ``budget`` images. Duplicates of the same image are left out first; then optional entries by
    ``DROP_ORDER``, the last of a kind first. ``exceeded`` when the mandatory ones alone do not fit (nothing is
    dropped from them)."""
    keep: list[dict[str, Any]] = []
    omitted: list[dict[str, Any]] = []
    seen: set[str] = set()
    for e in entries:
        image = str((e.get("ref") or {}).get("imageRef") or "")
        if image and image in seen:
            omitted.append({**e, "reason": DUPLICATE})
            continue
        seen.add(image)
        keep.append(e)
    for kind in DROP_ORDER:
        for e in reversed([x for x in keep if x["kind"] == kind and x["tier"] == OPTIONAL]):
            if len(keep) <= budget:
                break
            keep.remove(e)
            omitted.append({**e, "reason": BUDGET})
    return {"keep": keep, "omitted": omitted, "exceeded": len(keep) > budget}


def budget_for(provider_max: int, anchors: int) -> int:
    """The images a request may carry: the provider maximum less the style anchors (decision D9)."""
    return max(0, int(provider_max) - int(anchors))


def describe(entry: dict[str, Any], reason: str | None = None) -> dict[str, Any]:
    """One entry as the record shows it: no image bytes, the image's reference only."""
    ref = entry.get("ref") or {}
    out = {"slot": entry.get("slot"), "assetId": ref.get("assetId"), "kind": entry.get("kind"),
           "tier": entry.get("tier"), "role": ref.get("role"), "view": ref.get("view"),
           "imageRef": ref.get("imageRef") or ref.get("imageKey"), "shotId": ref.get("shotId")}
    if reason or entry.get("reason"):
        out["reason"] = reason or entry.get("reason")
    return {k: v for k, v in out.items() if v is not None}


def record(provider: str | None, provider_max: int, anchors: int, sent: list[dict[str, Any]],
           omitted: list[dict[str, Any]], applied: bool) -> dict[str, Any]:
    """``envTrace.references``: what was sent in order, what was left out and why, and whether the budget was applied
    (``rc3_reference_integrity_enabled``) or only measured."""
    return {"provider": provider, "max": provider_max, "anchors": anchors, "budget": budget_for(provider_max, anchors),
            "applied": applied, "sent": [describe(e) for e in sent], "omitted": [describe(e) for e in omitted]}


def continuity_entry(kind: str, shot_id: str | None, image_key: str | None, role: str | None) -> dict[str, Any]:
    """A neighbour or previous-shot frame as a budget entry (it carries no asset id)."""
    return {"slot": None, "kind": kind, "tier": OPTIONAL,
            "ref": {"assetId": None, "role": role, "imageKey": image_key, "shotId": shot_id}}

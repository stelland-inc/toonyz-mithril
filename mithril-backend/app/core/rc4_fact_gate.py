"""Slice 1 of the fact-authority design (owner, 2026-12-10: "Approved information is the source of truth. Generated
interpretation must never override approved facts."): the fact status of what a shot needs, and the pre-generation gate.
Design: ``docs/audit/FACT_AUTHORITY_ARCHITECTURE_2026-12-10.html`` (git-ignored), Slice 1.

**What it does.** For one shot, before anything is paid for, it lists the facts the shot needs because they are
visible in it (constraint 2: never a fact the shot does not show), finds each one's status, and holds the shot when a
needed fact is missing, not approved, or contradicted by the generated text. A hold names the step that owns the fact
(``task``); the gate never fills a gap, never guesses a design, and never writes or edits a fact (constraint 5).

**Status.** ``approved`` comes only from the owner's own approvals (constraint 3):

- a person or an object: its Step 3 record version, as the Step 3 package marks it (``lookup[id].approved``). The Step 3
  store lets only the configured approver (the owner, ``rc3_step3_approvers``) approve; a model, a picture read, a
  script and this code only suggest;
- a place and every picture: the Direction the owner approved through the server (``approval.via == "server"``, an
  ``approvedBy`` on the approver allowlist, the same rule as Step 3 canon, and the approval's digest equal to the
  Direction's current one), with the picture each asset had in that Direction (its ``assetSources``). A Direction the
  owner did not approve, or approved before it changed, makes nothing approved; a sheet redrawn after the approval is
  ``FACT_PICTURE_NOT_APPROVED`` until the owner approves it.

Everything else is ``proposed`` (a staging zone, a staging prop, 05's prose, a picture read, a generated picture):
usable for camera, pose and blocking, never as an approved design.

**Mutable by story events** (constraint 1): a position, a pose, an expression, a door's open or closed state, and an
outfit that a sourced story event changed (the shot spec's ``outfit.source == "event"``) are shot choices or states,
never a conflict. The identity and design of a person, a place and an object are what the gate holds to.

**Hold codes** (``HOLD``) and the step that owns each fix (``STEP``):

- ``FACT_SOURCE_UNAVAILABLE``: the shot's needs cannot be read (no current stamped scene graph, the Step 3 package
  refused, or the Direction not approved by the owner). Nothing can be shown to be approved, so nothing is drawn;
- ``FACT_PLACE_NOT_APPROVED``: a place visible in the shot is not an approved place: the shot is bound to no place, its
  background is not in the approved Direction, or a staging zone outside the shot's place (``beyond``) is seen (someone
  in frame stands in it, or it is the far side of an open door the shot looks through), which no Step 3 place
  describes (the corridor case of 2026-12-10). Step 3;
- ``FACT_PICTURE_NOT_APPROVED``: the live picture of a needed asset is not the one the owner approved. Step 3;
- ``FACT_PLACE_NO_REFERENCE``: an approved place with no pinned picture. Step 3;
- ``FACT_CAST_NOT_APPROVED`` / ``FACT_CAST_NO_REFERENCE``: a visible person without an approved Step 3 version, or
  without a drawn sheet. Step 3;
- ``FACT_PROP_UNLINKED`` / ``FACT_PROP_NOT_APPROVED`` / ``FACT_PROP_NO_REFERENCE``: a visible object that is no Step 3
  item, an item whose record is not approved, or one with no drawn design. Step 3;
- ``FACT_DOOR_CONFLICT``: Direction's or 05's door material is not the approved place's own description (CD-109's
  material findings, a warning there, held here). Against STAGING's wording only it is the note
  ``FACT_DOOR_UNCONFIRMED``. Step 4 or Step 5;
- ``FACT_OUTFIT_CONFLICT``: Direction or 05 dresses a visible person in a garment the approved outfit does not have,
  with no story event that changed it. Step 4 or Step 5. Said only of the shot's end (``exit_state``), it is the note
  ``FACT_OUTFIT_LATER``: the keyframe draws the start;
- ``FACT_STALE`` (keyframe only): an approved record the 05 text was written from has a new version since. Step 5.

**Notes** (``NOTE``, never a hold): ``FACT_PLACE_LAYOUT_UNAPPROVED`` (the place has no approved layout record, a Bible
room: its unseen sides and furniture positions are not facts yet; a hold from Slice 2, when the place pack exists) and
``FACT_PICTURE_CHANGED`` (a picture differs from the one 05 was written with), and ``FACT_PROP_DRESSING_UNLINKED`` (in a
close shot, loose set dressing STAGING listed that is no Step 3 object: it may be out of frame).

**Every picture sent, and Step 6** (owner, after Slice 1: "close both remaining gaps"). Before the first paid call of
a keyframe or a clip, every picture that may be sent is checked (``approved_pictures``): the sheets after the free swaps
(state sheets), an ability's effect (always held until effects have their own approval), and, from Slice 2, the approved
views of the shot's place records its solved camera needs (zone views, plates and the place step are not used with the
gate; a plate comes back only as an approved pack view with the role ``plate``). Crops and cards are made from
those pictures only (a crop records the sheet it was cut from). Just before the image or video call, ``final_findings``
checks the list as sent traces to them. A previous shot, a neighbour or a chained clip's last frame is sent only when
its own picture passed (``frame_passed``, ``clip_passed``); otherwise it is left out with a note, as when it cannot be
read. Step 6: the 06 job and each clip require every keyframe they use to have passed the gate for its current picture
(``frame_passed``) with the facts it was drawn from still current (``keyframe_findings``). Not pictures and not facts,
so not checked: a scene text card (the approved script's words drawn as text) and the project's style anchor (the
owner's own style setting; an accepted risk). A state sheet counts only through its own approved record decided by an
allowlisted approver; a continuity picture also must have been made from its shot's facts as they are now (``fresh``).
The trace just before the provider call comes after the paid crop and card calls, which only ever read pictures already
checked (Slice 2: the frozen snapshot); it is a defence in depth.

**Ownership, and the TEMPORARY compatibility source** (owner: "Step 3 owns approved visual facts for characters,
places, and objects. Do not turn Direction approval into a permanent substitute"). Each shot's record says where every
approval comes from (``approvals``):
- people and objects: their facts come from Step 3 (``step3``), and where the approved record names its sheet card,
  only that card may be used (``card_findings``, C-07's rule);
- places (Slice 2): an approved Step 3 place record (a room record whose approved version holds its place pack: layout,
  doorways, furniture, spots, item links, background bindings and approved views); ``direction_compat`` is never used
  for a place;
- ``direction_compat`` stands in, TEMPORARILY, only for the exact picture of a character's or an item's sheet (a Step
  3 record names its card, never the picture: "the version a sheet was drawn from (M2)" is not built). For that only,
  the owner's approval of the current Direction and the picture it holds count; a Step 3 pin of the sheet picture is to
  replace it. It is never used for a person's or an object's facts.

**Versions** (``versions``): the approved Direction's digest, each needed record's version and digest, each needed
asset's pinned picture. 05 records them per shot; the keyframe compares (``stale``).

Pure: no I/O, no clock, no settings. The reads and the switch are the handlers'.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from app.core import rc3_handoff_carry as carry_core
from app.core import rc3_step45_consistency as consistency
from app.core import rc4_approved_look as looks_core
from app.core import rc4_picture_pins as pins_core

SCHEMA = "rc4.fact_gate.v1"
HOLD, NOTE = "hold", "note"
PASS, HELD = "pass", "hold"
ERROR = "FACT_GATE_HOLD"  # the checkError and the job's error prefix

SOURCE_UNAVAILABLE = "FACT_SOURCE_UNAVAILABLE"
PLACE_NOT_APPROVED = "FACT_PLACE_NOT_APPROVED"
PLACE_NO_REFERENCE = "FACT_PLACE_NO_REFERENCE"
PLACE_LAYOUT_UNAPPROVED = "FACT_PLACE_LAYOUT_UNAPPROVED"
CAST_NOT_APPROVED = "FACT_CAST_NOT_APPROVED"
CAST_NO_REFERENCE = "FACT_CAST_NO_REFERENCE"
PROP_UNLINKED = "FACT_PROP_UNLINKED"
PROP_NOT_APPROVED = "FACT_PROP_NOT_APPROVED"
PROP_NO_REFERENCE = "FACT_PROP_NO_REFERENCE"
DOOR_CONFLICT = "FACT_DOOR_CONFLICT"
OUTFIT_CONFLICT = "FACT_OUTFIT_CONFLICT"
STALE = "FACT_STALE"
PICTURE_CHANGED = "FACT_PICTURE_CHANGED"
PICTURE_NOT_APPROVED = "FACT_PICTURE_NOT_APPROVED"
PROP_DRESSING = "FACT_PROP_DRESSING_UNLINKED"
OUTFIT_LATER = "FACT_OUTFIT_LATER"
REFERENCE_NOT_APPROVED = "FACT_REFERENCE_NOT_APPROVED"
REFERENCE_UNTRACED = "FACT_REFERENCE_UNTRACED"
SHEET_NOT_STEP3_CARD = "FACT_SHEET_NOT_STEP3_CARD"
# G2 (``rc4_sheet_version``): the sheet picture shows another version of the person than this episode uses.
SHEET_OTHER_VERSION = "FACT_SHEET_OTHER_VERSION"
KEYFRAME_UNCHECKED = "FACT_KEYFRAME_UNCHECKED"
KEYFRAME_STALE = "FACT_KEYFRAME_STALE"
WORLD_UNPLACED = "FACT_WORLD_UNPLACED"
VIEW_MISSING = "FACT_VIEW_MISSING"
ANCHOR_LEFT_OUT = "FACT_ANCHOR_LEFT_OUT"
DOOR_UNCONFIRMED = "FACT_DOOR_UNCONFIRMED"
# World builder: a key object in view with no approved design, size or design reference (hold, Step 3); a person in view
# with no approved height (a note: no height is ever invented, the drawing goes on without a stated one).
OBJECT_DESIGN_MISSING = "FACT_OBJECT_DESIGN_MISSING"
HEIGHT_UNKNOWN = "FACT_HEIGHT_UNKNOWN"
# Slice 3 (``rc4_direction_facts``): where the camera stands is a Step 4 decision the shot needs and nobody made, or one
# that names no zone or person of the layout; a first frame that shows the result of the shot's own change.
VIEWPOINT_MISSING = "FACT_VIEWPOINT_MISSING"
VIEWPOINT_UNKNOWN = "FACT_VIEWPOINT_UNKNOWN"
FIRST_MOMENT = "FACT_FIRST_MOMENT"
OBJECT_CONFLICT = "FACT_OBJECT_CONFLICT"  # the text makes an approved object of another material
VIEWPOINT_CONFLICT = "FACT_VIEWPOINT_CONFLICT"  # the text names whose view it is; the staging's camera is elsewhere

LEVEL = {SOURCE_UNAVAILABLE: HOLD, PLACE_NOT_APPROVED: HOLD, PLACE_NO_REFERENCE: HOLD, CAST_NOT_APPROVED: HOLD,
         CAST_NO_REFERENCE: HOLD, PROP_UNLINKED: HOLD, PROP_NOT_APPROVED: HOLD, PROP_NO_REFERENCE: HOLD,
         DOOR_CONFLICT: HOLD, OUTFIT_CONFLICT: HOLD, STALE: HOLD, PICTURE_NOT_APPROVED: HOLD,
         REFERENCE_NOT_APPROVED: HOLD, REFERENCE_UNTRACED: HOLD, SHEET_NOT_STEP3_CARD: HOLD, KEYFRAME_UNCHECKED: HOLD,
         KEYFRAME_STALE: HOLD, WORLD_UNPLACED: HOLD, VIEW_MISSING: HOLD, PLACE_LAYOUT_UNAPPROVED: NOTE, PICTURE_CHANGED: NOTE, PROP_DRESSING: NOTE,
         DOOR_UNCONFIRMED: NOTE, OUTFIT_LATER: NOTE, ANCHOR_LEFT_OUT: NOTE, OBJECT_DESIGN_MISSING: HOLD,
         HEIGHT_UNKNOWN: NOTE, VIEWPOINT_MISSING: HOLD, VIEWPOINT_UNKNOWN: HOLD, FIRST_MOMENT: HOLD,
         OBJECT_CONFLICT: HOLD, VIEWPOINT_CONFLICT: HOLD,
         # Slice 4 (rc4_render_contract): a sentence of free prose removed is a note; a design picture that cannot be
         # sent, or a clip whose keyframe was compiled from other facts or instructions, holds.
         "RC_PROSE_CAMERA": NOTE, "RC_PROSE_NOT_IN_VIEW": NOTE, "RC_PROSE_ORIENTATION": NOTE, "RC_PROSE_FINISH": NOTE,
         "RC_PROSE_LOOK": NOTE, "RC_UNAPPROVED_BLOCK": NOTE, "RC_OBJECT_REFERENCE_MISSING": HOLD,
         # 12-17: a design picture whose own camera does not see the thing is not sent; its look goes in words
         "RC_DESIGN_NOT_SHOWN": NOTE,
         "RC_OBJECT_REFERENCE_STALE": HOLD, "RC_REFERENCE_BUDGET": HOLD, "RC_KEYFRAME_UNCOMPILED": HOLD,
         "RC_KEYFRAME_STALE": HOLD, "RC_CONTRACT_UNAVAILABLE": HOLD,
         # Story-world audit (2026-12-17): people in frame with nothing approved saying what they do or why
         "RC_NO_STORY": NOTE,
         # Slice 5 (``rc4_visual_facts``): a clip whose keyframe did not pass its hard fact checks
         "VF_KEYFRAME_FAILED": HOLD, "VF_KEYFRAME_UNCHECKED": HOLD,
         SHEET_OTHER_VERSION: HOLD,
         # Shot contract (``rc4_shot_contract``, 2026-12-18, with ``rc4_shot_contract_enabled``): two instructions of one
         # shot that cannot both be drawn, a start already out of date, a door swung against the approved place, a
         # person in frame sent no picture (holds); wording whose moment, side or object is unclear (notes).
         "SC_MOMENT_CONFLICT": HOLD, "SC_PHYSICAL_CONFLICT": HOLD, "SC_STALE_STATE": HOLD,
         "SC_DOOR_SWING_CONFLICT": HOLD, "SC_REFERENCE_NOT_SENT": HOLD, "SC_MOMENT_UNCLEAR": NOTE,
         "SC_STATE_UNCLEAR": NOTE, "SC_DOOR_SWING_UNCLEAR": NOTE,
         # the shot contract could not read a shot's words: it skipped that shot, the gate's own checks stand
         "SC_CHECK_FAILED": NOTE}
STEPS = {"step2": "Step 2 (Script)", "step3": "Step 3 (Characters & Places)", "step4": "Step 4 (Direction)",
         "step5": "Step 5 (Storyboard)"}

# Why the sources could not be read (``FACT_SOURCE_UNAVAILABLE``'s ``subject``).
NO_GRAPH = "no_scene_graph"
NO_PACKAGE = "no_step3_package"
NO_PLACE = "no_place"
GATE_FAILED = "gate_failed"
DIRECTION_NOT_APPROVED = "direction_not_owner_approved"

_DOOR_MATERIAL = {consistency.DIRECTION_DOOR_MATERIAL: "step4", consistency.STORYBOARD_DOOR_MATERIAL: "step5"}
CLOSE = frozenset({"ECU", "CU", "MCU"})

# Where an approval comes from (``approvals`` in a shot's record). Step 3 owns the visual facts of characters, places and
# objects; ``direction_compat`` is the TEMPORARY compatibility source described in the module docstring.
STEP3 = "step3"
DIRECTION_COMPAT = "direction_compat"
STATE_SHEET = "state_sheet"  # an owner-approved state sheet (W4) drawn from the approved base picture
STEP3_PIN = "step3_pin"  # CC-1: the picture the owner pinned for the person's approved state (rc4_picture_pins)
# Re-review: what a shot's end says is not in its first frame (the keyframe); it reaches the clip (06), not gated here.
LATER_FIELDS = frozenset({"exit_state"})  # framing sizes whose loose set dressing is a note, never a hold


# --- status ----------------------------------------------------------------------------------------------------------------


def owner_approved(direction_doc: Any, approvers: frozenset[str] | set[str] = frozenset()) -> bool:
    """The Direction as it is now was approved by the owner through the server: ``approval.via == "server"``, an
    ``approvedBy`` whose user ID is on the approver allowlist (``approvers``: ``rc3_step3_approvers.configured()``, the
    same rule Step 3 canon uses; the app's admin role and a project's ``ownerId`` give no right, review H1), and the
    approved digest equal to the Direction's current ``directionDigest``. An empty allowlist approves nothing. Stage 2F: the
    Staging must be the approved one too (``rc4_staging_versions.approval_stands``)."""
    from app.core import rc4_staging_versions

    doc = direction_doc if isinstance(direction_doc, dict) else {}
    approval = doc.get("approval")
    if not isinstance(approval, dict) or approval.get("via") != "server":
        return False
    by = approval.get("approvedBy")
    if not isinstance(by, dict) or not isinstance(by.get("id"), str) or by["id"] not in approvers:
        return False
    digest = approval.get("directionDigest")
    if not (isinstance(digest, str) and bool(digest) and digest == doc.get("directionDigest")):
        return False
    if not rc4_staging_versions.approval_stands(doc):
        return False
    # Slice 3: the viewpoints the owner declared are part of the approved Direction; one set or changed after the
    # approval needs a new one (a Direction without any approves as before).
    return approval.get("viewpointsDigest") == viewpoints_digest(doc)


def viewpoints_digest(direction_doc: Any) -> str | None:
    """Slice 3: the digest of the Direction's declared viewpoints (each shot's stand only), or None when it has none."""
    raw = (direction_doc or {}).get("viewpoints") if isinstance(direction_doc, dict) else None
    stands = {k: v.get("stand") for k, v in (raw or {}).items()
              if isinstance(raw, dict) and isinstance(v, dict) and isinstance(v.get("stand"), str) and v.get("stand")}
    if not stands:
        return None
    return hashlib.sha256(json.dumps(stands, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _lookup(package: dict[str, Any] | None, script_id: str) -> dict[str, Any] | None:
    entry = ((package or {}).get("lookup") or {}).get(script_id)
    return entry if isinstance(entry, dict) else None


def _record_pin(package: dict[str, Any] | None, record_key: Any) -> dict[str, Any] | None:
    pin = (((package or {}).get("pins") or {}).get("records") or {}).get(record_key)
    return {"version": pin.get("version"), "digest": pin.get("digest")} if isinstance(pin, dict) else None


def _picture(sources: dict[str, Any] | None, asset_id: str) -> str | None:
    ref = ((sources or {}).get(asset_id) or {}).get("imageRef")
    return ref if isinstance(ref, str) and ref else None


def _reference(direction_doc: dict[str, Any], sources: dict[str, Any] | None, asset_id: str, shot_id: str,
               no_reference: str, subject: str, what: str) -> dict[str, Any] | None:
    """Review H2: the picture an asset is drawn from must be the one the owner approved with the Direction (its
    ``assetSources`` snapshot). A sheet redrawn since (the live sheet, #1027 S9) is a generated result the owner has
    not approved here, so it holds; none at all is ``no_reference``."""
    live = _picture(sources, asset_id)
    if not live:
        return _finding(no_reference, "step3", subject, f"{what} in {shot_id} has no drawn reference picture.")
    if live != _picture(direction_doc.get("assetSources"), asset_id):
        return _finding(PICTURE_NOT_APPROVED, "step3", asset_id,
                        f"The picture of {asset_id} ({what}) was redrawn after you approved the Direction, so the "
                        "new picture is not approved. Restore the approved picture on the sheet, or make a new "
                        "Direction from the redrawn sheet and approve it (approving this Direction again does not "
                        "take the new picture).")
    return None


# --- findings ----------------------------------------------------------------------------------------------------------------


def _finding(code: str, step: str, subject: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"code": code, "level": LEVEL[code], "step": step, "subject": subject, "message": message, **extra}


def _shot(direction_doc: dict[str, Any], shot_id: str) -> dict[str, Any]:
    shots = (direction_doc.get("direction") or {}).get("shots") or []
    return next((s for s in shots if isinstance(s, dict) and s.get("shot_id") == shot_id), {})


def _norm(text: Any) -> str:
    return re.sub(r"[^\w]+", " ", str(text or "")).strip().lower()


def _place_ids(direction_doc: dict[str, Any], shot_id: str, frame: dict[str, Any] | None) -> list[str]:
    """Review M5b: every place the shot is bound to, by 05's frame and by the Direction's shot together."""
    ids = [*((frame or {}).get("asset_ids") or []), *(_shot(direction_doc, shot_id).get("asset_ids") or [])]
    return list(dict.fromkeys(a for a in ids if str(a).startswith("BG:")))


def _norm_ref(value: Any) -> str:
    from app.core.rc3_direction import normalize_image_address

    return normalize_image_address(value)


def bound_rooms(rooms: dict[str, dict[str, Any]] | None, asset_id: str) -> list[str]:
    """Slice 2: the approved Step 3 place records whose pack binds ``asset_id`` (a ``BG:`` asset)."""
    return sorted(k for k, r in (rooms or {}).items()
                  if any(b.get("assetId") == asset_id for b in ((r.get("pack") or {}).get("bindings") or [])))


def room_views(rooms: dict[str, dict[str, Any]] | None, room_key: str) -> list[dict[str, Any]]:
    """The approved views (master, views, plates) of one approved place record that show its layout as approved
    (review M1: a stale picture, one of an earlier layout, is no approved picture of the place)."""
    from app.core import rc4_place_pack as place_pack

    return place_pack.current_views(((rooms or {}).get(room_key) or {}).get("pack"))


def place_pictures(rooms: dict[str, dict[str, Any]] | None, asset_ids: list[str]) -> dict[str, set[str]]:
    """``{BG asset: normalized addresses of its approved views}``, through the place records that bind it."""
    return {a: {_norm_ref(v["imageRef"]) for k in bound_rooms(rooms, a) for v in room_views(rooms, k)}
            for a in asset_ids}


def with_approved_places(sources: dict[str, Any] | None, rooms: dict[str, dict[str, Any]] | None) -> dict[str, Any]:
    """The sources with each place's picture the one the owner approved: the main picture of the Step 3 place record
    that binds it. A place's sheet is a generated result: redrawn after the record was approved, it is not the approved
    picture, and the Direction keeps the address it read, so every shot of the place would hold for good (Guardians
    ep.1). A picture that is an approved view stays, and so does a state sheet (its own approval is checked). With no approved main picture, or more than one, nothing is chosen
    and the picture check holds the shot as before."""
    out = dict(sources or {})
    for asset_id, source in out.items():
        if not str(asset_id).startswith("BG:") or not (source or {}).get("imageRef") or source.get("stateKey"):
            continue
        views = [v for k in bound_rooms(rooms, asset_id) for v in room_views(rooms, k)]
        main = {v["imageRef"] for v in views if v.get("role") == "master"}
        if len(main) == 1 and _norm_ref(source["imageRef"]) not in {_norm_ref(v["imageRef"]) for v in views}:
            out[asset_id] = {**source, "imageRef": main.pop()}
    return out


def _places(direction_doc: dict[str, Any], shot_id: str, frame: dict[str, Any] | None,
            rooms: dict[str, dict[str, Any]] | None, facts: dict[str, Any], spec: dict[str, Any]) -> list[dict[str, Any]]:
    """Slice 2 (D4): a place is an approved Step 3 place record (a room record whose approved version holds its place
    pack), found by the ``BG:`` asset its pack binds; never the Direction."""
    out: list[dict[str, Any]] = []
    places = _place_ids(direction_doc, shot_id, frame)
    if not places:
        out.append(_finding(PLACE_NOT_APPROVED, "step3", NO_PLACE,
                            f"{shot_id} is bound to no place, so where it happens is not an approved fact. Bind it to "
                            "an approved place (Step 4) or add the place at Step 3."))
    for asset_id in places:
        keys = bound_rooms(rooms, asset_id)
        if not keys:
            out.append(_finding(PLACE_NOT_APPROVED, "step3", asset_id,
                                f"{shot_id} is set in {asset_id}, which no approved Step 3 place record describes. Make "
                                "its place record (layout, doorways, furniture, pictures) and approve it at Step 3."))
        elif len(keys) > 1:
            out.append(_finding(PLACE_NOT_APPROVED, "step3", asset_id,
                                f"Two approved place records ({', '.join(keys)}) both claim {asset_id}; keep one."))
        elif not any(v["role"] == "master" for v in room_views(rooms, keys[0])):
            out.append(_finding(PLACE_NO_REFERENCE, "step3", asset_id,
                                f"The place {keys[0]} of {shot_id} has no approved main picture that shows its "
                                "current layout."))
    zones = spec.get("zones") if isinstance(spec.get("zones"), dict) else {}
    # Review M5a: a zone is seen when someone in frame stands in it (``shown``) or when it is the far side of an open
    # door the shot looks through (``farSide``, named by its description).
    far = {_norm(f.get("zone")) for f in facts.get("farSide") or [] if isinstance(f, dict)}
    seen = set(facts.get("shown") or []) | {z for z, words in zones.items() if _norm(words) in far}
    # Review M7: a zone is looked up in this place's own layout (the frames its backgrounds' records share), never in
    # another place that reuses a zone ID.
    frames = {((rooms or {})[k].get("pack") or {}).get("frameId") for a in places for k in bound_rooms(rooms, a)}
    packs = {k: r.get("pack") or {} for k, r in (rooms or {}).items() if (r.get("pack") or {}).get("frameId") in frames}
    from app.core import rc4_place_pack as place_pack

    for zone in [z for z in facts.get("beyond") or [] if z in seen]:
        where = str(zones.get(zone) or zone)
        target = place_pack.zone_room(packs, zone)
        if target is None or target not in (rooms or {}):
            out.append(_finding(
                PLACE_NOT_APPROVED, "step3", zone,
                f"{shot_id} shows '{where}', outside its place, and no approved Step 3 place record describes it. Add "
                "it as a place connected to this one (its layout, the doorway between them and a picture) and approve "
                "it (if the story names it, Step 2 too); the image model would otherwise invent it.", zone=zone))
        elif not room_views(rooms, target):
            out.append(_finding(PLACE_NO_REFERENCE, "step3", target,
                                f"{shot_id} shows '{where}' ({target}), an approved place with no approved picture. "
                                "Draw a picture of it and approve it at Step 3.", zone=zone))
    return out


def _cast(direction_doc: dict[str, Any], shot_id: str, spec: dict[str, Any], facts: dict[str, Any],
          package: dict[str, Any] | None, sources: dict[str, Any] | None) -> tuple[list[dict[str, Any]], list[str]]:
    people: dict[str, str] = {}
    for c in spec.get("visibleCast") or []:
        if isinstance(c, dict) and c.get("entityId"):
            people[c["entityId"]] = str(c.get("name") or c["entityId"])
    for p in facts.get("partners") or []:
        if isinstance(p, dict) and p.get("entityId"):
            people.setdefault(p["entityId"], str(p.get("name") or p["entityId"]))
    out: list[dict[str, Any]] = []
    for entity, name in sorted(people.items()):
        entry = _lookup(package, entity)
        if not entry or entry.get("approved") is not True:
            why = "has no Step 3 record" if not entry else "has no approved Step 3 version"
            out.append(_finding(CAST_NOT_APPROVED, "step3", entity,
                                f"{name} is visible in {shot_id} but {why}; approve their look first."))
        else:
            picture = _reference(direction_doc, sources, f"CHAR:{entity}", shot_id, CAST_NO_REFERENCE, entity, name)
            if picture:
                out.append(picture)
    return out, sorted(people)


def link_prop(prop: dict[str, Any], sources: dict[str, Any] | None,
              known_characters: list[Any] | None = None) -> str | None:
    """The one Step 3 item (``ITEM:`` with a drawn sheet) a staged prop is: the same ID, or (CD-106's matcher,
    ``rc3_handoff_carry._carries``) every key word of one item's ID is a whole word of the prop's description. Unlike
    ``item_links`` (held props only), a prop lying in view links too, so no owner's hands are asked for; an ID's leading
    owner family is still left out of its key words. Two items matching: no link (never a guess)."""
    families = {tuple(carry_core._family(c)) for c in known_characters or []} - {()}
    items: dict[str, tuple[tuple[str, ...], list[str]]] = {}
    for asset_id, source in (sources or {}).items():
        if str(asset_id).startswith("ITEM:") and (source or {}).get("imageRef"):
            words = carry_core._id_words(asset_id.split(":", 1)[1])
            owner = max((f for f in families if len(f) < len(words) and tuple(words[:len(f)]) == f), key=len,
                        default=())
            items[asset_id] = (owner, words[len(owner):])
    prop_id = prop.get("entityId")
    if f"ITEM:{prop_id}" in items:
        return f"ITEM:{prop_id}"
    keys = {k for _owner, key in items.values() for k in key}
    holder = tuple(carry_core._family(prop["heldBy"])) if prop.get("heldBy") else ()
    tokens = set(re.findall(r"[a-z0-9]+", str(prop.get("description") or "").lower()))
    named = {f for f in families if set(f) <= tokens}  # whose thing the description says it is ("Jun's phone")

    def owners_agree(owner: tuple[str, ...]) -> bool:
        """Review M6: an owned item links only to a prop its owner holds, or that names no other owner."""
        if not owner:
            return True
        return (not holder or holder == owner) and not (named - {owner})

    found = [a for a, (owner, key) in items.items()
             if key and owners_agree(owner)
             and all(carry_core._carries(prop.get("description"), k, keys - {k}) for k in key)]
    return found[0] if len(found) == 1 else None


def _props(direction_doc: dict[str, Any], shot_id: str, spec: dict[str, Any], package: dict[str, Any] | None,
           sources: dict[str, Any] | None) -> tuple[list[dict[str, Any]], list[str]]:
    out: list[dict[str, Any]] = []
    linked: list[str] = []
    close = str((spec.get("framing") or {}).get("size") or "").upper() in CLOSE
    for prop in spec.get("props") or []:
        if not isinstance(prop, dict) or not prop.get("entityId"):
            continue
        what = str(prop.get("description") or prop["entityId"])
        asset_id = link_prop(prop, sources, spec.get("knownCharacters"))
        if not asset_id:
            items = {a for a in (sources or {}) if str(a).startswith("ITEM:")}
            # Review M6: STAGING lists the loose things of every zone someone stands in, whatever the framing; in a
            # close shot, unheld set dressing may well be out of frame, so it is a note there, never a hold.
            code = PROP_DRESSING if close and not prop.get("heldBy") else PROP_UNLINKED
            out.append(_finding(
                code, "step3", prop["entityId"],
                f"'{what}' is in {shot_id} but is no Step 3 object" + (f" (items: {', '.join(sorted(items))})"
                                                                         if items else "")
                + ". Add its design at Step 3 and approve it; if it is one of those items, Step 4's staging must "
                  "use that item's ID."))
            continue
        linked.append(asset_id)
        entity = asset_id.split(":", 1)[1]
        entry = _lookup(package, entity)
        if not entry or entry.get("approved") is not True:
            out.append(_finding(PROP_NOT_APPROVED, "step3", asset_id,
                                f"'{what}' in {shot_id} is {asset_id}, whose Step 3 record is not approved."))
        else:
            picture = _reference(direction_doc, sources, asset_id, shot_id, PROP_NO_REFERENCE, asset_id, f"'{what}'")
            if picture:
                out.append(picture)
    return out, linked


def door_conflicts(direction_doc: dict[str, Any], shot_id: str, frame: dict[str, Any] | None,
                   keyframe_fixes: bool = True) -> list[dict[str, Any]]:
    """CD-109's door-material findings for the shot (Direction's text, and 05's when ``frame`` is given): a hold when
    the material compared against comes from the approved place's own description (``place_record``), a note when it
    is only STAGING's wording of the door (review L8: STAGING is generated, never an approved fact)."""
    facts = carry_core.shot_facts(direction_doc, [shot_id], keyframe_fixes=keyframe_fixes)
    if not facts:
        return []
    found = consistency.before_storyboard(direction_doc, facts)
    if frame:
        found += consistency.after_storyboard({"frames": [frame]}, direction_doc, facts)
    return [_finding(DOOR_CONFLICT if any(x.get("source") == "place_record" for x in f.get("fields") or [])
                     else DOOR_UNCONFIRMED, _DOOR_MATERIAL[f["code"]], f["code"], f["explanation"],
                     fields=f.get("fields") or [])
            for f in found if f.get("code") in _DOOR_MATERIAL and f.get("shot_id") == shot_id]


# --- outfits -------------------------------------------------------------------------------------------------------------

# A garment family: its English words (a regex; ``(?!...)`` keeps "dress shoes" out of "dress"), its Korean words
# (regexes too: Korean has no word boundary, so each says what it is not: 가운 "gown" is in 차가운 "cold" and 가운데
# "middle", 코트 in 마스코트 and 테니스 코트), and the families an approved outfit may hold instead (a T-shirt is a
# shirt; jeans are trousers; a padded coat is called a coat or a jacket, and the reverse).
_GARMENTS: dict[str, tuple[str, tuple[str, ...], tuple[str, ...]]] = {
    "suit": (r"suits?\b(?!case)|tuxedos?", (r"정장(?!\s*(?:구두|양말))", "양복", r"(?<!점프)[수슈]트(?!케이스)", "턱시도"), ()),
    "dress": (r"dress(?:es)?\b(?![\s-]+(?:shoes?|shirts?|pants|trousers|code|boots?))|gowns?\b(?![\s-]*dressing)",
              ("원피스", r"(?<!어)드레스(?!\s*(?:셔츠|슈즈|코드|룸|팬츠))"), ()),
    "pajamas": (r"pajamas?|pyjamas?|sleepwear|nightgowns?|nightwear|nightdress(?:es)?", ("잠옷", "파자마"), ()),
    "hoodie": (r"hood(?:ie|y)s?|hooded\s+sweatshirts?|sweatshirts?", (r"후드\s*(?:티셔츠|티|집업)", r"후드(?!\s*(?:가|를|을|이)?\s*(?:달린|있는|쓴|쓰고))",
                                                                                 "후디", "맨투맨", "스웨트셔츠"), ()),
    "coat": (r"(?:over|trench|rain)?coats?\b", (r"(?<!마스)(?<!에스)(?<!테니스)(?<!테니스 )(?<!농구)(?<!농구 )(?<!배구)(?<!배구 )코트(?!디부아르)", "외투"),
             ("padded",)),
    "jacket": (r"jackets?|blazers?", ("재킷", "자켓", "쟈켓", "블레이저", "점퍼", "잠바", "야상"), ("padded",)),
    "padded": (r"puffers?|parkas?", ("패딩", "(?<!알)파카"), ("coat", "jacket")),
    "cardigan": (r"cardigans?", ("가디건", "카디건"), ()),
    "sweater": (r"sweaters?|jumpers?|pullovers?", ("스웨터", "풀오버", r"니트(?!\s*(?:조끼|베스트|모자|비니|원피스|치마|스커트|가디건|카디건|장갑|목도리|타이))"),
                ("cardigan",)),
    "shirt": (r"(?<![-\w])shirts?|blouses?", ("셔츠", "블라우스", "와이셔츠"), ("tshirt",)),
    "tshirt": (r"t-?shirts?|tees?\b", ("티셔츠", r"(?:반팔|긴팔|라운드)\s*티(?!셔츠)"), ()),
    "jeans": (r"jeans|denims?", ("청바지", r"데님\s*(?:팬츠|바지)"), ()),
    "trousers": (r"trousers|pants|slacks", (r"(?<!이)바지(?!락)", "슬랙스", "팬츠"), ("jeans",)),
    "skirt": (r"skirts?", ("치마", "스커트"), ()),
    "uniform": (r"uniforms?", ("교복", "제복", "유니폼"), ()),
    "hanbok": (r"hanboks?", (r"한복(?!판)",), ()),
    "tie": (r"neckties?|(?<![-\w])ties?\b(?![\s-]*(?:up|back|down|together|rack))", ("넥타이",), ()),
    "robe": (r"(?:bath)?robes?", (r"(?:목욕|샤워|나이트|실크|의사|실험)가운(?!데)", r"(?<![가-힣])가운(?!데)", r"(?<![가-힣])로브(?!스터)"), ()),
    "apron": (r"aprons?", ("앞치마",), ()),
}
# ASCII word boundaries: a Korean particle written onto an English garment ("coat와", "suit에") does not hide it.
_EN_GARMENT = re.compile("|".join(f"(?P<{k}>\\b(?:{p}))" for k, (p, _, _) in _GARMENTS.items()),
                         re.IGNORECASE | re.ASCII)
_KO_GARMENT = [(re.compile(w), k) for k, (_, words, _) in _GARMENTS.items() for w in words]


def _ko_garments(text: str) -> list[tuple[int, int, str]]:
    """``(start, end, family)`` of each Korean garment word of ``text``, the longest at a place ("티셔츠" is no "셔츠",
    "앞치마" no "치마")."""
    found = sorted(((m.start(), m.end(), family) for pattern, family in _KO_GARMENT for m in pattern.finditer(text)),
                   key=lambda g: (g[0], -g[1]))
    out: list[tuple[int, int, str]] = []
    for g in found:
        if not out or g[0] >= out[-1][1]:
            out.append(g)
    return out


_EN_WEAR = re.compile(r"\b(?:wears|wearing|wore|worn|dressed\s+in|clad\s+in|clothed\s+in|(?:has|have|having)\s+on)\b", re.I)
# "in a long red dress": "in" names a garment only when the garment is the noun phrase right after it (at most four
# words between), never "in a small room near the coat rack".
_EN_IN = re.compile(r"\bin\s+(?:a|an|her|his|their)\s+(?:[\w'-]+[\s,]+){0,4}$", re.I)
# "in white pajamas", "in uniform": a garment that takes no article, with at most two words of its own before it.
_EN_IN_BARE = re.compile(r"\bin\s+(?:(?!(?:the|this|that|these|those|front|her|his|their|its|and|or|of|on|at|by|with|to)\b)[\w-]+\s+){0,2}$", re.I)
_EN_NO_ARTICLE = re.compile(r"(?:pajamas|pyjamas|sleepwear|nightwear|jeans|denims?|trousers|pants|slacks|uniform|hanbok)$", re.I)
# "picks up Narin's coat", "takes off her coat": a garment handled, as Korean "코트를 집어 든다" is; it is not said to be worn.
_EN_HANDLES = re.compile(r"\b(?:(?:pick|lift|gather)(?:s|ed|ing)?\s+up|(?:take|took|takes|taking|pull|pulls|pulled|pulling|slip|slips|slipping|strip|"
                         r"strips|peel|peels|shrug|shrugs)\s+off|remov(?:e|es|ed|ing)|fold(?:s|ed|ing)?|hang(?:s|ing)?(?:\s+up)?|hung(?:\s+up)?|"
                         r"fetch(?:es|ed|ing)?|toss(?:es|ed|ing)?|drop(?:s|ped|ping)?|carr(?:y|ies|ied|ying)|put(?:s|ting)?\s+away|"
                         r"brings?|hand(?:s|ed|ing)\s+(?:over|back)|shed(?:s|ding)?|undo(?:es|ing)?|iron(?:s|ed|ing)?|wash(?:es|ed|ing)?)"
                         r"\s+$", re.I)
# A garment word used as a modifier of another thing is no garment ("coat rack", "suit bag", "dress code").
_EN_NOT_WORN = re.compile(r"^[\s-]*(?:racks?|hangers?|hooks?|stands?|closets?|bags?|cases?|shops?|stores?|pockets?)\b",
                          re.I)
_EN_NEGATION = re.compile(r"(?:\b(?:no|not|without|never|instead\s+of|rather\s+than)|n['’]t)\s+(?:[\w'-]+\s+){0,3}$", re.I)
# An approved outfit may name what is not worn ("코트 없이 흰 셔츠", "재킷은 벗은", "no tie"): never an approved garment.
_KO_NOT_WORN = re.compile(r"^(?:은|는|이|가|을|를|도)?\s*(?:없이|없는|없음|대신|아닌|아니라|말고|벗[은고어]|빼고|제외|"
                          r"(?:입|걸치)지\s*않)")
_EN_OUTFIT_NOT = re.compile(r"(?:\b(?:no|not|(?<!never\s)without|never(?!\s+without)|instead\s+of|rather\s+than)|n['’]t)\s+"
                            r"(?:(?!(?:but|and|with|only|just)\b)[\w'-]+\s+){0,3}$", re.I)
_EN_GENDER = {"man": "male", "boy": "male", "gentleman": "male", "guy": "male", "he": "male", "his": "male",
              "him": "male", "woman": "female", "girl": "female", "lady": "female", "she": "female", "her": "female"}
_KO_GENDER = {"남자": "male", "남성": "male", "사내": "male", "소년": "male", "청년": "male", "여자": "female",
              "여성": "female", "소녀": "female", "그녀": "female", "아가씨": "female"}
_PRONOUNS = frozenset({"he", "his", "him", "she", "her", "그녀"})  # the named person themself; a noun is someone else
_KO_ADJECTIVE = re.compile(r"^[가-힣]+(?:한|운|은|던|된|란|른|색|빛)$")
_KO_WEAR = re.compile(r"(?:입은|입고|입었|걸친|걸치고|걸쳤|차림)")
# Not "입고 있는/있던" (that describes the word after it), "입고 있지 않다", "입고 (가고) 싶다", "입었으면".
_KO_PREDICATE = re.compile(r"^(?:을|를)?\s*(?:(?:입|걸치)고(?!\s*(?:있[는던]|있지(?:는|도)?\s*(?:않|못)|(?:[가-힣]+고\s+)?싶))|"
                           r"(?:입었|걸쳤)(?!던|으면)|"
                           r"차림(?:이다|입니다|이며|이고|으로|\s*[.,]|$))")
# Another subject between the name and the garment, or right before the name, wears it ("나린은 엄마가 코트를 입고 있다고
# 느낀다", "엄마가 나린이 입던 코트를 입고 있다"): whose coat it is cannot be read, so nothing is said of the named person.
_KO_SUBJECT = re.compile(r"(?<![가-힣])([가-힣]+)(?:가|께서|(?<![같많깊높없굳])이)(?=\s)")
# ... but not a part of the garment or the body, or the weather ("소매가 긴 드레스", "날씨가 추워 코트를").
_KO_NO_WEARER = frozenset({"소매", "어깨", "등", "목", "허리", "길이", "기장", "단추", "주머니", "모자", "후드", "무늬", "색", "색깔",
                           "색상", "품", "깃", "자수", "레이스", "장식", "날씨", "비", "눈", "바람", "몸", "공기", "추위", "밤"})
# A person marked as the topic, or with "too": "엄마는", "민수도" (not the adverbs "아직도", "오늘도").
_KO_OTHER = re.compile(r"(?<![가-힣])(?:(?:엄마|아빠|어머니|아버지|할머니|할아버지|언니|오빠|누나|형|동생|친구|선생님?|아저씨|아주머니|아줌마)"
                       r"(?:은|는|도|의)|(?!(?:아직|오늘|지금|그래|이번에|밤에|낮에|집에서|여기서|거기서|어제|내일|항상)도)[가-힣]{2,}도)(?=\s)")
# "나린이 사 준 코트": the named person gave it; who wears it is not said of them.
_KO_GIVEN = re.compile(r"(?:^|\s)(?:준|주신)\s+$")
# A verb ending between a garment and a wear word: the garment is that verb's object ("코트를 벗고 셔츠를 입은").
_KO_OTHER_VERB = re.compile(r"[가-힣](?:고|며|면서|지만|서)(?:\s|$)")
# A verb of its own between a subject and a garment ("미나가 보는 앞에서 정장을"): that subject is the verb's.
_KO_VERB_WORD = re.compile(r"[가-힣]+(?:는|고)(?=\s)")
_KO_PERSON = re.compile(r"사람|인물|누군가|남자|여자|남성|여성|소년|소녀|아이|청년|사내|행인|손님")
_CLAUSES = re.compile(r"[.;!?\n。]+")


# Review M4: an outfit made of parts holds its parts ("his suit jacket", "her uniform's skirt").
_PARTS = {"suit": {"jacket", "trousers", "shirt", "tie"}, "uniform": {"jacket", "shirt", "skirt", "trousers", "tie"},
          "hanbok": {"skirt", "jacket"}, "pajamas": {"shirt", "trousers"}}
_PERSON_WORDS = re.compile(r"\b(?:someone|somebody|person|people|stranger|figure|crowd|man|men|woman|women|girl|boy|"
                           r"lady|guy|gentleman|child|kid)\b", re.I)
_EN_POSSESSIVE = re.compile(r"^(?:'s|’s)?\s+(?:(?!(?:a|an|the|on|in|at|of|to|with|into|onto|from|for|by|and|or)\b)"
                            r"[\w'-]+\s+){0,2}$", re.I)


def _someone_else(between: str, before: str) -> bool:
    """Whether another person than the named one may be the garment's wearer, by the words between the name and the
    garment, and the word right before the name."""
    if _KO_PERSON.search(between) or _KO_GIVEN.search(between) or _KO_OTHER.search(between):
        return True
    if any(m.group(1) not in _KO_NO_WEARER for m in _KO_SUBJECT.finditer(between)):
        return True
    last = re.search(r"\S+\s+$", before)
    said = last.group(0) if last else ""
    subject = _KO_SUBJECT.match(said)
    return bool(subject and subject.group(1) not in _KO_NO_WEARER or _KO_OTHER.match(said))


_KO_AND = re.compile(r"^\s*(?:과|와|이나|나|이랑|랑|하고|및)\s*$")


def _ko_approved(text: str) -> set[str]:
    """The Korean garments an approved outfit says are worn: not "코트 없이", nor the first of "재킷과 넥타이 없이"."""
    worn, refused, found = set(), False, _ko_garments(text)
    for n in range(len(found) - 1, -1, -1):
        _start, end, family = found[n]
        refused = bool(_KO_NOT_WORN.match(text[end:])) or (
            refused and n + 1 < len(found) and bool(_KO_AND.match(text[end:found[n + 1][0]])))
        if not refused:
            worn.add(family)
    return worn


def _families(text: str) -> set[str]:
    """The garment families an approved outfit names, with the ones each of them stands for and its parts. The outfit is
    read in English and in Korean: an owner may write it in Korean (in the record's ``en`` slot), and a Korean outfit
    read as English names no garment, so every garment the shot text says would be a conflict. A garment the outfit
    says is not worn is not approved."""
    text = text or ""
    have = {m.lastgroup for m in _EN_GARMENT.finditer(text) if not _EN_OUTFIT_NOT.search(text[:m.start()])}
    have |= _ko_approved(text)
    have |= {k for k, (_, _, also) in _GARMENTS.items() if set(also) & have}
    return have | {part for k in have for part in _PARTS.get(k, ())}


def _people_refs(clause: str, people: list[dict[str, Any]]) -> list[tuple[int, int, str]]:
    """``(start, end, entity)`` for each word of ``clause`` that names one visible person: a name, or a gender word or
    pronoun when exactly one visible person has that approved gender."""
    by_gender: dict[str, list[str]] = {}
    for p in people:
        if p.get("gender") in ("male", "female"):
            by_gender.setdefault(p["gender"], []).append(p["entity"])
    refs: list[tuple[int, int, str]] = []
    for p in people:
        for name in p["names"]:
            if re.fullmatch(r"[A-Za-z][\w' -]*", name):
                pattern = re.compile(rf"\b{re.escape(name)}\b", re.IGNORECASE)
            else:
                pattern = re.compile(re.escape(name))
            refs += [(m.start(), m.end(), p["entity"]) for m in pattern.finditer(clause)]
    named = {r[2] for r in refs}
    for word, gender in (*_EN_GENDER.items(), *_KO_GENDER.items()):
        who = by_gender.get(gender) or []
        # Review M4: a gender noun stands for the one visible person of that gender only when the clause does not
        # already name that person ("Narin looks at the woman in a red dress": the woman is someone else); a pronoun
        # does ("Narin straightens her skirt").
        if len(who) != 1 or (who[0] in named and word not in _PRONOUNS):
            continue
        pattern = re.compile(rf"\b{word}\b", re.IGNORECASE) if word.isascii() else re.compile(re.escape(word))
        refs += [(m.start(), m.end(), who[0]) for m in pattern.finditer(clause)]
    return sorted(set(refs))


def _ko_possessed(clause: str, end: int) -> list[str]:
    """The garment families a Korean genitive at ``end`` (just after "X") possesses: "X의 [adjective] garment"."""
    if not clause.startswith("의", end):
        return []
    rest = clause[end + 1:]
    worn = {start: family for start, _end, family in _ko_garments(rest)}  # in the whole text: "드레스 셔츠" is no dress
    out: list[str] = []
    for n, at in enumerate(list(re.finditer(r"\S+", rest))[:3]):
        word = at.group(0)
        if at.start() in worn:
            # Review M4: "나린의 코트를 집어 든다" (the coat is the object of an action): owned, not worn.
            if not re.search(r"(?:을|를)$", word):
                out.append(worn[at.start()])
            break
        if n == 2 or not _KO_ADJECTIVE.match(word):
            break
    return out


def said_garments(text: str, people: list[dict[str, Any]]) -> list[tuple[str, str, str]]:
    """``(entity, family, phrase)`` for each garment the text puts on one visible person: English "Narin wears a
    hoodie", "Narin, in a hoodie", "Narin's hoodie", "his suit" (a pronoun only when one visible person has its
    gender); Korean "나린의 후드티", "남자의 검은 정장", "정장을 입은 남자". A garment no person is named for is not said
    of anyone. Negated garments ("not wearing a suit") are left out."""
    out: list[tuple[str, str, str]] = []
    for clause in _CLAUSES.split(text or ""):
        refs = _people_refs(clause, people)
        if not refs:
            continue
        for m in _EN_GARMENT.finditer(clause):
            if _EN_NEGATION.search(clause[:m.start()]) or _EN_NOT_WORN.match(clause[m.end():]):
                continue
            before = [r for r in refs if r[1] <= m.start()]
            if not before:
                continue
            start, end, entity = before[-1]
            between = clause[end:m.start()]
            if _PERSON_WORDS.search(between):
                continue  # another person stands between ("Narin looks at the woman in a red dress")
            possessive = _EN_POSSESSIVE.match(between) and (
                between.startswith(("'s", "’s")) or clause[start:end].lower() in ("his", "her"))
            if possessive and _EN_HANDLES.search(clause[:start]):
                continue
            if possessive or _EN_WEAR.search(between) or _EN_IN.search(between) or (
                    _EN_NO_ARTICLE.search(m.group(0)) and _EN_IN_BARE.search(between)):
                out.append((entity, m.lastgroup or "", m.group(0)))
        for start, end, entity in refs:
            out += [(entity, family, clause[start:end + 1 + 20].split("\n")[0]) for family in _ko_possessed(clause, end)]
        for g_start, g_end, family in _ko_garments(clause):
            tail = clause[g_end:]
            wear = _KO_WEAR.search(tail[:12])
            if not wear or _KO_OTHER_VERB.search(tail[:wear.start()]) or _ko_garments(tail[:wear.start()]):
                # "코트를 벗고 셔츠를 입은 준이": the wear word is another garment's (or another verb's object)
                continue
            worn_to = g_end + wear.end()
            # A word that describes the name after it ("셔츠를 입은 준이", "정장 차림의 나린") puts the garment on that
            # name; so does "정장을 입고 준이 들어온다" (Jun comes in wearing it), unless the garment's own clause has a
            # subject: "미나가 코트를 입고 준이 웃는다" is Mina's (below). A subject of another verb ("미나가 보는 앞에서
            # 정장을 입고 준이") is not the garment's.
            own = [r for r in refs if r[1] <= g_start and re.match(r"(?:이|가|은|는)(?![가-힣])", clause[r[1]:])
                   and not _KO_VERB_WORD.search(clause[r[1] + 1:g_start])]
            describes = wear.group(0) in ("입은", "걸친") or (wear.group(0) == "차림" and tail[wear.end():].startswith("의"))
            after = [r for r in refs if r[0] >= worn_to and r[0] - worn_to <= 6] if describes or not own else []
            if after:
                out.append((after[0][2], family, clause[g_start:after[0][1]]))
                continue
            # "나린이 빨간 드레스를 입고 서 있다", "나린은 잠옷 차림이다": the clause's subject wears it; not "드레스를
            # 입은 사람" or "입고 있는 사람" (those words describe the person named after them).
            subject = [r for r in refs if r[1] <= g_start and re.match(r"(?:이|가|은|는)(?![가-힣])", clause[r[1]:])]
            if not subject:
                continue
            between = re.sub(r"^(?:이|가|은|는)", "", clause[subject[-1][1]:g_start])
            before = clause[:subject[-1][0]]
            if _KO_PREDICATE.match(tail) and not _someone_else(between, before):
                out.append((subject[-1][2], family, clause[subject[-1][0]:worn_to]))
    seen: set[tuple[str, str]] = set()
    unique = []
    for entity, family, phrase in out:
        if (entity, family) not in seen:
            seen.add((entity, family))
            unique.append((entity, family, phrase))
    return unique


def _ko_names(display: Any) -> list[str]:
    """A record's Korean display name, and its given name when it is three Hangul syllables ("백은호": "은호")."""
    name = display.get("ko") if isinstance(display, dict) else None
    if not isinstance(name, str) or not name.strip():
        return []
    name = name.strip()
    return [name, name[1:]] if re.fullmatch(r"[가-힣]{3}", name) else [name]


def outfit_conflicts(direction_doc: dict[str, Any], shot_id: str, frame: dict[str, Any] | None,
                     spec: dict[str, Any], package: dict[str, Any] | None) -> list[dict[str, Any]]:
    """A garment Direction's shot text (Step 4) or 05's frame text (Step 5) puts on a visible person that their
    approved outfit for the shot's state does not have. A person whose outfit a sourced event changed before the shot
    (``outfit.source == "event"``), or who has no approved outfit, is not checked: the first is a valid story change,
    the second has nothing approved to conflict with."""
    cast = [c for c in spec.get("visibleCast") or [] if isinstance(c, dict) and c.get("entityId")]
    if not cast or not package:
        return []
    found, _sources, _fallback = looks_core.looks_of(package, [c["entityId"] for c in cast],
                                                     looks_core.scene_of(direction_doc, shot_id), set())
    entries = package.get("entries") or {}
    people = []
    for c in cast:
        look = (found.get(c["entityId"]) or {}).get("parts") or {}
        if (c.get("outfit") or {}).get("source") == "event" or not look.get("outfit"):
            continue
        entry = entries.get((_lookup(package, c["entityId"]) or {}).get("recordKey")) or {}
        names = [n for n in {str(c.get("name") or "").strip(), *_ko_names(entry.get("display"))} if n]
        people.append({"entity": c["entityId"], "name": c.get("name") or c["entityId"], "names": names,
                       "gender": look.get("gender"), "outfit": look["outfit"]})
    if not people:
        return []
    shot = _shot(direction_doc, shot_id)
    texts = [("step4", f"direction.{n}", shot.get(n)) for n in consistency.DIRECTION_FIELDS]
    texts += [("step4", f"direction.acting[{k}]", a.get("instruction"))
              for k, a in enumerate(shot.get("acting") or []) if isinstance(a, dict)]
    texts += [("step5", f"storyboard.{n}", (frame or {}).get(n)) for n in consistency.FRAME_FIELDS]
    by_entity = {p["entity"]: p for p in people}
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str, bool]] = set()
    for step, path, text in texts:
        if not isinstance(text, str):
            continue
        later = path.rsplit(".", 1)[-1] in LATER_FIELDS
        for entity, family, phrase in said_garments(text, people):
            person = by_entity[entity]
            if family in _families(person["outfit"]) or (step, entity, family, later) in seen:
                continue
            seen.add((step, entity, family, later))  # a note at the shot's end never hides a hold elsewhere
            who = "Direction" if step == "step4" else "The storyboard (05)"
            out.append(_finding(
                OUTFIT_LATER if later else OUTFIT_CONFLICT, step, entity,
                f"{who} dresses {person['name']} in {family} ('{phrase.strip()}') in {shot_id}, but the approved outfit "
                f"is '{person['outfit']}' and no story event changes it. Correct the text; if the outfit really "
                "changes, add that state at Step 3 and the event at Step 2.", path=path, family=family))
    return out


# --- pictures: what may be sent (the second gap: everything added or replaced after the first check) ----------------


def card_of(package: dict[str, Any] | None, entity: str) -> str | None:
    """The sheet card Step 3's approved record names for ``entity`` in its state (C-07's reading, ``pins.sheets``), or
    None when the record names none (or is not approved)."""
    item = _lookup(package, entity) or {}
    if item.get("approved") is not True:
        return None
    sheets = (((package or {}).get("pins") or {}).get("sheets") or {}).get(item.get("recordKey")) or {}
    card = (sheets.get("record" if item.get("stateKey") is None else item.get("stateKey")) or {}).get("cardId")
    return card if isinstance(card, str) and card else None


def card_findings(package: dict[str, Any] | None, sources: dict[str, Any] | None, asset_ids: list[str],
                  shot_id: str) -> list[dict[str, Any]]:
    """Step 3 owns which sheet is a character's or an object's: where its approved record names a card, the sheet the
    draw uses must be that card (C-07's rule); another card holds."""
    out = []
    for asset_id in asset_ids:
        entity = str(asset_id).split(":", 1)[-1]
        card = card_of(package, entity)
        doc = ((sources or {}).get(asset_id) or {}).get("docId")
        if card and doc != card:
            out.append(_finding(SHEET_NOT_STEP3_CARD, "step3", asset_id,
                                f"{shot_id} would use the sheet {doc or 'none'} for {asset_id}, but its approved Step 3 "
                                f"record names the sheet {card}. Use that sheet, or approve the other one at Step 3."))
    return out


def approved_pictures(direction_doc: dict[str, Any], candidates: list[dict[str, Any]], shot_id: str, *,
                      state_sheets: list[dict[str, Any]] | None = None,
                      approvers: frozenset[str] | set[str] = frozenset(),
                      rooms: dict[str, dict[str, Any]] | None = None,
                      pins: dict[str, Any] | None = None,
                      package: dict[str, Any] | None = None) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """``(findings, approved)``: each picture that may be sent (``candidates``: ``{assetId, imageRef, kind}``, ``kind``
    one of ``sheet``, ``state``, ``view``, ``effect``) checked before anything is paid for, and the approved ones by
    picture address with where their approval comes from. Approved: a character's or object's picture equal to the one
    the owner-approved Direction holds (``direction_compat``, temporary); a place's picture only when it is an approved
    view of an approved Step 3 place record binding that place (``step3``); a state sheet (``state``) only when its own record
    (``state_sheets``) is approved for that asset and state, holds this very picture, was drawn from the Direction's
    approved picture, and was decided by a person on the approver allowlist (review H1: a state sheet's approval records
    who decided it, and only an allowlisted approver counts, the Step 3 rule). Never approved: any other picture of a
    place (a zone view, a plate the place step picks), an ability's effect picture (its approval covers its words, not
    the picture), anything else."""
    out: list[dict[str, Any]] = []
    approved: dict[str, str] = {}
    snapshot = direction_doc.get("assetSources")
    for c in candidates:
        asset_id, ref, kind = str(c.get("assetId") or ""), c.get("imageRef"), c.get("kind")
        if not isinstance(ref, str) or not ref:
            continue
        if kind == "state":
            why = _state_refusal(c, state_sheets, _state_base(snapshot, asset_id, pins, package), approvers)
            if why is None:
                approved[ref] = STATE_SHEET
            else:
                out.append(_finding(REFERENCE_NOT_APPROVED, "step3", asset_id,
                                    f"{shot_id} would send a state sheet of {asset_id} ({c.get('stateKey')}): {why}. "
                                    "Only approved pictures may reach the model.", kind=kind, imageRef=ref))
        elif kind == "view" and _norm_ref(ref) in place_pictures(rooms, [asset_id])[asset_id]:
            approved[ref] = STEP3  # Slice 2: an approved view of the Step 3 place record that binds the asset
        elif kind == "sheet" and pins is not None and asset_id.startswith("CHAR:"):
            # CC-1 (rc4_picture_pins_enabled): a person's sheet picture is approved only by the owner's pin for the
            # state's current approved version (``rc4_picture_pins``); the Direction no longer stands in for it.
            entity = asset_id.split(":", 1)[1]
            why = pins_core.judge(pins.get(asset_id), package, entity, card_of(package, entity), ref)
            if why is None:
                approved[ref] = STEP3_PIN
            else:
                out.append(_finding(REFERENCE_NOT_APPROVED, "step3", asset_id,
                                    pins_core.message(why, asset_id, shot_id), kind=kind, imageRef=ref, pin=why))
        elif kind == "sheet" and ref == _picture(snapshot, asset_id):
            approved[ref] = DIRECTION_COMPAT  # the exact sheet picture: the one remaining compatibility use (D4)
        else:
            what = {"view": "a picture of the place that is not an approved view of its Step 3 place record",
                    "effect": "an ability's effect picture, whose approval covers its words but not the picture"}.get(
                str(kind), "a picture with no approval")
            out.append(_finding(REFERENCE_NOT_APPROVED, "step3", asset_id,
                                f"{shot_id} would send {asset_id} as {what}. Only approved pictures may reach the "
                                "model: approve it at Step 3, or draw the shot from the approved picture.",
                                kind=kind, imageRef=ref))
    return out, approved


def _state_base(snapshot: Any, asset_id: str, pins: dict[str, Any] | None, package: dict[str, Any] | None) -> str | None:
    """The picture a state sheet must have been drawn from: the Direction's (today), or, with CC-1's pins, a person's
    pinned picture while its pin counts (review H-2: an old picture the Direction still holds is never a base)."""
    if pins is None or not asset_id.startswith("CHAR:"):
        return _picture(snapshot, asset_id)
    entity = asset_id.split(":", 1)[1]
    pin = pins.get(asset_id)
    ref = pin.get("imageRef") if isinstance(pin, dict) else None
    if not isinstance(ref, str) or pins_core.judge(pin, package, entity, card_of(package, entity), ref) is not None:
        return None
    return ref


def _state_refusal(candidate: dict[str, Any], sheets: list[dict[str, Any]] | None, base: str | None,
                   approvers: frozenset[str] | set[str]) -> str | None:
    """Why a state sheet picture is not approved, or None when it is."""
    sheet = next((s for s in sheets or [] if isinstance(s, dict) and s.get("assetId") == candidate.get("assetId")
                  and s.get("stateKey") == candidate.get("stateKey") and s.get("status") == "approved"), None)
    if sheet is None:
        return "it has no approved state sheet record"
    if sheet.get("imageRef") != candidate.get("imageRef"):
        return "it is not the approved state sheet's picture"
    if not base or sheet.get("baseImageRef") != base:
        return "it was not drawn from the approved picture"
    if sheet.get("decidedImageRef") != sheet.get("imageRef"):
        return "its approval was given to another picture (approve the sheet again)"
    if sheet.get("decidedById") not in approvers:
        # Follow-up review H1: only the authenticated user ID the server records (``decidedById``) counts, never the
        # ``decidedBy`` name a client may type.
        return "its approval is not recorded for a person on the approver list (Slice 2 moves state sheets into Step 3)"
    return None


def state_checker(direction_doc: dict[str, Any], sheets: list[dict[str, Any]] | None,
                  approvers: frozenset[str] | set[str], pins: dict[str, Any] | None = None,
                  package: dict[str, Any] | None = None) -> Any:
    """``(asset ID, {imageRef, stateKey}) -> bool``: a state sheet a picture was drawn from is still the approved one."""
    snapshot = direction_doc.get("assetSources")

    def still(asset_id: str, entry: Any) -> bool:
        entry = entry if isinstance(entry, dict) else {}
        candidate = {"assetId": asset_id, "imageRef": entry.get("imageRef"), "stateKey": entry.get("stateKey")}
        return _state_refusal(candidate, sheets, _state_base(snapshot, asset_id, pins, package), approvers) is None

    return still


def extra_findings(package: dict[str, Any] | None, sources: dict[str, Any] | None,
                   candidates: list[dict[str, Any]], known: set[str], shot_id: str
                   ) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """Review H2 (gaps): a character's or object's picture that may be sent although the staged scene does not show it
    (05's assets, the plan's references, C-03's keyframe pictures) still needs its approved Step 3 record and its named
    card: the Direction never stands in for a person's or an object's facts. ``(findings, approvals)``."""
    out: list[dict[str, Any]] = []
    approved: dict[str, dict[str, Any]] = {}
    for asset_id in dict.fromkeys(str(c.get("assetId") or "") for c in candidates):
        kind, _, entity = asset_id.partition(":")
        if kind not in ("CHAR", "ITEM") or asset_id in known or not entity:
            continue
        entry = _lookup(package, entity)
        if not entry or entry.get("approved") is not True:
            code = CAST_NOT_APPROVED if kind == "CHAR" else PROP_NOT_APPROVED
            out.append(_finding(code, "step3", asset_id if kind == "ITEM" else entity,
                                f"{shot_id} would send the sheet of {asset_id}, which has no approved Step 3 version."))
            continue
        out += card_findings(package, sources, [asset_id], shot_id)
        approved[asset_id] = {"facts": STEP3, "card": card_of(package, entity), "picture": DIRECTION_COMPAT}
    return out, approved


def pin_byte_findings(references: list[dict[str, Any]], images: list[bytes], pins: dict[str, Any],
                      shot_id: str, *, crops: bool = False) -> list[dict[str, Any]]:
    """CC-1: a reference that is a person's pinned picture (its address is the pin's) whose downloaded bytes are not the
    pinned bytes (SHA-256) holds: the picture was redrawn or replaced at the same address after the owner pinned it.
    CC-2 (``crops``, rc4_approved_crops_enabled): the same for each approved crop of a pinned picture."""
    by_ref = {pin["imageRef"]: (asset_id, pin["sha256"]) for asset_id, pin in (pins or {}).items()
              if isinstance(pin, dict) and isinstance(pin.get("imageRef"), str) and isinstance(pin.get("sha256"), str)}
    crop_refs = pins_core.crop_shas(pins) if crops else {}
    out = []
    for reference, data in zip(references, images, strict=False):
        ref = reference.get("imageRef")
        found = by_ref.get(ref)
        if found and hashlib.sha256(data).hexdigest() != found[1]:
            out.append(_finding(REFERENCE_NOT_APPROVED, "step3", found[0],
                                f"{shot_id}: the picture of {found[0]} changed after the owner pinned it (same address, "
                                "other bytes). Pin it again in Step 3 (Characters & Places), then draw this shot.",
                                kind="sheet", imageRef=ref, pin="bytes_changed"))
        cut = crop_refs.get(ref) if reference.get("crop") else None
        if cut and hashlib.sha256(data).hexdigest() != cut[1]:
            out.append(_finding(REFERENCE_NOT_APPROVED, "step3", cut[0],
                                f"{shot_id}: an approved crop of {cut[0]} changed after the owner approved it (same "
                                "address, other bytes). Cut and approve its crops again in Step 3 (Characters & Places), "
                                "then draw this shot.", kind="crop", imageRef=ref, pin="crop_bytes_changed"))
    return out


def state_sheet_pictures(approved: dict[str, str] | None) -> frozenset[str]:
    """CC-2 (review H-1): the pictures the gate approved as owner-approved state sheets (``STATE_SHEET``)."""
    return frozenset(ref for ref, why in (approved or {}).items() if why == STATE_SHEET)


def crop_findings(chosen: dict[str, dict[str, Any]] | None, shot_id: str) -> list[dict[str, Any]]:
    """CC-2: a hold for each person ``rc3_identity_assets.identity_references`` held (``held``): its pinned picture has
    no crops the owner approved, so neither an automatic crop nor the whole sheet is sent."""
    out = []
    for entity, c in sorted((chosen or {}).items()):
        if isinstance(c, dict) and c.get("held"):
            asset_id = f"CHAR:{entity}"
            out.append(_finding(CAST_NO_REFERENCE, "step3", asset_id, pins_core.crops_message(c["reason"], asset_id,
                                                                                               shot_id),
                                kind="crops", pin=c["reason"]))
    return out


def final_findings(references: list[dict[str, Any]], approved: dict[str, str], shot_id: str) -> list[dict[str, Any]]:
    """Just before the provider call: every picture reference sent traces to a picture ``approved_pictures`` passed
    (a crop by the sheet it was cut from). A defence in depth; the candidates were checked before anything was paid."""
    out = []
    for r in references or []:
        if not isinstance(r, dict) or not r.get("imageRef"):
            continue
        source = r.get("sheetImageRef") if r.get("crop") else r.get("imageRef")
        if source not in approved:
            out.append(_finding(REFERENCE_UNTRACED, "step5", str(r.get("assetId") or r.get("name") or "?"),
                                f"{shot_id} was about to send a picture ({r.get('assetId') or r.get('name')}) that "
                                "was not checked as approved; nothing was sent.", imageRef=r.get("imageRef")))
    return out


def frame_passed(frame: Any) -> bool:
    """A keyframe whose current picture is the one drawn after the gate passed (``factGate.imageKey``, written with
    the picture): never one drawn with the gate off, restored from its history, or held."""
    if not isinstance(frame, dict) or not frame.get("imageKey"):
        return False
    record = frame.get("factGate")
    return (isinstance(record, dict) and record.get("status") == PASS and record.get("imageKey") == frame["imageKey"]
            and isinstance(record.get("snapshot"), dict))  # Slice 2 (D6): the pictures it was drawn from, frozen


def clip_passed(clip: Any) -> bool:
    """A clip whose current video is the one rendered after its gate passed (``factGate.videoKey``, written with the
    video; review M2): never one rendered with the gate off, or redone since without it."""
    if not isinstance(clip, dict) or not clip.get("videoKey"):
        return False
    record = clip.get("factGate")
    return isinstance(record, dict) and record.get("status") == PASS and record.get("videoKey") == clip["videoKey"]


def keyframe_findings(frame: Any, now: dict[str, Any], shot_id: str,
                      still_approved: Any = None, rooms: dict[str, dict[str, Any]] | None = None,
                      crops: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Step 6: the keyframe a clip (or 06) starts from must have passed the gate for its current picture, the approved
    facts it was drawn from must be the current ones (``base``), every state sheet it was drawn from must still be the
    approved one (``still_approved``, ``state_checker``; follow-up review N1), and every place view it was drawn from
    must still be an approved view of a current place record (``rooms``; re-review R-3: a view removed or replaced
    after the draw). ``crops`` (CC-2 phase review M-1; the pins, with the approved crops switch on): every person's
    picture it was drawn with is still what the owner approved for the pin (``fresh_crops``)."""
    if not frame_passed(frame):
        return [_finding(KEYFRAME_UNCHECKED, "step5", shot_id,
                         f"The keyframe of {shot_id} was not drawn through the fact check (drawn with it off, held, or "
                         "an older picture restored). Draw it again with the check on; nothing was rendered.")]
    versions = (frame.get("factGate") or {}).get("versions") or {}
    drawn = versions.get("base")
    if (drawn != now.get("base") or not fresh_states(versions, still_approved) or not fresh_views(frame, rooms)
            or not fresh_crops(versions, crops)):
        return [_finding(KEYFRAME_STALE, "step5", shot_id,
                         f"An approved fact or picture of {shot_id} changed after its keyframe was drawn. Draw the "
                         "keyframe again; nothing was rendered.", was=drawn, now=now.get("base"))]
    return []


def fresh_views(frame: Any, rooms: dict[str, dict[str, Any]] | None) -> bool:
    """Re-review R-3: every place view the keyframe was drawn from (its snapshot's ``WORLD:`` entries name their source
    ``view``) is still an approved view of a current place record. ``rooms`` None: not checked (no place records read)."""
    if rooms is None:
        return True
    snapshot = ((frame or {}).get("factGate") or {}).get("snapshot") or {}
    used = {_norm_ref(v.get("view")) for k, v in snapshot.items()
            if str(k).startswith("WORLD:") and isinstance(v, dict) and v.get("view")}
    if not used:
        return True
    # Re-review N-4: the views of the shot's own places (the layouts its snapshot's places bind), not the project's
    places = {str(k)[len("WORLD:"):].rsplit(":", 1)[0] for k in snapshot if str(k).startswith("WORLD:")}
    frames = {(r.get("pack") or {}).get("frameId") for k, r in rooms.items() for p in places if k in bound_rooms(rooms, p)}
    approved = {_norm_ref(v.get("imageRef")) for k, r in rooms.items() if (r.get("pack") or {}).get("frameId") in frames
                for v in room_views(rooms, k)}  # review M1: a picture gone stale since the draw is no longer approved
    return used <= approved


def left_out(what: str, shot_id: str, why: str) -> dict[str, Any]:
    """The note for a continuity picture (the previous shot, a neighbour, a chained clip's last frame) left out
    because its own picture did not pass the gate; the draw goes on without it, as when it cannot be read."""
    return _finding(ANCHOR_LEFT_OUT, "step5", what, f"{shot_id}: {what} was left out: {why}")


def with_findings(result: dict[str, Any], findings: list[dict[str, Any]]) -> dict[str, Any]:
    """``result`` (``check_shot``'s) with more findings, its status and tasks recomputed."""
    every = [*result["findings"], *findings]
    status = HELD if any(f["level"] == HOLD for f in every) else PASS
    return {**result, "status": status, "findings": every, "tasks": tasks({result["shotId"]: every})}


# --- the gate ---------------------------------------------------------------------------------------------------------------


def versions(direction_doc: dict[str, Any], package: dict[str, Any] | None, sources: dict[str, Any] | None,
             cast: list[str], props: list[str], places: list[str],
             approvers: frozenset[str] | set[str] = frozenset(),
             rooms: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    """The approved versions a shot's facts come from, and their fingerprint."""
    records: dict[str, Any] = {}
    for script_id in [*cast, *(p.split(":", 1)[1] for p in props)]:
        key = (_lookup(package, script_id) or {}).get("recordKey")
        if key:
            records[key] = _record_pin(package, key) or {"digest": ((package or {}).get("entries") or {}).get(
                key, {}).get("digest")}
    pictures = {a: _picture(sources, a) for a in sorted({*(f"CHAR:{c}" for c in cast), *props})}
    # Slice 2 (review H4): a place is pinned by its approved layout (room, doorways, furniture, zones, bindings, item
    # links), not by its version number or its pictures: approving a new view never makes a drawn keyframe stale (each
    # picture a draw sent is checked on its own, from the snapshot).
    place_versions = {k: layout_digest((rooms or {})[k]) for a in places for k in bound_rooms(rooms, a)}
    body = {"direction": (direction_doc.get("approval") or {}).get("directionDigest")
            if owner_approved(direction_doc, approvers) else None,
            "records": dict(sorted(records.items())), "pictures": pictures,
            "places": dict(sorted(place_versions.items()))}
    fingerprint = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
    # ``base``: the facts and the base pictures only; ``fingerprint`` also covers the state sheets a draw sent
    # (``with_states``). A continuity picture is checked against ``base`` (``fresh``).
    return {**body, "fingerprint": fingerprint, "base": fingerprint}


def layout_digest(record: dict[str, Any] | None) -> str | None:
    """The digest of an approved place record's layout (its pack without its pictures); None without a pack."""
    pack = (record or {}).get("pack")
    if not isinstance(pack, dict):
        return None
    from app.core import rc4_place_pack as place_pack

    # Re-review L-a: the place pack's own digest (each list in a fixed order), so a re-save leaves a keyframe fresh
    return place_pack.layout_digest(pack)


def with_states(now: dict[str, Any], states: dict[str, Any]) -> dict[str, Any]:
    """Review H1 (gaps): ``now`` with the state sheets a draw sends (asset ID -> ``{imageRef, stateKey}``), recorded and
    in its fingerprint. A later check compares ``base`` and asks whether each recorded state sheet is still the approved
    one (``fresh_states``), never the whole fingerprint (follow-up review N1)."""
    if not states:
        return now
    body = {k: v for k, v in now.items() if k not in ("fingerprint", "base")}
    body["states"] = dict(sorted(states.items()))
    return {**body, "base": now.get("base"),
            "fingerprint": hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()}


def fresh_states(versions: Any, still_approved: Any) -> bool:
    """Every state sheet ``versions`` records is still the approved one (``state_checker``); none recorded: True."""
    states = (versions or {}).get("states") if isinstance(versions, dict) else None
    if not states:
        return True
    return still_approved is not None and all(still_approved(a, e) for a, e in states.items())


def with_crops(now: dict[str, Any], drawn: dict[str, str]) -> dict[str, Any]:
    """CC-2 phase review M-1: ``now`` with what each person's pinned picture was sent as (asset ID -> the approved cut's
    ID or ``WHOLE``), recorded and in its fingerprint, never in ``base``. Always recorded with the approved crops on,
    even empty: a keyframe without it was drawn before them (``fresh_crops``)."""
    body = {k: v for k, v in now.items() if k not in ("fingerprint", "base")}
    body["crops"] = dict(sorted(drawn.items()))
    return {**body, "base": now.get("base"),
            "fingerprint": hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()}


def fresh_crops(versions: Any, pins: dict[str, Any] | None) -> bool:
    """CC-2 phase review M-1: with the pins (the approved crops on), a picture was drawn with approved crops
    (``with_crops`` recorded them) and each person's is still what the owner approved for its pin now: a newer cut, a
    rejection or a re-pin of another picture makes it not fresh, and so does a picture drawn before the approved crops
    were on (nothing recorded). ``pins`` None: not checked (the switch off)."""
    if pins is None:
        return True
    drawn = (versions or {}).get("crops") if isinstance(versions, dict) else None
    if not isinstance(drawn, dict):
        return False
    return all(pins_core.drawn_as(pins.get(a)) == cut for a, cut in drawn.items())


def fresh(record: Any, base: str | None, still_approved: Any = None, crops: dict[str, Any] | None = None) -> bool:
    """Review M2 (gaps): a continuity picture (a previous shot, a neighbour, a chained clip) was made from the facts of
    its shot as they are now: its gate record's ``base`` equals the one checked now, and every state sheet it was drawn
    from is still approved (follow-up review N3)."""
    versions = (record.get("factGate") or {}).get("versions") if isinstance(record, dict) else None
    return (isinstance(versions, dict) and bool(base) and versions.get("base") == base
            and fresh_states(versions, still_approved) and fresh_crops(versions, crops))


def check_shot(direction_doc: dict[str, Any] | None, shot_id: str, *, spec: dict[str, Any] | None,
               facts: dict[str, Any] | None, package: dict[str, Any] | None, package_refused: Any = None,
               sources: dict[str, Any] | None, approvers: frozenset[str] | set[str] = frozenset(),
               frame: dict[str, Any] | None = None, door: list[dict[str, Any]] | None = None,
               earlier: dict[str, Any] | None = None, rooms: dict[str, dict[str, Any]] | None = None,
               contract: dict[str, Any] | None = None) -> dict[str, Any]:
    """The gate's record for one shot: ``{schema, shotId, status, findings, tasks, versions}``; ``status`` is
    ``hold`` when any finding holds. ``spec`` and ``facts`` are the shot spec and the hand-off facts the caller read
    (None: unreadable); ``door`` the door-material holds (``door_conflicts``); ``earlier`` the record 05 wrote for this
    shot (the keyframe's stale check). ``contract`` (``rc4_shot_contract.read_inputs``, only with
    ``rc4_shot_contract_enabled``): the shot's staging and walk, and its contradictions are added; None: as before."""
    doc = direction_doc if isinstance(direction_doc, dict) else {}
    findings: list[dict[str, Any]] = []
    if not owner_approved(doc, approvers):
        findings.append(_finding(SOURCE_UNAVAILABLE, "step4", DIRECTION_NOT_APPROVED,
                                 "The Direction as it is now is not approved by the owner, so none of its places or "
                                 "pictures is an approved fact."))
    if not spec or facts is None:
        findings.append(_finding(SOURCE_UNAVAILABLE, "step4", NO_GRAPH,
                                 f"{shot_id} has no current staged scene, so what it shows cannot be listed."))
    if not package:
        findings.append(_finding(SOURCE_UNAVAILABLE, "step3", NO_PACKAGE,
                                 f"The approved Step 3 records could not be read ({package_refused or 'none'})."))
    cast: list[str] = []
    props: list[str] = []
    places = _place_ids(doc, shot_id, frame)
    if spec and facts is not None:
        findings += _places(doc, shot_id, frame, rooms, facts, spec)
        if package:
            found, cast = _cast(doc, shot_id, spec, facts, package, sources)
            findings += found
            found, props = _props(doc, shot_id, spec, package, sources)
            findings += found
            findings += outfit_conflicts(doc, shot_id, frame, spec, package)
            findings += card_findings(package, sources, [f"CHAR:{c}" for c in cast] + props, shot_id)
        # Slice 3: the camera side the shot needs (decided at Step 4, never guessed) and its first moment (the
        # Direction's start, and 05's when ``frame`` is given).
        from app.core import rc4_direction_facts as dfacts

        findings += dfacts.viewpoint_findings(shot_id, facts.get("viewpoint"))
        findings += dfacts.pov_conflicts(doc, shot_id, facts.get("viewpoint"), package)
        findings += dfacts.first_moment(_shot(doc, shot_id), shot_id, frame=frame)
        held = {f["step"] for f in door or [] if f.get("code") == DOOR_CONFLICT}
        findings += [f for f in dfacts.pack_door_conflicts(doc, shot_id, rooms, frame) if f["step"] not in held]
        findings += dfacts.object_conflicts(doc, shot_id, rooms, frame)
        if contract is not None:
            from app.core import rc4_shot_contract as shot_contract

            findings += shot_contract.shot_findings(doc, shot_id, frame=frame, inputs=contract, rooms=rooms,
                                                    spec=spec, package=package)
    findings += door or []
    now = versions(doc, package, sources, cast, props, places, approvers, rooms)
    findings += stale(earlier, now, shot_id)
    status = HELD if any(f["level"] == HOLD for f in findings) else PASS
    return {"schema": SCHEMA, "shotId": shot_id, "status": status, "findings": findings,
            "tasks": tasks({shot_id: findings}), "versions": now,
            "approvals": approvals(package, cast, props, places, rooms)}


def approvals(package: dict[str, Any] | None, cast: list[str], props: list[str],
              places: list[str], rooms: dict[str, dict[str, Any]] | None = None) -> dict[str, dict[str, Any]]:
    """Where each needed asset's approval comes from: its facts (``step3``: people and objects by their records, places
    by their approved place records), the sheet card Step 3 names (or None), and its picture (a place's: ``step3``, its
    approved views; a sheet's: ``direction_compat`` until Step 3 pins sheet pictures)."""
    out: dict[str, dict[str, Any]] = {}
    for entity in cast:
        out[f"CHAR:{entity}"] = {"facts": STEP3, "card": card_of(package, entity), "picture": DIRECTION_COMPAT}
    for asset_id in props:
        out[asset_id] = {"facts": STEP3, "card": card_of(package, asset_id.split(":", 1)[1]),
                         "picture": DIRECTION_COMPAT}
    for asset_id in places:
        keys = bound_rooms(rooms, asset_id)
        out[asset_id] = {"facts": STEP3, "record": keys[0] if len(keys) == 1 else None,
                         "version": (rooms or {}).get(keys[0], {}).get("version") if len(keys) == 1 else None,
                         "picture": STEP3}
    return dict(sorted(out.items()))


def stale(earlier: dict[str, Any] | None, now: dict[str, Any], shot_id: str) -> list[dict[str, Any]]:
    """A record version 05 wrote the shot from that has changed since (a hold), and a pinned picture redrawn since (a
    note). Nothing when 05 recorded nothing (a storyboard made with the gate off)."""
    before = (earlier or {}).get("versions") if isinstance(earlier, dict) else None
    if not isinstance(before, dict):
        return []
    out: list[dict[str, Any]] = []
    for key, pin in sorted((before.get("records") or {}).items()):
        if (now.get("records") or {}).get(key) != pin:
            out.append(_finding(STALE, "step5", key,
                                f"The approved record {key} changed after the storyboard text of {shot_id} was "
                                "written; redo the storyboard for this shot so its words follow the new version.",
                                was=pin, now=(now.get("records") or {}).get(key)))
    # Slice 2 (review H4): 05's words are not written from the place records, so a place record approved again is no
    # reason to redo the storyboard: the keyframe plans in the layout as it is then (and a keyframe drawn from an
    # earlier layout is stale through its ``base``).
    for asset_id, ref in sorted((before.get("pictures") or {}).items()):
        if asset_id in (now.get("pictures") or {}) and now["pictures"][asset_id] != ref:
            out.append(_finding(PICTURE_CHANGED, "step3", asset_id,
                                f"The picture of {asset_id} was redrawn after the storyboard; the keyframe uses the new "
                                "one."))
    return out


def tasks(findings_by_shot: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """One task per (step, code, subject) across shots, holds first, then by step: what the owner fixes and where."""
    merged: dict[tuple[str, str, str], dict[str, Any]] = {}
    for shot_id, findings in findings_by_shot.items():
        for f in findings:
            key = (f["step"], f["code"], f["subject"])
            task = merged.setdefault(key, {"step": f["step"], "stepName": STEPS[f["step"]], "code": f["code"],
                                           "level": f["level"], "subject": f["subject"], "message": f["message"],
                                           "shots": [], **({"name": f["name"]} if f.get("name") else {})})
            if shot_id not in task["shots"]:
                task["shots"].append(shot_id)
    return sorted(merged.values(), key=lambda t: (t["level"] != HOLD, t["step"], t["code"], t["subject"]))


def episode(results: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """The storyboard's ``factGate`` record: each shot's result, every task, and the shots held."""
    held = [s for s, r in results.items() if r["status"] == HELD]
    return {"schema": SCHEMA, "status": HELD if held else PASS, "held": held,
            "tasks": tasks({s: r["findings"] for s, r in results.items()}),
            "shots": {s: {"status": r["status"], "findings": r["findings"], "versions": r["versions"]}
                      for s, r in results.items()}}


def all_held(record: dict[str, Any]) -> bool:
    """No shot of a ``factGate`` record passed (a gate that could not run holds every shot): nothing in it is usable."""
    shots = record.get("shots") or {}
    return all(r.get("status") != PASS for r in shots.values())


def error_codes(record: dict[str, Any]) -> list[str]:
    """The storyboard's checkErrors for a ``factGate`` record: each hold code once, in order of its first task."""
    return list(dict.fromkeys(t["code"] for t in record.get("tasks") or [] if t["level"] == HOLD))


def hold_message(result: dict[str, Any]) -> str:
    """The keyframe's error: the hold codes and the first task, with nothing drawn or charged."""
    holds = [f for f in result["findings"] if f["level"] == HOLD]
    codes = ", ".join(sorted({f["code"] for f in holds}))
    first = holds[0] if holds else {"step": "step3", "message": ""}
    return (f"{ERROR}: {codes}. {STEPS[first['step']]}: {first['message']} Nothing was drawn or charged.")

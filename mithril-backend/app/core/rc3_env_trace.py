"""R0.1/R0.2/R0.4 of the room audit (owner 2026-11-19: "Approve all, build R0"): what a stage actually used.

Pure builders for the records the handlers write; nothing here reads or writes a store or calls a provider.

- ``room_resolution``: on the direction, which Background Bible room and layout version staging read for each place
  of the script (or that no room was read, or that the read failed).
- ``frame_trace`` / ``clip_trace``: on each keyframe or clip draw (``envTrace``), the staging that was sent or why it
  was dropped, the room the camera core read, each background with the picture sent and how it was chosen, the SET
  that was sent, the background binding, the references sent with their roles and tiers, the references left out and
  why, and the warnings a person should see. They describe the draw as it was made, never as it was meant to be.
"""

from __future__ import annotations

from typing import Any

SCHEMA = 1
# Warnings a person should see on the frame or clip (plain-language copy lives in the frontend).
BACKGROUND_PEOPLE_CHECK_FAILED = "BACKGROUND_PEOPLE_CHECK_FAILED"
PLACE_RECORD_FROM_OLD_PICTURE = "PLACE_RECORD_FROM_OLD_PICTURE"
STATE_SHEET_REPLACED = "STATE_SHEET_REPLACED"
STAGING_NOT_SENT = "STAGING_NOT_SENT"
# CD-105 F-5a: a roomless place's shot shows, or looks through a door into, a space beyond the place that has no
# picture of its own (``rc3_handoff_carry.facts_for_shot``'s ``farSide``).
FAR_SIDE_HAS_NO_PICTURE = "FAR_SIDE_HAS_NO_PICTURE"


def room_resolution(rooms: dict[str, dict[str, Any]] | None, *, read: bool, failed: bool | None,
                    places: list[Any]) -> dict[str, Any]:
    """``roomResolution`` for a direction: ``{schema, read: False}`` when no gate read the Bible; otherwise per place
    of the script its ``{envId, roomId, layoutVersion, approval}``, the places with no room (``roomless``), and with a
    failed read every place as ``unavailable`` (a failed read is never mistaken for a roomless place). Deterministic:
    the same read gives the same record (the direction job's goldens compare runs byte for byte)."""
    if not read:
        return {"schema": SCHEMA, "read": False}
    wanted = list(dict.fromkeys(str(p) for p in places if p))
    out: dict[str, Any] = {"schema": SCHEMA, "read": True, "failed": failed,
                           "byPlace": {}, "roomless": [], "unavailable": []}
    if failed:
        out["unavailable"] = wanted
        return out
    for place in wanted:
        entry = (rooms or {}).get(place)
        if entry:
            out["byPlace"][place] = {"envId": entry.get("envId"), "roomId": entry.get("roomId"),
                                     "layoutVersion": entry.get("layoutVersion"), "approval": entry.get("approval")}
        else:
            out["roomless"].append(place)
    return out


def camera_room(camera_shadow: dict[str, Any] | None) -> dict[str, Any]:
    """The room the keyframe's camera core read (``cameraShadow.inputs``), or ``{read: False}`` when it read none."""
    inputs = (camera_shadow or {}).get("inputs") or {}
    if not inputs.get("roomId"):
        return {"read": False, "status": (camera_shadow or {}).get("status")}
    return {"read": True, "readBy": "camera_shadow", "envId": inputs.get("envId"), "roomId": inputs.get("roomId"),
            "layoutVersion": inputs.get("layoutVersion"), "approval": inputs.get("roomApproval")}


def _warnings(staging: dict[str, Any] | None, backgrounds: list[dict[str, Any]]) -> list[str]:
    out: list[str] = []
    if staging and staging.get("status") == "dropped":
        out.append(STAGING_NOT_SENT)
    for b in backgrounds:
        picture = b.get("picture") or {}
        if picture.get("peopleCheck") == "fail" and BACKGROUND_PEOPLE_CHECK_FAILED not in out:
            out.append(BACKGROUND_PEOPLE_CHECK_FAILED)
        if (b.get("placeRecord") or {}).get("readFromCurrent") is False and PLACE_RECORD_FROM_OLD_PICTURE not in out:
            out.append(PLACE_RECORD_FROM_OLD_PICTURE)
        if any(r.get("source") == "state_sheet" for r in picture.get("replaced") or []) \
                and STATE_SHEET_REPLACED not in out:
            out.append(STATE_SHEET_REPLACED)
    return out


def frame_trace(*, staging: dict[str, Any] | None, camera_shadow: dict[str, Any] | None,
                backgrounds: list[dict[str, Any]], set_kind: str | None, set_record: dict[str, Any] | None,
                binding: dict[str, Any] | None, references: dict[str, Any] | None,
                error: str | None = None, far_side: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """The keyframe's ``envTrace``. ``backgrounds`` are ``background_entry`` results; ``references`` is the budget's
    record (``rc3_reference_budget.record``). ``far_side`` (CD-105 F-5a): each door whose far side the shot shows or
    looks into with no picture of it (``[{door, zone}]``): ``FAR_SIDE_HAS_NO_PICTURE`` and ``farSide``; None or empty,
    as before."""
    return {
        "schema": SCHEMA,
        "staging": staging,
        "room": camera_room(camera_shadow),
        "backgrounds": backgrounds,
        "set": {"kind": set_kind, **(set_record or {})} if set_kind or set_record else {"kind": None},
        "binding": binding,
        "references": references,
        "warnings": _warnings(staging, backgrounds) + ([FAR_SIDE_HAS_NO_PICTURE] if far_side else []),
        **({"farSide": far_side} if far_side else {}),
        **({"error": error[:300]} if error else {}),
    }


def clip_trace(*, staging: dict[str, Any] | None, backgrounds: list[dict[str, Any]], set_kind: str | None,
               set_record: dict[str, Any] | None, binding: dict[str, Any] | None, references: dict[str, Any] | None,
               frame_mode: str | None, error: str | None = None) -> dict[str, Any]:
    """The clip's ``envTrace``: as the keyframe's, without a camera read of its own, with the frame mode."""
    return {
        "schema": SCHEMA,
        "staging": staging,
        "frameMode": frame_mode,
        "backgrounds": backgrounds,
        "set": {"kind": set_kind, **(set_record or {})} if set_kind or set_record else {"kind": None},
        "binding": binding,
        "references": references,
        "warnings": _warnings(staging, backgrounds),
        **({"error": error[:300]} if error else {}),
    }


def record_info(record: dict[str, Any] | None, pinned_ref: str | None) -> dict[str, Any] | None:
    """The place record a draw read: its version, who wrote it last, and whether it was read from the picture this
    direction pinned for the place (``readFromCurrent``; None when the record does not say what it was read from, as
    after a PD save)."""
    if not record:
        return None
    read_from = record.get("readFrom")
    return {"version": record.get("version"), "updatedBy": (record.get("updatedBy") or {}).get("by"),
            "readFromCurrent": None if not read_from or not pinned_ref else read_from == pinned_ref}


def background_entry(asset_id: str, source: dict[str, Any] | None, *, scene_place: str | None,
                     record_info: dict[str, Any] | None, picture: dict[str, Any]) -> dict[str, Any]:
    """One background of a draw: its doc, its place, the place record it read (``record_info``: version, who wrote it,
    whether it was read from the picture that is the master now) and the picture sent (``picture``)."""
    source = source or {}
    place = asset_id.split(":", 1)[1] if ":" in asset_id else asset_id
    return {"assetId": asset_id, "backgroundDocId": source.get("docId"), "place": place,
            "sceneLocationRef": scene_place, "placeRecord": record_info, "picture": picture}


# The steps that may change a background's picture, in the order the keyframe runs them.
DIRECTION_PIN, STATE_SHEET, APPROVED_PLACE, ZONE_VIEW, PLATE, MASTER_FALLBACK, KEYFRAME = (
    "direction_pin", "state_sheet", "approved_place", "zone_view", "plate", "master_fallback", "keyframe")


def state_locked(sources: dict[str, dict[str, Any]]) -> frozenset[str]:
    """The backgrounds an approved state sheet replaced (decision D7: no view or plate may replace them)."""
    return frozenset(a for a, s in (sources or {}).items()
                     if (s or {}).get("sheetType") == "background" and (s or {}).get("stateKey"))


class PictureTrail:
    """Which picture each background ends up with, and every picture it replaced on the way (R0.1/R0.4)."""

    def __init__(self, pinned: dict[str, dict[str, Any]]):
        self.steps: dict[str, list[dict[str, Any]]] = {
            a: [{"source": DIRECTION_PIN, "view": s.get("view"), "imageRef": s.get("imageRef")}]
            for a, s in (pinned or {}).items() if (s or {}).get("sheetType") == "background"
        }

    def step(self, name: str, sources: dict[str, dict[str, Any]], choice: dict[str, Any] | None = None) -> None:
        for asset_id, source in (sources or {}).items():
            if (source or {}).get("sheetType") != "background":
                continue
            trail = self.steps.setdefault(asset_id, [{"source": DIRECTION_PIN, "view": None, "imageRef": None}])
            if source.get("imageRef") == trail[-1]["imageRef"]:
                continue
            label = MASTER_FALLBACK if name == PLATE and ((choice or {}).get(asset_id) or {}).get("fallback") else name
            trail.append({"source": label, "view": source.get("view"), "imageRef": source.get("imageRef")})

    def picture(self, asset_id: str, choice_entry: dict[str, Any] | None = None) -> dict[str, Any]:
        """The picture sent: its source step, view, image, people check (``unchecked`` when the place step ran but
        found none), whether a stale plate was sent, the stale plates skipped, and the pictures it replaced."""
        trail = self.steps.get(asset_id) or [{"source": DIRECTION_PIN, "view": None, "imageRef": None}]
        last, entry = trail[-1], choice_entry or {}
        return {
            "source": last["source"], "view": last.get("view") or entry.get("view"), "imageRef": last.get("imageRef"),
            "peopleCheck": entry.get("people") or ("unchecked" if choice_entry is not None else None),
            "stale": bool(entry.get("staleSent")),
            "skippedStale": list(entry.get("stalePlates") or []),
            "replaced": [{"source": t["source"], "view": t.get("view")} for t in trail[1:-1]],
        }

"""C-05 (S3-309, S3-305): the approved room a keyframe or clip is drawn in, through one resolver seam (CD-36, option A).

``room_key_for(project_id, background)`` is **the seam**. As shipped it returns None, so every request is the one sent
before C-05 (``tests/test_rc4_render_c05_room_off.py``). When Stream B's K-4b lands, its body becomes the call to
``approved_room_for_background(...)``, which returns the K-4 read of the room bound to that background, marked with its
wall convention (``rc3_approved_room_text.usable``). ``background`` is ``{"assetId": "BG:…", **assetSources[assetId]}``.
Nothing here reads Background Bible bindings or the importer (option B, rejected).

Everything else here only asks the seam and passes the answer to the pure builder (``rc3_approved_room_text``). A read
that is refused, and a seam that raises, keep today's text and are recorded with a reason; the seam's None is recorded
nowhere.
"""

from __future__ import annotations

import logging
from typing import Any

from app.core import rc3_approved_room_text as room_text

logger = logging.getLogger(__name__)


async def room_key_for(project_id: str, background: dict[str, Any]) -> Any:
    """The seam (CD-36): the approved room for one background, as K-4b will read it. None until K-4b lands."""
    return None


async def approved_room_for(project_id: str, asset_id: str,
                            source: dict[str, Any] | None) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """``(room, None)`` for a usable approved room; ``(None, {"assetId", "refused"})`` for a refused read or a seam that
    raised; ``(None, None)`` when the seam has no room."""
    try:
        read = await room_key_for(project_id, {"assetId": asset_id, **(source or {})})
    except Exception:  # noqa: BLE001 - a room that cannot be read is not approved
        logger.warning(f"[RC4-ROOM] could not read the approved room of {asset_id}", exc_info=True)
        return None, {"assetId": asset_id, "refused": "read_failed"}
    if read is None:
        return None, None
    room, reason = room_text.usable(read)
    return (room, None) if room else (None, {"assetId": asset_id, "refused": reason})


def frame_background(place_records: dict[str, Any], sources: dict[str, dict[str, Any]],
                     asset_ids: list[str]) -> str | None:
    """The background whose room a keyframe describes: the one whose place record the SET block reads today (the
    first), else the frame's first background."""
    first = next(iter(place_records), None)
    if first:
        return first
    return next((a for a in asset_ids if (sources.get(a) or {}).get("sheetType") == "background"), None)


async def keyframe_room_text(
    project_id: str, place_records: dict[str, Any], sources: dict[str, dict[str, Any]], asset_ids: list[str],
    camera_shadow: dict[str, Any] | None, spec: dict[str, Any] | None,
) -> tuple[str | None, dict[str, Any] | None]:
    """``(text, record)``: the approved room's SET block and the frame doc's ``approvedRoom``
    (``{assetId, roomKey, version, set, faced, source, outside}``); ``(None, {"assetId", "refused"})`` for a refused
    read; ``(None, None)`` when there is no background or the seam has no room. ``sources`` are the direction's own
    asset sources (not the plates swapped in)."""
    asset_id = frame_background(place_records, sources, asset_ids)
    if not asset_id:
        return None, None
    room, refused = await approved_room_for(project_id, asset_id, sources.get(asset_id))
    if room is None:
        return None, refused
    block, how = room_text.approved_room_set(room, camera_shadow, spec, place_records.get(asset_id))
    return block, {"assetId": asset_id, "roomKey": room["roomKey"], "version": room["version"], **how}


async def clip_room_text(project_id: str, frame: dict[str, Any], sources: dict[str, dict[str, Any]],
                         shared: list[str], record: dict[str, Any] | None) -> tuple[str | None, dict[str, Any] | None]:
    """W-3 for an approved room: ``(text, room)`` where ``room`` is the clip's ``roomSet`` part
    (``{"set": "approved", faced, source, outside, "approved": <the keyframe's approvedRoom>}``), or
    ``(None, {"refused": reason})`` (the caller keeps today's text), or ``(None, None)`` when the keyframe used no
    approved room of a background this clip shares (the seam is then never asked)."""
    stored = frame.get("approvedRoom")
    if not isinstance(stored, dict) or not stored.get("roomKey") or stored.get("assetId") not in shared:
        return None, None
    room, refused = await approved_room_for(project_id, stored["assetId"], sources.get(stored["assetId"]))
    if room is None:
        return None, {"refused": (refused or {}).get("refused") or "no_room"}
    block, reason = room_text.clip_approved_set(room, frame, record)
    if not block:
        return None, {"refused": reason}
    return block, {"set": "approved", "faced": stored.get("faced"), "source": stored.get("source"),
                   "outside": stored.get("outside"), "approved": dict(stored)}

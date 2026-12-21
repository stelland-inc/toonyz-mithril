"""C-05 (S3-309, S3-305): the approved room a keyframe or clip is drawn in, through one resolver seam (CD-36, option A).

``room_key_for(project_id, background)`` is **the seam**: it asks Stream B's K-4b
(``app.services.rc4_room_background.approved_room_for_background``) for the room of one background and returns K-4b's
answer, the K-4 read marked with its wall convention (``rc3_approved_room_text.usable``), or None. ``background`` is
``{"assetId": "BG:…", **assetSources[assetId]}``; K-4b is given its asset id. Nothing here reads Background Bible
bindings or the importer (option B, rejected).

**The call site's own checks (K-4b review condition C-3, K4B-L4).** K-4b checks its switch and the series gate but not
the project opt-in, so the seam asks K-4b only for a project on the server's opt-in list (Question C,
``rc4_room_records_projects``: the same list the room page's routes use), never for a malformed project ID and never
for the frozen evidence project, whatever the list says; otherwise None, before anything is read. It never passes
``enabled``, so K-4b's store decides by the room-records switch (default off: None). It reads with ``production=True``:
only an approval made with a verified identity counts (open question OQ-3; any other approval means today's text).

**Output today.** The opt-in list is empty by default, the switch is off, and no record states the Bible-faced
convention yet (K-4b's K4B-Q1), so the seam answers None and every request is the one sent before C-05
(``tests/test_rc4_render_c05_room_off.py``). A None answer keeps today's text on every path.

Everything else here only asks the seam and passes the answer to the pure builder (``rc3_approved_room_text``). A read
that is refused, and a seam that raises, keep today's text and are recorded with a reason; the seam's None is recorded
nowhere.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from app.config import get_settings
from app.core import rc3_approved_room_text as room_text
from app.core.rc3_step3_access import EVERY_PROJECT
from app.services import rc4_room_background

logger = logging.getLogger(__name__)

# The frozen evidence project (P6): never read, whatever the opt-in list says. The room-record store's own set
# (``rc3_bible_room_store.FROZEN``), named here because no request builder imports the store (Stream B's guard,
# ``tests/test_rc3_bible_room_switch.py``); a test pins the two equal.
FROZEN_PROJECTS = frozenset({"IvPqLgt2BOLTYtxQHMAu"})
_PROJECT_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")  # the room page's own rule (``rc4_room_records._PROJECT_ID``)
# K-4's production reading: only an approval made with a verified identity counts (OQ-3).
PRODUCTION = True


def opted_in(project_id: Any) -> bool:
    """Question C at the call site: a well-formed project ID on the server's opt-in list (or any, when the list is
    ``*``, as for the Step 3 cards: ``rc3_step3_access``), never the frozen one."""
    if not isinstance(project_id, str) or not _PROJECT_ID.fullmatch(project_id) or project_id in FROZEN_PROJECTS:
        return False
    listed = {p.strip() for p in str(get_settings().rc4_room_records_projects or "").split(",")}
    return EVERY_PROJECT in listed or project_id in listed


async def room_key_for(project_id: str, background: dict[str, Any]) -> Any:
    """The seam (CD-36): K-4b's approved room for one background, or None. Only for an opted-in project (C-3)."""
    if not opted_in(project_id):
        return None
    from app.services.firestore import get_db  # the server's client, made when first asked, as the room page's is

    return await rc4_room_background.approved_room_for_background(
        get_db(), f"projects/{project_id}", (background or {}).get("assetId"), production=PRODUCTION)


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


# Every key of a frame doc's ``approvedRoom`` (review C05-R-M1): all are written on each draw that records one, a
# refusal's room fields as None, so a merge write (``upsert_frame`` is ``set(merge=True)``) never keeps another draw's room.
RECORD_KEYS = ("assetId", "roomKey", "version", "set", "faced", "source", "outside", "refused")
BUILD_FAILED = "build_failed"


def frame_record(found: dict[str, Any], image_key: str) -> dict[str, Any]:
    """The frame doc's ``approvedRoom`` for one draw: ``found`` (``keyframe_room_text``'s record) with every key of
    ``RECORD_KEYS`` and the draw's ``imageKey``. A clip continues the room only of the draw whose picture the frame
    holds now (``clip_room_text``)."""
    return {**dict.fromkeys(RECORD_KEYS), **found, "imageKey": image_key}


def _build_failed(asset_id: str | None) -> dict[str, Any]:
    """Review C05-R-L1: a fault in building the approved text (not in reading the room) keeps today's text too."""
    logger.warning(f"[RC4-ROOM] the approved room text of {asset_id} could not be built", exc_info=True)
    return {"assetId": asset_id, "refused": BUILD_FAILED}


async def keyframe_room_text(
    project_id: str, place_records: dict[str, Any], sources: dict[str, dict[str, Any]], asset_ids: list[str],
    camera_shadow: dict[str, Any] | None, spec: dict[str, Any] | None,
) -> tuple[str | None, dict[str, Any] | None]:
    """``(text, record)``: the approved room's SET block and its record (``{assetId, roomKey, version, set, faced,
    source, outside}``, made the frame doc's ``approvedRoom`` by ``frame_record``); ``(None, {"assetId", "refused"})``
    for a refused read or a fault in building the text; ``(None, None)`` when there is no background or the seam has
    no room. ``sources`` are the direction's own asset sources (not the plates swapped in). Never raises."""
    try:
        asset_id = frame_background(place_records, sources, asset_ids)
    except Exception:  # noqa: BLE001 - a malformed source keeps today's text
        return None, _build_failed(None)
    if not asset_id:
        return None, None
    room, refused = await approved_room_for(project_id, asset_id, sources.get(asset_id))
    if room is None:
        return None, refused
    try:
        block, how = room_text.approved_room_set(room, camera_shadow, spec, place_records.get(asset_id))
    except Exception:  # noqa: BLE001 - a malformed camera record or shot spec keeps today's text
        return None, _build_failed(asset_id)
    return block, {"assetId": asset_id, "roomKey": room["roomKey"], "version": room["version"], **how}


async def clip_room_text(project_id: str, frame: dict[str, Any], sources: dict[str, dict[str, Any]],
                         shared: list[str], record: dict[str, Any] | None) -> tuple[str | None, dict[str, Any] | None]:
    """W-3 for an approved room: ``(text, room)`` where ``room`` is the clip's ``roomSet`` part
    (``{"set": "approved", faced, source, outside, "approved": <the keyframe's approvedRoom>}``), or
    ``(None, {"refused": reason})`` (the caller keeps today's text), or ``(None, None)`` when the picture the frame
    holds now was not drawn in an approved room of a background this clip shares: the record names no room, records a
    refusal, or belongs to another draw (its ``imageKey`` is not the frame's). The seam is then never asked."""
    stored = frame.get("approvedRoom")
    if (not isinstance(stored, dict) or not stored.get("roomKey") or stored.get("refused")
            or not frame.get("imageKey") or stored.get("imageKey") != frame.get("imageKey")
            or stored.get("assetId") not in shared):
        return None, None
    room, refused = await approved_room_for(project_id, stored["assetId"], sources.get(stored["assetId"]))
    if room is None:
        return None, {"refused": (refused or {}).get("refused") or "no_room"}
    try:
        block, reason = room_text.clip_approved_set(room, frame, record)
    except Exception:  # noqa: BLE001 - a malformed frame doc keeps today's text
        return None, {"refused": _build_failed(stored["assetId"])["refused"]}
    if not block:
        return None, {"refused": reason}
    return block, {"set": "approved", "faced": stored.get("faced"), "source": stored.get("source"),
                   "outside": stored.get("outside"), "approved": dict(stored)}

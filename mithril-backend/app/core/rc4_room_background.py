"""K-4b (CD-36): the approved room record a scene background maps to. Pure: no I/O, wired into no request.

Contract K-4 gives "the approved room version for a background"; ``rc3_bible_room_records.approved_room`` reads one
room by its key. This module answers which room, if any, a background is, from the room records alone (CD-36 option
A; option B, reading the Background Bible's bindings or the importer's privates at render time, was rejected):

- **The key.** A background reaches the render path as the asset id ``BG:<locationRef>``. Its location ref is matched,
  exactly, against the ``placeIds`` of each record's **approved** version. A pending version, the background's
  document id and any words are never matched.
- **One room or none.** Two records naming the same place is ``AMBIGUOUS``; a record whose seal fails, or that is not
  stored under its own key, makes every background of the project unanswerable (``BROKEN_RECORD``): what it names
  cannot be known. Each refusal reads as not approved, so today's room text is used.
- **The wall convention** (CD-36). The render path's walls are the Background Bible's: N is the wall the background's
  master picture faces (``rc3_environments.WALL_TO_COMPASS``: far N, left W, right E, behind S), the frame the camera
  solver's faced wall is in. A room record's walls are the room's own labels (D8; ``rc3_bible_room_records``), and a
  ``rc4.room_record.v1`` record states no convention, so it reads as ``room_labels`` and is **not approved** for a
  background (fail closed). How a record comes to state the Bible-faced convention is open (K4B-Q1); this reader is the
  one place that changes then.
- **Production** counts only an approval made with a verified identity (AR-a conditions 3 and 4), as K-4 does. A room
  approved before identity was verified still counts as a candidate, so it never hides behind another room.
- **Never raises** (review M-1). A stored shape the K-4 read does not expect (written outside the store) is
  ``BROKEN_RECORD`` for that record, like a failed seal; an approval that is not a record is not verified.

``room_for_background`` returns the diagnosis (``state``, ``why``, ``room``, ``candidates``); the store-facing caller is
``app.services.rc4_room_background``.
"""

from __future__ import annotations

import copy
from collections.abc import Iterable, Mapping
from typing import Any

from app.core import rc3_bible_room_records as rooms

RESULT_SCHEMA = "rc4.room_for_background.v1"
BACKGROUND_PREFIX = "BG:"
# The render path's asset kinds (``rc3_direction``: BG, CHAR, ITEM). A location ref never starts with one of them, so
# ``BG:CHAR:x`` and ``BG:BG:x`` are refused rather than read as the refs ``CHAR:x`` and ``BG:x``.
KIND_PREFIXES = ("BG:", "CHAR:", "ITEM:")

BIBLE_FACED = "bible_faced"  # N is the wall the background's master picture faces (WALL_TO_COMPASS)
ROOM_LABELS = "room_labels"  # N, E, S, W are the room's own labels (D8), with no stated tie to the Bible's walls
UNKNOWN_CONVENTION = "unknown"

APPROVED, NOT_APPROVED = "approved", "not_approved"

# Why a background has no approved room. Every one of them means today's room text is used.
ROOM_RECORDS_OFF = "ROOM_RECORDS_OFF"
NOT_A_BACKGROUND = "NOT_A_BACKGROUND"
SERIES_GATE_CLOSED = "SERIES_GATE_CLOSED"
ROOT = "ROOT"
READ_FAILED = "READ_FAILED"
TOO_MANY = "TOO_MANY"
BROKEN_RECORD = "BROKEN_RECORD"
NO_ROOM = "NO_ROOM"
AMBIGUOUS = "AMBIGUOUS"
BEFORE_VERIFIED = "BEFORE_VERIFIED"
WALL_CONVENTION = "WALL_CONVENTION"


def background_ref(background: Any) -> str | None:
    """The location ref of a background: ``BG:<ref>`` or the bare ``<ref>``. None for anything else: another kind's
    asset id (``CHAR:…``, ``ITEM:…``), a bare ref with a colon, and a ``BG:`` ref that itself starts with a kind
    prefix (``BG:CHAR:x``, ``BG:BG:x``). After ``BG:`` a ref may hold a colon (``_PLACE_ID`` allows it)."""
    if not isinstance(background, str):
        return None
    if background.startswith(BACKGROUND_PREFIX):
        ref = background[len(BACKGROUND_PREFIX):]
        if ref.startswith(KIND_PREFIXES):
            return None
    elif ":" in background:
        return None
    else:
        ref = background
    return ref if rooms._PLACE_ID.fullmatch(ref) else None


def wall_convention(read: Mapping[str, Any]) -> str:
    """The wall convention of an approved K-4 read. A ``rc4.room_record.v1`` record states none: its walls are the
    room's own labels. Any other read is of no known convention."""
    if read.get("schema") == rooms.READ_SCHEMA and read.get("kind") == "rc4.room_record":
        return ROOM_LABELS
    return UNKNOWN_CONVENTION


def result(ref: str | None, why: str | None, *, room: dict[str, Any] | None = None,
           candidates: Iterable[str] = ()) -> dict[str, Any]:
    """The answer for one background: approved with its room, or not approved and why."""
    return {"schema": RESULT_SCHEMA, "background": ref, "state": APPROVED if room is not None else NOT_APPROVED,
            "why": why, "room": room, "candidates": list(candidates)}


def room_for_background(histories: Mapping[str, Any], background: Any, *, root: str,
                        production: bool) -> dict[str, Any]:
    """The approved room ``background`` maps to among ``histories`` (``{roomKey: stored history}``, every record of
    the project, as read), or why there is none. The histories are left unchanged."""
    ref = background_ref(background)
    if ref is None:
        return result(None, NOT_A_BACKGROUND)
    if not isinstance(root, str) or not root.startswith("projects/"):
        return result(ref, SERIES_GATE_CLOSED if isinstance(root, str) and root.startswith("series/") else ROOT)
    candidates: list[tuple[str, dict[str, Any]]] = []
    for key in sorted(histories):
        try:
            read = rooms.approved_room(histories[key], root=root, production=False)
        except Exception:  # a shape ``history_errors`` does not expect (review I-1): what it names cannot be known
            return result(ref, BROKEN_RECORD, candidates=[key])
        if read["state"] == "broken" or (read.get("roomKey") is not None and read["roomKey"] != key):
            return result(ref, BROKEN_RECORD, candidates=[key])
        if read["state"] == APPROVED and ref in read["placeIds"]:
            candidates.append((key, read))
    keys = [key for key, _ in candidates]
    if not candidates:
        return result(ref, NO_ROOM)
    if len(candidates) > 1:
        return result(ref, AMBIGUOUS, candidates=keys)
    read = candidates[0][1]
    approval = read.get("approval")
    if production and not (isinstance(approval, Mapping) and approval.get("identity") == rooms.VERIFIED):
        return result(ref, BEFORE_VERIFIED, candidates=keys)
    convention = wall_convention(read)
    if convention != BIBLE_FACED:
        return result(ref, WALL_CONVENTION, candidates=keys)
    return result(ref, None, room={**copy.deepcopy(read), "wallConvention": convention, "background": ref},
                  candidates=keys)

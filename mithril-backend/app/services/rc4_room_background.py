"""K-4b (CD-36): the approved room a scene background maps to, read from the room-record store. Read-only.

Behind the room-records switch (default off), read only through ``RoomRecordStore.enabled``: off, nothing is read
and every background has no approved room, so today's room text is used. On, every record under ``projects/{p}/roomRecords`` is
read (its head, versions and decisions, as ``RoomRecordStore.history`` reads them) and
``app.core.rc4_room_background.room_for_background`` picks the one room, or none. Nothing is ever written: no
transaction, no set, no create. Wired into no request; Stream C's C-05 resolver seam ``room_key_for`` calls
``approved_room_for_background`` once its own switch allows (CD-36).

Every refusal is an answer, never an exception: a render keeps today's text when the lookup cannot answer.
"""

from __future__ import annotations

import logging
from typing import Any

from app.core import rc3_bible_room_records as rooms
from app.core import rc4_room_background as lookup
from app.services import rc3_bible_room_store as store

logger = logging.getLogger(__name__)

# More records than this in one project is not a project the lookup reads record by record: it answers not approved.
MAX_RECORDS = 200


async def lookup_room_for_background(db: Any, root: str, background: Any, *, production: bool,
                                     enabled: bool | None = None) -> dict[str, Any]:
    """The diagnosis for one background: ``{"schema": "rc4.room_for_background.v1", "background", "state":
    "approved"|"not_approved", "why", "room", "candidates"}``. ``production`` counts only verified approvals."""
    if not store.RoomRecordStore(db, enabled=enabled).enabled:
        return lookup.result(None, lookup.ROOM_RECORDS_OFF)
    ref = lookup.background_ref(background)
    if ref is None:
        return lookup.result(None, lookup.NOT_A_BACKGROUND)
    try:
        root = store.require_root(root)
    except store.RoomStoreRefused as err:
        return lookup.result(ref, lookup.SERIES_GATE_CLOSED if err.code == "SERIES_GATE_CLOSED" else lookup.ROOT)
    reader = store.RoomRecordStore(db, enabled=True)
    histories: dict[str, Any] = {}
    try:
        keys = [snap.id async for snap in db.collection(f"{root}/{store.COLLECTION}").stream()]
        if len(keys) > MAX_RECORDS:
            return lookup.result(ref, lookup.TOO_MANY)
        for key in keys:
            if not rooms._ROOM_KEY.fullmatch(key):
                return lookup.result(ref, lookup.BROKEN_RECORD, candidates=[key])
            histories[key] = await reader.history(root, key)
    except Exception:  # a render keeps today's text; the cause goes to the log
        logger.warning("[RC4-ROOMS] the room records of %s could not be read for a background", root, exc_info=True)
        return lookup.result(ref, lookup.READ_FAILED)
    return lookup.room_for_background(histories, ref, root=root, production=production)


async def approved_room_for_background(db: Any, root: str, background: Any, *, production: bool,
                                       enabled: bool | None = None) -> dict[str, Any] | None:
    """K-4b: the approved room ``background`` (``BG:<locationRef>`` or the bare ref) maps to in ``root``
    (``projects/{p}``), as the K-4 read of ``rc3_bible_room_records.approved_room`` with ``wallConvention`` and
    ``background`` added; None when there is none (today's room text is used)."""
    found = await lookup_room_for_background(db, root, background, production=production, enabled=enabled)
    return found["room"]

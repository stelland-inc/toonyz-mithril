"""Step 4 blocking: the one read the blocking view needs beside the direction, the Background Bible's rooms (read only)."""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)


async def bible_rooms(runs: Any, project_id: str) -> dict[str, dict[str, Any]]:
    """The Bible's rooms by place, for their walls. Fail-open: a room that cannot be read leaves the layout saying so
    (``ROOM_NOT_READ``), never guessed."""
    try:
        from app.services.firestore import get_db
        from app.services.rc3_background_bible import BibleStore

        series_id = ((await runs.get_project(project_id)) or {}).get("seriesId")
        return await BibleStore(get_db()).rooms_by_place(f"series/{series_id}" if series_id else f"projects/{project_id}")
    except Exception:
        logger.warning(f"[RC3-BLOCKING] could not read the Background Bible of {project_id}", exc_info=True)
        return {}

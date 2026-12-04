"""Step 4 blocking: the one read the blocking view needs beside the direction, the Background Bible's rooms (read only)."""

from __future__ import annotations

import logging
from typing import Any

from app.core.series_link import SeriesLinkChanged, match_checked_series

logger = logging.getLogger(__name__)


async def bible_rooms(runs: Any, project_id: str) -> dict[str, dict[str, Any]]:
    """The Bible's rooms by place, for their walls. Fail-open: a room that cannot be read leaves the layout saying so
    (``ROOM_NOT_READ``), never guessed. A series link that is not the one the route checked (P0C-SW-1) is refused, never
    read as no rooms: ``SeriesLinkChanged`` goes to the route, which answers it with the series' shared 403."""
    try:
        from app.services.firestore import get_db
        from app.services.rc3_background_bible import BibleStore

        series_id = ((await runs.get_project(project_id)) or {}).get("seriesId")
        match_checked_series(project_id, series_id)  # Phase 0 P0-4i (SR-30), P0C-SW-1: the series the route checked
        return await BibleStore(get_db()).rooms_by_place(f"series/{series_id}" if series_id else f"projects/{project_id}")
    except SeriesLinkChanged:
        raise
    except Exception:
        logger.warning(f"[RC3-BLOCKING] could not read the Background Bible of {project_id}", exc_info=True)
        return {}

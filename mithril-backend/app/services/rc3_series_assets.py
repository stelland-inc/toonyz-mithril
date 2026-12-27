"""Audit P2.5 (SER-05, VIS-22): the series visual library behind ``/rc3-series-assets``."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

from app.config import get_settings
from app.core import rc3_series_assets
from app.services.firestore import get_rc3_run_service


async def _sheets(runs: Any, project_id: str) -> dict[str, list[dict[str, Any]]]:
    characters, items, places = await asyncio.gather(
        runs.list_character_props(project_id), runs.list_object_props(project_id), runs.list_backgrounds(project_id)
    )
    return {"characters": characters, "items": items, "places": places}


async def view(project_id: str) -> tuple[dict[str, Any], dict[str, dict[str, list[dict[str, Any]]]]] | None:
    """``({seriesId, offers, join}, sheets by project)``, or None when the project has no series."""
    runs = get_rc3_run_service()
    index = await runs.entity_index(project_id)
    if not index:
        return None
    projects = list(index.get("projects") or [])
    if project_id not in projects:
        projects.append(project_id)
    found = await asyncio.gather(*(_sheets(runs, p) for p in projects))
    sheets = dict(zip(projects, found, strict=True))
    current = {"seriesId": index.get("seriesId"), **rc3_series_assets.offers(project_id, index, sheets)}
    if get_settings().rc3_series_canon_enabled:
        # Audit P3.2: a master's identity sheet for an ID no episode drew. An ID an episode drew at another age (a
        # reference) gets none: the master's age is unknown, and the batch draws it from that episode's sheet.
        current["offers"] += await _canon_offers(
            project_id, index.get("seriesId"), sheets, current["offers"] + current["references"]
        )
    return current, sheets


async def _canon_offers(
    project_id: str, series_id: str | None, sheets: dict[str, Any], offered: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """``offered``: the episode offers and references; their IDs get no master sheet."""
    from app.core import rc3_canon, rc3_script
    from app.services.firestore import get_id_converter_service
    from app.workers.handlers.rc3_voices import load_masters

    masters = await load_masters(series_id)
    if not masters:
        return []
    glossary = ((await get_id_converter_service().get_data(project_id)) or {}).get("glossary") or []
    drawn = set(rc3_series_assets.sheet_index(sheets.get(project_id) or {})) | {o["entityId"] for o in offered}
    return rc3_canon.sheet_offers(masters, rc3_script.glossary_entries(glossary), drawn)


async def use(project_id: str, entity_id: str, from_project_id: str, doc_id: str, by: str) -> dict[str, Any] | None:
    """Copy the offered sheet into this project. None when no such offer stands (recomputed here)."""
    found = await view(project_id)
    if not found:
        return None
    current, sheets = found
    offer = next(
        (o for o in current["offers"]
         if o["entityId"] == entity_id and o["fromProjectId"] == from_project_id and o["docId"] == doc_id),
        None,
    )
    if not offer:
        return None
    if offer.get("source") == "canon":
        data = rc3_series_assets.canon_fields(offer, by, datetime.now(UTC).isoformat())
        entry = rc3_series_assets.own_entry(sheets.get(project_id) or {}, offer)
        new_id = await get_rc3_run_service().create_sheet_copy(project_id, offer["kind"], data, entry)
        return {**offer, "newDocId": new_id}
    pool = sheets.get(from_project_id) or {}
    docs = pool.get("places" if offer["kind"] == rc3_series_assets.PLACE else
                    "items" if offer["kind"] == rc3_series_assets.ITEM else "characters") or []
    source = next((d for d in docs if d.get("id") == doc_id), None)
    if not source:
        return None
    data = rc3_series_assets.copy_fields(offer, source, by, datetime.now(UTC).isoformat())
    entry = rc3_series_assets.own_entry(sheets.get(project_id) or {}, offer)
    new_id = await get_rc3_run_service().create_sheet_copy(project_id, offer["kind"], data, entry)
    return {**offer, "newDocId": new_id}

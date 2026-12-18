"""G1a (``app.core.rc4_cast_gate``): the reads behind the people-only check, called only while ``enabled()``. Store reads
only, nothing is paid for; what cannot be read holds the shots with people in them."""

from __future__ import annotations

import logging
from typing import Any

from app.config import get_settings
from app.core import rc3_shot_spec
from app.core import rc4_cast_gate as core
from app.core import rc4_fact_gate as gate
from app.services import rc4_fact_gate as gate_service

logger = logging.getLogger(__name__)


def enabled() -> bool:
    """The people-only check runs: its switch is on, and the whole fact gate, which checks people too, is not."""
    settings = get_settings()
    return bool(settings.rc4_cast_gate_enabled and not settings.rc4_fact_gate_enabled)


async def _read(runs: Any, project_id: str, run_id: str, sources: dict[str, Any], asset_ids: list[str]) -> dict[str, Any]:
    built, refused = await gate_service.package(runs, project_id, run_id)
    if built is None or not asset_ids:
        return {"package": built, "refused": refused, "sources": sources}
    docs = {p.get("id"): p for p in await runs.list_character_props(project_id) or []}
    sheets = {a: docs.get((sources.get(a) or {}).get("docId")) or {} for a in asset_ids}
    pins = (await gate_service.pins_for(project_id, built, [{"assetId": a, "kind": "sheet"} for a in asset_ids])
            if get_settings().rc4_picture_pins_enabled else None)
    return {"package": built, "refused": refused, "sources": sources, "sheets": sheets, "pins": pins}


def _spec(direction_doc: dict[str, Any], shot_id: str) -> dict[str, Any] | None:
    try:
        return rc3_shot_spec.build(direction_doc, shot_id, set())
    except Exception:  # noqa: BLE001 - no staged scene to read: the outfits are not compared
        return None


async def shots(runs: Any, project_id: str, run_id: str, direction_doc: dict[str, Any], sources: dict[str, Any],
                frames: dict[str, dict[str, Any]] | None, shot_ids: list[str]) -> dict[str, dict[str, Any]]:
    """``{shot_id: record}``; ``frames`` by shot once 05 has written them. Never raises: a check that fails holds."""
    try:
        by_shot = {s: core.people(direction_doc, s, (frames or {}).get(s)) for s in shot_ids}
        read = await _read(runs, project_id, run_id, sources, list(dict.fromkeys(a for p in by_shot.values() for a in p)))
        return {s: core.check_cast(direction_doc, s, **read, frame=(frames or {}).get(s), spec=_spec(direction_doc, s))
                for s in shot_ids}
    except Exception:  # noqa: BLE001 - fail closed: what cannot be checked is not drawn
        logger.warning(f"[RC4-CAST-GATE] the people of run {run_id} could not be checked; every shot is held",
                       exc_info=True)
        failed = gate._finding(gate.SOURCE_UNAVAILABLE, "step3", gate.GATE_FAILED,
                               "The character cards could not be checked, so nobody here is shown approved. Try again.")
        empty = {"schema": core.SCHEMA, "findings": [], "versions": {}}
        return {s: gate.with_findings({**empty, "shotId": s}, [failed]) for s in shot_ids}

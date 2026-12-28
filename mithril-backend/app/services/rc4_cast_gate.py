"""G1a (``app.core.rc4_cast_gate``): the reads behind the people-only check, called only while ``enabled()``. Store reads
only, nothing is paid for; what cannot be read holds the shots with people in them."""

from __future__ import annotations

import logging
from typing import Any

from app.config import get_settings
from app.core import (
    rc3_camera_side,
    rc3_frame_prompt,
    rc3_prompt_sources,
    rc3_script,
    rc3_shot_spec,
    rc3_step4_words,
    rc3_world_model,
    rc4_approved_picture,
    rc4_frame_words,
    rc4_shot_agreement,
)
from app.core import rc4_cast_gate as core
from app.core import rc4_fact_gate as gate
from app.services import rc3_world_model as world_service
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


async def _places(runs: Any, project_id: str, direction_doc: dict[str, Any], frames: dict[str, dict[str, Any]] | None,
                  shot_ids: list[str]) -> dict[str, dict[str, Any] | None]:
    """The planned place record behind each background of the shots; a place measured the older way has no card to approve."""
    ids = dict.fromkeys(a for s in shot_ids for a in ((frames or {}).get(s) or gate._shot(direction_doc, s)).get("asset_ids") or []
                        if isinstance(a, str) and a.startswith(core.PLACE))
    out: dict[str, dict[str, Any] | None] = {}
    for asset_id in ids if get_settings().rc3_place_plan_enabled else []:
        record = await runs.get_world_record(project_id, asset_id)
        out[asset_id] = await world_service.with_cast(project_id, record) if record and rc3_world_model.planned(record) else None
    return out


async def prompt_sources(runs: Any, project_id: str, run_id: str, direction_doc: dict[str, Any],
                         storyboard_doc: dict[str, Any] | None, frames: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """``{shot_id: where its request comes from}`` (``rc3_prompt_sources``), as things stand now. Empty with the switch off,
    and when it cannot be read: it is shown, it decides nothing. Reads only."""
    if not (enabled() and get_settings().rc4_source_approvals_enabled):
        return {}
    try:
        if rc4_shot_agreement.enabled(get_settings()):
            direction_doc = rc4_shot_agreement.loaded(direction_doc, storyboard_doc, rc3_script.entity_names(
                (await runs.get_run(project_id, run_id) or {}).get("storyPack") or {}),
                approved=rc4_approved_picture.enabled(get_settings())) or direction_doc
        if get_settings().rc3_place_plan_enabled:
            direction_doc = rc3_camera_side.with_stands(direction_doc) or direction_doc
        frames = _frames(direction_doc, frames) or {}
        built, _refused = await gate_service.package(runs, project_id, run_id)
        places = await _places(runs, project_id, direction_doc, frames, list(frames))
        return {s: rc3_prompt_sources.of_shot(direction_doc, s, package=built, places=places, frame=frame,
                                              spec=_spec(direction_doc, s),
                                              own=[] if rc4_frame_words.shown(storyboard_doc)
                                              and rc4_shot_agreement.enabled(get_settings())
                                              else rc3_frame_prompt.own_words(storyboard_doc, frame))
                for s, frame in frames.items()}
    except Exception:  # noqa: BLE001 - the page shows no sources; the hold above is what protects a draw
        logger.warning(f"[RC4-CAST-GATE] the sources of run {run_id} could not be listed", exc_info=True)
        return {}


def _frames(direction_doc: dict[str, Any], frames: dict[str, dict[str, Any]] | None) -> dict[str, dict[str, Any]] | None:
    """The storyboard's frames with everybody and everything the Direction puts in them, as the keyframe's request has them."""
    if not frames or not get_settings().rc3_place_plan_enabled:
        return frames
    return {s: rc3_step4_words.as_directed(direction_doc, {**f, "shot_id": s}) for s, f in frames.items()}


def _spec(direction_doc: dict[str, Any], shot_id: str) -> dict[str, Any] | None:
    try:
        spec = rc3_shot_spec.build(direction_doc, shot_id, set())
        return rc3_step4_words.directed_spec(direction_doc, shot_id, spec) if get_settings().rc3_place_plan_enabled else spec
    except Exception:  # noqa: BLE001 - no staged scene to read: the outfits are not compared
        return None


async def shots(runs: Any, project_id: str, run_id: str, direction_doc: dict[str, Any], sources: dict[str, Any],
                frames: dict[str, dict[str, Any]] | None, shot_ids: list[str]) -> dict[str, dict[str, Any]]:
    """``{shot_id: record}``; ``frames`` by shot once 05 has written them. Never raises: a check that fails holds."""
    try:
        frames = _frames(direction_doc, frames)
        by_shot = {s: core.people(direction_doc, s, (frames or {}).get(s)) for s in shot_ids}
        read = await _read(runs, project_id, run_id, sources, list(dict.fromkeys(a for p in by_shot.values() for a in p)))
        checked = {s: core.check_cast(direction_doc, s, **read, frame=(frames or {}).get(s), spec=_spec(direction_doc, s))
                   for s in shot_ids}
        if not get_settings().rc4_source_approvals_enabled:
            return checked
        places = await _places(runs, project_id, direction_doc, frames, shot_ids)
        return {s: gate.with_findings(checked[s], core.check_sources(
            direction_doc, s, package=read["package"], places=places, frame=(frames or {}).get(s),
            spec=_spec(direction_doc, s))) for s in shot_ids}
    except Exception:  # noqa: BLE001 - fail closed: what cannot be checked is not drawn
        logger.warning(f"[RC4-CAST-GATE] the people of run {run_id} could not be checked; every shot is held",
                       exc_info=True)
        failed = gate._finding(gate.SOURCE_UNAVAILABLE, "step3", gate.GATE_FAILED,
                               "The character cards could not be checked, so nobody here is shown approved. Try again.")
        empty = {"schema": core.SCHEMA, "findings": [], "versions": {}}
        return {s: gate.with_findings({**empty, "shotId": s}, [failed]) for s in shot_ids}

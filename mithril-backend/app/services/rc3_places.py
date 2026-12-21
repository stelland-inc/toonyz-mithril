"""Place records, people checks and plate choice (audit P1.4, RC-04).

Each read is one structured vision call (Gemini Flash), booked on the credits ledger like every RC3
call. People checks are cached by the image they read, in ``projects/{p}/rc3PeopleChecks``, and the
place record is stored per background in ``projects/{p}/rc3Places``. Everything fails open: no
record or no check leaves the frame as the word-matched view would draw it.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from typing import Any

from app.core import rc3_places, rc3_video, rc3_visual_qa, rc3_zone_views

logger = logging.getLogger(__name__)


async def _vision(job: Any, project_id: str, template: Any, stage: str, file_name: str, payload: dict[str, Any],
                  schema: dict[str, Any], validator: Any, image: bytes) -> dict[str, Any] | None:
    from app.config import get_settings
    from app.core.model_routing import route_for_call
    from app.providers.llm import get_llm_provider
    from app.workers.handlers.rc3_calls import CallRecorder, call_stage

    settings = get_settings()
    # 12-17: task visual_qa_location (Terra on OpenAI; today's rc3_visual_qa_model on Gemini).
    route = route_for_call("visual_qa_location", "gemini", settings.rc3_visual_qa_model)
    api_key = settings.gemini_api_key or ""
    if route.provider == "gemini" and not api_key:
        return None

    async def keep(_: dict[str, Any]) -> None:
        return None

    try:
        return await call_stage(
            CallRecorder(f"rc3/{project_id}/places", keep, job=job),
            provider=get_llm_provider(route.provider), provider_id=route.provider, model=route.model, task=route.task,
            api_key=api_key, template=template, stage=stage, schema_name=stage, file_name=file_name,
            payload=payload, schema=schema, validator=validator, media=[(image, rc3_visual_qa.image_mime(image))],
        )
    except Exception as exc:
        logger.warning(f"[RC3-PLACES] {stage} failed: {exc}")
        return None


async def people_check(
    runs: Any, job: Any, project_id: str, image_ref: str, image: bytes | None = None, *, check_now: bool = True,
    record: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """VIS-02: who is drawn in one background or plate image, and (with the place ``record``) any fixed
    element drawn more often than the place has it. Cached; one paid call when ``check_now``."""
    from app.prompts.rc3_place_read import ACTIVE_RC3_PEOPLE_CHECK_PROMPT
    from app.services.s3 import download_image

    key = rc3_places.people_key(image_ref, record)
    try:
        cached = await runs.get_people_check(project_id, key)
    except Exception:
        logger.warning(f"[RC3-PLACES] could not read the people checks of {project_id}", exc_info=True)
        cached = None
    if cached or not check_now:
        return cached
    try:
        image = image if image is not None else await download_image(image_ref)
    except Exception:
        return None
    reply = await _vision(job, project_id, ACTIVE_RC3_PEOPLE_CHECK_PROMPT, "rc3_people_check", f"{key}.json",
                          {"elements": rc3_places.element_names(record)},
                          rc3_places.people_schema(), rc3_places.people_errors, image)
    if reply is None:
        return None
    result = {**rc3_places.people_result(reply, record), "imageRef": image_ref,
              "promptVersion": ACTIVE_RC3_PEOPLE_CHECK_PROMPT.version}
    try:
        await runs.set_people_check(project_id, key, result)
    except Exception:
        logger.warning(f"[RC3-PLACES] could not cache a people check of {project_id}", exc_info=True)
    return result


async def doubles_only_images(runs: Any, project_id: str, frames: Iterable[Any]) -> frozenset[str]:
    """#1120 D16: of the background images these frames were sent with a failed people check, those whose cached checks
    all found no people (they failed on doubled items alone). An image with no check, or any check with people, is
    left out, and so is everything when the checks cannot be read: missing evidence keeps the reason. No read while the
    warn gate is off or nothing failed."""
    if not rc3_video._warn_gate():
        return frozenset()
    refs: dict[str, None] = {}
    for frame in frames:
        trace = frame.get("envTrace") if isinstance(frame, dict) else None
        for background in (trace.get("backgrounds") or []) if isinstance(trace, dict) else []:
            picture = background.get("picture") if isinstance(background, dict) else None
            if isinstance(picture, dict) and picture.get("peopleCheck") == rc3_places.FAIL and picture.get("imageRef"):
                refs[str(picture["imageRef"])] = None
    if not refs:
        return frozenset()
    try:
        checks = await runs.people_checks_by_image(project_id, list(refs))
    except Exception:
        logger.warning(f"[RC3-PLACES] could not read the people checks of {project_id}", exc_info=True)
        return frozenset()
    return frozenset(
        ref for ref in refs
        if checks.get(ref) and all(check.get("people") == 0 for check in checks[ref])
    )


async def read_record(runs: Any, job: Any, project_id: str, background: dict[str, Any]) -> dict[str, Any] | None:
    """The place record read from the background's medium image (one paid call), not yet stored."""
    from app.prompts.rc3_place_read import ACTIVE_RC3_PLACE_RECORD_PROMPT
    from app.services.s3 import download_image

    medium = rc3_zone_views.medium_angle(background)
    if not medium:
        return None
    try:
        image = await download_image(medium["imageRef"])
    except Exception:
        return None
    reply = await _vision(
        job, project_id, ACTIVE_RC3_PLACE_RECORD_PROMPT, "rc3_place_record", f"{background.get('id')}.json",
        {"name": str(background.get("name") or ""), "notes": str(background.get("description") or "")},
        rc3_places.record_schema(), rc3_places.record_errors, image,
    )
    if reply is None:
        return None
    record, _ = rc3_places.clean_record(reply)
    return {**record, "readFrom": medium["imageRef"], "promptVersion": ACTIVE_RC3_PLACE_RECORD_PROMPT.version}


async def place_sources(
    runs: Any, job: Any, project_id: str, sources: dict[str, dict[str, Any]], spec: dict[str, Any] | None,
    asset_ids: list[str] | None = None, integrity: bool = False, locked: frozenset[str] | set[str] = frozenset(),
) -> tuple[dict[str, dict[str, Any]], dict[str, Any], dict[str, dict[str, Any]]]:
    """``(sources, choice, records)``: each background swapped to the plate facing the wall the camera
    faces, when its place has a record and such a plate. ``choice`` says what was picked and why, per
    background asset, with the people check of the image sent. ``records`` is keyed by asset id.

    ``asset_ids``: only the frame's own backgrounds (sandbox QA 2026-11-15: a meadow shot was given
    the apartment's SET because every background of the direction was looked at)."""
    out = dict(sources)
    choice: dict[str, Any] = {}
    records: dict[str, dict[str, Any]] = {}
    wanted = set(asset_ids) if asset_ids is not None else None
    warn = rc3_video._warn_gate()
    for asset_id, source in sources.items():
        if source.get("sheetType") != "background" or not source.get("docId"):
            continue
        if wanted is not None and asset_id not in wanted:
            continue
        try:
            record = await runs.get_place_record(project_id, source["docId"])
            background = await runs.get_background(project_id, source["docId"])
        except Exception:
            logger.warning(f"[RC3-PLACES] could not read the place of {asset_id}", exc_info=True)
            continue
        if record:
            records[asset_id] = record
        wall = rc3_places.faced_wall(spec, record)
        views = rc3_zone_views.pd_views(background)
        state_locked = asset_id in locked  # R0.4 (D7): an active state sheet is never replaced by a plate
        plate = None if state_locked else rc3_places.pick_plate(views, wall, skip_stale=integrity)
        entry: dict[str, Any] = {"wall": wall, "view": source.get("view") or rc3_zone_views.MEDIUM, "reason": "words"}
        stale = rc3_places.stale_plates(views, wall)
        if stale:
            # R0.4: plates drawn from an earlier master; skipped with integrity on, else only recorded.
            entry["stalePlates"] = stale
        if state_locked:
            entry["reason"] = "state_sheet"
        elif plate:
            out[asset_id] = {**source, "imageRef": plate["imageRef"], "view": plate["name"]}
            entry.update(view=plate["name"], reason="faces_wall")
            if plate.get("stale"):
                entry["staleSent"] = True
        elif wall == "far":
            # The master faces the far wall. A view the word match chose (a hallway outside the door)
            # is another zone, not a wall of this room, so it is never replaced by the master.
            if entry["view"] == rc3_zone_views.MEDIUM:
                entry["reason"] = "faces_wall"
        elif wall:
            entry["reason"] = "no_plate_for_wall"  # the PD may draw one; the word match stands
        check = (
            await people_check(runs, job, project_id, out[asset_id]["imageRef"], record=record)
            if out[asset_id].get("imageRef") else None
        )
        entry["people"] = rc3_places.people_status(check, warn=warn)
        medium = rc3_zone_views.medium_angle(background)
        if (integrity and entry["people"] == rc3_places.FAIL and not state_locked and medium
                and medium["imageRef"] != out[asset_id].get("imageRef")):
            # R0.4 (D6): a picture with people drawn in falls back to the master of the same background (never another
            # place's); its own check is read from the cache only, so no call is added.
            master = await people_check(runs, job, project_id, medium["imageRef"], record=record, check_now=False)
            entry["fallback"] = {"from": entry["view"], "reason": "people_check_failed"}
            out[asset_id] = {**source, "imageRef": medium["imageRef"], "view": rc3_zone_views.MEDIUM}
            entry.update(view=rc3_zone_views.MEDIUM, reason="people_fallback", people=rc3_places.people_status(master, warn=warn))
        choice[asset_id] = entry
    return out, choice, records


async def walls_needed(runs: Any, project_id: str, direction_doc: dict[str, Any]) -> list[dict[str, Any]]:
    """Owner decision B-3 (2026-11-18): before keyframes are drawn, per background the direction's shots use, the
    walls those shots face (``faced_wall``, as keyframes pick plates), whether each has a plate (``far`` is the master
    itself), and the shots whose wall is not known (a cast across an opening, no place record, or a shot spec that
    cannot be read). Read only, no provider call; one shot that cannot be read only lands in ``unknown``.

    ``[{assetId, backgroundId, name, hasRecord, walls: [{wall, shots, covered}], unknown: [shotId]}]``."""
    from app.core import rc3_shot_spec

    sources = direction_doc.get("assetSources") or {}
    shots = (direction_doc.get("direction") or {}).get("shots") or []
    reads: dict[str, tuple[dict[str, Any] | None, dict[str, Any] | None]] = {}
    out: dict[str, dict[str, Any]] = {}
    for shot in shots:
        shot_id = shot.get("shot_id") if isinstance(shot, dict) else None
        backgrounds = [
            a for a in (shot.get("asset_ids") or [] if isinstance(shot, dict) else [])
            if (sources.get(a) or {}).get("sheetType") == "background" and (sources.get(a) or {}).get("docId")
        ]
        if not shot_id or not backgrounds:
            continue
        try:
            spec = rc3_shot_spec.build(direction_doc, shot_id, set())
        except Exception:
            logger.warning(f"[RC3-PLACES] no shot spec for {shot_id}; its wall is unknown", exc_info=True)
            spec = None
        for asset_id in backgrounds:
            doc_id = sources[asset_id]["docId"]
            if doc_id not in reads:
                reads[doc_id] = (await runs.get_place_record(project_id, doc_id),
                                 await runs.get_background(project_id, doc_id))
            record, background = reads[doc_id]
            entry = out.setdefault(asset_id, {
                "assetId": asset_id, "backgroundId": doc_id,
                "name": sources[asset_id].get("name") or (background or {}).get("name") or asset_id,
                "hasRecord": bool(record), "walls": {}, "unknown": [],
            })
            wall = rc3_places.faced_wall(spec, record)
            if wall is None:
                entry["unknown"].append(shot_id)
                continue
            slot = entry["walls"].setdefault(wall, {
                "wall": wall, "shots": [],
                "covered": wall == "far" or rc3_places.pick_plate(rc3_zone_views.pd_views(background), wall) is not None,
            })
            slot["shots"].append(shot_id)
    order = {wall: i for i, wall in enumerate(rc3_places.WALLS)}
    return [{**entry, "walls": sorted(entry["walls"].values(), key=lambda s: order.get(s["wall"], len(order)))}
            for entry in out.values()]


async def room_sets_for(runs: Any, project_id: str, direction_doc: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """W-1 (2026-11-19): ``rc3_room_rules.room_sets`` for every background of the direction, from the place records
    the keyframe's SET block reads. Fails open: a record that cannot be read is left out, and with none the caller
    writes prompts 05 and 06 as before."""
    from app.prompts.rc3_room_rules import room_sets

    sources = (direction_doc or {}).get("assetSources") or {}
    records: dict[str, dict[str, Any] | None] = {}
    for asset_id, source in sources.items():
        doc_id = str((source or {}).get("docId") or "")
        if not str(asset_id).startswith("BG:") or not doc_id or doc_id in records:
            continue
        try:
            records[doc_id] = await runs.get_place_record(project_id, doc_id)
        except Exception:
            logger.warning("[RC3-PLACES] could not read the place record of %s", doc_id, exc_info=True)
    return room_sets(sources, records)

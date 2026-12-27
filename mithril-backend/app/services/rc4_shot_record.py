"""The shot record kept on a Direction, in shadow (``rc4_shot_record_enabled``; ``app.core.rc4_shot_record``).

Built once a Direction is written, and again before it is approved when its words or scenes changed since. Reads only, no
model call. Fail-open: the paid Direction and its approval never depend on it; nothing here raises, a record that could
not be built is left as it was, and a warning is logged.
"""

from __future__ import annotations

import logging
from typing import Any

from app.config import get_settings
from app.core import (
    rc3_door_hands_off,
    rc3_script,
    rc3_step5_request_fixes,
    rc4_shot_agreement,
    rc4_shot_record,
)

logger = logging.getLogger(__name__)


def enabled(settings: Any) -> bool:
    return bool(settings.rc4_shot_record_enabled)


def build_for(doc: dict[str, Any] | None, run: dict[str, Any] | None, settings: Any) -> dict[str, Any] | None:
    """The record of ``doc`` as the readers would see it under ``settings``: the agreement, the camera stands, the
    keyframe's cast rule and S2-A's wording of the hand-off facts, each as it is switched."""
    return rc4_shot_record.build(doc, rc3_script.entity_names((run or {}).get("storyPack") or {}),
                                 first_frame=bool(settings.rc3_keyframe_fixes_enabled),
                                 agree=rc4_shot_agreement.enabled(settings),
                                 stands=bool(settings.rc3_place_plan_enabled),
                                 request_fixes=rc3_step5_request_fixes.enabled(settings),
                                 hands_off=rc3_door_hands_off.enabled(settings))


async def after_direction(runs: Any, project_id: str, run_id: str, direction_id: str, update: Any) -> None:
    """Once a Direction is written: its record stored on it."""
    try:
        settings = get_settings()
        if not enabled(settings):
            return
        doc = await runs.get_direction(project_id, run_id, direction_id)
        record = build_for(doc, await runs.get_run(project_id, run_id), settings)
        if record is not None:
            await update({rc4_shot_record.FIELD: record})
    except Exception:  # noqa: BLE001 - shadow: the Direction is kept whatever happens here
        logger.warning(f"[RC4-SHOT-RECORD] direction {direction_id}: the shot record could not be built", exc_info=True)


async def before_approval(service: Any, project_id: str, run_id: str, direction_id: str, doc: dict[str, Any] | None,
                          run: dict[str, Any] | None) -> None:
    """The record made again when the Direction about to be approved changed since it was built. Never raises."""
    try:
        settings = get_settings()
        if not doc or not enabled(settings) or rc4_shot_record.current(doc.get(rc4_shot_record.FIELD), doc):
            return
        record = build_for(doc, run, settings)
        if record is None:
            return
        digest, graphs = doc.get("directionDigest"), rc4_shot_record.graphs_digest(doc)

        def decide(current: dict | None) -> dict | None:
            if not current or current.get("directionDigest") != digest or rc4_shot_record.graphs_digest(current) != graphs:
                return None  # changed again meanwhile: the next approval builds it
            return {rc4_shot_record.FIELD: record}

        await service.transact_direction(project_id, run_id, direction_id, decide)
    except Exception:  # noqa: BLE001 - shadow: never holds an approval
        logger.warning(f"[RC4-SHOT-RECORD] direction {direction_id}: the shot record could not be refreshed", exc_info=True)

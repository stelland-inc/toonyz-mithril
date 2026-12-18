"""CC-6 (``rc4_video_plan_look_enabled``): the reads behind the video plan's character looks
(``app.core.rc4_video_plan_look``).

The Step 3 package through C-07's gated reader (``rc4_render_pins.package_for``) and the face-hidden constraints (the
identity records), as C-12's ``sheet_looks`` reads them. Never raises (review M-2): a refusal, an unreadable identity
record or anything that fails is a refused answer, and 06 is sent the sheet descriptions as before.
"""

from __future__ import annotations

import logging
from typing import Any

from app.core import rc3_identity
from app.core import rc4_sheet_from_record as sheet
from app.core import rc4_video_plan_look as core
from app.services import rc4_identity_records, rc4_render_pins

logger = logging.getLogger(__name__)


async def plan_looks_for(runs: Any, project_id: str, run_id: str, scene_ids: list[str]) -> dict[str, Any]:
    """``core.plan_looks`` for the run's package and the plan's scenes, or a refused answer."""
    try:
        built, refused = await rc4_render_pins.package_for(runs, project_id, run_id)
        if built is None:
            return sheet.answer(refused=refused)
        try:
            hidden = rc3_identity.face_hidden_ids(await rc4_identity_records.read(runs, project_id))
        except Exception:  # noqa: BLE001 - who hides a face is not known: no look is used
            logger.warning(f"[RC4-PLAN-LOOK] the identity records of run {run_id} could not be read", exc_info=True)
            return sheet.answer(refused=sheet.IDENTITY_UNREADABLE)
        return core.plan_looks(built, hidden, scene_ids)
    except Exception:  # noqa: BLE001 - looks that cannot be made leave every description as it was
        logger.warning(f"[RC4-PLAN-LOOK] the plan looks of run {run_id} could not be made", exc_info=True)
        return sheet.answer(refused=sheet.BUILD_FAILED)

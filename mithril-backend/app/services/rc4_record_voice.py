"""CC-7 (``rc4_record_voices_enabled``): the reads behind a job's speaker voice facts (``app.core.rc4_record_voice``).

The Step 3 package is built through C-07's gated reader (``rc4_render_pins.package_for``: the records switch with the
foundation switch, the opt-in list, never the frozen project). Fail-open per speaker: no package (the gate refuses, the
text or the store cannot be read) gives no facts, and each speaker's voice is chosen from today's sources; the Voice
Bible gate (``rc3_voice_identity``) still applies whatever the facts say. Off: nothing is read.
"""

from __future__ import annotations

import logging
from typing import Any

from app.config import get_settings
from app.core import rc4_record_voice as core
from app.services import rc4_render_pins

logger = logging.getLogger(__name__)


def enabled(settings: Any = None) -> bool:
    """Whether the switch is on (the server's settings unless given)."""
    return bool(getattr(settings if settings is not None else get_settings(), "rc4_record_voices_enabled", False))


async def facts_for(runs: Any, project_id: str, run_id: str) -> dict[str, dict[str, Any]] | None:
    """The run's speaker facts (``core.facts_of``); None with the switch off (nothing read); {} when there is no package
    to read them from (each speaker then keeps today's source)."""
    if not enabled():
        return None
    try:
        built, why = await rc4_render_pins.package_for(runs, project_id, run_id)
    except Exception:  # noqa: BLE001 - package_for never raises; a voice is never stopped for want of the facts
        logger.warning(f"[RC4-VOICE] the Step 3 package of run {run_id} could not be read", exc_info=True)
        return {}
    if built is None:
        logger.info(f"[RC4-VOICE] no Step 3 package for run {run_id} ({why}); voices from today's sources")
        return {}
    try:
        return core.facts_of(built)
    except Exception:  # noqa: BLE001 - review L-4: a package that cannot be read for voices stops no voice
        logger.warning(f"[RC4-VOICE] the Step 3 package of run {run_id} could not be read for voices", exc_info=True)
        return {}

"""CC-11 (``rc4_record_names_enabled``): the reads behind a job's age words (``app.core.rc4_record_names``).

The Step 3 package through C-07's gated reader (``rc4_render_pins.package_for``). Never raises: no package, or anything
that fails, gives no words, and every label is as before.
"""

from __future__ import annotations

import logging
from typing import Any

from app.config import get_settings
from app.core import rc4_record_names as core
from app.services import rc4_render_pins

logger = logging.getLogger(__name__)


def enabled(settings: Any = None) -> bool:
    """Whether the switch is on (the server's settings unless given)."""
    return bool(getattr(settings if settings is not None else get_settings(), "rc4_record_names_enabled", False))


async def words_for_run(runs: Any, project_id: str, run_id: str) -> dict[str, str] | None:
    """The run's age words; None with the switch off (nothing read); {} when there are none to read."""
    if not enabled():
        return None
    try:
        built, _why = await rc4_render_pins.package_for(runs, project_id, run_id)
        return core.age_words(built) if built is not None else {}
    except Exception:  # noqa: BLE001 - a label is never a reason to fail a draw
        logger.warning(f"[RC4-NAMES] the age words of run {run_id} could not be read", exc_info=True)
        return {}

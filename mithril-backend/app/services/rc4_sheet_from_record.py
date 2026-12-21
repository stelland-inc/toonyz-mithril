"""C-12 (S3-202): the reads behind the looks the RC3 sheets step draws character sheets from
(``app.core.rc4_sheet_from_record``). Called only by ``GET /rc4-sheet-looks`` (``app/api/routes/rc4_sheet_looks.py``),
after the route's own switch, the Step 3 gate, the opt-in list and the person check.

**The package (K-3, A-19).** Read through the render's one way to it, C-07's ``rc4_render_pins.package_for``: the shared
Step 3 gate first (the Step 3 records switch with the foundation switch, the server's opt-in list, never the frozen
evidence project), before anything is read; then the package's entry point with no settings argument. This module makes
no store and names no store read of its own, so the package and the store keep their pinned callers.

**The hidden-face constraints** are read here, once per answer, from the identity records (the source C-01 and C-06
read). They cannot be read: no look is answered (``identity_unreadable``), so a hidden face never gets face words.

**Fail open.** Nothing here raises to the route. A refusal, a read or a build that fails: no look is answered, every
sheet is drawn as today, and the answer says why (``refused``). Logged once, with no record content.

**What it costs once switched on.** Per answer (the page asks once when the step opens and once per character draw): the
run, its stored text, one read-only store transaction (the package) and the identity records. No write, no model or
provider call.
"""

from __future__ import annotations

import logging
from typing import Any

from app.core import rc3_identity
from app.core import rc4_sheet_from_record as core
from app.services import rc4_identity_records, rc4_render_pins

logger = logging.getLogger(__name__)


async def sheet_looks(runs: Any, project_id: str, run_id: str) -> dict[str, Any]:
    """The answer of ``GET /rc4-sheet-looks`` for one run of one project (``core.answer``). Never raises."""
    built, refused = await rc4_render_pins.package_for(runs, project_id, run_id)
    if built is None:
        return core.answer(refused=refused)
    try:
        hidden = rc3_identity.face_hidden_ids(await rc4_identity_records.read(runs, project_id))
    except Exception:  # noqa: BLE001 - who hides a face is not known: no look is used
        logger.warning(f"[RC4-SHEET] the identity records of run {run_id} could not be read", exc_info=True)
        return core.answer(refused=core.IDENTITY_UNREADABLE)
    try:
        found, fallback = core.looks_of(built, hidden)
    except Exception:  # noqa: BLE001 - looks that cannot be made leave every sheet as today
        logger.warning(f"[RC4-SHEET] the sheet looks of run {run_id} could not be made", exc_info=True)
        return core.answer(refused=core.BUILD_FAILED)
    return core.answer(found=found, fallback=fallback)

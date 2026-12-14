"""CC-14 (character consistency audit 2026-12-11): what the Step 3 page tells the writer about the Step 4 Direction later
steps are made from, behind CC-3's switch (``rc4_step3_staleness_enabled``, else 404 ``step3_staleness_disabled``).

``GET /rc4-step3-impact?project_id=&run_id=&direction_id=`` answers, for one Direction of the run:

- ``status``: CC-3's own verdict (``current``, ``changed`` or ``unknown``), the one every later step refuses on, built
  fresh (no kept verdict), so the page sees an approval it has just made;
- ``changed``: the record keys CC-3 counts as changed since the Direction was made (a new approval, a record that starts or
  stops counting, or a changed link; only with ``changed``);
- ``used``: each record key the Direction was made from, with the approved version it used (from the package the
  Direction stored, E-03), so the page can warn before an approval that would make the Direction out of date.

**Gate, in this order, before anything is read:** ``rc3_enabled`` (the RC3 router gate), CC-3's switch, then Step 3's own
read rule (``rc3_step3_records._allowed`` with ``write=False``: the records switch, the opt-in list, project access). A
read only: it writes nothing and calls no model. It is not free: each call builds the episode's Step 3 package afresh
(record reads and the source text read from storage), as a job's own CC-3 check does, and reads the stored package once
more for its versions. The page asks on load and after each approval or answer. Never a second opinion: ``status`` and
``changed`` are exactly ``rc4_step3_staleness.direction_status``'s.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Query, status

from app.api.deps import AuthenticatedUser
from app.api.routes import rc3_step3_records as step3_routes
from app.services import rc3_direction_step3, rc4_step3_staleness

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/rc4-step3-impact", tags=["rc4-step3-impact"])

_ID = r"^[A-Za-z0-9_-]{1,128}$"
# At most this many records are named in an answer (a page lists people, never thousands).
MOST_RECORDS = 500


def _refused(code: str, message: str, http: int) -> HTTPException:
    return HTTPException(status_code=http, detail={"code": code, "message": message})


def used_versions(stored: Any) -> dict[str, int]:
    """The record keys and approved versions a stored package (E-03) was built from; ``{}`` for anything else. Pure."""
    versions = stored.get("versions") if isinstance(stored, dict) else None
    if not isinstance(versions, dict):
        return {}
    used = {key: value for key, value in versions.items()
            if isinstance(key, str) and isinstance(value, int) and not isinstance(value, bool) and value >= 1}
    return dict(sorted(used.items())[:MOST_RECORDS])


def answer(record: Any, stored: Any) -> dict[str, Any]:
    """The page's answer from CC-3's verdict and the stored package. Pure. ``changed`` is listed only for ``changed``."""
    verdict = record.get("status") if isinstance(record, dict) else None
    if verdict not in ("current", "changed"):
        verdict = "unknown"
    changed = [key for key in (record.get("changed") or []) if isinstance(key, str)] if verdict == "changed" else []
    return {"status": verdict, "changed": sorted(set(changed))[:MOST_RECORDS], "used": used_versions(stored)}


@router.get("")
async def step3_impact(user: AuthenticatedUser, project_id: str = Query(min_length=1, max_length=128),
                       run_id: str = Query(pattern=_ID), direction_id: str = Query(pattern=_ID)) -> dict:
    if not rc4_step3_staleness.enabled():
        raise _refused("step3_staleness_disabled", "Step 3 staleness is off for this deployment",
                       status.HTTP_404_NOT_FOUND)
    await step3_routes._allowed(project_id, user, write=False)
    from app.services.firestore import get_rc3_run_service

    runs = get_rc3_run_service()
    direction = await runs.get_direction(project_id, run_id, direction_id)
    if direction is None:
        raise _refused("direction_not_found", "No such direction", status.HTTP_404_NOT_FOUND)
    record = await rc4_step3_staleness.direction_status(runs, project_id, run_id, direction_id, direction, fresh=True)
    try:
        stored = await rc3_direction_step3.get_package(project_id, run_id, direction_id)
    except Exception:  # noqa: BLE001 - the versions are a help for the page; the verdict above stands without them
        logger.warning(f"[RC4-IMPACT] the stored package of direction {direction_id} could not be read", exc_info=True)
        stored = None
    return answer(record, stored)

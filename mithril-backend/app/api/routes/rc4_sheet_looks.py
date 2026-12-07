"""C-12 (S3-202): ``GET /rc4-sheet-looks``, the looks the RC3 sheets step draws character sheets from.

For one run of one project, each script ID of the episode's links with its approved record version's sheet look (the
words, the record key, the state, the version and its digest) or why it has none (``app.core.rc4_sheet_from_record``).
The page builds the sheet request from it with a new template function; nothing here builds, sends or changes a
request, writes anything or calls a model.

**Gate, in this order, each before anything is read.** ``rc3_enabled`` (the RC3 router gate); C-12's own switch,
``rc4_sheet_from_record_enabled`` (404 ``sheet_from_record_disabled``); the Step 3 records switch with the foundation
switch, by the one shared rule (``rc3_step3_access.enabled``; 404 ``step3_records_disabled``); the project on the
server's opt-in list, never the frozen evidence project (``rc3_step3_access.opted_in``); the person: the project's owner
or an admin (``require_project_access``). A project that is not opted in and a person without access get the same
answer (403 ``forbidden``), as the K-2 routes give it (review G-3), so the answer never tells who is opted in. Then the
run's ID is checked for shape (404 ``run_unknown``), and the reads (``app.services.rc4_sheet_from_record``) go through
C-07's gated package reader, which asks the Step 3 gate again with the server's settings.
"""

from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, HTTPException, status

from app.api.deps import AuthenticatedUser
from app.api.rc3_access import require_project_access
from app.config import get_settings
from app.core import rc3_step3_access as access
from app.services import rc4_sheet_from_record as service

router = APIRouter(prefix="/rc4-sheet-looks", tags=["rc4-sheet-looks"])

_RUN_ID = r"^[A-Za-z0-9_-]{1,128}$"  # a run's document name under ``projects/{id}/rc3Runs``


def _refused(code: str, message: str, http: int) -> HTTPException:
    return HTTPException(status_code=http, detail={"code": code, "message": message})


def _forbidden() -> HTTPException:
    return _refused("forbidden", "These records are not available to you", status.HTTP_403_FORBIDDEN)


def runs() -> Any:
    """The server's RC3 run service. Tests replace it."""
    from app.services.firestore import get_rc3_run_service

    return get_rc3_run_service()


@router.get("")
async def read_sheet_looks(project_id: str, run_id: str, user: AuthenticatedUser) -> dict:
    """The sheet looks of one run's episode: ``{schema, language, refused, looks, fallback}``."""
    settings = get_settings()
    if not settings.rc4_sheet_from_record_enabled:
        raise _refused("sheet_from_record_disabled", "Sheets from records are off for this deployment",
                       status.HTTP_404_NOT_FOUND)
    if not access.enabled(settings):
        raise _refused("step3_records_disabled", "Step 3 records are off for this deployment", status.HTTP_404_NOT_FOUND)
    if not access.opted_in(project_id, settings):
        raise _forbidden()
    try:
        await require_project_access(project_id, user)
    except HTTPException as err:
        if err.status_code == status.HTTP_403_FORBIDDEN:
            raise _forbidden() from err
        raise
    if not isinstance(run_id, str) or not re.fullmatch(_RUN_ID, run_id):
        raise _refused("run_unknown", "There is no such script", status.HTTP_404_NOT_FOUND)
    return await service.sheet_looks(runs(), project_id, run_id)

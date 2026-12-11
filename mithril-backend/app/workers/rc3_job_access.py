"""Phase 0 P0-4e (SR-16 and its sibling sweep): an RC3 job runs only for a user who may use its project.

The routes check the project before a job is created (``require_project_access``). A worker does not trust that the
route ran: a job queued before the routes checked, a job a worker chained from such a job, or a job document written by
any other path would otherwise run, read the project's run and write into it under the server's account. So each RC3
job task asks the same rule (``has_project_access``: the project's owner, or an admin by ``mithrilUsers``) for the job's
stored user and stored project, before its handler reads anything of the project.

A refused job is ended as ``invalid_request``, not retryable, with a fixed text. Its stage document (the one the page
watches, e.g. the direction document) is closed as failed with the same text, by the reaper's status-only write
(``fail_stage_doc``, which leaves a document that is not in progress, or belongs to a later job, as it is), so the page
stops loading and in-flight guards do not keep refusing the project's owner (review P4e-R-L1). That write is made only
when every ID it builds the document's path from is a well-formed single segment. Nothing else is written. A job that
has already finished is not rewritten. A job that does not exist is left to its handler, which ends it as not found
without reading a project. A failed read of the project or of ``mithrilUsers`` is an error, never access: the task ends
without running the handler. Logs carry the job ID and the user ID only.

Phase 0 P0C-SW-2 (SR-26 class, jobs): owning the project is not owning the series it points at, and a job's handlers
read series-level records through the project's ``seriesId`` (the series' Background Bible rooms, master characters and
Voice Bible), which the project's owner can change in the browser. So once the project check passes, the same task asks
the series check (``require_series_of_project_access``: the series' owner, or an admin by ``mithrilUsers``; no series,
no series check) for the job's stored user, on the series the project names now. It records the series it checked for
the task (P0-4i, ``app.core.series_link``), so every read of the project's link later in the job compares with it and
refuses another (``SeriesLinkChanged``). A job whose project names a series its user may not use is refused the same
way, with its own code and text (``SERIES_REFUSED_CODE``, ``SERIES_REFUSED``). Every job carries its user, so a job
queued before this check, or chained by a worker under its submitter's user, is checked the same way.
"""

import logging
import re
from contextvars import ContextVar

from fastapi import HTTPException

from app.api.deps import CurrentUser
from app.api.rc3_access import require_series_of_project_access
from app.api.video_key_access import has_project_access
from app.core.errors import ErrorCode
from app.models.job import ErrorCode as JobErrorCode
from app.models.job import JobStatus
from app.services import firestore

logger = logging.getLogger(__name__)

REFUSED = "This job names a project its user may not use"
# Phase 0 P0C-SW-2: the project is in a series the job's user may not use (plain words for the page; a code of its own).
SERIES_REFUSED_CODE = JobErrorCode.SERIES_FORBIDDEN.value  # a str, as every other stored code
SERIES_REFUSED = "This project is in a series you don't have access to, so this job was stopped"
# The text of the refusal ``may_run`` just made in this task, for what the task returns (``refused``).
_REFUSAL: ContextVar[str] = ContextVar("rc3_job_refusal", default=REFUSED)

_FINISHED = frozenset({JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED})

# One Firestore path segment, as the server makes job, project, run, direction, storyboard, plan and shot IDs.
_SEGMENT = re.compile(r"[A-Za-z0-9_-]{1,128}")
_REQUIRED_IDS = ("id", "project_id")
_OPTIONAL_IDS = ("rc3_run_id", "rc3_direction_id", "rc3_storyboard_id", "rc3_plan_id", "rc3_shot_id")


def _segment(value: object) -> bool:
    return isinstance(value, str) and _SEGMENT.fullmatch(value) is not None


def _stage_job(job) -> dict | None:
    """The fields ``fail_stage_doc`` builds the stage document's path from, or None when one is not a single segment."""
    fields = {name: getattr(job, name, None) for name in (*_REQUIRED_IDS, *_OPTIONAL_IDS)}
    if not all(_segment(fields[name]) for name in _REQUIRED_IDS):
        return None
    if not all(fields[name] is None or _segment(fields[name]) for name in _OPTIONAL_IDS):
        return None
    kind = getattr(job, "type", None)
    return {**fields, "type": getattr(kind, "value", kind)}


async def may_run(job_id: str) -> bool:
    """Whether the RC3 job ``job_id`` may run; a refused job is ended here (see the module's text)."""
    queue = firestore.get_job_queue_service()
    job = await queue.get_job(job_id)
    if job is None:
        return True
    user_id = getattr(job, "user_id", None)
    project_id = getattr(job, "project_id", None)
    if not (isinstance(user_id, str) and user_id and await has_project_access(project_id, CurrentUser(uid=user_id))):
        logger.warning(f"[RC3-ACCESS] Job {job_id} refused before any read: user {user_id!r} may not use its project")
        await _end(queue, job_id, job, ErrorCode.INVALID_REQUEST.value, REFUSED)
        return False
    try:
        # P0C-SW-2: the series the project names now, for the job's user; recorded for this task when it passes.
        await require_series_of_project_access(project_id, CurrentUser(uid=user_id))
    except HTTPException:
        logger.warning(f"[RC3-ACCESS] Job {job_id} refused before any read: user {user_id!r} may not use the series "
                       f"its project names")
        await _end(queue, job_id, job, SERIES_REFUSED_CODE, SERIES_REFUSED)
        return False
    return True


async def _end(queue, job_id: str, job, code: str, message: str) -> None:
    """A refused job, ended as failed (not retryable), and its stage document with it; a finished job is left as it
    is."""
    _REFUSAL.set(message)
    if getattr(job, "status", None) not in _FINISHED:
        await queue.fail_job(job_id, code, message, retryable=False)
        stage_job = _stage_job(job)
        if stage_job is not None:
            from app.runtime import reaper

            await reaper.fail_stage_doc(stage_job, message, code=code)


def refused(job_id: str) -> dict:
    """What a task returns for a refused job."""
    return {"job_id": job_id, "status": "failed", "error": _REFUSAL.get()}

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
"""

import logging
import re

from app.api.deps import CurrentUser
from app.api.video_key_access import has_project_access
from app.core.errors import ErrorCode
from app.models.job import JobStatus
from app.services import firestore

logger = logging.getLogger(__name__)

REFUSED = "This job names a project its user may not use"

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
    if isinstance(user_id, str) and user_id and await has_project_access(project_id, CurrentUser(uid=user_id)):
        return True
    logger.warning(f"[RC3-ACCESS] Job {job_id} refused before any read: user {user_id!r} may not use its project")
    if getattr(job, "status", None) not in _FINISHED:
        await queue.fail_job(job_id, ErrorCode.INVALID_REQUEST.value, REFUSED, retryable=False)
        stage_job = _stage_job(job)
        if stage_job is not None:
            from app.runtime import reaper

            await reaper.fail_stage_doc(stage_job, REFUSED, code=ErrorCode.INVALID_REQUEST.value)
    return False


def refused(job_id: str) -> dict:
    """What a task returns for a refused job."""
    return {"job_id": job_id, "status": "failed", "error": REFUSED}

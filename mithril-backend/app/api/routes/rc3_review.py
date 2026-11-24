"""PD continues an RC3 document the model marked for review (batch 1, ``app.core.rc3_review``).

One route for the three documents that carry the model's own status: a direction (03), a
storyboard (05) and a video plan (06). Behind ``rc3_review_override_enabled`` (default off);
with it off, behaviour is exactly as before (#982: the PD reruns the stage).
"""

import logging

from fastapi import APIRouter, HTTPException, status

from app.api.deps import AuthenticatedUser
from app.api.rc3_spend import enforce_spend, frames_ctx
from app.api.rc3_access import require_project_decider
from app.config import get_settings
from app.core import rc3_review
from app.models.job import Rc3ReviewContinueRequest, Rc3ReviewContinueResponse
from app.services.firestore import Rc3ReviewRefused, get_job_queue_service, get_rc3_run_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/rc3-review", tags=["rc3-review"])


def _error(code: int, reason: str, message: str) -> HTTPException:
    return HTTPException(status_code=code, detail={"code": reason, "message": message})


@router.post("/continue", response_model=Rc3ReviewContinueResponse)
async def continue_rc3_review(
    request: Rc3ReviewContinueRequest,
    user: AuthenticatedUser,
) -> Rc3ReviewContinueResponse:
    """Set a ``review`` document to ``ready`` with the PD's reason recorded on it.

    A storyboard then queues its frames, as one that landed ``ready`` would.
    """
    if not get_settings().rc3_review_override_enabled:
        raise _error(
            status.HTTP_403_FORBIDDEN,
            "review_override_disabled",
            "Continuing past a review is not enabled",
        )
    reason = rc3_review.clean_reason(request.reason)
    if reason is None:
        raise _error(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            rc3_review.BAD_REASON,
            f"Give a reason of {rc3_review.MIN_REASON_CHARS}-{rc3_review.MAX_REASON_CHARS} characters",
        )
    needs_storyboard = request.kind in (rc3_review.KIND_STORYBOARD, rc3_review.KIND_VIDEO)
    if (needs_storyboard and not request.storyboard_id) or (
        request.kind == rc3_review.KIND_VIDEO and not request.plan_id
    ):
        raise _error(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "missing_id", "The document id is missing"
        )

    await require_project_decider(request.project_id, user)
    if request.kind == rc3_review.KIND_STORYBOARD:
        # #1057 stage 7 follow-up: continuing a storyboard queues its frames, so the balance must
        # cover them (#1053 gate; one frame per shot, the most it can queue).
        await enforce_spend(user.uid, "rc3_frame", frames_ctx(request))
    service = get_rc3_run_service()
    editor = {"id": user.uid, "name": request.editor_name or user.name or user.email}
    try:
        doc = await service.continue_review(
            request.kind,
            request.project_id,
            request.run_id,
            request.direction_id,
            request.storyboard_id,
            request.plan_id,
            editor,
            reason,
        )
    except Rc3ReviewRefused as refused:
        code = (
            status.HTTP_404_NOT_FOUND
            if refused.reason == "not_found"
            else status.HTTP_409_CONFLICT
        )
        raise _error(code, refused.reason, str(refused))

    logger.info(
        f"[RC3-REVIEW] {request.kind} continued past review by {user.uid} "
        f"(project {request.project_id}, run {request.run_id})"
    )
    queued: list[str] = []
    failed: list[str] = []
    if request.kind == rc3_review.KIND_STORYBOARD:
        from app.workers.handlers.rc3_storyboard_generation import queue_storyboard_frames

        queued, failed = await queue_storyboard_frames(
            get_job_queue_service(),
            service,
            user.uid,
            request.project_id,
            request.run_id,
            request.direction_id,
            request.storyboard_id or "",
            doc["storyboard"],
        )
    return Rc3ReviewContinueResponse(
        kind=request.kind, status="ready", queued_frames=queued, failed_frames=failed
    )

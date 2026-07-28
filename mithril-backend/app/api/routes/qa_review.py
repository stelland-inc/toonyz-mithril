"""Human QA review decision endpoint (#682).

Additive-only companion to the Path B judge gates (#672-677): judges write
verdicts to job_queue/{job_id}/eval_scores/judge_{gate}; this module lets a
human reviewer persist their acknowledge/regenerate/release decision to the
mirror-image job_queue/{job_id}/human_review/{gate} subcollection so the
QA Loop review UI has somewhere to write.
"""

import logging
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException

from app.api.deps import AuthenticatedUser
from app.models.job import HumanReviewResponse, HumanReviewSubmitRequest
from app.services.firestore import get_job_queue_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/qa-review", tags=["qa-review"])


@router.post("/submit", response_model=HumanReviewResponse)
async def submit_human_review(
    request: HumanReviewSubmitRequest,
    user: AuthenticatedUser,
) -> HumanReviewResponse:
    """Persist a human reviewer's decision for one QA gate on a job."""
    reviewed_at = datetime.now(timezone.utc).isoformat()

    review_doc = {
        "gate": request.gate,
        "decision": request.decision,
        "reviewer_user_id": user.uid,
        "reviewer_note": request.reviewer_note,
        "reviewed_at": reviewed_at,
    }

    try:
        service = get_job_queue_service()
        await service.write_human_review(request.job_id, request.gate, review_doc)
    except Exception as e:
        import traceback
        logger.error(f"Failed to write human review: {type(e).__name__}: {e}")
        logger.error(traceback.format_exc())
        raise HTTPException(
            status_code=502,
            detail=f"Failed to write human review: {type(e).__name__}: {e}",
        )

    return HumanReviewResponse(
        job_id=request.job_id,
        gate=request.gate,
        decision=request.decision,
        reviewed_at=reviewed_at,
    )

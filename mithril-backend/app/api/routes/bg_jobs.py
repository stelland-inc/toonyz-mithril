"""Background job management API endpoints."""

import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from app.api.deps import AuthenticatedUser
from app.api.rc3_access import require_project_access
from app.api.rc3_spend import enforce_spend
from app.api.video_job_access import may_use_key
from app.core.bg_sheet_qa import (
    build_bg_sheet_qa_report,
    repair_novel_view_clause,
    resolve_glossary_bg_id,
)
from app.core.person_exclusion import find_person_assoc, person_assoc_message
from app.models.job import (
    BgBatchSubmitRequest,
    BgBatchSubmitResponse,
    BgJobStatusResponse,
    BgJobSubmitRequest,
    JobDocument,
    JobError,
    JobStatus,
    JobSubmitResponse,
    JobType,
)
from app.services import picture_price
from app.services.firestore import get_bg_angle_service, get_job_queue_service
from app.services.rc3_running_guard import create_once, refuse_if_running
from app.services.s3 import stored_key
from app.workers.tasks import process_bg_job

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/bg-jobs", tags=["bg-jobs"])


async def _create_rc3_place_job(request: BgJobSubmitRequest, user: AuthenticatedUser) -> JobDocument:
    """The checks of an RC3 place drawing, in order (spec D7), then the job.

    A prompt with a person in it is 400 (the page drops the person sentences and retries); a connected place name with
    one is left out; then the project (403), a drawing of this place already running (409) and the balance (402).
    """
    hit = find_person_assoc(request.prompt)
    if hit:
        logger.warning(f"[BG-API] person-exclusion rejected prompt for bg {request.bg_id}: {hit!r}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "person_in_prompt", "message": person_assoc_message(hit)},
        )
    request.connected_places = [name for name in request.connected_places if not find_person_assoc(name)]

    await require_project_access(request.project_id, user)
    if request.panel_urls:
        request.style_url = None  # #1209 E19: the panels already show the style
    for url in [*request.panel_urls, *([request.style_url] if request.style_url else [])]:
        if not await may_use_key(user, request.project_id, stored_key(url)):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"code": "picture_not_allowed", "message": "A picture is not one of this project's files."},
            )
    target = {"bg_id": request.bg_id, "bg_angle": request.bg_angle}
    await refuse_if_running(request.project_id, "background", target)
    if not request.api_key:  # a draw on the user's own key bills nothing to the app
        await picture_price.use_project_model(request.project_id)
        await enforce_spend(user.uid, "rc3_image_draw",
                            {"count": 1, "provider": picture_price.drawn_by(request.task or "background_image")})
    return await create_once(
        request.project_id,
        "background",
        target,
        lambda: get_job_queue_service().create_bg_job(request, user.uid),
    )


@router.post("/submit", response_model=JobSubmitResponse)
async def submit_bg_job(
    request: BgJobSubmitRequest,
    user: AuthenticatedUser,
) -> JobSubmitResponse:
    """
    Submit a single background angle generation job.

    The job will be queued for processing by background workers.
    Use the returned job_id to check status.
    """
    logger.info(f"[BG-API] ========== Received bg job submission ==========")
    logger.info(f"[BG-API] User: {user.uid}, Project: {request.project_id}")
    logger.info(f"[BG-API] BG: {request.bg_id}, Angle: {request.bg_angle}")
    logger.info(f"[BG-API] Name: {request.bg_name}")
    logger.info(f"[BG-API] Prompt: {request.prompt[:100]}...")
    logger.info(f"[BG-API] Aspect ratio: {request.aspect_ratio}")
    logger.info(f"[BG-API] Has custom API key: {bool(request.api_key)}")

    job_queue_service = get_job_queue_service()

    # Create job in Firestore
    logger.debug(f"[BG-API] Creating job in Firestore...")
    if request.source == "rc3":
        # #1161: an RC3 place drawing makes the checks its page route made, before a job exists or anything is charged.
        job = await _create_rc3_place_job(request, user)
    else:
        job = await job_queue_service.create_bg_job(request, user.uid)
    logger.info(f"[BG-API] Job created: {job.id}")

    # Queue for processing (pass API key through task queue, not stored in DB)
    logger.debug(f"[BG-API] Queuing job {job.id} for processing...")
    await process_bg_job.kiq(job.id, request.api_key)
    logger.info(f"[BG-API] Job {job.id} queued successfully")

    return JobSubmitResponse(
        job_id=job.id,
        status=job.status,
        created_at=job.created_at,
    )


@router.post("/submit-batch", response_model=BgBatchSubmitResponse)
async def submit_bg_batch(
    request: BgBatchSubmitRequest,
    user: AuthenticatedUser,
) -> BgBatchSubmitResponse:
    """
    Submit multiple background generation jobs as a batch.

    All jobs in the batch share a batch_id for tracking.
    Jobs are processed in parallel by available workers.
    """
    job_queue_service = get_job_queue_service()

    batch_id = str(uuid.uuid4())
    job_responses: list[JobSubmitResponse] = []

    # Deterministic rule-check QA harness + safe repair (#662): non-blocking,
    # observability-only, over the full 9-angle prompt set this batch carries (the
    # per-job worker handler only ever sees its own single angle). Grouped by bg_id
    # since one batch can cover multiple locations. Never blocks submission.
    #
    # Repair runs BEFORE create_bg_job below so the corrected prompt/bg_id persist
    # and drive generation:
    #   - missing NOVEL_VIEW_CLAUSE -> appended verbatim to the angle prompt;
    #   - existing-location bg_id not reused -> overwritten with the glossary id.
    try:
        known_glossary = await get_bg_angle_service().list_background_names(request.project_id)

        repaired_by_bg_id: dict[str, list[dict]] = {}
        for job_request in request.jobs:
            new_bg_id, id_changed = resolve_glossary_bg_id(
                job_request.bg_id, job_request.bg_name, known_glossary,
            )
            if id_changed:
                repaired_by_bg_id.setdefault(new_bg_id, []).append({
                    "bg_angle": job_request.bg_angle, "field": "bg_id",
                    "old": job_request.bg_id, "new": new_bg_id,
                })
                job_request.bg_id = new_bg_id

            new_prompt, prompt_changed = repair_novel_view_clause(job_request.prompt)
            if prompt_changed:
                repaired_by_bg_id.setdefault(job_request.bg_id, []).append({
                    "bg_angle": job_request.bg_angle, "field": "prompt",
                    "reason": "appended_novel_view_clause",
                })
                job_request.prompt = new_prompt

        # Re-group AFTER repair so the report reflects the corrected prompts/ids.
        by_bg_id: dict[str, dict[str, str]] = {}
        bg_names: dict[str, str] = {}
        for job_request in request.jobs:
            by_bg_id.setdefault(job_request.bg_id, {})[job_request.bg_angle] = job_request.prompt
            bg_names[job_request.bg_id] = job_request.bg_name

        for bg_id, prompts_by_angle in by_bg_id.items():
            qa_report = build_bg_sheet_qa_report(
                batch_id, bg_id, bg_names.get(bg_id, ""), prompts_by_angle,
                known_glossary={k: v for k, v in known_glossary.items() if v != bg_id},
                repaired=repaired_by_bg_id.get(bg_id, []),
            )
            failed_items = [
                item["item"] for item in qa_report.get("items", []) if item.get("status") == "fail"
            ]
            logger.info(
                "[BG-API] batch=%s bg_id=%s - QA harness: overall_pass=%s failed_items=%s repaired=%d",
                batch_id, bg_id, qa_report.get("overall_pass"), failed_items,
                len(repaired_by_bg_id.get(bg_id, [])),
            )
    except Exception:
        logger.warning(f"[BG-API] batch={batch_id} - QA harness failed to build report", exc_info=True)

    # Apply batch-level API key if individual jobs don't have one
    for job_request in request.jobs:
        if not job_request.api_key and request.api_key:
            job_request.api_key = request.api_key

        # Override project_id from batch request
        job_request.project_id = request.project_id
        # #1209: pictures go with a single RC3 place drawing only, which checks them; a batch checks nothing.
        job_request.panel_urls, job_request.style_url = [], None

        # Create job in Firestore
        job = await job_queue_service.create_bg_job(job_request, user.uid, batch_id)

        # Queue for processing (pass API key through task queue)
        await process_bg_job.kiq(job.id, job_request.api_key)

        job_responses.append(
            JobSubmitResponse(
                job_id=job.id,
                status=job.status,
                created_at=job.created_at,
            )
        )

    logger.info(
        f"BG batch {batch_id} with {len(job_responses)} jobs submitted by user {user.uid}"
    )

    return BgBatchSubmitResponse(
        batch_id=batch_id,
        jobs=job_responses,
        total_count=len(job_responses),
    )


@router.get("/{job_id}/status", response_model=BgJobStatusResponse)
async def get_bg_job_status(
    job_id: str,
    user: AuthenticatedUser,
) -> BgJobStatusResponse:
    """
    Get the current status of a background job.

    Returns detailed status including progress, image URL (if completed),
    and error information (if failed).
    """
    job_queue_service = get_job_queue_service()

    job = await job_queue_service.get_job(job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id} not found",
        )

    # Verify this is a background job
    if job.type != JobType.BACKGROUND:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Job {job_id} is not a background job",
        )

    # Verify user owns this job
    if job.user_id != user.uid:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this job",
        )

    # Build error object if job has error
    error = None
    if job.error_code:
        error = JobError(
            code=job.error_code,
            message=job.error_message or "Unknown error",
            retryable=job.error_retryable or False,
        )

    return BgJobStatusResponse(
        job_id=job.id,
        bg_id=job.bg_id or "",
        bg_angle=job.bg_angle or "",
        bg_name=job.bg_name or "",
        status=job.status,
        progress=job.progress,
        image_url=job.image_url,
        s3_file_name=job.s3_file_name,
        error=error,
        created_at=job.created_at,
        updated_at=job.updated_at,
        completed_at=job.completed_at,
    )


@router.post("/{job_id}/cancel")
async def cancel_bg_job(
    job_id: str,
    user: AuthenticatedUser,
) -> dict:
    """
    Request cancellation of a background job.

    The job will be cancelled at the next checkpoint if still in progress.
    Jobs that have already completed or failed cannot be cancelled.
    """
    job_queue_service = get_job_queue_service()

    job = await job_queue_service.get_job(job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id} not found",
        )

    # Verify this is a background job
    if job.type != JobType.BACKGROUND:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Job {job_id} is not a background job",
        )

    # Verify user owns this job
    if job.user_id != user.uid:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this job",
        )

    # Request cancellation
    cancelled = await job_queue_service.mark_cancellation_requested(job_id)

    if not cancelled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Job {job_id} cannot be cancelled (status: {job.status.value})",
        )

    logger.info(f"Cancellation requested for bg job {job_id} by user {user.uid}")

    return {
        "job_id": job_id,
        "message": "Cancellation requested",
        "previous_status": job.status.value,
    }


@router.get("/project/{project_id}", response_model=list[BgJobStatusResponse])
async def get_project_bg_jobs(
    project_id: str,
    user: AuthenticatedUser,
    status_filter: Annotated[list[str] | None, Query(alias="status")] = None,
    limit: int = Query(default=50, le=100),
) -> list[BgJobStatusResponse]:
    """
    Get all background jobs for a project.

    Optionally filter by status (e.g., ?status=pending&status=completed).
    """
    job_queue_service = get_job_queue_service()

    # Convert status strings to enum
    status_enums = None
    if status_filter:
        try:
            status_enums = [JobStatus(s) for s in status_filter]
        except ValueError as e:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid status filter: {e}",
            )

    # Get jobs from Firestore (filter by type=background in the query)
    db = job_queue_service.db
    query = (
        db.collection(job_queue_service.COLLECTION)
        .where("project_id", "==", project_id)
        .where("type", "==", JobType.BACKGROUND.value)
    )

    if status_enums:
        status_values = [s.value for s in status_enums]
        query = query.where("status", "in", status_values)

    query = query.order_by("created_at", direction="DESCENDING")
    query = query.limit(limit)

    docs = await query.get()
    jobs = [JobDocument(**doc.to_dict()) for doc in docs]

    # Filter to only jobs owned by this user
    user_jobs = [j for j in jobs if j.user_id == user.uid]

    responses = []
    for job in user_jobs:
        error = None
        if job.error_code:
            error = JobError(
                code=job.error_code,
                message=job.error_message or "Unknown error",
                retryable=job.error_retryable or False,
            )

        responses.append(
            BgJobStatusResponse(
                job_id=job.id,
                bg_id=job.bg_id or "",
                bg_angle=job.bg_angle or "",
                bg_name=job.bg_name or "",
                status=job.status,
                progress=job.progress,
                image_url=job.image_url,
                s3_file_name=job.s3_file_name,
                error=error,
                created_at=job.created_at,
                updated_at=job.updated_at,
                completed_at=job.completed_at,
            )
        )

    return responses

"""RC3 story-understanding + script job API endpoints (#980).

Additive test lane: nothing here touches Story Adaptation, Storyboard or Direction
Analysis. The result is the run doc `projects/{projectId}/rc3Runs/{jobId}`, which the
frontend reads through Firestore.
"""

import asyncio
import logging
from typing import Any

from fastapi import APIRouter, HTTPException, status

from app.api.deps import AuthenticatedUser
from app.api.rc3_access import (
    SeriesCheckedRoute,
    require_project_access,
    require_series_of_project_access,
)
from app.api.rc3_spend import enforce_spend
from app.config import get_settings
from app.core import rc3_corrections, rc3_fidelity, rc3_script, rc3_workflow
from app.core.llm_stage_selection import resolve_stage_llm
from app.core.rc3_target_duration import TARGET_DURATION_OUT_OF_RANGE, target_duration_problem
from app.models.job import (
    JobError,
    JobSubmitResponse,
    JobType,
    Rc3ScriptEditRequest,
    Rc3ScriptEditResponse,
    Rc3ScriptJobStatusResponse,
    Rc3ScriptJobSubmitRequest,
)
from app.prompts.rc3 import contracts
from app.services.firestore import (
    Rc3ScriptEditRefused,
    Rc3ScriptRefused,
    get_id_converter_service,
    get_job_queue_service,
    get_rc3_run_service,
)
from app.services.rc3_running_guard import create_once, refuse_if_running
from app.services.s3 import download_text_object
from app.workers.handlers.rc3_calls import SUPPORTED_PROVIDERS
from app.workers.tasks import process_rc3_script_job

logger = logging.getLogger(__name__)

# Phase 0 P0C-SW-2: the job submit checks the project's series too (its job reads that series); a link changed after
# the check is the series' shared 403 (P0-4i, SR-30).
router = APIRouter(prefix="/rc3-script-jobs", tags=["rc3-script-jobs"], route_class=SeriesCheckedRoute)


async def _get_owned_job(job_id: str, user: AuthenticatedUser):
    job = await get_job_queue_service().get_job(job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id} not found",
        )
    if job.type != JobType.RC3_SCRIPT:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Job {job_id} is not an RC3 script job",
        )
    if job.user_id != user.uid:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this job",
        )
    return job


@router.post("/submit", response_model=JobSubmitResponse)
async def submit_rc3_script_job(
    request: Rc3ScriptJobSubmitRequest,
    user: AuthenticatedUser,
) -> JobSubmitResponse:
    """Submit an RC3 story-understanding (01) + adaptation-script (02) job.

    12-17 (OpenAI migration): every provider in ``SUPPORTED_PROVIDERS`` (gemini, anthropic, openai) is accepted."""
    if request.llm_provider and request.llm_provider not in SUPPORTED_PROVIDERS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"RC3 script supports the {', '.join(SUPPORTED_PROVIDERS)} providers only",
        )
    if not request.text.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No source text provided",
        )
    logger.info(
        f"[RC3-SCRIPT-API] Received job for project: {request.project_id}, "
        f"user: {user.uid}, text length: {len(request.text)} chars"
    )

    await require_project_access(request.project_id, user)  # Phase 0 P0-4e (SR-16)
    await require_series_of_project_access(request.project_id, user)  # Phase 0 P0C-SW-2: the job reads its series

    # Stream B: a length no later step can finish (above the music track's 180 s) or not a number is refused before
    # anything is paid for, and only to someone who may use the project. ``code`` lets the page word it.
    length_problem = target_duration_problem(request.brief)
    if length_problem:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": TARGET_DURATION_OUT_OF_RANGE, "message": length_problem},
        )

    # Handoff P0-2: a second start of work still running is refused (409 already_running), not charged twice.
    await refuse_if_running(request.project_id, "rc3_script", {"part_index": request.part_index})
    await enforce_spend(user.uid, "rc3_script")

    try:
        job = await create_once(
            request.project_id,
            "rc3_script",
            {"part_index": request.part_index},
            lambda: get_job_queue_service().create_rc3_script_job(request, user.uid),
        )
    except Rc3ScriptRefused as refused:
        # Audit RC3-03: a page that read an earlier story. A plain message: the page shows `detail` as is. Audit N3: the
        # reason goes in a header, so a page can word it in the producer's language; `detail` keeps its shape.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(refused), headers={"X-Rc3-Refusal": refused.reason}
        ) from refused
    await process_rc3_script_job.kiq(job.id)
    logger.info(f"[RC3-SCRIPT-API] Job {job.id} queued")

    return JobSubmitResponse(
        job_id=job.id,
        status=job.status,
        created_at=job.created_at,
    )


_EDIT_STATUS = {
    "run_not_found": status.HTTP_404_NOT_FOUND,
    "beat_not_found": status.HTTP_404_NOT_FOUND,
    "script_changed": status.HTTP_409_CONFLICT,
    "run_not_editable": status.HTTP_409_CONFLICT,
    "bad_category": status.HTTP_400_BAD_REQUEST,
}


async def _recheck_sources(
    project_id: str,
    run: dict,
    new_script: dict,
    paragraphs: list[dict[str, str]],
    script_digest: str,
    contract: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Audit P2: the run's ``sourceChecks`` made again for the edited script, or None to leave them as they are.

    Only with the switch on, on a run that has them, and with the glossary they were made with (same digest): the
    project's glossary may have changed since the run, and checks made with another glossary would not describe this
    run. Otherwise the old result stays, stamped with the old script, and the page shows it as out of date.
    Warn-only and fail-open: a failure here never refuses the edit.

    F1-02: with ``rc4_adaptation_rules_enabled`` also on, the recheck adds the adaptation rules, as the run does, given
    the fidelity contract the edit was checked against (``contract``). Off, the check is called exactly as before.
    """
    previous = run.get("sourceChecks") or {}
    if not get_settings().rc3_source_checks_enabled or not previous.get("glossaryDigest"):
        return None
    try:
        from app.core import rc3_source_checks

        glossary = ((await get_id_converter_service().get_data(project_id)) or {}).get("glossary") or []
        if rc3_source_checks.glossary_digest(glossary) != previous["glossaryDigest"]:
            logger.info(f"[RC3-SCRIPT-API] Run {run.get('id') or ''}: glossary changed; source checks left as stale")
            return None
        rules = (
            {"adaptation_rules": True, "contract": contract} if get_settings().rc4_adaptation_rules_enabled else {}
        )
        result = await asyncio.to_thread(
            rc3_source_checks.check, run.get("storyPack"), new_script, paragraphs, glossary, run.get("brief"), **rules
        )
        return rc3_source_checks.stamp(result, script_digest, glossary)
    except Exception:
        logger.warning("[RC3-SCRIPT-API] source checks could not be redone after the edit", exc_info=True)
        return None


def _edit_error(code: str, message: str = "", errors: list[str] | None = None) -> HTTPException:
    """422 unless the code has its own status. ``detail`` is ``{code, message, errors}``."""
    return HTTPException(
        status_code=_EDIT_STATUS.get(code, 422),
        detail={"code": code, "message": message or code, "errors": errors or []},
    )


@router.post("/edit", response_model=Rc3ScriptEditResponse)
async def edit_rc3_script(
    request: Rc3ScriptEditRequest,
    user: AuthenticatedUser,
) -> Rc3ScriptEditResponse:
    """Edit one beat's text/speaker, or reset to the model's script (#995).

    Synchronous and checked: the change is applied to a copy, run through the schema and
    ``check_script``, and written only if both pass. No job, credits or model call.
    """
    await require_project_access(request.project_id, user)  # Phase 0 P0-4e (SR-16)
    # #1072: an unknown ID is refused. A reset has none.
    category = request.category if not request.reset else None
    if category is not None and not rc3_corrections.is_category(category):
        raise _edit_error("bad_category", "Unknown correction category")
    service = get_rc3_run_service()
    run = await service.get_run(request.project_id, request.run_id)
    if run is None:
        raise _edit_error("run_not_found", f"RC3 run {request.run_id} not found")
    if run.get("status") != "ready":
        raise _edit_error("run_not_editable", "Only a ready run can be edited")
    if (run.get("views") or {}).get("scriptDigest") != request.base_digest:
        raise _edit_error("script_changed", "The script changed since it was loaded")

    script = run.get("script") or {}
    story_pack = run.get("storyPack") or {}
    entity_ids = [e["entity_id"] for e in story_pack.get("entities", [])]
    model_script = run.get("modelScript")

    try:
        if request.reset == "all":
            new_script, records = rc3_script.reset_all(script, model_script)
        elif request.reset == "beat":
            if not request.beat_id:
                raise _edit_error("beat_not_found", "reset=beat needs beat_id")
            new_script, records = rc3_script.reset_beat(script, model_script, request.beat_id)
        else:
            if not request.beat_id:
                raise _edit_error("beat_not_found", "beat_id is required")
            new_script, records = rc3_script.apply_beat_edit(
                script, request.beat_id, request.text, request.speaker, entity_ids
            )
    except rc3_script.Rc3ScriptEditError as exc:
        raise _edit_error(exc.code, str(exc))

    s3_key = (run.get("source") or {}).get("s3Key")
    try:
        text = await download_text_object(s3_key) if s3_key else ""
    except Exception as exc:
        logger.error(f"[RC3-SCRIPT-API] Source read failed for run {request.run_id}: {exc}")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={"code": "source_text_unavailable", "message": "Could not read the source text", "errors": []},
        )
    paragraphs = rc3_script.split_paragraphs(text, rc3_script.paragraph_split_mode(run))

    errors = rc3_script.validate("adaptation", contracts.wrap(new_script))
    if errors:
        raise _edit_error("check_failed", "The edit fails the script checks", errors)
    errors = rc3_script.run_check_script(new_script, paragraphs, story_pack, run.get("brief"))
    fidelity_refs: dict = {}
    fidelity_record: dict | None = None
    contract: dict | None = None
    if get_settings().rc3_fidelity_contract_enabled:
        # Audit P1.1: the same contract check as the run, so an edit cannot hide a fidelity error. Audit F2: chosen by
        # the run's rule (``select_contract``), so a contract made for another story is not checked against.
        stored = await service.get_fidelity_contract(
            request.project_id, (run.get("source") or {}).get("partIndex") or 0
        )
        contract, skipped = rc3_fidelity.select_contract(stored, rc3_fidelity.run_story(run, text))
        codes, fidelity_refs, fidelity_record = rc3_fidelity.run_fidelity(
            new_script, paragraphs, contract, skipped, rc3_script.entity_names(story_pack)
        )
        errors = sorted(set(errors) | set(codes))
    # Audit P0.3 (STY-06, UX-05): refuse only what the edit adds; keep what it did not fix.
    added = rc3_workflow.edit_check(run.get("checkErrors") or [], errors)
    if added:
        raise _edit_error("check_failed", "The edit adds check errors", added)
    located = rc3_script.run_check_error_refs(new_script, story_pack, paragraphs, run.get("brief"))
    refs = {code: located[code] for code in errors if code in located}
    refs.update(fidelity_refs)

    views = rc3_script.render_views(new_script, story_pack)
    source_checks = await _recheck_sources(
        request.project_id, run, new_script, paragraphs, views["scriptDigest"], contract=contract
    )
    try:
        appended = await service.apply_script_edit(
            request.project_id,
            request.run_id,
            request.base_digest,
            new_script,
            views,
            records,
            request.editor.model_dump(),
            request.reason,
            **({"category": category} if category is not None else {}),
            check_errors=errors,
            check_error_refs=refs,
            **({"source_checks": source_checks} if source_checks is not None else {}),
            **({"fidelity": fidelity_record} if fidelity_record is not None else {}),
        )
    except Rc3ScriptEditRefused as exc:
        raise _edit_error(exc.reason, str(exc))

    logger.info(
        f"[RC3-SCRIPT-API] Edit on run {request.run_id} by {user.uid}: {appended} record(s)"
    )
    return Rc3ScriptEditResponse(
        script_digest=views["scriptDigest"], views=views, edits_appended=appended
    )


@router.get("/models")
async def get_rc3_script_models(user: AuthenticatedUser) -> dict:
    """The models a script job would use, so the stage 40 model picker can name them.

    `default` is what a job with no `llm_provider` runs on (the deploy's story-adaptation provider and model);
    `choices` is the model each selectable provider resolves to. Same resolution as the worker
    (`rc3_script_generation._run_script`).
    """
    settings = get_settings()

    def resolve(override: str | None) -> tuple[str, str]:
        return resolve_stage_llm(
            "story_adaptation",
            settings.story_adaptation_llm_provider,
            settings.story_adaptation_llm_model,
            override,
        )

    default_provider, default_model = resolve(None)
    choices: dict[str, str] = {}
    for provider_id in SUPPORTED_PROVIDERS:
        try:
            choices[provider_id] = resolve(provider_id)[1]
        except ValueError:
            continue
    return {"default": {"provider": default_provider, "model": default_model}, "choices": choices}


@router.get("/{job_id}/status", response_model=Rc3ScriptJobStatusResponse)
async def get_rc3_script_job_status(
    job_id: str,
    user: AuthenticatedUser,
) -> Rc3ScriptJobStatusResponse:
    """Get the current status of an RC3 script job."""
    job = await _get_owned_job(job_id, user)

    error = None
    if job.error_code:
        error = JobError(
            code=job.error_code,
            message=job.error_message or "Unknown error",
            retryable=job.error_retryable or False,
        )

    return Rc3ScriptJobStatusResponse(
        job_id=job.id,
        status=job.status,
        progress=job.progress,
        run_id=job.id,
        error=error,
        created_at=job.created_at,
        updated_at=job.updated_at,
        completed_at=job.completed_at,
    )


@router.post("/{job_id}/cancel")
async def cancel_rc3_script_job(
    job_id: str,
    user: AuthenticatedUser,
) -> dict:
    """Request cancellation of an RC3 script job."""
    job = await _get_owned_job(job_id, user)

    cancelled = await get_job_queue_service().mark_cancellation_requested(job_id)
    if not cancelled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Job {job_id} cannot be cancelled (status: {job.status.value})",
        )

    logger.info(f"Cancellation requested for RC3 script job {job_id} by user {user.uid}")
    return {
        "job_id": job_id,
        "message": "Cancellation requested",
        "previous_status": job.status.value,
    }

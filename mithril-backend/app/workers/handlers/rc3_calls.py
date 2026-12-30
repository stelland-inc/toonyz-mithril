"""Shared RC3 structured-call helper (#980, #981).

One call against a package schema, recorded to S3 and onto a Firestore doc. The doc is the run
(`rc3Runs/{runId}`, RC3 01/02) or a direction (`rc3Runs/{runId}/directions/{id}`, RC3 03); the
recorder only needs an `update` callable and an S3 prefix, so both handlers share one copy of the
schema / provider-fallback switch.
"""

import asyncio
import contextlib
import json
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from app.core import credit_limit, rc3_script
from app.core.llm_stage_selection import resolve_max_output_tokens
from app.core.model_routing import Route, fixed_route, route_for_call, route_on, task_configured
from app.prompts.base import PromptTemplate
from app.prompts.rc3_english import english_siblings
from app.prompts.registry import ENGLISH_TEMPLATES
from app.providers.llm.base import CALL_ATTEMPTS, now_iso, record_attempt
from app.providers.llm.gemini import LEAST_THINKING_LEVEL
from app.services.cost_ledger import ledger_scope as cost_ledger_scope
from app.services.credits import get_credits_service, get_text_cost
from app.services.firestore import get_rc3_run_service
from app.services.s3 import upload_json_object

logger = logging.getLogger(__name__)

# 12-17 (OpenAI migration): OpenAI joins. A run records the provider and model that wrote it (Step 2), and Steps 4-6
# keep that provider; on OpenAI each stage then takes its own task's model and effort (``stage_route``).
SUPPORTED_PROVIDERS = ("gemini", "anthropic", "openai")
# Providers that take pictures and clips with the user text (Anthropic's path here is text only).
MEDIA_PROVIDERS = ("gemini", "openai")

# 12-17: every RC3 stage name -> its routed task (``app.core.model_routing``). A stage not listed (the Bible view
# check and read, whose paid plan fixes the model and the price the PD approved) runs on exactly what its caller
# passes. A caller may also name the task itself (``task=``), e.g. a visual check's escalation.
RC3_STAGE_TASKS: dict[str, str] = {
    "rc3_story_understanding": "story_understanding",
    "rc3_adaptation_script": "story_adaptation",
    "rc3_direction": "direction_analysis",
    "rc3_direction_editor": "direction_analysis",
    "rc3_staging": "direction_analysis",
    "rc3_story_reasoning": "story_reasoning",
    "rc3_character_cards": "story_reasoning",
    "rc3_place_plan": "story_reasoning",
    "rc3_storyboard": "storyboard_writing",
    "rc3_video_request": "storyboard_writing",
    "rc3_semantic_review": "content_review",
    "rc3_visual_qa": "visual_qa",
    "rc4_visual_facts": "visual_qa",
    "rc3_identity_crop": "visual_qa_character",
    "rc4_identity_drift_crop": "visual_qa_character",
    "rc3_sheet_card": "visual_qa_character",
    "rc3_people_check": "visual_qa_location",
    "rc3_place_record": "visual_qa_location",
}


def stage_route(stage: str, provider_id: str, model: str, task: str | None = None) -> Route:
    """The provider, model and effort one RC3 call runs on.

    The caller's ``(provider_id, model)`` is the run's (or the check's) choice. The stage's task decides only where
    that choice is OpenAI's (each stage then takes its own owner model and effort: Sol writes, Astra directs, Terra
    checks; Direction is fixed on Gemini 4 Neon, ``fixed_route``) or where ``<TASK>_PROVIDER``/``<TASK>_MODEL`` is set. A Gemini or Anthropic run keeps exactly its
    model, so ``AI_DEFAULT_PROVIDER=gemini`` changes nothing and an old run finishes on the provider that started it.
    """
    task = task or RC3_STAGE_TASKS.get(stage)
    if task is None:
        return Route(stage, provider_id, model, None, None)
    fixed = fixed_route(task)
    if fixed is not None:
        # 12-18: Direction (with its editor and staging passes) always runs on Gemini 4 Neon, whatever the run's
        # provider; an old run started on Astra or 3.8 Flash finishes its remaining Direction calls on Neon.
        return fixed
    if task_configured(task):
        # The task's own settings decide; the legacy handlers' pins of the same task are another group's (no legacy).
        return route_for_call(task, provider_id, model)
    if provider_id == "openai":
        return route_on(task, "openai", legacy=())
    return Route(task, provider_id, model, None, None)


# Output ceiling asked for on every call; clamped per model by resolve_max_output_tokens.
MAX_OUTPUT_TOKENS = 65536
# Gemini only: send the package schema through `response_json_schema`. Fallback if the
# provider rejects it is JSON mode with the schema in the prompt (plan step 5).
GEMINI_SCHEMA_FORMAT = "json_schema"


def _thinking_budget_for(model: str) -> int | None:
    """Gemini pro models reject thinking_budget=0; same rule Story Adaptation applies.

    D-5: the approved Gemini 3.x models get 0, which the Gemini provider sends as the
    thinking level D-5 sets for each model (``LEAST_THINKING_LEVEL``: medium on
    gemini-3.8-flash), never as a thinking-off budget.
    """
    if model in LEAST_THINKING_LEVEL:
        return 0
    return None if "pro" in model.lower() else 0


class RunStoppedError(Exception):
    """End the job early; the failure is already recorded on the doc."""


class OutputLanguageUnavailableError(Exception):
    """The project could not be read, so the stage's language is unknown."""


OUTPUT_LANGUAGE_UNAVAILABLE = "output_language_unavailable"


async def output_language(recorder: "CallRecorder") -> str:
    """#1122 D5: ``"en"`` when the recorder's project writes in English, else ``"ko"``. Read once per recorder.

    A recorder without a job (probes, bible reads) is Korean. A project that cannot be read raises
    ``OutputLanguageUnavailableError``: a silent Korean fallback would pay for a run in the wrong language.
    """
    if recorder.job is None:
        return "ko"
    if recorder.output_language is None:
        try:
            project = await get_rc3_run_service().get_project(recorder.job.project_id)
        except Exception as exc:
            raise OutputLanguageUnavailableError(f"{type(exc).__name__}: {exc}") from exc
        if project is None:
            raise OutputLanguageUnavailableError("the project does not exist")
        recorder.output_language = "en" if project.get("outputLanguage") == "en" else "ko"
    return recorder.output_language


async def stage_template(recorder: "CallRecorder", template: Any) -> Any:
    """The template to send: the English sibling for an English project, else ``template`` as it is.

    A template with no sibling (bible, identity, place, sheet card, visual QA) never reads the project.
    """
    # A template that a switch's block was added to is not in the registry: its sibling is made from it, or an English
    # project would be written in Korean (found 2026-12-19 with the place plan's and the shot start's blocks).
    sibling = ENGLISH_TEMPLATES.get(template.id) or (
        english_siblings([template]).get(template.id) if isinstance(template, PromptTemplate) else None)
    if sibling is None or await output_language(recorder) != "en":
        return template
    return sibling


# 12-17 (cost ledger): ``with ledger_scope(record): await book_rc3_cost(...)`` books with ``record`` (see
# ``cost_ledger.ledger_scope``: a scope, so the many tests that stand in for ``book_rc3_cost`` keep working unchanged).
ledger_scope = cost_ledger_scope


async def _book_record(job: Any, provider_id: str, record: Any) -> None:
    """Book one charged record through ``book_rc3_cost`` with the call shape the callers have always used."""
    with ledger_scope(record):
        if record.is_estimate:
            await book_rc3_cost(job, provider_id, record.cost_usd, estimated=True)
        else:
            await book_rc3_cost(job, provider_id, record.cost_usd)


async def book_rc3_cost(
    job: Any,
    provider_id: str,
    cost_usd: float,
    *,
    estimated: bool = False,
    ledger: Any = None,
) -> None:
    """#1014: book one paid RC3 call on the credits ledger. Never raises.

    Record-only and fail-open: a ledger error is logged and swallowed so it can never fail
    or change the job it is measuring.

    12-17 (cost ledger): ``ledger`` is the call's ``cost_ledger.CostRecord`` (model, usage, task, shot, attempt);
    ``record_credit`` writes it, and charges nothing when the same operation was already booked. Without it the
    record of the enclosing ``ledger_scope`` is used, else the booking still gets a plain ledger record.
    """
    scope = cost_ledger_scope(ledger) if ledger is not None else contextlib.nullcontext()
    try:
        with scope:
            await get_credits_service().record_credit(
                user_id=job.user_id,
                project_id=job.project_id,
                job_id=job.id,
                job_type=job.type.value,
                provider_id=provider_id,
                cost_usd=cost_usd,
                estimated=estimated,
                # A person's own action pays with no job document: updating one failed after the ledger was already
                # written, and the log said the cost was not booked (Guardians ep.1, identity crops).
                **({"update_job_doc": False} if getattr(job, "has_document", True) is False else {}),
            )
    except Exception:
        logger.warning(
            f"[RC3] failed to book credit for job {getattr(job, 'id', None)}", exc_info=True
        )


async def book_rc3_records(job: Any, records: list[Any], booking_provider_id: str | None = None) -> None:
    """12-17: book each ``cost_ledger`` record of one call: a charged one on the credits (with its ledger record), an
    uncharged or unknown one on the ledger alone. Never raises."""
    from app.services import cost_ledger

    for record in records:
        try:
            if record.charged:
                await _book_record(job, booking_provider_id or record.provider, record)
            else:
                await cost_ledger.record_operation(record)
        except Exception:
            logger.warning(f"[RC3] failed to book {getattr(record, 'operation_id', None)}", exc_info=True)


async def book_rc3_call(
    job: Any,
    *,
    provider_id: str,
    model: str,
    task: str,
    usage: Any,
    attempts: list[dict[str, Any]] | None = None,
    call_key: str | None = None,
    scene_id: str | None = None,
    shot_id: str | None = None,
) -> None:
    """12-17 (cost ledger, CONTRACTS §6): book one RC3 text or vision call, one ledger record per attempt.

    ``attempts`` is the provider's attempt list (``StageCall.attempts``, filled through ``CALL_ATTEMPTS``): retries,
    the Gemini JSON repair and failed attempts each a record; a failed attempt is charged only by the ledger's failure
    rule. When no attempt carries usage, the call's ``usage`` is its last completed attempt's; with no attempts at all
    the call is booked from ``usage`` as before (nothing when there is none).

    The credits see the same bookings as before for a call that reports no attempts: ``"{provider}_text"`` at
    ``get_text_cost`` (an unpriced model keeps that booking; the ledger record carries the flagged estimate). ``call_key``
    (the recorder's S3 key) makes the records readable; a fresh suffix keeps two calls of one stage apart, and an
    attempt with the provider's request id is keyed on that id. Never raises."""
    from app.services import cost_ledger

    if job is None:
        return
    try:
        key = f"{call_key or task}#{uuid.uuid4().hex[:12]}"
        ctx = cost_ledger.CostContext.from_job(job, task=task, call_key=key, scene_id=scene_id, shot_id=shot_id)
        listed = [dict(a) for a in attempts or [] if isinstance(a, dict)]
        completed = [a for a in listed if a.get("status") == "completed"]
        if usage is not None and completed and not any(a.get("usage") is not None for a in completed):
            completed[-1]["usage"] = usage  # the call's usage is its completed attempt's
        records = cost_ledger.records_from_attempts(ctx, listed, provider=provider_id, model=model, task=task,
                                                    source="rc3_call")
        if usage is not None and not completed:
            # No attempt list (a provider that does not report attempts): the call as one record, as before.
            records.append(cost_ledger.text_record(ctx, provider=provider_id, model=model, usage=usage, task=task,
                                                   attempt=len(listed) + 1, source="rc3_call"))
    except Exception:
        logger.warning(f"[RC3] could not build the ledger records of {task}", exc_info=True)
        if usage is not None:
            u = cost_ledger.token_usage(usage)
            await book_rc3_cost(job, f"{provider_id}_text", get_text_cost(
                model, u.input_tokens or 0, u.output_tokens or 0, u.thinking_tokens or 0))
        return
    for record in records:
        if not record.charged:
            await cost_ledger.record_operation(record)
            continue
        tokens = cost_ledger.token_usage({"input_tokens": record.input_tokens, "output_tokens": record.output_tokens,
                                          "thinking_tokens": record.thinking_tokens})
        # The credits are charged what they always were for this usage (``get_text_cost``); the ledger keeps its own
        # figure (the cached rate, the long-context tier, an unpriced model's flagged estimate).
        amount = get_text_cost(record.model or model, tokens.input_tokens or 0, tokens.output_tokens or 0,
                               tokens.thinking_tokens or 0) if record.cost_source != cost_ledger.PROVIDER_USAGE \
            else record.cost_usd
        with ledger_scope(record):
            await book_rc3_cost(job, f"{record.provider}_text", amount)


def image_call() -> dict[str, Any]:
    """Audit P2.2 (VIS-24): the last image call's model, token usage and real cost, for the ledger and
    the doc. Read right after ``generate_image`` in the same task.

    12-17 (cost ledger): the cost comes from ``cost_ledger.image_quote`` (OpenAI's text and picture input priced
    apart when the provider reports the split). The provider's request id, the input split and its attempt list
    are added only when the provider reported them, so a Gemini call's dict keeps its shape."""
    from app.core.image_models import GEMINI_IMAGE_PRO_MODEL
    from app.providers.image.gemini import IMAGE_MODEL_USED, IMAGE_USAGE
    from app.services import cost_ledger
    from app.services.credits import (
        IMAGE_INPUT_PICTURE_USD,
        OPENAI_IMAGE_TOKEN_PRICING,
        image_call_cost,
    )

    usage = IMAGE_USAGE.get() or {}
    model = usage.get("model") or IMAGE_MODEL_USED.get() or GEMINI_IMAGE_PRO_MODEL
    call: dict[str, Any] = {
        "model": model,
        "inputTokens": usage.get("inputTokens"),
        "outputTokens": usage.get("outputTokens"),
        "thoughtTokens": usage.get("thoughtTokens"),
    }
    for key in ("inputTextTokens", "inputImageTokens", "cachedInputTokens", "inputImages", "requestId", "size"):
        if usage.get(key) is not None:
            call[key] = usage[key]
    # 12-17: OpenAI's provider may book its own exact cost; else an OpenAI picture is priced with its text and picture
    # input apart (``image_quote``), and any other model exactly as before (``image_call_cost``).
    if usage.get("costUsd") is not None:
        call["costUsd"] = usage["costUsd"]
    elif model in OPENAI_IMAGE_TOKEN_PRICING or model in IMAGE_INPUT_PICTURE_USD:
        call["costUsd"] = cost_ledger.image_quote(model, {**usage, **call}).cost_usd
    else:
        call["costUsd"] = image_call_cost(
            model, usage.get("inputTokens"), usage.get("outputTokens"), usage.get("thoughtTokens"))
    if isinstance(usage.get("attempts"), list):
        # 12-18: a keyframe writes this dict to its frame doc, and Firestore stores no ``Usage`` object: each attempt's
        # usage as a plain dict (every ledger reader takes either shape).
        call["attempts"] = [_stored_attempt(a) for a in usage["attempts"]]
    return call


def _stored_attempt(attempt: Any) -> Any:
    """One §6 attempt with its ``usage`` as a plain dict, so the call can be written to Firestore as it is."""
    import dataclasses

    usage = attempt.get("usage") if isinstance(attempt, dict) else None
    if usage is None or isinstance(usage, dict) or not dataclasses.is_dataclass(usage):
        return attempt
    return {**attempt, "usage": dataclasses.asdict(usage)}


def image_ledger(job: Any, provider_id: str, *, task: str, call: dict[str, Any] | None = None,
                 call_key: str | None = None, shot_id: str | None = None, ctx: Any = None) -> Any:
    """12-17: the ``cost_ledger`` record of the image call just drawn (``image_call()``), for a ``ledger=`` argument
    of a booking that charges ``call["costUsd"]``. Its attempt is the completed one; None when it cannot be built
    (the booking then keeps its plain record)."""
    from app.services import cost_ledger

    try:
        call = call if call is not None else image_call()
        context = ctx or cost_ledger.CostContext.from_job(job, task=task, call_key=call_key, shot_id=shot_id)
        records = cost_ledger.image_records(context, call, provider=provider_id.split("_")[0], task=task,
                                            call_key=call_key, source="image_call")
        done = [r for r in records if r.charged]
        if not done:
            return None
        record = done[-1]
        # the booking charges the provider's own figure when it gave one
        if call.get("costUsd") is not None and record.actual_cost_usd is not None:
            record.actual_cost_usd = record.estimated_cost_usd = float(call["costUsd"])
        return record
    except Exception:
        logger.warning("[RC3] could not build the image ledger record", exc_info=True)
        return None


async def book_rc3_image_failures(job: Any, provider_id: str, *, task: str, call_key: str | None = None) -> None:
    """12-17: after a failed draw, write the provider's failed attempts (``IMAGE_USAGE["attempts"]``) to the ledger;
    one charged by the failure rule (usage returned) is booked. Nothing when the provider listed no attempts (each
    draw starts by clearing ``IMAGE_USAGE``, so an earlier draw's attempts are never read again). Never raises."""
    from app.providers.image.gemini import IMAGE_USAGE
    from app.services import cost_ledger

    try:
        usage = IMAGE_USAGE.get() or {}
        attempts = [a for a in (usage.get("attempts") or []) if isinstance(a, dict) and a.get("status") != "completed"]
        if not attempts:
            return
        ctx = cost_ledger.CostContext.from_job(job, task=task, call_key=call_key)
        records = cost_ledger.image_records(ctx, {**usage, "attempts": attempts}, provider=provider_id.split("_")[0],
                                            task=task, call_key=call_key, source="image_call")
    except Exception:
        logger.warning("[RC3] could not read the failed image attempts", exc_info=True)
        return
    await book_rc3_records(job, records, booking_provider_id=provider_id)


class CallRecorder:
    """Accumulates a doc's `calls` list and writes it after every call.

    ``job`` (#1014) enables credit booking in ``call_stage``; ``None`` books nothing.
    """

    def __init__(
        self,
        s3_prefix: str,
        update: Callable[[dict[str, Any]], Awaitable[None]],
        job: Any = None,
    ) -> None:
        self.s3_prefix = s3_prefix
        self.update = update
        self.job = job
        self.calls: list[dict[str, Any]] = []
        self.output_language: str | None = None  # read on first use (``output_language``)

    async def record_call(
        self,
        *,
        stage: str,
        file_name: str,
        prompt_version: str,
        request: dict[str, Any],
        reply: Any,
        usage: dict[str, int] | None,
        latency_ms: int,
        status: str,
        error: str | None,
    ) -> None:
        s3_key = f"{self.s3_prefix}/{file_name}"
        await upload_json_object(
            s3_key,
            {"stage": stage, "request": request, "response": reply, "error": error},
        )
        self.calls.append(
            {
                "stage": stage,
                "s3Key": s3_key,
                "promptVersion": prompt_version,
                "usage": usage,
                "latencyMs": latency_ms,
                "status": status,
            }
        )
        await self.update({"calls": self.calls})


SCRIPT_CHANGED = "script_changed"
SCRIPT_CHANGED_MESSAGE = (
    "script_changed: the script was edited while this job ran, so its output was not saved"
)


async def spend_decision(
    user_id: str, estimate_usd: float, exclude_job_id: str | None = None
) -> "credit_limit.SpendDecision":
    """#1053 S9, S10a: may this account spend ``estimate_usd``? Admins always may.

    The account's other unfinished RC3 jobs are held against the balance; ``exclude_job_id`` is
    the job asking, which is itself unfinished.
    """
    from app.services.rc3_inflight import committed_usd

    service = get_credits_service()
    if await service.is_admin(user_id):
        return credit_limit.SpendDecision(True, None, None, estimate_usd)
    doc = await service.get_user_summary(user_id)
    committed = await committed_usd(user_id, exclude_job_id) if credit_limit.has_grant(doc) else 0.0
    return credit_limit.check(doc, False, estimate_usd, committed)


async def script_changed_since(
    runs: Any, project_id: str, run_id: str, direction_doc: dict[str, Any]
) -> bool:
    """#995 D7: True when a PD edit moved the run's script digest past the direction's.

    Re-reads the run, so call it just before the final write. Fails open (False) when the
    run or either digest is missing: only a real mismatch fails a paid job.
    """
    run = await runs.get_run(project_id, run_id)
    return not rc3_script.direction_is_current(run or {}, direction_doc)


DIRECTION_CHANGED = "direction_changed"
DIRECTION_CHANGED_MESSAGE = (
    "direction_changed: the direction was edited while this job ran, so its output was not saved"
)


async def direction_changed_since(
    runs: Any, project_id: str, run_id: str, direction_id: str, pinned_digest: str | None
) -> bool:
    """#996 D9: True when a PD edit moved the direction's digest past the one the job pinned.

    Re-reads the direction, so call it just before the final write. Fails open (False) when
    the direction or either digest is missing: only a real mismatch fails a paid job.
    """
    direction = await runs.get_direction(project_id, run_id, direction_id)
    current = (direction or {}).get("directionDigest")
    if not current or not pinned_digest:
        return False
    return current != pinned_digest


STORYBOARD_CHANGED_MESSAGE = (
    "storyboard_changed: the storyboard was edited while this job ran, so its output was not saved"
)


async def storyboard_changed_since(
    runs: Any,
    project_id: str,
    run_id: str,
    direction_id: str,
    storyboard_id: str,
    pinned_digest: str | None,
) -> bool:
    """#997 D8: True when a PD edit moved the storyboard's digest past the one the job pinned.

    Re-reads the storyboard, so call it just before the final write. Fails open (False) when
    the storyboard or either digest is missing, like ``direction_changed_since``.
    """
    storyboard = await runs.get_storyboard(project_id, run_id, direction_id, storyboard_id)
    current = (storyboard or {}).get("storyboardDigest")
    if not current or not pinned_digest:
        return False
    return current != pinned_digest


async def shot_frame_changed_since(
    runs: Any,
    project_id: str,
    run_id: str,
    direction_id: str,
    storyboard_id: str,
    frame: dict[str, Any],
) -> bool:
    """#1026 S8: True when this shot's own frame text moved past the text its image was drawn from.

    Re-reads the storyboard, so call it just before the final write. An edit to any other shot
    does not count: the clip keeps its paid render. Fails open (False) when the storyboard is
    missing, like ``storyboard_changed_since``.
    """
    from app.core import rc3_video

    storyboard = await runs.get_storyboard(project_id, run_id, direction_id, storyboard_id)
    if not storyboard:
        return False
    return not rc3_video.frame_image_current(frame, storyboard)


def _with_media(text: str, media: list[tuple[bytes, str]]) -> list[dict[str, Any]]:
    """Gemini contents in the SDK's dict form: the user text, then each attachment in order."""
    parts: list[dict[str, Any]] = [{"text": text}]
    parts.extend({"inline_data": {"data": data, "mime_type": mime}} for data, mime in media)
    return [{"role": "user", "parts": parts}]
SHOT_INPUT_CHANGED = "shot_input_changed"
SHOT_INPUTS_CHANGED_MESSAGE = (
    "shot_input_changed: this shot's own inputs were edited while the job ran, so its output "
    "was not saved"
)


def per_shot_storyboard(storyboard_doc: dict[str, Any]) -> bool:
    """#1027 S13: a storyboard that pins ``shotDirections`` leaves the whole-direction check.

    Its direction can change after it was made (a #996 shot edit keeps it current), so the digest
    it pinned stops being the direction's for good. Frame and clip jobs on it check their own
    inputs instead. A storyboard made before #1027 keeps the digest check.
    """
    return isinstance((storyboard_doc or {}).get("shotDirections"), dict)


async def frame_inputs_changed(
    runs: Any,
    project_id: str,
    run_id: str,
    direction_id: str,
    storyboard_id: str,
    shot_id: str,
    used_prompt: str,
    used_references: list[dict[str, Any]],
) -> bool:
    """#1027 S13: True when this frame's own text or sheets moved past what the draw used.

    Re-reads the storyboard and the direction, so call it just before the final write. An edit to
    any other shot, or to a sheet this frame does not use, does not count. Fails open (False) when
    a document is missing, like ``storyboard_changed_since``.
    """
    from app.core import rc3_storyboard, rc3_video
    from app.services.firestore import live_asset_sources

    storyboard = await runs.get_storyboard(project_id, run_id, direction_id, storyboard_id)
    direction = await runs.get_direction(project_id, run_id, direction_id)
    if not storyboard or not direction:
        return False
    source = next(
        (f for f in (storyboard.get("storyboard") or {}).get("frames") or [] if f.get("shot_id") == shot_id),
        None,
    )
    if source is None:
        return False
    sources = await live_asset_sources(runs, project_id, direction)
    now = rc3_storyboard.frame_request(source, sources)
    return now["prompt"] != used_prompt or rc3_video._reference_pairs(
        now["references"]
    ) != rc3_video._reference_pairs(used_references)


async def clip_inputs_changed(
    runs: Any,
    project_id: str,
    run_id: str,
    direction_id: str,
    storyboard_id: str,
    plan_id: str,
    shot_id: str,
    used_request: dict[str, Any],
    used_line: str | None,
) -> bool:
    """#1027 S13: True when this clip's own prompt, sheets or spoken line moved past what it used.

    Re-reads the plan, direction and run, so call it just before the final write. Its own frame
    is checked separately (``shot_frame_changed_since``). An edit to another shot does not count.
    Fails open (False) when a document is missing.
    """
    from app.core import rc3_dialogue, rc3_video
    from app.services.firestore import live_asset_sources

    plan_doc = await runs.get_video_plan(project_id, run_id, direction_id, storyboard_id, plan_id)
    direction_doc = await runs.get_direction(project_id, run_id, direction_id)
    run = await runs.get_run(project_id, run_id)
    if not plan_doc or not direction_doc or not run:
        return False
    plan_job = next(
        (j for j in (plan_doc.get("plan") or {}).get("jobs") or [] if j["shot_ids"][0] == shot_id),
        None,
    )
    prompt = rc3_video.current_prompt(plan_doc, shot_id)
    if plan_job is None or prompt is None:
        return False
    if prompt != used_request.get("providerPrompt"):
        return True
    frame = {"imageKey": (used_request.get("startImage") or {}).get("imageKey")}
    sources = await live_asset_sources(runs, project_id, direction_doc)
    now = rc3_video.clip_request(plan_job, frame, sources, prompt)["references"]
    if rc3_video._reference_pairs(now) != rc3_video._reference_pairs(used_request.get("references")):
        return True
    line = rc3_dialogue.spoken_line(
        plan_job, direction_doc.get("direction") or {}, run.get("script") or {}
    )
    return line != used_line


@dataclass(frozen=True)
class StageCall:
    """One model call's outcome, before any booking or recording (#1078 S5).

    ``error`` is set when the provider raised or the reply failed the schema check; ``reply`` may still hold the raw
    reply then, as the recorded call shows it.
    """

    request: dict[str, Any]
    reply: Any
    usage: dict[str, int] | None
    latency_ms: int
    error: str | None
    # 12-17: what the call ran on (after ``stage_route``) and the provider's attempts (CONTRACTS §6), for the ledger.
    provider_id: str = ""
    model: str = ""
    attempts: list[dict[str, Any]] = field(default_factory=list)


def _usage_fields(raw_usage: Any) -> dict[str, int]:
    """The recorded usage of one call (the provider's ``Usage``)."""
    return {
        "inputTokens": raw_usage.input_tokens,
        "outputTokens": raw_usage.output_tokens,
        # Gemini thoughts: billed at the output rate, not in outputTokens (0 elsewhere).
        "thinkingTokens": getattr(raw_usage, "thinking_tokens", 0),
        "totalTokens": raw_usage.total_tokens,
    }


async def ask_stage(
    *,
    provider: Any,
    provider_id: str,
    model: str,
    api_key: str,
    template: Any,
    stage: str,
    schema_name: str,
    payload: dict[str, Any],
    schema: dict[str, Any] | None = None,
    validator: Callable[[Any], list[str]] | None = None,
    media: list[tuple[bytes, str]] | None = None,
    task: str | None = None,
) -> StageCall:
    """Render, call the provider, check the schema. Books, records and raises nothing (#1078 S5).

    12-17: the call runs where ``stage_route`` sends it (``task`` names the routed task when the stage alone does
    not); ``StageCall.provider_id``/``model`` say what it ran on and ``attempts`` holds the provider's attempts."""
    route = stage_route(stage, provider_id, model, task)
    if media and route.provider != "gemini" and provider_id == "gemini" and any(
            str(mime).startswith("video/") for _, mime in media):
        # A clip needs Gemini (Chat Completions takes no video): the caller's Gemini call stands, said in the log.
        logger.info(f"[RC3] {stage}: a video attachment keeps {model} on gemini (the route says {route.provider})")
        route = Route(route.task, provider_id, model, None, None)
    if route.provider != provider_id:
        from app.providers.llm import get_llm_provider

        provider = get_llm_provider(route.provider)
    provider_id, model = route.provider, route.model
    system_text = template.render()
    user_text = json.dumps(payload, ensure_ascii=False)
    extra: dict[str, Any] = {"schema_format": GEMINI_SCHEMA_FORMAT} if provider_id == "gemini" else {}
    if schema is not None:
        schema = (
            {k: v for k, v in schema.items() if k != "$schema"} if provider_id == "gemini" else schema
        )
    else:
        schema = rc3_script.request_schema(schema_name, provider_id)
    request = {
        "provider": provider_id,
        "model": model,
        "system": system_text,
        "user": payload,
        "schema": schema,
    }
    if media:
        request["media"] = [{"mimeType": mime, "bytes": len(data)} for data, mime in media]
    if route.reasoning_effort is not None:
        request["reasoningEffort"] = route.reasoning_effort
        extra["reasoning_effort"] = route.reasoning_effort
    if provider_id == "openai":
        # RC3 checks the reply itself (validator / package schema), as on Gemini: the provider returns it unchecked,
        # so a reply that fails is still recorded and booked (#1014). Package schemas use allOf: never strict.
        extra["validate_reply"] = False

    started = time.monotonic()
    reply: Any = None
    usage: dict[str, int] | None = None
    error: str | None = None
    attempts: list[dict[str, Any]] = []
    # CONTRACTS §6: the provider records its attempts here (through CALL_ATTEMPTS, so the call's arguments stay exactly
    # as before: the off-baseline goldens hash them).
    attempts_token = CALL_ATTEMPTS.set(attempts)
    call_started_at = now_iso()
    try:
        if media and provider_id not in MEDIA_PROVIDERS:
            raise ValueError(f"attached media needs the gemini or openai provider, not {provider_id}")
        reply, raw_usage = await provider.generate_structured(
            model,
            # The user text, then each attachment in order: the OpenAI provider maps these Gemini-style parts to
            # its own, in the same order.
            _with_media(user_text, media) if media else user_text,
            schema,
            api_key=api_key,
            system_instruction=system_text,
            max_output_tokens=resolve_max_output_tokens(model, MAX_OUTPUT_TOKENS),
            thinking_budget=_thinking_budget_for(model),
            meta={"stage": stage, "prompt_version": template.version},
            **extra,
        )
        usage = _usage_fields(raw_usage)
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        logger.exception(f"[RC3] {stage} provider call failed")
        # A reply the provider received but could not use (refused, cut off, not JSON) was billed: its usage and
        # text ride on the error, so call_stage books and records the call (#1014).
        billed = getattr(exc, "usage", None)
        if billed is not None and hasattr(billed, "input_tokens"):
            usage = _usage_fields(billed)
            reply = getattr(exc, "raw_text", None)
    except asyncio.CancelledError as exc:
        # 12-18: a caller's time limit (``asyncio.wait_for`` around ``call_stage``) or a job cancel stops the call. The
        # attempts already made were billed and the one in flight may have been: they ride on the cancellation so
        # ``call_stage`` still books them (the in-flight one as a timeout: no cost, a note that it may be charged).
        record_attempt(attempts, provider=provider_id, model=model,
                       started_at=(attempts[-1].get("ended_at") if attempts else None) or call_started_at,
                       error="cancelled by the caller before the provider answered", error_kind="timeout")
        exc.rc3_attempts = list(attempts)  # type: ignore[attr-defined]
        exc.rc3_route = (provider_id, model)  # type: ignore[attr-defined]
        raise
    finally:
        CALL_ATTEMPTS.reset(attempts_token)

    latency_ms = int((time.monotonic() - started) * 1000)

    if error is None:
        try:
            schema_errors = validator(reply) if validator else rc3_script.validate(schema_name, reply)
        except Exception as exc:
            # Still a billed call: report it as the call's error so call_stage books and records it.
            logger.exception(f"[RC3] {stage} schema check raised")
            schema_errors = [f"{type(exc).__name__}: {exc}"]
        if schema_errors:
            error = "Reply does not match the schema: " + ", ".join(schema_errors[:10])
    return StageCall(request=request, reply=reply, usage=usage, latency_ms=latency_ms, error=error,
                     provider_id=provider_id, model=model, attempts=attempts)


async def call_stage(
    recorder: CallRecorder,
    *,
    provider: Any,
    provider_id: str,
    model: str,
    api_key: str,
    template: Any,
    stage: str,
    schema_name: str,
    file_name: str,
    payload: dict[str, Any],
    schema: dict[str, Any] | None = None,
    validator: Callable[[Any], list[str]] | None = None,
    media: list[tuple[bytes, str]] | None = None,
    task: str | None = None,
) -> dict[str, Any]:
    """One structured call. Returns the full-schema-valid reply, else records and raises RunStoppedError.

    ``ask_stage`` plus today's side effects: books the cost, records the call (request, reply, usage,
    latency) in every outcome, and stops the run on an error. ``schema`` and ``validator`` let a
    Mithril-owned stage (batch 3 staging) use its own schema; without them the package schema
    ``schema_name`` is sent and checked, as before. ``media`` (batch 6; Gemini, and OpenAI for pictures)
    attaches images or a clip after the user text, as ``(bytes, mime type)``; the recorded request lists
    their types and sizes, not the bytes. ``task`` (12-17) names the routed task when the stage alone
    does not (``stage_route``).

    #1122: a project that writes in English is sent the template's English sibling, and its version is recorded.
    """
    try:
        template = await stage_template(recorder, template)
    except OutputLanguageUnavailableError as exc:
        logger.warning(f"[RC3] {stage}: could not read the output language: {exc}")
        await recorder.update(
            {"status": "failed", "error": {"stage": stage, "message": OUTPUT_LANGUAGE_UNAVAILABLE}}
        )
        raise RunStoppedError(OUTPUT_LANGUAGE_UNAVAILABLE) from exc
    try:
        result = await ask_stage(
            provider=provider,
            provider_id=provider_id,
            model=model,
            api_key=api_key,
            template=template,
            stage=stage,
            schema_name=schema_name,
            payload=payload,
            schema=schema,
            validator=validator,
            media=media,
            task=task,
        )
    except asyncio.CancelledError as exc:
        # 12-18: a cancelled call (a time limit around this call, a cancelled job) is still booked, one record per
        # attempt, before the cancellation goes on (``book_rc3_call`` never raises).
        attempts = getattr(exc, "rc3_attempts", None)
        if recorder.job is not None and attempts:
            ran_on, ran_model = getattr(exc, "rc3_route", (provider_id, model))
            await book_rc3_call(recorder.job, provider_id=ran_on, model=ran_model, task=stage, usage=None,
                                attempts=attempts, call_key=f"{getattr(recorder, 's3_prefix', '')}/{file_name}")
        raise
    usage = result.usage
    # 12-17: the provider and model the call actually ran on (``stage_route`` may differ from the caller's).
    provider_id, model = result.provider_id or provider_id, result.model or model
    # #1014: the provider billed these tokens whether or not the reply passes the schema.
    if recorder.job is not None:
        # 12-17 (cost ledger): one record per attempt (CALL_ATTEMPTS), the failed ones included; a call that
        # reports no attempts is booked from its usage exactly as before.
        await book_rc3_call(recorder.job, provider_id=provider_id, model=model, task=stage, usage=usage,
                            attempts=result.attempts, call_key=f"{getattr(recorder, 's3_prefix', '')}/{file_name}")

    await recorder.record_call(
        stage=stage,
        file_name=file_name,
        prompt_version=template.version,
        request=result.request,
        reply=result.reply,
        usage=usage,
        latency_ms=result.latency_ms,
        status="failed" if result.error else "ok",
        error=result.error,
    )
    if result.error:
        await recorder.update({"status": "failed", "error": {"stage": stage, "message": result.error}})
        raise RunStoppedError(result.error)
    return result.reply


async def state_sources(
    runs: Any,
    project_id: str,
    direction_doc: dict[str, Any] | None,
    shot_id: str,
    enabled: bool,
    base: dict[str, dict[str, Any]] | None = None,
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """W4: ``(asset sources for this shot, its lasting states)``. Approved state sheets replace
    identity sheets and a destroyed object loses its image; without the gate, states or a readable
    sheet list, the direction's sources are returned as they are (fail-open).

    ``base`` (#1027 S9): the sources to start from, the sheets read live; else the direction's snapshot."""
    from app.core import rc3_state_refs

    sources = base if base is not None else (direction_doc or {}).get("assetSources") or {}
    states = ((direction_doc or {}).get("shotStates") or {}).get(shot_id) or [] if enabled else []
    if not states:
        return sources, []
    try:
        sheets = await runs.list_state_sheets(project_id)
    except Exception:
        logger.warning(f"[RC3] could not read the state sheets of {project_id}", exc_info=True)
        sheets = []
    return rc3_state_refs.sources_for_shot(sources, states, sheets), states


async def zone_view_sources(
    runs: Any,
    project_id: str,
    direction_doc: dict[str, Any] | None,
    shot_id: str,
    sources: dict[str, dict[str, Any]],
    enabled: bool,
    first_frame: bool = False,
    skip_stale: bool = False,
    locked: frozenset[str] | set[str] = frozenset(),
) -> dict[str, dict[str, Any]]:
    """Intent rc3-one-background-for-every-zone: each background swapped to the view that fits the
    zone on screen. Without the gate, a place, or a readable background list, ``sources`` as they
    are (fail-open). R0.4: ``skip_stale`` and ``locked`` as ``rc3_zone_views.sources_for_shot``."""
    from app.core import rc3_scene_graph, rc3_zone_views

    if not enabled:
        return sources
    places = rc3_scene_graph.places_for_shot(direction_doc, shot_id, first_frame=first_frame)
    if not places:
        return sources
    try:
        backgrounds = await runs.list_backgrounds(project_id)
    except Exception:
        logger.warning(f"[RC3] could not read the backgrounds of {project_id}", exc_info=True)
        return sources
    return rc3_zone_views.sources_for_shot(sources, backgrounds, places, skip_stale=skip_stale, locked=locked)


async def ability_parts(
    runs: Any, project_id: str, direction_doc: dict[str, Any] | None, shot_id: str, enabled: bool
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """W7: ``(this shot's ability uses, the series' profiles)``; nothing without the gate or uses,
    and no profiles when they cannot be read (fail-open)."""
    uses = ((direction_doc or {}).get("abilityUses") or {}).get(shot_id) or [] if enabled else []
    if not uses:
        return [], []
    try:
        return uses, await runs.list_abilities(project_id)
    except Exception:
        logger.warning(f"[RC3] could not read the abilities of {project_id}", exc_info=True)
        return uses, []
# --------------------------------------------------------------------------- carry-over (#1027)


def _stamp(doc: dict[str, Any]) -> float:
    created = doc.get("createdAt")
    return created.timestamp() if hasattr(created, "timestamp") else 0.0


async def carry_frames(
    runs: Any,
    project_id: str,
    run_id: str,
    direction_id: str,
    storyboard_id: str,
    storyboard_doc: dict[str, Any],
    sources: dict[str, dict[str, Any]],
    scene_texts: dict[str, dict[str, str]] | None = None,
    skip: set[str] | None = None,
    staged: dict[str, Any] | None = None,
) -> list[str]:
    """#1027 S14: copy approved, current frames of an earlier storyboard whose inputs are identical.

    Call after the new storyboard is stored. A frame that cannot be written is simply not carried (a
    person may draw it). ``skip``: shots the fact gate holds, which take no picture from anywhere.

    #1037 D9: with ``scene_texts`` (gate on) a frame also needs the same ``sceneText`` record. Stage 2F: with ``staged``
    (``rc4_staging_versions.staged`` of this Direction) one drawn from other positions is not copied.
    """
    from app.core import rc3_carry, rc3_storyboard, rc3_video, rc4_staging_versions
    from app.services import rc3_places

    settings_doc = storyboard_doc.get("imageSettings") or {}
    aspect = settings_doc.get("aspectRatio") or rc3_storyboard.DEFAULT_ASPECT
    style = settings_doc.get("stylePrompt") or ""
    new_frames = []
    for frame in (storyboard_doc.get("storyboard") or {}).get("frames") or []:
        request = rc3_storyboard.frame_request(frame, sources)
        entry = {
            "shotId": frame["shot_id"],
            "prompt": request["prompt"],
            "references": request["references"],
            "stylePrompt": style,
            "aspectRatio": aspect,
        }
        if scene_texts is not None:
            entry["sceneText"] = scene_texts.get(frame["shot_id"]) or {}
        if staged is not None:
            entry["staging"] = rc4_staging_versions.shot_digest(staged, frame["shot_id"])
        new_frames.append(entry)
    candidates: list[dict[str, Any]] = []
    from app.services import rc4_step3_staleness

    # CC-3 (rc4_step3_staleness_enabled): only from a direction built from the same approved Step 3 records.
    may_copy = await rc4_step3_staleness.same_records(project_id, run_id, direction_id)
    for direction in await runs.list_directions(project_id, run_id):
        if not await may_copy(direction["id"]):
            continue
        for old in await runs.list_storyboards(project_id, run_id, direction["id"]):
            if old["id"] == storyboard_id or not (old.get("storyboard") or {}).get("frames"):
                continue
            frames = await runs.list_frames(project_id, run_id, direction["id"], old["id"])
            doubles_only = await rc3_places.doubles_only_images(runs, project_id, frames)
            candidates.append(
                {
                    "storyboardId": old["id"],
                    "_stamp": _stamp(old),
                    "shotOrder": [f["shot_id"] for f in old["storyboard"]["frames"]],
                    "frames": [f for f in frames
                               if rc3_video.frame_approved(f, old, None, doubles_only=doubles_only,
                                                           staged=rc4_staging_versions.staged(direction))],
                }
            )
    candidates.sort(key=lambda c: c["_stamp"], reverse=True)
    carried = rc3_carry.frame_carry(new_frames, candidates)
    written: list[str] = []
    for shot_id, doc in carried.items():
        if skip and shot_id in skip:
            continue
        approval = doc.get("approval")
        if isinstance(approval, dict) and "storyboardDigest" in approval:
            approval["storyboardDigest"] = storyboard_doc.get("storyboardDigest")
        try:
            await runs.write_carried_frame(
                project_id, run_id, direction_id, storyboard_id, shot_id, doc
            )
            written.append(shot_id)
        except Exception:
            logger.warning(f"[RC3-CARRY] could not carry frame {shot_id}", exc_info=True)
    return written


async def carry_clips(
    runs: Any,
    project_id: str,
    run_id: str,
    direction_id: str,
    storyboard_id: str,
    plan_id: str,
    plan_doc: dict[str, Any],
    run: dict[str, Any],
    direction_doc: dict[str, Any],
    frames: list[dict[str, Any]],
    sources: dict[str, dict[str, Any]],
    scene_texts: dict[str, dict[str, str]] | None = None,
) -> list[str]:
    """#1027 S15: copy current clips of an earlier plan whose inputs are identical.

    Call when the plan turns ready. Returns the carried shot IDs. #1037 D9: with ``scene_texts``
    (gate on) a clip also needs the same ``sceneText`` record, old and new.
    """
    from app.core import rc3_carry, rc3_dialogue, rc3_video, rc3_voices, rc4_staging_versions
    from app.services import rc3_places
    from app.workers.handlers import rc3_lipsync

    direction = direction_doc.get("direction") or {}
    staged = rc4_staging_versions.staged(direction_doc)  # stage 2F: a clip of other positions is not copied
    script = run.get("script") or {}
    # #1033 R7: one read of what picks a voice; a clip's speakers resolve from it below.
    genders, descriptions, picks = await rc3_lipsync.read_voice_context(project_id)

    def live_voices(clip: dict[str, Any]) -> dict[str, str]:
        return {
            speaker: rc3_voices.resolve_voice(
                speaker, picks, gender=genders.get(speaker), description=descriptions.get(speaker)
            )
            for speaker in rc3_voices.clip_speakers(clip)
        }

    aspect = plan_doc.get("aspectRatio") or rc3_video.DEFAULT_ASPECT
    by_frame = {f.get("shotId"): f for f in frames}
    new_shots = []
    for plan_job in (plan_doc.get("plan") or {}).get("jobs") or []:
        shot_id = plan_job["shot_ids"][0]
        frame = by_frame.get(shot_id)
        prompt = rc3_video.current_prompt(plan_doc, shot_id)
        if frame is None or not prompt:
            continue
        new_shot = {
            "shotId": shot_id,
            "jobKey": plan_job["job_id"],
            "providerPrompt": prompt,
            "durationSec": plan_job["request_duration_sec"],
            "references": rc3_video.clip_request(plan_job, frame, sources, prompt)["references"],
            "spokenLine": rc3_dialogue.spoken_line(plan_job, direction, script),
            "aspectRatio": aspect,
            "frameImageKey": frame.get("imageKey"),
        }
        if scene_texts is not None:
            new_shot["sceneText"] = scene_texts.get(shot_id) or {}
        if staged is not None:
            new_shot["staging"] = rc4_staging_versions.shot_digest(staged, shot_id)
        new_shots.append(new_shot)
    candidates: list[dict[str, Any]] = []
    from app.services import rc4_step3_staleness

    # CC-3 (rc4_step3_staleness_enabled): only from a direction built from the same approved Step 3 records.
    may_copy = await rc4_step3_staleness.same_records(project_id, run_id, direction_id)
    for d in await runs.list_directions(project_id, run_id):
        if not await may_copy(d["id"]):
            continue
        for sb in await runs.list_storyboards(project_id, run_id, d["id"]):
            old_frames = {f.get("shotId"): f for f in await runs.list_frames(project_id, run_id, d["id"], sb["id"])}
            for old_plan in await runs.list_video_plans(project_id, run_id, d["id"], sb["id"]):
                if old_plan["id"] == plan_id or old_plan.get("status") != "ready":
                    continue
                clips = await runs.list_clips(project_id, run_id, d["id"], sb["id"], old_plan["id"])
                doubles_only = await rc3_places.doubles_only_images(runs, project_id, old_frames.values())
                current = [
                    c
                    for c in clips
                    if c.get("shotId") in old_frames
                    and rc3_video.clip_is_current(
                        c, old_frames[c["shotId"]], sb, old_plan, sources, direction, script,
                        voices=live_voices(c), picks=picks, scene_texts=scene_texts, doubles_only=doubles_only, clips=clips,
                        staged=rc4_staging_versions.staged(d),
                    )
                ]
                candidates.append({"planId": old_plan["id"], "_stamp": _stamp(old_plan), "clips": current})
    candidates.sort(key=lambda c: c["_stamp"], reverse=True)
    carried = rc3_carry.clip_carry(new_shots, candidates)
    written: list[str] = []
    for shot_id, doc in carried.items():
        try:
            await runs.upsert_clip(
                project_id, run_id, direction_id, storyboard_id, plan_id, shot_id, doc
            )
            written.append(shot_id)
        except Exception:
            logger.warning(f"[RC3-CARRY] could not carry clip {shot_id}", exc_info=True)
    return written


# --------------------------------------------------------------------------- scene text (#1037)


async def shot_scene_text(
    runs: Any, project_id: str, run_id: str, direction_doc: dict[str, Any], shot_id: str
) -> dict[str, str]:
    """The on-screen texts one shot shows now, ``{itemId: text}`` (D5); ``{}`` for none.

    Only called with the gate ON. Reads the run for its script and ``sceneText`` list.
    """
    from app.core import rc3_scene_text

    run = await runs.get_run(project_id, run_id) or {}
    shot = next(
        (s for s in (direction_doc.get("direction") or {}).get("shots") or [] if s.get("shot_id") == shot_id),
        None,
    )
    if shot is None:
        return {}
    return rc3_scene_text.shot_texts(shot, run.get("sceneText"), run.get("script"), run.get("sourceItemRefs"))


async def upload_scene_cards(project_id: str, texts: dict[str, str]) -> list[dict[str, Any]]:
    """Draw and upload one card per text (D6); ``[{itemId, text, imageRef}]`` in item order.

    Same text, same key, so a repeat overwrites the identical file.
    """
    from app.core import rc3_scene_text
    from app.services.s3 import get_image_url, upload_image

    cards = []
    for item_id, text in texts.items():
        key = f"rc3/{project_id}/scene-text/{rc3_scene_text.card_key(text)}.png"
        await upload_image(rc3_scene_text.render_card(text), key, "image/png")
        cards.append({"itemId": item_id, "text": text, "imageRef": get_image_url(key)})
    return cards

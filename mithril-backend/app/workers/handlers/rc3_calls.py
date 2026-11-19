"""Shared RC3 structured-call helper (#980, #981).

One call against a package schema, recorded to S3 and onto a Firestore doc. The doc is the run
(`rc3Runs/{runId}`, RC3 01/02) or a direction (`rc3Runs/{runId}/directions/{id}`, RC3 03); the
recorder only needs an `update` callable and an S3 prefix, so both handlers share one copy of the
schema / provider-fallback switch.
"""

import json
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

from app.core import rc3_script
from app.core.llm_stage_selection import resolve_max_output_tokens
from app.providers.llm.gemini import LEAST_THINKING_LEVEL
from app.services.credits import get_credits_service, get_text_cost
from app.services.s3 import upload_json_object

logger = logging.getLogger(__name__)

SUPPORTED_PROVIDERS = ("gemini", "anthropic")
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


async def book_rc3_cost(
    job: Any,
    provider_id: str,
    cost_usd: float,
    *,
    estimated: bool = False,
) -> None:
    """#1014: book one paid RC3 call on the credits ledger. Never raises.

    Record-only and fail-open: a ledger error is logged and swallowed so it can never fail
    or change the job it is measuring.
    """
    try:
        await get_credits_service().record_credit(
            user_id=job.user_id,
            project_id=job.project_id,
            job_id=job.id,
            job_type=job.type.value,
            provider_id=provider_id,
            cost_usd=cost_usd,
            estimated=estimated,
        )
    except Exception:
        logger.warning(
            f"[RC3] failed to book credit for job {getattr(job, 'id', None)}", exc_info=True
        )


def image_call() -> dict[str, Any]:
    """Audit P2.2 (VIS-24): the last image call's model, token usage and real cost, for the ledger and
    the doc. Read right after ``generate_image`` in the same task."""
    from app.core.image_models import GEMINI_IMAGE_PRO_MODEL
    from app.providers.image.gemini import IMAGE_MODEL_USED, IMAGE_USAGE
    from app.services.credits import image_call_cost

    usage = IMAGE_USAGE.get() or {}
    model = usage.get("model") or IMAGE_MODEL_USED.get() or GEMINI_IMAGE_PRO_MODEL
    return {
        "model": model,
        "inputTokens": usage.get("inputTokens"),
        "outputTokens": usage.get("outputTokens"),
        "thoughtTokens": usage.get("thoughtTokens"),
        "costUsd": image_call_cost(model, usage.get("inputTokens"), usage.get("outputTokens"), usage.get("thoughtTokens")),
    }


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
) -> dict[str, Any]:
    """One structured call. Returns the full-schema-valid reply, else records and raises RunStoppedError.

    Records the call (request, reply, usage, latency) in every outcome. ``schema`` and
    ``validator`` let a Mithril-owned stage (batch 3 staging) use its own schema; without them the
    package schema ``schema_name`` is sent and checked, as before. ``media`` (batch 6, Gemini
    only) attaches images or a clip after the user text, as ``(bytes, mime type)``; the recorded
    request lists their types and sizes, not the bytes.
    """
    system_text = template.render()
    user_text = json.dumps(payload, ensure_ascii=False)
    extra: dict[str, Any] = {"schema_format": GEMINI_SCHEMA_FORMAT} if provider_id == "gemini" else {}
    if schema is not None:
        schema = (
            {k: v for k, v in schema.items() if k != "$schema"} if provider_id == "gemini" else schema
        )
    elif provider_id == "gemini":
        schema = rc3_script.gemini_schema(schema_name)
    else:
        schema = rc3_script.full_schema(schema_name)
    request = {
        "provider": provider_id,
        "model": model,
        "system": system_text,
        "user": payload,
        "schema": schema,
    }
    if media:
        request["media"] = [{"mimeType": mime, "bytes": len(data)} for data, mime in media]

    started = time.monotonic()
    reply: Any = None
    usage: dict[str, int] | None = None
    error: str | None = None
    try:
        if media and provider_id != "gemini":
            raise ValueError(f"attached media needs the gemini provider, not {provider_id}")
        reply, raw_usage = await provider.generate_structured(
            model,
            _with_media(user_text, media) if media else user_text,
            schema,
            api_key=api_key,
            system_instruction=system_text,
            max_output_tokens=resolve_max_output_tokens(model, MAX_OUTPUT_TOKENS),
            thinking_budget=_thinking_budget_for(model),
            meta={"stage": stage, "prompt_version": template.version},
            **extra,
        )
        usage = {
            "inputTokens": raw_usage.input_tokens,
            "outputTokens": raw_usage.output_tokens,
            # Gemini thoughts: billed at the output rate, not in outputTokens (0 elsewhere).
            "thinkingTokens": getattr(raw_usage, "thinking_tokens", 0),
            "totalTokens": raw_usage.total_tokens,
        }
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        logger.exception(f"[RC3] {stage} provider call failed")

    latency_ms = int((time.monotonic() - started) * 1000)

    # #1014: the provider billed these tokens whether or not the reply passes the schema.
    if usage is not None and recorder.job is not None:
        await book_rc3_cost(
            recorder.job,
            f"{provider_id}_text",
            get_text_cost(
                model, usage["inputTokens"], usage["outputTokens"], usage["thinkingTokens"]
            ),
        )

    if error is None:
        schema_errors = validator(reply) if validator else rc3_script.validate(schema_name, reply)
        if schema_errors:
            error = "Reply does not match the schema: " + ", ".join(schema_errors[:10])

    await recorder.record_call(
        stage=stage,
        file_name=file_name,
        prompt_version=template.version,
        request=request,
        reply=reply,
        usage=usage,
        latency_ms=latency_ms,
        status="failed" if error else "ok",
        error=error,
    )
    if error:
        await recorder.update({"status": "failed", "error": {"stage": stage, "message": error}})
        raise RunStoppedError(error)
    return reply


async def state_sources(
    runs: Any, project_id: str, direction_doc: dict[str, Any] | None, shot_id: str, enabled: bool
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """W4: ``(asset sources for this shot, its lasting states)``. Approved state sheets replace
    identity sheets and a destroyed object loses its image; without the gate, states or a readable
    sheet list, the direction's sources are returned as they are (fail-open)."""
    from app.core import rc3_state_refs

    sources = (direction_doc or {}).get("assetSources") or {}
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

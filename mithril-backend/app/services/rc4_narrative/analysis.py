"""The narrative analysis stage of RC3 Step 2 (``rc4_narrative_plan_enabled``): call, check, repair once, store.

Flow, run by the script job after 01 (StoryPack) and before 02:

1. ``skip_reason``: no call for a trailer (a trailer keeps the ending hidden, so the plan's keep-the-resolution rule does
   not apply), a brief without a usable length, or a source longer than ``narrative_analysis_max_source_chars`` (the
   source is never cut: a cut story would lose its ending).
2. One call on task ``narrative_analysis`` with the strict plan schema (``strict_json_schema``); the reply is checked
   for shape (pydantic) and then by ``validate_plan`` against the brief's length, plus the plan's own length.
3. Problems left: ONE repair call that sends back the plan and the problem list (``rc4_narrative_repair``), checked
   the same way.
4. Still problems, or a failed call: fall back. The run goes on exactly as with the switch off, and ``narrativePlan``
   records why (``status: "fallback"``). The stage never raises and never stops the run.
5. A usable plan is stored (``store.save_narrative_plan``); the run doc gets the page's summary.

Every call is booked like the other Step 2 calls (``book_rc3_call``: one ledger record per attempt, at the call's token
usage, also when the reply is unusable) and recorded in the run's ``calls`` with its request and reply in S3. Unlike ``call_stage`` a failed call does
not mark the run failed: this stage is optional.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from app.prompts.rc4_narrative_analysis import (
    ACTIVE_RC4_NARRATIVE_ANALYSIS_PROMPT,
    ACTIVE_RC4_NARRATIVE_REPAIR_PROMPT,
)
from app.services.rc4_narrative.schema import NarrativePlan, strict_json_schema, validate_plan

logger = logging.getLogger(__name__)

TASK = "narrative_analysis"
ANALYSIS_STAGE = ("rc4_narrative_analysis", "rc4_narrative_analysis.json")
REPAIR_STAGE = ("rc4_narrative_repair", "rc4_narrative_repair.json")
SCHEMA_NAME = "rc4_narrative_plan"
# The brief fields the analysis reads; the rest of the brief (provider profile, fps, text policy) is for later steps.
BRIEF_FIELDS = ("target_duration_sec", "purpose", "production_conditions", "genre", "dialogue_language")
MAX_RECORDED_PROBLEMS = 30

# Why a run has no plan (``narrativePlan.reason``); the page words each one.
SKIP_TRAILER = "trailer"
SKIP_NO_TARGET = "no_target"
SKIP_SOURCE_TOO_LONG = "source_too_long"
FALLBACK_CALL_FAILED = "call_failed"
FALLBACK_STILL_INVALID = "still_invalid"
FALLBACK_STORE_FAILED = "store_failed"
FALLBACK_ERROR = "error"


@dataclass(frozen=True)
class CallResult:
    reply: Any
    error: str | None


# call(template, stage, file_name, payload) -> CallResult; books and records, never raises.
Caller = Callable[[Any, str, str, dict[str, Any]], Awaitable[CallResult]]


@dataclass(frozen=True)
class Outcome:
    plan: NarrativePlan | None
    status: str  # ready | repaired | fallback | skipped
    reason: str | None = None
    problems: list[str] = field(default_factory=list)  # the first answer's problems (repaired) or the last (fallback)
    calls: int = 0


def shape_errors(reply: Any) -> list[str]:
    """The plan's shape problems, one line each ("" path for the root); [] when it parses."""
    try:
        NarrativePlan.model_validate(reply)
        return []
    except ValidationError as exc:
        return [f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()[:MAX_RECORDED_PROBLEMS]]


def _target(brief: dict[str, Any]) -> int | None:
    value = brief.get("target_duration_sec")
    if isinstance(value, bool) or not isinstance(value, int | float) or value <= 0:
        return None
    return int(round(value))


def skip_reason(brief: dict[str, Any], paragraphs: list[dict[str, str]], max_source_chars: int) -> str | None:
    if brief.get("purpose") == "trailer":
        return SKIP_TRAILER
    if _target(brief) is None:
        return SKIP_NO_TARGET
    if sum(len(p.get("text") or "") for p in paragraphs) > max_source_chars:
        return SKIP_SOURCE_TOO_LONG
    return None


def _known_refs(paragraphs: list[dict[str, str]], story_pack: dict[str, Any]) -> tuple[set[str], set[str]]:
    sources = {p["id"] for p in paragraphs if isinstance(p, dict) and p.get("id")}
    events = {e.get("event_id") for e in (story_pack or {}).get("events") or [] if isinstance(e, dict)}
    return sources, {e for e in events if e}


def _clean_refs(plan: NarrativePlan, sources: set[str], events: set[str]) -> NarrativePlan:
    """The plan with source and event refs it was not given removed: a bad ref only weakens the script check, so it is
    dropped rather than paid for in a repair."""
    beats = [
        b.model_copy(update={"source_refs": [r for r in b.source_refs if r in sources],
                             "event_refs": [r for r in b.event_refs if r in events]})
        for b in plan.beats
    ]
    return plan.model_copy(update={"beats": beats})


def problems_of(reply: Any, target: int, sources: set[str], events: set[str]) -> tuple[NarrativePlan | None, list[str]]:
    """``(plan, problems)``; the plan is None when the reply does not parse."""
    shape = shape_errors(reply)
    if shape:
        return None, shape
    plan = _clean_refs(NarrativePlan.model_validate(reply), sources, events)
    problems = validate_plan(plan, target_duration_sec=target)
    if plan.adaptation.target_duration_sec != target:
        problems.append(f"adaptation.target_duration_sec is {plan.adaptation.target_duration_sec}, the brief asks {target}")
    return plan, problems


def analysis_payload(
    brief: dict[str, Any], paragraphs: list[dict[str, str]], story_pack: dict[str, Any], output_language: str
) -> dict[str, Any]:
    return {
        "brief": {k: brief[k] for k in BRIEF_FIELDS if k in brief},
        "output_language": output_language,
        "source": {"paragraphs": paragraphs},
        "story_pack": story_pack,
    }


async def analyse(
    call: Caller,
    *,
    brief: dict[str, Any],
    paragraphs: list[dict[str, str]],
    story_pack: dict[str, Any],
    output_language: str,
    max_source_chars: int,
) -> Outcome:
    """Call, check, repair once; never raises (an unexpected error is a fallback with its reason)."""
    reason = skip_reason(brief, paragraphs, max_source_chars)
    if reason is not None:
        return Outcome(plan=None, status="skipped", reason=reason)
    target = _target(brief)
    assert target is not None  # skip_reason refused a missing one
    sources, events = _known_refs(paragraphs, story_pack)
    calls = 0
    try:
        stage, file_name = ANALYSIS_STAGE
        first = await call(ACTIVE_RC4_NARRATIVE_ANALYSIS_PROMPT, stage, file_name,
                           analysis_payload(brief, paragraphs, story_pack, output_language))
        calls += 1
        if not isinstance(first.reply, dict):
            # Nothing came back to repair (the provider failed or answered no JSON object).
            return Outcome(plan=None, status="fallback", reason=FALLBACK_CALL_FAILED,
                           problems=[first.error or "no reply"], calls=calls)
        plan, problems = problems_of(first.reply, target, sources, events)
        if not problems:
            return Outcome(plan=plan, status="ready", calls=calls)

        stage, file_name = REPAIR_STAGE
        second = await call(
            ACTIVE_RC4_NARRATIVE_REPAIR_PROMPT,
            stage,
            file_name,
            {"target_duration_sec": target, "output_language": output_language, "plan": first.reply,
             "problems": problems[:MAX_RECORDED_PROBLEMS]},
        )
        calls += 1
        if not isinstance(second.reply, dict):
            return Outcome(plan=None, status="fallback", reason=FALLBACK_CALL_FAILED,
                           problems=[second.error or "no reply", *problems][:MAX_RECORDED_PROBLEMS], calls=calls)
        repaired, left = problems_of(second.reply, target, sources, events)
        if left:
            return Outcome(plan=None, status="fallback", reason=FALLBACK_STILL_INVALID,
                           problems=left[:MAX_RECORDED_PROBLEMS], calls=calls)
        return Outcome(plan=repaired, status="repaired", problems=problems[:MAX_RECORDED_PROBLEMS], calls=calls)
    except Exception as exc:
        logger.warning("[RC4-NARRATIVE] the analysis failed; the run goes on without a plan", exc_info=True)
        return Outcome(plan=None, status="fallback", reason=FALLBACK_ERROR,
                       problems=[f"{type(exc).__name__}: {exc}"], calls=calls)


def record_of(outcome: Outcome, model: dict[str, Any]) -> dict[str, Any]:
    """The run doc's ``narrativePlan`` for a run without a usable plan (skipped or fallback)."""
    return {
        "status": outcome.status,
        "reason": outcome.reason,
        "problems": list(outcome.problems),
        "calls": outcome.calls,
        "model": dict(model),
    }


# --------------------------------------------------------------------------------------------- the real caller


def resolve_route(settings: Any) -> tuple[str, str]:
    """``(provider, model)`` for task ``narrative_analysis``.

    TODO(stream A): once ``app.core.model_routing`` is on the branch, ``route_for("narrative_analysis")`` decides
    (owner mapping: gpt-6.2-sol) and its ``reasoning_effort`` should reach the provider (``ask_stage`` has no parameter
    for it yet). Until then the settings ``narrative_analysis_llm_provider`` / ``_model`` decide, Gemini by default.
    """
    try:
        from app.core.model_routing import route_for  # type: ignore[import-not-found]
    except ImportError:
        return settings.narrative_analysis_llm_provider, settings.narrative_analysis_llm_model
    route = route_for(TASK)
    return route.provider, route.model


def api_key_for(provider_id: str, settings: Any) -> str:
    if provider_id == "gemini":
        return settings.gemini_api_key or ""
    if provider_id == "openai":
        return settings.openai_api_key or ""
    if provider_id == "anthropic":
        return settings.anthropic_api_key or ""
    return ""


def make_caller(recorder: Any, *, provider: Any, provider_id: str, model: str, api_key: str) -> Caller:
    """A ``Caller`` that books and records each call as the other Step 2 calls do, and never raises.

    Booking mirrors ``rc3_calls.call_stage`` (``book_rc3_call``: one ledger record per attempt, charged at the call's
    tokens whether or not the reply is usable).
    """
    from app.workers.handlers.rc3_calls import ask_stage, book_rc3_call

    schema = strict_json_schema()

    async def call(template: Any, stage: str, file_name: str, payload: dict[str, Any]) -> CallResult:
        result = await ask_stage(
            provider=provider,
            provider_id=provider_id,
            model=model,
            api_key=api_key,
            template=template,
            stage=stage,
            schema_name=SCHEMA_NAME,
            payload=payload,
            schema=schema,
            # Shape only: a plan that parses but breaks a narrative rule is the repair's job, not a schema error.
            validator=shape_errors,
        )
        usage = result.usage
        if recorder.job is not None:
            # 12-17 (cost ledger): one record per attempt, as call_stage; no attempts: booked from usage as before.
            await book_rc3_call(recorder.job, provider_id=result.provider_id or provider_id,
                                model=result.model or model, task=stage, usage=usage, attempts=result.attempts,
                                call_key=f"{getattr(recorder, 's3_prefix', '')}/{file_name}")
        try:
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
        except Exception:
            # The record is evidence, not the result: a failed upload must not cost the run its plan.
            logger.warning(f"[RC4-NARRATIVE] {stage}: the call could not be recorded", exc_info=True)
        return CallResult(reply=result.reply, error=result.error)

    return call


async def run_stage(
    recorder: Any,
    *,
    project_id: str,
    run_id: str,
    brief: dict[str, Any],
    paragraphs: list[dict[str, str]],
    story_pack: dict[str, Any],
    settings: Any,
) -> tuple[NarrativePlan | None, dict[str, Any]]:
    """The whole stage for the script job: ``(plan or None, run doc fields)``. Never raises."""
    from app.providers.llm import get_llm_provider
    from app.services.rc4_narrative import store
    from app.services.rc4_narrative.prompt_view import summary
    from app.workers.handlers.rc3_calls import output_language

    model_record: dict[str, Any] = {}
    try:
        provider_id, model = resolve_route(settings)
        model_record = {"provider": provider_id, "model": model}
        reason = skip_reason(brief, paragraphs, settings.narrative_analysis_max_source_chars)
        if reason is not None:
            return None, {"narrativePlan": record_of(Outcome(plan=None, status="skipped", reason=reason), model_record)}
        language = await output_language(recorder)
        call = make_caller(recorder, provider=get_llm_provider(provider_id), provider_id=provider_id, model=model,
                           api_key=api_key_for(provider_id, settings))
        outcome = await analyse(call, brief=brief, paragraphs=paragraphs, story_pack=story_pack,
                                output_language=language, max_source_chars=settings.narrative_analysis_max_source_chars)
    except Exception as exc:
        logger.warning("[RC4-NARRATIVE] the stage failed before its call; the run goes on without a plan", exc_info=True)
        outcome = Outcome(plan=None, status="fallback", reason=FALLBACK_ERROR, problems=[f"{type(exc).__name__}: {exc}"])
    if outcome.plan is None:
        return None, {"narrativePlan": record_of(outcome, model_record)}
    try:
        await store.save_narrative_plan(project_id, run_id, outcome.plan, model=model_record, status=outcome.status,
                                        problems=outcome.problems)
    except Exception as exc:
        # A plan the storyboard cannot load would make Step 2 and Step 5 disagree: go on without it.
        logger.warning("[RC4-NARRATIVE] the plan could not be stored; the run goes on without it", exc_info=True)
        failed = Outcome(plan=None, status="fallback", reason=FALLBACK_STORE_FAILED,
                         problems=[f"{type(exc).__name__}: {exc}"], calls=outcome.calls)
        return None, {"narrativePlan": record_of(failed, model_record)}
    record = {**summary(outcome.plan), "status": outcome.status, "calls": outcome.calls, "model": model_record,
              "repairedProblems": list(outcome.problems)}
    return outcome.plan, {"narrativePlan": record}

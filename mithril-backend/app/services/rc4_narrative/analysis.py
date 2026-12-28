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

Round 2 (2026-12-17):
- Routing: task ``narrative_analysis`` through ``model_routing.route_for`` (owner model gpt-6.2-sol, effort medium;
  Gemini with ``AI_DEFAULT_PROVIDER=gemini`` or no OpenAI key). ``NARRATIVE_ANALYSIS_PROVIDER/_MODEL/_REASONING_EFFORT``
  win as for every task; the older ``narrative_analysis_llm_provider/_model`` stay as legacy pins, as A treats the
  ``*_LLM_PROVIDER`` settings (a non-default provider pins it; on Gemini the legacy model is used, gemini-3.8-flash,
  where the routing table would give the story-reasoning helper model). On Gemini the call asks for more thinking
  (``GEMINI_THINKING_BUDGET``); on OpenAI the route's effort is sent.
- Limits by model: the largest source (``max_source_chars``), the most beats asked for (``beat_cap``), from the model's
  input price step / context and its output ceiling.
- A reply that lacks top-level fields was cut off: no repair (it would be cut off again), fall back (``truncated``).
- Checks beyond ``validate_plan`` (``problems_of``): the climax, every on-screen resolution beat and at least 70 % of
  the on-screen beats cite a paragraph of the source; no beat holding a locked line or a must-keep moment of the
  fidelity contract is dropped. Before the checks, ``normalise_seconds`` rescales beat seconds that are within 15 % of
  the target (whole seconds, at least 2 each), so a near-miss in arithmetic never costs a repair.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from app.core.model_routing import Route
from app.prompts.rc4_narrative_analysis import (
    ACTIVE_RC4_NARRATIVE_ANALYSIS_PROMPT,
    ACTIVE_RC4_NARRATIVE_REPAIR_PROMPT,
)
from app.services.rc4_narrative.prompt_view import on_screen_ids
from app.services.rc4_narrative.schema import (
    MIN_BEAT_SEC,
    NarrativePlan,
    plan_warnings,
    strict_json_schema,
    validate_plan,
)

logger = logging.getLogger(__name__)

TASK = "narrative_analysis"
LEGACY_DEFAULT_PROVIDER = "gemini"
ANALYSIS_STAGE = ("rc4_narrative_analysis", "rc4_narrative_analysis.json")
REPAIR_STAGE = ("rc4_narrative_repair", "rc4_narrative_repair.json")
SCHEMA_NAME = "rc4_narrative_plan"
# The brief fields the analysis reads; the rest of the brief (provider profile, fps, text policy) is for later steps.
BRIEF_FIELDS = ("target_duration_sec", "purpose", "production_conditions", "genre", "dialogue_language")
MAX_RECORDED_PROBLEMS = 30

# Why a run has no plan (``narrativePlan.reason``). The page has its own words for some of them
# (``StoryPlanSummary.tsx``) and a general message for the others.
SKIP_TRAILER = "trailer"
SKIP_NO_TARGET = "no_target"
SKIP_SOURCE_TOO_LONG = "source_too_long"
SKIP_NO_SCRIPT_VARIANT = "no_script_variant"  # the run's 02 template has no plan variant (a sandbox candidate)
FALLBACK_CALL_FAILED = "call_failed"
FALLBACK_STILL_INVALID = "still_invalid"
FALLBACK_STORE_FAILED = "store_failed"
FALLBACK_ERROR = "error"
FALLBACK_TRUNCATED = "truncated"

# Gemini: the thinking budget for this call (Step 2's other calls ask for the least thinking).
GEMINI_THINKING_BUDGET = 16384
# Beats asked for: about 40, about 60 for a source over LONG_SOURCE_CHARS; fewer when the model's output is small.
BEATS_DEFAULT = 40
BEATS_LONG_SOURCE = 60
LONG_SOURCE_CHARS = 30_000
OUTPUT_TOKENS_PER_BEAT = 500  # a beat with its scores, refs and reasons, with room for the rest of the plan
# Largest source by model family, in characters, under the settings' own ceiling: OpenAI's owner models stay under
# the 272K-token input price step; Gemini has a 1M-token context; Anthropic 200K tokens; anything else is unknown.
SOURCE_CHARS_BY_FAMILY = {"openai": 200_000, "gemini": 400_000, "anthropic": 120_000}
SOURCE_CHARS_UNKNOWN = 60_000
MAX_UNCITED_SHARE = 0.3
NORMALISE_WITHIN = 0.15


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


def truncated(reply: Any) -> bool:
    """A reply missing top-level fields was cut off (the output ran out), not written wrong."""
    if not isinstance(reply, dict):
        return False
    return any(name not in reply for name in NarrativePlan.model_fields)


CUT_OFF_MARKS = ("cut off", "max_tokens", "max output tokens")


def cut_off(result: CallResult) -> bool:
    """The provider says the reply ran out of output (OpenAI ``finish_reason=length``: the reply comes back as text
    with its usage, booked by the caller), or the reply parsed with top-level fields missing."""
    error = (result.error or "").lower()
    return truncated(result.reply) or any(mark in error for mark in CUT_OFF_MARKS)


def _target(brief: dict[str, Any]) -> int | None:
    value = brief.get("target_duration_sec")
    if isinstance(value, bool) or not isinstance(value, int | float) or value <= 0:
        return None
    return int(round(value))


def source_chars(paragraphs: list[dict[str, str]]) -> int:
    return sum(len(p.get("text") or "") for p in paragraphs)


def skip_reason(brief: dict[str, Any], paragraphs: list[dict[str, str]], max_source_chars: int) -> str | None:
    if brief.get("purpose") == "trailer":
        return SKIP_TRAILER
    if _target(brief) is None:
        return SKIP_NO_TARGET
    if source_chars(paragraphs) > max_source_chars:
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


def protected_refs(fidelity: dict[str, Any] | None) -> set[str]:
    """The paragraphs of the fidelity contract's locked lines and must-keep moments (``rc3_fidelity.editorial_inputs``)."""
    refs: set[str] = set()
    for line in (fidelity or {}).get("locked_dialogue") or []:
        if isinstance(line, dict) and isinstance(line.get("source_ref"), str):
            refs.add(line["source_ref"])
    for moment in (fidelity or {}).get("must_keep_source_refs") or []:
        if isinstance(moment, dict):
            refs.update(r for r in moment.get("source_refs") or [] if isinstance(r, str))
    return refs


def _id_range(sources: set[str]) -> str:
    ordered = sorted(sources)
    return f"{ordered[0]}..{ordered[-1]}" if ordered else "none"


def ref_problems(plan: NarrativePlan, sources: set[str]) -> list[str]:
    """The plan cites too few real paragraphs for the script check to mean anything (refs already cleaned)."""
    shown = on_screen_ids(plan)
    by_id = {b.beat_id: b for b in plan.beats}
    uncited = [bid for bid in sorted(shown) if bid in by_id and not by_id[bid].source_refs]
    problems: list[str] = []
    where = f"use the source's paragraph ids ({_id_range(sources)})"
    if plan.climax.beat_id in uncited:
        problems.append(f"the climax beat {plan.climax.beat_id} cites no paragraph of the source; {where}")
    for bid in plan.structure.resolution:
        if bid in uncited:
            problems.append(f"resolution beat {bid} cites no paragraph of the source; {where}")
    if shown and len(uncited) > MAX_UNCITED_SHARE * len(shown):
        problems.append(f"{len(uncited)} of {len(shown)} on-screen beats cite no paragraph of the source "
                        f"({', '.join(uncited[:12])}); {where}")
    return problems


def fidelity_problems(plan: NarrativePlan, protected: set[str]) -> list[str]:
    """A dropped beat that holds a locked line or a must-keep moment."""
    if not protected:
        return []
    by_id = {b.beat_id: b for b in plan.beats}
    out = []
    for d in plan.adaptation.dropped:
        beat = by_id.get(d.beat_id)
        held = sorted(set(beat.source_refs) & protected) if beat else []
        if held:
            out.append(f"beat {d.beat_id} holds a locked line or a must-keep moment ({', '.join(held)}) and is dropped;"
                       " keep it")
    return out


def normalise_seconds(plan: NarrativePlan, target: int) -> NarrativePlan:
    """Whole seconds that add up to ``target`` when the on-screen beats are within ``NORMALISE_WITHIN`` of it.

    Each on-screen beat keeps at least ``MIN_BEAT_SEC``; the rest is shared in proportion to the plan's own seconds
    (largest remainders), then each part is its beats' sum and ``total_sec`` the target. Only for a plan whose parts
    are sound (each on-screen beat in exactly one part, no part twice); anything else is returned as it is, for the
    checks to name. Deterministic: a plan already in whole seconds that add up is returned unchanged.
    """
    a = plan.adaptation
    shown = on_screen_ids(plan)
    by_id = {b.beat_id: b for b in plan.beats}
    order = [bid for part in a.allocation for bid in part.beat_ids if bid in shown]
    sections = [p.section for p in a.allocation]
    if (a.target_duration_sec != target or len(set(sections)) != len(sections) or len(order) != len(set(order))
            or set(order) != {b for b in shown if b in by_id} or not order):
        return plan
    floor = int(MIN_BEAT_SEC)
    current = [by_id[b].estimated_duration_sec for b in order]
    total = sum(current)
    if total <= 0 or len(order) * floor > target or abs(total - target) > NORMALISE_WITHIN * target:
        return plan
    exact = all(float(x).is_integer() and x >= floor for x in current) and total == target
    parts_ok = all(p.seconds == sum(by_id[b].estimated_duration_sec for b in p.beat_ids if b in shown)
                   for p in a.allocation)
    if exact and parts_ok and a.total_sec == target:
        return plan
    spare = target - floor * len(order)
    weights = [max(0.0, x - floor) for x in current]
    if sum(weights) <= 0:
        weights = [1.0] * len(order)
    raw = [spare * w / sum(weights) for w in weights]
    whole = [int(r) for r in raw]
    for i in sorted(range(len(raw)), key=lambda i: (raw[i] - whole[i], -i), reverse=True)[: spare - sum(whole)]:
        whole[i] += 1
    seconds = {bid: float(floor + w) for bid, w in zip(order, whole, strict=True)}
    beats = [b.model_copy(update={"estimated_duration_sec": seconds[b.beat_id]}) if b.beat_id in seconds else b
             for b in plan.beats]
    allocation = [p.model_copy(update={"seconds": float(sum(seconds.get(b, 0.0) for b in p.beat_ids))})
                  for p in a.allocation]
    adaptation = a.model_copy(update={"allocation": allocation, "total_sec": float(target)})
    return plan.model_copy(update={"beats": beats, "adaptation": adaptation})


def problems_of(
    reply: Any, target: int, sources: set[str], events: set[str], protected: set[str] | None = None
) -> tuple[NarrativePlan | None, list[str]]:
    """``(plan, problems)``; the plan is None when the reply does not parse. The plan comes back with its refs cleaned
    and its seconds normalised (``normalise_seconds``)."""
    shape = shape_errors(reply)
    if shape:
        return None, shape
    plan = normalise_seconds(_clean_refs(NarrativePlan.model_validate(reply), sources, events), target)
    problems = validate_plan(plan, target_duration_sec=target)
    if plan.adaptation.target_duration_sec != target:
        problems.append(f"adaptation.target_duration_sec is {plan.adaptation.target_duration_sec}, the brief asks {target}")
    problems += ref_problems(plan, sources)
    problems += fidelity_problems(plan, protected or set())
    return plan, problems


def analysis_payload(
    brief: dict[str, Any],
    paragraphs: list[dict[str, str]],
    story_pack: dict[str, Any],
    output_language: str,
    *,
    max_beats: int = BEATS_DEFAULT,
    fidelity: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "brief": {k: brief[k] for k in BRIEF_FIELDS if k in brief},
        "output_language": output_language,
        "limits": {"max_beats": max_beats},
        **({"fidelity": fidelity} if fidelity else {}),
        "source": {"paragraphs": paragraphs},
        "story_pack": story_pack,
    }


def _family(model: str) -> str | None:
    name = (model or "").lower()
    if name.startswith(("gpt-", "o1", "o3", "o4")):
        return "openai"
    if name.startswith("gemini"):
        return "gemini"
    if name.startswith("claude"):
        return "anthropic"
    return None


def max_source_chars(model: str, setting: int) -> int:
    """The largest source sent whole to ``model``: the model family's limit, under the setting's ceiling."""
    return min(int(setting), SOURCE_CHARS_BY_FAMILY.get(_family(model) or "", SOURCE_CHARS_UNKNOWN))


def output_ceiling(model: str) -> int:
    from app.core.llm_stage_selection import resolve_max_output_tokens
    from app.workers.handlers.rc3_calls import MAX_OUTPUT_TOKENS

    return resolve_max_output_tokens(model, MAX_OUTPUT_TOKENS) or MAX_OUTPUT_TOKENS


def beat_cap(model: str, chars: int) -> int:
    """How many beats to ask for: about 40, about 60 for a long source, fewer when the model's output ceiling (half of
    it, the rest left for reasoning) could not hold that many."""
    wanted = BEATS_LONG_SOURCE if chars > LONG_SOURCE_CHARS else BEATS_DEFAULT
    return max(12, min(wanted, (output_ceiling(model) // 2) // OUTPUT_TOKENS_PER_BEAT))


def _cut_off_problems(result: CallResult) -> list[str]:
    if isinstance(result.reply, dict):
        return shape_errors(result.reply)[:MAX_RECORDED_PROBLEMS]
    return [result.error or "the reply was cut off"]


async def analyse(
    call: Caller,
    *,
    brief: dict[str, Any],
    paragraphs: list[dict[str, str]],
    story_pack: dict[str, Any],
    output_language: str,
    max_source_chars: int,
    max_beats: int = BEATS_DEFAULT,
    fidelity: dict[str, Any] | None = None,
) -> Outcome:
    """Call, check, repair once; never raises (an unexpected error is a fallback with its reason)."""
    reason = skip_reason(brief, paragraphs, max_source_chars)
    if reason is not None:
        return Outcome(plan=None, status="skipped", reason=reason)
    target = _target(brief)
    assert target is not None  # skip_reason refused a missing one
    sources, events = _known_refs(paragraphs, story_pack)
    protected = protected_refs(fidelity)
    calls = 0
    try:
        stage, file_name = ANALYSIS_STAGE
        first = await call(ACTIVE_RC4_NARRATIVE_ANALYSIS_PROMPT, stage, file_name,
                           analysis_payload(brief, paragraphs, story_pack, output_language, max_beats=max_beats,
                                            fidelity=fidelity))
        calls += 1
        if cut_off(first):
            # Cut off by the output ceiling: a repair would be cut off the same way.
            return Outcome(plan=None, status="fallback", reason=FALLBACK_TRUNCATED,
                           problems=_cut_off_problems(first), calls=calls)
        if not isinstance(first.reply, dict):
            # Nothing came back to repair (the provider failed or answered no JSON object).
            return Outcome(plan=None, status="fallback", reason=FALLBACK_CALL_FAILED,
                           problems=[first.error or "no reply"], calls=calls)
        plan, problems = problems_of(first.reply, target, sources, events, protected)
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
        if cut_off(second):
            return Outcome(plan=None, status="fallback", reason=FALLBACK_TRUNCATED,
                           problems=_cut_off_problems(second), calls=calls)
        if not isinstance(second.reply, dict):
            return Outcome(plan=None, status="fallback", reason=FALLBACK_CALL_FAILED,
                           problems=[second.error or "no reply", *problems][:MAX_RECORDED_PROBLEMS], calls=calls)
        repaired, left = problems_of(second.reply, target, sources, events, protected)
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


def resolve_route(settings: Any) -> Route:
    """The route of task ``narrative_analysis`` (provider, model, reasoning effort).

    ``model_routing.route_for`` decides: ``NARRATIVE_ANALYSIS_PROVIDER/_MODEL/_REASONING_EFFORT`` first, else the
    owner's model on OpenAI (gpt-6.2-sol, medium) under ``AI_DEFAULT_PROVIDER`` (auto = OpenAI with a key, else Gemini).
    The older settings ``narrative_analysis_llm_provider/_model`` are legacy pins, as A treats ``*_LLM_PROVIDER``: set
    explicitly (env, even to "gemini") or to a provider other than their default, they pin the call to it (its own
    model on Gemini, the owner's on OpenAI); and on Gemini their model is used (gemini-3.8-flash, Step 2's writing model) where the routing table would
    give the story-reasoning helper (gemini-3.5-flash-lite), too small to read a whole story.
    """
    from app.core.model_routing import route_for, route_on, task_configured

    if task_configured(TASK, settings):
        return route_for(TASK, settings=settings)
    legacy_provider = str(getattr(settings, "narrative_analysis_llm_provider", "") or "").strip().lower()
    legacy_model = str(getattr(settings, "narrative_analysis_llm_model", "") or "").strip()
    explicit = "narrative_analysis_llm_provider" in (getattr(settings, "model_fields_set", None) or set())
    if legacy_provider and legacy_provider != "auto" and (legacy_provider != LEGACY_DEFAULT_PROVIDER or explicit):
        route = route_on(TASK, legacy_provider, settings=settings)
    else:
        route = route_for(TASK, settings=settings)
    if route.provider == "gemini" and legacy_model:
        return Route(route.task, "gemini", legacy_model, None, route.max_output_tokens)
    return route


def api_key_for(provider_id: str, settings: Any) -> str:
    if provider_id == "gemini":
        return settings.gemini_api_key or ""
    if provider_id == "openai":
        return settings.openai_api_key or ""
    if provider_id == "anthropic":
        return settings.anthropic_api_key or ""
    return ""


class _DeeperThinking:
    """A Gemini provider whose calls think more than Step 2's other calls (``ask_stage`` asks for the least)."""

    def __init__(self, inner: Any, budget: int) -> None:
        self._inner = inner
        self._budget = budget

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    async def generate_structured(self, *args: Any, **kwargs: Any) -> Any:
        kwargs["thinking_budget"] = self._budget
        return await self._inner.generate_structured(*args, **kwargs)


def make_caller(recorder: Any, *, provider: Any, provider_id: str, model: str, api_key: str) -> Caller:
    """A ``Caller`` that books and records each call as the other Step 2 calls do, and never raises.

    Booking mirrors ``rc3_calls.call_stage`` (``book_rc3_call``: one ledger record per attempt, charged at the call's
    tokens whether or not the reply is usable).
    """
    from app.workers.handlers.rc3_calls import ask_stage, book_rc3_call

    schema = strict_json_schema()
    if provider_id == "gemini":
        provider = _DeeperThinking(provider, GEMINI_THINKING_BUDGET)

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
            # The routed task: ``ask_stage`` sends its reasoning effort on OpenAI (``stage_route``).
            task=TASK,
        )
        usage = result.usage
        ran_on, ran_model = result.provider_id or provider_id, result.model or model
        if recorder.job is not None:
            # 12-17 (cost ledger): one record per attempt, as call_stage; no attempts: booked from usage as before. A
            # cut-off or unusable reply carries its usage (Stream A round 2), so it is booked here exactly once.
            await book_rc3_call(recorder.job, provider_id=ran_on, model=ran_model, task=stage, usage=usage,
                                attempts=result.attempts,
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
    fidelity: dict[str, Any] | None = None,
) -> tuple[NarrativePlan | None, dict[str, Any]]:
    """The whole stage for the script job: ``(plan or None, run doc fields)``. Never raises.

    ``fidelity``: ``rc3_fidelity.editorial_inputs`` of the run's fidelity contract ({} or None without one)."""
    from app.providers.llm import get_llm_provider
    from app.services.rc4_narrative import store
    from app.services.rc4_narrative.prompt_view import summary
    from app.workers.handlers.rc3_calls import output_language

    model_record: dict[str, Any] = {}
    try:
        route = resolve_route(settings)
        provider_id, model = route.provider, route.model
        model_record = {"provider": provider_id, "model": model,
                        **({"reasoningEffort": route.reasoning_effort} if route.reasoning_effort else {})}
        limit = max_source_chars(model, settings.narrative_analysis_max_source_chars)
        reason = skip_reason(brief, paragraphs, limit)
        if reason is not None:
            await store.discard_narrative_plan(project_id, run_id)
            return None, {"narrativePlan": record_of(Outcome(plan=None, status="skipped", reason=reason), model_record)}
        language = await output_language(recorder)
        call = make_caller(recorder, provider=get_llm_provider(provider_id), provider_id=provider_id, model=model,
                           api_key=api_key_for(provider_id, settings))
        outcome = await analyse(call, brief=brief, paragraphs=paragraphs, story_pack=story_pack,
                                output_language=language, max_source_chars=limit,
                                max_beats=beat_cap(model, source_chars(paragraphs)), fidelity=fidelity or None)
    except Exception as exc:
        logger.warning("[RC4-NARRATIVE] the stage failed before its call; the run goes on without a plan", exc_info=True)
        outcome = Outcome(plan=None, status="fallback", reason=FALLBACK_ERROR, problems=[f"{type(exc).__name__}: {exc}"])
    if outcome.plan is None:
        # A plan an earlier attempt of this job stored is not this run's plan.
        await store.discard_narrative_plan(project_id, run_id)
        return None, {"narrativePlan": record_of(outcome, model_record)}
    try:
        await store.save_narrative_plan(project_id, run_id, outcome.plan, model=model_record, status=outcome.status,
                                        problems=outcome.problems)
    except Exception as exc:
        # A plan the storyboard cannot load would make Step 2 and Step 5 disagree: go on without it.
        logger.warning("[RC4-NARRATIVE] the plan could not be stored; the run goes on without it", exc_info=True)
        failed = Outcome(plan=None, status="fallback", reason=FALLBACK_STORE_FAILED,
                         problems=[f"{type(exc).__name__}: {exc}"], calls=outcome.calls)
        await store.discard_narrative_plan(project_id, run_id)
        return None, {"narrativePlan": record_of(failed, model_record)}
    record = {**summary(outcome.plan), "status": outcome.status, "calls": outcome.calls, "model": model_record,
              "repairedProblems": list(outcome.problems), "warnings": plan_warnings(outcome.plan)}
    return outcome.plan, {"narrativePlan": record}

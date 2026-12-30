"""The cost ledger (12-17, OpenAI migration, CONTRACTS §4): one record per paid provider operation, per attempt.

The owner's requirement is to know what producing one complete video really cost: every text, vision, image, video,
voice and audio call, with failed and retried calls kept apart. ``credit_transactions`` (``CreditsService``) holds what
each user was charged against their balance; this ledger holds what each operation cost and why, at the grain the
provider bills, so it can be reported per shot, scene, project, provider and model and reconciled with a provider's
billing export.

Where the records live: the top-level collection ``cost_ledger``, the same layout as ``credit_transactions`` (also
top-level, with ``user_id`` / ``project_id`` fields). Top-level because the reconciliation view reads every project's
records for one day and one provider in a single query, which a per-project subcollection could only do through a
collection-group index; a project's report filters on ``project_id``, the way the credits breakdowns already do.

How a record gets written (exactly one per attempt):
- ``CreditsService.record_credit`` writes one for every booking, first: the caller's detailed record when it passes
  ``ledger=``, else a plain one built from the booking's own arguments. So every path that charges credits is in the
  ledger, detailed or not, and no path writes two.
- ``book`` is the one entry point for new code: a charged record (``completed``, ``failed_charged``) goes through
  ``record_credit`` (ledger record + balance), an uncharged or unknown one is written to the ledger alone.

Duplicates: a record's document id is its ``operation_id``. It is deterministic only where an external id names the
call: the provider's request id (OpenAI ``x-request-id``, a Seedance task id), the bible's ``request_id`` or the
frontend's ``operation_key`` (as the record's call key). Any other paid call gets a fresh call key (a uuid), so two
real draws are never taken for one: a Gemini draw has no request id, and job identity alone (a style retry, a job
the reaper requeued) does not tell two paid calls apart. The record is written with ``create`` (create-if-absent),
which Firestore applies atomically across processes: a second write of the same operation fails with
``AlreadyExists`` (only that error; ``Aborted`` is contention, not a duplicate), and ``record_credit`` then charges
nothing if the first booking's credit row exists. A new attempt has a new number, so retries are always separate
records.

Failure rule (``attempt_status``), for an attempt that did not complete:
- usage returned by the provider: ``failed_charged`` (it billed those tokens; they are booked);
- refused before sending (``error_kind`` "refused"): ``failed_uncharged``;
- timeout or dropped connection after the request was sent: ``failed_unknown`` (the provider may have generated and
  billed; the ledger records it at no cost and the report counts it as exposure);
- an HTTP 4xx (validation, moderation, rate limit, quota) or 5xx answer with no usage: ``failed_uncharged``;
- a reply that came back but could not be read, with no usage: ``failed_unknown``;
- anything else: ``failed_unknown`` (never guessed as free or as charged).

Cost fields: ``actual_cost_usd`` only when the provider's own usage was priced (``cost_source`` "provider_usage");
``estimated_cost_usd`` always when a figure exists (a list price, a flat rate, the ceiling for an unknown model);
``cost_usd`` is the figure totals use (actual, else estimated, else 0). Missing usage is never invented: a field the
provider did not report stays ``None``.

Never raises into a job: every write is fail-open (logged).
"""

from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import logging
import re
import uuid
from collections.abc import Iterator
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from app.services.credits import (
    CACHED_INPUT_PRICING,
    DEFAULT_COST_USD,
    IMAGE_COST_TABLE,
    IMAGE_INPUT_PICTURE_USD,
    IMAGE_MODEL_PRICING,
    IMAGE_MODEL_THINKING_PRICE,
    LONG_CONTEXT_PRICING,
    IMAGE_PROVIDER_FLAT_USD,
    OPENAI_IMAGE_TOKEN_PRICING,
    PRICING_VERSIONS,
    SEEDANCE_ESTIMATE_PER_SECOND,
    SEEDANCE_PRICE_PER_MILLION_TOKENS,
    TOKEN_PRICING,
    VIDEO_COST_PER_SECOND,
)
from app.services.firestore import get_db

logger = logging.getLogger(__name__)

COLLECTION = "cost_ledger"
SCHEMA = "cost_ledger.v1"

# record_operation outcomes
WRITTEN, DUPLICATE, FAILED = "written", "duplicate", "failed"

COMPLETED = "completed"
FAILED_CHARGED = "failed_charged"
FAILED_UNCHARGED = "failed_uncharged"
FAILED_UNKNOWN = "failed_unknown"
STATUSES = (COMPLETED, FAILED_CHARGED, FAILED_UNCHARGED, FAILED_UNKNOWN)
CHARGED_STATUSES = frozenset({COMPLETED, FAILED_CHARGED})

PROVIDER_USAGE, PRICE_TABLE, FLAT_ESTIMATE, UNKNOWN = "provider_usage", "price_table", "flat_estimate", "unknown"
COST_SOURCES = (PROVIDER_USAGE, PRICE_TABLE, FLAT_ESTIMATE, UNKNOWN)

# The OpenAI standard tier holds up to this many input tokens per request; above it a long-context rate applies.
OPENAI_STANDARD_INPUT_LIMIT = 272_000
_SHOT = re.compile(r"^(S\d+)_SH\d+")
_SLUG = re.compile(r"[^A-Za-z0-9_.-]+")


# ---------------------------------------------------------------------------------------------------------------------
# Context and record
# ---------------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class CostContext:
    """Who and what a paid operation was for. Call sites build it once (``from_job``) and pass it down."""

    job_id: str | None = None
    project_id: str | None = None
    user_id: str | None = None
    job_type: str | None = None
    run_id: str | None = None
    scene_id: str | None = None
    shot_id: str | None = None
    task: str | None = None
    attempt: int = 1
    call_key: str | None = None
    # The job's execution (``retry_count``, the reaper's ``reclaim_count`` and the worker): a job re-run after a crash
    # pays again, so its calls are new operations.
    job_execution: str | None = None

    @classmethod
    def from_job(
        cls,
        job: Any,
        *,
        task: str | None = None,
        call_key: str | None = None,
        run_id: str | None = None,
        scene_id: str | None = None,
        shot_id: str | None = None,
    ) -> CostContext:
        """The context of ``job`` (a ``JobDocument`` or a stand-in with the same attributes; None gives an empty one)."""
        if job is None:
            return cls(task=task, call_key=call_key, run_id=run_id, scene_id=scene_id or scene_of(shot_id),
                       shot_id=shot_id)
        job_type = getattr(job, "type", None)
        shot = shot_id or _text(getattr(job, "rc3_shot_id", None))
        execution = _execution(job)
        return cls(
            job_id=_text(getattr(job, "id", None)),
            project_id=_text(getattr(job, "project_id", None)),
            user_id=_text(getattr(job, "user_id", None)),
            job_type=_text(getattr(job_type, "value", job_type)),
            run_id=run_id or _text(getattr(job, "rc3_run_id", None)) or _text(getattr(job, "run_id", None)),
            scene_id=scene_id or scene_of(shot),
            shot_id=shot,
            task=task,
            call_key=call_key,
            job_execution=execution,
        )

    def replace(self, **changes: Any) -> CostContext:
        return dataclasses.replace(self, **changes)


def _execution(job: Any) -> str | None:
    """One execution of ``job``: its retry count, the reaper's reclaim count and the worker that holds it."""
    parts = []
    for name in ("retry_count", "reclaim_count", "worker_id"):
        value = getattr(job, name, None)
        if value is None and name == "reclaim_count":
            value = 0  # a job never reclaimed (every job written before the reaper) is its first execution
        parts.append("" if value is None or isinstance(value, bool) else str(value))
    return ".".join(parts) if any(parts) else None


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def scene_of(shot_id: str | None) -> str | None:
    """``S03`` for the RC3 shot ``S03_SH12``; None for anything else."""
    match = _SHOT.match(shot_id or "")
    return match.group(1) if match else None


@dataclass
class CostRecord:
    """One paid (or attempted) provider operation. Field names are the Firestore document's (CONTRACTS §4)."""

    operation_id: str | None
    provider: str
    model: str | None
    task_type: str | None
    status: str = COMPLETED
    attempt: int = 1
    # ids
    job_id: str | None = None
    project_id: str | None = None
    user_id: str | None = None
    job_type: str | None = None
    run_id: str | None = None
    scene_id: str | None = None
    shot_id: str | None = None
    call_key: str | None = None
    provider_request_id: str | None = None
    # usage, as the provider reported it (None = not reported; never filled in by guess)
    input_tokens: int | None = None
    cached_input_tokens: int | None = None
    input_image_tokens: int | None = None
    input_text_tokens: int | None = None
    output_tokens: int | None = None
    reasoning_tokens: int | None = None
    thinking_tokens: int | None = None  # Gemini thoughts, billed on top of output
    video_tokens: int | None = None  # Seedance's billed token count
    output_images: int | None = None
    resolution: str | None = None
    seconds: float | None = None
    characters: int | None = None
    # cost
    estimated_cost_usd: float | None = None
    actual_cost_usd: float | None = None
    cost_source: str = UNKNOWN
    pricing_version: str | None = None
    booked_usd: float | None = None  # what was charged to the user's credits (None: nothing)
    credit_transaction_id: str | None = None
    # failure
    error: str | None = None
    error_kind: str | None = None
    http_status: int | None = None
    # context
    source: str | None = None  # the code path that wrote it
    notes: list[str] = field(default_factory=list)
    started_at: str | None = None
    ended_at: str | None = None
    created_at: str | None = None

    @property
    def cost_usd(self) -> float:
        """The figure totals use: the actual cost, else the estimate, else 0."""
        if self.actual_cost_usd is not None:
            return self.actual_cost_usd
        return self.estimated_cost_usd or 0.0

    @property
    def charged(self) -> bool:
        return self.status in CHARGED_STATUSES

    @property
    def is_estimate(self) -> bool:
        return self.actual_cost_usd is None

    def to_doc(self) -> dict[str, Any]:
        doc = dataclasses.asdict(self)
        doc["cost_usd"] = round(self.cost_usd, 8)
        doc["schema"] = SCHEMA
        created = self.created_at or datetime.now(UTC).isoformat()
        doc["created_at"] = created
        doc["created_date"] = created[:10]  # the reconciliation view's day, without a range query
        return doc


# ---------------------------------------------------------------------------------------------------------------------
# Operation ids
# ---------------------------------------------------------------------------------------------------------------------


def operation_id(ctx: CostContext, *, task: str | None, call_key: str | None, attempt: int,
                 request_id: str | None = None, discriminator: str | None = None) -> str:
    """The id of one attempt of one operation. With the provider's ``request_id`` it is that id's (the same in any
    process, whatever the job); else the call key's within the job's execution. Without either, a fresh one: nothing
    names the call, so it is never taken for another. ``discriminator`` keeps two records of one external id apart
    (a Seedance task's failure and its later completion)."""
    if request_id:
        parts = ["request", request_id, discriminator or ""]
    else:
        parts = [
            ctx.job_id or "", ctx.run_id or "", ctx.job_execution or "", task or "", ctx.scene_id or "",
            ctx.shot_id or "", call_key or uuid.uuid4().hex, str(attempt), discriminator or "",
        ]
    digest = hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()[:32]
    slug = _SLUG.sub("_", task or "call")[:40]
    return f"{slug}-{digest}-a{attempt}"


# ---------------------------------------------------------------------------------------------------------------------
# Pricing
# ---------------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Quote:
    cost_usd: float | None
    source: str
    pricing_version: str | None
    actual: bool
    notes: tuple[str, ...] = ()


def provider_of_model(model: str | None) -> str | None:
    name = (model or "").lower()
    if name.startswith(("gpt-", "o1", "o3", "o4", "chatgpt")):
        return "openai"
    if name.startswith(("gemini", "imagen", "veo")):
        return "gemini"
    if name.startswith("claude"):
        return "anthropic"
    if name.startswith(("seedream", "dola-seedream")):
        return "seedream"
    return None


def pricing_version(provider: str | None) -> str | None:
    key = (provider or "").split("_")[0]
    return PRICING_VERSIONS.get(key)


@dataclass(frozen=True)
class TokenUsage:
    """A text or vision call's usage, normalised from a ``Usage``, a recorder dict or an attempt's ``usage``. A count
    the provider did not report is None, never 0 by guess."""

    input_tokens: int | None = None
    output_tokens: int | None = None
    thinking_tokens: int | None = None
    cached_input_tokens: int | None = None
    reasoning_tokens: int | None = None
    input_image_tokens: int | None = None
    request_id: str | None = None
    provider: str | None = None
    model: str | None = None

    @property
    def billable(self) -> bool:
        """The provider reported some billed tokens."""
        return ((self.input_tokens or 0) + (self.output_tokens or 0) + (self.thinking_tokens or 0)) > 0


def _int(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def _count(value: Any) -> int | None:
    """A reported count (a whole number, 0 or more); None when it was not reported."""
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


# The breakdown counts a provider-neutral ``Usage`` defaults to 0 whether or not the provider reported them.
_BREAKDOWN = ("thinking_tokens", "cached_input_tokens", "reasoning_tokens", "input_image_tokens")


def _reported(counts: dict[str, int | None], provider: str | None, *, named: bool) -> dict[str, int | None]:
    """The breakdown counts with each 0 its provider does not report as None. A ``Usage`` (and the frontend's
    ``AiUsage``, a dict that names its provider) holds 0 for those; OpenAI reports its breakdown, 0 included. A dict
    that names no provider is taken as given."""
    if named and provider is None:
        return counts
    return {name: None if value == 0 and not (provider == "openai" and name != "thinking_tokens") else value
            for name, value in counts.items()}


def token_usage(usage: Any) -> TokenUsage | None:
    """``usage`` as a ``TokenUsage``; None when there is none."""
    if usage is None:
        return None
    if isinstance(usage, TokenUsage):
        return usage
    if isinstance(usage, dict):
        def get(*names: str) -> Any:
            for name in names:
                if usage.get(name) is not None:
                    return usage[name]
            return None

        provider = _text(get("provider"))
        return TokenUsage(
            input_tokens=_count(get("input_tokens", "inputTokens")),
            output_tokens=_count(get("output_tokens", "outputTokens")),
            request_id=_text(get("request_id", "requestId")),
            provider=provider,
            model=_text(get("model")),
            **_reported({
                "thinking_tokens": _count(get("thinking_tokens", "thinkingTokens", "thoughtTokens")),
                "cached_input_tokens": _count(get("cached_input_tokens", "cachedInputTokens")),
                "reasoning_tokens": _count(get("reasoning_tokens", "reasoningTokens")),
                "input_image_tokens": _count(get("input_image_tokens", "inputImageTokens")),
            }, provider, named=True),
        )
    provider = _text(getattr(usage, "provider", None))
    counts = _reported({name: _count(getattr(usage, name, None)) for name in _BREAKDOWN}, provider, named=False)
    return TokenUsage(
        input_tokens=_count(getattr(usage, "input_tokens", None)),
        output_tokens=_count(getattr(usage, "output_tokens", None)),
        request_id=_text(getattr(usage, "request_id", None)),
        provider=provider,
        model=_text(getattr(usage, "model", None)),
        **counts,
    )


def _ceiling_text_rates(provider: str | None) -> tuple[float, float]:
    """The dearest input and output rates known for ``provider`` (all providers when unknown): an unpriced model is
    estimated high, never at a token $0.01, so its spend cannot hide under the budget."""
    rates = [price for model, price in TOKEN_PRICING.items() if provider is None or provider_of_model(model) == provider]
    rates = rates or list(TOKEN_PRICING.values())
    return max(r[0] for r in rates), max(r[1] for r in rates)


def text_quote(model: str | None, usage: TokenUsage) -> Quote:
    """What a text or vision call cost from its usage.

    OpenAI: cached input at the cached rate, the rest of the input at the input rate, output (reasoning included) at
    the output rate, and the long-context rates for the whole request above 272K input where documented. Gemini:
    thinking tokens on top of output, at the output rate (as ``get_text_cost``). An unpriced model: the dearest known
    rates of its provider, flagged ``unknown``."""
    provider = provider_of_model(model)
    version = pricing_version(provider)
    notes: list[str] = []
    price = TOKEN_PRICING.get(model or "")
    inputs, outputs = usage.input_tokens or 0, (usage.output_tokens or 0) + (usage.thinking_tokens or 0)
    if price is None:
        in_rate, out_rate = _ceiling_text_rates(provider)
        cost = (inputs * in_rate + outputs * out_rate) / 1_000_000
        if not usage.billable:
            cost = DEFAULT_COST_USD
        notes.append(f"no price for model {model!r}: estimated at the dearest known rate of its provider")
        return Quote(cost, UNKNOWN, version, False, tuple(notes))
    if not usage.billable:
        # No usage reported (a stand-in, a frontend that sent zeros): what it cost is not known; never "actual".
        notes.append("no usage reported: the cost is not known")
        return Quote(0.0, UNKNOWN, version, False, tuple(notes))
    in_rate, out_rate = price
    cached_rate = CACHED_INPUT_PRICING.get(model or "")
    tier = LONG_CONTEXT_PRICING.get(model or "")
    if tier is not None and inputs > tier[0]:
        _, in_rate, cached_rate, out_rate = tier
        notes.append(f"long-context rate (input over {tier[0]:,} tokens)")
    elif provider == "openai" and inputs > OPENAI_STANDARD_INPUT_LIMIT:
        notes.append("input over 272K tokens: no long-context rate is documented for this model; standard rate used")
    cached = min(usage.cached_input_tokens or 0, inputs)
    if cached and cached_rate is None:
        cached_rate = in_rate
        notes.append("cached input has no separate rate for this model: priced as ordinary input")
    cost = ((inputs - cached) * in_rate + cached * (cached_rate or 0.0) + outputs * out_rate) / 1_000_000
    return Quote(cost, PROVIDER_USAGE, version, True, tuple(notes))


def image_quote(model: str | None, call: dict[str, Any] | None, images: int = 1) -> Quote:
    """What one image call cost, from ``call`` (``image_call()``'s dict or the provider's ``IMAGE_USAGE``).

    OpenAI: text input, picture input and output priced apart from the usage; without the text/picture split all input
    is priced at the picture rate (an upper bound, noted). Gemini: input, output and thinking tokens. No tokens: the
    model's list price per image (an estimate). An unpriced model: the dearest list price, flagged ``unknown``."""
    call = call or {}
    provider = provider_of_model(model)
    version = pricing_version(provider)
    in_tokens, out_tokens = call.get("inputTokens"), call.get("outputTokens")
    notes: list[str] = []
    table = OPENAI_IMAGE_TOKEN_PRICING.get(model or "")
    if table is not None and isinstance(out_tokens, int) and isinstance(in_tokens, int):
        text_in, image_in = _count(call.get("inputTextTokens")), _count(call.get("inputImageTokens"))
        cached = min(_count(call.get("cachedInputTokens")) or 0, in_tokens)
        if text_in is not None and image_in is not None:
            # Cached input is part of the input; which part is not said, so it comes off the text first (the prompt
            # prefix is what repeats), then the pictures, each at its own cached rate.
            cached_text = min(cached, text_in)
            cached_image = min(cached - cached_text, image_in)
            input_cost = ((text_in - cached_text) * table["text_input"] + cached_text * table["cached_text_input"]
                          + (image_in - cached_image) * table["image_input"]
                          + cached_image * table["cached_image_input"])
            if cached:
                notes.append("cached input priced at the cached text rate first, then the cached picture rate")
            cost = (input_cost + out_tokens * table["output"]) / 1_000_000
            return Quote(cost, PROVIDER_USAGE, version, True, tuple(notes))
        # No text/picture split: all input at the picture rate. An upper bound, so an estimate, not the actual cost.
        notes.append("input text/picture split not reported: all input priced at the picture rate (upper bound)")
        cost = (in_tokens * table["image_input"] + out_tokens * table["output"]) / 1_000_000
        return Quote(cost, PRICE_TABLE, version, False, tuple(notes))
    pricing = IMAGE_MODEL_PRICING.get(model or "")
    if pricing is None:
        ceiling = max(p[2] for p in IMAGE_MODEL_PRICING.values()) * max(images, 1)
        notes.append(f"no price for image model {model!r}: estimated at the dearest known list price per image")
        return Quote(ceiling, UNKNOWN, version, False, tuple(notes))
    input_price, output_price, per_image = pricing
    inputs = call.get("inputImages")
    if model in IMAGE_INPUT_PICTURE_USD and isinstance(inputs, int):
        notes.append(f"{inputs} input pictures billed by count")
        return Quote(round(per_image * max(images, 1) + inputs * IMAGE_INPUT_PICTURE_USD[model], 6), PRICE_TABLE, version,
                     True, tuple(notes))
    if out_tokens and (input_price or output_price):
        thinking = (call.get("thoughtTokens") or 0) * IMAGE_MODEL_THINKING_PRICE.get(model or "", 0.0)
        cost = ((in_tokens or 0) * input_price + out_tokens * output_price + thinking) / 1_000_000
        return Quote(cost, PROVIDER_USAGE, version, True, tuple(notes))
    notes.append("no token usage reported: the model's list price per image")
    return Quote(per_image * max(images, 1), PRICE_TABLE, version, False, tuple(notes))


def image_call_from_usage(usage: Any, model: str | None = None) -> dict[str, Any]:
    """An image call's usage in any of its shapes (``image_call()``'s / ``IMAGE_USAGE``'s camelCase dict, a §2 ``Usage``
    or the frontend's ``AiUsage`` in snake_case, OpenAI's raw ``usage`` with ``input_tokens_details``) as the camelCase
    call dict ``image_quote`` reads. Picture input is part of ``input_tokens`` (§2): when only the picture count is
    given, the text count is the rest."""
    if not isinstance(usage, dict):
        tokens = token_usage(usage)
        usage = {} if tokens is None else {
            "input_tokens": tokens.input_tokens, "output_tokens": tokens.output_tokens,
            "input_image_tokens": tokens.input_image_tokens, "cached_input_tokens": tokens.cached_input_tokens,
            "thinking_tokens": tokens.thinking_tokens, "request_id": tokens.request_id, "model": tokens.model}

    def get(*names: str) -> Any:
        for name in names:
            value = usage.get(name)
            if value is not None:
                return value
        return None

    def count(*names: str) -> int | None:
        value = get(*names)
        return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None

    details = usage.get("input_tokens_details") if isinstance(usage.get("input_tokens_details"), dict) else {}
    call: dict[str, Any] = {"model": _text(get("model")) or model, "requestId": _text(get("requestId", "request_id"))}
    in_tokens, out_tokens = count("inputTokens", "input_tokens"), count("outputTokens", "output_tokens")
    if in_tokens is not None:
        call["inputTokens"] = in_tokens
    if out_tokens is not None:
        call["outputTokens"] = out_tokens
    pictures = count("inputImages", "input_images")
    if pictures is not None:
        call["inputImages"] = pictures
    image = count("inputImageTokens", "input_image_tokens")
    image = image if image is not None else (details.get("image_tokens") if isinstance(details.get("image_tokens"), int)
                                             else None)
    text = count("inputTextTokens", "input_text_tokens")
    text = text if text is not None else (details.get("text_tokens") if isinstance(details.get("text_tokens"), int)
                                          else None)
    if image is not None and text is None and in_tokens is not None and image <= in_tokens:
        text = in_tokens - image
    if image is not None and text is not None:
        call["inputImageTokens"], call["inputTextTokens"] = image, text
    cached = count("cachedInputTokens", "cached_input_tokens")
    cached = cached if cached is not None else (details.get("cached_tokens") if isinstance(details.get("cached_tokens"),
                                                                                             int) else None)
    if cached:
        call["cachedInputTokens"] = cached
    thoughts = count("thoughtTokens", "thinking_tokens", "thinkingTokens")
    if thoughts:
        call["thoughtTokens"] = thoughts
    return call


def flat_image_quote(job_type: str, provider_id: str) -> Quote:
    """The flat per-image price a job type books (``get_credit_cost``'s table), as a quote."""
    if provider_id in IMAGE_PROVIDER_FLAT_USD:
        return Quote(IMAGE_PROVIDER_FLAT_USD[provider_id], FLAT_ESTIMATE, PRICING_VERSIONS["image_flat"], False)
    cost = IMAGE_COST_TABLE.get((job_type, provider_id))
    if cost is None:
        return Quote(DEFAULT_COST_USD, UNKNOWN, PRICING_VERSIONS["image_flat"], False,
                     (f"no flat price for {job_type}/{provider_id}",))
    return Quote(cost, FLAT_ESTIMATE, PRICING_VERSIONS["image_flat"], False)


def video_quote(provider_id: str, *, tokens: int | None = None, seconds: float | None = None) -> Quote:
    """A video render: Seedance from its billed token count (actual), else its measured per-second rate (estimate);
    other providers from their per-second list rate."""
    if provider_id == "seedance":
        if isinstance(tokens, int) and tokens > 0:
            return Quote(tokens * SEEDANCE_PRICE_PER_MILLION_TOKENS / 1_000_000, PROVIDER_USAGE,
                         PRICING_VERSIONS["seedance"], True)
        return Quote((seconds or 0) * SEEDANCE_ESTIMATE_PER_SECOND, FLAT_ESTIMATE,
                     PRICING_VERSIONS["seedance"], False, ("no token count returned: per-second estimate",))
    rate = VIDEO_COST_PER_SECOND.get(provider_id)
    if rate is None:
        ceiling = max(VIDEO_COST_PER_SECOND.values())
        return Quote(ceiling * (seconds or 0), UNKNOWN, PRICING_VERSIONS["video_flat"], False,
                     (f"no per-second price for {provider_id!r}: dearest known rate",))
    return Quote(rate * (seconds or 0), PRICE_TABLE, PRICING_VERSIONS["video_flat"], False)


def given_quote(cost_usd: float, *, provider: str, estimated: bool, source: str | None = None) -> Quote:
    """A cost a caller already computed (an audio rate, a per-call fee) as a quote: ``price_table`` unless ``source``
    says otherwise; actual only when the caller says it is not estimated and it came from provider usage."""
    src = source or (FLAT_ESTIMATE if estimated else PRICE_TABLE)
    return Quote(float(cost_usd), src, pricing_version(provider), src == PROVIDER_USAGE and not estimated)


# ---------------------------------------------------------------------------------------------------------------------
# The failure rule
# ---------------------------------------------------------------------------------------------------------------------


def attempt_status(attempt: dict[str, Any]) -> str:
    """The ledger status of one §6 attempt dict (the rule in the module docstring)."""
    if attempt.get("status") == "completed":
        return COMPLETED
    usage = token_usage(attempt.get("usage"))
    if usage is not None and usage.billable:
        return FAILED_CHARGED
    kind = attempt.get("error_kind")
    if kind == "refused":
        return FAILED_UNCHARGED
    if kind in ("timeout", "connection", "invalid_reply"):
        return FAILED_UNKNOWN
    http = attempt.get("http_status")
    if isinstance(http, int) and not isinstance(http, bool) and 400 <= http < 600:
        return FAILED_UNCHARGED
    return FAILED_UNKNOWN


# ---------------------------------------------------------------------------------------------------------------------
# Record builders
# ---------------------------------------------------------------------------------------------------------------------


def _base(ctx: CostContext, *, provider: str, model: str | None, task: str | None, attempt: int,
          call_key: str | None, request_id: str | None, status: str, source: str,
          discriminator: str | None = None) -> CostRecord:
    task = task or ctx.task
    # A call nothing names (no request id, no call key) gets a fresh key: it is a paid call of its own.
    key = call_key or ctx.call_key or (None if request_id else uuid.uuid4().hex)
    return CostRecord(
        operation_id=operation_id(ctx, task=task, call_key=key, attempt=attempt, request_id=request_id,
                                  discriminator=discriminator),
        provider=provider, model=model, task_type=task, status=status, attempt=attempt,
        job_id=ctx.job_id, project_id=ctx.project_id, user_id=ctx.user_id, job_type=ctx.job_type, run_id=ctx.run_id,
        scene_id=ctx.scene_id, shot_id=ctx.shot_id, call_key=key,
        provider_request_id=request_id, source=source,
    )


def _apply_quote(record: CostRecord, quote: Quote) -> CostRecord:
    record.estimated_cost_usd = quote.cost_usd
    record.actual_cost_usd = quote.cost_usd if quote.actual else None
    record.cost_source = quote.source
    record.pricing_version = quote.pricing_version
    record.notes.extend(quote.notes)
    return record


def _usage_fields(record: CostRecord, usage: TokenUsage) -> None:
    record.input_tokens = usage.input_tokens
    record.output_tokens = usage.output_tokens
    record.cached_input_tokens = usage.cached_input_tokens
    record.reasoning_tokens = usage.reasoning_tokens
    record.input_image_tokens = usage.input_image_tokens
    record.thinking_tokens = usage.thinking_tokens


def text_record(ctx: CostContext, *, provider: str, model: str | None, usage: Any, task: str | None = None,
                attempt: int | None = None, call_key: str | None = None, status: str = COMPLETED,
                source: str = "text_call") -> CostRecord:
    """A text or vision call that returned ``usage``."""
    tokens = token_usage(usage) or TokenUsage()
    record = _base(ctx, provider=tokens.provider or provider, model=tokens.model or model, task=task,
                   attempt=attempt or ctx.attempt, call_key=call_key, request_id=tokens.request_id, status=status,
                   source=source)
    _usage_fields(record, tokens)
    return _apply_quote(record, text_quote(record.model, tokens))


def _failed(status: str) -> str | None:
    """A failed attempt's records are told apart from a completion under the same external id (a Seedance task that
    failed to poll and later finished)."""
    return None if status == COMPLETED else status


def records_from_attempts(ctx: CostContext, attempts: list[dict[str, Any]], *, provider: str, model: str | None,
                          task: str | None = None, call_key: str | None = None,
                          source: str = "text_call") -> list[CostRecord]:
    """One record per §6 attempt dict, retries and failures included."""
    records: list[CostRecord] = []
    for index, attempt in enumerate(attempts, 1):
        if not isinstance(attempt, dict):
            continue
        number = attempt.get("attempt") if isinstance(attempt.get("attempt"), int) else index
        status = attempt_status(attempt)
        usage = token_usage(attempt.get("usage"))
        a_provider = _text(attempt.get("provider")) or provider
        a_model = _text(attempt.get("model")) or model
        request_id = _text(attempt.get("request_id")) or (usage.request_id if usage else None)
        if usage is not None and status in CHARGED_STATUSES:
            record = text_record(ctx, provider=a_provider, model=a_model, usage=usage, task=task, attempt=number,
                                 call_key=call_key, status=status, source=source)
            record.provider_request_id = request_id
            record.operation_id = operation_id(ctx, task=record.task_type, call_key=record.call_key,
                                               attempt=number, request_id=request_id, discriminator=_failed(status))
        else:
            record = _base(ctx, provider=a_provider, model=a_model, task=task, attempt=number, call_key=call_key,
                           request_id=request_id, status=status, source=source, discriminator=_failed(status))
            record.pricing_version = pricing_version(a_provider) or pricing_version(provider_of_model(a_model))
            record.cost_source = PROVIDER_USAGE if status == FAILED_UNCHARGED else UNKNOWN
            record.estimated_cost_usd = 0.0 if status == FAILED_UNCHARGED else None
            record.actual_cost_usd = 0.0 if status == FAILED_UNCHARGED else None
            if status == FAILED_UNKNOWN:
                record.notes.append("no usage returned: the provider may have charged; not booked")
            elif status == COMPLETED:
                record.notes.append("completed without usage: the cost is not known")
        record.error = _text(attempt.get("error"))
        record.error_kind = _text(attempt.get("error_kind"))
        http = attempt.get("http_status")
        record.http_status = http if isinstance(http, int) and not isinstance(http, bool) else None
        record.started_at = _time(attempt.get("started_at"))
        record.ended_at = _time(attempt.get("ended_at"))
        records.append(record)
    return records


def image_records(ctx: CostContext, call: dict[str, Any], *, provider: str, task: str | None = None,
                  call_key: str | None = None, source: str = "image_call") -> list[CostRecord]:
    """The records of one image call: one per attempt in ``call["attempts"]`` when the provider listed them, else
    one completed record from the call's usage."""
    model = _text(call.get("model"))
    attempts = [a for a in (call.get("attempts") or []) if isinstance(a, dict)]
    if not attempts:
        attempts = [{"attempt": 1, "status": "completed", "request_id": call.get("requestId")}]
    records: list[CostRecord] = []
    for index, attempt in enumerate(attempts, 1):
        number = attempt.get("attempt") if isinstance(attempt.get("attempt"), int) else index
        status = attempt_status(attempt) if attempt.get("status") != "completed" else COMPLETED
        request_id = _text(attempt.get("request_id")) or _text(call.get("requestId"))
        record = _base(ctx, provider=_text(attempt.get("provider")) or provider,
                       model=_text(attempt.get("model")) or model, task=task, attempt=number, call_key=call_key,
                       request_id=request_id, status=status, source=source, discriminator=_failed(status))
        if status == COMPLETED:
            record.input_tokens = call.get("inputTokens") if isinstance(call.get("inputTokens"), int) else None
            record.output_tokens = call.get("outputTokens") if isinstance(call.get("outputTokens"), int) else None
            record.thinking_tokens = call.get("thoughtTokens") if isinstance(call.get("thoughtTokens"), int) else None
            for name, key in (("input_image_tokens", "inputImageTokens"), ("input_text_tokens", "inputTextTokens"),
                              ("cached_input_tokens", "cachedInputTokens")):
                value = call.get(key)
                setattr(record, name, value if isinstance(value, int) else None)
            record.output_images = 1
            record.resolution = _text(call.get("size"))
            _apply_quote(record, image_quote(record.model, call))
        elif status == FAILED_CHARGED:
            # The provider's call-level usage (``IMAGE_USAGE``) belongs to its last attempt and carries the input split
            # a ``Usage`` cannot (a ``Usage`` holds 0 for "not reported"); an earlier attempt has only its own usage.
            last = index == len(attempts) and isinstance(call.get("inputTokens"), int)
            _apply_quote(record, image_quote(record.model, call if last else
                                             image_call_from_usage(attempt.get("usage"), record.model)))
        else:
            record.pricing_version = pricing_version(record.provider)
            record.cost_source = PROVIDER_USAGE if status == FAILED_UNCHARGED else UNKNOWN
            record.estimated_cost_usd = 0.0 if status == FAILED_UNCHARGED else None
            record.actual_cost_usd = 0.0 if status == FAILED_UNCHARGED else None
        record.error = _text(attempt.get("error"))
        record.error_kind = _text(attempt.get("error_kind"))
        http = attempt.get("http_status")
        record.http_status = http if isinstance(http, int) and not isinstance(http, bool) else None
        records.append(record)
    return records


def video_record(ctx: CostContext, *, provider: str, model: str | None, tokens: int | None, seconds: float | None,
                 task: str | None = "video_render", call_key: str | None = None, resolution: str | None = None,
                 source: str = "video_render") -> CostRecord:
    """A finished video render. ``call_key`` should be the provider's task id: a resumed job polling the same task
    books it once."""
    record = _base(ctx, provider=provider, model=model, task=task, attempt=ctx.attempt, call_key=call_key,
                   request_id=call_key, status=COMPLETED, source=source)
    record.video_tokens = tokens if isinstance(tokens, int) and tokens > 0 else None
    record.seconds = float(seconds) if isinstance(seconds, int | float) and not isinstance(seconds, bool) else None
    record.resolution = resolution
    return _apply_quote(record, video_quote(provider, tokens=tokens, seconds=seconds))


def priced_record(ctx: CostContext, *, provider: str, model: str | None, cost_usd: float, estimated: bool,
                  task: str | None = None, call_key: str | None = None, characters: int | None = None,
                  seconds: float | None = None, cost_source: str | None = None, source: str = "priced_call",
                  request_id: str | None = None) -> CostRecord:
    """A call whose cost the caller computed from its own measure (characters, seconds, a per-call fee)."""
    record = _base(ctx, provider=provider, model=model, task=task, attempt=ctx.attempt, call_key=call_key,
                   request_id=request_id, status=COMPLETED, source=source)
    record.characters = characters
    record.seconds = float(seconds) if isinstance(seconds, int | float) and not isinstance(seconds, bool) else None
    return _apply_quote(record, given_quote(cost_usd, provider=provider, estimated=estimated, source=cost_source))


def record_for_credit(*, provider_id: str, job_type: str, cost_usd: float, estimated: bool) -> CostRecord:
    """The plain record of a booking whose caller passed no detail (no model, no usage): every booking still has one.
    Its id comes from the credit row (``bind_credit``), so it never collides and never dedupes."""
    provider = provider_id.split("_")[0] if provider_id else "unknown"
    record = CostRecord(operation_id=None, provider=provider, model=None, task_type=job_type, source="record_credit")
    record.estimated_cost_usd = float(cost_usd)
    record.cost_source = FLAT_ESTIMATE if estimated else PRICE_TABLE
    record.pricing_version = pricing_version(provider)
    record.notes.append(f"booked as {provider_id!r} without usage detail")
    return record


def bind_credit(record: CostRecord, *, user_id: str, project_id: str, job_id: str, job_type: str, booked_usd: float,
                credit_transaction_id: str) -> CostRecord:
    """``record`` tied to the credit row that charges it (ids the caller left empty are filled from the booking)."""
    record = dataclasses.replace(record, notes=list(record.notes))
    record.user_id = record.user_id or user_id
    record.project_id = record.project_id or project_id
    record.job_id = record.job_id or job_id
    record.job_type = record.job_type or job_type
    record.booked_usd = booked_usd
    record.credit_transaction_id = credit_transaction_id
    if not record.operation_id:
        record.operation_id = f"credit-{credit_transaction_id}"
    return record


def _time(value: Any) -> str | None:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, int | float) and not isinstance(value, bool):
        return datetime.fromtimestamp(value, UTC).isoformat()
    return _text(value)


# ---------------------------------------------------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------------------------------------------------

# The detailed record the next ``record_credit`` in this task books with. A scope rather than a new argument on the
# bookings: many tests stand in for ``record_credit`` or ``book_rc3_cost`` and compare the arguments they receive, and
# under a stand-in the record is simply not written while the booking the test observes stays the same.
_PENDING: ContextVar[CostRecord | None] = ContextVar("cost_ledger_pending", default=None)


@contextlib.contextmanager
def ledger_scope(record: CostRecord | None) -> Iterator[None]:
    """The booking inside (one ``record_credit``) is written to the ledger as ``record``; None changes nothing."""
    token = _PENDING.set(record)
    try:
        yield
    finally:
        _PENDING.reset(token)


def take_pending() -> CostRecord | None:
    """The scope's record, consumed: a second booking in the same scope gets its own plain record, never a copy."""
    record = _PENDING.get()
    if record is not None:
        _PENDING.set(None)
    return record



def _already_exists(exc: Exception) -> bool:
    try:
        from google.api_core.exceptions import AlreadyExists
    except Exception:  # pragma: no cover - the SDK is a dependency
        return False
    # Only a create of an existing document. ``Aborted`` (contention) is a ``Conflict`` too, and is not a duplicate.
    return isinstance(exc, AlreadyExists)


# ``earlier_charge`` states
CHARGED, CHARGE_IN_FLIGHT, CHARGE_LOST, CHARGE_UNREADABLE = "charged", "in_flight", "lost", "unreadable"
# How long a booking may take between its ledger record and its credit row before a missing row means it was cut off.
CHARGE_GRACE_SECONDS = 120


async def earlier_charge(operation_id: str, *, db: Any = None, now: datetime | None = None) -> tuple[str, str | None]:
    """What became of the earlier booking of ``operation_id`` (its ledger record exists): ``CHARGED`` (its credit row
    exists, or it was recorded on the ledger alone, uncharged on purpose), ``CHARGE_IN_FLIGHT`` (no row yet, the record
    is younger than ``CHARGE_GRACE_SECONDS``: another worker is writing it), ``CHARGE_LOST`` (no row, older: the booking
    was cut off; the row id is returned so the charge can be finished under it) or ``CHARGE_UNREADABLE`` (a read
    failed: nothing is charged, never twice). Never raises."""
    try:
        from app.services.credits import CreditsService

        client = db if db is not None else get_db()
        snap = await client.collection(COLLECTION).document(operation_id).get()
        doc = (snap.to_dict() or {}) if snap.exists else {}
        tx = doc.get("credit_transaction_id")
        if not tx:
            return CHARGED, None
        row = await client.collection(CreditsService.TRANSACTIONS_COLLECTION).document(tx).get()
        if row.exists:
            return CHARGED, tx
        created = datetime.fromisoformat(str(doc.get("created_at")))
        age = ((now or datetime.now(UTC)) - created).total_seconds()
        return (CHARGE_LOST if age > CHARGE_GRACE_SECONDS else CHARGE_IN_FLIGHT), tx
    except Exception:
        logger.warning(f"[COST-LEDGER] could not read the earlier booking of {operation_id}", exc_info=True)
        return CHARGE_UNREADABLE, None


async def record_operation(record: CostRecord, *, db: Any = None) -> str:
    """Write ``record`` create-if-absent. ``WRITTEN``, ``DUPLICATE`` (the operation is already recorded) or ``FAILED``
    (logged). Never raises."""
    try:
        if not record.operation_id:
            raise ValueError("a ledger record needs an operation id")
        client = db if db is not None else get_db()
        await client.collection(COLLECTION).document(record.operation_id).create(record.to_doc())
        return WRITTEN
    except Exception as exc:
        if _already_exists(exc):
            logger.info(f"[COST-LEDGER] {record.operation_id} already recorded")
            return DUPLICATE
        logger.warning(f"[COST-LEDGER] could not write {record.operation_id} "
                       f"({record.provider}/{record.model}, job={record.job_id}): {type(exc).__name__}: {exc}")
        return FAILED


async def book(record: CostRecord, *, credits: Any = None, update_job_doc: bool = True,
               booking_provider_id: str | None = None) -> str:
    """The one entry point for a paid call's record: a charged record is booked on the user's credits by
    ``record_credit`` (which writes this record to the ledger first), anything else is written to the ledger alone.
    Never raises. Returns "booked", ``DUPLICATE`` (the operation's earlier booking stands), or ``record_operation``'s
    outcome."""
    try:
        if record.charged and record.user_id and record.job_id:
            from app.services.credits import get_credits_service

            service = credits if credits is not None else get_credits_service()
            with ledger_scope(record):
                charged = await service.record_credit(
                    user_id=record.user_id,
                    project_id=record.project_id or "unknown",
                    job_id=record.job_id,
                    job_type=record.job_type or record.task_type or "unknown",
                    provider_id=booking_provider_id or record.provider,
                    cost_usd=max(record.cost_usd, 0.0),
                    update_job_doc=update_job_doc,
                    estimated=record.is_estimate,
                )
            return DUPLICATE if charged is False else "booked"
        if record.charged:
            record.notes.append("no user or job to charge: recorded in the ledger only")
        return await record_operation(record)
    except Exception:
        logger.warning(f"[COST-LEDGER] booking {record.operation_id} failed", exc_info=True)
        return FAILED


def job_record(job: Any, *, provider: str, model: str | None, task: str, cost_usd: float, estimated: bool,
               characters: int | None = None, seconds: float | None = None, call_key: str | None = None,
               cost_source: str | None = None, source: str = "priced_call") -> CostRecord | None:
    """A priced call of ``job`` (an audio synthesis, a music track, a per-call fee) as a record, for a booking's
    ``ledger=``. Without ``call_key`` the call gets a fresh one: it has no natural identity to dedupe on, and each
    such call was really paid. None when it cannot be built (the booking then writes its plain record)."""
    try:
        import uuid

        ctx = CostContext.from_job(job, task=task)
        return priced_record(ctx, provider=provider, model=model, cost_usd=cost_usd, estimated=estimated, task=task,
                             call_key=call_key or uuid.uuid4().hex, characters=characters, seconds=seconds,
                             cost_source=cost_source, source=source)
    except Exception:
        logger.warning(f"[COST-LEDGER] could not build the record of {task}", exc_info=True)
        return None


def job_text_record(job: Any, *, provider: str | None, model: str | None, usage: Any, task: str,
                    call_key: str | None = None) -> CostRecord | None:
    """A text call of ``job`` that returned ``usage``, for a booking's ``ledger=``: the provider and model that
    answered (the routed ones, never the old fixed ``gemini_text``), its tokens and its price. Without ``call_key``
    the call gets a fresh one (each such call was really paid). None when it cannot be built (the booking then writes
    its plain record)."""
    try:
        import uuid

        ctx = CostContext.from_job(job, task=task)
        return text_record(ctx, provider=(provider or "gemini").lower(), model=model, usage=usage, task=task,
                           call_key=call_key or uuid.uuid4().hex, source="text_call")
    except Exception:
        logger.warning(f"[COST-LEDGER] could not build the record of {task}", exc_info=True)
        return None


async def record_tool_image(*, user_id: str | None, job_type: str, task: str, provider: str = "gemini",
                            caller_key: bool = False, flat_usd: float | None = None) -> str:
    """12-17: a synchronous image tool that charges no credits today (the anime-background and 3D-render routes,
    INVENTORY C12/C13): its draw is written to the ledger alone, so its cost is known without changing what the user
    is charged. Priced from the provider's usage (``image_call()``) when there is one, else ``flat_usd`` as an
    estimate. ``caller_key``: the request brought its own provider key, so the provider bills the caller, not us.
    Never raises."""
    try:
        import uuid

        ctx = CostContext(job_id=f"tool-{uuid.uuid4()}", user_id=user_id, project_id="unknown", job_type=job_type,
                          task=task, call_key=uuid.uuid4().hex)
        if flat_usd is None:
            from app.workers.handlers.rc3_calls import image_call

            [record] = image_records(ctx, image_call(), provider=provider, task=task, source="tool_image")[-1:]
        else:
            record = priced_record(ctx, provider=provider, model=None, cost_usd=flat_usd, estimated=True, task=task,
                                   source="tool_image")
            record.output_images = 1
        record.notes.append("recorded only: this tool charges no credits")
        if caller_key:
            record.notes.append("drawn with the caller's own provider key: billed to the caller")
        return await record_operation(record)
    except Exception:
        logger.warning(f"[COST-LEDGER] could not record the {task} draw", exc_info=True)
        return FAILED

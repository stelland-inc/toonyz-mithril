"""Credits tracking service for recording AI provider API usage costs."""

import logging
import math
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from google.cloud import firestore

from app.core.image_models import SEEDREAM_IMAGE_MODEL
from app.services.firestore import get_db

if TYPE_CHECKING:
    from app.providers.llm.base import Usage

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Simple in-memory TTL cache for date-filtered queries
# ---------------------------------------------------------------------------

_CACHE_TTL_SECONDS = 300  # 5 minutes


@dataclass
class _CacheEntry:
    data: Any
    expires_at: float


_query_cache: dict[str, _CacheEntry] = {}


def _cache_get(key: str) -> Any | None:
    entry = _query_cache.get(key)
    if entry and time.monotonic() < entry.expires_at:
        return entry.data
    _query_cache.pop(key, None)
    return None


def _cache_set(key: str, data: Any) -> None:
    _query_cache[key] = _CacheEntry(data=data, expires_at=time.monotonic() + _CACHE_TTL_SECONDS)

# Flat per-image costs: (job_type, provider_id) -> USD per image
IMAGE_COST_TABLE: dict[tuple[str, str], float] = {
    # Gemini image-output models
    ("image", "gemini"): 0.039,
    ("background", "gemini"): 0.039,
    ("prop_design_sheet", "gemini"): 0.039,
    ("panel", "gemini"): 0.134,
    ("panel_colorizer", "gemini"): 0.134,
    ("panel_colorizer", "gemini_flash"): 0.134,
    ("storyboard_editor", "gemini"): 0.039,
    ("webtoon_panel", "gemini"): 0.039,
    ("webtoon_panel", "gemini_flash"): 0.039,
    # CharacterSheetGenerator — a synchronous frontend route with no backend
    # job_id (see character_labeling_judge.py), so these direct image calls
    # were entirely invisible to Cost by Stage until this entry was added.
    ("character_sheet_profile", "gemini"): 0.039,  # single 1:1 headshot
    ("character_sheet_master", "gemini"): 0.134,  # 16:9 4-view sheet, same tier as "panel"
    # generate_bg_sheet/generate-image calls ModelsLab z-image-turbo, not
    # Gemini — same subscription-plan, no-per-call-cost model as the other
    # z_image_turbo entries below. Recorded as $0 so the stage still shows up.
    ("background", "z_image_turbo"): 0.0,
    # xAI Grok image
    ("panel", "grok"): 0.02,
    ("panel_colorizer", "grok"): 0.02,
    # ModelsLab z_image_turbo / flux2_dev — subscription plan, no per-call cost
    ("panel", "z_image_turbo"): 0.0,
    ("panel_colorizer", "z_image_turbo"): 0.0,
    ("panel", "flux2_dev"): 0.0,
    ("panel_colorizer", "flux2_dev"): 0.0,
    ("panel_colorizer", "flux_klein"): 0.0,
    # WaveSpeed GPT-Image-2-Edit (medium quality, 2k resolution)
    ("prop_design_sheet", "wavespeed_gpt_image_2"): 0.06,
    # PixAI style converter
    ("style_converter", "pixai"): 0.09,
    # ModelsLab flux-klein style converter — subscription plan, no per-call cost
    ("style_converter", "modelslab"): 0.0,
}

# Token-based pricing for text/multimodal models: model -> (input $/1M, output $/1M)
TOKEN_PRICING: dict[str, tuple[float, float]] = {
    # Kept to price past records (and any call still on 2.5 before the switch).
    "gemini-2.5-pro": (1.25, 10.00),
    "gemini-2.5-flash": (0.30, 2.50),
    # D-1/D-2/D-3 (Gemini 2.5 replacement), Google paid Standard rates read 2026-11-17.
    # gemini-3.8-flash is $0.75 / $3.75 through 2026-12-31; D-7 books its 2027-01-01 rate.
    "gemini-3.8-flash": (1.50, 7.50),
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-3.1-pro-preview": (2.00, 12.00),
    "gemini-3-flash-preview": (0.30, 2.50),  # TODO: confirm official rate
    # 12-18: Gemini 4, paid Standard rates from ai.google.dev/gemini-api/docs/pricing (flat over the 1M context;
    # thinking billed as output). Read for the owner's Direction trial.
    "gemini-4-hydrogen": (1.50, 7.50),
    "gemini-4-neon": (3.00, 15.00),
    # Per-job llm_provider override presets (app/core/llm_stage_selection.py, #859)
    "gpt-4.1": (2.00, 8.00),  # verified against OpenAI pricing
    "gpt-4.1-mini": (0.40, 1.60),  # verified against OpenAI pricing
    "gpt-5.6-terra": (2.00, 12.00),  # verified against OpenAI pricing
    "gpt-5.6-luna": (0.20, 1.20),  # verified against OpenAI pricing
    "claude-opus-5-5": (4.00, 20.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    # Tiered: $0.50 / $2.50 beyond 100K-token prompts; this flat table holds the base tier.
    "claude-haiku-5-5": (0.10, 0.50),
    # Not an override preset: the gate-4 judge (config.judge_gate4_model_b_model)
    # and scripts/llm_provider_parity.py still run gpt-4o.
    "gpt-4o": (2.50, 10.00),  # verified against OpenAI pricing
    # 12-17 (cost ledger, OPENAI_MODELS.md §1a, Standard tier, prompts up to 272K input tokens): the owner's three text
    # models. Cached input and the long-context tier are in the two tables below; reasoning tokens are part of output.
    "gpt-6.2-sol": (2.00, 10.00),
    "gpt-6.3-astra": (8.00, 40.00),
    "gpt-6.1-terra": (1.00, 5.00),
}

# 12-17: the price of an input token read from the provider's prompt cache, $/1M (OPENAI_MODELS.md §1a). A model not
# listed here has no cached rate: its cached tokens are priced as ordinary input (never below the real bill).
CACHED_INPUT_PRICING: dict[str, float] = {
    "gpt-6.2-sol": 0.10,
    "gpt-6.3-astra": 0.40,
    "gpt-6.1-terra": 0.05,
    "claude-opus-5-5": 0.20,
}

# 12-17: the long-context tier, applied to the whole request when its input passes the threshold:
# model -> (input-token threshold, input $/1M, cached input $/1M, output $/1M).
# - gpt-6.3-astra: the model page lists $16 / $0.80 / $60 over 272K input.
# - gpt-6.2-sol: "input and cache rates x2, output x1.5" over 272K.
# - gpt-6.1-terra: no long-context rate is documented, so it has no row (the standard rate applies, noted per record).
LONG_CONTEXT_PRICING: dict[str, tuple[int, float, float, float]] = {
    "gpt-6.3-astra": (272_000, 16.00, 0.80, 60.00),
    "gpt-6.2-sol": (272_000, 4.00, 0.20, 15.00),
}

# 12-17: OpenAI image models bill text and picture input apart (OPENAI_MODELS.md §1a), $/1M tokens.
OPENAI_IMAGE_TOKEN_PRICING: dict[str, dict[str, float]] = {
    "gpt-image-2.6-sunburst": {
        "text_input": 5.00, "cached_text_input": 1.25,
        "image_input": 8.00, "cached_image_input": 2.00,
        "output": 30.00,
    },
}

# 12-17: the version of each provider's price table, written on every cost-ledger record so a past record can be
# re-priced or explained after a price change. Bump the provider's entry whenever one of its prices changes.
PRICING_VERSIONS: dict[str, str] = {
    "openai": "openai-2026-12-17",
    "gemini": "gemini-2026-11-18",  # text rates read 2026-11-17, image rates 2026-11-18
    "anthropic": "anthropic-2026-11-17",
    "seedream": "seedream-2026-12-29",
    "seedance": "seedance-2026-12-17",  # $5.6/1M tokens; per-second fallback measured in production
    "happywan": "happywan-2026-12-30",  # $0.10 per second of 720P output
    "elevenlabs": "elevenlabs-2026-12-17",  # settings: elevenlabs_cost_per_char, STT/music/SFX/voice-design rates
    "video_flat": "video-flat-2026-12-17",  # VIDEO_COST_PER_SECOND
    "image_flat": "image-flat-2026-12-17",  # IMAGE_COST_TABLE and OPENAI_IMAGE_FLAT_USD
}

# Seedance token-based pricing: USD per 1M tokens
SEEDANCE_PRICE_PER_MILLION_TOKENS = 5.6

# Fallback for a Seedance render whose API response carries no token count
# (RC3 books these flagged ``estimated``). $0.60984 per 5s clip, measured
# in production (see the video cost formula), divided by 5.
SEEDANCE_ESTIMATE_PER_SECOND = 0.121968

# #1216: HappyWan at 720P is billed by the second, so this is the price, not an estimate.
HAPPYWAN_PRICE_PER_SECOND = 0.10


def video_provider_id(settings: Any) -> str:
    """The model RC3 makes clips with: ``RC3_VIDEO_PROVIDER``, else Seedance."""
    chosen = str(getattr(settings, "rc3_video_provider", "") or "").strip().lower()
    return "happywan" if chosen == "happywan" else "seedance"


def clip_reserve_usd_per_sec(settings: Any, provider_id: str) -> float:
    """The per-second rate the plan's budget holds for one render."""
    return HAPPYWAN_PRICE_PER_SECOND if provider_id == "happywan" else settings.rc3_clip_reserve_usd_per_sec

# Video pricing: provider_id -> USD per second of generated video
VIDEO_COST_PER_SECOND: dict[str, float] = {
    "sora": 0.10,
    "happywan": HAPPYWAN_PRICE_PER_SECOND,
    "veo3": 0.4,
    "grok_i2v": 0.05,
    "grok_imagine_i2v": 0.05,
    "wan_i2v": 0.03,
    "wan22_i2v": 0.03,
}

DEFAULT_COST_USD = 0.01
# Intent rc3-qa-evidence-can-mislead: the $0.01 fallback for an unpriced model is booked silently,
# which can hide a real price from the QA budget. Each unpriced name is logged once per process.
_UNPRICED: set[str] = set()


def _fallback(kind: str, name: str) -> float:
    if name not in _UNPRICED:
        _UNPRICED.add(name)
        logger.warning(f"[CREDITS] no {kind} price for {name!r}; booked at the ${DEFAULT_COST_USD} fallback")
    return DEFAULT_COST_USD


# Audit P2.2 (VIS-24): image models by price. (input $/1M tokens, output $/1M tokens, list $ per image)
# The RC3 keyframe model was gemini-3-pro-image-preview, but RC3 calls were booked at the flat
# ("image", "gemini") 0.039, the 2.5 Flash Image price: about 3.4 times too low. Image-model audit IM-1/IM-2
# moved the drawing to gemini-3-pro-image and gemini-3.1-flash-image; the preview and Imagen rows stay so
# past records stay priceable (IM-5).
IMAGE_MODEL_PRICING: dict[str, tuple[float, float, float]] = {
    "gemini-3-pro-image-preview": (2.00, 120.00, 0.134),
    # RC4 E2-6 V-9: the stable model the Bible draws views with (aistudio.google.com/docs/pricing, read 2026-11-18:
    # input $2.00, image output $120.00 per 1M tokens, $0.134 per 1K/2K image; text and thinking $12.00 per 1M).
    "gemini-3-pro-image": (2.00, 120.00, 0.134),
    # Image-model audit IM-2/IM-5: the Flash image model (aistudio.google.com/docs/pricing, read 2026-11-18: input
    # $0.50, image output $60.00 per 1M tokens, $0.067 per 1K image; text and thinking $3.00 per 1M).
    "gemini-3.1-flash-image": (0.50, 60.00, 0.067),
    "gemini-2.5-flash-image": (0.30, 30.00, 0.039),
    "imagen-3.0-generate-001": (0.0, 0.0, 0.03),
    SEEDREAM_IMAGE_MODEL: (0.0, 0.0, 0.04),  # #1200: per output picture; input pictures are free
    # 12-17: OpenAI's image model (image_draw_provider "openai"). Input is billed $8/1M for picture tokens and $5/1M
    # for text, output $30/1M; the provider books the exact split (``costUsd`` in its usage), and this row prices a call
    # whose split is unknown at the picture rate. About $0.07 per 1376x768 high picture with 7 inputs (benchmark X-2).
    "gpt-image-2.6-sunburst": (8.00, 30.00, 0.08),
}

# 12-17: the flat price of one OpenAI picture where a job is booked by type, not by tokens.
OPENAI_IMAGE_FLAT_USD = 0.08
# providers whose flat price does not depend on the job type
IMAGE_PROVIDER_FLAT_USD = {"openai": OPENAI_IMAGE_FLAT_USD, "seedream": IMAGE_MODEL_PRICING[SEEDREAM_IMAGE_MODEL][2]}


# Thinking tokens of an image model are billed at its text output rate (gemini-3-pro-image: $12/1M,
# gemini-3.1-flash-image: $3/1M).
IMAGE_MODEL_THINKING_PRICE: dict[str, float] = {
    "gemini-3-pro-image-preview": 12.00, "gemini-3-pro-image": 12.00, "gemini-3.1-flash-image": 3.00,
}


def image_call_cost(
    model: str | None, input_tokens: int | None = None, output_tokens: int | None = None,
    thought_tokens: int | None = None,
) -> float:
    """What one image call cost: from its token usage when known, else the model's list price per image."""
    pricing = IMAGE_MODEL_PRICING.get(model or "")
    if pricing is None:
        return _fallback("image", str(model))
    input_price, output_price, per_image = pricing
    if output_tokens and (input_price or output_price):
        thinking = (thought_tokens or 0) * IMAGE_MODEL_THINKING_PRICE.get(model or "", 0.0)
        return round(((input_tokens or 0) * input_price + output_tokens * output_price + thinking) / 1_000_000, 6)
    return per_image


def get_credit_cost(job_type: str, provider_id: str) -> float:
    """Look up flat per-image cost for a given job type and provider."""
    if provider_id in IMAGE_PROVIDER_FLAT_USD:
        return IMAGE_PROVIDER_FLAT_USD[provider_id]
    cost = IMAGE_COST_TABLE.get((job_type, provider_id))
    return cost if cost is not None else _fallback("image", f"{job_type}/{provider_id}")


def get_text_cost(
    model: str, input_tokens: int, output_tokens: int, thinking_tokens: int = 0
) -> float:
    """Calculate cost for a text generate_content call based on token usage.

    ``thinking_tokens`` are Gemini thoughts: billed at the output rate, not in ``output_tokens``.
    """
    pricing = TOKEN_PRICING.get(model)
    if not pricing:
        return _fallback("text", model)
    input_price, output_price = pricing
    return (input_tokens * input_price + (output_tokens + thinking_tokens) * output_price) / 1_000_000


def get_text_cost_from_usage(model: str, usage: "Usage") -> float:
    """Provider-agnostic text cost from a ``Usage`` object, thinking tokens included."""
    return get_text_cost(
        model, usage.input_tokens, usage.output_tokens, getattr(usage, "thinking_tokens", 0)
    )


def get_video_cost(provider_id: str, duration_seconds: int) -> float:
    """Calculate cost for a video generation job based on duration."""
    rate = VIDEO_COST_PER_SECOND.get(provider_id)
    if rate is None:
        rate = _fallback("video", provider_id)
    return rate * duration_seconds


def get_tts_cost(character_count: int) -> float:
    """Calculate ElevenLabs TTS cost from the synthesized character count.

    Rate is the blended in-plan price of our Creator tier ($22/mo for 121k
    credits, 1 credit per character on eleven_multilingual_v2). Overage past the
    monthly credit allotment bills higher than this, so treat the result as the
    in-plan floor. ELEVENLABS_COST_PER_CHAR overrides it on a tier change.
    """
    from app.config import get_settings

    return character_count * get_settings().elevenlabs_cost_per_char


def get_seedance_token_cost(total_tokens: int) -> float:
    """Calculate Seedance cost from actual token usage returned by the API."""
    return total_tokens * SEEDANCE_PRICE_PER_MILLION_TOKENS / 1_000_000


def bookable_usd(value: object) -> bool:
    """Phase 0 P0-4k (SR-34): whether ``value`` may be booked as a cost: a finite, non-negative number (a ``bool`` is
    not one). A negative cost would raise the account's balance (``granted - (total_used - baseline_used)``), and a
    non-finite one would leave the balance not a number, which no comparison refuses."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0


def grantable_usd(value: object) -> bool:
    """Phase 0 P0-4k (SR-34): whether ``value`` may be granted: a finite, non-zero number (a grant may be negative, a
    correction; a ``bool`` is not a number here)."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value != 0


class CreditsService:
    """Service for recording and querying AI API credit usage in Firestore."""

    TRANSACTIONS_COLLECTION = "credit_transactions"
    USER_CREDITS_COLLECTION = "user_credits"
    CREDIT_STATS_COLLECTION = "credit_stats"
    GLOBAL_STATS_DOC = "global_stats"
    MITHRIL_USERS_COLLECTION = "mithrilUsers"
    GRANTS_COLLECTION = "credit_grants"

    def __init__(self) -> None:
        self.db = get_db()

    async def record_credit(
        self,
        user_id: str,
        project_id: str,
        job_id: str,
        job_type: str,
        provider_id: str,
        cost_usd: float,
        update_job_doc: bool = True,
        estimated: bool = False,
        ledger: Any = None,
    ) -> bool:
        """
        Record a credit transaction for a successful provider API call. True when it was charged; False when the
        same operation's earlier booking stands (nothing charged again).

        Writes a transaction document, atomically increments user total, and
        updates the job document with the incurred cost. ``estimated`` marks a
        cost that was not read from the provider's own usage; the field is
        written only when True so existing rows keep their shape.

        Phase 0 P0-4k (SR-34): every booking goes through here, so a cost that is negative or not a finite number is
        refused here, before any write, whoever the caller is (``bookable_usd``).

        12-17 (cost ledger): every booking also writes one ``cost_ledger`` record, first. ``ledger`` is the caller's
        detailed record (``cost_ledger.CostRecord``: model, usage, task, shot, attempt, request id), or the one of an
        enclosing ``cost_ledger.ledger_scope``; a caller with neither gets a plain record built from these arguments,
        so no booking path is left out of the ledger. The
        record's id is its operation id, written create-if-absent. When it already exists, the earlier booking is read
        (``cost_ledger.earlier_charge``): its credit row exists, or it is still being written, and nothing is charged
        again (a warning says so); or it was cut off between its ledger record and its credit row (a crash), and the
        charge is finished here under the credit row id the record names. A ledger write that fails for any other
        reason is logged and the booking goes on (the ledger never breaks a job).
        """
        if not bookable_usd(cost_usd):
            raise ValueError("a booked cost must be a finite, non-negative number")
        now = datetime.now(timezone.utc).isoformat()
        transaction_id = str(uuid.uuid4())

        from app.services import cost_ledger

        detail = ledger if ledger is not None else cost_ledger.take_pending()
        record = cost_ledger.bind_credit(
            detail if detail is not None else cost_ledger.record_for_credit(
                provider_id=provider_id, job_type=job_type, cost_usd=cost_usd, estimated=estimated
            ),
            user_id=user_id, project_id=project_id, job_id=job_id, job_type=job_type,
            booked_usd=cost_usd, credit_transaction_id=transaction_id,
        )
        if await cost_ledger.record_operation(record, db=self.db) == cost_ledger.DUPLICATE:
            state, earlier_tx = await cost_ledger.earlier_charge(record.operation_id, db=self.db)
            if state != cost_ledger.CHARGE_LOST or not earlier_tx:
                logger.warning(
                    f"[CREDITS] operation {record.operation_id} was already booked ({state}); not charged again "
                    f"(job={job_id}, ${cost_usd:.4f})"
                )
                return False
            # The earlier booking wrote its ledger record and never its credit row: finish it, under its row id.
            logger.warning(f"[CREDITS] operation {record.operation_id}: its earlier booking never wrote credit row "
                           f"{earlier_tx}; charging it now (job={job_id})")
            transaction_id = earlier_tx

        transaction_data = {
            "id": transaction_id,
            "user_id": user_id,
            "project_id": project_id,
            "job_id": job_id,
            "job_type": job_type,
            "provider_id": provider_id,
            "cost_usd": cost_usd,
            "created_at": now,
            # 12-17: the cost-ledger record of this charge (model, usage, task, attempt, request id)
            "operation_id": record.operation_id,
        }
        if estimated:
            transaction_data["estimated"] = True

        tx_ref = self.db.collection(self.TRANSACTIONS_COLLECTION).document(transaction_id)
        user_ref = self.db.collection(self.USER_CREDITS_COLLECTION).document(user_id)
        project_ref = user_ref.collection("projects").document(project_id)
        user_summary = {
            "user_id": user_id,
            "total_used_usd": firestore.Increment(cost_usd),
            "transaction_count": firestore.Increment(1),
            "last_updated": now,
        }
        project_summary = {
            "project_id": project_id,
            "used_usd": firestore.Increment(cost_usd),
            "transaction_count": firestore.Increment(1),
            "last_updated": now,
        }

        # The ledger row, the user total and the project counter commit together so the
        # balance stored on the row matches the total it was computed from (#1053 S4, S5).
        # Any failure (contention retries exhausted, a transport error) falls back to the
        # plain batch below: the row is always written, only the balance fields are lost.
        booked_in_transaction = False
        try:
            transaction = self.db.transaction()

            @firestore.async_transactional
            async def _book(txn: Any) -> None:
                user_snap = await user_ref.get(transaction=txn)
                user_doc = (user_snap.to_dict() or {}) if user_snap.exists else {}
                used_after = float(user_doc.get("total_used_usd") or 0.0) + cost_usd
                row = {**transaction_data, "used_after_usd": used_after, "balance_after_usd": None}
                granted = user_doc.get("granted_usd")
                if isinstance(granted, (int, float)):
                    baseline = float(user_doc.get("baseline_used_usd") or 0.0)
                    row["balance_after_usd"] = float(granted) - (used_after - baseline)
                txn.set(tx_ref, row)
                txn.set(user_ref, user_summary, merge=True)
                txn.set(project_ref, project_summary, merge=True)

            await _book(transaction)
            booked_in_transaction = True
        except Exception as exc:
            logger.warning(
                f"[CREDITS] balance transaction failed, falling back to batch "
                f"(user={user_id} job={job_id}): {exc}"
            )

        global_ref = self.db.collection(self.CREDIT_STATS_COLLECTION).document(self.GLOBAL_STATS_DOC)
        global_stats = {
            "total_used_usd": firestore.Increment(cost_usd),
            "transaction_count": firestore.Increment(1),
            f"providers.{provider_id}.total_usd": firestore.Increment(cost_usd),
            f"providers.{provider_id}.call_count": firestore.Increment(1),
            f"stages.{job_type}.total_usd": firestore.Increment(cost_usd),
            f"stages.{job_type}.call_count": firestore.Increment(1),
            "last_updated": now,
        }

        # Global stats stay outside the transaction: every pipeline writes them, so
        # including them would make all bookings contend on one doc.
        batch = self.db.batch()
        if not booked_in_transaction:
            batch.set(tx_ref, transaction_data)
            batch.set(user_ref, user_summary, merge=True)
            batch.set(project_ref, project_summary, merge=True)
        batch.set(global_ref, global_stats, merge=True)
        await batch.commit()

        # Update job document with cost (outside batch — job_queue is separate)
        if update_job_doc:
            job_ref = self.db.collection("job_queue").document(job_id)
            await job_ref.update({"cost_usd": firestore.Increment(cost_usd)})

        logger.debug(
            f"Recorded credit: user={user_id} job={job_id} "
            f"type={job_type} provider={provider_id} cost=${cost_usd:.4f}"
        )
        return True

    async def is_admin(self, user_id: str) -> bool:
        """True when ``mithrilUsers/{uid}.role == "admin"``; a missing doc is a non-admin (S10a)."""
        doc = await self.db.collection(self.MITHRIL_USERS_COLLECTION).document(user_id).get()
        if not doc.exists:
            return False
        return (doc.to_dict() or {}).get("role") == "admin"

    async def grant(self, user_id: str, amount_usd: float, note: str, granted_by: str) -> dict:
        """Add ``amount_usd`` (may be negative) to an account's granted total (#1053 S1, S2).

        The grant row and the ``user_credits`` update commit together. The first grant also
        stamps ``baseline_used_usd = total_used_usd`` (fresh start); later grants leave it.
        Raises on failure: an admin action must not half-apply.

        Phase 0 P0-4k (SR-34): an amount that is zero or not a finite number is refused before any write
        (``grantable_usd``); a not-a-number grant would leave the balance not a number, which no comparison refuses.
        """
        if not grantable_usd(amount_usd):
            raise ValueError("a grant must be a finite, non-zero number")
        now = datetime.now(timezone.utc).isoformat()
        grant_id = str(uuid.uuid4())
        user_ref = self.db.collection(self.USER_CREDITS_COLLECTION).document(user_id)
        grant_ref = self.db.collection(self.GRANTS_COLLECTION).document(grant_id)
        grant_row = {
            "id": grant_id,
            "user_id": user_id,
            "amount_usd": amount_usd,
            "note": note,
            "granted_by": granted_by,
            "created_at": now,
        }
        transaction = self.db.transaction()

        @firestore.async_transactional
        async def _apply(txn: Any) -> dict:
            snap = await user_ref.get(transaction=txn)
            doc = (snap.to_dict() or {}) if snap.exists else {}
            update: dict[str, Any] = {
                "user_id": user_id,
                "granted_usd": firestore.Increment(amount_usd),
                "last_updated": now,
            }
            if not doc.get("first_grant_at"):
                update["baseline_used_usd"] = float(doc.get("total_used_usd") or 0.0)
                update["first_grant_at"] = now
            txn.set(grant_ref, grant_row)
            txn.set(user_ref, update, merge=True)
            return grant_row

        return await _apply(transaction)

    async def list_grants(self, user_id: str, limit: int = 100) -> list[dict]:
        """Grant rows for one account, newest first. Sorted here to avoid a composite index."""
        docs = await (
            self.db.collection(self.GRANTS_COLLECTION).where("user_id", "==", user_id).get()
        )
        rows = [d.to_dict() or {} for d in docs]
        rows.sort(key=lambda r: r.get("created_at") or "", reverse=True)
        return rows[:limit]

    async def list_balances(self) -> list[dict]:
        """Every account's granted / spent-since-grant / remaining, for the admin Users tab."""
        from app.core.credit_limit import remaining_usd

        out = []
        async for snap in self.db.collection(self.USER_CREDITS_COLLECTION).stream():
            doc = snap.to_dict() or {}
            out.append(
                {
                    "user_id": doc.get("user_id") or snap.id,
                    "granted_usd": doc.get("granted_usd"),
                    "total_used_usd": doc.get("total_used_usd", 0.0),
                    "baseline_used_usd": doc.get("baseline_used_usd"),
                    "balance_usd": remaining_usd(doc),
                }
            )
        return out

    async def get_user_summary(
        self,
        user_id: str,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> dict:
        """Return total usage summary for a user.

        When date filters are provided, aggregates from transactions instead of
        the pre-computed summary document.
        """
        if start_date or end_date:
            cache_key = f"user_summary:{user_id}:{start_date}:{end_date}"
            if cached := _cache_get(cache_key):
                return cached
            query = self.db.collection(self.TRANSACTIONS_COLLECTION).where("user_id", "==", user_id)
            if start_date:
                query = query.where("created_at", ">=", start_date)
            if end_date:
                query = query.where("created_at", "<=", end_date)
            docs = await query.get()
            total_usd = sum((d.to_dict() or {}).get("cost_usd", 0.0) for d in docs)
            result = {
                "user_id": user_id,
                "total_used_usd": round(total_usd, 6),
                "transaction_count": len(docs),
            }
            _cache_set(cache_key, result)
            return result

        doc = await self.db.collection(self.USER_CREDITS_COLLECTION).document(user_id).get()
        if not doc.exists:
            return {"user_id": user_id, "total_used_usd": 0.0, "transaction_count": 0}
        return doc.to_dict() or {}

    async def get_project_usage(
        self,
        user_id: str,
        project_id: str,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> list[dict]:
        """Return all credit transactions for a specific project."""
        query = (
            self.db.collection(self.TRANSACTIONS_COLLECTION)
            .where("user_id", "==", user_id)
            .where("project_id", "==", project_id)
        )
        if start_date:
            query = query.where("created_at", ">=", start_date)
        if end_date:
            query = query.where("created_at", "<=", end_date)
        query = query.order_by("created_at", direction=firestore.Query.DESCENDING).limit(500)
        docs = await query.get()
        return [doc.to_dict() for doc in docs]

    async def get_stage_breakdown(
        self,
        user_id: str | None = None,
        project_id: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> list[dict]:
        """Aggregate credit transactions grouped by job_type (stage), sorted by cost desc."""
        # Fast path: use pre-aggregated global doc for unfiltered all-time admin queries
        if not user_id and not project_id and not start_date and not end_date:
            doc = await self.db.collection(self.CREDIT_STATS_COLLECTION).document(self.GLOBAL_STATS_DOC).get()
            if doc.exists:
                stages_map = (doc.to_dict() or {}).get("stages", {})
                return sorted(
                    [
                        {"job_type": k, "total_usd": round(v.get("total_usd", 0.0), 6), "call_count": v.get("call_count", 0)}
                        for k, v in stages_map.items()
                    ],
                    key=lambda x: x["total_usd"],
                    reverse=True,
                )
            return []

        cache_key = f"stages:{user_id}:{project_id}:{start_date}:{end_date}"
        if cached := _cache_get(cache_key):
            return cached

        query = self.db.collection(self.TRANSACTIONS_COLLECTION)
        if user_id:
            query = query.where("user_id", "==", user_id)
        if project_id:
            query = query.where("project_id", "==", project_id)
        if start_date:
            query = query.where("created_at", ">=", start_date)
        if end_date:
            query = query.where("created_at", "<=", end_date)

        docs = await query.get()
        aggregated: dict[str, dict] = {}
        for doc in docs:
            data = doc.to_dict() or {}
            stage = data.get("job_type", "unknown")
            if stage not in aggregated:
                aggregated[stage] = {"job_type": stage, "total_usd": 0.0, "call_count": 0}
            aggregated[stage]["total_usd"] += data.get("cost_usd", 0.0)
            aggregated[stage]["call_count"] += 1

        result = [
            {**v, "total_usd": round(v["total_usd"], 6)}
            for v in sorted(aggregated.values(), key=lambda x: x["total_usd"], reverse=True)
        ]
        _cache_set(cache_key, result)
        return result

    async def get_provider_breakdown(
        self,
        user_id: str | None = None,
        project_id: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> list[dict]:
        """Aggregate credit transactions grouped by provider_id, sorted by cost desc."""
        # Fast path: use pre-aggregated global doc for unfiltered all-time admin queries
        if not user_id and not project_id and not start_date and not end_date:
            doc = await self.db.collection(self.CREDIT_STATS_COLLECTION).document(self.GLOBAL_STATS_DOC).get()
            if doc.exists:
                providers_map = (doc.to_dict() or {}).get("providers", {})
                return sorted(
                    [
                        {"provider_id": k, "total_usd": round(v.get("total_usd", 0.0), 6), "call_count": v.get("call_count", 0)}
                        for k, v in providers_map.items()
                    ],
                    key=lambda x: x["total_usd"],
                    reverse=True,
                )
            return []

        cache_key = f"providers:{user_id}:{project_id}:{start_date}:{end_date}"
        if cached := _cache_get(cache_key):
            return cached

        query = self.db.collection(self.TRANSACTIONS_COLLECTION)
        if user_id:
            query = query.where("user_id", "==", user_id)
        if project_id:
            query = query.where("project_id", "==", project_id)
        if start_date:
            query = query.where("created_at", ">=", start_date)
        if end_date:
            query = query.where("created_at", "<=", end_date)

        docs = await query.get()
        aggregated: dict[str, dict] = {}
        for doc in docs:
            data = doc.to_dict() or {}
            provider = data.get("provider_id", "unknown")
            if provider not in aggregated:
                aggregated[provider] = {"provider_id": provider, "total_usd": 0.0, "call_count": 0}
            aggregated[provider]["total_usd"] += data.get("cost_usd", 0.0)
            aggregated[provider]["call_count"] += 1

        result = [
            {**v, "total_usd": round(v["total_usd"], 6)}
            for v in sorted(aggregated.values(), key=lambda x: x["total_usd"], reverse=True)
        ]
        _cache_set(cache_key, result)
        return result

    async def get_project_breakdown(
        self,
        user_id: str | None = None,
        project_id: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> list[dict]:
        """Aggregate credit transactions grouped by project_id, sorted by cost desc."""
        cache_key = f"projects:{user_id}:{project_id}:{start_date}:{end_date}"
        if cached := _cache_get(cache_key):
            return cached

        query = self.db.collection(self.TRANSACTIONS_COLLECTION)
        if user_id:
            query = query.where("user_id", "==", user_id)
        if project_id:
            query = query.where("project_id", "==", project_id)
        if start_date:
            query = query.where("created_at", ">=", start_date)
        if end_date:
            query = query.where("created_at", "<=", end_date)

        docs = await query.get()
        aggregated: dict[str, dict] = {}
        for doc in docs:
            data = doc.to_dict() or {}
            pid = data.get("project_id", "unknown")
            if pid not in aggregated:
                aggregated[pid] = {"project_id": pid, "total_usd": 0.0, "call_count": 0}
            aggregated[pid]["total_usd"] += data.get("cost_usd", 0.0)
            aggregated[pid]["call_count"] += 1

        result = [
            {**v, "total_usd": round(v["total_usd"], 6)}
            for v in sorted(aggregated.values(), key=lambda x: x["total_usd"], reverse=True)
        ]
        _cache_set(cache_key, result)
        return result

    async def get_dashboard(
        self,
        user_id: str | None = None,
        project_id: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> dict:
        """Return combined summary + stage/provider/project breakdown in one query pass."""
        cache_key = f"dashboard:{user_id}:{project_id}:{start_date}:{end_date}"
        if cached := _cache_get(cache_key):
            return cached

        query = self.db.collection(self.TRANSACTIONS_COLLECTION)
        if user_id:
            query = query.where("user_id", "==", user_id)
        if project_id:
            query = query.where("project_id", "==", project_id)
        if start_date:
            query = query.where("created_at", ">=", start_date)
        if end_date:
            query = query.where("created_at", "<=", end_date)

        docs = await query.get()

        total_usd = 0.0
        transaction_count = 0
        stage_agg: dict[str, dict] = {}
        provider_agg: dict[str, dict] = {}
        project_agg: dict[str, dict] = {}
        stage_provider_agg: dict[str, dict[str, dict]] = {}

        for doc in docs:
            data = doc.to_dict() or {}
            cost = data.get("cost_usd", 0.0) or 0.0
            transaction_count += 1
            total_usd += cost

            stage = data.get("job_type", "unknown")
            if stage not in stage_agg:
                stage_agg[stage] = {"job_type": stage, "total_usd": 0.0, "call_count": 0}
            stage_agg[stage]["total_usd"] += cost
            stage_agg[stage]["call_count"] += 1

            provider = data.get("provider_id", "unknown")
            if provider not in provider_agg:
                provider_agg[provider] = {"provider_id": provider, "total_usd": 0.0, "call_count": 0}
            provider_agg[provider]["total_usd"] += cost
            provider_agg[provider]["call_count"] += 1

            pid = data.get("project_id", "unknown")
            if pid not in project_agg:
                project_agg[pid] = {"project_id": pid, "total_usd": 0.0, "call_count": 0}
            project_agg[pid]["total_usd"] += cost
            project_agg[pid]["call_count"] += 1

            sp = stage_provider_agg.setdefault(stage, {})
            if provider not in sp:
                sp[provider] = {"provider_id": provider, "total_usd": 0.0, "call_count": 0}
            sp[provider]["total_usd"] += cost
            sp[provider]["call_count"] += 1

        result = {
            "total_used_usd": round(total_usd, 6),
            "transaction_count": transaction_count,
            "stages": [
                {
                    **v,
                    "total_usd": round(v["total_usd"], 6),
                    "providers": sorted(
                        [
                            {**pv, "total_usd": round(pv["total_usd"], 6)}
                            for pv in stage_provider_agg.get(v["job_type"], {}).values()
                        ],
                        key=lambda x: x["total_usd"],
                        reverse=True,
                    ),
                }
                for v in sorted(stage_agg.values(), key=lambda x: x["total_usd"], reverse=True)
            ],
            "providers": [
                {**v, "total_usd": round(v["total_usd"], 6)}
                for v in sorted(provider_agg.values(), key=lambda x: x["total_usd"], reverse=True)
            ],
            "projects": [
                {**v, "total_usd": round(v["total_usd"], 6)}
                for v in sorted(project_agg.values(), key=lambda x: x["total_usd"], reverse=True)
            ],
        }
        _cache_set(cache_key, result)
        return result

    async def get_all_summary(
        self,
        user_id: str | None = None,
        project_id: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> dict:
        """Return aggregate usage summary across all users, or a specific user when user_id given."""
        # Fast path: use pre-aggregated global doc for unfiltered all-time admin queries
        if not user_id and not project_id and not start_date and not end_date:
            doc = await self.db.collection(self.CREDIT_STATS_COLLECTION).document(self.GLOBAL_STATS_DOC).get()
            if doc.exists:
                data = doc.to_dict() or {}
                return {
                    "total_used_usd": round(data.get("total_used_usd", 0.0), 6),
                    "transaction_count": data.get("transaction_count", 0),
                }
            return {"total_used_usd": 0.0, "transaction_count": 0}

        cache_key = f"summary:{user_id}:{project_id}:{start_date}:{end_date}"
        if cached := _cache_get(cache_key):
            return cached

        query = self.db.collection(self.TRANSACTIONS_COLLECTION)
        if user_id:
            query = query.where("user_id", "==", user_id)
        if project_id:
            query = query.where("project_id", "==", project_id)
        if start_date:
            query = query.where("created_at", ">=", start_date)
        if end_date:
            query = query.where("created_at", "<=", end_date)

        docs = await query.get()
        total_usd = sum((d.to_dict() or {}).get("cost_usd", 0.0) for d in docs)
        result = {"total_used_usd": round(total_usd, 6), "transaction_count": len(docs)}
        _cache_set(cache_key, result)
        return result

    async def get_usage_breakdown(
        self,
        user_id: str | None = None,
        provider_id: str | None = None,
        job_type: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        limit: int = 100,
    ) -> list[dict]:
        """Admin query: filterable usage breakdown."""
        query = self.db.collection(self.TRANSACTIONS_COLLECTION)

        if user_id:
            query = query.where("user_id", "==", user_id)
        if provider_id:
            query = query.where("provider_id", "==", provider_id)
        if job_type:
            query = query.where("job_type", "==", job_type)
        if start_date:
            query = query.where("created_at", ">=", start_date)
        if end_date:
            query = query.where("created_at", "<=", end_date)

        query = query.order_by("created_at", direction=firestore.Query.DESCENDING).limit(limit)
        docs = await query.get()
        return [doc.to_dict() for doc in docs]


_credits_service: CreditsService | None = None


def get_credits_service() -> CreditsService:
    """Get or create CreditsService singleton."""
    global _credits_service
    if _credits_service is None:
        _credits_service = CreditsService()
    return _credits_service

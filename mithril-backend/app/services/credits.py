"""Credits tracking service for recording AI provider API usage costs."""

import logging
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from google.cloud import firestore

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
    # Per-job llm_provider override presets (app/core/llm_stage_selection.py, #859)
    "gpt-4.1": (2.00, 8.00),  # verified against OpenAI pricing
    "gpt-4.1-mini": (0.40, 1.60),  # verified against OpenAI pricing
    "gpt-5.6-terra": (2.00, 12.00),  # verified against OpenAI pricing
    "gpt-5.6-luna": (0.20, 1.20),  # verified against OpenAI pricing
    "claude-sonnet-5-5": (2.00, 10.00),
    # Tiered: $0.50 / $2.50 beyond 100K-token prompts; this flat table holds the base tier.
    "claude-haiku-5-5": (0.10, 0.50),
    # Not an override preset: the gate-4 judge (config.judge_gate4_model_b_model)
    # and scripts/llm_provider_parity.py still run gpt-4o.
    "gpt-4o": (2.50, 10.00),  # verified against OpenAI pricing
}

# Seedance token-based pricing: USD per 1M tokens
SEEDANCE_PRICE_PER_MILLION_TOKENS = 5.6

# Fallback for a Seedance render whose API response carries no token count
# (RC3 books these flagged ``estimated``). $0.60984 per 5s clip, measured
# in production (see the video cost formula), divided by 5.
SEEDANCE_ESTIMATE_PER_SECOND = 0.121968

# Video pricing: provider_id -> USD per second of generated video
VIDEO_COST_PER_SECOND: dict[str, float] = {
    "sora": 0.10,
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
}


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


class CreditsService:
    """Service for recording and querying AI API credit usage in Firestore."""

    TRANSACTIONS_COLLECTION = "credit_transactions"
    USER_CREDITS_COLLECTION = "user_credits"
    CREDIT_STATS_COLLECTION = "credit_stats"
    GLOBAL_STATS_DOC = "global_stats"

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
    ) -> None:
        """
        Record a credit transaction for a successful provider API call.

        Writes a transaction document, atomically increments user total, and
        updates the job document with the incurred cost. ``estimated`` marks a
        cost that was not read from the provider's own usage; the field is
        written only when True so existing rows keep their shape.
        """
        now = datetime.now(timezone.utc).isoformat()
        transaction_id = str(uuid.uuid4())

        transaction_data = {
            "id": transaction_id,
            "user_id": user_id,
            "project_id": project_id,
            "job_id": job_id,
            "job_type": job_type,
            "provider_id": provider_id,
            "cost_usd": cost_usd,
            "created_at": now,
        }
        if estimated:
            transaction_data["estimated"] = True

        # Use a Firestore batch for the transaction + user summary writes
        batch = self.db.batch()

        # 1. Write the transaction document
        tx_ref = self.db.collection(self.TRANSACTIONS_COLLECTION).document(transaction_id)
        batch.set(tx_ref, transaction_data)

        # 2. Upsert user summary with atomic increment
        user_ref = self.db.collection(self.USER_CREDITS_COLLECTION).document(user_id)
        batch.set(
            user_ref,
            {
                "user_id": user_id,
                "total_used_usd": firestore.Increment(cost_usd),
                "transaction_count": firestore.Increment(1),
                "last_updated": now,
            },
            merge=True,
        )

        # 3. Upsert global aggregate stats (avoids full collection scans on admin dashboard)
        global_ref = self.db.collection(self.CREDIT_STATS_COLLECTION).document(self.GLOBAL_STATS_DOC)
        batch.set(
            global_ref,
            {
                "total_used_usd": firestore.Increment(cost_usd),
                "transaction_count": firestore.Increment(1),
                f"providers.{provider_id}.total_usd": firestore.Increment(cost_usd),
                f"providers.{provider_id}.call_count": firestore.Increment(1),
                f"stages.{job_type}.total_usd": firestore.Increment(cost_usd),
                f"stages.{job_type}.call_count": firestore.Increment(1),
                "last_updated": now,
            },
            merge=True,
        )

        await batch.commit()

        # 3. Update job document with cost (outside batch — job_queue is separate)
        if update_job_doc:
            job_ref = self.db.collection("job_queue").document(job_id)
            await job_ref.update({"cost_usd": firestore.Increment(cost_usd)})

        logger.debug(
            f"Recorded credit: user={user_id} job={job_id} "
            f"type={job_type} provider={provider_id} cost=${cost_usd:.4f}"
        )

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

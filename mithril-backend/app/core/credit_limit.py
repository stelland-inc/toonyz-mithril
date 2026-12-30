"""Account balance and pre-flight spend check (#1053 S2, S3, S8, S10, S10a).

Pure: no Firestore, no settings, no provider calls. Callers load ``user_credits/{uid}`` and the
admin flag, then ask ``check``. The backend works in USD; credits are a frontend display rate.
"""

import math
from dataclasses import dataclass
from typing import Any, Literal

from app.config import get_settings
from app.core.image_models import GEMINI_IMAGE_PRO_MODEL
from app.services.credits import (
    HAPPYWAN_PRICE_PER_SECOND,
    IMAGE_MODEL_PRICING,
    SEEDANCE_ESTIMATE_PER_SECOND,
    get_tts_cost,
    video_provider_id,
)

# Model that draws RC3 frames (its price is booked per call since c7440033d). #1057: rc4 draws with the
# stable Pro model (image-model audit IM-1); same list price as the preview it replaced.
FRAME_MODEL = GEMINI_IMAGE_PRO_MODEL
# One frame draw: the model's list price per image plus thinking tokens. The p90 of frames booked at
# the real price on sandbox was 0.1687 (2026-11-23, #1053); the old flat 0.039 was the 2.5 Flash
# Image price, about 4x too low.
FRAME_USD = max(0.17, IMAGE_MODEL_PRICING[FRAME_MODEL][2])
# One picture OpenAI draws (``image_draw_provider``), its check included. Measured 2026-12-19 on the first two keyframes
# of gpt-image-2.6-sunburst at 1376x768, high: $0.060 a drawing, $0.064 and $0.089 with the check. Rounded up, so a
# refusal is never wrong on the low side; re-tune from the ledger's ``keyframe_image`` rows.
OPENAI_FRAME_USD = 0.10


# #1200: $0.04 a drawing, its check included on the high side.
SEEDREAM_FRAME_USD = 0.07


def picture_usd(provider: str = "gemini") -> float:
    """The estimate of one picture, by who draws it (the caller reads the route: ``picture_price``)."""
    return {"openai": OPENAI_FRAME_USD, "seedream": SEEDREAM_FRAME_USD}.get(provider, FRAME_USD)


# p90 actual USD per job from scripts/audit_rc3_job_cost.py on sandbox, 2026-11-23
# (rows summed by job_id). Re-tune here; nothing else holds these numbers.
# Direction p90 is high next to its median ($0.11); the larger value is kept so a refusal
# is never wrong on the low side.
JOB_ESTIMATE_USD: dict[str, float] = {
    "rc3_script": 0.17,
    "rc3_direction": 0.55,
    # The text alone: a storyboard draws no keyframe. They are started, and estimated, on their own (rc3_frame).
    "rc3_storyboard": 0.09,
    "rc3_video_request": 0.13,
    # Single sample on sandbox (0.083): rounded up.
    "rc3_music": 0.10,
    # #1059 D10: provisional (about $0.06 on Flash before thinking tokens); re-tune from the measurement.
    "rc3_semantic_review": 0.10,
    # Spend gate A4 (P4g-O-2): one guide regeneration is one reasoning call over the glossary and an 800-character
    # slice per episode. Provisional, not measured: about $0.03 on the default Flash-Lite for a 60-episode series, about
    # $0.12 on 3.8 Flash; re-tune from the ledger's ``series_video_guide`` rows.
    "series_video_guide": 0.10,
    # Handoff P0: one cut of a pinned picture's crops is one vision read of the picture. Measured 2026-12-18 with
    # scripts/audit_rc3_job_cost.py on sandbox: rc3_identity_crop, 11 cuts, median = p90 = max $0.0007 (Gemini).
    # Since 12-17 the read may route to OpenAI (visual_qa_character), so the estimate keeps a wide margin; a refusal
    # is never wrong on the low side. Re-tune from the same audit once OpenAI cuts are on the ledger.
    "rc4_picture_crops": 0.01,
    # Owner decision 2026-12-19: Step 3's cards filled from the story, one Gemini 4 Neon call ($3 / $15 per 1M tokens) over
    # the story and the people. Provisional, not measured: about $0.10 for a 10,000-word chapter with six people; the top
    # of the range, so a refusal is never wrong on the low side. Re-tune from the ledger's ``rc3_character_cards`` rows.
    "rc3_character_cards": 0.15,
    # Owner decision 2026-12-19: the place plan, one Gemini 4 Neon call over the places, their scenes and the story (and at
    # most one repair). Provisional, not measured: about $0.06-0.12 for a 10,000-word chapter; the top of the range with
    # room for the repair. Re-tune from the ledger's ``rc3_place_plan`` rows.
    "rc3_place_plan": 0.20,
    # Step 6 story audit (2026-12-19): the first viewer, two Gemini 4 Neon calls: the film (about 300 tokens a second) and
    # the comparison, which may be asked twice. Provisional, not measured; ``estimate_usd`` adds
    # ``FIRST_VIEWER_USD_PER_SECOND`` of the film. Re-tune from the ledger's ``rc4_first_viewer`` rows.
    "rc4_first_viewer": 0.20,
}
# 2026-12-20: one look at a drawn picture of a place (``rc3_room_check``), one Gemini 4 Neon call: $0.050-0.079 in the first
# five (demo stack, 16-19 questions each). Re-tune from the ledger's ``rc3_room_check`` rows.
ROOM_CHECK_USD = 0.08
# $3 for a million tokens of input, about 300 tokens a second, rounded up. The page shows the same (paidActions.ts).
FIRST_VIEWER_USD_PER_SECOND = 0.001

# 12-17 (Stream B): with ``rc4_narrative_plan_enabled`` Step 2 makes one more call, the narrative analysis of the
# whole story (and at most one repair): about $0.10-0.25 on gemini-3.8-flash / gpt-6.2-sol for a long chapter. The top
# of that range, so a refusal is never wrong on the low side; re-tune from the ledger's ``narrative_analysis`` records.
NARRATIVE_PLAN_USD = 0.25

# Spend gate A4 (P4h-SW-3): the TTS preview's ledger label (``audio_tts.PREVIEW_JOB_TYPE``), estimated by characters.
TTS_PREVIEW_JOB_TYPE = "audio_tts_preview"

# Job types `check` is never asked about.
UNCHECKED_JOB_TYPES = frozenset({"rc3_cut"})

RefusalCode = Literal["balance_too_low", "no_credits"]


@dataclass(frozen=True)
class SpendDecision:
    allowed: bool
    code: RefusalCode | None = None
    balance_usd: float | None = None
    estimate_usd: float = 0.0
    # Estimates of the account's unfinished jobs, held against the balance (#1053 step 16).
    committed_usd: float = 0.0


def _num(doc: dict[str, Any] | None, key: str) -> float:
    value = (doc or {}).get(key)
    return float(value) if isinstance(value, (int, float)) else 0.0


def has_grant(doc: dict[str, Any] | None) -> bool:
    """S3: an account with no ``granted_usd`` has no balance."""
    return isinstance((doc or {}).get("granted_usd"), (int, float))


def remaining_usd(doc: dict[str, Any] | None) -> float | None:
    """S2: ``granted - (total_used - baseline_used)``; ``None`` with no grant."""
    if not has_grant(doc):
        return None
    used_since = _num(doc, "total_used_usd") - _num(doc, "baseline_used_usd")
    return _num(doc, "granted_usd") - used_since


def clip_estimate_usd(duration_sec: float, dialogue_chars: int = 0, video_provider: str = "seedance") -> float:
    """S10: ``durationSec x`` the model's per-second price, plus a TTS estimate when the clip lip-syncs."""
    rate = HAPPYWAN_PRICE_PER_SECOND if video_provider == "happywan" else SEEDANCE_ESTIMATE_PER_SECOND
    return max(duration_sec, 0.0) * rate + (
        get_tts_cost(dialogue_chars) if dialogue_chars > 0 else 0.0
    )


def estimate_usd(job_type: str, ctx: dict[str, Any] | None = None) -> float:
    """Pre-flight estimate for one submit.

    ``ctx`` carries ``count`` (frames, default 1), or ``duration_sec`` and ``dialogue_chars`` (clip), or
    ``provider`` (who draws a picture), or ``narrative_plan`` (Step 2 with ``rc4_narrative_plan_enabled``: one more call). A storyboard is
    its text alone: it never draws a keyframe; they are started, and estimated, on their own.
    """
    ctx = ctx or {}
    # #1057 stage 7 follow-up: rc4's paid calls made inside a request (no job doc). An image draw
    # (Bible view, state sheet, ability effect, background view) is one Pro image, a frame's price.
    if job_type == "rc3_image_draw":
        each = picture_usd(ctx.get("provider", "gemini")) + (ROOM_CHECK_USD if ctx.get("room_check") else 0.0)
        return each * max(int(ctx.get("count", 1)), 1)
    # Voice Design is booked at a flat per-call setting; the route passes it in. So is a scene staged again (stage 4B): the
    # maximum the person was shown.
    if job_type in ("rc3_voice_design", "rc4_scene_restage"):
        return max(float(ctx.get("usd", 0.0)), 0.0)
    # A reference sample is one short TTS line; a TTS preview (A4) is one clip's line, booked by the same price.
    if job_type in ("rc3_voice_reference", TTS_PREVIEW_JOB_TYPE):
        chars = int(ctx.get("dialogue_chars", 0))
        return get_tts_cost(chars) if chars > 0 else 0.0
    if job_type == "rc3_frame":
        return picture_usd(ctx.get("provider", "gemini")) * max(int(ctx.get("count", 1)), 1)
    # #1165: a direction test is one Seedance clip with sound, priced like a clip without dialogue.
    if job_type == "direction_test":
        return clip_estimate_usd(float(ctx.get("duration_sec", 0.0)))
    if job_type == "rc3_clip":
        return clip_estimate_usd(
            float(ctx.get("duration_sec", 0.0)), int(ctx.get("dialogue_chars", 0)),
            ctx.get("video_provider") or video_provider_id(get_settings()),
        )
    if job_type == "rc4_first_viewer":
        return JOB_ESTIMATE_USD[job_type] + FIRST_VIEWER_USD_PER_SECOND * max(float(ctx.get("duration_sec", 0.0)), 0.0)
    if job_type == "rc3_script" and ctx.get("narrative_plan"):
        # The caller says whether the narrative plan is on (this module reads no settings).
        return JOB_ESTIMATE_USD["rc3_script"] + NARRATIVE_PLAN_USD
    return JOB_ESTIMATE_USD.get(job_type, 0.0)


def check(
    doc: dict[str, Any] | None, is_admin: bool, estimate: float, committed: float = 0.0
) -> SpendDecision:
    """S8: refuse when there is no grant, or the estimate does not fit the balance.

    ``committed`` is what the account's unfinished jobs will still be charged; it is held against
    the balance, so jobs submitted while others run cannot together overspend it.
    Admins always pass (S10a). A balance of exactly the estimate (plus committed) passes.
    """
    committed = max(committed, 0.0)
    if is_admin:
        return SpendDecision(True, None, remaining_usd(doc), estimate, committed)
    balance = remaining_usd(doc)
    if balance is None:
        return SpendDecision(False, "no_credits", None, estimate, committed)
    # Round to the cent-tenth so float noise never refuses an exact fit. Phase 0 P0-4k (SR-34): a margin that is not a
    # finite number (a not-a-number total or grant stored before the booking guard) is refused, never let through by a
    # comparison that is false for it.
    margin = balance - committed - estimate
    if not math.isfinite(margin) or round(margin, 6) < 0:
        return SpendDecision(False, "balance_too_low", balance, estimate, committed)
    return SpendDecision(True, None, balance, estimate, committed)

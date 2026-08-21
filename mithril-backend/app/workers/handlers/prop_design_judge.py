"""Gate 7 — PropDesigner style/identity judge (#674, Path B epic #672).

Warn-only, sampled via the B1 harness (`judge_qa.run_judge_gate`). No new
scorer: reuses two existing components.

- Style: `style_scorer.score_style_consistency` already ran during generation
  (drift-retry loop in `prop_design_sheet_generation.py`) and its verdict is
  persisted on the job (`style_score`/`style_pass`/`style_drift`). This module
  surfaces that verdict as a sampled judge entry rather than re-scoring.
- Identity: for character props, `character_similarity.score`'s face term
  (cosine similarity of Gemini image embeddings) compares the generated prop
  image against its Stage 03 canonical identity anchor. That term is inert
  everywhere else in the codebase (no embedding source wired yet, per CR-2 in
  `character_similarity.py`); this is its first live caller.

Never gates the job — see `judge_qa.run_judge_gate` for the never-raise /
warn-only contract.
"""
from __future__ import annotations

import logging
from typing import Any

from app.config import get_settings
from app.core.character_similarity import score as score_character_similarity
from app.workers.handlers.judge_qa import run_judge_gate
from app.observability import bind_job_context

logger = logging.getLogger(__name__)

GATE = "gate7_prop_style_identity"

# Reuses the "suggestion" match threshold character_labeling.py established for
# the same scorer (MATCH_SUGGESTION_THRESHOLD) — below this, the generated prop
# image is flagged as an identity mismatch against its Stage 03 anchor.
IDENTITY_MATCH_THRESHOLD = 0.68


async def _identity_check(job: Any) -> dict[str, Any] | None:
    """Compare a character prop's generated image against its Stage 03 anchor.

    Returns None when not applicable (object prop, no identity anchor, no
    generated image, or embedding unavailable) rather than a failing verdict —
    absence of signal is not evidence of drift.
    """
    if job.prop_category != "character":
        return None
    if not job.identity_anchors_used or not job.image_url:
        return None

    settings = get_settings()
    api_key = settings.gemini_api_key or ""
    if not api_key:
        return None

    from app.services.character_embeddings import embed_character_image_from_url

    generated_embedding = await embed_character_image_from_url(job.image_url, api_key)
    anchor_embedding = await embed_character_image_from_url(job.identity_anchors_used[0], api_key)
    if generated_embedding is None or anchor_embedding is None:
        return None

    return score_character_similarity(
        {"face_embedding": generated_embedding},
        {"face_embedding": anchor_embedding},
    )


async def _judge_fn(job_id: str) -> dict[str, Any]:
    from app.services.firestore import get_job_queue_service

    job = await get_job_queue_service().get_job(job_id)
    if job is None:
        return {"verdict": "error", "reason": "job not found", "model": None}

    bind_job_context(job)
    identity_result = await _identity_check(job)
    identity_score = identity_result["score"] if identity_result else None

    verdict = "pass"
    reasons: list[str] = []

    if job.style_pass is False:
        verdict = "fail"
        reasons.append(f"style drift: {job.style_drift or job.style_reason or 'unspecified'}")

    if identity_score is not None and identity_score < IDENTITY_MATCH_THRESHOLD:
        verdict = "fail"
        reasons.append(f"identity mismatch vs Stage 03 sheet (score={identity_score:.2f})")

    return {
        "verdict": verdict,
        "reason": "; ".join(reasons) if reasons else "style + identity within tolerance",
        "model": "style_scorer+character_similarity",
        # #674 check 3 — observability that the existing drift-retry actually fired.
        # `style_attempts` is the per-attempt record the retry loop appends to, so a
        # non-empty list with style_retry_count > 0 is the evidence a regeneration ran.
        # identity_score rides along so IDENTITY_MATCH_THRESHOLD can be calibrated from
        # the observed distribution instead of the borrowed 0.68 guess.
        "details": {
            "prop_category": job.prop_category,
            "style_score": job.style_score,
            "style_pass": job.style_pass,
            "style_drift": job.style_drift,
            "style_retry_count": job.style_retry_count,
            "style_attempt": job.style_attempt,
            "style_retry_fired": bool(job.style_retry_count),
            "style_attempts": job.style_attempts,
            "identity_score": identity_score,
            "identity_threshold": IDENTITY_MATCH_THRESHOLD,
            "identity_breakdown": identity_result["breakdown"] if identity_result else None,
        },
    }


async def run_gate7_judge(job_id: str) -> None:
    """Entry point dispatched fire-and-forget after a PropDesigner job completes."""
    settings = get_settings()

    async def judge_fn() -> dict[str, Any]:
        return await _judge_fn(job_id)

    await run_judge_gate(
        job_id,
        GATE,
        judge_fn,
        enabled=settings.judge_gate7_enabled,
        sample_rate=settings.judge_gate7_sample_rate,
    )

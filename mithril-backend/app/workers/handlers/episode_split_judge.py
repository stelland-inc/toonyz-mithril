"""Gate 2 — episode-ending curiosity judge (#679, Path B harness #673).

The deterministic auto-checks in `core/episode_splitting.py` can prove an
episode ending is *structurally* valid — verbatim, numbered, gap-free, in range.
None of that answers the only question that matters to a reader: does this
ending make you want the next episode? That judgement needs a model, so it lives
here, warn-only and sampled (~3/10), and never gates or rerolls the job.

Judges the cliffhanger sentences the split already produced. Does not re-read
the manuscript: the source text is deleted from S3 once the job completes, and
the persisted `episodes` records carry everything the judgement needs.
"""
from __future__ import annotations

import logging
from typing import Any

from app.config import get_settings
from app.workers.handlers.judge_qa import run_judge_gate

logger = logging.getLogger(__name__)

GATE = "gate2_episode_cliffhanger_curiosity"


def _response_schema() -> dict:
    return {
        "type": "OBJECT",
        "properties": {
            "verdict": {"type": "STRING", "enum": ["pass", "fail"]},
            "reason": {"type": "STRING"},
            "weak_endings": {
                "type": "ARRAY",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "episode_number": {"type": "INTEGER"},
                        "curiosity_score": {"type": "INTEGER"},
                        "reason": {"type": "STRING"},
                    },
                    "required": ["episode_number", "curiosity_score", "reason"],
                },
            },
        },
        "required": ["verdict", "reason", "weak_endings"],
    }


def _build_prompt(episodes: list[dict]) -> str:
    lines = "\n".join(
        f"- Episode {e.get('episode_number', '?')} "
        f"({e.get('char_count', '?')} chars) ends on: "
        f"\"{str(e.get('cliffhanger_sentence') or '(no cliffhanger)')[:300]}\"\n"
        f"  splitter's rationale: {str(e.get('reason') or '(none)')[:200]}"
        for e in episodes
    )
    return f"""You are auditing episode endings for a serialized web novel.

Each line below is the FINAL sentence of one episode, chosen by an automated
splitter. Judge only one thing: does that ending create curiosity — does a
reader finishing there want to open the next episode immediately?

A strong ending does at least one of: reverses an expectation, puts someone in
danger, reveals or withholds something decisive, cuts an emotional beat short,
or opens a new conflict. A weak ending resolves everything, trails off on
description or scene-setting, or stops at an arbitrary point in a conversation.

Episode endings:
{lines}

Score each ending's curiosity 1-10. Return JSON only. "verdict" is "fail" if any
ending scores 4 or lower; otherwise "pass". List every ending scoring 6 or lower
in "weak_endings" with a one-line reason, even when the verdict is "pass".
Empty list when every ending scores above 6.
"""


async def _judge_fn(job_id: str) -> dict[str, Any]:
    from google import genai

    from app.providers.llm.gemini import MODEL_NAME
    from app.services.firestore import get_job_queue_service
    from app.services.gemini import call_gemini

    settings = get_settings()

    job = await get_job_queue_service().get_job(job_id)
    if job is None:
        return {"verdict": "error", "reason": "job not found", "model": None}

    episodes = job.episodes or []
    if not episodes:
        return {"verdict": "pass", "reason": "no episodes to judge", "model": None}

    # Bound the prompt: a long manuscript can produce dozens of episodes and the
    # judge is a cost line, not a completeness guarantee.
    max_episodes = settings.judge_gate2_max_episodes
    truncated = len(episodes) > max_episodes
    sampled_episodes = episodes[:max_episodes]

    api_key = settings.gemini_api_key or ""
    if not api_key:
        return {"verdict": "error", "reason": "no gemini api key configured", "model": None}

    client = genai.Client(api_key=api_key)
    result, _usage = await call_gemini(
        client,
        _build_prompt(sampled_episodes),
        _response_schema(),
        max_output_tokens=4096,
        meta={"stage": "gate2_episode_curiosity_judge", "job_id": job_id},
    )

    verdict = str(result.get("verdict") or "pass")
    weak = result.get("weak_endings") or []
    reason = str(result.get("reason") or "")
    if weak:
        summary = ", ".join(
            f"ep{w.get('episode_number', '?')}={w.get('curiosity_score', '?')}" for w in weak
        )
        reason = f"{reason} (weak endings: {summary})" if reason else f"weak endings: {summary}"
    if truncated:
        reason = f"{reason} [judged first {max_episodes} of {len(episodes)} episodes]"

    return {
        "verdict": verdict,
        "reason": reason or "every episode ending creates curiosity",
        "model": MODEL_NAME,
        "details": {
            "weak_endings": weak,
            "episodes_judged": len(sampled_episodes),
            "episodes_total": len(episodes),
        },
    }


async def run_gate2_judge(job_id: str) -> None:
    """Entry point dispatched fire-and-forget after an episode-mode split completes."""
    settings = get_settings()

    async def judge_fn() -> dict[str, Any]:
        return await _judge_fn(job_id)

    await run_judge_gate(
        job_id,
        GATE,
        judge_fn,
        enabled=settings.judge_gate2_enabled,
        sample_rate=settings.judge_gate2_sample_rate,
    )

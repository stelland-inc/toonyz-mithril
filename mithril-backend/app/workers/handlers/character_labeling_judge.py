"""Gate 3 — CharacterLabeling role-classification judge (#675, Path B epic #672).

Scoped to check 3 only: "did Stage 04 sort characters main/supporting/extra
by the doc's criteria (effect on plot, not frequency of appearance)?" Checks
1+2 from the issue (CharSheetGenerator style-borrow + identity-vs-description)
are parked — CharSheetGenerator is a synchronous frontend route
(`/api/generate_character_sheet/*`) with no backend job_id, so there is
nothing for the B1 harness (`job_queue/{job_id}/eval_scores`) to attach to.
Revisit if/when CharSheetGenerator gets a backend job.

Warn-only, sampled via the B1 harness (`judge_qa.run_judge_gate`). This is the
one genuinely new prompt the issue allows — no new scorer. Judges the role
field `character_labeling.py` already assigns (protagonist/antagonist/
supporting/minor) against the episode text it was extracted from.
"""
from __future__ import annotations

import logging
from typing import Any

from app.config import get_settings
from app.workers.handlers.judge_qa import run_judge_gate

logger = logging.getLogger(__name__)

GATE = "gate3_character_labeling_role"


def _response_schema() -> dict:
    return {
        "type": "OBJECT",
        "properties": {
            "verdict": {"type": "STRING", "enum": ["pass", "fail"]},
            "reason": {"type": "STRING"},
            "misclassified": {
                "type": "ARRAY",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "name": {"type": "STRING"},
                        "assigned_role": {"type": "STRING"},
                        "suggested_role": {"type": "STRING"},
                        "reason": {"type": "STRING"},
                    },
                    "required": ["name", "assigned_role", "suggested_role", "reason"],
                },
            },
        },
        "required": ["verdict", "reason", "misclassified"],
    }


def _build_prompt(episode_text: str, extracted_characters: list[dict]) -> str:
    character_lines = "\n".join(
        f"- {c.get('name', '?')}: role={c.get('role', '?')}, "
        f"isProtagonist={c.get('is_protagonist', False)}, "
        f"background={str(c.get('background_story', ''))[:200]}"
        for c in extracted_characters
    )
    return f"""You are auditing a character role classification for a creative-writing pipeline.

Each character below was assigned a role (protagonist, antagonist, supporting, or minor)
by an automated extraction step. Judge ONLY whether the role reflects the character's
EFFECT ON PLOT (drives decisions, causes consequences, central to conflict/resolution),
NOT how often they appear or how much dialogue they have. A character who appears in
every scene but never affects outcomes is still "minor"; a character who appears once
but triggers the story's turning point is not "minor".

Episode text:
---
{episode_text[:20000]}
---

Extracted characters and assigned roles:
{character_lines}

Return JSON only. "verdict" is "fail" if any character's role misrepresents their plot
effect; otherwise "pass". List every misclassification in "misclassified" with the role
you would suggest instead. Empty list when verdict is "pass".
"""


async def _judge_fn(job_id: str) -> dict[str, Any]:
    from google import genai

    from app.providers.llm.gemini import MODEL_NAME
    from app.services.firestore import get_job_queue_service
    from app.services.gemini import call_gemini
    from app.workers.handlers.character_labeling import _load_episode_text

    job = await get_job_queue_service().get_job(job_id)
    if job is None:
        return {"verdict": "error", "reason": "job not found", "model": None}

    extracted_characters = job.extracted_characters or []
    if not extracted_characters:
        return {"verdict": "pass", "reason": "no extracted characters to judge", "model": None}

    settings = get_settings()
    api_key = settings.gemini_api_key or ""
    if not api_key:
        return {"verdict": "error", "reason": "no gemini api key configured", "model": None}

    episode_text = await _load_episode_text(job)
    if not episode_text.strip():
        return {
            "verdict": "pass",
            "reason": "no episode text available to judge against",
            "model": None,
        }

    client = genai.Client(api_key=api_key)
    prompt = _build_prompt(episode_text, extracted_characters)
    result, _usage = await call_gemini(
        client,
        prompt,
        _response_schema(),
        max_output_tokens=4096,
        meta={"stage": "gate3_character_labeling_role_judge", "job_id": job_id},
    )

    verdict = str(result.get("verdict") or "pass")
    misclassified = result.get("misclassified") or []
    reason = str(result.get("reason") or "")
    if misclassified:
        names = ", ".join(str(m.get("name", "?")) for m in misclassified)
        reason = f"{reason} (misclassified: {names})" if reason else f"misclassified: {names}"

    return {
        "verdict": verdict,
        "reason": reason or "role classification matches plot effect",
        "model": MODEL_NAME,
    }


async def run_gate3_judge(job_id: str) -> None:
    """Entry point dispatched fire-and-forget after a CharacterLabeling job completes."""
    settings = get_settings()

    async def judge_fn() -> dict[str, Any]:
        return await _judge_fn(job_id)

    await run_judge_gate(
        job_id,
        GATE,
        judge_fn,
        enabled=settings.judge_gate3_enabled,
        sample_rate=settings.judge_gate3_sample_rate,
    )

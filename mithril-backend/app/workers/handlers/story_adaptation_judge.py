"""Gate 4 — StoryAdaptation dual-model story-break judge (#677 B5b, Path B epic #672).

Two independent LLMs answer the doc's Questions A/B/C over the scenes Stage 05
transformed, and a disagreement between them is routed to a human rather than
resolved by the machine:

  A. Transition integrity — does each scene still connect to its neighbours, or did
     the adaptation leave a jump the viewer can't bridge?
  B. Direction matches mood — does the assigned directionGoal / scenePurpose match
     what the scene's content actually feels like?
  C. Cause and effect — is the causal chain intact after reordering/expansion?

Cost gating (the issue's hardest constraint — this is the only gate that pays for
two model calls per sampled job):
  1. `judge_gate4_enabled` flag, default OFF.
  2. `judge_gate4_sample_rate` on top of that.
  3. Scene scoping: only `reorder` and `visualize` scenes are sent. Those are the
     transformations that can actually break a story — `keep` preserves order and
     content, and `compress`/`omit`/`merge` reduce it (a different failure mode,
     already covered by the deterministic content-density rubric in
     `story_adaptation_qa.py`). A job with no such scenes costs zero model calls.
  4. `judge_gate4_max_scenes` caps the prompt for pathological jobs.

Verdict semantics — warn-only, per the B1 harness. Never gates, never rerolls:
  * both models pass                -> "pass"
  * both models fail                -> "fail"      (a warning, not a block)
  * models differ                   -> "needs_human_review"
  * one model errors                -> the other's verdict, reason notes the error
  * both models error                -> "error"
`details` carries both models' per-question answers so a review surface can show
what they actually disagreed about; the harness persists it verbatim.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import asdict, is_dataclass
from typing import Any

from app.config import get_settings
from app.workers.handlers.judge_qa import run_judge_gate

logger = logging.getLogger(__name__)

GATE = "gate4_story_adaptation_break"

# The transformations that can break a story. See the module docstring for why the
# reductive actions (compress/omit/merge) are deliberately not judged here.
RISKY_ACTIONS = ("reorder", "visualize")

_MAX_SOURCE_CHARS = 20000
_QUESTIONS = ("transition_integrity", "direction_matches_mood", "cause_effect_flow")


def _response_schema() -> dict:
    return {
        "type": "OBJECT",
        "properties": {
            "verdict": {"type": "STRING", "enum": ["pass", "fail"]},
            "reason": {"type": "STRING"},
            "answers": {
                "type": "ARRAY",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "question": {
                            "type": "STRING",
                            "enum": list(_QUESTIONS),
                        },
                        "verdict": {"type": "STRING", "enum": ["pass", "fail"]},
                        "scene_indexes": {"type": "ARRAY", "items": {"type": "INTEGER"}},
                        "reason": {"type": "STRING"},
                    },
                    "required": ["question", "verdict", "scene_indexes", "reason"],
                },
            },
        },
        "required": ["verdict", "reason", "answers"],
    }


def select_risky_scenes(scenes: list[dict], max_scenes: int) -> list[tuple[int, dict]]:
    """The cost gate: (original_index, scene) for reorder/visualize scenes only.

    The original index is preserved so the judge's `scene_indexes` point at positions
    in the full adaptation, not at positions in the filtered subset.

    When more risky scenes exist than the cap allows, they are thinned by an even
    stride across the story rather than truncated to the first N — head-truncation
    would make late-story breakage (the cliffhanger end of a part, where reordering
    concentrates) permanently unreachable by this gate.
    """
    picked = [
        (i, s)
        for i, s in enumerate(scenes)
        if isinstance(s, dict) and (s.get("adaptationAction") or "keep") in RISKY_ACTIONS
    ]
    if max_scenes > 0 and len(picked) > max_scenes:
        stride = len(picked) / max_scenes
        picked = [picked[int(i * stride)] for i in range(max_scenes)]
    return picked


def _scene_digest(index: int, scene: dict, neighbours: dict[int, dict]) -> str:
    """One scene rendered for the judge, with its immediate neighbours for context.

    Transition integrity and causal flow are only answerable against what comes
    before and after, so the previous/next scene titles+beats ride along even when
    those scenes are not themselves being judged.
    """
    clips = [c for c in (scene.get("clips") or []) if isinstance(c, dict)]
    clip_lines = "\n".join(
        f"    - clip {c.get('clipIndex', j)}: {c.get('action', '')} "
        f"[emotion: {c.get('emotionalBeat', '')}]"
        for j, c in enumerate(clips)
    )

    def _neighbour(offset: int, label: str) -> str:
        n = neighbours.get(index + offset)
        if not n:
            return f"  {label}: (none)"
        return f"  {label}: {n.get('sceneTitle', '')} — {n.get('narrativeBeat', '')}"

    # B5a telemetry (#677), present only when the flag is on. Absent means "not
    # measured" and is stated as such — a missing value must not read as zero.
    oq = scene.get("openQuestionCount")
    sp = scene.get("spoilerScore")
    telemetry = (
        f"  open questions after scene: {oq if oq is not None else 'not measured'}, "
        f"spoiler score: {sp if sp is not None else 'not measured'}"
    )

    return "\n".join([
        f"[scene {index}] {scene.get('sceneTitle', '')}",
        f"  adaptationAction: {scene.get('adaptationAction')}",
        f"  hookType: {scene.get('hookType')} | scenePurpose: {scene.get('scenePurpose')} "
        f"| directionGoal: {scene.get('directionGoal')}",
        f"  narrativeBeat: {scene.get('narrativeBeat', '')}",
        telemetry,
        _neighbour(-1, "previous scene"),
        _neighbour(1, "next scene"),
        "  clips:",
        clip_lines or "    (none)",
    ])


def build_prompt(source_text: str, picked: list[tuple[int, dict]], all_scenes: list[dict]) -> str:
    neighbours = {i: s for i, s in enumerate(all_scenes) if isinstance(s, dict)}
    scene_blocks = "\n\n".join(_scene_digest(i, s, neighbours) for i, s in picked)
    return f"""You are auditing an automated novel-to-video story adaptation for story breakage.

Only scenes the adapter REORDERED (moved out of source order) or VISUALIZED (expanded a
brief line into multiple clips) are shown — those are the transformations that can break a
story. Judge the adaptation as a viewer would experience it, in the order presented.

Answer these three questions:
- transition_integrity: does each scene still connect to the scenes around it, or did the
  transformation leave a gap a viewer cannot bridge?
- direction_matches_mood: does the assigned directionGoal / scenePurpose match what the
  scene's own content and clips actually convey?
- cause_effect_flow: after reordering and expansion, does cause still precede effect, and
  do character motivations still follow from what the viewer has been shown?

Source text (may be truncated):
---
{source_text[:_MAX_SOURCE_CHARS]}
---

Adapted scenes under review:
{scene_blocks}

Judge only what the evidence supports. Expansion (visualize) adding new SHOTS of an existing
beat is expected and is not breakage — inventing events absent from the source is. Reordering
one hook to the front is a deliberate, correct technique of this pipeline; judge whether the
result still reads coherently, not whether the order matches the source.

Return JSON only. Give one entry in "answers" per question, each with the scene indexes that
motivated it (empty when the question passes). Top-level "verdict" is "fail" if ANY question
fails, otherwise "pass".
"""


def _usage_to_dict(usage: Any) -> dict[str, Any]:
    """Normalize a provider's usage object into a plain dict of token counts.

    Providers return the `Usage` dataclass; tests and future providers may hand back a
    plain dict. Anything else degrades to {} rather than raising — a missing cost
    reading must never cost us the verdict.
    """
    if is_dataclass(usage) and not isinstance(usage, type):
        return asdict(usage)
    if isinstance(usage, dict):
        return dict(usage)
    return {}


async def _ask_one(
    provider_id: str,
    model: str,
    prompt: str,
    api_key: str,
) -> dict[str, Any]:
    """One model's opinion. Returns {ok, verdict, answers, reason} — never raises, so one
    provider being down degrades the gate to single-model instead of losing the verdict."""
    from app.providers.llm import get_llm_provider

    try:
        provider = get_llm_provider(provider_id)
        result, usage = await provider.generate_structured(
            model,
            prompt,
            _response_schema(),
            api_key=api_key,
            max_retries=2,
            meta={"stage": "gate4_story_adaptation_break_judge", "model_role": provider_id},
        )
        # #677 requires the dual-model spend be measured before wide enable. Token usage
        # rides along in `details` and the log line so the 2x cost is observable from the
        # sampled runs themselves, rather than estimated. `generate_structured` returns a
        # `Usage` dataclass (providers/llm/base.py), NOT a dict — unpack it as one.
        usage_dict = _usage_to_dict(usage)
        logger.info(
            "[GATE4] %s/%s usage=%s", provider_id, model, usage_dict or "unavailable"
        )
        return {
            "ok": True,
            "verdict": str(result.get("verdict") or "pass"),
            "reason": str(result.get("reason") or ""),
            "answers": result.get("answers") or [],
            "model": f"{provider_id}/{model}",
            "usage": usage_dict,
        }
    except Exception as exc:  # noqa: BLE001
        logger.warning("[GATE4] model %s/%s failed: %s", provider_id, model, exc)
        return {
            "ok": False,
            "verdict": None,
            "reason": f"{provider_id}/{model} error: {exc}",
            "answers": [],
            "model": f"{provider_id}/{model}",
            "usage": {},
        }


def _disagreeing_questions(a: dict, b: dict) -> list[str]:
    """Questions the two models answered differently. Missing answers count as 'pass'
    so an incomplete response doesn't masquerade as a disagreement."""
    def _by_question(resp: dict) -> dict[str, str]:
        out = {}
        for ans in resp.get("answers") or []:
            if isinstance(ans, dict) and ans.get("question"):
                out[str(ans["question"])] = str(ans.get("verdict") or "pass")
        return out

    a_map, b_map = _by_question(a), _by_question(b)
    return [q for q in _QUESTIONS if a_map.get(q, "pass") != b_map.get(q, "pass")]


def combine(a: dict, b: dict) -> dict[str, Any]:
    """Merge two model opinions into one warn-only verdict.

    Disagreement is NEVER resolved by picking a side or by majority — it becomes
    `needs_human_review`, which is the entire point of running two models.
    """
    models = f"{a['model']} + {b['model']}"
    _keys = ("model", "verdict", "reason", "answers", "usage")
    details = {
        "model_a": {k: a.get(k) for k in _keys},
        "model_b": {k: b.get(k) for k in _keys},
        # Rollup so #677's "measure the 2x spend before wide enable" is answerable
        # straight off the sampled eval_scores doc, without summing the two sub-dicts.
        "total_tokens": sum(
            int((r.get("usage") or {}).get("total_tokens") or 0) for r in (a, b)
        ),
    }

    if not a["ok"] and not b["ok"]:
        return {
            "verdict": "error",
            "reason": f"both judges failed: {a['reason']}; {b['reason']}",
            "model": models,
            "details": details,
        }

    # One judge down: report the survivor's verdict, and say so — a single-model
    # verdict is weaker evidence and shouldn't be mistaken for an agreement.
    if not a["ok"] or not b["ok"]:
        live, dead = (b, a) if not a["ok"] else (a, b)
        return {
            "verdict": live["verdict"],
            "reason": f"single-model verdict ({live['model']}): {live['reason']} "
                      f"[other judge unavailable: {dead['reason']}]",
            "model": models,
            "details": details,
        }

    disagreements = _disagreeing_questions(a, b)
    if a["verdict"] != b["verdict"] or disagreements:
        detail = ", ".join(disagreements) if disagreements else "overall verdict"
        details["disagreement_questions"] = disagreements
        return {
            "verdict": "needs_human_review",
            "reason": (
                f"judges disagree on {detail}. "
                f"{a['model']} says {a['verdict']}: {a['reason']} | "
                f"{b['model']} says {b['verdict']}: {b['reason']}"
            ),
            "model": models,
            "details": details,
        }

    agreed = a["verdict"]
    return {
        "verdict": agreed,
        "reason": f"both judges agree ({agreed}). {a['reason']}",
        "model": models,
        "details": details,
    }


async def _load_adapted_scenes(job: Any) -> list[dict]:
    """Read the authoritative per-part adaptation doc the handler persists.

    Same path as `story_adaptation_generation` writes and the frontend reads
    (projects/{projectId}/storyAdaptation/data/parts/part_{partIndex}).
    """
    from app.services.firestore import get_db

    db = get_db()
    part_index = job.part_index if job.part_index is not None else 0
    ref = (
        db.collection("projects")
        .document(job.project_id)
        .collection("storyAdaptation")
        .document("data")
        .collection("parts")
        .document(f"part_{part_index}")
    )
    snap = await ref.get()
    if not snap.exists:
        return []
    data = snap.to_dict() or {}
    scenes = data.get("adaptedScenes") or []
    return [s for s in scenes if isinstance(s, dict)]


async def _judge_fn(job_id: str) -> dict[str, Any]:
    from app.services.firestore import get_job_queue_service

    settings = get_settings()
    job = await get_job_queue_service().get_job(job_id)
    if job is None:
        return {"verdict": "error", "reason": "job not found", "model": None}

    scenes = await _load_adapted_scenes(job)
    if not scenes:
        return {"verdict": "pass", "reason": "no adapted scenes to judge", "model": None}

    picked = select_risky_scenes(scenes, settings.judge_gate4_max_scenes)
    if not picked:
        # The cost gate doing its job: no reorder/visualize scenes, no model calls.
        return {
            "verdict": "pass",
            "reason": f"no reorder/visualize scenes among {len(scenes)} — nothing to judge",
            "model": None,
        }

    source_text = job.source_text or ""
    if not source_text.strip():
        return {"verdict": "pass", "reason": "no source text available to judge against", "model": None}

    keys = {
        "gemini": settings.gemini_api_key,
        "openai": settings.openai_api_key,
        "anthropic": settings.anthropic_api_key,
    }
    a_provider = settings.judge_gate4_model_a_provider
    b_provider = settings.judge_gate4_model_b_provider
    if not keys.get(a_provider) or not keys.get(b_provider):
        return {
            "verdict": "error",
            "reason": f"missing api key for {a_provider} and/or {b_provider}",
            "model": None,
        }

    prompt = build_prompt(source_text, picked, scenes)
    a, b = await asyncio.gather(
        _ask_one(a_provider, settings.judge_gate4_model_a_model, prompt, keys[a_provider]),
        _ask_one(b_provider, settings.judge_gate4_model_b_model, prompt, keys[b_provider]),
    )

    combined = combine(a, b)
    combined["reason"] = f"[{len(picked)}/{len(scenes)} scenes judged] {combined['reason']}"
    return combined


async def run_gate4_judge(job_id: str) -> None:
    """Entry point dispatched fire-and-forget after a StoryAdaptation job completes."""
    settings = get_settings()

    async def judge_fn() -> dict[str, Any]:
        return await _judge_fn(job_id)

    await run_judge_gate(
        job_id,
        GATE,
        judge_fn,
        enabled=settings.judge_gate4_enabled,
        sample_rate=settings.judge_gate4_sample_rate,
    )

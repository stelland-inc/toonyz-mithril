#!/usr/bin/env python
"""A/B probe: does capping thinking on Story Adaptation's flash passes cost quality?

Context: after the main pro call, four gemini-2.5-flash passes run per job: reasoning,
emotion progression, then action script and direction in parallel. They take ~35s of a
~110s job. Their thinking tokens exceed their output on every call, so a thinking
budget could cut that time. `generate_structured` has no thinking parameter today, so
this probe changes nothing in prod code.

Design:
  * Input  = adapted scenes from earlier main-call output (--scenes JSON files, each with
             a top-level "scenes" list in camelCase, e.g. probe_excerpt_anchor/*.v9.*.json).
  * Chain  = the handler's real post-pass functions in the handler's order: reasoning,
             reasoning prior, focus seeding, emotion progression, clip durations, then
             action script || direction. Only `get_llm_provider` is swapped, for a
             provider that adds `ThinkingConfig(thinking_budget=N)` per pass.
  * Arms   = "default" (no thinking config: today's behaviour), "noise" (default again,
             to measure how often the judge prefers one of two equivalent outputs), and
             one arm per --arm NAME=SPEC. SPEC is `all:N` or `pass:N,pass:N` with pass in
             reasoning / emotion / action / direction; unlisted passes keep the default.
             N=0 turns thinking off on 2.5 Flash.
  * Measure
      - latency and thinking/output tokens per pass, and chain wall time
      - fail-open rate: a pass that fails leaves its fields absent, so count missing
        reasoning / actionScript / direction fields
      - blind pairwise judge (gemini-2.5-pro), default vs each other arm on the same
        scenes, run in BOTH orders. A side wins only if it wins both orders; otherwise
        tie. This cancels the judge's position bias (it picked A 64% in the first run).

Verdict per arm: passes if it leaves no more missing fields than default and its net loss,
(default wins - arm wins) / pairs, is at most the noise arm's net loss + --margin.

    python scripts/probe_story_adaptation_flash_thinking.py \
        --scenes probe_excerpt_anchor/*.v9.1.json \
        --arm all512=all:512 --arm off_re=reasoning:0,emotion:0 --repeats 4

Writes per-chain output and results.json under --out (default ./probe_flash_thinking/).
"""

import argparse
import asyncio
import contextvars
import copy
import json
import os
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from math import comb
from pathlib import Path
from statistics import mean
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, str(Path(__file__).parent.parent))

from app.config import get_settings  # noqa: E402
from app.core.clip_duration import apply_clip_durations  # noqa: E402
from app.core.story_reasoning import (  # noqa: E402
    _apply_reasoning_direction_prior,
    _seed_focus_character,
    _suppress_ignored_hints,
)
from app.models.job import JobDocument, JobStatus, JobType  # noqa: E402
from app.providers.llm.gemini import _repair_json  # noqa: E402
from app.workers.handlers import story_adaptation_generation as handler  # noqa: E402

PASS_STAGES = {
    "reasoning": "story_adaptation_reasoning",
    "emotion": "story_adaptation_emotion_progression",
    "action": "story_adaptation_action_script",
    "direction": "story_adaptation_direction",
}
JUDGE_MODEL = "gemini-3.8-flash"

# Per-chain state, read by the shared fake provider. asyncio.gather copies the context into
# its child tasks, so the parallel action/direction calls see their chain's values.
_arm_budgets: contextvars.ContextVar[dict] = contextvars.ContextVar("arm_budgets")
_calls: contextvars.ContextVar[list] = contextvars.ContextVar("calls")


@dataclass
class Call:
    stage: str
    latency_s: float
    output_tokens: int | None
    thinking_tokens: int | None
    ok: bool


@dataclass
class Chain:
    scene_set: str
    arm: str
    repeat: int
    wall_s: float = 0.0
    calls: list[Call] = field(default_factory=list)
    missing: dict = field(default_factory=dict)
    scenes: list = field(default_factory=list)
    result: dict = field(default_factory=dict)


def _parse_arm(spec: str) -> dict[str, int]:
    """`all:512` or `reasoning:0,emotion:0` -> {stage: budget}."""
    budgets: dict[str, int] = {}
    for part in spec.split(","):
        name, _, value = part.partition(":")
        names = PASS_STAGES if name == "all" else [name]
        for n in names:
            if n not in PASS_STAGES:
                raise SystemExit(f"unknown pass {n!r}; use {', '.join(PASS_STAGES)} or all")
            budgets[PASS_STAGES[n]] = int(value)
    return budgets


class _BudgetedGemini:
    """Stands in for the Gemini LLM provider: same call shape, plus the arm's budget."""

    def __init__(self, api_key: str):
        from google import genai
        self._client = genai.Client(api_key=api_key)

    async def generate_structured(self, model, prompt, response_schema, *, api_key=None,
                                  temperature=None, max_output_tokens=None, meta=None, **_):
        from google.genai import types

        stage = (meta or {}).get("stage", "unknown")
        config = {"response_mime_type": "application/json", "response_schema": response_schema}
        if temperature is not None:
            config["temperature"] = temperature
        if max_output_tokens is not None:
            config["max_output_tokens"] = max_output_tokens
        budget = _arm_budgets.get().get(stage)
        if budget is not None:
            config["thinking_config"] = types.ThinkingConfig(thinking_budget=budget)

        started = time.monotonic()
        try:
            response = await self._client.aio.models.generate_content(
                model=model, contents=prompt, config=types.GenerateContentConfig(**config))
            parsed = response.parsed if isinstance(response.parsed, dict) else json.loads(
                _repair_json((response.text or "").replace("```json", "").replace("```", "").strip()))
        except Exception:
            _calls.get().append(Call(stage, time.monotonic() - started, None, None, False))
            raise
        usage = response.usage_metadata
        _calls.get().append(Call(
            stage, time.monotonic() - started,
            getattr(usage, "candidates_token_count", None),
            getattr(usage, "thoughts_token_count", None), True))
        return parsed, None


def _job() -> JobDocument:
    now = datetime.now(UTC)
    return JobDocument(
        id="probe", type=JobType.STORY_ADAPTATION, project_id="probe", scene_index=0,
        clip_index=0, provider_id="gemini", prompt="", aspect_ratio="", api_key_hash="probe",
        status=JobStatus.GENERATING, created_at=now, updated_at=now, user_id="probe",
    )


def _missing(scenes: list[dict], result: dict) -> dict:
    """Fields each pass writes, counted where absent — what a fail-open pass leaves behind."""
    with_clips = [s for s in scenes if s.get("clips")]
    clips = [c for s in with_clips for c in s["clips"]]
    return {
        "reasoning": sum(1 for s in scenes if not s.get("reasoning")),
        "actionScript": sum(1 for s in with_clips if not s.get("actionScript")),
        "episodeGoal": 0 if result.get("episodeGoal") else 1,
        "directionArchetype": sum(1 for s in with_clips if not s.get("directionArchetype")),
        "lightingMood": sum(1 for c in clips if not c.get("lightingMood")),
        "scenes": len(scenes),
        "clips": len(clips),
    }


async def _run_chain(set_name: str, base_scenes: list[dict], arm: str, budgets: dict,
                     repeat: int, sem: asyncio.Semaphore) -> Chain:
    chain = Chain(set_name, arm, repeat)
    scenes = copy.deepcopy(base_scenes)
    result: dict = {}
    job = _job()
    async with sem:
        _arm_budgets.set(budgets)
        _calls.set(chain.calls)
        started = time.monotonic()
        # Same order as process_story_adaptation, from Pass 1 through Pass B.
        await handler._generate_scene_reasoning("probe", job, "unused", scenes)
        _apply_reasoning_direction_prior(scenes)
        for scene in scenes:
            _seed_focus_character(scene)
            _suppress_ignored_hints(scene)
        await handler._generate_clip_emotion_progression("probe", job, "unused", scenes)
        apply_clip_durations(scenes, "30")
        await handler._generate_action_script_and_direction("probe", job, "unused", scenes, result)
        chain.wall_s = time.monotonic() - started
    chain.missing = _missing(scenes, result)
    chain.scenes, chain.result = scenes, result
    calls = {c.stage: c for c in chain.calls}
    print(f"  {set_name} {arm} #{repeat}: {chain.wall_s:5.1f}s  " + "  ".join(
        f"{short}={calls[stage].latency_s:.0f}s/{calls[stage].thinking_tokens}t" if stage in calls else f"{short}=-"
        for short, stage in PASS_STAGES.items()))
    return chain


def _judge_view(chain: Chain) -> dict:
    """What the four passes produced, compact enough to compare side by side."""
    view = {"episodeGoal": chain.result.get("episodeGoal"), "emotionCurve": chain.result.get("emotionCurve"), "scenes": []}
    for s in chain.scenes:
        view["scenes"].append({
            "title": s.get("sceneTitle"),
            "reasoning": s.get("reasoning"),
            "actionScript": s.get("actionScript"),
            "direction": {k: s.get(k) for k in (
                "directionArchetype", "directionStyleMood", "cinematicApproach", "directingIntent",
                "emotion", "movement", "shotTransition", "soundCue", "rhythm")},
            "clips": [{k: c.get(k) for k in (
                "action", "emotionalBeat", "clipNarrative", "lightingMood", "atmosphere",
                "colorPalette", "transitionOut", "soundDesignHint")} for c in s.get("clips", [])],
        })
    return view


JUDGE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "winner": {"type": "STRING", "enum": ["A", "B", "tie"]},
        "reason": {"type": "STRING"},
    },
    "required": ["winner", "reason"],
}


async def _judge_once(first: Chain, second: Chain, api_key: str, sem: asyncio.Semaphore) -> dict:
    from google import genai
    from google.genai import types

    prompt = (
        "You review the post-processing of a short-form animation adaptation. Both versions "
        "below were produced from the SAME adapted scenes; only the enrichment fields differ: "
        "scene reasoning, each clip's emotionalBeat and clipNarrative, the scene actionScript, "
        "episodeGoal/emotionCurve, and the direction fields.\n\n"
        "Judge which version a director would rather hand to the storyboard stage: faithful to "
        "the scenes' actions, specific rather than generic, emotionally coherent across clips, "
        "and internally consistent. Answer \"tie\" unless one is clearly better; length is not "
        "quality.\n\n"
        f"Version A:\n{json.dumps(_judge_view(first), ensure_ascii=False)}\n\n"
        f"Version B:\n{json.dumps(_judge_view(second), ensure_ascii=False)}"
    )
    async with sem:
        client = genai.Client(api_key=api_key)
        response = await client.aio.models.generate_content(
            model=JUDGE_MODEL, contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json", response_schema=JUDGE_SCHEMA, temperature=0.0),
        )
    return response.parsed if isinstance(response.parsed, dict) else json.loads(response.text)


async def _judge(default: Chain, other: Chain, api_key: str, sem: asyncio.Semaphore) -> dict:
    """Judge both orders. A side wins only when it wins in both; anything else is a tie."""
    fwd, rev = await asyncio.gather(
        _judge_once(default, other, api_key, sem),   # default shown as A
        _judge_once(other, default, api_key, sem),   # default shown as B
    )
    fwd_pick = {"A": "default", "B": "other"}.get(fwd.get("winner"), "tie")
    rev_pick = {"A": "other", "B": "default"}.get(rev.get("winner"), "tie")
    preferred = fwd_pick if fwd_pick == rev_pick else "tie"
    return {
        "scene_set": default.scene_set, "repeat": default.repeat, "arm": other.arm,
        "preferred": preferred, "forward": fwd_pick, "reverse": rev_pick,
        "reason_forward": fwd.get("reason"), "reason_reverse": rev.get("reason"),
    }


def _summary(chains: list[Chain], arm: str) -> dict:
    cs = [c for c in chains if c.arm == arm]
    by_stage = {}
    for short, stage in PASS_STAGES.items():
        calls = [call for c in cs for call in c.calls if call.stage == stage and call.ok]
        by_stage[short] = {
            "latency_s": round(mean(c.latency_s for c in calls), 1) if calls else None,
            "thinking_tokens": round(mean(c.thinking_tokens or 0 for c in calls)) if calls else None,
            "output_tokens": round(mean(c.output_tokens or 0 for c in calls)) if calls else None,
            "failed_calls": sum(1 for c in cs for call in c.calls if call.stage == stage and not call.ok),
        }
    missing_fields = sum(v for c in cs for k, v in c.missing.items() if k not in ("scenes", "clips"))
    return {
        "chains": len(cs),
        "mean_wall_s": round(mean(c.wall_s for c in cs), 1),
        "missing_fields": missing_fields,
        "by_stage": by_stage,
    }


def _sign_test(wins: int, losses: int) -> float:
    """One-sided P(default wins >= observed | no difference), ties dropped."""
    n = wins + losses
    if not n:
        return 1.0
    return sum(comb(n, i) for i in range(wins, n + 1)) / 2**n


async def main() -> int:
    settings = get_settings()
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--scenes", nargs="+", required=True, help="JSON files with a 'scenes' list")
    parser.add_argument("--arm", action="append", required=True, metavar="NAME=SPEC",
                        help="e.g. all512=all:512 or off_re=reasoning:0,emotion:0 (repeatable)")
    parser.add_argument("--repeats", type=int, default=4)
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--margin", type=float, default=0.10,
                        help="Allowed net loss beyond the noise arm's, as a share of pairs")
    parser.add_argument("--out", default="probe_flash_thinking")
    args = parser.parse_args()

    api_key = os.environ.get("GEMINI_API_KEY") or settings.gemini_api_key
    if not api_key:
        print("no GEMINI_API_KEY")
        return 2
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    scene_sets = {Path(p).name.split(".")[0]: json.loads(Path(p).read_text(encoding="utf-8"))["scenes"]
                  for p in args.scenes}
    arms: dict[str, dict] = {"default": {}, "noise": {}}
    for item in args.arm:
        name, _, spec = item.partition("=")
        arms[name] = _parse_arm(spec)
    print(f"{len(scene_sets)} scene sets x {len(arms)} arms x {args.repeats} repeats")
    for name, budgets in arms.items():
        print(f"  {name}: {budgets or 'default thinking'}")

    credits = MagicMock()
    credits.record_credit = AsyncMock()
    sem = asyncio.Semaphore(args.concurrency)
    with patch.object(handler, "get_llm_provider", return_value=_BudgetedGemini(api_key)), \
         patch.object(handler, "get_credits_service", return_value=credits), \
         patch.object(handler, "get_text_cost_from_usage", return_value=0.0), \
         patch.object(handler, "record_prompt_call", new=AsyncMock()), \
         patch.object(handler, "get_job_queue_service", return_value=MagicMock()):
        chains = await asyncio.gather(*(
            _run_chain(name, scenes, arm, budgets, r, sem)
            for name, scenes in scene_sets.items() for arm, budgets in arms.items()
            for r in range(1, args.repeats + 1)
        ))

    for c in chains:
        (out_dir / f"{c.scene_set}.{c.arm}.{c.repeat}.json").write_text(json.dumps(
            {"scenes": c.scenes, "result": c.result, "calls": [asdict(x) for x in c.calls]},
            ensure_ascii=False, indent=2), encoding="utf-8")

    print("\njudging (both orders)...")
    index = {(c.scene_set, c.arm, c.repeat): c for c in chains}
    judgments = await asyncio.gather(*(
        _judge(index[(name, "default", r)], index[(name, arm, r)], api_key, sem)
        for name in scene_sets for arm in arms if arm != "default"
        for r in range(1, args.repeats + 1)
    ))

    summary = {arm: _summary(chains, arm) for arm in arms}
    stats = {}
    for arm in arms:
        if arm == "default":
            continue
        js = [j for j in judgments if j["arm"] == arm]
        d = sum(j["preferred"] == "default" for j in js)
        o = sum(j["preferred"] == "other" for j in js)
        stats[arm] = {
            "pairs": len(js), "default_wins": d, "arm_wins": o, "ties": len(js) - d - o,
            "net_loss": round((d - o) / len(js), 2) if js else 0.0,
            "p_default_better": round(_sign_test(d, o), 3),
            "order_flips": sum(j["forward"] != j["reverse"] for j in js),
        }
    noise_net = stats["noise"]["net_loss"]
    verdicts = {}
    for arm, s in stats.items():
        if arm == "noise":
            continue
        verdicts[arm] = {
            **s,
            "wall_saving_s": round(summary["default"]["mean_wall_s"] - summary[arm]["mean_wall_s"], 1),
            "missing_not_worse": summary[arm]["missing_fields"] <= summary["default"]["missing_fields"],
            "within_noise": s["net_loss"] <= max(noise_net, 0.0) + args.margin,
        }
        verdicts[arm]["pass"] = verdicts[arm]["missing_not_worse"] and verdicts[arm]["within_noise"]

    (out_dir / "results.json").write_text(json.dumps(
        {"arms": arms, "summary": summary, "noise": stats["noise"], "verdicts": verdicts,
         "judgments": judgments}, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\nsummary (mean per call: latency / thinking tokens / output tokens):")
    for arm, s in summary.items():
        stages = "  ".join(f"{k}={v['latency_s']}s/{v['thinking_tokens']}t/{v['output_tokens']}o"
                           for k, v in s["by_stage"].items())
        print(f"  {arm:10} wall={s['mean_wall_s']}s missing={s['missing_fields']}  {stages}")
    print(f"\nnoise (default vs default): {stats['noise']}")
    print("\nverdicts:")
    for arm, v in verdicts.items():
        print(f"  {arm}: {v}")
    print("\njudge reasons where default won both orders:")
    for j in judgments:
        if j["preferred"] == "default":
            print(f"  {j['scene_set']} {j['arm']} #{j['repeat']}: {(j['reason_forward'] or '')[:200]}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(asyncio.run(main()))

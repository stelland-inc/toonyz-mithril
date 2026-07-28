"""A/B probe: does asking Stage 05 for openQuestionCount/spoilerScore degrade the adaptation?

Context (#677 B5a): Gate 4's dual-model story-break judge wants two new per-scene signals —
how many reader questions are still open after a scene, and how much of the source's core twist
the scene gives away. Getting them means adding two schema properties and one instruction block
to StoryAdaptation, the touchiest prompt in the pipeline. The issue's acceptance is explicit:
merge only after an A/B shows no adaptation-quality regression. This probe is that A/B.

Design:
  * Arm A (control)   = flag OFF. Byte-identical prompt and schema to what ships today
                        (`build_story_adaptation_schema(False)` returns the same object).
  * Arm B (treatment) = flag ON. Same source text, same model, same temperature; the only
                        deltas are the two optional schema properties and the instruction block.
  * Runs              = --runs generations per arm per source, because this stage is
                        temperature=1.0 and single-run differences are mostly noise.
  * Measure           = the SHIPPED deterministic rubric (`build_story_adaptation_qa_report`),
                        not a bespoke judge — it is what already defines "adaptation quality"
                        for this stage, so the probe can't grade on a curve of its own making.
                        Plus reorder+visualize share (what the regen gate optimizes) and
                        scene/clip counts (structural drift).

Verdict: B passes if its rubric pass-rate is within --threshold of A's AND reorder+visualize
share has not dropped by more than --threshold. Anything worse means the telemetry is bending
the adaptation itself, and the fields need reworking (or moving to a separate judge-side call)
before the flag ships.

Both arms always run on ONE provider/model — defaulted from `story_adaptation_llm_provider` /
`_llm_model` so the verdict describes the model stage 05 actually routes to. `--provider` /
`--model` change that pair for both arms together; there is deliberately no per-arm override,
since a provider difference between arms would confound the only delta being measured. (The
two-model setup belongs to B5b's judge, which is a different mechanism entirely.)

    export GEMINI_API_KEY=...          # or OPENAI_/ANTHROPIC_ to match --provider
    python mithril-backend/scripts/probe_story_adaptation_ab.py --sources path/to/*.txt --runs 3

Writes per-run adapted scenes + an aggregate results.json under --out (default ./ab_probe_sa/).
"""

import argparse
import asyncio
import json
import os
import statistics
import sys
from dataclasses import dataclass, asdict
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from app.config import get_settings  # noqa: E402
from app.core.story_adaptation_qa import build_story_adaptation_qa_report  # noqa: E402
from app.prompts.story_adaptation import (  # noqa: E402
    _build_prompt,
    build_story_adaptation_schema,
)
from app.providers.llm import get_llm_provider  # noqa: E402
from app.workers.handlers.story_adaptation_generation import (  # noqa: E402
    _to_camel_case_result,
)

MAX_CONCURRENCY = 2


@dataclass
class RunResult:
    source: str
    arm: str            # "control" | "treatment"
    run: int
    ok: bool
    error: str | None
    scene_count: int
    clip_count: int
    rubric_pass: bool
    rubric_failed_items: list[str]
    reorder_visualize_share: float
    # Treatment-only: how often the model actually answered the new fields, and what it said.
    open_question_coverage: float
    spoiler_coverage: float
    mean_open_questions: float | None
    mean_spoiler_score: float | None


def _reorder_visualize_share(scenes: list[dict]) -> float:
    if not scenes:
        return 0.0
    hits = sum(1 for s in scenes if (s.get("adaptationAction") or "keep") in ("reorder", "visualize"))
    return hits / len(scenes)


def _coverage(scenes: list[dict], key: str) -> float:
    if not scenes:
        return 0.0
    return sum(1 for s in scenes if s.get(key) is not None) / len(scenes)


def _mean_of(scenes: list[dict], key: str) -> float | None:
    vals = [s[key] for s in scenes if s.get(key) is not None]
    return statistics.fmean(vals) if vals else None


async def _one_run(
    source_name: str,
    source_text: str,
    arm: str,
    run: int,
    api_key: str,
    target_duration: str,
    adaptation_mode: str,
    provider_name: str,
    model: str,
    out_dir: Path,
    sem: asyncio.Semaphore,
) -> RunResult:
    enabled = arm == "treatment"
    prompt = _build_prompt(
        source_text=source_text,
        genre_hint="",
        target_duration=target_duration,
        custom_instruction="",
        adaptation_mode=adaptation_mode,
        open_question_fields_enabled=enabled,
    )
    schema = build_story_adaptation_schema(enabled)

    async with sem:
        try:
            provider = get_llm_provider(provider_name)
            raw, _usage = await provider.generate_structured(
                model,
                prompt,
                schema,
                api_key=api_key,
                temperature=1.0,
                max_retries=2,
                meta={"stage": "probe_story_adaptation_ab", "prompt_version": "v1"},
            )
        except Exception as exc:  # noqa: BLE001
            return RunResult(
                source=source_name, arm=arm, run=run, ok=False, error=str(exc),
                scene_count=0, clip_count=0, rubric_pass=False, rubric_failed_items=[],
                reorder_visualize_share=0.0, open_question_coverage=0.0,
                spoiler_coverage=0.0, mean_open_questions=None, mean_spoiler_score=None,
            )

    result = _to_camel_case_result(raw)
    scenes = result["adaptedScenes"]
    report = build_story_adaptation_qa_report(f"probe-{source_name}-{arm}-{run}", scenes)
    failed = [i["item"] for i in report["items"] if i["status"] == "fail"]

    (out_dir / f"{source_name}.{arm}.{run}.json").write_text(
        json.dumps({"result": result, "qa_report": report}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    return RunResult(
        source=source_name,
        arm=arm,
        run=run,
        ok=True,
        error=None,
        scene_count=len(scenes),
        clip_count=result["totalClipCount"],
        rubric_pass=bool(report["overall_pass"]),
        rubric_failed_items=failed,
        reorder_visualize_share=_reorder_visualize_share(scenes),
        open_question_coverage=_coverage(scenes, "openQuestionCount"),
        spoiler_coverage=_coverage(scenes, "spoilerScore"),
        mean_open_questions=_mean_of(scenes, "openQuestionCount"),
        mean_spoiler_score=_mean_of(scenes, "spoilerScore"),
    )


def _summarize(runs: list[RunResult], arm: str) -> dict:
    arm_runs = [r for r in runs if r.arm == arm and r.ok]
    if not arm_runs:
        return {"runs": 0}
    return {
        "runs": len(arm_runs),
        "rubric_pass_rate": sum(1 for r in arm_runs if r.rubric_pass) / len(arm_runs),
        "mean_reorder_visualize_share": statistics.fmean(r.reorder_visualize_share for r in arm_runs),
        "mean_scene_count": statistics.fmean(r.scene_count for r in arm_runs),
        "mean_clip_count": statistics.fmean(r.clip_count for r in arm_runs),
        "failed_items": sorted({i for r in arm_runs for i in r.rubric_failed_items}),
        "mean_open_question_coverage": statistics.fmean(r.open_question_coverage for r in arm_runs),
        "mean_spoiler_coverage": statistics.fmean(r.spoiler_coverage for r in arm_runs),
    }


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sources", nargs="+", required=True, help="Source text files (one story each)")
    ap.add_argument("--runs", type=int, default=3, help="Generations per arm per source")
    ap.add_argument("--threshold", type=float, default=0.10,
                    help="Max tolerated drop in rubric pass-rate / reorder+visualize share")
    ap.add_argument("--target-duration", default="5분")
    ap.add_argument("--mode", default="animation", choices=["animation", "trailer"])
    ap.add_argument("--out", default="./ab_probe_sa")
    # Both arms ALWAYS share one provider/model — the point of the A/B is that the
    # prompt+schema delta is the only difference. These override which one, not one per
    # arm, and default to whatever stage 05 actually routes to in this environment, so
    # the verdict transfers to production instead of measuring a model you don't ship.
    settings = get_settings()
    ap.add_argument("--provider", default=settings.story_adaptation_llm_provider)
    ap.add_argument("--model", default=settings.story_adaptation_llm_model)
    args = ap.parse_args()

    key_env = {
        "gemini": "GEMINI_API_KEY",
        "openai": "OPENAI_API_KEY",
        "anthropic": "ANTHROPIC_API_KEY",
    }.get(args.provider, "GEMINI_API_KEY")
    api_key = os.environ.get(key_env)
    if not api_key:
        print(f"{key_env} not set (provider={args.provider})", file=sys.stderr)
        return 2

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    sem = asyncio.Semaphore(MAX_CONCURRENCY)

    tasks = []
    for src in args.sources:
        path = Path(src)
        text = path.read_text(encoding="utf-8")
        for arm in ("control", "treatment"):
            for run in range(args.runs):
                tasks.append(_one_run(
                    path.stem, text, arm, run, api_key,
                    args.target_duration, args.mode,
                    args.provider, args.model, out_dir, sem,
                ))

    runs = await asyncio.gather(*tasks)

    control = _summarize(list(runs), "control")
    treatment = _summarize(list(runs), "treatment")

    rubric_delta = treatment.get("rubric_pass_rate", 0.0) - control.get("rubric_pass_rate", 0.0)
    share_delta = (
        treatment.get("mean_reorder_visualize_share", 0.0)
        - control.get("mean_reorder_visualize_share", 0.0)
    )
    passed = rubric_delta >= -args.threshold and share_delta >= -args.threshold

    summary = {
        "provider": args.provider,
        "model": args.model,
        "runs_per_arm_per_source": args.runs,
        "threshold": args.threshold,
        "control": control,
        "treatment": treatment,
        "rubric_pass_rate_delta": rubric_delta,
        "reorder_visualize_share_delta": share_delta,
        "verdict": "no regression — safe to enable" if passed else "REGRESSION — do not enable",
        "errors": [{"source": r.source, "arm": r.arm, "run": r.run, "error": r.error}
                   for r in runs if not r.ok],
        "runs": [asdict(r) for r in runs],
    }
    (out_dir / "results.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    print(json.dumps({k: summary[k] for k in
                      ("control", "treatment", "rubric_pass_rate_delta",
                       "reorder_visualize_share_delta", "verdict")},
                     ensure_ascii=False, indent=2))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))

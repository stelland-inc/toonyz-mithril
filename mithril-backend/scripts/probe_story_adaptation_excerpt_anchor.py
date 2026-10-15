#!/usr/bin/env python
"""A/B probe for #912: does anchoring `sourceExcerpt` at the stretch start fix head gaps?

Context: v8 scenes that compress the opening quote only their payoff lines, so the
coverage check (#907) reads the lead-up as uncovered. v9 asks the excerpt's first
sentence to be the first 15+ character sentence of the stretch the scene adapts.

Design:
  * Arm v8 = the v8 `_SOURCE_PROVENANCE_INSTRUCTION_NOVEL`, patched in for the run.
  * Arm v9 = the instruction as it ships now.
    The instruction is the only delta: same source, model, temperature, schema.
  * Runs   = --runs generations per arm per source; this stage runs at temperature 1.0.
  * Measure = the shipped coverage check (`evaluate_source_coverage`) at its calibrated
    thresholds, plus the raw head/tail position, the unlocated-scene share (a longer,
    stricter excerpt may be paraphrased more), and the shipped QA rubric as a drift check.

Verdict: v9 passes if its head-gap rate falls, its tail-gap rate and unlocated share do
not rise by more than --threshold, and its rubric pass rate stays within --threshold.

    python scripts/probe_story_adaptation_excerpt_anchor.py --sources path/to/*.txt --runs 3

Writes per-run raw output plus results.json under --out (default ./probe_excerpt_anchor/).
"""

import argparse
import asyncio
import json
import os
import sys
import unicodedata
from dataclasses import asdict, dataclass
from pathlib import Path
from statistics import mean

sys.path.insert(0, str(Path(__file__).parent.parent))

from app.config import get_settings  # noqa: E402
from app.core import story_adaptation_coverage as coverage  # noqa: E402
from app.core.story_adaptation_qa import build_story_adaptation_qa_report  # noqa: E402
from app.prompts import story_adaptation as prompts  # noqa: E402
from app.providers.llm import get_llm_provider  # noqa: E402
from app.workers.handlers.story_adaptation_generation import _to_camel_case_result  # noqa: E402

# Verbatim v8 instruction (story_adaptation v8, commit 44467d70).
V8_INSTRUCTION_NOVEL = """- sourceExcerpt: 이 씬이 각색된 원작 발췌 구간을 원문 그대로 2~3문장 인용하세요. 요약하지 말고 원작 문장을 그대로 가져오세요. 원작에 C_로 시작하는 ID 태그(예: C_SUARE_PRESENT_ADULT)가 있으면 이름으로 바꾸지 말고 태그 그대로 인용하세요.
- compressionNote: 이 씬을 만들며 원작에서 무엇이 제거되었는지 한 줄로 요약하세요 (어떤 서술/묘사/문단이 생략되었는지). 아무것도 생략하지 않았다면(keep) "없음"으로 기입하세요.
- sourceSegmentId: 이 씬이 원작 어디에서 왔는지 나타내는 식별자를 "seg_{episode}_{paragraph}" 형식으로 기입하세요 (예: seg_13_004 = 13화 4번째 문단). episode는 주어지지 않으면 1로 기입하고, paragraph는 원작 텍스트 내 문단 순번(1부터)입니다."""

V9_INSTRUCTION_NOVEL = prompts._SOURCE_PROVENANCE_INSTRUCTION_NOVEL
ARMS = {"v8": V8_INSTRUCTION_NOVEL, "v9": V9_INSTRUCTION_NOVEL}


@dataclass
class RunResult:
    source: str
    arm: str
    run: int
    ok: bool
    error: str | None = None
    status: str | None = None
    covered_ratio: float | None = None
    head_ratio: float | None = None
    tail_ratio: float | None = None
    scene_count: int = 0
    unlocated: int = 0
    rubric_pass: bool = False


def _raw_head_tail(source: str, scenes: list[dict]) -> tuple[float, float] | None:
    """Unthresholded head/tail: source start -> first located quote, last quote -> end."""
    src = unicodedata.normalize("NFKC", source)
    norm_src, index = coverage.normalize_with_index(src)
    starts, ends = [], []
    for scene in scenes:
        excerpt = unicodedata.normalize("NFKC", coverage.scene_excerpt(scene))
        spans = coverage.locate_excerpt(norm_src, index, excerpt) if excerpt else []
        if spans:
            starts.append(min(s for s, _ in spans))
            ends.append(max(e for _, e in spans))
    if not starts:
        return None
    return min(starts) / len(src), 1 - max(ends) / len(src)


def _prompt(arm: str, source: str, target: str) -> str:
    # The builders read the module constant at call time; swap it only for the build.
    prompts._SOURCE_PROVENANCE_INSTRUCTION_NOVEL = ARMS[arm]
    try:
        return prompts._build_prompt(
            source_text=source, genre_hint="", target_duration=target, custom_instruction="",
            adaptation_mode="animation",
        )
    finally:
        prompts._SOURCE_PROVENANCE_INSTRUCTION_NOVEL = V9_INSTRUCTION_NOVEL


async def _one_run(name: str, source: str, arm: str, run: int, args, api_key: str,
                   out_dir: Path, sem: asyncio.Semaphore) -> RunResult:
    prompt = _prompt(arm, source, args.target)
    async with sem:
        try:
            raw, _usage = await get_llm_provider(args.provider).generate_structured(
                args.model, prompt, prompts.build_story_adaptation_schema(False),
                api_key=api_key, temperature=1.0, max_retries=2,
                meta={"stage": "probe_story_adaptation_excerpt_anchor", "prompt_version": arm},
            )
        except Exception as exc:  # noqa: BLE001
            print(f"  {name} {arm} #{run}: ERROR {exc}")
            return RunResult(source=name, arm=arm, run=run, ok=False, error=str(exc))

    scenes = _to_camel_case_result(raw)["adaptedScenes"]
    report = coverage.evaluate_source_coverage(source, scenes)
    head_tail = _raw_head_tail(source, scenes)
    qa = build_story_adaptation_qa_report(f"probe-{name}-{arm}-{run}", scenes)
    (out_dir / f"{name}.{arm}.{run}.json").write_text(
        json.dumps({"scenes": scenes, "coverage": report.to_dict()}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    result = RunResult(
        source=name, arm=arm, run=run, ok=True, status=report.status,
        covered_ratio=report.covered_ratio,
        head_ratio=head_tail[0] if head_tail else None,
        tail_ratio=head_tail[1] if head_tail else None,
        scene_count=len(scenes), unlocated=report.unlocated_scene_count,
        rubric_pass=bool(qa["overall_pass"]),
    )
    head = f"{result.head_ratio:.0%}" if result.head_ratio is not None else "-"
    print(f"  {name} {arm} #{run}: {report.status} covered={report.covered_ratio:.0%} "
          f"head={head} unlocated={report.unlocated_scene_count}/{len(scenes)}")
    return result


def _summarize(runs: list[RunResult], arm: str) -> dict:
    rs = [r for r in runs if r.arm == arm and r.ok]
    if not rs:
        return {"runs": 0}
    placed = [r for r in rs if r.head_ratio is not None]
    return {
        "runs": len(rs),
        "errors": sum(1 for r in runs if r.arm == arm and not r.ok),
        "partial_rate": sum(r.status == "partial" for r in rs) / len(rs),
        "unverified_rate": sum(r.status == "unverified" for r in rs) / len(rs),
        "head_gap_rate": sum(r.head_ratio > coverage.HEAD_MAX_RATIO for r in placed) / len(rs),
        "tail_gap_rate": sum(r.tail_ratio > coverage.TAIL_MAX_RATIO for r in placed) / len(rs),
        "mean_head_ratio": mean(r.head_ratio for r in placed) if placed else None,
        "unlocated_share": sum(r.unlocated for r in rs) / max(1, sum(r.scene_count for r in rs)),
        "rubric_pass_rate": sum(r.rubric_pass for r in rs) / len(rs),
        "mean_scenes": mean(r.scene_count for r in rs),
    }


async def main() -> int:
    settings = get_settings()
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--sources", nargs="+", required=True, help="Source .txt files")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--target", default="30", help="target_duration (default: 30, as in prod)")
    parser.add_argument("--provider", default=settings.story_adaptation_llm_provider)
    parser.add_argument("--model", default=settings.story_adaptation_llm_model)
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--threshold", type=float, default=0.10)
    parser.add_argument("--out", default="probe_excerpt_anchor")
    args = parser.parse_args()

    api_key = os.environ.get(f"{args.provider.upper()}_API_KEY") or getattr(
        settings, f"{args.provider}_api_key", None)
    if not api_key:
        print(f"no API key for provider {args.provider}")
        return 2

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    sources = {Path(p).stem: Path(p).read_text(encoding="utf-8") for p in args.sources}
    sem = asyncio.Semaphore(args.concurrency)
    print(f"{len(sources)} sources x {len(ARMS)} arms x {args.runs} runs on {args.provider}/{args.model}")

    runs = await asyncio.gather(*(
        _one_run(name, text, arm, run, args, api_key, out_dir, sem)
        for name, text in sources.items() for arm in ARMS for run in range(1, args.runs + 1)
    ))

    summary = {arm: _summarize(runs, arm) for arm in ARMS}
    a, b = summary["v8"], summary["v9"]
    verdict = None
    if a.get("runs") and b.get("runs"):
        verdict = {
            "head_gap_falls": b["head_gap_rate"] < a["head_gap_rate"],
            "tail_gap_not_worse": b["tail_gap_rate"] <= a["tail_gap_rate"] + args.threshold,
            "unlocated_not_worse": b["unlocated_share"] <= a["unlocated_share"] + args.threshold,
            "rubric_within": b["rubric_pass_rate"] >= a["rubric_pass_rate"] - args.threshold,
        }
        verdict["pass"] = all(verdict.values())

    per_source = {
        name: {arm: [r.head_ratio for r in runs if r.source == name and r.arm == arm and r.ok]
               for arm in ARMS}
        for name in sources
    }
    (out_dir / "results.json").write_text(json.dumps(
        {"summary": summary, "verdict": verdict, "head_ratio_by_source": per_source,
         "runs": [asdict(r) for r in runs]}, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\nper source head ratio (v8 | v9):")
    for name, arms in per_source.items():
        fmt = lambda xs: " ".join(f"{x:.0%}" if x is not None else "-" for x in xs)  # noqa: E731
        print(f"  {name:10} {fmt(arms['v8']):>16} | {fmt(arms['v9'])}")
    print("\nsummary:")
    for arm, s in summary.items():
        print(f"  {arm}: " + ", ".join(
            f"{k}={v:.2f}" if isinstance(v, float) else f"{k}={v}" for k, v in s.items()))
    print(f"\nverdict: {verdict}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(asyncio.run(main()))

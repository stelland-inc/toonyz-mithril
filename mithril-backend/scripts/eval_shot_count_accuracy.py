"""Eval pass for #667/#668 shot_count accuracy (multi-shot clips), text-only.

`shotCount` (stage 05 StoryAdaptation) is pure LLM judgment — no code-side
signal validates it (see #667 discussion). This is unmeasured before the flag
(`multi_shot_clips_enabled`) goes on for real traffic. Two questions:

  Precision: of the clips the model tagged shotCount=2, how many does an
  independent judge agree genuinely contain a framing change worth a cut?
  Recall (sampled): of a sample of shotCount=1 clips (biased toward
  longer/action-heavy ones, the plausible false negatives), how many does the
  judge think should have been 2?

Judge is an independent Gemini call — same class of tool as
`app/core/character_similarity.py` / `scripts/probe_sheet_ab.py`'s identity
judge: not authoritative, but a cheap first read before a human passes over
the flagged set.

Usage:
    python -m scripts.eval_shot_count_accuracy --fixture path/to/adapted_scenes.json
    python -m scripts.eval_shot_count_accuracy --project-id abc123

Fixture format: JSON list of scenes, each `{"clips": [...]}` with clips shaped
like the persisted AdaptedClip (camelCase: action, dialogue, emotionalBeat,
movementSpeed, estimatedDurationSeconds, shotCount).
"""

import argparse
import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from app.providers.llm import get_llm_provider

JUDGE_MODEL = "gemini-3.5-flash-lite"
MAX_CONCURRENCY = 5

_JUDGE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "verdict": {"type": "BOOLEAN"},
        "confidence": {"type": "STRING", "enum": ["high", "medium", "low"]},
        "reason": {"type": "STRING"},
    },
    "required": ["verdict", "confidence", "reason"],
}

_PRECISION_PROMPT = """당신은 숏폼 애니메이션 편집 감독입니다. 아래 클립은 stage 05에서 shot_count=2
(클립 내 프레이밍 전환, 컷 하나)로 태깅되었습니다. 이 판단이 타당한지 검토하세요.

클립 정보:
- action: {action}
- dialogue: {dialogue}
- emotionalBeat: {emotional_beat}
- movementSpeed: {movement_speed}
- estimatedDurationSeconds: {duration}

질문: 이 클립 안에 실제로 별개의 프레이밍(구도)을 가진 두 개의 뚜렷한 순간이 있어서, 컷 하나로 나눌 만한
근거가 있습니까? 단일 연속 동작을 인위적으로 둘로 쪼갠 것이라면 verdict는 false입니다.

verdict(bool), confidence(high/medium/low), reason(한 문장)을 JSON으로 출력하세요."""

_RECALL_PROMPT = """당신은 숏폼 애니메이션 편집 감독입니다. 아래 클립은 stage 05에서 shot_count=1
(단일 연속 샷)로 남겨졌습니다. 이 판단이 타당한지 검토하세요.

클립 정보:
- action: {action}
- dialogue: {dialogue}
- emotionalBeat: {emotional_beat}
- movementSpeed: {movement_speed}
- estimatedDurationSeconds: {duration}

질문: 이 클립 안에 실제로 프레이밍이 전환될 만한 두 개의 뚜렷한 순간이 있어서, shot_count=2로 태깅됐어야
합니까? (즉 모델이 놓친 케이스입니까?)

verdict(bool, true=놓쳤음/2였어야 함), confidence(high/medium/low), reason(한 문장)을 JSON으로 출력하세요."""


def _flatten_clips(scenes: list[dict]) -> list[dict]:
    clips = []
    for scene in scenes:
        for clip in scene.get("clips") or []:
            clips.append(clip)
    return clips


def _fmt(clip: dict, prompt_template: str) -> str:
    return prompt_template.format(
        action=clip.get("action") or "(none)",
        dialogue=clip.get("dialogue") or "(none)",
        emotional_beat=clip.get("emotionalBeat") or "(none)",
        movement_speed=clip.get("movementSpeed") or "(unknown)",
        duration=clip.get("estimatedDurationSeconds") or "(unknown)",
    )


def _recall_candidates(clips: list[dict], limit: int) -> list[dict]:
    """Bias the shotCount=1 sample toward clips most likely to be false
    negatives: longer duration and faster/more erratic movement first."""
    ones = [c for c in clips if int(c.get("shotCount") or 1) < 2]
    _speed_rank = {"erratic": 0, "run_fast": 1, "walk_slow": 2, "static": 3}
    ones.sort(key=lambda c: (
        -(c.get("estimatedDurationSeconds") or 0),
        _speed_rank.get(c.get("movementSpeed"), 4),
    ))
    return ones[:limit]


async def _judge(provider, model: str, api_key: str, sem: asyncio.Semaphore, clip: dict, prompt_template: str) -> dict:
    async with sem:
        try:
            result, _usage = await provider.generate_structured(
                model, _fmt(clip, prompt_template), _JUDGE_SCHEMA,
                api_key=api_key, max_retries=2,
                meta={"stage": "shot_count_eval"},
            )
            return result
        except Exception as exc:  # noqa: BLE001
            return {"verdict": None, "confidence": "low", "reason": f"judge error: {exc}"}


async def run_eval(scenes: list[dict], api_key: str, recall_sample_size: int = 20) -> dict:
    clips = _flatten_clips(scenes)
    twos = [c for c in clips if int(c.get("shotCount") or 1) >= 2]
    recall_sample = _recall_candidates(clips, recall_sample_size)

    provider = get_llm_provider("gemini")
    sem = asyncio.Semaphore(MAX_CONCURRENCY)

    precision_results = await asyncio.gather(
        *(_judge(provider, JUDGE_MODEL, api_key, sem, c, _PRECISION_PROMPT) for c in twos)
    )
    recall_results = await asyncio.gather(
        *(_judge(provider, JUDGE_MODEL, api_key, sem, c, _RECALL_PROMPT) for c in recall_sample)
    )

    precision_agree = sum(1 for r in precision_results if r.get("verdict") is True)
    precision_total = sum(1 for r in precision_results if r.get("verdict") is not None)
    recall_misses = sum(1 for r in recall_results if r.get("verdict") is True)
    recall_total = sum(1 for r in recall_results if r.get("verdict") is not None)

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_clips": len(clips),
        "shot_count_2_clips": len(twos),
        "precision": {
            "judged": precision_total,
            "agreed_correct": precision_agree,
            "accuracy_pct": round(100 * precision_agree / precision_total, 1) if precision_total else None,
            "records": [
                {"clip_action": c.get("action"), "shot_count": c.get("shotCount"), "judge": r}
                for c, r in zip(twos, precision_results)
            ],
        },
        "recall_sampled": {
            "sample_size": len(recall_sample),
            "judged": recall_total,
            "estimated_misses": recall_misses,
            "estimated_miss_rate_pct": round(100 * recall_misses / recall_total, 1) if recall_total else None,
            "records": [
                {"clip_action": c.get("action"), "shot_count": c.get("shotCount"), "judge": r}
                for c, r in zip(recall_sample, recall_results)
            ],
        },
    }


def _print_summary(report: dict) -> None:
    p = report["precision"]
    r = report["recall_sampled"]
    print(f"Total clips: {report['total_clips']} | shotCount=2 clips: {report['shot_count_2_clips']}")
    print(f"Precision (of shotCount=2, judge agrees): {p['agreed_correct']}/{p['judged']} "
          f"({p['accuracy_pct']}%)" if p["judged"] else "Precision: no shotCount=2 clips to judge")
    print(f"Recall sample (of shotCount=1, judge thinks should've been 2): "
          f"{r['estimated_misses']}/{r['judged']} ({r['estimated_miss_rate_pct']}%)"
          if r["judged"] else "Recall: no shotCount=1 clips sampled")


async def _fetch_adapted_scenes(project_id: str, part_index: int = 0) -> list[dict]:
    """Mirror the doc-lookup fallback in direction_analysis_generation.py:
    part-scoped doc first (current schema), legacy root doc otherwise."""
    from app.services.firestore import get_db

    db = get_db()
    sa_ref = (
        db.collection("projects").document(project_id)
        .collection("storyAdaptation").document("data")
        .collection("parts").document(f"part_{part_index}")
    )
    sa_doc = await sa_ref.get()
    if not sa_doc.exists:
        sa_ref = db.collection("projects").document(project_id).collection("storyAdaptation").document("data")
        sa_doc = await sa_ref.get()
    if not sa_doc.exists:
        return []
    return (sa_doc.to_dict() or {}).get("adaptedScenes", [])


async def _main() -> int:
    parser = argparse.ArgumentParser()
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--fixture", type=str, help="Path to a JSON file: list of scenes with clips")
    src.add_argument("--project-id", type=str, help="Live project ID (fetches adapted scenes from Firestore)")
    parser.add_argument("--recall-sample-size", type=int, default=20)
    parser.add_argument("--out", type=str, default=None)
    args = parser.parse_args()

    from app.config import get_settings
    settings = get_settings()
    api_key = settings.gemini_api_key
    if not api_key:
        print("No GEMINI_API_KEY configured.", file=sys.stderr)
        return 1

    if args.fixture:
        scenes = json.loads(Path(args.fixture).read_text(encoding="utf-8"))
    else:
        scenes = await _fetch_adapted_scenes(args.project_id)

    if not scenes:
        print("No adapted scenes found.", file=sys.stderr)
        return 1

    report = await run_eval(scenes, api_key, args.recall_sample_size)
    _print_summary(report)

    out_path = Path(args.out) if args.out else Path(__file__).parent / "output" / (
        f"shot_count_eval_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.json"
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Report written to {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(_main()))

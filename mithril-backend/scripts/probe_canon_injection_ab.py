"""#829 A/B: does injecting character canon into stage 05 reduce canon violations?

The acceptance criterion for #829 is "the A/B shows a measurable drop in #827's
violation rate". This is that A/B.

    Arm A (control)   global_constraints = ""             -- today's prompt
    Arm B (treatment) global_constraints = the canon block  -- the only delta

Both arms share one provider, model, temperature and source text. `--runs`
generations per arm, because stage 05 runs at temperature 1.0 and a single pair of
generations is mostly noise -- same reason `probe_story_adaptation_ab.py` takes the
flag.

**Why this does not touch Firestore's parts collection.** #829's plan says "run one
part with the gate off and on, keep both outputs", which as written overwrites
`projects/{id}/storyAdaptation/data/parts/*` on the second run and loses the first.
This probe calls `_build_prompt` directly and writes every arm's scenes to disk,
exactly as `probe_story_adaptation_ab.py` does, so both outputs survive by
construction and no production data is written at all. Reads are read-only.

## Two measurements, because injection has two ways to fail

1. **Does it help?** Canon violations per (scene, character) pair, scored by #827's
   judge with #827's rendering, so the number is comparable to the 20.5% baseline.
   **Both arms are scored against the same canon text** -- the delta under test is
   what the *adaptation model* saw, not what the judge saw. Scoring each arm
   against a different canon would measure the judge instead.

2. **Does it hurt?** PRD §20's over-locking warning: injecting canon badly turns
   adaptation into description and takes away the reordering and compression stage
   05 exists to do. Guarded by the shipped deterministic rubric
   (`build_story_adaptation_qa_report`) plus reorder+visualize share, the same two
   guards `probe_story_adaptation_ab.py` uses. A violation drop bought by the model
   transcribing canon instead of adapting is not a win, and without this guard it
   would read as one.

`--judge-control` adds #827's third arm -- the same scenes scored against a
*different* character's canon, relabelled. It roughly doubles judge cost and it is
what makes a low violation rate readable: without it, "few violations" cannot be
distinguished from "the judge cannot detect contradictions in this material". On by
default for the same reason #827 made it non-optional.

    export FIREBASE_SERVICE_ACCOUNT_JSON=... GEMINI_API_KEY=...
    python mithril-backend/scripts/probe_canon_injection_ab.py \
        --series-id this-life --project-id <id> --part-index 0 --dry-run
    python mithril-backend/scripts/probe_canon_injection_ab.py \
        --series-id this-life --project-id <id> --part-index 0 --runs 3

Writes per-run scenes + an aggregate results.json under --out.
"""

import argparse
import asyncio
import json
import statistics
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

from app.config import get_settings  # noqa: E402
from app.core.story_adaptation_qa import build_story_adaptation_qa_report  # noqa: E402
from app.prompts.character_canon import _build_canon_constraints_line  # noqa: E402
from app.prompts.story_adaptation import (  # noqa: E402
    _build_prompt,
    build_story_adaptation_schema,
)
from app.providers.llm import get_llm_provider  # noqa: E402
from app.services.firestore import get_db  # noqa: E402
from app.workers.handlers import character_canon as cc  # noqa: E402
from app.workers.handlers.character_canon import (  # noqa: E402
    _load_masters,
    _load_overrides,
    load_character_canon,
    select_canon_for_text,
)
from app.workers.handlers.story_adaptation_generation import (  # noqa: E402
    _to_camel_case_result,
)
from scripts.probe_canon_violation import (  # noqa: E402
    CATEGORIES,
    OTHER_CATEGORY,
    _canon_fact_count,
    _control_donor,
    _glossary_token_names,
    _match_canon,
    _structured_canon,
    render_canon,
    render_scene,
    score_pair,
)

MAX_GENERATION_CONCURRENCY = 2


@dataclass
class PairScore:
    """One (scene, character) pair from one generated arm."""

    arm: str
    run: int
    scene_index: int
    scene_title: str
    character_id: str
    character_name: str
    violations: list[dict] = field(default_factory=list)
    control_violations: list[dict] = field(default_factory=list)
    reasoning: str = ""

    def categories(self, which: str = "actual") -> set[str]:
        source = self.violations if which == "actual" else self.control_violations
        return {
            v.get("category") if v.get("category") in CATEGORIES else OTHER_CATEGORY
            for v in source
        }


@dataclass
class ArmRun:
    arm: str
    run: int
    ok: bool
    error: str | None = None
    scenes: list[dict] = field(default_factory=list)
    rubric_pass: bool = False
    rubric_failed_items: list[str] = field(default_factory=list)
    reorder_visualize_share: float = 0.0


def _reorder_visualize_share(scenes: list[dict]) -> float:
    if not scenes:
        return 0.0
    hits = sum(
        1 for s in scenes if (s.get("adaptationAction") or "keep") in ("reorder", "visualize")
    )
    return hits / len(scenes)


async def _load_part_text(db, project_id: str, part_index: int) -> str:
    """The StorySplitter part stage 05 would have been given.

    `projects/{id}/storySplits/data.parts[]`, mirroring
    `services/firestore/storySplitter.ts:6`. This has to be the *stored* part rather
    than a pasted file: it is post-IdConverter, so it carries the glossary tokens
    `select_canon_for_text` needs to cap the block -- a hand-written source would
    silently select nothing and turn the treatment arm back into the control.
    """
    snapshot = (
        await db.collection("projects")
        .document(project_id)
        .collection("storySplits")
        .document("data")
        .get()
    )
    if not snapshot.exists:
        return ""
    parts = (snapshot.to_dict() or {}).get("parts") or []
    if part_index >= len(parts):
        return ""
    part = parts[part_index]
    return str((part or {}).get("text") or "") if isinstance(part, dict) else str(part or "")


async def _one_generation(
    arm: str,
    run: int,
    source_text: str,
    canon_line: str,
    provider_name: str,
    model: str,
    api_key: str,
    target_duration: str,
    adaptation_mode: str,
    out_dir: Path,
    sem: asyncio.Semaphore,
) -> ArmRun:
    prompt = _build_prompt(
        source_text=source_text,
        genre_hint="",
        target_duration=target_duration,
        custom_instruction="",
        adaptation_mode=adaptation_mode,
        # The ONLY difference between the arms. Everything else is byte-identical,
        # including the schema -- unlike #677's A/B, this treatment adds no fields.
        global_constraints=canon_line,
    )
    schema = build_story_adaptation_schema(False)

    async with sem:
        try:
            provider = get_llm_provider(provider_name)
            raw, _usage = await provider.generate_structured(
                model, prompt, schema, api_key=api_key, temperature=1.0, max_retries=2,
                meta={"stage": "probe_canon_injection_ab"},
            )
        except Exception as exc:  # noqa: BLE001 - one bad run must not kill the probe
            return ArmRun(arm=arm, run=run, ok=False, error=str(exc))

    result = _to_camel_case_result(raw)
    scenes = result.get("adaptedScenes") or []
    report = build_story_adaptation_qa_report(f"probe-canon-{arm}-{run}", scenes)
    (out_dir / f"adaptation.{arm}.{run}.json").write_text(
        json.dumps({"result": result, "qa_report": report}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return ArmRun(
        arm=arm,
        run=run,
        ok=True,
        scenes=scenes,
        rubric_pass=bool(report["overall_pass"]),
        rubric_failed_items=[i["item"] for i in report["items"] if i["status"] == "fail"],
        reorder_visualize_share=_reorder_visualize_share(scenes),
    )


def _violation_rate(scores: list[PairScore], which: str = "actual") -> float:
    if not scores:
        return 0.0
    return sum(1 for s in scores if s.categories(which)) / len(scores)


async def main(args: argparse.Namespace) -> int:
    settings = get_settings()
    provider_id = args.provider or settings.story_adaptation_llm_provider
    model = args.model or settings.story_adaptation_llm_model
    api_key = {
        "gemini": settings.gemini_api_key,
        "openai": settings.openai_api_key,
        "anthropic": settings.anthropic_api_key,
    }[provider_id]

    # Read-only probe. The gate stays OFF on disk; flipped in-process so the loader
    # behaves the way it will in the worker once someone enables it.
    cc.settings.character_canon_enabled = True

    db = get_db()
    source_text = await _load_part_text(db, args.project_id, args.part_index)
    if not source_text:
        print(f"No stored part {args.part_index} for project {args.project_id}.")
        return 1

    canon = await load_character_canon(args.series_id, args.project_id, "[AB]")
    if not canon:
        print(f"No canon for series '{args.series_id}' -- nothing to inject.")
        return 1

    selected = select_canon_for_text(canon, source_text, "[AB]")
    canon_line = _build_canon_constraints_line(selected)
    if not canon_line:
        print(
            "The canon block renders empty for this part -- no character named in its\n"
            "text resolves to a master. The treatment arm would be byte-identical to\n"
            "the control, so there is nothing to measure. Pick another part."
        )
        return 1

    # Scoring canon, built the #827 way and deliberately NOT reusing the injection
    # payload: the judge must see the full record (appearance included) so this
    # probe's rate stays comparable to #827's 20.5% baseline. The treatment changes
    # what the *adaptation model* is told, not what the judge checks against.
    masters = await _load_masters(args.series_id)
    overrides = await _load_overrides(args.series_id, args.project_id, masters)
    canon_by_id = {
        str(m.get("id")): _structured_canon(m, overrides.get(str(m.get("id"))))
        for m in masters
        if isinstance(m, dict) and m.get("id")
    }
    for entry in canon_by_id.values():
        entry["factCount"] = _canon_fact_count(entry)
    token_names = await _glossary_token_names(db, args.project_id)

    print(f"series '{args.series_id}', project {args.project_id}, part {args.part_index}")
    print(f"  source text: {len(source_text)} chars")
    print(f"  canon block: {len(canon_line)} chars (~{len(canon_line) // 2} tokens), "
          f"{len(selected)} character(s): "
          f"{', '.join(e.get('characterName', '?') for e in selected)}")
    print(f"  {args.runs} run(s) x 2 arms, judge control {'ON' if args.judge_control else 'OFF'}")

    if args.dry_run:
        print("\nDRY RUN -- no generations, no judge calls.\n")
        print("=" * 72)
        print("TREATMENT-ARM CANON BLOCK (the only delta between arms)")
        print("=" * 72)
        print(canon_line.lstrip("\n"))
        print(
            "\nCheck before spending calls: every character here is named in this part,\n"
            "the facts are capability/status rather than appearance, and the block reads\n"
            "as a prohibition list rather than a script."
        )
        return 0

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    sem = asyncio.Semaphore(MAX_GENERATION_CONCURRENCY)

    print(f"\nGenerating {args.runs * 2} adaptations with {provider_id}/{model}...")
    runs = await asyncio.gather(*[
        _one_generation(
            arm, run, source_text, canon_line if arm == "treatment" else "",
            provider_id, model, api_key, args.target_duration, args.mode, out_dir, sem,
        )
        for arm in ("control", "treatment")
        for run in range(args.runs)
    ])
    ok_runs = [r for r in runs if r.ok]
    for bad in (r for r in runs if not r.ok):
        print(f"  ! {bad.arm} run {bad.run}: {bad.error}")
    if not ok_runs:
        print("Every generation failed -- no result.")
        return 1

    # Build the (scene, character) pairs, then score them.
    pending: list[PairScore] = []
    for run in ok_runs:
        for scene_index, scene in enumerate(run.scenes):
            if not isinstance(scene, dict) or not scene.get("clips"):
                continue
            featured = scene.get("charactersFeatured") or scene.get("characters_featured") or []
            seen: set[str] = set()
            for raw in featured:
                entry, _reason = _match_canon(str(raw), canon_by_id, token_names)
                if entry is None or entry["characterId"] in seen:
                    continue
                if entry["factCount"] < args.min_facts:
                    continue
                seen.add(entry["characterId"])
                pending.append(PairScore(
                    arm=run.arm, run=run.run, scene_index=scene_index,
                    scene_title=scene.get("sceneTitle") or "",
                    character_id=entry["characterId"],
                    character_name=entry["characterName"],
                ))

    if not pending:
        print("No scored pair survived matching -- check the glossary join.")
        return 1

    print(f"Scoring {len(pending)} (scene, character) pair(s)...")
    judge_sem = asyncio.Semaphore(args.concurrency)
    scene_by_run = {(r.arm, r.run): r.scenes for r in ok_runs}
    import random

    rng = random.Random(args.seed)

    async def score_one(pair: PairScore) -> PairScore | None:
        async with judge_sem:
            scene = scene_by_run[(pair.arm, pair.run)][pair.scene_index]
            entry = canon_by_id[pair.character_id]
            scene_text = render_scene(scene, pair.character_name)
            try:
                pair.violations, pair.reasoning = await score_pair(
                    get_llm_provider(provider_id), model, api_key,
                    render_canon(entry, pair.character_name), scene_text, pair.character_name,
                )
                if args.judge_control:
                    donor = _control_donor(
                        entry, {pair.character_id}, list(canon_by_id.values()), rng
                    )
                    if donor is not None:
                        control_text = render_canon(donor, pair.character_name)
                        if donor["characterName"]:
                            control_text = control_text.replace(
                                donor["characterName"], pair.character_name
                            )
                        pair.control_violations, _ = await score_pair(
                            get_llm_provider(provider_id), model, api_key,
                            control_text, scene_text, pair.character_name,
                        )
            except Exception as exc:  # noqa: BLE001
                print(f"  ! {pair.arm}/{pair.run} scene {pair.scene_index}: {exc}")
                return None
            return pair

    scored = [p for p in await asyncio.gather(*(score_one(p) for p in pending)) if p]
    control_pairs = [p for p in scored if p.arm == "control"]
    treatment_pairs = [p for p in scored if p.arm == "treatment"]

    def _arm_summary(arm_runs: list[ArmRun], pairs: list[PairScore]) -> dict:
        return {
            "generations": len(arm_runs),
            "pairsScored": len(pairs),
            "violationRate": _violation_rate(pairs),
            "perCategory": {
                category: sum(1 for p in pairs if category in p.categories())
                for category in (*CATEGORIES, OTHER_CATEGORY)
            },
            "rubricPassRate": (
                sum(1 for r in arm_runs if r.rubric_pass) / len(arm_runs) if arm_runs else 0.0
            ),
            "meanReorderVisualizeShare": (
                statistics.fmean(r.reorder_visualize_share for r in arm_runs) if arm_runs else 0.0
            ),
            "meanSceneCount": (
                statistics.fmean(len(r.scenes) for r in arm_runs) if arm_runs else 0.0
            ),
            "rubricFailedItems": sorted(
                {i for r in arm_runs for i in r.rubric_failed_items}
            ),
        }

    control_summary = _arm_summary([r for r in ok_runs if r.arm == "control"], control_pairs)
    treatment_summary = _arm_summary([r for r in ok_runs if r.arm == "treatment"], treatment_pairs)

    drop = control_summary["violationRate"] - treatment_summary["violationRate"]
    rubric_drop = control_summary["rubricPassRate"] - treatment_summary["rubricPassRate"]
    share_drop = (
        control_summary["meanReorderVisualizeShare"]
        - treatment_summary["meanReorderVisualizeShare"]
    )
    judge_control_rate = _violation_rate(scored, "control") if args.judge_control else None

    verdict, notes = _verdict(
        drop, rubric_drop, share_drop, judge_control_rate, args.threshold, len(scored)
    )

    print("\n" + "=" * 72)
    for label, summary in (("control (no canon)", control_summary),
                           ("treatment (canon)", treatment_summary)):
        print(f"\n{label}:")
        print(f"  violation rate           {summary['violationRate']:.1%} "
              f"over {summary['pairsScored']} pair(s)")
        print(f"  rubric pass rate         {summary['rubricPassRate']:.1%}")
        print(f"  reorder+visualize share  {summary['meanReorderVisualizeShare']:.1%}")
        print(f"  mean scenes              {summary['meanSceneCount']:.1f}")
        if summary["rubricFailedItems"]:
            print(f"  rubric failures          {', '.join(summary['rubricFailedItems'])}")
    if judge_control_rate is not None:
        print(f"\njudge control arm (wrong character's canon): {judge_control_rate:.1%}")
    print(f"\nviolation rate drop: {drop:+.1%}")
    print(f"\nVERDICT: {verdict}")
    for note in notes:
        print(f"  {note}")

    artefact = {
        "seriesId": args.series_id,
        "projectId": args.project_id,
        "partIndex": args.part_index,
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "provider": provider_id,
        "model": model,
        "runsPerArm": args.runs,
        "canonBlockChars": len(canon_line),
        "canonCharacters": [e.get("characterName") for e in selected],
        "control": control_summary,
        "treatment": treatment_summary,
        "violationRateDrop": drop,
        "judgeControlRate": judge_control_rate,
        "verdict": verdict,
        "verdictNotes": notes,
        "pairs": [
            {
                "arm": p.arm, "run": p.run, "sceneIndex": p.scene_index,
                "sceneTitle": p.scene_title, "characterId": p.character_id,
                "characterName": p.character_name, "violations": p.violations,
                "controlViolations": p.control_violations, "reasoning": p.reasoning,
            }
            for p in scored
        ],
    }
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = out_dir / f"canon_injection_ab_{args.series_id}_{stamp}.json"
    path.write_text(json.dumps(artefact, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nWrote {path}")
    return 0


def _verdict(
    drop: float,
    rubric_drop: float,
    share_drop: float,
    judge_control_rate: float | None,
    threshold: float,
    pairs: int,
) -> tuple[str, list[str]]:
    """GO needs both halves: violations down *and* adaptation quality intact.

    Ordered so the unreadable cases are caught before the number is interpreted --
    a judge that cannot detect contradictions makes every rate below it meaningless,
    the same guard #827's `_verdict` applies.
    """
    if judge_control_rate is not None and judge_control_rate < 0.30:
        return "UNREADABLE", [
            f"Judge control arm fired on only {judge_control_rate:.1%} of pairs.",
            "Deliberately wrong canon did not produce violations, so the judge cannot",
            "detect contradictions in this material and neither arm's rate is evidence.",
        ]
    if pairs < 20:
        return "UNDERPOWERED", [
            f"Only {pairs} pair(s) scored. Raise --runs, or pick a part with more",
            "characters carrying canon, before reading the drop as a result.",
        ]
    if rubric_drop > threshold or share_drop > threshold:
        return "NO-GO (over-locking)", [
            f"Rubric pass rate fell {rubric_drop:+.1%} and reorder+visualize share "
            f"{share_drop:+.1%}.",
            "PRD §20's failure mode: the block is being transcribed rather than obeyed,",
            "and any violation drop was bought by giving up the adaptation itself.",
        ]
    if drop <= 0:
        return "NO-GO", [
            f"Violation rate did not fall ({drop:+.1%}).",
            "Canon reached the prompt and changed nothing. The fix is payload or",
            "placement, not more canon infrastructure -- see #829's payload notes.",
        ]
    if drop < threshold:
        return "INCONCLUSIVE", [
            f"Violation rate fell {drop:+.1%}, below the {threshold:.0%} threshold.",
            "Directionally right, too small to call at this n.",
        ]
    return "GO", [
        f"Violation rate fell {drop:+.1%} with adaptation quality intact",
        f"(rubric {rubric_drop:+.1%}, reorder+visualize {share_drop:+.1%}).",
    ]


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--series-id", required=True)
    parser.add_argument("--project-id", required=True, help="the project holding the stored part")
    parser.add_argument("--part-index", type=int, default=0)
    parser.add_argument("--runs", type=int, default=3, help="generations per arm")
    parser.add_argument("--threshold", type=float, default=0.10)
    parser.add_argument("--min-facts", type=int, default=2)
    parser.add_argument("--target-duration", default="5분")
    parser.add_argument("--mode", default="animation", choices=["animation", "trailer"])
    parser.add_argument("--provider", default=None)
    parser.add_argument("--model", default=None)
    parser.add_argument("--out", default="./canon_injection_ab_probe")
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument(
        "--no-judge-control", dest="judge_control", action="store_false",
        help="skip #827's wrong-canon arm (halves judge cost, makes a low rate unreadable)",
    )
    parser.add_argument("--dry-run", action="store_true")
    parser.set_defaults(judge_control=True)
    return parser.parse_args()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main(_parse_args())))

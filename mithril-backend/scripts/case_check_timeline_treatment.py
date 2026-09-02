"""#836 step 3, downgraded from an A/B to a case check -- and the downgrade is the finding.

The issue asks for an A/B of the timeline treatments through
`probe_canon_violation.py`, on the rule that the choice between A/B/C/D is settled
by numbers rather than argument. Step 1 (`probe_timeline_variant_scope.py`) ran
first, as the issue requires, and returned:

    multi-variant glossary characters:        5/35
    timeline-marked fixedAttributes:          12/76 (16%)
    scenes referencing non-primary variant:   2/20

**Two scenes.** #827 needed 39 (scene, character) pairs to surface 8 violations. A
paired violation-rate comparison over 2 scenes is not underpowered, it is
undefined: any rate it prints is one of {0%, 50%, 100%} and means nothing. Building
the third arm into `probe_canon_violation.py` -- token threading, a treated
`PairResult`, paired rates -- would have produced a number-shaped object with no
number in it. So this script deliberately does something smaller and says so in its
own output.

**What it does instead.** It finds every (scene, character) pair where a scene names
a *non-primary* variant of a multi-variant character -- the exact population where
the treatment can act -- and scores each one twice with #827's judge:

    untreated   canon rendered as it is today (`render_canon(canon, name)`)
    treated     the same canon + #836's A+C (`render_canon(canon, name, variant)`)

Both arms go through the *same* renderer, differing only by the treatment
argument, so nothing here measures formatting. The output is a per-case diff of
what the judge said, not a rate. That answers #836's real acceptance question --
does A+C stop the wrong-timeline facts from reading as unconditional on the scenes
where they apply -- as an existence proof, and it does not dress n=2 up as
evidence of an effect size.

**Read the result as a case check.** Two cases clearing is a reason to keep a
treatment that is already provably a no-op everywhere else. It is not a measured
violation-rate improvement, and #836 should not be closed claiming one. If a
second series with canon ever lands, the population grows and this becomes worth
running as a real A/B -- `render_canon`'s `timeline_variant` parameter is the hook.

    export FIREBASE_SERVICE_ACCOUNT_JSON=...
    python mithril-backend/scripts/case_check_timeline_treatment.py --series-id this-life --dry-run
    python mithril-backend/scripts/case_check_timeline_treatment.py --series-id this-life

Read-only against Firestore. Writes one JSON artefact per run.
"""

import argparse
import asyncio
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

# Same guard as the sibling probes: canon and scene text are Korean, and a Windows
# console defaults to cp1252.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

from app.config import get_settings  # noqa: E402
from app.providers.llm import get_llm_provider  # noqa: E402
from app.services.firestore import get_db  # noqa: E402
from app.workers.handlers import character_canon  # noqa: E402
from app.workers.handlers.character_canon import (  # noqa: E402
    _load_glossary_tokens,
    _load_masters,
    _load_overrides,
)
from scripts.probe_canon_violation import (  # noqa: E402
    _canon_fact_count,
    _fetch_scenes,
    _match_canon,
    _projects_for_series,
    _structured_canon,
    render_canon,
    render_scene,
    score_pair,
)


def _primary_tokens(
    glossary_tokens: dict[str, dict], all_featured: list[list[str]]
) -> tuple[dict[str, str], set[str]]:
    """(name -> its most-used token, the set of multi-variant names).

    "Primary" is empirical, not declared: the variant a character's scenes use most
    is the one the canon row implicitly describes, and every other variant is a
    timeline the master does not distinguish. Ties break on the token string so two
    runs over the same data agree. Same definition as
    `probe_timeline_variant_scope.py` -- if these two ever disagree, the scope count
    and the case population stop describing the same thing.
    """
    tokens_by_name: dict[str, list[str]] = {}
    for token, info in glossary_tokens.items():
        tokens_by_name.setdefault(info["name"], []).append(token)
    multi_variant = {name for name, tokens in tokens_by_name.items() if len(tokens) > 1}

    usage: Counter = Counter()
    for featured in all_featured:
        for raw in featured:
            info = glossary_tokens.get(str(raw or "").strip())
            if info and info["name"] in multi_variant:
                usage[str(raw).strip()] += 1

    primary = {
        name: max(tokens_by_name[name], key=lambda t: (usage[t], t)) for name in multi_variant
    }
    return primary, multi_variant


async def _collect_cases(db, series_id: str, override_project_id: str | None) -> list[dict]:
    """Every (scene, non-primary variant token) pair across the series."""
    masters = await _load_masters(series_id)
    if not masters:
        return []

    cases: list[dict] = []
    for project_id in await _projects_for_series(db, series_id):
        glossary_tokens = await _load_glossary_tokens(project_id)
        if not glossary_tokens:
            continue

        overrides = await _load_overrides(series_id, override_project_id or project_id, masters)
        canon_by_id = {
            str(m.get("id")): _structured_canon(m, overrides.get(str(m.get("id"))))
            for m in masters
            if isinstance(m, dict) and m.get("id")
        }
        for canon in canon_by_id.values():
            canon["factCount"] = _canon_fact_count(canon)
        token_names = {token: info["name"] for token, info in glossary_tokens.items()}

        parts = await _fetch_scenes(db, project_id)
        all_featured = [
            scene.get("charactersFeatured") or scene.get("characters_featured") or []
            for _part_index, scenes in parts
            for scene in scenes
            if isinstance(scene, dict)
        ]
        primary, multi_variant = _primary_tokens(glossary_tokens, all_featured)

        for part_index, scenes in parts:
            for scene_index, scene in enumerate(scenes):
                if not isinstance(scene, dict) or not scene.get("clips"):
                    continue
                featured = scene.get("charactersFeatured") or scene.get("characters_featured") or []
                for raw in featured:
                    token = str(raw or "").strip()
                    info = glossary_tokens.get(token)
                    if not info or info["name"] not in multi_variant:
                        continue
                    if token == primary[info["name"]]:
                        continue
                    canon, reason = _match_canon(token, canon_by_id, token_names)
                    if canon is None:
                        print(f"  ! {token} in scene {scene_index} did not resolve ({reason})")
                        continue
                    cases.append({
                        "project_id": project_id,
                        "part_index": part_index,
                        "scene_index": scene_index,
                        "scene": scene,
                        "token": token,
                        "variant": info,
                        "primary_token": primary[info["name"]],
                        "canon": canon,
                        "display_name": canon["characterName"] or info["name"],
                        "match_reason": reason,
                    })
    return cases


def _summarise(violations: list[dict]) -> str:
    if not violations:
        return "none"
    return "; ".join(
        f"{v.get('category', '?')}: {(v.get('canonFact') or '').strip()[:70]}" for v in violations
    )


async def main(args: argparse.Namespace) -> int:
    settings = get_settings()
    provider_id = args.provider or settings.story_adaptation_llm_provider
    model = args.model or settings.story_adaptation_llm_model

    # Read-only: the gate stays OFF on disk, flipped in-process only so the shared
    # loader helpers behave the way they will in the worker.
    character_canon.settings.character_canon_enabled = True

    db = get_db()
    cases = await _collect_cases(db, args.series_id, args.override_project_id)
    if not cases:
        print(
            f"No scene in series '{args.series_id}' names a non-primary variant.\n"
            "#836 is a no-op on this series: every scene names the one variant its\n"
            "character's canon row already describes. Nothing to check, and #829's\n"
            "injection does not need to wait on this issue."
        )
        return 0

    print(f"series '{args.series_id}': {len(cases)} non-primary-variant case(s)\n")
    for case in cases:
        print(
            f"  {case['token']} (primary is {case['primary_token']}) "
            f"-> {case['canon']['characterId']} / {case['display_name']}, "
            f"project {case['project_id']} part {case['part_index']} scene {case['scene_index']}"
        )

    if args.dry_run:
        first = cases[0]
        name = first["display_name"]
        print(f"\nDRY RUN -- would score {len(cases)} case(s) x 2 arms, no judge calls made.\n")
        print("=" * 72)
        print(f"SCENE (project {first['project_id']} part {first['part_index']} scene {first['scene_index']})")
        print("=" * 72)
        print(render_scene(first["scene"], name))
        print("\n" + "=" * 72)
        print(f"UNTREATED CANON for {name}")
        print("=" * 72)
        print(render_canon(first["canon"], name))
        print("\n" + "=" * 72)
        print(f"TREATED CANON (A+C, variant {first['token']})")
        print("=" * 72)
        print(render_canon(first["canon"], name, first["variant"]))
        print(
            "\nCheck before spending calls: the two blocks differ ONLY by the scene-time"
            "\ncontext line and the [marker] prefixes. If anything else moved, the arms"
            "\nare measuring formatting and the result is void."
        )
        return 0

    provider = get_llm_provider(provider_id)
    api_key = {
        "gemini": settings.gemini_api_key,
        "openai": settings.openai_api_key,
        "anthropic": settings.anthropic_api_key,
    }[provider_id]
    print(f"\nScoring {len(cases)} case(s) x 2 arms with {provider_id}/{model}...\n")

    sem = asyncio.Semaphore(args.concurrency)

    async def run_one(case: dict) -> dict | None:
        async with sem:
            name = case["display_name"]
            scene_text = render_scene(case["scene"], name)
            untreated_text = render_canon(case["canon"], name)
            treated_text = render_canon(case["canon"], name, case["variant"])
            if untreated_text == treated_text:
                # Not an error: a multi-variant token whose description is empty and
                # whose facts carry no marker has nothing for A or C to add. Worth
                # printing, because scoring it twice would spend calls to compare a
                # string with itself and quietly pad the "no change" column.
                print(f"  = {case['token']}: treatment is a no-op on this canon, skipping")
                return None
            try:
                untreated_v, untreated_r = await score_pair(
                    provider, model, api_key, untreated_text, scene_text, name
                )
                treated_v, treated_r = await score_pair(
                    provider, model, api_key, treated_text, scene_text, name
                )
            except Exception as exc:  # noqa: BLE001 - one bad case must not kill the run
                print(f"  ! {case['token']}: {exc}")
                return None
            return {
                "projectId": case["project_id"],
                "partIndex": case["part_index"],
                "sceneIndex": case["scene_index"],
                "sceneTitle": case["scene"].get("sceneTitle") or case["scene"].get("scene_title") or "",
                "token": case["token"],
                "primaryToken": case["primary_token"],
                "characterId": case["canon"]["characterId"],
                "characterName": name,
                "variantDescription": case["variant"].get("description", ""),
                "untreatedCanon": untreated_text,
                "treatedCanon": treated_text,
                "untreatedViolations": untreated_v,
                "treatedViolations": treated_v,
                "untreatedReasoning": untreated_r,
                "treatedReasoning": treated_r,
            }

    outcomes = await asyncio.gather(*(run_one(c) for c in cases))
    results = [r for r in outcomes if r is not None]
    if not results:
        print("No case produced a scored pair -- no result.")
        return 1

    cleared = 0
    introduced = 0
    print("\n" + "=" * 72)
    for result in results:
        before = len(result["untreatedViolations"])
        after = len(result["treatedViolations"])
        if before and not after:
            cleared += 1
        if after > before:
            introduced += 1
        print(f"\n{result['token']} -- {result['characterName']} "
              f"(scene {result['sceneIndex']}, part {result['partIndex']})")
        print(f"  scene-time context: {result['variantDescription'] or '(none)'}")
        print(f"  untreated: {before} violation(s) -- {_summarise(result['untreatedViolations'])}")
        print(f"  treated:   {after} violation(s) -- {_summarise(result['treatedViolations'])}")

    print("\n" + "=" * 72)
    print(f"{len(results)} case(s) scored. {cleared} cleared by the treatment, "
          f"{introduced} made worse.")
    print(
        "\nThis is a CASE CHECK, not a rate. n is too small for a violation-rate\n"
        "comparison (step 1 found 2/20 scenes affected), and no percentage computed\n"
        "from it should be quoted. It shows whether A+C acts in the right direction\n"
        "on the scenes where it can act at all."
    )

    artefact = {
        "seriesId": args.series_id,
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "provider": provider_id,
        "model": model,
        "casesFound": len(cases),
        "casesScored": len(results),
        "clearedByTreatment": cleared,
        "madeWorseByTreatment": introduced,
        "interpretation": (
            "Case check, not a measured rate. Step 1 (probe_timeline_variant_scope) "
            "found 2/20 scenes referencing a non-primary variant, which is too few for "
            "a violation-rate A/B. Judge-only, no human adjudication. A cleared case is "
            "evidence the treatment acts in the intended direction on the population "
            "where it acts at all; it is not evidence of an effect size."
        ),
        "cases": results,
    }
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = out_dir / f"timeline_treatment_case_check_{args.series_id}_{stamp}.json"
    path.write_text(json.dumps(artefact, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nWrote {path}")
    return 0


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--series-id", required=True)
    parser.add_argument(
        "--override-project-id",
        default=None,
        help="episode-override key, when overrides live under a different project id",
    )
    parser.add_argument("--provider", default=None)
    parser.add_argument("--model", default=None)
    parser.add_argument("--out", default="./canon_violation_probe")
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print both arms for the first case and exit, no judge calls",
    )
    return parser.parse_args()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main(_parse_args())))

"""#836 step 1: quantify the timeline-variant mismatch before building a treatment.

Deterministic, no LLM calls, hours not days -- the issue is explicit that this has
to run before picking a treatment: if a series is single-variant throughout, #836
is a no-op for it and #829's injection can proceed without waiting.

Three counts, per series:

1. **Multi-variant glossary characters** -- how many distinct character *names* in
   the project's IdConverter glossary carry more than one variant id
   (`엘리사 -> C_ELISA_YOUNG / C_ELISA_CRUEL_ADULT / C_ELISA_PRESENT / C_ELISA_FIRST_LIFE`
   is one multi-variant character).
2. **Timeline-marked facts** -- how many of the series' `characterMasters`
   `fixedAttributes` carry a trailing Korean parenthetical marker
   (`성격(회귀 전 성인 시점, 회상)`), via the same `_strip_timeline_marker` #836's
   treatment renders with.
3. **Scenes referencing a non-primary variant** -- for each multi-variant character,
   the "primary" variant is whichever token that name's scenes use most; every scene
   that instead names a different variant of the same character is counted. This is
   the number that says how often #829's injection would otherwise assert the wrong
   timeline into a scene.

    export FIREBASE_SERVICE_ACCOUNT_JSON=...
    python mithril-backend/scripts/probe_timeline_variant_scope.py --series-id this-life

Read-only against Firestore. Writes nothing; prints the three counts and the
per-character breakdown so the numbers can be argued with, not just trusted.
"""

import argparse
import asyncio
import sys
from collections import Counter, defaultdict
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

# Same guard as probe_canon_violation.py / inspect_character_canon.py: canon and
# scene text are authored in Korean, and a Windows console defaults to cp1252.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

from app.services.firestore import get_db  # noqa: E402
from app.workers.handlers.character_canon import (  # noqa: E402
    _load_glossary_tokens,
    _load_masters,
    _master_fixed_attributes,
    _strip_timeline_marker,
)
from scripts.probe_canon_violation import _fetch_scenes, _projects_for_series  # noqa: E402


def _marked_fact_stats(masters: list[dict]) -> tuple[int, int, list[str]]:
    """(marked, total, sample_labels) across every master's `fixedAttributes`."""
    total = 0
    marked = 0
    samples: list[str] = []
    for master in masters:
        if not isinstance(master, dict):
            continue
        for attribute in _master_fixed_attributes(master):
            if not isinstance(attribute, dict):
                continue
            total += 1
            category = str(attribute.get("category") or "")
            attribute_name = str(
                attribute.get("attributeName") or attribute.get("attribute_name") or ""
            )
            _, category_marker = _strip_timeline_marker(category)
            _, attribute_marker = _strip_timeline_marker(attribute_name)
            marker = category_marker or attribute_marker
            if marker:
                marked += 1
                if len(samples) < 8:
                    label = category or attribute_name
                    samples.append(f"{master.get('name', '?')} / {label}")
    return marked, total, samples


async def _project_stats(db, project_id: str) -> dict:
    glossary_tokens = await _load_glossary_tokens(project_id)

    # Group tokens back into their glossary name, to find each name's variant
    # count and to attribute scenes to the right character.
    tokens_by_name: dict[str, list[str]] = defaultdict(list)
    for token, info in glossary_tokens.items():
        tokens_by_name[info["name"]].append(token)
    multi_variant_names = {name for name, tokens in tokens_by_name.items() if len(tokens) > 1}

    # Buffered once -- the primary-token pass and the non-primary-scene pass both
    # need every scene's `charactersFeatured`, and re-reading Firestore for the
    # second pass would double the round trips for no reason.
    all_scenes: list[list[str]] = []
    for _part_index, scenes in await _fetch_scenes(db, project_id):
        for scene in scenes:
            if isinstance(scene, dict):
                all_scenes.append(scene.get("charactersFeatured") or scene.get("characters_featured") or [])
    scenes_seen = len(all_scenes)

    # How often each token of a multi-variant name is actually used across scenes.
    token_usage: Counter = Counter()
    for featured in all_scenes:
        for raw in featured:
            token = str(raw or "").strip()
            info = glossary_tokens.get(token)
            if info and info["name"] in multi_variant_names:
                token_usage[token] += 1

    # Primary variant per multi-variant name = its most-used token. Ties broken by
    # token string so the run is reproducible.
    primary_token: dict[str, str] = {}
    for name in multi_variant_names:
        candidates = tokens_by_name[name]
        primary_token[name] = max(candidates, key=lambda t: (token_usage[t], t))

    non_primary_scenes = 0
    for featured in all_scenes:
        hit = False
        for raw in featured:
            token = str(raw or "").strip()
            info = glossary_tokens.get(token)
            if not info or info["name"] not in multi_variant_names:
                continue
            if token != primary_token[info["name"]]:
                hit = True
                break
        if hit:
            non_primary_scenes += 1

    return {
        "glossary_names": len(tokens_by_name),
        "multi_variant_names": len(multi_variant_names),
        "scenes_seen": scenes_seen,
        "non_primary_scenes": non_primary_scenes,
        "primary_token": primary_token,
        "token_usage": token_usage,
    }


async def main(args: argparse.Namespace) -> int:
    db = get_db()

    masters = await _load_masters(args.series_id)
    if not masters:
        print(f"No character masters under series '{args.series_id}'.")
        return 1

    marked, total_facts, samples = _marked_fact_stats(masters)
    print(f"series '{args.series_id}': {len(masters)} masters")
    print(
        f"  timeline-marked fixedAttributes: {marked}/{total_facts}"
        f" ({(marked / total_facts * 100) if total_facts else 0:.0f}%)"
    )
    for sample in samples:
        print(f"    e.g. {sample}")

    project_ids = await _projects_for_series(db, args.series_id)
    if not project_ids:
        print("No project carries this seriesId -- glossary/scene counts unavailable.")
        return 1

    total_multi_variant_names = 0
    total_glossary_names = 0
    total_scenes = 0
    total_non_primary_scenes = 0

    for project_id in project_ids:
        stats = await _project_stats(db, project_id)
        total_multi_variant_names += stats["multi_variant_names"]
        total_glossary_names += stats["glossary_names"]
        total_scenes += stats["scenes_seen"]
        total_non_primary_scenes += stats["non_primary_scenes"]

        print(f"\n  project {project_id}:")
        print(
            f"    multi-variant glossary characters: {stats['multi_variant_names']}"
            f"/{stats['glossary_names']}"
        )
        print(
            f"    scenes referencing a non-primary variant: {stats['non_primary_scenes']}"
            f"/{stats['scenes_seen']}"
        )
        for name, token in sorted(stats["primary_token"].items()):
            print(f"      {name}: primary={token}")

    print(f"\nseries totals across {len(project_ids)} project(s):")
    print(f"  multi-variant glossary characters: {total_multi_variant_names}/{total_glossary_names}")
    print(f"  timeline-marked fixedAttributes:   {marked}/{total_facts}")
    print(f"  scenes referencing non-primary variant: {total_non_primary_scenes}/{total_scenes}")

    if total_multi_variant_names == 0:
        print(
            "\n'"+args.series_id+"' is single-variant throughout -- #836 is a no-op here,"
            " and #829's injection does not need to wait on it."
        )
    print(
        "\nNext: run the A+C treatment through probe_canon_violation.py on a part with"
        " non-primary-variant scenes and compare violation rates against the no-treatment"
        " path, per the issue's 'do not pick from the list on argument' rule."
    )
    return 0


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--series-id", required=True)
    return parser.parse_args()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main(_parse_args())))

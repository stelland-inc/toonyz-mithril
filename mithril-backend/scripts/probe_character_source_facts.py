"""#968 child 1: fixture probe for the glossary source-facts prompt (spec 5.1 B).

20 synthetic Korean passages (`eval/fixtures/character_source_facts/passages.json`) run
through the glossary step in two arms:

- before: today's prompt and schema (`id_converter_glossary` v1).
- after:  the source-facts prompt and schema (child 2; needs `_analyze_glossary_with_gemini`
          to accept `source_facts=True`).

Each arm runs `--seeds` times per passage (default 2). Per passage it records recorded
gender, transient terms, and ID suffixes, then prints the spec 5.6 step-0 numbers. No
Firestore writes. The detect step is not called: its gender is the glossary's gender by
construction (FR3), so "unset after detect" is read off the glossary `unknown`.

    python scripts/probe_character_source_facts.py --dry-run
    GEMINI_API_KEY=... python scripts/probe_character_source_facts.py --arm before

The real run costs about $1.50 and WAITS ON BUDGET APPROVAL (plan Q7). `--dry-run` makes
no model call and needs no key.
"""

import argparse
import asyncio
import inspect
import json
import os
import sys
from collections import Counter
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

from app.core.character_facts_lint import find_transient_state_terms  # noqa: E402

FIXTURE_PATH = REPO_ROOT.parent / "eval" / "fixtures" / "character_source_facts" / "passages.json"
ARMS = ("before", "after")
AGE_SUFFIXES = {"CHILD", "PRETEEN", "TEEN", "YOUNG", "ADULT", "ELDER"}


def load_passages() -> list[dict]:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))["passages"]


def _entity_for(entities: list[dict], name: str) -> dict | None:
    for entity in entities:
        if str(entity.get("type") or "").upper() == "CHARACTER" and name in str(entity.get("name") or ""):
            return entity
    return None


def _suffixes(variant_id: str) -> set[str]:
    return set(str(variant_id).upper().split("_"))


def score_passage(passage: dict, entities: list[dict]) -> dict:
    """One result row per expected character."""
    rows = []
    for expected in passage["characters"]:
        entity = _entity_for(entities, expected["name"])
        row = {"passage": passage["id"], "group": passage["group"], "name": expected["name"], "found": entity is not None}
        if entity is None:
            rows.append(row)
            continue
        variants = [v for v in entity.get("variants") or [] if isinstance(v, dict)]
        genders = {v.get("gender") for v in variants if v.get("gender")}
        row["gender"] = sorted(genders) or ["(none)"]
        row["gender_ok"] = genders == {expected["gender"]}
        descriptions = " ".join(str(v.get("description") or "") for v in variants)
        row["transient"] = find_transient_state_terms(descriptions)
        row["transient_ok"] = not (set(expected.get("transient_absent") or []) & set(row["transient"]))
        row["lasting_ok"] = all(term in descriptions for term in expected.get("lasting_kept") or [])
        ids = [str(v.get("id") or "") for v in variants]
        row["ids"] = ids
        if "present_id" in expected:
            has_present = any("PRESENT" in _suffixes(i) for i in ids)
            has_young_only = any("YOUNG" in _suffixes(i) for i in ids) and not has_present
            row["present_ok"] = has_present and not has_young_only
            if expected.get("no_age_suffix"):
                row["present_ok"] = row["present_ok"] and len(ids) == 1
            if expected.get("age_suffix_only_on_flashback"):
                present = [i for i in ids if "PRESENT" in _suffixes(i)]
                row["present_ok"] = row["present_ok"] and not any(_suffixes(i) & AGE_SUFFIXES for i in present)
        rows.append(row)
    return {"rows": rows, "entity_count": len(entities)}


def _print_dry_run(passages: list[dict], arms: list[str], seeds: int) -> None:
    groups = Counter(p["group"] for p in passages)
    print(f"{len(passages)} passages from {FIXTURE_PATH}")
    for group, count in groups.items():
        print(f"  {group}: {count}")
    for p in passages:
        names = ", ".join(f"{c['name']}={c['gender']}" for c in p["characters"])
        print(f"  [{p['group']}] {p['id']}: {names}")
    calls = len(passages) * len(arms) * seeds
    print(f"arms: {', '.join(arms)}; seeds: {seeds}; glossary calls: {calls} (dry run, none made)")


async def _run_arm(arm: str, passages: list[dict], seeds: int, api_key: str) -> list[dict]:
    from app.workers.handlers.id_converter_generation import _analyze_glossary_with_gemini

    kwargs = {}
    if arm == "after":
        if "source_facts" not in inspect.signature(_analyze_glossary_with_gemini).parameters:
            raise SystemExit("after arm needs child 2: _analyze_glossary_with_gemini has no `source_facts` parameter yet")
        kwargs["source_facts"] = True

    results = []
    for passage in passages:
        for seed in range(seeds):
            entities, _usage = await _analyze_glossary_with_gemini(passage["text"], None, api_key, **kwargs)
            scored = score_passage(passage, entities)
            for row in scored["rows"]:
                row.update(arm=arm, seed=seed, entity_count=scored["entity_count"])
                results.append(row)
    return results


def _summarize(arm: str, rows: list[dict]) -> None:
    def rate(group_names: tuple[str, ...], key: str) -> str:
        subset = [r for r in rows if r["group"] in group_names and key in r]
        return f"{sum(bool(r[key]) for r in subset)}/{len(subset)}"

    print(f"\n== {arm} ==")
    print(f"  characters found: {sum(r['found'] for r in rows)}/{len(rows)}")
    print(f"  gender correct, gendered passages: {rate(('pronoun_she', 'pronoun_he', 'title_kinship', 'mixed'), 'gender_ok')}")
    print(f"  no-cue passages recorded `unknown`: {rate(('no_cue',), 'gender_ok')}")
    print(f"  scene-state passages free of listed transient terms: {rate(('scene_state',), 'transient_ok')}")
    print(f"  lasting mark kept: {rate(('scene_state',), 'lasting_ok')}")
    print(f"  present-day id is `_PRESENT`, never `_YOUNG`: {rate(('present_day',), 'present_ok')}")
    for row in rows:
        if row["found"] and (
            row.get("gender_ok") is False
            or row.get("transient_ok") is False
            or row.get("lasting_ok") is False
            or row.get("present_ok") is False
        ):
            print(f"    miss: {row['passage']}/{row['name']} seed {row['seed']}: gender={row['gender']} transient={row['transient']} ids={row['ids']}")


async def main(args: argparse.Namespace) -> int:
    passages = load_passages()
    arms = list(ARMS) if args.arm == "both" else [args.arm]
    if args.dry_run:
        _print_dry_run(passages, arms, args.seeds)
        return 0

    api_key = os.environ.get("GEMINI_API_KEY", "")
    if not api_key:
        print("GEMINI_API_KEY is required for a real run (use --dry-run to list the plan).")
        return 1
    for arm in arms:
        _summarize(arm, await _run_arm(arm, passages, args.seeds, api_key))
    return 0


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--arm", choices=("before", "after", "both"), default="both")
    parser.add_argument("--seeds", type=int, default=2)
    parser.add_argument("--dry-run", action="store_true", help="list passages and arms; no model call")
    return parser.parse_args()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main(_parse_args())))

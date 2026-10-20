"""#968 child 1: baseline audit of character source facts. Read-only, no model calls.

Counts, per project and in total:

1. `_YOUNG` as the present-day variant: character entities with a `_YOUNG` variant and no
   `_PRESENT*` variant, where `_YOUNG` is the variant the storyboard scenes use most.
   Also entities whose `_PRESENT` variant has `ageCategory != middle_aged`.
2. Transient scene-state terms (땀, 피, 상처 ...) in glossary variant descriptions and in
   prop `description` / `variantVisuals` / `designSheetPrompt`.
3. Gender baseline: distribution of prop `gender`, and protagonists (glossary
   `role == main`) whose description starts with "protagonist".
4. Gender after the change (projects whose glossary has `gender` fields only):
   evidence holds, detect follows the glossary, share `unknown`.

    export FIREBASE_SERVICE_ACCOUNT_JSON=...
    python scripts/audit_character_source_facts.py --project-id <id> [--project-id <id> ...]
    python scripts/audit_character_source_facts.py --all
    python scripts/audit_character_source_facts.py --project-id <id> --source-file novel.txt

Writes nothing. Read-only against Firestore and S3.
"""

import argparse
import asyncio
import sys
from collections import Counter
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

# Glossary and prop text is Korean; a Windows console defaults to cp1252.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

from app.config import get_settings  # noqa: E402
from app.core.character_facts_lint import (  # noqa: E402
    check_gender_evidence,
    find_transient_state_terms,
    lint_present_variant,
)
from app.services.firestore import get_db  # noqa: E402
from app.services.s3 import download_text_object  # noqa: E402
from scripts.probe_canon_violation import _fetch_scenes  # noqa: E402

# Mirrors `getIdConverterTextKey` (src/components/Mithril/services/s3/types.ts).
SOURCE_KEY_TEMPLATE = "mithril/{project_id}/id-converter/source.txt"


def _is_character(entry) -> bool:
    return isinstance(entry, dict) and str(entry.get("type") or "").upper() in ("", "CHARACTER")


def _variants(entry: dict) -> list[dict]:
    return [v for v in (entry.get("variants") or []) if isinstance(v, dict) and v.get("id")]


def _has_part(variant_id: str, part: str) -> bool:
    return part in str(variant_id).upper().split("_")


async def _load_glossary(db, project_id: str) -> list[dict]:
    snap = await (
        db.collection("projects").document(project_id).collection("idConverter").document("data").get()
    )
    if not snap.exists:
        return []
    return [e for e in ((snap.to_dict() or {}).get("glossary") or []) if isinstance(e, dict)]


async def _load_props(db, project_id: str) -> list[dict]:
    col = (
        db.collection("projects")
        .document(project_id)
        .collection("propDesigner")
        .document("settings")
        .collection("props")
    )
    props = []
    async for doc in col.stream():
        data = doc.to_dict() or {}
        if str(data.get("category") or "") == "character":
            data.setdefault("id", doc.id)
            props.append(data)
    return props


SOURCE_FILE: Path | None = None  # set by --source-file; replaces the S3 read for the one project audited


def _read_local_source(path: Path) -> str:
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "cp949"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


async def _load_source(project_id: str) -> str | None:
    if SOURCE_FILE is not None:
        return _read_local_source(SOURCE_FILE)
    try:
        return await download_text_object(
            SOURCE_KEY_TEMPLATE.format(project_id=project_id), bucket=get_settings().pictures_bucket
        )
    except Exception as exc:  # missing object, no credentials: evidence check is skipped, not fatal
        print(f"    source text unavailable ({type(exc).__name__}); evidence check skipped")
        return None


async def _token_usage(db, project_id: str) -> Counter:
    usage: Counter = Counter()
    for _part, scenes in await _fetch_scenes(db, project_id):
        for scene in scenes:
            if not isinstance(scene, dict):
                continue
            for raw in scene.get("charactersFeatured") or scene.get("characters_featured") or []:
                usage[str(raw or "").strip()] += 1
    return usage


def _young_stats(characters: list[dict], usage: Counter) -> dict:
    flagged = set(lint_present_variant(characters))
    primary_young: list[str] = []
    for entry in characters:
        name = str(entry.get("name") or "")
        if name not in flagged:
            continue
        variants = _variants(entry)
        primary = max(variants, key=lambda v: (usage[str(v["id"])], str(v["id"])))
        if _has_part(primary["id"], "YOUNG"):
            primary_young.append(name)

    present_not_middle = []
    for entry in characters:
        for v in _variants(entry):
            if _has_part(v["id"], "PRESENT") and v.get("ageCategory") not in (None, "middle_aged"):
                present_not_middle.append(f"{entry.get('name')}:{v['id']}={v.get('ageCategory')}")
    return {
        "young_no_present": sorted(flagged),
        "young_is_primary": primary_young,
        "present_not_middle_aged": present_not_middle,
    }


def _transient_stats(characters: list[dict], props: list[dict]) -> dict:
    counts: Counter = Counter()
    texts = 0
    hits = 0

    def scan(text) -> None:
        nonlocal texts, hits
        if not text:
            return
        texts += 1
        found = find_transient_state_terms(str(text))
        if found:
            hits += 1
            counts.update(found)

    for entry in characters:
        for v in _variants(entry):
            scan(v.get("description"))
    glossary_texts, glossary_hits = texts, hits
    for prop in props:
        scan(prop.get("description"))
        scan(prop.get("designSheetPrompt"))
        visuals = prop.get("variantVisuals")
        if isinstance(visuals, dict):
            for value in visuals.values():
                scan(value if isinstance(value, str) else (value or {}).get("description") if isinstance(value, dict) else None)
        elif isinstance(visuals, list):
            for value in visuals:
                scan(value if isinstance(value, str) else (value or {}).get("description") if isinstance(value, dict) else None)
    return {
        "glossary_texts": glossary_texts,
        "glossary_hits": glossary_hits,
        "prop_texts": texts - glossary_texts,
        "prop_hits": hits - glossary_hits,
        "terms": counts,
    }


def _gender_baseline(characters: list[dict], props: list[dict]) -> dict:
    protagonist_prefixed = 0
    for entry in characters:
        if str(entry.get("role") or "") != "main":
            continue
        first = next(iter(_variants(entry)), {})
        if str(first.get("description") or "").strip().lower().startswith("protagonist"):
            protagonist_prefixed += 1
    return {
        "prop_gender": Counter(str(p.get("gender") or "") or "(empty)" for p in props),
        "protagonist_prefixed": protagonist_prefixed,
    }


def _gender_after(characters: list[dict], props: list[dict], source: str | None) -> dict | None:
    variants = [v for e in characters for v in _variants(e)]
    if not any("gender" in v for v in variants):
        return None

    known = [v for v in variants if v.get("gender") in ("female", "male")]
    unknown = [v for v in variants if v.get("gender", "unknown") == "unknown"]
    evidence_ok = None
    if source is not None:
        evidence_ok = sum(
            check_gender_evidence(v.get("genderEvidence"), v.get("gender"), source) for v in known
        )

    by_id = {str(v["id"]): v for v in variants}
    follows = checked = 0
    for prop in props:
        variant = by_id.get(str(prop.get("name") or prop.get("id") or ""))
        if variant is None:
            continue
        checked += 1
        expected = {"female": "Female", "male": "Male"}.get(variant.get("gender"), "")
        if str(prop.get("gender") or "") == expected:
            follows += 1
    return {
        "variants": len(variants),
        "known": len(known),
        "unknown": len(unknown),
        "evidence_ok": evidence_ok,
        "detect_checked": checked,
        "detect_follows": follows,
    }


def _pct(n: int, d: int) -> str:
    return f"{n}/{d} ({n / d * 100:.0f}%)" if d else f"{n}/0"


async def _audit_project(db, project_id: str, totals: Counter, terms: Counter, genders: Counter) -> None:
    glossary = await _load_glossary(db, project_id)
    characters = [e for e in glossary if _is_character(e)]
    if not characters:
        print(f"\nproject {project_id}: no glossary characters, skipped")
        return
    props = await _load_props(db, project_id)
    usage = await _token_usage(db, project_id)

    print(f"\nproject {project_id}: {len(characters)} characters, {len(props)} character props")

    young = _young_stats(characters, usage)
    print(f"  `_YOUNG` with no `_PRESENT*`: {len(young['young_no_present'])} {young['young_no_present']}")
    print(f"    ...and `_YOUNG` is the most-used variant: {len(young['young_is_primary'])} {young['young_is_primary']}")
    print(f"  `_PRESENT` with ageCategory != middle_aged: {len(young['present_not_middle_aged'])}")
    for line in young["present_not_middle_aged"][:8]:
        print(f"      {line}")

    transient = _transient_stats(characters, props)
    print(
        f"  transient terms: glossary {_pct(transient['glossary_hits'], transient['glossary_texts'])}, "
        f"props {_pct(transient['prop_hits'], transient['prop_texts'])} {dict(transient['terms'])}"
    )

    baseline = _gender_baseline(characters, props)
    print(f"  prop gender: {dict(baseline['prop_gender'])}")
    print(f"  protagonists with description starting 'protagonist': {baseline['protagonist_prefixed']}")

    source = await _load_source(project_id)
    after = _gender_after(characters, props, source)
    if after is None:
        print("  glossary has no gender fields (pre-change project)")
    else:
        print(
            f"  gender fields: known {after['known']}/{after['variants']}, unknown {after['unknown']}; "
            f"evidence holds {after['evidence_ok'] if after['evidence_ok'] is not None else 'n/a'}/{after['known']}; "
            f"detect follows glossary {_pct(after['detect_follows'], after['detect_checked'])}"
        )
        totals["gender_projects"] += 1
        for key in ("variants", "known", "unknown", "detect_checked", "detect_follows"):
            totals[f"after_{key}"] += after[key]
        if after["evidence_ok"] is not None:
            totals["after_evidence_ok"] += after["evidence_ok"]
            totals["after_evidence_known"] += after["known"]

    totals["projects"] += 1
    totals["characters"] += len(characters)
    totals["variants"] += sum(len(_variants(e)) for e in characters)
    totals["young_no_present"] += len(young["young_no_present"])
    totals["young_is_primary"] += len(young["young_is_primary"])
    totals["present_not_middle"] += len(young["present_not_middle_aged"])
    totals["glossary_texts"] += transient["glossary_texts"]
    totals["glossary_hits"] += transient["glossary_hits"]
    totals["prop_texts"] += transient["prop_texts"]
    totals["prop_hits"] += transient["prop_hits"]
    totals["protagonist_prefixed"] += baseline["protagonist_prefixed"]
    terms.update(transient["terms"])
    genders.update(baseline["prop_gender"])


async def main(args: argparse.Namespace) -> int:
    global SOURCE_FILE
    if args.source_file:
        if args.all or len(args.project_id) != 1:
            print("--source-file needs exactly one --project-id (it replaces that project's source.txt).")
            return 2
        SOURCE_FILE = Path(args.source_file)
    db = get_db()
    if args.all:
        project_ids = [doc.id async for doc in db.collection("projects").stream()]
    else:
        project_ids = args.project_id

    totals: Counter = Counter()
    terms: Counter = Counter()
    genders: Counter = Counter()
    for project_id in project_ids:
        await _audit_project(db, project_id, totals, terms, genders)

    n = totals["projects"]
    print(f"\n=== totals across {n} project(s) with glossary characters ===")
    if not n:
        return 1
    print(f"  characters {totals['characters']}, variants {totals['variants']} "
          f"(per project: {totals['characters'] / n:.1f} / {totals['variants'] / n:.1f})")
    print(f"  `_YOUNG` with no `_PRESENT*`: {totals['young_no_present']}; most-used: {totals['young_is_primary']}")
    print(f"  `_PRESENT` with ageCategory != middle_aged: {totals['present_not_middle']}")
    print(f"  transient terms, glossary descriptions: {_pct(totals['glossary_hits'], totals['glossary_texts'])}")
    print(f"  transient terms, prop texts: {_pct(totals['prop_hits'], totals['prop_texts'])}")
    print(f"  term counts: {dict(terms)}")
    print(f"  prop gender: {dict(genders)}")
    print(f"  protagonists starting 'protagonist': {totals['protagonist_prefixed']}")
    if totals["gender_projects"]:
        print(f"  --- projects with glossary gender fields: {totals['gender_projects']} ---")
        print(f"  unknown share: {_pct(totals['after_unknown'], totals['after_variants'])}")
        print(f"  evidence holds: {_pct(totals['after_evidence_ok'], totals['after_evidence_known'])}")
        print(f"  detect follows glossary: {_pct(totals['after_detect_follows'], totals['after_detect_checked'])}")
    return 0


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--project-id", action="append", help="repeatable")
    group.add_argument("--all", action="store_true", help="every project in the database")
    parser.add_argument("--source-file", help="local source text for the single --project-id, instead of S3")
    return parser.parse_args()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main(_parse_args())))

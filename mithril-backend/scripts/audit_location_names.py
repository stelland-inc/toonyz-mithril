#!/usr/bin/env python
"""
Read-only audit: would keying the location registry on the Korean glossary name
join the same place across projects of one IP, and what would it merge wrongly? (#985)

The registry (#769) keys on the model's English slug, which drifts between runs. The
10-29 baseline grouped locations by exact Korean name, so it cannot tell what a name
key gets wrong. This audit measures that instead. It writes nothing to Firestore.

Projects are grouped into IPs when they share at least two character names, or share
a `seriesId`. Most sandbox projects predate the series picker (#986).

  N1  Same name in several projects of an IP: identical slug sets, and identical after
      the registry's `normalize_key` (reproduces the 4/71 baseline).
  N2  Name spelling drift that only whitespace separates (다낭공항 / 다낭 공항).
  N3  Same place, different name: one name contains the other (공항 / 다낭 공항), or two
      names share a slug key. A name key misses these unless the PD confirms them.
  N4  Same name, different place: a name used by two entities in one glossary. Across
      projects only a person can judge this; descriptions are per-run paraphrases, so
      text similarity flagged the same place, not different ones (tried on sandbox).
  N5  Locations with several variants (PAST / PRESENT). A name-only key would merge
      variants that today get separate numbers.
  N6  Clip locations missing from the glossary. Those have no name to key on. Proxy:
      on a project without a series, the glossary variants take numbers 1..N first, so
      a clip number above N came from a slug the glossary does not list.

Console output carries counts and IDs only. `--out` writes the review list, with
names, to a local JSON file.

Usage:
    python scripts/audit_location_names.py --env-file sandbox/.env --out <path>.json
"""

import argparse
import asyncio
import json
import re
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

# Allow importing from app/
sys.path.insert(0, str(Path(__file__).parent.parent))

MIN_SHARED_CHARACTERS = 2
BACKGROUND_ID_FIELDS = ("backgroundId", "backgroundIdA", "backgroundIdB", "backgroundIdC", "backgroundIdD")
LIST_LIMIT = 10


# --------------------------------------------------------------------------- pure helpers


def slug_key(raw: str) -> str:
    """Same rule as `LocationRegistryService.normalize_key` (a test holds them equal)."""
    key = (raw or "").strip().upper()
    if key.startswith("L_"):
        key = key[2:]
    return re.sub(r"[-\s]+", "_", key)


def name_key(name: str) -> str:
    """Korean glossary name with all whitespace removed."""
    return re.sub(r"\s+", "", name or "")


def locations_of(glossary: list[dict]) -> list[dict]:
    """LOCATION entities as {name, ids, descriptions}, in glossary order."""
    rows = []
    for entity in glossary or []:
        if entity.get("type") != "LOCATION":
            continue
        variants = entity.get("variants") or []
        rows.append({
            "name": entity.get("name") or "",
            "ids": [v.get("id") for v in variants if v.get("id")],
            "descriptions": [v.get("description") or "" for v in variants],
        })
    return rows


def group_projects(projects: list[dict]) -> list[list[str]]:
    """IP groups of two or more project IDs: shared seriesId, or >= 2 shared character names.

    `projects` carry `id`, `seriesId` and `characters` (a set of names).
    """
    parent = {p["id"]: p["id"] for p in projects}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        parent[find(a)] = find(b)

    by_series: dict[str, list[str]] = defaultdict(list)
    for p in projects:
        if p.get("seriesId"):
            by_series[p["seriesId"]].append(p["id"])
    for members in by_series.values():
        for other in members[1:]:
            union(members[0], other)

    for i, a in enumerate(projects):
        for b in projects[i + 1:]:
            if len(a["characters"] & b["characters"]) >= MIN_SHARED_CHARACTERS:
                union(a["id"], b["id"])

    groups: dict[str, list[str]] = defaultdict(list)
    for p in projects:
        groups[find(p["id"])].append(p["id"])
    return [sorted(g) for g in groups.values() if len(g) > 1]


@dataclass
class GroupFindings:
    same_name_cases: int = 0
    identical_ids: int = 0
    identical_after_normalize: int = 0
    whitespace_drift: list[list[str]] = field(default_factory=list)  # raw names, one place
    contained_pairs: list[dict] = field(default_factory=list)  # {short, long, projects}
    shared_slug_pairs: list[dict] = field(default_factory=list)  # {names, slug}
    duplicate_in_glossary: list[dict] = field(default_factory=list)  # {name, project, count}
    multi_variant: list[dict] = field(default_factory=list)  # {name, project, ids}


def analyze_group(locations_by_project: dict[str, list[dict]]) -> GroupFindings:
    """N1-N5 for one IP group. `locations_by_project`: project ID -> `locations_of` rows."""
    out = GroupFindings()

    # name key -> project -> entities with that name
    by_name: dict[str, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
    raw_names: dict[str, set[str]] = defaultdict(set)
    for pid, rows in locations_by_project.items():
        for row in rows:
            key = name_key(row["name"])
            if not key:
                continue
            by_name[key][pid].append(row)
            raw_names[key].add(row["name"])
            if len(row["ids"]) > 1:
                out.multi_variant.append({"name": row["name"], "project": pid, "ids": row["ids"]})

    for key, per_project in by_name.items():
        for pid, rows in per_project.items():
            if len(rows) > 1:
                out.duplicate_in_glossary.append({"name": rows[0]["name"], "project": pid, "count": len(rows)})
        if len(raw_names[key]) > 1:
            out.whitespace_drift.append(sorted(raw_names[key]))
        if len(per_project) < 2:
            continue
        out.same_name_cases += 1
        id_sets = {tuple(sorted(r["ids"])) for rows in per_project.values() for r in rows}
        norm_sets = {tuple(sorted(slug_key(i) for i in r["ids"])) for rows in per_project.values() for r in rows}
        out.identical_ids += len(id_sets) == 1
        out.identical_after_normalize += len(norm_sets) == 1

    keys = sorted(by_name)
    for short in keys:
        for long in keys:
            if short != long and short in long:
                out.contained_pairs.append({
                    "short": next(iter(raw_names[short])),
                    "long": next(iter(raw_names[long])),
                    "projects": [len(by_name[short]), len(by_name[long])],
                })

    names_by_slug: dict[str, set[str]] = defaultdict(set)
    for key, per_project in by_name.items():
        for rows in per_project.values():
            for row in rows:
                for i in row["ids"]:
                    names_by_slug[slug_key(i)].add(key)
    for slug, names in sorted(names_by_slug.items()):
        if len(names) > 1:
            out.shared_slug_pairs.append({"slug": slug, "names": sorted(next(iter(raw_names[n])) for n in names)})

    return out


def clip_location_numbers(clips: list[dict]) -> set[int]:
    """Location numbers used by clip background IDs ('3-2' -> 3); non-numeric keys skipped."""
    numbers = set()
    for clip in clips:
        for f in BACKGROUND_ID_FIELDS:
            value = str(clip.get(f) or "").strip()
            if "-" not in value:
                continue
            location = value.rsplit("-", 1)[0]
            if location.isdigit():
                numbers.add(int(location))
    return numbers


def clip_only_numbers(glossary_variant_count: int, numbers: set[int]) -> set[int]:
    """N6 proxy: numbers above the glossary variant count (valid only without a series)."""
    return {n for n in numbers if n > glossary_variant_count}


# --------------------------------------------------------------------------- reporting


def _pct(n: int, d: int) -> str:
    return f"{100 * n / d:.0f}%" if d else "-"


def report(projects: list[dict], out_path: str | None) -> None:
    by_id = {p["id"]: p for p in projects}
    with_locations = [p for p in projects if p["locations"]]
    groups = group_projects([p for p in with_locations if p["characters"] or p.get("seriesId")])

    findings = {
        tuple(g): analyze_group({pid: by_id[pid]["locations"] for pid in g}) for g in groups
    }
    total = GroupFindings()
    for f in findings.values():
        total.same_name_cases += f.same_name_cases
        total.identical_ids += f.identical_ids
        total.identical_after_normalize += f.identical_after_normalize
        for name in ("whitespace_drift", "contained_pairs", "shared_slug_pairs",
                     "duplicate_in_glossary", "multi_variant"):
            getattr(total, name).extend(getattr(f, name))

    print(f"\nProjects: {len(projects)}; with glossary locations: {len(with_locations)}; "
          f"with seriesId: {sum(1 for p in projects if p.get('seriesId'))}")
    print(f"IP groups (>= {MIN_SHARED_CHARACTERS} shared character names or shared seriesId): {len(groups)}, "
          f"sizes {sorted((len(g) for g in groups), reverse=True)}")

    n = total.same_name_cases
    print("\nN1  Same name in several projects of an IP")
    print(f"  cases                     {n}")
    print(f"  identical slug sets       {total.identical_ids} ({_pct(total.identical_ids, n)})")
    print(f"  identical after normalize {total.identical_after_normalize} ({_pct(total.identical_after_normalize, n)})")
    print(f"  joined by a name key      {n} (by construction)")

    print("\nN2  Same name apart from whitespace")
    print(f"  {len(total.whitespace_drift)}")

    print("\nN3  Same place, different name  <- missed by a name key unless the PD confirms")
    print(f"  one name contains the other  {len(total.contained_pairs)} pair(s)")
    print(f"  two names share a slug key   {len(total.shared_slug_pairs)} slug(s)")

    print("\nN4  Same name, different place  <- across projects, a person judges the review list")
    print(f"  name on two entities in one glossary  {len(total.duplicate_in_glossary)}")

    entities = sum(len(p["locations"]) for p in with_locations)
    print("\nN5  Locations with several variants  <- a name-only key would merge them")
    print(f"  {len(total.multi_variant)}/{entities} entities")

    eligible = [p for p in with_locations if not p.get("seriesId") and p["clipNumbers"]]
    flagged = {p["id"]: clip_only_numbers(p["variantCount"], p["clipNumbers"]) for p in eligible}
    flagged = {pid: nums for pid, nums in flagged.items() if nums}
    print("\nN6  Clip locations missing from the glossary (projects without a series, with a storyboard)")
    print(f"  projects with any        {len(flagged)}/{len(eligible)}")
    print(f"  clip locations affected  {sum(len(v) for v in flagged.values())}/"
          f"{sum(len(p['clipNumbers']) for p in eligible)}")
    for pid, nums in sorted(flagged.items())[:LIST_LIMIT]:
        print(f"    {pid}  {sorted(nums)} above {by_id[pid]['variantCount']}")

    if out_path:
        review = {
            "groups": [
                {"projects": list(g), **{k: v for k, v in vars(f).items()}}
                for g, f in findings.items()
            ],
            "clipOnly": {pid: sorted(nums) for pid, nums in flagged.items()},
        }
        Path(out_path).write_text(json.dumps(review, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\nReview list written to {out_path}")


# --------------------------------------------------------------------------- driver


async def _clips(storyboard_ref) -> list[dict]:
    """Clips from storyboard/data/scenes/*/clips/* and storyboard/data/parts/*/scenes/*/clips/*."""
    clips: list[dict] = []

    async def from_scenes(parent) -> None:
        async for scene in parent.collection("scenes").stream():
            async for clip in scene.reference.collection("clips").stream():
                clips.append(clip.to_dict() or {})

    await from_scenes(storyboard_ref)
    async for part in storyboard_ref.collection("parts").stream():
        await from_scenes(part.reference)
    return clips


async def _load() -> list[dict]:
    from app.services.firestore import get_db

    db = get_db()
    projects = []
    async for doc in db.collection("projects").stream():
        data = doc.to_dict() or {}
        project_ref = db.collection("projects").document(doc.id)
        idc = await project_ref.collection("idConverter").document("data").get()
        glossary = ((idc.to_dict() or {}).get("glossary") or []) if idc.exists else []
        locations = locations_of(glossary)
        clips = await _clips(project_ref.collection("storyboard").document("data")) if locations else []
        projects.append({
            "id": doc.id,
            "seriesId": (data.get("seriesId") or "").strip() or None,
            "characters": {e.get("name") for e in glossary if e.get("type") == "CHARACTER" and e.get("name")},
            "locations": locations,
            "variantCount": sum(len(r["ids"]) for r in locations),
            "clipNumbers": clip_location_numbers(clips),
        })
    return projects


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit name-keyed location matching (read-only).")
    parser.add_argument("--env-file", default=None,
                        help="Read Firestore settings from this dotenv instead of .env (e.g. sandbox/.env)")
    parser.add_argument("--out", default=None, help="Write the review list (with names) to this JSON file")
    args = parser.parse_args()

    if args.env_file:
        # Before anything imports app.config: get_settings() is lru_cached, and process env
        # outranks the `.env` file pydantic-settings reads, so these values win.
        from dotenv import load_dotenv

        if not load_dotenv(args.env_file, override=True):
            parser.error(f"--env-file {args.env_file}: not found or empty")
    from app.config import get_settings

    print(f"Reading Firestore project: {get_settings().firebase_project_id}")

    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    projects = asyncio.run(_load())
    report(projects, args.out)


if __name__ == "__main__":
    main()

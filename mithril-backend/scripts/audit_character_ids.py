#!/usr/bin/env python
"""
Read-only audit: do character IDs agree across projects of one IP, and would a series
registry that rewrites the name part of the ID fix it? (#984, plan step 1)

Baseline from 2026-10-29: the same character got identical variant-ID sets in 6/97 cases.
This audit reproduces that number and measures what the registry's rules would face. It
writes nothing to Firestore.

Projects are grouped into IPs by shared `seriesId`, else by >= 2 shared character names.

  C1  Same Korean name in several projects: identical variant-ID sets (baseline 6/97).
  C2  Same, after the name-part split (D2): identical name part. Joined by a registry.
  C3  Name-part split failures: empty, or the variants of one entity disagree.
  C4  `role` of every cross-project same-name character; names that look role-only
      (no personal name) and their `role`. If `role != extra` lets these through often,
      stop and ask (plan step 1).
  C5  RC3 story-pack character IDs per IP group: identical sets across runs.
  C6  Containment pairs (수완 / 이수완): candidates the registry reports but never joins.

Console output carries counts and IDs only. `--out` writes the review list, with names,
to a local JSON file.

Usage:
    python scripts/audit_character_ids.py --env-file sandbox/.env --out <path>.json
"""

import argparse
import asyncio
import json
import re
import sys
import unicodedata
from collections import defaultdict
from pathlib import Path

# Allow importing from app/
sys.path.insert(0, str(Path(__file__).parent.parent))

MIN_SHARED_CHARACTERS = 2
LIST_LIMIT = 10
# Closed suffix list (plan step 2): tokens that mark a variant, not a person.
SUFFIX_TOKENS = frozenset({
    "PRESENT", "PAST", "CHILD", "PRETEEN", "TEEN", "YOUNG", "ADULT", "ELDER", "ELDERLY", "BEFORE", "AFTER",
})
# Words that name a position or relation, not a person. Hand-review heuristic only.
ROLE_WORDS = (
    "엄마", "아빠", "어머니", "아버지", "할머니", "할아버지", "선생", "사장", "대표", "팀장", "과장",
    "부장", "직원", "점원", "기사", "의사", "간호사", "경찰", "형사", "학생", "아이", "소년", "소녀",
    "남자", "여자", "노인", "청년", "손님", "행인", "친구", "동생", "누나", "언니", "오빠", "형",
)


# --------------------------------------------------------------------------- pure helpers


def name_key(name: str) -> str:
    """NFC, no whitespace, no middle dot."""
    return re.sub(r"[\s·]+", "", unicodedata.normalize("NFC", name or ""))


def _tokens(entity_id: str) -> list[str]:
    body = entity_id[2:] if entity_id.upper().startswith("C_") else entity_id
    return [t for t in body.upper().split("_") if t]


def name_part(ids: list[str]) -> str | None:
    """D2 split. Several variants: longest common `_`-token prefix. One: strip trailing
    suffix tokens and digits. Empty result -> None."""
    token_lists = [_tokens(i) for i in ids if i]
    if not token_lists:
        return None
    if len(token_lists) > 1:
        prefix = []
        for column in zip(*token_lists):
            if len(set(column)) != 1:
                break
            prefix.append(column[0])
    else:
        prefix = list(token_lists[0])
        while prefix and (prefix[-1] in SUFFIX_TOKENS or prefix[-1].isdigit()):
            prefix.pop()
    return "_".join(prefix) or None


def looks_role_only(name: str) -> bool:
    key = name_key(name)
    return bool(key) and any(key == w or key.endswith(w) for w in ROLE_WORDS)


def characters_of(glossary: list[dict]) -> list[dict]:
    rows = []
    for entity in glossary or []:
        if entity.get("type") != "CHARACTER":
            continue
        ids = [v.get("id") for v in (entity.get("variants") or []) if v.get("id")]
        rows.append({
            "name": entity.get("name") or "",
            "role": entity.get("role") or "",
            "ids": ids,
            "namePart": name_part(ids),
        })
    return rows


def group_projects(projects: list[dict]) -> list[list[str]]:
    """IP groups of two or more project IDs: shared seriesId, or >= 2 shared character names."""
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
            if len(a["names"] & b["names"]) >= MIN_SHARED_CHARACTERS:
                union(a["id"], b["id"])

    groups: dict[str, list[str]] = defaultdict(list)
    for p in projects:
        groups[find(p["id"])].append(p["id"])
    return [sorted(g) for g in groups.values() if len(g) > 1]


def analyze_group(chars_by_project: dict[str, list[dict]]) -> dict:
    """C1-C4, C6 for one IP group. `chars_by_project`: project ID -> `characters_of` rows."""
    by_name: dict[str, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
    raw: dict[str, str] = {}
    out = {
        "cases": 0, "identicalIds": 0, "identicalNamePart": 0,
        "splitFailures": [], "crossProject": [], "contained": [],
    }
    for pid, rows in chars_by_project.items():
        for row in rows:
            key = name_key(row["name"])
            if not key:
                continue
            raw.setdefault(key, row["name"])
            by_name[key][pid].append(row)
            if row["namePart"] is None:
                out["splitFailures"].append({"project": pid, "name": row["name"], "ids": row["ids"],
                                             "why": "empty"})
            elif len(row["ids"]) > 1 and not all(
                    i.upper().startswith(f"C_{row['namePart']}") for i in row["ids"]):
                out["splitFailures"].append({"project": pid, "name": row["name"], "ids": row["ids"],
                                             "why": "variants disagree"})

    for key, per_project in by_name.items():
        if len(per_project) < 2:
            continue
        rows = [r for rs in per_project.values() for r in rs]
        out["cases"] += 1
        out["identicalIds"] += len({tuple(sorted(r["ids"])) for r in rows}) == 1
        out["identicalNamePart"] += len({r["namePart"] for r in rows}) == 1
        out["crossProject"].append({
            "name": raw[key], "roles": sorted({r["role"] for r in rows}),
            "projects": len(per_project), "roleOnly": looks_role_only(raw[key]),
            "nameParts": sorted({r["namePart"] or "" for r in rows}),
        })

    keys = sorted(by_name)
    for short in keys:
        for long in keys:
            if short != long and short in long:
                out["contained"].append({"short": raw[short], "long": raw[long],
                                         "projects": [len(by_name[short]), len(by_name[long])]})
    return out


def story_pack_ids(pack: dict) -> list[str]:
    """Character entity IDs of an RC3 story pack."""
    ids = []
    for e in (pack or {}).get("entities") or []:
        eid = e.get("entity_id") or ""
        if eid.upper().startswith(("C_", "CHAR")):
            ids.append(eid)
    return sorted(ids)


# --------------------------------------------------------------------------- reporting


def _pct(n: int, d: int) -> str:
    return f"{100 * n / d:.0f}%" if d else "-"


def report(projects: list[dict], out_path: str | None) -> None:
    by_id = {p["id"]: p for p in projects}
    with_chars = [p for p in projects if p["characters"]]
    groups = group_projects([p for p in with_chars if p["names"] or p.get("seriesId")])
    results = {tuple(g): analyze_group({pid: by_id[pid]["characters"] for pid in g}) for g in groups}

    cases = sum(r["cases"] for r in results.values())
    ident = sum(r["identicalIds"] for r in results.values())
    ident_np = sum(r["identicalNamePart"] for r in results.values())
    failures = [f for r in results.values() for f in r["splitFailures"]]
    cross = [c for r in results.values() for c in r["crossProject"]]
    contained = [c for r in results.values() for c in r["contained"]]
    entities = sum(len(p["characters"]) for p in with_chars)

    print(f"\nProjects: {len(projects)}; with glossary characters: {len(with_chars)}; "
          f"with seriesId: {sum(1 for p in projects if p.get('seriesId'))}")
    print(f"IP groups: {len(groups)}, sizes {sorted((len(g) for g in groups), reverse=True)}")

    print("\nC1  Same name in several projects: identical variant-ID sets  (baseline 6/97)")
    print(f"  {ident}/{cases} ({_pct(ident, cases)})")
    print("\nC2  Identical name part after the D2 split")
    print(f"  {ident_np}/{cases} ({_pct(ident_np, cases)})")

    print("\nC3  Name-part split failures (all character entities)")
    print(f"  {len(failures)}/{entities}")
    for f in failures[:LIST_LIMIT]:
        print(f"    {f['project']}  {f['why']}  {f['ids']}")

    roles: dict[str, int] = defaultdict(int)
    for c in cross:
        for role in c["roles"]:
            roles[role or "(none)"] += 1
    print("\nC4  Cross-project same-name characters by role")
    for role, n in sorted(roles.items()):
        print(f"  {role:<12}{n}")
    role_only = [c for c in cross if c["roleOnly"]]
    leaking = [c for c in role_only if any(r != "extra" for r in c["roles"])]
    print(f"  look role-only (heuristic)      {len(role_only)}")
    print(f"  of those with role != extra     {len(leaking)}  <- stop and ask if frequent")

    print("\nC6  Containment pairs (candidates only, never auto-joined)")
    print(f"  {len(contained)}")

    c5 = defaultdict(list)
    for g in groups:
        for pid in g:
            for run in by_id[pid]["runs"]:
                c5[tuple(g)].append(tuple(run))
    print("\nC5  RC3 story-pack character IDs per IP group")
    with_runs = {g: runs for g, runs in c5.items() if len(runs) > 1}
    same = sum(1 for runs in with_runs.values() if len(set(runs)) == 1)
    print(f"  groups with >= 2 runs        {len(with_runs)}")
    print(f"  groups with identical sets   {same}")

    if out_path:
        review = {
            "groups": [{"projects": list(g), **r} for g, r in results.items()],
            "roleOnlyLeaking": leaking,
        }
        Path(out_path).write_text(json.dumps(review, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\nReview list written to {out_path}")


# --------------------------------------------------------------------------- driver


async def _load() -> list[dict]:
    from app.services.firestore import get_db

    db = get_db()
    projects = []
    async for doc in db.collection("projects").stream():
        data = doc.to_dict() or {}
        ref = db.collection("projects").document(doc.id)
        idc = await ref.collection("idConverter").document("data").get()
        glossary = ((idc.to_dict() or {}).get("glossary") or []) if idc.exists else []
        characters = characters_of(glossary)
        runs = []
        async for run in ref.collection("rc3Runs").stream():
            ids = story_pack_ids((run.to_dict() or {}).get("storyPack") or {})
            if ids:
                runs.append(ids)
        projects.append({
            "id": doc.id,
            "seriesId": (data.get("seriesId") or "").strip() or None,
            "characters": characters,
            "names": {name_key(c["name"]) for c in characters if c["name"]},
            "runs": runs,
        })
    return projects


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit character ID agreement across projects (read-only).")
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
    try:
        projects = asyncio.run(_load())
    except Exception as exc:  # credentials may sit in the message; print the type only
        print(f"Load failed: {type(exc).__name__}")
        sys.exit(1)
    report(projects, args.out)


if __name__ == "__main__":
    main()

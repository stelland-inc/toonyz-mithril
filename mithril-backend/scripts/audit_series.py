#!/usr/bin/env python
"""
Read-only audit: how many projects belong to a series, and is the series data sound? (#986)

The series picker was removed by mistake, so `projects.seriesId` may be set on few or none
of the projects. This is the baseline for the epic (spec FR12). It writes nothing.

  S1  Projects with and without `seriesId`.
  S2  Distinct `seriesId`s, and members per series.
  S3  `seriesId`s on projects with no `series/{id}` doc (typed free text, legacy).
  S4  Series docs with no `projectType`, and series docs no project uses.
  S5  Series whose member projects span several project types.
  S6  Series whose member projects belong to several owners.

A project without `projectType` counts as `text-to-video`, the same default the app applies.
Console output carries counts and IDs only; no project or series names.

Usage:
    python scripts/audit_series.py --env-file sandbox/.env
    python scripts/audit_series.py --env-file .env.prod   # read-only, but prod data: ask first
"""

import argparse
import asyncio
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

# Allow importing from app/
sys.path.insert(0, str(Path(__file__).parent.parent))

DEFAULT_PROJECT_TYPE = "text-to-video"
LIST_LIMIT = 10


# --------------------------------------------------------------------------- pure helpers


def project_type_of(project: dict) -> str:
    return project.get("projectType") or DEFAULT_PROJECT_TYPE


def series_id_of(project: dict) -> str | None:
    value = project.get("seriesId")
    return value.strip() if isinstance(value, str) and value.strip() else None


@dataclass
class SeriesClassification:
    with_series: list[str] = field(default_factory=list)  # project IDs
    without_series: list[str] = field(default_factory=list)
    members: dict[str, list[str]] = field(default_factory=dict)  # seriesId -> project IDs
    missing_doc: list[str] = field(default_factory=list)  # seriesIds with no series doc
    untyped_docs: list[str] = field(default_factory=list)  # series docs with no projectType
    unused_docs: list[str] = field(default_factory=list)  # series docs no project uses


def classify_series_ids(projects: list[dict], series_docs: dict[str, dict]) -> SeriesClassification:
    """S1-S4. `projects` carry `id`; `series_docs` is keyed by series doc ID."""
    result = SeriesClassification()
    members: dict[str, list[str]] = defaultdict(list)
    for project in projects:
        sid = series_id_of(project)
        if sid:
            result.with_series.append(project["id"])
            members[sid].append(project["id"])
        else:
            result.without_series.append(project["id"])
    result.members = dict(members)
    result.missing_doc = sorted(sid for sid in members if sid not in series_docs)
    result.untyped_docs = sorted(sid for sid, doc in series_docs.items() if not doc.get("projectType"))
    result.unused_docs = sorted(sid for sid in series_docs if sid not in members)
    return result


def type_mix(projects: list[dict]) -> dict[str, set[str]]:
    """S5: seriesId -> project types of its members; only series with more than one type."""
    types: dict[str, set[str]] = defaultdict(set)
    for project in projects:
        sid = series_id_of(project)
        if sid:
            types[sid].add(project_type_of(project))
    return {sid: kinds for sid, kinds in types.items() if len(kinds) > 1}


def cross_owner(projects: list[dict]) -> dict[str, set[str]]:
    """S6: seriesId -> owner IDs of its members; only series with more than one owner.

    A project with no owner counts as the empty owner, which only admins can open.
    """
    owners: dict[str, set[str]] = defaultdict(set)
    for project in projects:
        sid = series_id_of(project)
        if sid:
            owners[sid].add(project.get("ownerId") or "")
    return {sid: who for sid, who in owners.items() if len(who) > 1}


def type_counts(projects: list[dict]) -> dict[str, int]:
    counts: dict[str, int] = defaultdict(int)
    for project in projects:
        counts[project_type_of(project)] += 1
    return dict(sorted(counts.items()))


# --------------------------------------------------------------------------- reporting


def _pct(n: int, d: int) -> str:
    return f"{100 * n / d:.0f}%" if d else "-"


def _list(ids: list[str]) -> None:
    for item in ids[:LIST_LIMIT]:
        print(f"    {item}")
    if len(ids) > LIST_LIMIT:
        print(f"    ... {len(ids) - LIST_LIMIT} more")


def report(projects: list[dict], series_docs: dict[str, dict]) -> None:
    total = len(projects)
    cls = classify_series_ids(projects, series_docs)

    print(f"\nProjects: {total}; series docs: {len(series_docs)}")
    for kind, n in type_counts(projects).items():
        print(f"  {kind:<32}{n}")

    print("\nS1  Projects with a seriesId")
    print(f"  with     {len(cls.with_series)} ({_pct(len(cls.with_series), total)})")
    print(f"  without  {len(cls.without_series)} ({_pct(len(cls.without_series), total)})")

    print("\nS2  Distinct seriesIds")
    print(f"  {len(cls.members)}")
    sizes = sorted(cls.members.items(), key=lambda kv: -len(kv[1]))
    for sid, ids in sizes[:LIST_LIMIT]:
        print(f"    {sid}  {len(ids)} project(s)")

    print("\nS3  seriesIds with no series doc  <- typed free text or legacy")
    print(f"  {len(cls.missing_doc)}/{len(cls.members)}")
    _list(cls.missing_doc)

    print("\nS4  Series docs")
    print(f"  with no projectType   {len(cls.untyped_docs)}/{len(series_docs)}  <- hidden from the picker (FR3)")
    print(f"  no project uses them  {len(cls.unused_docs)}/{len(series_docs)}")

    mixed = type_mix(projects)
    print("\nS5  Series whose members span several project types")
    print(f"  {len(mixed)}")
    for sid, kinds in sorted(mixed.items())[:LIST_LIMIT]:
        print(f"    {sid}  {', '.join(sorted(kinds))}")

    shared = cross_owner(projects)
    print("\nS6  Series whose members belong to several owners")
    print(f"  {len(shared)}")
    for sid, who in sorted(shared.items())[:LIST_LIMIT]:
        print(f"    {sid}  {len(who)} owner(s)")


# --------------------------------------------------------------------------- driver


async def _load() -> tuple[list[dict], dict[str, dict]]:
    from app.services.firestore import get_db

    db = get_db()
    projects = []
    async for doc in db.collection("projects").stream():
        data = doc.to_dict() or {}
        projects.append({
            "id": doc.id,
            "seriesId": data.get("seriesId"),
            "projectType": data.get("projectType"),
            "ownerId": data.get("ownerId"),
        })
    series_docs = {}
    async for doc in db.collection("series").stream():
        data = doc.to_dict() or {}
        series_docs[doc.id] = {"projectType": data.get("projectType"), "ownerId": data.get("ownerId")}
    return projects, series_docs


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit project/series membership (read-only).")
    parser.add_argument("--env-file", default=None,
                        help="Read Firestore settings from this dotenv instead of .env (e.g. sandbox/.env)")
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
    projects, series_docs = asyncio.run(_load())
    report(projects, series_docs)


if __name__ == "__main__":
    main()

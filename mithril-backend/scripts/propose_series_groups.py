#!/usr/bin/env python
"""
Propose series for existing projects; a PD approves rows, then `--apply` writes them. (#986)

Existing projects have no `seriesId`. Nothing is grouped automatically (NFR3): this script
only proposes, and writes only the rows a PD marked `approved=yes`.

Dry run (default, writes nothing to Firestore):
  Projects of one owner and one exact project type are grouped when two projects share at least
  two CHARACTER names in their IdConverter glossary. Each group is a proposed new series.
  Legacy series docs with no `projectType` get a proposed type from their members, or `split`
  when the members span several types or owners. Rows go to a CSV the PD edits:
  fill `series_name` (new series) and set `approved` to `yes`.

Apply (`--apply --input <csv>`):
  New row: creates `series/{auto id}` with the PD's `series_name`, `projectType`, `ownerId`, and
  sets `projects.seriesId` on each member that still has none. Legacy row (`series_id` set):
  sets `projectType` and `ownerId` on that series doc when it still has no `projectType`.
  Re-running is safe: projects that gained a `seriesId` since the dry run are skipped.

The CSV holds client project names and character names. It goes to a directory OUTSIDE the
repository; the script refuses a path inside it. Console output carries counts and IDs only.

Usage:
    python scripts/propose_series_groups.py --env-file sandbox/.env --out-dir C:/tmp/series
    python scripts/propose_series_groups.py --env-file sandbox/.env --apply --input C:/tmp/series/proposals.csv
"""

import argparse
import asyncio
import csv
import re
import sys
import unicodedata
from collections import defaultdict
from pathlib import Path

# Allow importing from app/
sys.path.insert(0, str(Path(__file__).parent.parent))

from scripts.audit_series import project_type_of, series_id_of  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]

MIN_SHARED_NAMES = 2
SPLIT = "split"
CSV_NAME = "proposals.csv"
COLUMNS = [
    "proposal_id", "series_id", "owner_id", "project_type", "project_ids", "project_names",
    "shared_names", "file_name_hint", "series_name", "approved",
]
LIST_SEP = "|"


# --------------------------------------------------------------------------- pure helpers


def normalize_name(name: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", name or "")).strip()


def character_names(glossary: list | None) -> set[str]:
    """Korean `name` of each CHARACTER entry in the IdConverter glossary."""
    names: set[str] = set()
    for entry in glossary or []:
        if not isinstance(entry, dict) or str(entry.get("type") or "").upper() != "CHARACTER":
            continue
        name = normalize_name(str(entry.get("name") or ""))
        if name:
            names.add(name)
    return names


def group_projects(projects: list[dict], min_shared: int = MIN_SHARED_NAMES) -> list[dict]:
    """Groups of two or more projects, as `{owner_id, project_type, project_ids, shared_names}`.

    `projects` carry `id`, `ownerId`, `projectType`, `seriesId`, `names` (a set). Projects that
    already have a series are left alone. Grouping stays inside one owner and one exact project
    type; an edge is `min_shared` or more common names (union-find, so A-B and B-C join A-C).
    """
    buckets: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for project in projects:
        if series_id_of(project):
            continue
        buckets[(project.get("ownerId") or "", project_type_of(project))].append(project)

    groups = []
    for (owner, kind), members in sorted(buckets.items()):
        parent = {p["id"]: p["id"] for p in members}

        def find(x: str) -> str:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        for i, a in enumerate(members):
            for b in members[i + 1:]:
                if len(set(a["names"]) & set(b["names"])) >= min_shared:
                    parent[find(a["id"])] = find(b["id"])

        by_root: dict[str, list[dict]] = defaultdict(list)
        for p in members:
            by_root[find(p["id"])].append(p)
        for group in by_root.values():
            if len(group) < 2:
                continue
            group.sort(key=lambda p: p["id"])
            counts: dict[str, int] = defaultdict(int)
            for p in group:
                for n in p["names"]:
                    counts[n] += 1
            shared = sorted(n for n, c in counts.items() if c >= 2)
            groups.append({
                "owner_id": owner,
                "project_type": kind,
                "project_ids": [p["id"] for p in group],
                "project_names": [p.get("name") or "" for p in group],
                "shared_names": shared,
            })
    groups.sort(key=lambda g: (g["owner_id"], g["project_type"], g["project_ids"]))
    return groups


def propose_legacy_type(project_types: list[str]) -> str:
    """All members one type: that type. Otherwise `split` (a PD decides)."""
    kinds = set(project_types)
    return kinds.pop() if len(kinds) == 1 else SPLIT


def file_name_hint(names: list[str]) -> str:
    """Longest common prefix of the project names, minus trailing digits and punctuation.

    A starting point for the series name ("My Novel 1", "My Novel 2" -> "My Novel"), or "".
    """
    names = [normalize_name(n) for n in names if n]
    if len(names) < 2:
        return ""
    first, last = min(names), max(names)
    i = 0
    while i < len(first) and i < len(last) and first[i] == last[i]:
        i += 1
    prefix = re.sub(r"[\s\d\-_.:·#()\[\]ep화권부]+$", "", first[:i], flags=re.IGNORECASE).strip()
    return prefix if len(prefix) >= 2 else ""


def legacy_proposals(projects: list[dict], series_docs: dict[str, dict]) -> list[dict]:
    """One proposal per series doc with no `projectType` that some project uses."""
    members: dict[str, list[dict]] = defaultdict(list)
    for project in projects:
        sid = series_id_of(project)
        if sid and sid in series_docs and not series_docs[sid].get("projectType"):
            members[sid].append(project)

    rows = []
    for sid in sorted(members):
        group = sorted(members[sid], key=lambda p: p["id"])
        owners = {p.get("ownerId") or "" for p in group}
        rows.append({
            "series_id": sid,
            "owner_id": owners.pop() if len(owners) == 1 else SPLIT,
            "project_type": propose_legacy_type([project_type_of(p) for p in group]),
            "project_ids": [p["id"] for p in group],
            "project_names": [p.get("name") or "" for p in group],
            "shared_names": [],
            "series_name": str(series_docs[sid].get("name") or ""),
        })
    return rows


def build_rows(projects: list[dict], series_docs: dict[str, dict]) -> list[dict]:
    """CSV rows: new-series proposals first, then legacy-doc proposals. `approved` starts blank."""
    rows = []
    for group in group_projects(projects):
        rows.append({
            **group,
            "series_id": "",
            "file_name_hint": file_name_hint(group["project_names"]),
            "series_name": "",
        })
    for legacy in legacy_proposals(projects, series_docs):
        rows.append({**legacy, "file_name_hint": ""})
    out = []
    for i, row in enumerate(rows, start=1):
        out.append({
            "proposal_id": f"P{i:03d}",
            "series_id": row["series_id"],
            "owner_id": row["owner_id"],
            "project_type": row["project_type"],
            "project_ids": LIST_SEP.join(row["project_ids"]),
            "project_names": LIST_SEP.join(row["project_names"]),
            "shared_names": LIST_SEP.join(row["shared_names"]),
            "file_name_hint": row["file_name_hint"],
            "series_name": row["series_name"],
            "approved": "",
        })
    return out


def is_approved(row: dict) -> bool:
    return (row.get("approved") or "").strip().lower() == "yes"


def split_ids(value: str) -> list[str]:
    return [v.strip() for v in (value or "").split(LIST_SEP) if v.strip()]


def plan_apply(rows: list[dict], current_series: dict[str, str | None],
               series_docs: dict[str, dict]) -> list[dict]:
    """What `--apply` would do for the approved rows.

    `current_series` is each project's current `seriesId` (None when unset or missing), so a project
    that gained a series since the dry run is skipped. Each action is one of:
      {"action": "create", "proposal_id", "series_name", "project_type", "owner_id", "project_ids"}
      {"action": "type", "proposal_id", "series_id", "project_type", "owner_id"}
      {"action": "skip", "proposal_id", "reason"}
    """
    actions = []
    for row in rows:
        pid = row.get("proposal_id", "")
        if not is_approved(row):
            continue
        kind = (row.get("project_type") or "").strip()
        owner = (row.get("owner_id") or "").strip()
        if not kind or kind == SPLIT or not owner or owner == SPLIT:
            actions.append({"action": "skip", "proposal_id": pid, "reason": "type or owner is not decided"})
            continue
        sid = (row.get("series_id") or "").strip()
        if sid:
            doc = series_docs.get(sid)
            if doc is None:
                actions.append({"action": "skip", "proposal_id": pid, "reason": "series doc is gone"})
            elif doc.get("projectType"):
                actions.append({"action": "skip", "proposal_id": pid, "reason": "series already has a type"})
            else:
                actions.append({"action": "type", "proposal_id": pid, "series_id": sid,
                                "project_type": kind, "owner_id": owner})
            continue
        name = (row.get("series_name") or "").strip()
        if not name:
            actions.append({"action": "skip", "proposal_id": pid, "reason": "series_name is blank"})
            continue
        free = [p for p in split_ids(row.get("project_ids", "")) if p in current_series and not current_series[p]]
        if len(free) < 2:
            actions.append({"action": "skip", "proposal_id": pid, "reason": "fewer than 2 projects still free"})
            continue
        actions.append({"action": "create", "proposal_id": pid, "series_name": name,
                        "project_type": kind, "owner_id": owner, "project_ids": free})
    return actions


def is_inside_repo(path: Path) -> bool:
    try:
        path.resolve().relative_to(REPO_ROOT)
    except ValueError:
        return False
    return True


# --------------------------------------------------------------------------- driver


async def _load() -> tuple[list[dict], dict[str, dict]]:
    from app.services.firestore import get_db, get_id_converter_service

    db = get_db()
    projects = []
    async for doc in db.collection("projects").stream():
        data = doc.to_dict() or {}
        glossary = None
        if not series_id_of(data):
            try:
                glossary = ((await get_id_converter_service().get_data(doc.id)) or {}).get("glossary")
            except Exception as exc:
                print(f"  [warn] {doc.id}: glossary not loadable ({type(exc).__name__})", file=sys.stderr)
        projects.append({
            "id": doc.id,
            "name": data.get("name"),
            "seriesId": data.get("seriesId"),
            "projectType": data.get("projectType"),
            "ownerId": data.get("ownerId"),
            "names": character_names(glossary),
        })
    series_docs = {}
    async for doc in db.collection("series").stream():
        data = doc.to_dict() or {}
        series_docs[doc.id] = {"name": data.get("name"), "projectType": data.get("projectType"),
                               "ownerId": data.get("ownerId")}
    return projects, series_docs


def dry_run(out_dir: Path) -> None:
    projects, series_docs = asyncio.run(_load())
    rows = build_rows(projects, series_docs)
    new = sum(1 for r in rows if not r["series_id"])
    print(f"Projects: {len(projects)}; series docs: {len(series_docs)}")
    print(f"Proposals: {len(rows)} ({new} new series, {len(rows) - new} legacy series docs)")
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / CSV_NAME
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"  wrote {path}")
    print("  Fill series_name (new series) and set approved=yes, then run with --apply --input.")


async def _apply(actions: list[dict]) -> None:
    from google.cloud.firestore import SERVER_TIMESTAMP

    from app.services.firestore import get_db

    db = get_db()
    for act in actions:
        pid = act["proposal_id"]
        if act["action"] == "skip":
            print(f"  {pid}: skipped ({act['reason']})")
        elif act["action"] == "type":
            await db.collection("series").document(act["series_id"]).update({
                "projectType": act["project_type"], "ownerId": act["owner_id"], "updatedAt": SERVER_TIMESTAMP,
            })
            print(f"  {pid}: typed series {act['series_id']} as {act['project_type']}")
        else:
            ref = db.collection("series").document()
            await ref.set({
                "id": ref.id, "name": act["series_name"], "projectType": act["project_type"],
                "ownerId": act["owner_id"], "createdAt": SERVER_TIMESTAMP, "updatedAt": SERVER_TIMESTAMP,
            })
            for project_id in act["project_ids"]:
                await db.collection("projects").document(project_id).update({"seriesId": ref.id})
            print(f"  {pid}: created series {ref.id} with {len(act['project_ids'])} project(s)")


def apply_csv(path: Path) -> None:
    with open(path, newline="", encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    approved = [r for r in rows if is_approved(r)]
    print(f"Rows: {len(rows)}; approved: {len(approved)}")
    projects, series_docs = asyncio.run(_load())
    current = {p["id"]: series_id_of(p) for p in projects}
    actions = plan_apply(rows, current, series_docs)
    asyncio.run(_apply(actions))


def main() -> None:
    parser = argparse.ArgumentParser(description="Propose series for existing projects; apply approved rows.")
    parser.add_argument("--env-file", default=None,
                        help="Read Firestore settings from this dotenv instead of .env (e.g. sandbox/.env)")
    parser.add_argument("--out-dir", default=None,
                        help="Dry run: write proposals.csv here. Must be outside the repository.")
    parser.add_argument("--apply", action="store_true", help="Write the approved rows of --input to Firestore")
    parser.add_argument("--input", default=None, help="--apply: the CSV a PD approved")
    args = parser.parse_args()

    if args.apply:
        if not args.input:
            parser.error("--apply needs --input")
        path = Path(args.input)
        if is_inside_repo(path):
            parser.error(f"--input {path}: inside the repository; the CSV holds client text")
    else:
        if not args.out_dir:
            parser.error("the dry run needs --out-dir")
        out_dir = Path(args.out_dir)
        if is_inside_repo(out_dir):
            parser.error(f"--out-dir {out_dir}: inside the repository; the CSV holds client text")
    if args.env_file:
        # Before anything imports app.config: get_settings() is lru_cached, and process env
        # outranks the `.env` file pydantic-settings reads, so these values win.
        from dotenv import load_dotenv

        if not load_dotenv(args.env_file, override=True):
            parser.error(f"--env-file {args.env_file}: not found or empty")
    from app.config import get_settings

    print(f"Reading Firestore project: {get_settings().firebase_project_id}")

    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if args.apply:
        apply_csv(path)
    else:
        dry_run(out_dir)


if __name__ == "__main__":
    main()

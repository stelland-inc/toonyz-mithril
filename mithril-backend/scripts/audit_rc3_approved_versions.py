#!/usr/bin/env python
"""
Read-only audit: RC3 approvals for the #1104 sandbox walk (plan step 8).

No writes, no provider calls, no spend. Finds, on the connected Firestore:

  - script runs        projects/{p}/rc3Runs/{r}
  - directions         .../rc3Runs/{r}/directions/{d}
  - storyboard frames  .../directions/{d}/storyboards/{s}/frames/{shot}

that carry an approval, and sorts them into the walk's cases:

  approved            the approval still matches (script/direction: digest; frame: image key)
  approved_earlier    the text was edited, or the frame redrawn, after the approval

For each one it works out what the page should show, with the same rules as the frontend helper
(`src/components/Mithril/Rc3Script/utils/revision.ts`, spec D2-D6): the current and approved
version ("v{n}" / "Image {n}"), or "fallback" when the log or the draw times can't back a number.
A frame's "approved" here means only that the keys match; the page also needs the image to be
current for its text, which this script doesn't check.

Sandbox only: `scripts/_sandbox.prepare()` loads `sandbox/.env` and runs the sandbox guard before any `app`
import, as the other sandbox scripts do. The guard confirms the process is the Sandbox (the settings refuse the
sandbox's switches otherwise) and stops the script if the env could reach production.

Usage (from mithril-backend/):
    python scripts/audit_rc3_approved_versions.py
    python scripts/audit_rc3_approved_versions.py --all
    python scripts/audit_rc3_approved_versions.py --env-file sandbox/.env
"""

import argparse
import asyncio
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent.parent))

# --------------------------------------------------------------------------- the frontend rules


def _ms(at: Any) -> int | None:
    """A Firestore time as epoch millis; anything else (missing, unknown shape) is no time."""
    if isinstance(at, datetime):
        return int(at.timestamp() * 1000)
    return None


def doc_versions(current: str | None, edits: list[dict[str, Any]] | None) -> list[dict[str, Any]] | None:
    """`docVersions`: saves grouped by (base, new, time); digest-neutral saves skipped; None on a broken chain."""
    if not current:
        return None
    if not edits:
        return [{"n": 1, "digest": current, "at": None}]
    versions: list[dict[str, Any]] = [{"n": 1, "digest": edits[0].get("baseDigest"), "at": None}]
    i = 0
    while i < len(edits):
        first = edits[i]
        key = (first.get("baseDigest"), first.get("newDigest"), _ms(first.get("at")))
        j = i + 1
        while j < len(edits) and (edits[j].get("baseDigest"), edits[j].get("newDigest"), _ms(edits[j].get("at"))) == key:
            j += 1
        i = j
        base, new, at = key
        if new == base:
            continue
        last = versions[-1]
        if base != last["digest"]:
            return None
        versions.append({"n": last["n"] + 1, "digest": new, "at": at})
    return versions if versions[-1]["digest"] == current else None


def version_of_digest(versions: list[dict[str, Any]], digest: str | None, approved_at: Any, counts: bool) -> int | None:
    """`versionOfDigest`: the current version when the approval counts, else the newest match at or before it."""
    if not versions:
        return None
    if counts:
        return versions[-1]["n"]
    approved_ms = _ms(approved_at)
    if approved_ms is None or not digest:
        return None
    same = [v for v in versions if v["digest"] == digest]
    if any(v["n"] != 1 and v["at"] is None for v in same):
        return None
    candidates = [v for v in same if (v["n"] == 1 if v["at"] is None else v["at"] <= approved_ms)]
    return candidates[-1]["n"] if candidates else None


def frame_images(frame: dict[str, Any]) -> dict[str, int] | None:
    """`frameImages`: imageKey -> number, by drawnAt then key; None on a missing time or a repeated key."""
    draws: list[tuple[str, str | None]] = []
    if frame.get("imageKey"):
        draws.append((frame["imageKey"], frame.get("drawnAt")))
    for entry in frame.get("history") or []:
        draws.append((entry.get("imageKey"), entry.get("drawnAt")))
    if any(not at or not key for key, at in draws):
        return None
    if len({key for key, _ in draws}) != len(draws):
        return None
    ordered = sorted(draws, key=lambda d: (d[1], d[0]))
    return {key: n for n, (key, _) in enumerate(ordered, start=1)}


def _label(prefix: str, n: int | None) -> str:
    return f"{prefix}{n}" if n is not None else "-"


def doc_row(kind: str, path: str, approval_digest: str | None, current: str | None, doc: dict[str, Any]) -> dict[str, Any]:
    approval = doc.get("approval") or {}
    counts = bool(approval_digest) and approval_digest == current
    versions = doc_versions(current, doc.get("edits"))
    cur = versions[-1]["n"] if versions else None
    appr = version_of_digest(versions or [], approval_digest, approval.get("approvedAt"), counts)
    return {
        "kind": kind,
        "case": "approved" if counts else "approved_earlier",
        "edits": len(doc.get("edits") or []),
        "current": _label("v", cur),
        "approved": _label("v", appr),
        "shows": "numbers" if cur is not None and appr is not None else "fallback",
        "by": (approval.get("approvedBy") or {}).get("name") or "",
        "path": path,
    }


def frame_row(path: str, frame: dict[str, Any]) -> dict[str, Any]:
    approval = frame.get("approval") or {}
    key = approval.get("imageKey")
    counts = bool(key) and key == frame.get("imageKey")
    images = frame_images(frame)
    cur = images.get(frame.get("imageKey")) if images else None
    appr = cur if counts else (images.get(key) if images else None)
    in_list = any(e.get("imageKey") == key and e.get("imageUrl") for e in frame.get("history") or []) or counts
    return {
        "kind": "frame",
        "case": "approved" if counts else "approved_earlier",
        "edits": len(frame.get("history") or []),
        "current": _label("Image ", cur),
        "approved": _label("Image ", appr),
        "shows": ("numbers" if cur is not None and appr is not None else "fallback")
        + ("" if in_list else ", approved image not in Earlier images"),
        "by": (approval.get("approvedBy") or {}).get("name") or "",
        "path": path,
    }


# --------------------------------------------------------------------------- the walk


async def audit(show_all: bool) -> None:
    from app.services.firestore import get_db

    db = get_db()
    rows: list[dict[str, Any]] = []

    async for snap in db.collection_group("rc3Runs").stream():
        run = snap.to_dict() or {}
        if run.get("approval"):
            rows.append(doc_row("script", snap.reference.path, run["approval"].get("scriptDigest"),
                                (run.get("views") or {}).get("scriptDigest"), run))
    async for snap in db.collection_group("directions").stream():
        if "/rc3Runs/" not in snap.reference.path:
            continue
        doc = snap.to_dict() or {}
        if doc.get("approval"):
            rows.append(doc_row("direction", snap.reference.path, doc["approval"].get("directionDigest"),
                                doc.get("directionDigest"), doc))
    async for snap in db.collection_group("frames").stream():
        if "/rc3Runs/" not in snap.reference.path:
            continue
        frame = snap.to_dict() or {}
        if frame.get("approval"):
            rows.append(frame_row(snap.reference.path, frame))

    print(f"Approved RC3 documents: {len(rows)}")
    for kind in ("script", "direction", "frame"):
        mine = [r for r in rows if r["kind"] == kind]
        earlier = [r for r in mine if r["case"] == "approved_earlier"]
        fallback = [r for r in mine if r["shows"].startswith("fallback")]
        print(f"  {kind:<10} {len(mine):>5} approved, {len(earlier):>4} approved earlier, {len(fallback):>4} fallback")

    # The walk needs: each kind approved earlier, one script approved and never edited, and any fallback.
    picks: list[dict[str, Any]] = []
    if show_all:
        picks = rows
    else:
        for kind in ("script", "direction", "frame"):
            mine = [r for r in rows if r["kind"] == kind]
            picks += [r for r in mine if r["case"] == "approved_earlier" and r["shows"] == "numbers"][:2]
            picks += [r for r in mine if r["shows"].startswith("fallback")][:2]
        picks += [r for r in rows if r["kind"] == "script" and r["case"] == "approved" and r["edits"] == 0][:1]

    if not picks:
        print("\nNo candidates for the walk.")
        return
    print(f"\n{'kind':<10}{'case':<18}{'edits':>6}  {'current':<9}{'approved':<9}{'shows':<12}{'by':<14}path")
    for r in picks:
        print(f"{r['kind']:<10}{r['case']:<18}{r['edits']:>6}  {r['current']:<9}{r['approved']:<9}"
              f"{r['shows']:<12}{r['by'][:13]:<14}{r['path']}")
    print("\n'edits' is the edit-log length for a script or direction, and the history length for a frame.")


def main() -> None:
    parser = argparse.ArgumentParser(description="RC3 approved-version audit for #1104 (read-only).")
    parser.add_argument("--all", action="store_true", help="List every approved document, not only walk candidates")
    parser.add_argument("--env-file", default=None, help="The sandbox dotenv (default: sandbox/.env)")
    args = parser.parse_args()

    from scripts import _sandbox

    # The guard runs before any app import: it confirms the Sandbox, or stops the script.
    _sandbox.prepare(args.env_file or _sandbox.DEFAULT_ENV_FILE, require_user=False, require_backend=False)
    from app.config import get_settings

    print(f"Reading Firestore project: {get_settings().firebase_project_id}")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    asyncio.run(audit(args.all))


if __name__ == "__main__":
    main()

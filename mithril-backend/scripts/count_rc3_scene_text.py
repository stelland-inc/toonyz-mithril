"""#1037 step 1: how many written lines does the scene-text finder see in real RC3 runs?

Free and read only: Firestore reads, no model call, no write, no S3. For every RC3 run it
runs ``rc3_scene_text.find`` on the run's script and reports lines, items, the shots that would
show each line (from the run's newest direction, when there is one), and *candidate misses*:
beats that mention a written object (쪽지 / 편지 / 메모 / 문자 / 간판 ...) but produced no entry.
Check the misses by eye.

    python scripts/count_rc3_scene_text.py --env-file sandbox/.env                  # all projects
    python scripts/count_rc3_scene_text.py --env-file .env --project nlfRNvVcy4gqz2V8fUke
    python scripts/count_rc3_scene_text.py --env-file sandbox/.env --out <path>.json
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass

WRITTEN_OBJECTS = ("쪽지", "편지", "메모", "문자", "간판", "표지판", "명패", "엽서", "메시지", "카톡", "일기")


def summarize_run(
    script: dict[str, Any] | None,
    item_refs: dict[str, list[str]] | None,
    direction: dict[str, Any] | None,
) -> dict[str, Any]:
    """Lines, shots and candidate misses for one run. Pure."""
    from app.core import rc3_scene_text as st
    from app.prompts.rc3 import contracts

    if not script or not script.get("scenes"):
        return {"lines": [], "misses": []}
    entries = st.find(script, item_refs)
    lines = []
    for e in entries:
        shots = st.shots_for(e, direction) if direction else None
        lines.append({**e, "shots": shots})
    hit = {e["beatId"] for e in entries}
    misses = [
        {"beatId": b.get("beat_id"), "text": b.get("text")}
        for b in contracts.beats(script)
        if b.get("beat_id") not in hit and any(w in (b.get("text") or "") for w in WRITTEN_OBJECTS)
    ]
    return {"lines": lines, "misses": misses}


async def _runs(project_ids: list[str] | None):
    from app.services.firestore import get_db

    db = get_db()
    if project_ids:
        for pid in project_ids:
            async for snap in db.collection("projects").document(pid).collection("rc3Runs").stream():
                yield pid, snap
    else:
        async for snap in db.collection_group("rc3Runs").stream():
            yield snap.reference.parent.parent.id, snap


async def _newest_direction(snap) -> dict[str, Any] | None:
    best = None
    async for d in snap.reference.collection("directions").stream():
        doc = d.to_dict() or {}
        stamp = str(d.create_time or "")
        if doc.get("direction") and (best is None or stamp > best[0]):
            best = (stamp, doc["direction"])
    return best[1] if best else None


async def main(args: argparse.Namespace) -> int:
    from app.config import get_settings

    print(f"Firestore project: {get_settings().firebase_project_id}")
    report = []
    async for project_id, snap in _runs(args.project):
        run = snap.to_dict() or {}
        if not run.get("script"):
            continue
        summary = summarize_run(run["script"], run.get("sourceItemRefs"), await _newest_direction(snap))
        row = {"project": project_id, "run": snap.id, **summary}
        report.append(row)
        shots = sum(len(l["shots"] or []) for l in summary["lines"])
        no_item = sum(1 for l in summary["lines"] if not l["itemId"])
        print(
            f"{project_id}/{snap.id}: lines={len(summary['lines'])} shots={shots} "
            f"no_item={no_item} misses={len(summary['misses'])}"
        )
        for l in summary["lines"]:
            print(f"  + {l['beatId']} item={l['itemId'] or '-'} shots={l['shots']} {l['text']!r}")
        for m in summary["misses"]:
            print(f"  ? {m['beatId']} {m['text']!r}")
    print(
        f"runs={len(report)} lines={sum(len(r['lines']) for r in report)} "
        f"misses={sum(len(r['misses']) for r in report)}"
    )
    if args.out:
        Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--env-file", default=None)
    parser.add_argument("--project", action="append", default=None, help="repeatable; default all projects")
    parser.add_argument("--out", default=None)
    return parser.parse_args()


if __name__ == "__main__":
    _args = _parse_args()
    if _args.env_file:
        from dotenv import load_dotenv

        if not load_dotenv(_args.env_file, override=True):
            raise SystemExit(f"--env-file {_args.env_file}: not found or empty")
    raise SystemExit(asyncio.run(main(_args)))

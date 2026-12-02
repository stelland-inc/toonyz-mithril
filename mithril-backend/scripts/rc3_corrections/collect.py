"""#1072 O1: write one row per corrected beat to ``.rc3_corrections/corrections.jsonl``.

Read-only against the sandbox's Firestore and S3 (spec S6, S10). A beat is corrected when its final text or
speaker differs from the model's (S4); a run counts as approved when its approval still matches its script (S5).

    .venv/bin/python -m scripts.rc3_corrections.collect [--project PROJECT_ID]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from scripts import _sandbox

OUT_DIR = _sandbox.BACKEND_ROOT / ".rc3_corrections"
CORRECTIONS = "corrections.jsonl"


def beats_by_id(script: dict[str, Any] | None) -> dict[str, tuple[dict, dict]]:
    """``{beat_id: (scene, beat)}`` for a script; tolerates a malformed one."""
    found: dict[str, tuple[dict, dict]] = {}
    scenes = script.get("scenes") if isinstance(script, dict) else None
    for scene in scenes if isinstance(scenes, list) else []:
        if not isinstance(scene, dict):
            continue
        for beat in scene.get("beats") or []:
            if isinstance(beat, dict) and beat.get("beat_id"):
                found[str(beat["beat_id"])] = (scene, beat)
    return found


def speaker_of(beat: dict) -> str | None:
    refs = beat.get("actor_refs") or []
    return refs[0] if len(refs) == 1 else None


def is_approved(run: dict[str, Any]) -> bool:
    """Approved as the script now stands: ``approval.scriptDigest`` equals ``views.scriptDigest``."""
    digest = (run.get("views") or {}).get("scriptDigest")
    return bool(digest) and (run.get("approval") or {}).get("scriptDigest") == digest


def edit_facts(edits: list[dict], beat_id: str) -> tuple[str | None, str | None, list[str]]:
    """The latest category, the latest non-empty reason, and the editors' IDs for one beat.

    Only edits after the beat's last reset count (S4): a reset puts the model's text back, so an editor whose edit
    was reset did not correct the model and must not count toward the PD threshold.
    """
    category = reason = None
    editors: list[str] = []
    for edit in edits:
        if not isinstance(edit, dict):
            continue
        kind = edit.get("kind")
        if kind == "reset_all" or (kind == "reset_beat" and edit.get("beatId") == beat_id):
            category = reason = None
            editors = []
            continue
        if edit.get("beatId") != beat_id or kind != "edit":
            continue
        if edit.get("category"):
            category = edit["category"]
        if (edit.get("reason") or "").strip():
            reason = edit["reason"].strip()
        editor = (edit.get("by") or {}).get("id")
        if editor and editor not in editors:
            editors.append(editor)
    return category, reason, editors


def corrected_beats(run: dict[str, Any], project_id: str, run_id: str, paragraphs: dict[str, str]) -> list[dict]:
    model = beats_by_id(run.get("modelScript"))
    final = beats_by_id(run.get("script"))
    edits = [e for e in run.get("edits") or [] if isinstance(e, dict)]
    approved = is_approved(run)
    rows = []
    order = list(final)
    for beat_id, (scene, beat) in final.items():
        if beat_id not in model:
            continue
        before = model[beat_id][1]
        if beat.get("text") == before.get("text") and speaker_of(beat) == speaker_of(before):
            continue
        category, reason, editors = edit_facts(edits, beat_id)
        refs = list(beat.get("source_refs") or [])
        at = order.index(beat_id)
        neighbours = [
            {"beatId": n, "speaker": speaker_of(final[n][1]), "text": final[n][1].get("text")}
            for n in order[max(0, at - 2) : at] + order[at + 1 : at + 3]
            if final[n][0] is scene
        ]
        rows.append(
            {
                "correctionId": f"{project_id}/{run_id}/{beat_id}",
                "projectId": project_id,
                "runId": run_id,
                "beatId": beat_id,
                "kind": beat.get("kind"),
                "speakerBefore": speaker_of(before),
                "speakerAfter": speaker_of(beat),
                "textBefore": before.get("text"),
                "textAfter": beat.get("text"),
                "locationRef": scene.get("location_ref"),
                "timeContext": scene.get("time_context"),
                "sourceRefs": refs,
                "paragraphs": {ref: paragraphs[ref] for ref in refs if ref in paragraphs},
                "neighbours": neighbours,
                "pdCategory": category,
                "pdReason": reason,
                "editors": editors,
                "approved": approved,
            }
        )
    return rows


async def _runs(db, project: str | None):
    if project:
        async for doc in db.collection("projects").document(project).collection("rc3Runs").stream():
            yield project, doc.id, doc.to_dict() or {}
        return
    async for doc in db.collection_group("rc3Runs").stream():
        yield doc.reference.parent.parent.id, doc.id, doc.to_dict() or {}


async def collect(project: str | None, out: Path) -> dict[str, int]:
    from app.core.rc3_script import paragraph_split_mode, split_paragraphs
    from app.services.firestore import get_db
    from app.services.s3 import download_text_object

    stats = {"runs": 0, "with_modelScript": 0, "with_edits": 0, "corrected": 0, "approved": 0, "source_missing": 0}
    rows: list[dict] = []
    async for project_id, run_id, run in _runs(get_db(), project):
        stats["runs"] += 1
        if not run.get("modelScript"):
            continue
        stats["with_modelScript"] += 1
        if run.get("edits"):
            stats["with_edits"] += 1
        # Read the source only for runs that have something corrected.
        if not run.get("script") or run.get("script") == run.get("modelScript"):
            continue
        paragraphs: dict[str, str] = {}
        s3_key = (run.get("source") or {}).get("s3Key")
        if s3_key:
            try:
                text = await download_text_object(s3_key)
                paragraphs = {p["id"]: p["text"] for p in split_paragraphs(text, paragraph_split_mode(run))}
            except Exception as exc:  # a missing source leaves the paragraphs out; the row is still useful
                print(f"  warning: {project_id}/{run_id}: source not read ({exc})", file=sys.stderr)
                stats["source_missing"] += 1
        else:
            stats["source_missing"] += 1
        rows.extend(corrected_beats(run, project_id, run_id, paragraphs))
    stats["corrected"] = len(rows)
    stats["approved"] = sum(1 for r in rows if r["approved"])
    out.mkdir(parents=True, exist_ok=True)
    with (out / CORRECTIONS).open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project", help="only this project ID")
    parser.add_argument("--env-file", default=_sandbox.DEFAULT_ENV_FILE)
    parser.add_argument("--out", type=Path, default=OUT_DIR)
    args = parser.parse_args()
    sandbox = _sandbox.prepare(args.env_file, require_user=False)
    stats = asyncio.run(collect(args.project, args.out))
    print(f"sandbox project: {sandbox.project_id}")
    print(f"runs read:               {stats['runs']}")
    print(f"runs with a modelScript: {stats['with_modelScript']}")
    print(f"runs with edits:         {stats['with_edits']}")
    print(f"corrected beats:         {stats['corrected']}")
    print(f"  of those approved:     {stats['approved']}")
    if stats["source_missing"]:
        print(f"runs whose source was not read: {stats['source_missing']}")
    print(f"wrote {args.out / CORRECTIONS}")


if __name__ == "__main__":
    main()

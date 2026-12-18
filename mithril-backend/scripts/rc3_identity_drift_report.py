#!/usr/bin/env python
"""
CC-10 (G-20): the identity drift report of one episode's keyframes, its offline scoring, and its calibration (AUC).

  report  Read only, no spend. Reads the ``identityScore`` each keyframe recorded (``rc4_identity_drift_enabled``; a
          shadow metric that never gates anything) and prints the score distribution (all, solo frames, frames shared
          by two or more people), why people went unscored, and each person's drift across the shots in order: their
          scores shot by shot, first to last, the largest drop between two consecutive scored shots, and the spread. A
          frame whose score belongs to a picture it no longer shows is left out and listed.
  score   PAID (audit T-15; only on an approved run card): scores keyframes that were already drawn, without drawing
          anything, from what each frame doc kept (its picture, ``references`` and ``identityRefs``): one identity crop
          call and one embedding per person, one embedding per face crop picture. The scores go to a local JSON file
          (``--out``), never to the frames; the face crop embeddings are cached in a local file (``--cache``). It
          refuses to run without ``--confirm-paid`` and stops after ``--max-frames``. The crop calls are booked on the
          credits ledger only with ``--user`` (the run card's ledger owner).
  auc     No spend. Whether the score separates known-good from known-bad: reads scored frames (``--frames``) and the
          owner's labels (CSV: shot_id, entity_id, label with 1 = the right person looking as approved, 0 = another
          person or drifted) and prints the AUC. The audit's bar is 0.8, and any gate still needs the owner's word.

Read the numbers as a measurement, not a verdict. In a shared frame the crop call may have boxed another person's face.

Usage:
    python scripts/rc3_identity_drift_report.py report --env-file sandbox/.env \\
        --project P --run R --direction D --storyboard S [--json out.json]
    python scripts/rc3_identity_drift_report.py report --frames frames.json [--json out.json]
    python scripts/rc3_identity_drift_report.py score --env-file sandbox/.env --project P --run R --direction D \\
        --storyboard S --out scored.json --cache embeddings.json --max-frames 30 [--user U] --confirm-paid
    python scripts/rc3_identity_drift_report.py auc --frames scored.json --labels labels.csv
"""

import argparse
import asyncio
import csv
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent.parent))

from app.core import rc4_identity_drift as drift  # noqa: E402

IDS = ("project", "run", "direction", "storyboard")


def report_of(frames: list[dict[str, Any]]) -> dict[str, Any]:
    """The report of frame docs in shot order (each with its ``shotId``)."""
    return drift.episode_report([(str(f.get("shotId") or ""), f) for f in frames])


def _number(value: Any) -> str:
    return f"{value:.3f}" if isinstance(value, int | float) else "-"


def _line(label: str, summary: dict[str, Any]) -> str:
    if not summary.get("count"):
        return f"{label}: no scores"
    return (f"{label}: {summary['count']} scores, min {_number(summary['min'])}, median {_number(summary['median'])}, "
            f"mean {_number(summary['mean'])}, max {_number(summary['max'])} (p10 {_number(summary['p10'])}, "
            f"p90 {_number(summary['p90'])})")


def text_of(report: dict[str, Any]) -> str:
    """The report as plain text for a person to read."""
    out = [
        "Identity drift report (CC-10, shadow: it records and never gates)",
        f"Frames: {report['frames']}, scored {report['scoredFrames']}, no score {len(report['noScore'])}, "
        f"score of an older picture {len(report['notCurrent'])}",
        _line("All", report["distribution"]),
        _line("Solo frames", report["solo"]),
        _line("Shared frames (the face may be another person's)", report["shared"]),
        "Histogram (0.0-0.1 ... 0.9-1.0): " + " ".join(str(n) for n in report["distribution"]["histogram"]),
    ]
    if report["unscored"]:
        out.append("Not scored: " + ", ".join(f"{k} {v}" for k, v in report["unscored"].items()))
    for person in report["people"]:
        d = person["drift"]
        out.append("")
        out.append(f"{person['name']} ({person['entityId']})")
        out.append("  " + _line("scores", d["summary"]))
        if "firstToLast" in d:
            drop = d["largestDrop"]
            out.append(f"  first to last {d['firstToLast']:+.3f}; largest drop {drop['by']:+.3f} from {drop['from']} to "
                       f"{drop['to']}; spread (stdev) {d['stdev']:.3f}")
        for shot in person["shots"]:
            shared = " (shared)" if shot["castSize"] > 1 else ""
            out.append(f"  {shot['shotId']}: {shot['score']:.3f}{shared}")
        for miss in person["unscored"]:
            out.append(f"  {miss['shotId']}: not scored ({miss['reason']})")
    return "\n".join(out)


# --- offline scoring (paid) -----------------------------------------------------------------------------------------------


class LocalCache:
    """The face crop embeddings in a local JSON file, in place of ``projects/{p}/rc4IdentityEmbeddings``: the offline
    run writes nothing to Firestore."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.docs: dict[str, dict[str, Any]] = json.loads(path.read_text()) if path.exists() else {}

    async def get_identity_embedding(self, project_id: str, key: str) -> dict[str, Any] | None:
        return self.docs.get(key)

    async def set_identity_embedding(self, project_id: str, key: str, fields: dict[str, Any]) -> None:
        self.docs[key] = dict(fields)
        self.path.write_text(json.dumps(self.docs))


def plan(frames: list[dict[str, Any]], max_frames: int) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """The frames the offline run scores (at most ``max_frames``, in order) and the most calls it can make."""
    chosen: list[dict[str, Any]] = []
    faces: set[str] = set()
    people = 0
    for frame in frames:
        inputs = drift.offline_inputs(frame)
        if inputs is None:
            continue
        if len(chosen) >= max_frames:
            break
        candidates = [p for p in drift.people(inputs["references"], inputs["chosen"], inputs["face_hidden"], None)
                      if p.get("faceRef")]
        people += len(candidates)
        faces.update(p["faceRef"] for p in candidates)
        chosen.append(frame)
    from app.services.rc3_identity_assets import CROP_ATTEMPTS

    return chosen, {"frames": len(chosen), "people": people, "maxCropCalls": people * CROP_ATTEMPTS,
                    "maxEmbedCalls": people + len(faces)}


async def score_frames(frames: list[dict[str, Any]], *, project_id: str, cache: Any, job: Any,
                       names: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """Each frame with the ``identityScore`` of its picture, scored now (the frames themselves are not written)."""
    from app.services import rc4_identity_drift as service

    out = []
    for frame in frames:
        inputs = drift.offline_inputs(frame)
        if inputs is None:
            out.append(dict(frame))
            continue
        try:
            image = await service.download(frame["imageUrl"])
        except Exception as exc:  # noqa: BLE001 - this frame is left unscored; the run goes on
            print(f"{frame.get('shotId')}: picture not readable ({type(exc).__name__}); not scored", file=sys.stderr)
            out.append(dict(frame))
            continue
        record = await service.score_frame(
            cache, job, project_id, image_key=frame["imageKey"], image_bytes=image, references=inputs["references"],
            chosen=inputs["chosen"], face_hidden=inputs["face_hidden"], names=names)
        out.append({**frame, drift.FIELD: record})
    return out


def read_labels(path: str) -> dict[tuple[str, str], bool]:
    labels: dict[tuple[str, str], bool] = {}
    with open(path, newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            value = str(row.get("label") or "").strip()
            if value in ("1", "0"):
                labels[(str(row.get("shot_id") or "").strip(), str(row.get("entity_id") or "").strip())] = value == "1"
    return labels


# --- the command line -----------------------------------------------------------------------------------------------------


async def _read(args: argparse.Namespace) -> list[dict[str, Any]]:
    from app.services.firestore import get_rc3_run_service

    return await get_rc3_run_service().list_frames(args.project, args.run, args.direction, args.storyboard)


def _frames(parser: argparse.ArgumentParser, args: argparse.Namespace) -> list[dict[str, Any]]:
    if getattr(args, "frames", None):
        frames = json.loads(Path(args.frames).read_text())
        if not isinstance(frames, list):
            parser.error("--frames: expected a JSON list of frame docs")
        return frames
    if any(not getattr(args, n, None) for n in IDS):
        parser.error("give --frames, or all of --project --run --direction --storyboard")
    if args.env_file:
        from dotenv import load_dotenv

        if not load_dotenv(args.env_file, override=True):
            parser.error(f"--env-file {args.env_file}: not found or empty")
    return asyncio.run(_read(args))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CC-10 identity drift: report, offline score (paid), AUC.")
    sub = parser.add_subparsers(dest="command", required=True)
    rep = sub.add_parser("report", help="read only, no spend")
    sco = sub.add_parser("score", help="PAID: only on an approved run card")
    for p in (rep, sco):
        p.add_argument("--env-file")
        for name in IDS:
            p.add_argument(f"--{name}")
        p.add_argument("--frames", help="a JSON list of frame docs (with shotId), in shot order")
    rep.add_argument("--json", help="also write the report as JSON here")
    sco.add_argument("--out", help="the scored frames, as a local JSON list")
    sco.add_argument("--cache", help="a local JSON file for the face crop embeddings")
    sco.add_argument("--max-frames", type=int, default=30)
    sco.add_argument("--user", help="book the crop calls on the credits ledger under this user")
    sco.add_argument("--confirm-paid", action="store_true", help="the owner approved this run's card")
    sco.add_argument("--dry-run", action="store_true", help="$0: print what would be scored and the most calls, then stop")
    auc_p = sub.add_parser("auc", help="no spend")
    auc_p.add_argument("--frames", required=True)
    auc_p.add_argument("--labels", required=True)
    args = parser.parse_args(argv)

    if args.command == "auc":
        frames = _frames(parser, args)
        pairs = drift.labelled([(str(f.get("shotId") or ""), f) for f in frames], read_labels(args.labels))
        value = drift.auc(pairs)
        good = sum(1 for _, ok in pairs if ok)
        print(f"Labelled scores: {len(pairs)} ({good} good, {len(pairs) - good} bad)")
        if value is None:
            print("AUC: not measurable (needs both good and bad labelled scores)")
            return 1
        verdict = "reaches" if value >= drift.AUC_READY else "does not reach"
        print(f"AUC: {value:.3f} ({verdict} the audit's {drift.AUC_READY}; a gate still needs the owner's word)")
        return 0

    if args.command == "score" and args.dry_run:
        frames, bound = plan(_frames(parser, args), max(1, args.max_frames))
        print(f"Dry run, no call made: {bound['frames']} frames could be scored ({', '.join(str(f.get('shotId')) for f in frames)}), "
              f"{bound['people']} people: at most {bound['maxCropCalls']} crop calls and {bound['maxEmbedCalls']} embeddings")
        return 0

    if args.command == "score":
        if not args.out or not args.cache:
            parser.error("score needs --out and --cache")
        if not args.confirm_paid:
            parser.error("score makes paid crop and embedding calls: run it only on an approved run card, with "
                         "--confirm-paid")
        if args.max_frames < 1:
            parser.error("--max-frames must be at least 1")
        if not args.project:
            parser.error("--project is needed (the crop calls' record path)")
        frames, bound = plan(_frames(parser, args), args.max_frames)
        print(f"Scoring {bound['frames']} frames, {bound['people']} people: at most {bound['maxCropCalls']} crop "
              f"calls and {bound['maxEmbedCalls']} embeddings", file=sys.stderr)
        job = None
        if args.user:
            from app.services.rc3_identity_assets import ledger_job

            job = ledger_job(f"cc10-offline-{args.run or 'frames'}", args.user, args.project, kind="rc4_identity_drift")
        scored = asyncio.run(score_frames(frames, project_id=args.project, cache=LocalCache(Path(args.cache)), job=job))
        Path(args.out).write_text(json.dumps(scored, ensure_ascii=False, indent=2, default=str))
        print(text_of(report_of(scored)))
        return 0

    report = report_of(_frames(parser, args))
    if args.json:
        Path(args.json).write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(text_of(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())

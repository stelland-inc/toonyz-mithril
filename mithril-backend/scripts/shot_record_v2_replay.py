"""Offline replay of the shadow shot record v2 (``rc4_shot_record_v2``) and its comparison with the requests that were sent.

No model call, no picture, no clip: it reads stored documents only and writes JSON files.

Two ways in:

- ``--firestore``: a Firestore emulator seeded from an export (``FIRESTORE_EMULATOR_HOST`` and ``FIREBASE_PROJECT_ID`` set by
  the caller, never a live project). The record is gathered by the app's own service (``rc4_shot_record_v2.gather``: names,
  storyboard edits, approved place records with the Step 3 heights, identity records, stored keyframes and clips), so the
  place plan is solved as the keyframe worker solved it.
- ``--direction-json`` (with ``--storyboard-json`` and ``--names-json``): a Direction and storyboard kept as files (paid
  text-stage tests). No place record, no generated picture: what needs them is reported NOT_AVAILABLE.

The switches the workers read come from the environment of this process (the caller sets the run's own values here only).

    FIRESTORE_EMULATOR_HOST=127.0.0.1:8790 FIREBASE_PROJECT_ID=demo-ux \\
        python scripts/shot_record_v2_replay.py --firestore --project P --run R --direction D --storyboard S \\
        --label demo --out ../docs/audit/shot-record-v2
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def _write(out: Path, label: str, record: dict[str, Any] | None, result: dict[str, Any] | None, extra: dict[str, Any]) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{label}.record.json").write_text(json.dumps(record, ensure_ascii=False, indent=1, default=str))
    (out / f"{label}.compare.json").write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str))
    summary = {
        "label": label, **extra,
        "schema": (record or {}).get("schema"), "built": (record or {}).get("built"), "complete": (record or {}).get("complete"),
        "counts": (record or {}).get("counts"), "visibility": (record or {}).get("visibility"), "unbuilt": (record or {}).get("unbuilt"), "limits": (record or {}).get("limits"),
        "compare": None if result is None else {"counts": result["counts"], "byClass": result["byClass"],
                                                "unexplained": len(result["unexplained"])},
    }
    (out / f"{label}.summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1, default=str))
    print(json.dumps(summary, ensure_ascii=False, default=str))


async def _from_firestore(args: argparse.Namespace) -> None:
    from app.core import rc3_state_v2
    from app.core import rc4_shot_record_compare as compare
    from app.core import rc4_shot_record_v2 as core
    from app.services import rc4_shot_record_v2 as service
    from app.services.firestore import get_rc3_run_service

    if not os.environ.get("FIRESTORE_EMULATOR_HOST"):
        raise SystemExit("--firestore reads an emulator only: set FIRESTORE_EMULATOR_HOST")
    rc3_state_v2.register_readers()
    runs = get_rc3_run_service()
    started = time.perf_counter()
    inputs = await service.gather(runs, args.project, args.run, args.direction, storyboard_id=args.storyboard)
    gathered = time.perf_counter()
    record = core.build(inputs) if inputs is not None else None
    built = time.perf_counter()
    result = compare.compare(record, inputs.observed, core._beats(inputs.script)) if record else None
    size = len(json.dumps(record, ensure_ascii=False, default=str).encode()) if record else 0
    if args.keep_inputs and inputs is not None:  # what was compared, so the comparison can be read again without a store
        keep = Path(args.keep_inputs)
        keep.mkdir(parents=True, exist_ok=True)
        (keep / f"{args.label}.observed.json").write_text(json.dumps(inputs.observed, ensure_ascii=False, default=str))
        (keep / f"{args.label}.beats.json").write_text(json.dumps(core._beats(inputs.script), ensure_ascii=False, default=str))
    _write(Path(args.out), args.label, record, result, {
        "source": "firestore emulator", "project": args.project, "direction": args.direction,
        "storyboard": inputs.storyboard_id if inputs else None,
        "readers": inputs.readers.as_dict() if inputs else None,
        "places": {k: bool(v) for k, v in (inputs.places if inputs else {}).items()},
        "seconds": {"gather": round(gathered - started, 2), "build": round(built - gathered, 2)}, "bytes": size})


def _from_files(args: argparse.Namespace) -> None:
    from app.config import get_settings
    from app.core import rc3_state_v2
    from app.core import rc4_shot_record_compare as compare
    from app.core import rc4_shot_record_v2 as core

    rc3_state_v2.register_readers()
    direction = json.loads(Path(args.direction_json).read_text())
    board = json.loads(Path(args.storyboard_json).read_text()) if args.storyboard_json else None
    names = json.loads(Path(args.names_json).read_text()) if args.names_json else {}
    observed: dict[str, Any] = json.loads(Path(args.observed_json).read_text()) if args.observed_json else {}
    inputs = core.Inputs(direction=direction, readers=core.Readers.of(get_settings()), storyboard=board,
                         storyboard_id=args.storyboard or (board or {}).get("jobId"), said_names=names, observed=observed)
    started = time.perf_counter()
    record = core.build(inputs)
    built = time.perf_counter()
    result = compare.compare(record, observed, {}) if record else None
    size = len(json.dumps(record, ensure_ascii=False, default=str).encode()) if record else 0
    _write(Path(args.out), args.label, record, result, {
        "source": "files", "direction": args.direction_json, "readers": inputs.readers.as_dict(),
        "seconds": {"build": round(built - started, 2)}, "bytes": size})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--label", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--firestore", action="store_true")
    parser.add_argument("--project")
    parser.add_argument("--run")
    parser.add_argument("--direction")
    parser.add_argument("--storyboard")
    parser.add_argument("--direction-json")
    parser.add_argument("--storyboard-json")
    parser.add_argument("--names-json")
    parser.add_argument("--observed-json")
    parser.add_argument("--keep-inputs", help="--firestore: also write the compared requests here (they may hold "
                                              "story text: keep them out of git)")
    args = parser.parse_args()
    if args.firestore:
        asyncio.run(_from_firestore(args))
    else:
        _from_files(args)


if __name__ == "__main__":
    main()

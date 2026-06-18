"""Gate 0 schema validator — stub wired in #306, full schema defined in #307."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from eval.gates.gate0.schema import EpisodeLabel


def run_schema_validation(dataset_dir: str, results_dir: str) -> None:
    base = Path(dataset_dir)
    out = Path(results_dir)
    out.mkdir(parents=True, exist_ok=True)

    episode_files = sorted(base.glob("*.json"))
    if not episode_files:
        print(f"[eval] No episode JSON files found in {base.resolve()}")
        print("[eval] Expected: one JSON file per labeled episode in data/episodes/")
        sys.exit(0)

    total = len(episode_files)
    errors: list[dict[str, Any]] = []

    for f in episode_files:
        try:
            raw = json.loads(f.read_text(encoding="utf-8"))
            EpisodeLabel.model_validate(raw)
        except (json.JSONDecodeError, ValidationError) as exc:
            errors.append({"file": str(f.name), "error": str(exc)})

    passed = total - len(errors)
    result = {
        "run_at": datetime.now(tz=timezone.utc).isoformat(),
        "dataset_dir": str(base.resolve()),
        "total": total,
        "passed": passed,
        "failed": len(errors),
        "pass_rate": passed / total if total else 0.0,
        "errors": errors,
    }

    ts = datetime.now(tz=timezone.utc).strftime("%Y%m%dT%H%M%S")
    out_file = out / f"schema-{ts}.json"
    out_file.write_text(json.dumps(result, indent=2), encoding="utf-8")

    print(f"[eval][schema] {passed}/{total} episodes valid ({result['pass_rate']:.0%})")
    for e in errors:
        print(f"  FAIL {e['file']}: {e['error']}")
    print(f"[eval][schema] Results written to {out_file}")

    if errors:
        sys.exit(1)

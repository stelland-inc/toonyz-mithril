"""Gate 1 schema validator: % of captured ModelRun files that parse cleanly.

Adapts the Gate 0 ``schema_validator`` to the G1-1 ``ModelRun`` schema. Each
subdirectory under ``runs_dir`` is one ``run_id``; within it, every ``*.json``
file except ``manifest.json`` is validated against ``ModelRun``. Reports the
schema-validation pass rate across all captured runs.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from eval.gates.gate1.schema import ModelRun


def run_schema_validation_gate1(
    runs_dir: str | Path,
    results_dir: str | Path,
    *,
    run_id_filter: str | None = None,
) -> None:
    """Validate every captured ModelRun file against the G1-1 ``ModelRun`` schema.

    Args:
        runs_dir: Directory of run subdirs (one per run_id).
        results_dir: Where to write the JSON report.
        run_id_filter: If set, only process the run with this run_id directory name.
    """
    runs_dir = Path(runs_dir)
    results_dir = Path(results_dir)
    results_dir.mkdir(parents=True, exist_ok=True)

    run_dirs = sorted(d for d in runs_dir.iterdir() if d.is_dir()) if runs_dir.exists() else []
    if run_id_filter:
        run_dirs = [d for d in run_dirs if d.name == run_id_filter]

    if not run_dirs:
        print(f"[eval][gate1-schema] No run directories found in {runs_dir.resolve()}")
        print("[eval][gate1-schema] Expected: one subdir per run_id under data/runs/")
        sys.exit(0)

    results: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    total = 0
    passed = 0

    for run_dir in run_dirs:
        run_json_files = [
            f for f in sorted(run_dir.glob("*.json")) if f.name != "manifest.json"
        ]
        for fpath in run_json_files:
            total += 1
            try:
                raw = json.loads(fpath.read_text(encoding="utf-8"))
                ModelRun.model_validate(raw)
            except (json.JSONDecodeError, ValidationError) as exc:
                errors.append(
                    {"run_id": run_dir.name, "file": str(fpath), "error": str(exc)}
                )
                results.append(
                    {
                        "run_id": run_dir.name,
                        "file": str(fpath.name),
                        "valid": False,
                    }
                )
                continue
            passed += 1
            results.append(
                {
                    "run_id": run_dir.name,
                    "file": str(fpath.name),
                    "valid": True,
                }
            )

    if total == 0:
        print(f"[eval][gate1-schema] No model run JSON files found in {runs_dir.resolve()}")
        print("[eval][gate1-schema] Expected: one *.json per project under each run_id subdir.")
        sys.exit(0)

    failed = len(errors)
    pass_rate = passed / total if total else 0.0

    ts = datetime.now(tz=timezone.utc).strftime("%Y%m%dT%H%M%S")
    report: dict[str, Any] = {
        "run_at": datetime.now(tz=timezone.utc).isoformat(),
        "runs_dir": str(runs_dir.resolve()),
        "gate": "gate1",
        "metric": "schema_validation",
        "summary": {
            "total": total,
            "passed": passed,
            "failed": failed,
            "pass_rate": pass_rate,
            "parse_errors": failed,
        },
        "results": results,
        "errors": errors,
    }

    out_path = results_dir / f"gate1-schema-{ts}.json"
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"[eval][gate1-schema] {passed}/{total} model runs valid ({pass_rate:.0%})")
    for e in errors:
        print(f"  FAIL {e['run_id']}/{Path(e['file']).name}: {e['error']}")
    print(f"[eval][gate1-schema] Report written to {out_path}")

    if errors:
        sys.exit(1)

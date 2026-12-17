#!/usr/bin/env python
"""
Read-only: what did one project's video really cost? (12-17, cost ledger)

No writes, no provider calls, no spend. Reads the project's `cost_ledger` records (and, for the approved-image cost,
its RC3 frame docs) and prints the report `app/services/cost_report.py` builds: totals, estimate against actual,
retries and failures, and the cost per provider, model, task, scene, keyframe, approved image and video clip.
`--reconcile YYYY-MM-DD` prints one day's totals per provider and model, all projects, with request ids, to compare
with a provider's billing export.

Usage:
    python scripts/cost_report.py --project <id> --env-file sandbox/.env
    python scripts/cost_report.py --project <id> --calls          # also the per-call table
    python scripts/cost_report.py --project <id> --json           # the full report as JSON
    python scripts/cost_report.py --reconcile 2026-12-17 --env-file sandbox/.env
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent.parent))


def _usd(value: Any) -> str:
    return f"{float(value or 0.0):.4f}" if value is not None else "-"


def table(title: str, groups: dict[str, dict[str, Any]], width: int = 34) -> list[str]:
    """One breakdown as text lines."""
    lines = [f"\n{title}", f"{'':<{width}}{'calls':>7}{'cost $':>11}{'actual $':>11}{'est. $':>10}{'failed':>8}"
             f"{'retries':>9}"]
    for name, g in sorted(groups.items(), key=lambda kv: -kv[1]["cost_usd"]):
        lines.append(f"{name[:width - 1]:<{width}}{g['calls']:>7}{_usd(g['cost_usd']):>11}{_usd(g['actual_usd']):>11}"
                     f"{_usd(g['estimated_usd']):>10}{g['failed_calls']:>8}{g['retry_calls']:>9}")
    return lines


def render(report: dict[str, Any], *, calls: bool) -> str:
    t = report["totals"]
    lines = [
        f"Project {report.get('project_id')}: {t['calls']} records, total ${_usd(t['cost_usd'])} "
        f"(actual ${_usd(t['actual_usd'])}, estimated ${_usd(t['estimated_usd'])}); charged to credits "
        f"${_usd(t['booked_usd'])}",
        f"Retries: {t['retry_calls']} (${_usd(t['retry_cost_usd'])}); failed: {t['failed_calls']} "
        f"(${_usd(t['failed_cost_usd'])}); failed with unknown charge: {t['unknown_exposure_calls']}",
        f"Price tables: {', '.join(report['pricing_versions']) or '-'}",
    ]
    if report.get("truncated"):
        lines.append("Only the first records were read: these totals are a lower bound.")
    k, v, a = report["keyframes"], report["videos"], report["approved_images"]
    lines.append(f"Keyframes: {k['drawn']} drawn, ${_usd(k['cost_usd'])} "
                 f"(per drawn keyframe ${_usd(k['cost_per_drawn_keyframe_usd'])})")
    if a is None:
        lines.append("Approved images: not known (the frame docs could not be read)")
    else:
        lines.append(f"Approved images: {a['approved_images']}, ${_usd(a['cost_usd'])} "
                     f"(per approved image ${_usd(a['cost_per_approved_image_usd'])}; keyframes never approved "
                     f"${_usd(a['unapproved_keyframe_cost_usd'])})")
    lines.append(f"Video clips: {v['rendered_clips']} rendered, {v['seconds']}s, ${_usd(v['cost_usd'])} "
                 f"(per clip ${_usd(v['cost_per_clip_usd'])}, per second ${_usd(v['cost_per_second_usd'])})")
    lines += table("By provider", report["by_provider"])
    lines += table("By model", report["by_model"])
    lines += table("By task", report["by_task"])
    lines += table("By scene", report["by_scene"])
    lines += table("By cost source", report["estimate_vs_actual"]["by_cost_source"])
    lines += table("By status", report["retries_and_failures"]["by_status"])
    if calls and report.get("calls"):
        lines.append(f"\n{'when':<20}{'task':<26}{'model':<26}{'shot':<10}{'try':>4} {'status':<17}{'$':>9}  source")
        for c in report["calls"]:
            lines.append(f"{str(c['created_at'] or '')[:19]:<20}{str(c['task'] or '')[:25]:<26}"
                         f"{str(c['model'] or '')[:25]:<26}{str(c['shot_id'] or '')[:9]:<10}{c['attempt'] or 1:>4} "
                         f"{str(c['status'] or ''):<17}{_usd(c['cost_usd']):>9}  {c['cost_source']}")
    return "\n".join(lines)


def render_reconciliation(day: str, rows: list[dict[str, Any]]) -> str:
    lines = [f"Ledger totals for {day} (UTC), all projects", f"{'provider':<12}{'model':<30}{'calls':>7}{'cost $':>11}"
             f"{'actual $':>11}{'in tok':>12}{'out tok':>12}{'sec':>8}{'chars':>9}"]
    for r in rows:
        lines.append(f"{r['provider'][:11]:<12}{r['model'][:29]:<30}{r['calls']:>7}{_usd(r['cost_usd']):>11}"
                     f"{_usd(r['actual_usd']):>11}{r['input_tokens']:>12}{r['output_tokens']:>12}{r['seconds']:>8}"
                     f"{r['characters']:>9}")
        if r["unknown_exposure_request_ids"]:
            lines.append(f"{'':<12}failed, charge unknown: {', '.join(r['unknown_exposure_request_ids'])}")
    lines.append("\nCompare each row with the provider's export for that day and model; --json lists the request ids.")
    return "\n".join(lines)


async def run(args: argparse.Namespace) -> None:
    from app.services import cost_report

    if args.reconcile:
        records, truncated = await cost_report.day_records(args.reconcile)
        if truncated:
            print(f"Only the first {cost_report.MAX_RECORDS} records of the day were read.", file=sys.stderr)
        rows = cost_report.reconciliation(records)
        print(json.dumps(rows, indent=1) if args.json else render_reconciliation(args.reconcile, rows))
        return
    records, truncated = await cost_report.project_records(args.project)
    approved = await cost_report.approved_shot_ids(args.project)
    report = {"project_id": args.project,
              **cost_report.build_report(records, approved_shots=approved, include_calls=args.calls,
                                         truncated=truncated)}
    print(json.dumps(report, indent=1, ensure_ascii=False) if args.json else render(report, calls=args.calls))


def main() -> None:
    parser = argparse.ArgumentParser(description="Project cost report from the cost ledger (read-only).")
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--project", help="the project id")
    target.add_argument("--reconcile", metavar="YYYY-MM-DD", help="one day's totals per provider and model")
    parser.add_argument("--calls", action="store_true", help="also print every call")
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    parser.add_argument("--env-file", default=None,
                        help="Read Firestore settings from this dotenv instead of .env (e.g. sandbox/.env)")
    args = parser.parse_args()
    if args.env_file:
        # Before anything imports app.config: get_settings() is lru_cached.
        from dotenv import load_dotenv

        if not load_dotenv(args.env_file, override=True):
            parser.error(f"--env-file {args.env_file}: not found or empty")
    from app.config import get_settings

    print(f"Reading Firestore project: {get_settings().firebase_project_id}", file=sys.stderr)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    asyncio.run(run(args))


if __name__ == "__main__":
    main()

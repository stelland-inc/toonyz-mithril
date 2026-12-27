"""Whether replayed shot records (``scripts/shot_record_v2_replay.py``) say what the owner decided about doorway visibility.

    python scripts/shot_record_v2_owner_check.py demo=.../demo.record.json step6=.../step6.record.json

Reads files only. Prints one line per decision, then every unresolved person the owner has not decided about, and exits 1
when a decision is not kept. The decisions: ``tests/fixtures/shot_record_v2_owner/visibility_decisions_2026-12-22.json``.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core import rc4_shot_record_v2 as core  # noqa: E402

DECISIONS = Path(__file__).resolve().parents[1] / "tests/fixtures/shot_record_v2_owner/visibility_decisions_2026-12-22.json"


def _row(records: dict[str, Any], decision: dict[str, Any]) -> dict[str, Any] | None:
    shot = ((records.get(decision["dataset"]) or {}).get("shots") or {}).get(decision["shot"]) or {}
    return ((shot.get("state") or {}).get("visibility") or {}).get(decision["who"])


def check(decisions: list[dict[str, Any]], records: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """``(rows, undecided)``: each decision with what its record has (``status``, ``reason``, ``kept``), and each unresolved
    person of the records that no decision names."""
    rows = []
    for d in decisions:
        person = _row(records, d)
        status = core.opening_status(person) if person else None
        reason = ((person or {}).get("throughOpeningUnresolved") or {}).get("reason")
        rows.append({**d, "found": status, "foundReason": reason, "kept": (status, reason) == (d["status"], d["reason"])})
    decided = {(d["dataset"], d["shot"], d["who"]) for d in decisions}
    undecided = [{"dataset": name, "shot": shot_id, "who": who, **person["throughOpeningUnresolved"]}
                 for name, record in sorted(records.items()) for shot_id, shot in record["shots"].items()
                 for who, person in shot["state"]["visibility"].items()
                 if core.opening_status(person) == core.UNRESOLVED and (name, shot_id, who) not in decided]
    return rows, undecided


def main(args: list[str]) -> int:
    records = {name: json.loads(Path(path).read_text()) for name, path in (a.split("=", 1) for a in args)}
    rows, undecided = check(json.loads(DECISIONS.read_text())["decisions"], records)
    for r in rows:
        print(f"{'ok ' if r['kept'] else 'NOT'} #{r['no']} {r['dataset']} {r['shot']} {r['who']}: {r['decision']}, "
              f"record {r['found']}{' (' + r['foundReason'] + ')' if r['foundReason'] else ''}")
    for u in undecided:
        print(f"undecided: {u['dataset']} {u['shot']} {u['who']}: unresolved ({u['reason']})")
    return 0 if all(r["kept"] for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

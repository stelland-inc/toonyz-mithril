"""Command line of the D-02 benchmark harness. Offline only; no command makes a provider call.

    python -m scripts.rc3_benchmark slice
    python -m scripts.rc3_benchmark dry-run --pass <recorded pass folder> --out <output folder> [--must-stay <file>]
    python -m scripts.rc3_benchmark compare <summary.json> <summary.json>
    python -m scripts.rc3_benchmark run-card [--pass-id ID] --out <card.md>

Exit codes: 0 done; 2 refused (wrong material or slice, malformed pass, usage).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import run_card
from . import score as bscore
from . import slice as bslice


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m scripts.rc3_benchmark", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("slice", help="print the D11 slice")
    dry = sub.add_parser("dry-run", help="score a recorded pass (reads files only)")
    dry.add_argument("--pass", dest="pass_dir", required=True, type=Path)
    dry.add_argument("--out", required=True, type=Path)
    dry.add_argument("--must-stay", type=Path, default=bscore.MUST_STAY)
    cmp = sub.add_parser("compare", help="compare two scored passes")
    cmp.add_argument("a", type=Path)
    cmp.add_argument("b", type=Path)
    rc = sub.add_parser("run-card", help="write the D2 run-card template (never an approval)")
    rc.add_argument("--pass-id", default="<pass ID>")
    rc.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "slice":
            print(json.dumps(bslice.definition(), ensure_ascii=False, indent=1))
        elif args.command == "dry-run":
            summary = bscore.dry_run(args.pass_dir, args.out, args.must_stay)
            print(f"scored pass {summary['pass']}: {summary['frames']} keyframes, {summary['clips']} clips -> {args.out}")
        elif args.command == "compare":
            a, b = (json.loads(p.read_text(encoding="utf-8")) for p in (args.a, args.b))
            print(json.dumps(bscore.compare(a, b), ensure_ascii=False, indent=1))
        else:
            args.out.write_text(run_card.card(args.pass_id), encoding="utf-8")
            print(f"wrote the run-card template (not approved) to {args.out}")
    except bscore.PassRefused as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())

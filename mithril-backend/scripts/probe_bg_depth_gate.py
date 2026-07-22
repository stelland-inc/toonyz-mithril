"""Probe FIRST for the #629 BG-depth regen gate: measure copy-detection false-positive
rate and anchor-ratio detection reliability on a real sheet sample before wiring either
check into bg_generation.py's _stage_generate.

Lesson this probe exists to respect (memory project_grid_retry_gate): the character-sheet
grid-retry gate was built, wired, and measured only AFTER shipping -- it turned out flash
false-positived 10/12 rerolls and the real defects weren't IID across rerolls, so the gate
cost 1.8x generations for ~nothing and was reverted. Do NOT wire copy_detector.py /
anchor_ratio_detector.py into the gen loop until this probe's numbers say the checks are
(a) low false-positive and (b) actually clear on reroll.

Usage:
    export GEMINI_API_KEY=...
    python mithril-backend/scripts/probe_bg_depth_gate.py --sheet-dir path/to/sheet

<sheet-dir> must contain:
    master.png                    the reference/master BG frame
    "<Angle Name>.png"            one file per BACKGROUND_ANGLES entry actually present,
                                   e.g. "Front View.png", "Worm View.png", ...

Writes probe results (per-slot similarity, anchor-ratio measurement, verdicts) to
<sheet-dir>/depth_gate_probe/results.json.
"""

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from app.core.anchor_ratio_detector import check_anchor_ratio  # noqa: E402
from app.core.bg_depth_bands import BG_DEPTH_BANDS  # noqa: E402
from app.core.copy_detector import check_copy  # noqa: E402


async def _probe_slot(angle: str, sheet_dir: Path, master_bytes: bytes, api_key: str) -> dict | None:
    band = BG_DEPTH_BANDS[angle]
    image_path = sheet_dir / f"{angle}.png"
    if not image_path.exists():
        print(f"  skip {angle} ({band.slot}): no file at {image_path.name}")
        return None

    image_bytes = image_path.read_bytes()

    copy_verdict = check_copy(image_bytes, master_bytes, band.copy_threshold)
    ratio_verdict = await check_anchor_ratio(image_bytes, band, api_key)

    result = {
        "angle": angle,
        "slot": band.slot,
        "band": band.band,
        "copy_similarity": round(copy_verdict.similarity, 4),
        "copy_threshold": band.copy_threshold,
        "flagged_copy": copy_verdict.is_copy,
        "target_ratio": ratio_verdict.target_ratio,
        "measured_ratio": ratio_verdict.measured_ratio,
        "flagged_off_band": not ratio_verdict.in_band,
        "anchor_evidence": ratio_verdict.evidence,
    }
    print(
        f"  {band.slot:<5} {angle:<20} copy_sim={result['copy_similarity']:.3f} "
        f"(thr={band.copy_threshold}) flagged_copy={copy_verdict.is_copy}  "
        f"ratio={ratio_verdict.measured_ratio} target={ratio_verdict.target_ratio} "
        f"flagged_off_band={not ratio_verdict.in_band}"
    )
    return result


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sheet-dir", required=True, type=Path)
    args = parser.parse_args()

    sheet_dir: Path = args.sheet_dir
    master_path = sheet_dir / "master.png"
    if not master_path.exists():
        print(f"ERROR: missing {master_path}", file=sys.stderr)
        sys.exit(1)

    api_key = os.environ.get("GEMINI_API_KEY", "")
    if not api_key:
        print("ERROR: GEMINI_API_KEY not set", file=sys.stderr)
        sys.exit(1)

    master_bytes = master_path.read_bytes()

    print(f"Probing {sheet_dir} against master.png ...")
    results = []
    for angle in BG_DEPTH_BANDS:
        result = await _probe_slot(angle, sheet_dir, master_bytes, api_key)
        if result:
            results.append(result)

    if not results:
        print("No slot images found -- nothing probed.", file=sys.stderr)
        sys.exit(1)

    out_dir = sheet_dir / "depth_gate_probe"
    out_dir.mkdir(exist_ok=True)
    (out_dir / "results.json").write_text(json.dumps(results, indent=2))

    n = len(results)
    copy_flags = sum(1 for r in results if r["flagged_copy"])
    ratio_flags = sum(1 for r in results if r["flagged_off_band"])
    print(f"\n{n} slots probed. copy-flagged={copy_flags}/{n}  ratio-flagged={ratio_flags}/{n}")
    print(f"Results written to {out_dir / 'results.json'}")
    print(
        "\nNOTE: a single sheet gives no false-positive-rate signal on its own. Run "
        "against several sheets (n>=5-10 total slots per band) and, for any slot that "
        "flags, regenerate + reprobe to check whether the flag actually clears on retry "
        "(IID) or persists (systematic, like the grid-retry gate's night-backdrop case) "
        "before wiring either check into bg_generation.py._stage_generate."
    )


if __name__ == "__main__":
    asyncio.run(main())

"""A/B probe: is per-cell-with-anchor generation identity-consistent enough to replace the one-shot sheet?

Context (memory project_night_panel_fix): the one-shot whole-sheet gen has SYSTEMATIC, repair-proof layout
defects (dark lighting backdrops, grid drift, mis-sized cells). The proposed alternative generates each cell
STANDALONE on white — the one case the model handles cleanly — and assembles the layout deterministically.
The one objection is identity DRIFT: cells generated separately might not stay on-model. Drift is IID (unlike
the systematic layout bug), so it is the fixable class — anchor + identity judge + reroll converges. This
probe measures whether drift is small enough to bother.

Design:
  * Anchor      = the front-turnaround figure cropped from a source sheet (the identity reference).
  * Method A    = the SAME cell types cropped from the existing one-shot sheet. Identity is coherent by
                  construction (single gen), so A is the consistency CEILING — the bar B must approach.
  * Method B    = each cell regenerated standalone on white, anchored to the anchor crop.
  * Judge       = gemini-3.5-flash-lite scores each cell vs the anchor on hair/eye/outfit + overall 0-100. Same
                  judge for A and B, so the comparison is fair. It also judges anchor-vs-anchor as a sanity
                  floor (should be ~100).

Verdict: if mean(B) is within --threshold of mean(A) AND B's attribute pass-rate holds, per-cell is viable
(ship compositional + identity judge). Otherwise the anchor can't hold identity — stay one-shot.

    export GEMINI_API_KEY=...
    python mithril-backend/scripts/probe_sheet_ab.py --sheet path/to/sheet.png --runs 2 --yes

Cell crop fractions default to the standard C_BLEMIR-style layout; override with --cells-json for other
layouts. Writes anchor, A-crops, B-gens, and results.json under <sheet-dir>/ab_probe/.
"""

import argparse
import asyncio
import io
import json
import os
import sys
from dataclasses import dataclass, asdict
from pathlib import Path

from google import genai
from google.genai import types
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[2]

IMAGE_MODEL = "gemini-3-pro-image-preview"
JUDGE_MODEL = "gemini-3.5-flash-lite"
MAX_CONCURRENCY = 3

# Identity anchor: the front-turnaround figure at the sheet's top-left. A single clean figure so the
# regen matches identity, not the sheet layout.
REF_CROP = (0.03, 0.10, 0.16, 0.54)  # (x0, y0, x1, y1) fractions of sheet W, H


@dataclass
class Cell:
    name: str
    desc: str                       # what B should draw (pose/expression/lighting)
    aspect: str                     # "9:16" full body, "1:1" face
    crop: tuple[float, float, float, float]  # fractional crop of this cell from the one-shot sheet (Method A)


# Approximate cell locations for the standard turnaround/expression/pose/lighting layout. Rough is fine:
# Method A only needs a recognizable crop of the character, and the saved A-crops are eyeballable.
DEFAULT_CELLS: list[Cell] = [
    Cell("back_view", "seen from behind, back view, full body, standing", "9:16", (0.31, 0.10, 0.42, 0.54)),
    Cell("pose_running", "running mid-stride, dynamic full-body action pose", "9:16", (0.16, 0.56, 0.30, 0.96)),
    Cell("expr_face", "surprised facial expression, head-and-shoulders close-up", "1:1", (0.605, 0.14, 0.68, 0.29)),
    Cell("lighting_night", "standing full body, lit by cool blue moonlight at night", "9:16", (0.86, 0.55, 1.00, 0.90)),
]


def _b_prompt(cell: Cell, identity: str) -> str:
    return (
        "One single anime character on a pure solid white background with nothing behind them. "
        f"The character is identical to the reference: {identity}. The character is {cell.desc}. "
        "Only the pose/expression/lighting changes; the identity and the pure-white background never change."
    )


JUDGE_PROMPT = (
    "You are an identity-consistency judge for a character reference sheet. Compare the CANDIDATE image to "
    "the REFERENCE image. They are meant to be the SAME character. Judge ONLY how well the candidate "
    "preserves the reference's fixed identity: hair color and hairstyle, eye color, and the costume/outfit "
    "design and its colors. IGNORE differences in pose, facial expression, camera angle, lighting mood, "
    "crop, and background. Be strict about color and costume details. Return JSON."
)

JUDGE_SCHEMA = types.Schema(
    type=types.Type.OBJECT,
    properties={
        "hair_match": types.Schema(type=types.Type.BOOLEAN),
        "eye_match": types.Schema(type=types.Type.BOOLEAN),
        "outfit_match": types.Schema(type=types.Type.BOOLEAN),
        "overall_score": types.Schema(type=types.Type.INTEGER),
        "notes": types.Schema(type=types.Type.STRING),
    },
    required=["hair_match", "eye_match", "outfit_match", "overall_score", "notes"],
)


def _crop(sheet: Image.Image, frac: tuple[float, float, float, float]) -> bytes:
    w, h = sheet.size
    x0, y0, x1, y1 = frac
    buf = io.BytesIO()
    sheet.crop((int(x0 * w), int(y0 * h), int(x1 * w), int(y1 * h))).save(buf, format="PNG")
    return buf.getvalue()


async def _generate(client: genai.Client, ref_bytes: bytes, cell: Cell, identity: str,
                    sem: asyncio.Semaphore) -> bytes:
    async with sem:
        parts = [
            types.Part.from_text(text=_b_prompt(cell, identity)),
            types.Part.from_text(text="Reference character (match identity, not the pose or crop):"),
            types.Part.from_bytes(data=ref_bytes, mime_type="image/png"),
        ]

        def _call():
            return client.models.generate_content(
                model=IMAGE_MODEL,
                contents=types.Content(role="user", parts=parts),
                config=types.GenerateContentConfig(
                    response_modalities=["IMAGE"],
                    image_config=types.ImageConfig(aspect_ratio=cell.aspect),
                ),
            )

        response = await asyncio.to_thread(_call)
        for cand in response.candidates or []:
            for part in (cand.content.parts if cand.content else []) or []:
                if getattr(part, "inline_data", None) and part.inline_data.data:
                    return part.inline_data.data
        raise RuntimeError("no image in response")


async def _judge(client: genai.Client, ref_bytes: bytes, cand_bytes: bytes,
                 sem: asyncio.Semaphore) -> dict:
    async with sem:
        parts = [
            types.Part.from_text(text=JUDGE_PROMPT),
            types.Part.from_text(text="REFERENCE:"),
            types.Part.from_bytes(data=ref_bytes, mime_type="image/png"),
            types.Part.from_text(text="CANDIDATE:"),
            types.Part.from_bytes(data=cand_bytes, mime_type="image/png"),
        ]

        def _call():
            return client.models.generate_content(
                model=JUDGE_MODEL,
                contents=types.Content(role="user", parts=parts),
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=JUDGE_SCHEMA,
                ),
            )

        response = await asyncio.to_thread(_call)
        return json.loads(response.text)


def _pass_rate(records: list[dict], key: str) -> float:
    return round(100 * sum(1 for r in records if r["judge"].get(key)) / len(records), 1) if records else 0.0


def _mean_score(records: list[dict]) -> float:
    return round(sum(r["judge"]["overall_score"] for r in records) / len(records), 1) if records else 0.0


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sheet", type=Path, required=True, help="source one-shot sheet PNG (anchor + Method A)")
    parser.add_argument("--identity", type=str, default="", help="DO NOT CHANGE identity clause; blank = rely on anchor image")
    parser.add_argument("--runs", type=int, default=1, help="Method B regenerations per cell")
    parser.add_argument("--cells-json", type=Path, help="override cell list (list of {name,desc,aspect,crop})")
    parser.add_argument("--threshold", type=float, default=10.0, help="max mean(A)-mean(B) gap to call B viable")
    parser.add_argument("--yes", action="store_true")
    args = parser.parse_args()

    sheet_path = args.sheet if args.sheet.is_absolute() else REPO_ROOT / args.sheet
    if not sheet_path.exists():
        print(f"sheet not found: {sheet_path}", file=sys.stderr)
        return 1

    cells = DEFAULT_CELLS
    if args.cells_json:
        cells = [Cell(**c) for c in json.loads(args.cells_json.read_text())]

    identity = args.identity or "same hair color and style, same eye color, same outfit and colors as the reference"

    n_gen = len(cells) * args.runs
    n_judge = n_gen + len(cells) + 1  # B gens + A crops + anchor sanity
    if not args.yes:
        print(f"{n_gen} {IMAGE_MODEL} gens + {n_judge} {JUDGE_MODEL} judge calls. Re-run with --yes.")
        return 1

    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        print("GEMINI_API_KEY not set", file=sys.stderr)
        return 1

    sheet = Image.open(sheet_path).convert("RGB")
    anchor = _crop(sheet, REF_CROP)
    out_dir = sheet_path.parent / "ab_probe"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "_anchor.png").write_bytes(anchor)

    client = genai.Client(api_key=api_key)
    gen_sem = asyncio.Semaphore(MAX_CONCURRENCY)
    judge_sem = asyncio.Semaphore(MAX_CONCURRENCY)

    # --- Method A: crop cells from the one-shot sheet ---
    a_records: list[dict] = []
    for cell in cells:
        a_bytes = _crop(sheet, cell.crop)
        (out_dir / f"A_{cell.name}.png").write_bytes(a_bytes)
        a_records.append({"cell": cell.name, "bytes": a_bytes})

    # --- Method B: regenerate each cell standalone, anchored ---
    async def gen_one(cell: Cell, run: int):
        try:
            data = await _generate(client, anchor, cell, identity, gen_sem)
            (out_dir / f"B_{cell.name}_{run:02d}.png").write_bytes(data)
            print(f"  B gen {cell.name} run {run}: ok")
            return {"cell": cell.name, "run": run, "bytes": data}
        except Exception as exc:
            print(f"  B gen {cell.name} run {run}: FAILED: {exc}", file=sys.stderr)
            return None

    print(f"generating {n_gen} Method-B cells -> {out_dir}")
    b_raw = await asyncio.gather(*(gen_one(c, r) for c in cells for r in range(1, args.runs + 1)))
    b_records = [b for b in b_raw if b]

    # --- Judge everything vs the anchor ---
    async def judge_rec(rec: dict, method: str):
        try:
            verdict = await _judge(client, anchor, rec["bytes"], judge_sem)
        except Exception as exc:
            print(f"  judge {method} {rec['cell']}: FAILED: {exc}", file=sys.stderr)
            verdict = {"hair_match": False, "eye_match": False, "outfit_match": False,
                       "overall_score": 0, "notes": f"judge error: {exc}"}
        return {"method": method, "cell": rec["cell"], "run": rec.get("run"), "judge": verdict}

    print("judging...")
    anchor_sanity = await judge_rec({"cell": "_anchor", "bytes": anchor}, "sanity")
    judged = await asyncio.gather(
        *(judge_rec(r, "A") for r in a_records),
        *(judge_rec(r, "B") for r in b_records),
    )
    a_judged = [j for j in judged if j["method"] == "A"]
    b_judged = [j for j in judged if j["method"] == "B"]

    a_mean, b_mean = _mean_score(a_judged), _mean_score(b_judged)
    gap = round(a_mean - b_mean, 1)
    viable = gap <= args.threshold and _pass_rate(b_judged, "outfit_match") >= 80.0

    summary = {
        "sheet": str(sheet_path),
        "anchor_sanity_score": anchor_sanity["judge"]["overall_score"],
        "A_mean_score": a_mean,
        "B_mean_score": b_mean,
        "gap_A_minus_B": gap,
        "threshold": args.threshold,
        "B_hair_pass_pct": _pass_rate(b_judged, "hair_match"),
        "B_eye_pass_pct": _pass_rate(b_judged, "eye_match"),
        "B_outfit_pass_pct": _pass_rate(b_judged, "outfit_match"),
        "verdict": "PER-CELL VIABLE" if viable else "STAY ONE-SHOT",
        "records": [anchor_sanity] + judged,
    }
    (out_dir / "results.json").write_text(json.dumps(summary, indent=2))

    # --- Print report ---
    print("\n=== A/B identity-consistency ===")
    print(f"anchor-vs-anchor sanity (want ~100): {summary['anchor_sanity_score']}")
    print(f"Method A (one-shot ceiling) mean: {a_mean}")
    print(f"Method B (per-cell)         mean: {b_mean}   gap={gap} (threshold {args.threshold})")
    print(f"B attribute pass: hair {summary['B_hair_pass_pct']}%  eye {summary['B_eye_pass_pct']}%  "
          f"outfit {summary['B_outfit_pass_pct']}%")
    print("\nper cell (overall_score):")
    for cell in cells:
        a = next((j["judge"]["overall_score"] for j in a_judged if j["cell"] == cell.name), "-")
        bs = [j["judge"]["overall_score"] for j in b_judged if j["cell"] == cell.name]
        print(f"  {cell.name:16s} A={a!s:>4}   B={bs}")
    print(f"\nVERDICT: {summary['verdict']}")
    print(f"results + images -> {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

"""Prototype the plumbing for the night-panel fix: paste regenerated lighting figures into the sheet.

Second half of the option-2 fix (see project_night_panel_fix). probe_lighting_regen.py proved the
generation half — clean single-subject-on-white figures with the right lighting. This does the paste:
locate the three row-4 lighting slots, white them out, and drop the regenerated figures in.

Slot detection uses box_2d only (no masks — box detection is reliable, masks truncate). It asks for the
FULL colored rectangle of each panel, not a tight character box, and writes a box-overlay debug image
so the boxes can be eyeballed before trusting the paste.

    export GEMINI_API_KEY=...
    python mithril-backend/scripts/probe_sheet_recomposite.py \
        --sheet .probe/20260720_095447/A5_revised_blank/01.png --yes

Reads the regenerated figures from <sheet-dir>/lighting_regen/{daylight,backlit,night}_01.png.
"""

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

from google import genai
from google.genai import types
from PIL import Image, ImageDraw

REPO_ROOT = Path(__file__).resolve().parents[2]

DETECT_MODEL = "gemini-3.5-flash-lite"
LIGHTS = ("daylight", "backlit", "night")  # left-to-right order in the sheet's row 4

DETECT_PROMPT = (
    "The bottom-right of this character reference sheet has three side-by-side rectangular lighting "
    "panels, each filled with a colored or dark background and labeled with a lighting condition "
    "(DAYLIGHT, BACKLIT, NIGHT). Give the bounding box of each FULL rectangular panel — the entire "
    "colored/dark rectangle including its background, NOT a tight box around the character. Output a "
    'JSON list of exactly three {"box_2d": [ymin, xmin, ymax, xmax] normalized 0-1000, "label": "..."}.'
)


def box_to_px(box_2d, w, h):
    ymin, xmin, ymax, xmax = box_2d
    return (
        max(0, round(xmin / 1000 * w)),
        max(0, round(ymin / 1000 * h)),
        min(w, round(xmax / 1000 * w)),
        min(h, round(ymax / 1000 * h)),
    )


def fit_into(fig: Image.Image, bw: int, bh: int) -> Image.Image:
    """Resize fig to fit inside (bw, bh) preserving aspect (contain)."""
    scale = min(bw / fig.width, bh / fig.height)
    return fig.resize((max(1, round(fig.width * scale)), max(1, round(fig.height * scale))), Image.LANCZOS)


async def detect_slots(client, sheet_bytes):
    def _call():
        return client.models.generate_content(
            model=DETECT_MODEL,
            contents=types.Content(
                role="user",
                parts=[
                    types.Part.from_text(text=DETECT_PROMPT),
                    types.Part.from_bytes(data=sheet_bytes, mime_type="image/png"),
                ],
            ),
            config=types.GenerateContentConfig(response_mime_type="application/json"),
        )

    response = await asyncio.to_thread(_call)
    return json.loads(response.text)


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sheet", type=Path, required=True)
    parser.add_argument("--regen-dir", type=Path, help="default: <sheet-dir>/lighting_regen")
    parser.add_argument("--run", type=int, default=1, help="which regen run to paste (default 01)")
    parser.add_argument("--yes", action="store_true")
    args = parser.parse_args()

    sheet_path = args.sheet if args.sheet.is_absolute() else REPO_ROOT / args.sheet
    regen_dir = args.regen_dir or sheet_path.parent / "lighting_regen"
    if not sheet_path.exists():
        print(f"sheet not found: {sheet_path}", file=sys.stderr)
        return 1
    figs = {}
    for light in LIGHTS:
        p = regen_dir / f"{light}_{args.run:02d}.png"
        if not p.exists():
            print(f"missing regen figure: {p} — run probe_lighting_regen.py first", file=sys.stderr)
            return 1
        figs[light] = Image.open(p).convert("RGB")

    if not args.yes:
        print(f"1 {DETECT_MODEL} detection call, then local paste. Re-run with --yes.")
        return 1

    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        print("GEMINI_API_KEY not set", file=sys.stderr)
        return 1

    sheet = Image.open(sheet_path).convert("RGB")
    w, h = sheet.size
    sheet_bytes = sheet_path.read_bytes()
    client = genai.Client(api_key=api_key)

    slots = await detect_slots(client, sheet_bytes)
    boxes = [box_to_px(s["box_2d"], w, h) for s in slots]
    boxes.sort(key=lambda b: b[0])  # left-to-right -> daylight, backlit, night
    print(f"detected {len(boxes)} slots: {boxes}")

    out_dir = regen_dir
    # Debug overlay: draw the detected boxes so they can be verified.
    dbg = sheet.copy()
    d = ImageDraw.Draw(dbg)
    for i, b in enumerate(boxes):
        d.rectangle(b, outline=(255, 0, 0), width=4)
        d.text((b[0] + 5, b[1] + 5), LIGHTS[i] if i < len(LIGHTS) else str(i), fill=(255, 0, 0))
    dbg.save(out_dir / "slots_debug.png")

    if len(boxes) != 3:
        print(f"expected 3 slots, got {len(boxes)} — check slots_debug.png; aborting paste", file=sys.stderr)
        return 1

    # The detected boxes sit a few px inside the actual painted panels, leaving a sliver of old
    # backdrop at the edges + in the inter-panel gaps. Pad the white-out outward to swallow it.
    pad = round(0.04 * (boxes[0][2] - boxes[0][0]))

    repaired = sheet.copy()
    # Pass 1: white out every (padded) slot first, so a padded box can't overwrite a neighbour's
    # already-pasted figure.
    for x0, y0, x1, y1 in boxes:
        repaired.paste(
            (255, 255, 255),
            (max(0, x0 - pad), max(0, y0 - pad), min(w, x1 + pad), min(h, y1 + pad)),
        )
    # Pass 2: paste each fitted figure centered in its original (unpadded) slot.
    for light, box in zip(LIGHTS, boxes):
        x0, y0, x1, y1 = box
        bw, bh = x1 - x0, y1 - y0
        fig = fit_into(figs[light], bw, bh)
        ox = x0 + (bw - fig.width) // 2
        oy = y0 + (bh - fig.height) // 2
        repaired.paste(fig, (ox, oy))

    repaired.save(out_dir / "repaired_sheet.png")
    print(f"repaired sheet -> {out_dir / 'repaired_sheet.png'}")
    print(f"slot debug     -> {out_dir / 'slots_debug.png'}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

"""One-character compositional character-sheet assembler (prototype).

The A/B probe (probe_sheet_ab.py, memory project_compositional_char_sheet) showed per-cell-with-anchor
generation holds identity (B 90.6 vs one-shot ceiling 98.8). That measured CELLS in isolation. The open
question it can't answer: does the ASSEMBLED sheet look good? This builds the whole sheet the compositional
way end to end so we can eyeball it:

  1. Anchor = front-turnaround crop from a source sheet (the proven identity reference).
  2. Generate every cell STANDALONE on white, each anchored to the anchor — turnaround, expressions,
     mouth-vowels, poses, lighting. No cell sees the sheet layout, so no fused backdrop / grid drift.
  3. Assemble deterministically in PIL: fixed slots, autocrop + uniform-height + baseline-align per row,
     code-drawn title / DO NOT CHANGE box / cell labels. Layout is ours, the model only draws figures.

This is the thing the failed post-processing could never do — it repaired a messy one-shot sheet; here the
sheet is built from clean parts, so there is nothing to detect or repair.

    export GEMINI_API_KEY=...
    python mithril-backend/scripts/probe_sheet_assemble.py \
        --sheet "C:/Users/rafii/Downloads/C_BLEMIR_YOUNG_ADULT.png" \
        --title C_BLEMIR_YOUNG_ADULT \
        --identity "Hair: Red, Eyes: Brown, Costume: deep blue embroidered tunic, white ruffled cravat, red gem brooch, dark trousers, black boots, silver trim" \
        --dont-change "Hair Color: Red\nEye Color: Brown\nCore Costume: deep blue embroidered tunic, white ruffled cravat, red gem brooch, dark trousers, black boots, silver trim" \
        --yes

Writes each cell + assembled_sheet.png under <sheet-dir>/assembled/.
"""

import argparse
import asyncio
import io
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

from google import genai
from google.genai import types
from PIL import Image, ImageChops, ImageDraw, ImageFont

REPO_ROOT = Path(__file__).resolve().parents[2]

IMAGE_MODEL = "gemini-3-pro-image-preview"
MAX_CONCURRENCY = 3
REF_CROP = (0.03, 0.10, 0.16, 0.54)  # front-turnaround identity anchor (x0,y0,x1,y1 fractions)


@dataclass
class Cell:
    name: str      # file-safe id
    label: str     # drawn under the slot
    desc: str      # what to draw


@dataclass
class Section:
    name: str
    origin: tuple[int, int]     # top-left of the row on the canvas
    slot: tuple[int, int]       # (w, h) per cell
    gap: int
    aspect: str                 # "9:16" full body, "1:1" face
    face: bool                  # framing hint for the prompt
    cells: list[Cell]
    label_h: int = 26


CANVAS = (1600, 820)

SECTIONS: list[Section] = [
    Section("turnaround", (30, 70), (155, 300), 22, "9:16", False, [
        Cell("front", "FRONT VIEW", "standing straight, facing forward, front view, full body"),
        Cell("left", "LEFT SIDE VIEW", "standing, seen from the left side, side profile, full body"),
        Cell("right", "RIGHT SIDE VIEW", "standing, seen from the right side, side profile, full body"),
        Cell("back", "BACK VIEW", "standing, seen from behind, back view, full body"),
        Cell("threequarter", "3/4 VIEW", "standing, three-quarter turned view, full body"),
    ]),
    Section("poses", (30, 470), (155, 300), 22, "9:16", False, [
        Cell("walking", "WALKING", "walking mid-stride, full body"),
        Cell("running", "RUNNING", "running mid-stride, dynamic action, full body"),
        Cell("sitting", "SITTING", "sitting on the ground, full body"),
        Cell("jumping", "JUMPING", "jumping in the air, dynamic action, full body"),
    ]),
    Section("expressions", (920, 110), (120, 120), 12, "1:1", True, [
        Cell("smile", "SMILE", "smiling, happy expression"),
        Cell("surprise", "SURPRISE", "surprised, shocked expression, wide eyes"),
        Cell("angry", "ANGRY", "angry expression, furrowed brow"),
        Cell("sad", "SAD", "sad expression, teary eyes"),
        Cell("worried", "WORRIED", "worried, anxious expression"),
    ]),
    Section("vowels", (920, 300), (120, 120), 12, "1:1", True, [
        Cell("v_a", "A", 'mouth open wide saying the vowel "A", neutral eyes'),
        Cell("v_e", "E", 'mouth saying the vowel "E", neutral eyes'),
        Cell("v_i", "I", 'mouth saying the vowel "I", neutral eyes'),
        Cell("v_o", "O", 'mouth rounded saying the vowel "O", neutral eyes'),
        Cell("v_u", "U", 'mouth saying the vowel "U", neutral eyes'),
    ]),
    Section("lighting", (1010, 470), (155, 300), 22, "9:16", False, [
        Cell("daylight", "DAYLIGHT", "standing full body, lit by soft neutral daylight from the front"),
        Cell("backlit", "BACKLIT", "standing full body, backlit with a bright rim light from behind"),
        Cell("night", "NIGHT", "standing full body, lit by cool blue moonlight at night"),
    ]),
]


def _prompt(sec: Section, cell: Cell, identity: str) -> str:
    frame = ("Head-and-shoulders face close-up. " if sec.face
             else "Full body, head to feet, entirely inside the frame. ")
    return (
        "One single anime character on a pure solid white background with nothing behind them. "
        f"The character is identical to the reference: {identity}. The character is {cell.desc}. "
        f"{frame}Only the pose/expression/lighting changes; the identity and the pure-white background "
        "never change. No text, no labels, no border."
    )


def _crop_anchor(sheet: Image.Image) -> bytes:
    w, h = sheet.size
    x0, y0, x1, y1 = REF_CROP
    buf = io.BytesIO()
    sheet.crop((int(x0 * w), int(y0 * h), int(x1 * w), int(y1 * h))).save(buf, format="PNG")
    return buf.getvalue()


async def _generate(client, anchor: bytes, sec: Section, cell: Cell, identity: str, sem) -> bytes:
    async with sem:
        parts = [
            types.Part.from_text(text=_prompt(sec, cell, identity)),
            types.Part.from_text(text="Reference character (match identity, not the pose or crop):"),
            types.Part.from_bytes(data=anchor, mime_type="image/png"),
        ]

        def _call():
            return client.models.generate_content(
                model=IMAGE_MODEL,
                contents=types.Content(role="user", parts=parts),
                config=types.GenerateContentConfig(
                    response_modalities=["IMAGE"],
                    image_config=types.ImageConfig(aspect_ratio=sec.aspect),
                ),
            )

        response = await asyncio.to_thread(_call)
        for cand in response.candidates or []:
            for part in (cand.content.parts if cand.content else []) or []:
                if getattr(part, "inline_data", None) and part.inline_data.data:
                    return part.inline_data.data
        raise RuntimeError("no image in response")


def _autocrop_white(fig: Image.Image) -> Image.Image:
    bg = Image.new("RGB", fig.size, (255, 255, 255))
    diff = ImageChops.difference(fig, bg).point(lambda p: 255 if p > 12 else 0)
    bbox = diff.getbbox()
    return fig.crop(bbox) if bbox else fig


def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    for name in (("arialbd.ttf", "arial.ttf") if bold else ("arial.ttf",)):
        for path in (f"C:/Windows/Fonts/{name}", f"/usr/share/fonts/truetype/dejavu/DejaVuSans{'-Bold' if bold else ''}.ttf"):
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return ImageFont.load_default()


def _place_cell(canvas: Image.Image, draw: ImageDraw.ImageDraw, fig: Image.Image,
                slot_xy: tuple[int, int], slot: tuple[int, int], label: str,
                label_font: ImageFont.FreeTypeFont, label_h: int) -> None:
    sx, sy = slot_xy
    sw, sh = slot
    fig = _autocrop_white(fig)
    fig_h_area = sh - label_h
    scale = min(sw / fig.width, fig_h_area / fig.height)
    fw, fh = max(1, round(fig.width * scale)), max(1, round(fig.height * scale))
    fig = fig.resize((fw, fh), Image.LANCZOS)
    ox = sx + (sw - fw) // 2
    oy = sy + (fig_h_area - fh)          # bottom-align figures on a common baseline
    canvas.paste(fig, (ox, oy))
    # label centered under the slot
    tb = draw.textbbox((0, 0), label, font=label_font)
    tw = tb[2] - tb[0]
    draw.text((sx + (sw - tw) // 2, sy + sh - label_h + 4), label, fill=(20, 20, 20), font=label_font)


def assemble(cells: dict[str, Image.Image], title: str, dont_change: str) -> Image.Image:
    canvas = Image.new("RGB", CANVAS, "white")
    draw = ImageDraw.Draw(canvas)
    title_font = _font(34, bold=True)
    label_font = _font(15, bold=True)
    dc_title_font = _font(15, bold=True)
    dc_font = _font(14)

    draw.text((30, 22), title, fill=(0, 0, 0), font=title_font)

    # DO NOT CHANGE box, top-right
    bx, by, bw, bh = 920, 20, 648, 78
    draw.rectangle((bx, by, bx + bw, by + bh), outline=(0, 0, 0), width=2)
    draw.text((bx + 10, by + 6), "DO NOT CHANGE:", fill=(0, 0, 0), font=dc_title_font)
    ty = by + 26
    for line in dont_change.split("\\n"):
        draw.text((bx + 10, ty), line.strip(), fill=(0, 0, 0), font=dc_font)
        ty += 17

    for sec in SECTIONS:
        ox, oy = sec.origin
        sw, sh = sec.slot
        for i, cell in enumerate(sec.cells):
            fig = cells.get(cell.name)
            slot_xy = (ox + i * (sw + sec.gap), oy)
            if fig is None:
                draw.rectangle((*slot_xy, slot_xy[0] + sw, slot_xy[1] + sh - sec.label_h),
                               outline=(200, 0, 0), width=1)
                continue
            _place_cell(canvas, draw, fig, slot_xy, sec.slot, cell.label, label_font, sec.label_h)
    return canvas


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sheet", type=Path, required=True, help="source sheet PNG (identity anchor)")
    parser.add_argument("--title", type=str, default="CHARACTER")
    parser.add_argument("--identity", type=str, required=True, help="locked-appearance clause for the gen prompt")
    parser.add_argument("--dont-change", type=str, default="", help="DO NOT CHANGE box text (use \\n for lines)")
    parser.add_argument("--yes", action="store_true")
    args = parser.parse_args()

    sheet_path = args.sheet if args.sheet.is_absolute() else REPO_ROOT / args.sheet
    if not sheet_path.exists():
        print(f"sheet not found: {sheet_path}", file=sys.stderr)
        return 1

    all_cells = [(sec, c) for sec in SECTIONS for c in sec.cells]
    if not args.yes:
        print(f"{len(all_cells)} {IMAGE_MODEL} gens. Re-run with --yes.")
        return 1

    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        print("GEMINI_API_KEY not set", file=sys.stderr)
        return 1

    sheet = Image.open(sheet_path).convert("RGB")
    anchor = _crop_anchor(sheet)
    out_dir = sheet_path.parent / "assembled"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "_anchor.png").write_bytes(anchor)

    client = genai.Client(api_key=api_key)
    sem = asyncio.Semaphore(MAX_CONCURRENCY)

    async def one(sec: Section, cell: Cell):
        try:
            data = await _generate(client, anchor, sec, cell, args.identity, sem)
            (out_dir / f"{sec.name}_{cell.name}.png").write_bytes(data)
            print(f"  {sec.name}/{cell.name}: ok")
            return cell.name, Image.open(io.BytesIO(data)).convert("RGB")
        except Exception as exc:
            print(f"  {sec.name}/{cell.name}: FAILED: {exc}", file=sys.stderr)
            return cell.name, None

    print(f"generating {len(all_cells)} cells -> {out_dir}")
    results = await asyncio.gather(*(one(sec, c) for sec, c in all_cells))
    cells = {name: img for name, img in results if img is not None}
    failed = [name for name, img in results if img is None]

    sheet_out = assemble(cells, args.title, args.dont_change)
    out_path = out_dir / "assembled_sheet.png"
    sheet_out.save(out_path)
    print(f"\n{len(cells)}/{len(all_cells)} cells ok" + (f" (failed: {failed})" if failed else ""))
    print(f"assembled sheet -> {out_path}")
    print("Eyeball: does it read as a clean, coherent character sheet? consistent identity + scale + baseline?")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

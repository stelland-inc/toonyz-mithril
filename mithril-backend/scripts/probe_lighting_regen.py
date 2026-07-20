"""Prototype option 2: fix the lighting panels by REGENERATING each figure standalone on white.

The character sheet's three lighting panels (DAYLIGHT/BACKLIT/NIGHT) come back with colored/dark
backdrops instead of white. Option 1 (mask the existing panel + composite to white) was prototyped
and failed: Gemini masks truncate, and local pixel separation destroys the character on exactly the
dark panels — navy coat + black boots on a black backdrop are dark-on-dark, no edge to separate (see
the memory note project_grid_retry_gate). The information needed to lift the boots off the backdrop
was never there once the model fused them.

Option 2 never separates anything. It regenerates each lighting figure as a SINGLE subject on a pure
white page — the one case the model handles cleanly (object sheets never add a backdrop) — so the
boots stay black-on-white and fully visible. The three figures would then composite into the row-4
slots. This probe tests the generation half: does "backlit"/"night" keep the background white when
the subject is alone, and does the character stay on-model?

    export GEMINI_API_KEY=...
    python mithril-backend/scripts/probe_lighting_regen.py \
        --sheet .probe/20260720_095447/A5_revised_blank/01.png --runs 2 --yes

Writes each lighting figure + a white composite strip under <sheet-dir>/lighting_regen/.
"""

import argparse
import asyncio
import io
import os
import sys
from pathlib import Path

from google import genai
from google.genai import types
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[2]

IMAGE_MODEL = "gemini-3-pro-image-preview"
MAX_CONCURRENCY = 3

# Fractional crop of the front-turnaround figure (top-left of the sheet) used as the identity anchor.
# A single clean figure, so the model generates ONE figure rather than copying the sheet layout.
REF_CROP = (0.03, 0.10, 0.16, 0.58)  # (x0, y0, x1, y1) as fractions of sheet W, H

# Each clause leans hard on "background stays pure white" because "backlit"/"night" otherwise pull a
# dark backdrop — that pull is the whole defect, and the point is to see if it survives on a lone
# subject where it is far more controllable than inside the sheet.
LIGHTING = {
    "daylight": "Lit by soft neutral daylight from the front.",
    "backlit": (
        "Backlit: a bright rim light outlines the character from behind, the front is in gentle "
        "shadow. The background stays pure solid white — do NOT darken it, no dark backdrop."
    ),
    "night": (
        "Lit by cool blue moonlight, as if at night. The background stays pure solid white — do NOT "
        "paint a night sky, gradient, or any dark or colored backdrop."
    ),
}


def _prompt(desc: str) -> str:
    return (
        "One single full-body anime character, standing straight, facing forward, on a pure solid "
        "white background with nothing behind them. The character is identical to the reference: same "
        "silver hair in a high ponytail, violet eyes, navy military coat with gold trim, black "
        f"knee-high boots. {desc} Only the light on the character changes; the background is always "
        "pure white. Full body, head to boots, entirely inside the frame."
    )


async def generate(client: genai.Client, ref_bytes: bytes, desc: str, sem: asyncio.Semaphore) -> bytes:
    async with sem:
        parts = [
            types.Part.from_text(text=_prompt(desc)),
            types.Part.from_text(text="Reference character (match identity, not the pose or crop):"),
            types.Part.from_bytes(data=ref_bytes, mime_type="image/png"),
        ]

        def _call():
            return client.models.generate_content(
                model=IMAGE_MODEL,
                contents=types.Content(role="user", parts=parts),
                config=types.GenerateContentConfig(
                    response_modalities=["IMAGE"],
                    image_config=types.ImageConfig(aspect_ratio="9:16"),
                ),
            )

        response = await asyncio.to_thread(_call)
        for cand in response.candidates or []:
            for part in (cand.content.parts if cand.content else []) or []:
                if getattr(part, "inline_data", None) and part.inline_data.data:
                    return part.inline_data.data
        raise RuntimeError("no image in response")


def make_ref(sheet: Image.Image) -> bytes:
    w, h = sheet.size
    x0, y0, x1, y1 = REF_CROP
    crop = sheet.crop((int(x0 * w), int(y0 * h), int(x1 * w), int(y1 * h)))
    buf = io.BytesIO()
    crop.save(buf, format="PNG")
    return buf.getvalue()


def composite_strip(figs: dict[str, Image.Image]) -> Image.Image:
    """Lay the three figures side by side on one white strip, as they'd sit in the sheet's row 4."""
    order = [k for k in ("daylight", "backlit", "night") if k in figs]
    ph = 900
    resized = []
    for k in order:
        f = figs[k]
        w = round(f.width * ph / f.height)
        resized.append(f.resize((w, ph), Image.LANCZOS))
    gap = 40
    strip = Image.new("RGB", (sum(r.width for r in resized) + gap * (len(resized) + 1), ph + 2 * gap), "white")
    x = gap
    for r in resized:
        strip.paste(r, (x, gap))
        x += r.width + gap
    return strip


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sheet", type=Path, required=True, help="source sheet PNG (identity reference)")
    parser.add_argument("--runs", type=int, default=1, help="figures per lighting condition")
    parser.add_argument("--yes", action="store_true")
    args = parser.parse_args()

    sheet_path = args.sheet if args.sheet.is_absolute() else REPO_ROOT / args.sheet
    if not sheet_path.exists():
        print(f"sheet not found: {sheet_path}", file=sys.stderr)
        return 1

    n = len(LIGHTING) * args.runs
    if not args.yes:
        print(f"{n} {IMAGE_MODEL} image calls (3 lighting x {args.runs} runs). Re-run with --yes.")
        return 1

    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        print("GEMINI_API_KEY not set", file=sys.stderr)
        return 1

    sheet = Image.open(sheet_path).convert("RGB")
    ref_bytes = make_ref(sheet)
    out_dir = sheet_path.parent / "lighting_regen"
    out_dir.mkdir(parents=True, exist_ok=True)
    Image.open(io.BytesIO(ref_bytes)).save(out_dir / "_reference.png")

    client = genai.Client(api_key=api_key)
    sem = asyncio.Semaphore(MAX_CONCURRENCY)

    async def one(light: str, desc: str, run: int):
        try:
            data = await generate(client, ref_bytes, desc, sem)
            path = out_dir / f"{light}_{run:02d}.png"
            path.write_bytes(data)
            print(f"  {light} run {run}: ok -> {path.name}")
            return light, run, Image.open(io.BytesIO(data)).convert("RGB")
        except Exception as exc:
            print(f"  {light} run {run}: FAILED: {exc}", file=sys.stderr)
            return light, run, None

    print(f"generating {n} figures -> {out_dir}")
    results = await asyncio.gather(
        *(one(light, desc, run) for light, desc in LIGHTING.items() for run in range(1, args.runs + 1))
    )

    # Composite the first successful run of each lighting into one white strip.
    first: dict[str, Image.Image] = {}
    for light, run, img in results:
        if img is not None and light not in first:
            first[light] = img
    if first:
        strip = composite_strip(first)
        strip.save(out_dir / "composite_strip.png")
        print(f"\ncomposite strip -> {out_dir / 'composite_strip.png'}")
    print("Eyeball: white background on backlit/night? boots black + visible? character on-model?")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

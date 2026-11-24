"""Anchor-bootstrap prototype: produce a clean front-view identity anchor WITH NO source sheet.

The assembler (probe_sheet_assemble.py) anchors every cell to a front-turnaround figure cropped from an
EXISTING sheet. In production PropDesigner has no existing sheet — it is generating one — so that crop
anchor doesn't exist. This probe tests whether the anchor can be BOOTSTRAPPED from what a real job has:
an appearance/identity clause, and optionally a user-supplied reference image (character art / face).

It answers two things:
  1. Does identity-text (+ optional reference image) produce a clean, full-body, on-white front figure
     usable as the anchor? (eyeball the saved runs)
  2. Does a bootstrapped anchor actually WORK as an anchor — i.e. chain a downstream cell (back view,
     night) off it and confirm the identity carries. (--chain; judged vs the anchor)

    export GEMINI_API_KEY=...
    # text-only bootstrap:
    python mithril-backend/scripts/probe_anchor_bootstrap.py \
        --identity "Hair: Red, Eyes: Brown, Costume: deep blue embroidered tunic, white ruffled cravat, red gem brooch, dark trousers, black boots, silver trim" \
        --runs 3 --chain --yes
    # reference-image bootstrap (match a provided character art / face):
    python mithril-backend/scripts/probe_anchor_bootstrap.py --identity "..." --ref path/to/ref.png --runs 3 --chain --yes

Writes anchor runs + (with --chain) derived cells + judge scores under --out (default ./anchor_bootstrap/).
"""

import argparse
import asyncio
import io
import json
import os
import sys
from pathlib import Path

from google import genai
from google.genai import types
from PIL import Image

IMAGE_MODEL = "gemini-3-pro-image-preview"
JUDGE_MODEL = "gemini-3.5-flash-lite"
MAX_CONCURRENCY = 3

# Downstream cells used only to prove a bootstrapped anchor holds identity when chained.
CHAIN_CELLS = {
    "back": "standing, seen from behind, back view, full body",
    "night": "standing full body, lit by cool blue moonlight at night",
}

JUDGE_PROMPT = (
    "You are an identity-consistency judge. Compare the CANDIDATE to the REFERENCE — same character "
    "intended. Judge ONLY preservation of fixed identity: hair color/style, eye color, and the "
    "costume/outfit design and colors. IGNORE pose, expression, camera angle, lighting, crop, background. "
    "Return JSON."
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


def _anchor_prompt(identity: str, has_ref: bool) -> str:
    ref_clause = (
        "Match the character in the reference image (face, hair, outfit); keep the design but redraw as a "
        "clean full-body front turnaround. " if has_ref else ""
    )
    return (
        "A clean character-reference-sheet front view: one single anime character standing straight, "
        "facing forward, arms relaxed at the sides, full body from head to feet entirely inside the frame, "
        "on a pure solid white background with nothing behind them. "
        f"{ref_clause}The character: {identity}. "
        "Neutral expression, even flat lighting, no shadow on the background. No text, no labels, no border."
    )


def _cell_prompt(identity: str, desc: str) -> str:
    return (
        "One single anime character on a pure solid white background with nothing behind them. "
        f"The character is identical to the reference: {identity}. The character is {desc}. "
        "Full body, head to feet, inside the frame. Only the pose/lighting changes; identity and the "
        "pure-white background never change. No text, no labels, no border."
    )


async def _gen_image(client, prompt: str, refs: list[bytes], sem) -> bytes:
    async with sem:
        parts: list = [types.Part.from_text(text=prompt)]
        if refs:
            parts.append(types.Part.from_text(text="Reference character (match identity, not pose/crop):"))
            parts += [types.Part.from_bytes(data=r, mime_type="image/png") for r in refs]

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


async def _judge(client, ref: bytes, cand: bytes, sem) -> dict:
    async with sem:
        parts = [
            types.Part.from_text(text=JUDGE_PROMPT),
            types.Part.from_text(text="REFERENCE:"),
            types.Part.from_bytes(data=ref, mime_type="image/png"),
            types.Part.from_text(text="CANDIDATE:"),
            types.Part.from_bytes(data=cand, mime_type="image/png"),
        ]

        def _call():
            return client.models.generate_content(
                model=JUDGE_MODEL,
                contents=types.Content(role="user", parts=parts),
                config=types.GenerateContentConfig(response_mime_type="application/json", response_schema=JUDGE_SCHEMA),
            )

        return json.loads((await asyncio.to_thread(_call)).text)


def _to_png(data: bytes) -> bytes:
    buf = io.BytesIO()
    Image.open(io.BytesIO(data)).convert("RGB").save(buf, format="PNG")
    return buf.getvalue()


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--identity", type=str, required=True, help="appearance/identity clause")
    parser.add_argument("--ref", type=Path, action="append", default=[], help="reference image(s) to match (optional, repeatable)")
    parser.add_argument("--runs", type=int, default=3, help="anchor candidates to generate")
    parser.add_argument("--chain", action="store_true", help="chain downstream cells off the best anchor + judge them")
    parser.add_argument("--out", type=Path, default=Path("anchor_bootstrap"))
    parser.add_argument("--yes", action="store_true")
    args = parser.parse_args()

    refs: list[bytes] = []
    for p in args.ref:
        if not p.exists():
            print(f"ref not found: {p}", file=sys.stderr)
            return 1
        refs.append(_to_png(p.read_bytes()))

    n = args.runs + (len(CHAIN_CELLS) if args.chain else 0)
    n_judge = args.runs + (len(CHAIN_CELLS) if args.chain else 0)  # judge each anchor vs ref (if ref) + chained cells
    if not args.yes:
        mode = f"reference-conditioned ({len(refs)} ref)" if refs else "text-only"
        print(f"{n} {IMAGE_MODEL} gens + up to {n_judge} judge calls. Mode: {mode}. Re-run with --yes.")
        return 1

    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        print("GEMINI_API_KEY not set", file=sys.stderr)
        return 1

    out_dir = args.out if args.out.is_absolute() else Path.cwd() / args.out
    out_dir.mkdir(parents=True, exist_ok=True)
    for i, r in enumerate(refs):
        (out_dir / f"_ref_{i}.png").write_bytes(r)

    client = genai.Client(api_key=api_key)
    sem = asyncio.Semaphore(MAX_CONCURRENCY)

    # --- Generate anchor candidates ---
    async def gen_anchor(run: int):
        try:
            data = _to_png(await _gen_image(client, _anchor_prompt(args.identity, bool(refs)), refs, sem))
            (out_dir / f"anchor_{run:02d}.png").write_bytes(data)
            print(f"  anchor run {run}: ok")
            return run, data
        except Exception as exc:
            print(f"  anchor run {run}: FAILED: {exc}", file=sys.stderr)
            return run, None

    print(f"bootstrapping {args.runs} anchor candidates -> {out_dir}")
    anchors = [(r, d) for r, d in await asyncio.gather(*(gen_anchor(r) for r in range(1, args.runs + 1))) if d]
    if not anchors:
        print("no anchor generated", file=sys.stderr)
        return 1

    # If a reference was given, score each anchor against it and pick the best; else pick run 1.
    scores: dict[int, dict] = {}
    if refs:
        judged = await asyncio.gather(*(_judge(client, refs[0], d, sem) for _, d in anchors))
        scores = {anchors[i][0]: judged[i] for i in range(len(anchors))}
        best_run, best_data = max(anchors, key=lambda rd: scores[rd[0]]["overall_score"])
        print("\nanchor vs reference:")
        for run, _ in anchors:
            j = scores[run]
            print(f"  anchor {run:02d}: score={j['overall_score']} hair={j['hair_match']} eye={j['eye_match']} outfit={j['outfit_match']}")
    else:
        best_run, best_data = anchors[0]
    (out_dir / "anchor_best.png").write_bytes(best_data)
    print(f"\nbest anchor: run {best_run:02d} -> anchor_best.png")

    # --- Chain: prove the bootstrapped anchor works AS an anchor ---
    chain_report = {}
    if args.chain:
        async def chain_one(name: str, desc: str):
            try:
                data = _to_png(await _gen_image(client, _cell_prompt(args.identity, desc), [best_data], sem))
                (out_dir / f"chain_{name}.png").write_bytes(data)
                verdict = await _judge(client, best_data, data, sem)
                print(f"  chain {name}: score={verdict['overall_score']} hair={verdict['hair_match']} "
                      f"eye={verdict['eye_match']} outfit={verdict['outfit_match']}")
                return name, verdict
            except Exception as exc:
                print(f"  chain {name}: FAILED: {exc}", file=sys.stderr)
                return name, {"overall_score": 0, "notes": str(exc)}

        print("\nchaining downstream cells off the bootstrapped anchor:")
        chain_report = dict(await asyncio.gather(*(chain_one(n, d) for n, d in CHAIN_CELLS.items())))

    summary = {
        "mode": "reference" if refs else "text-only",
        "identity": args.identity,
        "anchor_scores_vs_ref": {r: scores[r]["overall_score"] for r in scores} if scores else None,
        "best_anchor_run": best_run,
        "chain": {k: v.get("overall_score") for k, v in chain_report.items()} if chain_report else None,
    }
    (out_dir / "results.json").write_text(json.dumps(summary, indent=2))
    print("\nEyeball anchor_best.png: clean full-body front figure on WHITE, on-model, whole body in frame?")
    if args.chain:
        print("Eyeball chain_*.png + scores: does identity carry from the bootstrapped anchor?")
    print(f"results -> {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

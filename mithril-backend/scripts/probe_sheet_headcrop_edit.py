"""Test the whole-sheet head-crop EDIT prompt: one image-to-image pass over a finished sheet.

The prompt asks the model to crop the head out of 11 named panels and leave the other 8 (5
expressions, 5 visemes, silhouette) byte-identical. That second half is the claim under test —
image models resample the whole canvas, so "do not modify any other panel" may not be honourable.

This measures instead of eyeballing (see project_face_identity_judge_wrong_rubric — two eyeball
calls already died under measurement):

  1. detect all panel boxes on the INPUT sheet (box_2d, 1 flash call)
  2. run the edit (1 image gen)
  3. per panel: mean absolute pixel diff input-vs-edited, on the SAME boxes
  4. per panel: "is a head visible above the neckline" yes/no, before and after (flash, binary —
     a question the judge can actually answer, unlike face geometry)

Verdict is mechanical: the prompt works only if every TARGET panel loses its head AND every
KEEP panel's diff stays near zero.

    export GEMINI_API_KEY=...
    python mithril-backend/scripts/probe_sheet_headcrop_edit.py \
        --sheet ~/Downloads/assembled/assembled_sheet.png --yes

Writes edited.png, diff_heatmap.png, boxes_overlay.png and report.json next to the sheet.
"""

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

import numpy as np
from google import genai
from google.genai import types
from PIL import Image, ImageDraw

REPO_ROOT = Path(__file__).resolve().parents[2]

EDIT_MODEL = "gemini-3-pro-image-preview"
FLASH_MODEL = "gemini-3.5-flash-lite"

# The 11 panels the prompt targets, and the 8 it promises to leave alone.
TARGETS = ["FRONT", "LEFT SIDE", "RIGHT SIDE", "BACK", "WALKING", "RUNNING",
           "SITTING", "JUMPING", "DAYLIGHT", "BACKLIT", "NIGHT"]
KEEP = ["NEUTRAL", "SMILE", "SURPRISE", "ANGRY", "SAD",
        "A", "E", "I", "O", "U", "SILHOUETTE"]

# Panels the prompt cannot damage even in principle — no head to begin with.
NO_FACE = {"SILHOUETTE"}

# v1 measured 4/11 — only the turnaround row obeyed. The other seven came back with a bald
# flesh-coloured mannequin head: the model read "crop out the head" as a paint op on the head
# rather than a reframe of the panel. v2 changes three things and nothing else, so the delta is
# attributable: end-state phrasing instead of deletion phrasing, the observed artifact forbidden
# by name, and the compositional move ("shift the figure down") stated outright. It also drops
# the 19-panel enumeration for spatial grouping — shorter prompt, and it sidesteps the two-line
# STANDING DAYLIGHT / STANDING BACKLIT labels that v1's detection missed.
PROMPTS = {
    "v1": (
        "Edit this character sheet image. In these 11 panels only — FRONT, LEFT SIDE, RIGHT SIDE, "
        "BACK, WALKING, RUNNING, SITTING, JUMPING, DAYLIGHT, BACKLIT, NIGHT — crop out the head "
        "completely: frame each figure from the neck down only, with no head, hair, or facial "
        "features visible above the neckline. Use a clean, natural neckline, not an abrupt cut. "
        "Keep the pose, outfit, colors, and proportions in these panels exactly as they are — only "
        "remove the head region. Do not modify any other panel. Leave the NEUTRAL, SMILE, SURPRISE, "
        "ANGRY, SAD expression panels, the A, E, I, O, U viseme panels, and the SILHOUETTE panel "
        "completely unchanged — these already show the face correctly and must stay exactly as-is. "
        "Keep the same layout, panel labels, background color, and overall composition of the sheet."
    ),
    "v2": (
        "Reframe the figures in this character sheet so their heads fall outside the frame.\n\n"
        "Apply to the four leftmost figures in the top row (FRONT, LEFT SIDE, RIGHT SIDE, BACK) and "
        "every figure in the bottom row (WALKING, RUNNING, SITTING, JUMPING, and the three lighting "
        "panels). Not the black silhouette.\n\n"
        "In each of those panels the highest visible part of the body is the neck and the collar, "
        "and above the neckline there is only background. Do not draw a bald head, a blank face, or "
        "a featureless skull — there is no head shape at all, as if the panel were cropped just "
        "below the chin. Shift each figure down inside its panel so the neckline sits near the top "
        "of the figure area.\n\n"
        "Keep every pose, outfit, color and body proportion exactly as it is. Leave the silhouette, "
        "the face panels, the labels and the background unchanged."
    ),
}

DETECT_PROMPT = (
    "This is an anime character reference sheet. Every figure sits in its own panel with a text "
    "label drawn under it. Give the bounding box of each panel's FIGURE AREA — the region the "
    "character occupies, excluding the label text. Return a JSON list of "
    '{"box_2d": [ymin, xmin, ymax, xmax] normalized 0-1000, "label": "<the panel label verbatim>"}, '
    "one entry per panel, using the label exactly as written on the sheet."
)

HEAD_PROMPT = (
    "This is one panel cropped from a character reference sheet. Is a head visible — any part of "
    "the skull, hair, face, or facial features above the neckline? A figure framed from the neck "
    "down has no head. A solid black silhouette with a head shape still counts as a head. "
    'Answer JSON: {"head_visible": true|false, "note": "<5 words>"}'
)

DIFF_UNCHANGED = 2.0   # mean abs 0-255 diff below this reads as "not touched" (JPEG-ish noise floor)
DIFF_CHANGED = 8.0     # above this the panel was clearly regenerated


def box_to_px(box_2d, w, h):
    ymin, xmin, ymax, xmax = box_2d
    return (
        max(0, round(xmin / 1000 * w)),
        max(0, round(ymin / 1000 * h)),
        min(w, round(xmax / 1000 * w)),
        min(h, round(ymax / 1000 * h)),
    )


def norm(label: str) -> str:
    """Normalise a detected label to bare words: 'FRONT VIEW' and 'STANDING\\nDAYLIGHT' -> FRONT / DAYLIGHT."""
    s = "".join(c if c.isalnum() else " " for c in label.upper())
    return " ".join(w for w in s.split() if w not in {"VIEW", "STANDING", "POSE"})


def find_box(boxes: dict, name: str):
    """Exact match first, then containment either way — 'STANDING DAYLIGHT' holds 'DAYLIGHT'."""
    key = norm(name)
    if key in boxes:
        return boxes[key]
    hits = [b for k, b in boxes.items() if key and (key in k or k in key)]
    return hits[0] if len(hits) == 1 else None


async def _flash_json(client, prompt: str, img_bytes: bytes) -> dict | list:
    def _call():
        return client.models.generate_content(
            model=FLASH_MODEL,
            contents=types.Content(
                role="user",
                parts=[
                    types.Part.from_text(text=prompt),
                    types.Part.from_bytes(data=img_bytes, mime_type="image/png"),
                ],
            ),
            config=types.GenerateContentConfig(response_mime_type="application/json"),
        )

    response = await asyncio.to_thread(_call)
    return json.loads(response.text)


async def _edit(client, sheet_bytes: bytes, prompt: str) -> bytes:
    def _call():
        return client.models.generate_content(
            model=EDIT_MODEL,
            contents=types.Content(
                role="user",
                parts=[
                    types.Part.from_text(text=prompt),
                    types.Part.from_bytes(data=sheet_bytes, mime_type="image/png"),
                ],
            ),
            config=types.GenerateContentConfig(response_modalities=["IMAGE"]),
        )

    response = await asyncio.to_thread(_call)
    for cand in response.candidates or []:
        for part in (cand.content.parts if cand.content else []) or []:
            if getattr(part, "inline_data", None) and part.inline_data.data:
                return part.inline_data.data
    raise RuntimeError("no image in edit response")


def _crop_bytes(img: Image.Image, box) -> bytes:
    import io

    buf = io.BytesIO()
    img.crop(box).save(buf, format="PNG")
    return buf.getvalue()


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sheet", type=Path, required=True)
    parser.add_argument("--out", type=Path, help="default: <sheet-dir>/headcrop_edit")
    parser.add_argument("--variant", choices=sorted(PROMPTS), default="v2")
    parser.add_argument("--yes", action="store_true")
    args = parser.parse_args()

    sheet_path = args.sheet.expanduser()
    if not sheet_path.is_absolute():
        sheet_path = REPO_ROOT / sheet_path
    if not sheet_path.exists():
        print(f"sheet not found: {sheet_path}", file=sys.stderr)
        return 1
    out_dir = (args.out or sheet_path.parent / f"headcrop_edit_{args.variant}").expanduser()

    if not args.yes:
        print(f"variant {args.variant}: 1 {EDIT_MODEL} edit + 1 detect + up to 38 {FLASH_MODEL} head checks. Re-run with --yes.")
        return 1

    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        print("GEMINI_API_KEY not set", file=sys.stderr)
        return 1
    client = genai.Client(api_key=api_key)
    out_dir.mkdir(parents=True, exist_ok=True)

    src = Image.open(sheet_path).convert("RGB")
    sheet_bytes = sheet_path.read_bytes()

    print("detecting panels ...")
    detected = await _flash_json(client, DETECT_PROMPT, sheet_bytes)
    boxes = {}
    for entry in detected:
        key = norm(entry.get("label", ""))
        if key:
            boxes[key] = box_to_px(entry["box_2d"], src.width, src.height)
    print(f"  {len(boxes)} panels: {', '.join(sorted(boxes))}")

    overlay = src.copy()
    draw = ImageDraw.Draw(overlay)
    for key, box in boxes.items():
        draw.rectangle(box, outline=(255, 0, 0), width=3)
        draw.text((box[0] + 4, box[1] + 4), key, fill=(255, 0, 0))
    overlay.save(out_dir / "boxes_overlay.png")

    print(f"running edit ({EDIT_MODEL}, prompt {args.variant}) ...")
    edited_bytes = await _edit(client, sheet_bytes, PROMPTS[args.variant])
    (out_dir / "edited.png").write_bytes(edited_bytes)
    edited = Image.open(out_dir / "edited.png").convert("RGB")

    reflow = edited.size != src.size
    if reflow:
        print(f"  ! output {edited.size} != input {src.size} — resizing to compare")
        edited = edited.resize(src.size, Image.LANCZOS)

    a = np.asarray(src, dtype=np.int16)
    b = np.asarray(edited, dtype=np.int16)
    diff = np.abs(a - b).mean(axis=2)
    Image.fromarray(np.clip(diff * 3, 0, 255).astype(np.uint8)).save(out_dir / "diff_heatmap.png")
    print(f"  whole-sheet mean diff: {diff.mean():.1f}")

    print("checking heads (before/after per panel) ...")
    sem = asyncio.Semaphore(6)

    async def head(img: Image.Image, box) -> bool | None:
        async with sem:
            try:
                res = await _flash_json(client, HEAD_PROMPT, _crop_bytes(img, box))
                return bool(res.get("head_visible"))
            except Exception as e:  # a failed check must not read as a pass
                print(f"    head check failed: {type(e).__name__}: {e}")
                return None

    panels = [(p, True) for p in TARGETS] + [(p, False) for p in KEEP]
    checks = []
    for name, is_target in panels:
        box = find_box(boxes, name)
        if box is None:
            continue
        checks.append((name, is_target, box,
                       asyncio.ensure_future(head(src, box)),
                       asyncio.ensure_future(head(edited, box))))
    await asyncio.gather(*[f for c in checks for f in c[3:]])

    rows = []
    for name, is_target, box, f_before, f_after in checks:
        x0, y0, x1, y1 = box
        rows.append({
            "panel": name,
            "role": "target" if is_target else "keep",
            "mean_diff": round(float(diff[y0:y1, x0:x1].mean()), 2),
            "head_before": f_before.result(),
            "head_after": f_after.result(),
        })

    missing = [n for n, _ in panels if find_box(boxes, n) is None]
    print()
    print(f"{'panel':<12} {'role':<7} {'diff':>6}  head before/after")
    for r in rows:
        print(f"{r['panel']:<12} {r['role']:<7} {r['mean_diff']:>6.2f}  "
              f"{str(r['head_before']):<5} -> {r['head_after']}")
    if missing:
        print(f"\nNOT DETECTED (excluded from the verdict, not passes): {', '.join(missing)}")

    # Verdict — mechanical, no eyeballing.
    tgt = [r for r in rows if r["role"] == "target"]
    kp = [r for r in rows if r["role"] == "keep" and r["panel"] not in NO_FACE]
    cropped = [r for r in tgt if r["head_after"] is False]
    kept_faces = [r for r in kp if r["head_after"] is True]
    touched = [r for r in rows if r["role"] == "keep" and r["mean_diff"] > DIFF_CHANGED]
    clean = [r for r in rows if r["role"] == "keep" and r["mean_diff"] <= DIFF_UNCHANGED]

    print()
    print(f"heads removed:        {len(cropped)}/{len(tgt)} target panels")
    print(f"faces still present:  {len(kept_faces)}/{len(kp)} keep panels")
    print(f"keep panels untouched (diff <= {DIFF_UNCHANGED}): {len(clean)}/{len(rows) - len(tgt)}")
    print(f"keep panels regenerated (diff > {DIFF_CHANGED}):  {len(touched)}/{len(rows) - len(tgt)}")
    if reflow:
        print("layout reflowed — output dimensions changed, boxes are approximate")

    passed = (not missing and not reflow
              and len(cropped) == len(tgt)
              and len(kept_faces) == len(kp)
              and not touched)
    print(f"\nVERDICT: {'PASS' if passed else 'FAIL'}")

    report = {
        "sheet": str(sheet_path),
        "edit_model": EDIT_MODEL,
        "variant": args.variant,
        "input_size": list(src.size),
        "output_size": list(Image.open(out_dir / 'edited.png').size),
        "reflow": reflow,
        "whole_sheet_mean_diff": round(float(diff.mean()), 2),
        "not_detected": missing,
        "panels": rows,
        "passed": passed,
    }
    (out_dir / "report.json").write_text(json.dumps(report, indent=2))
    print(f"-> {out_dir}")
    return 0 if passed else 2


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

"""
Diagnostic probe for the webtoon-reframe 400 INVALID_ARGUMENT.

Isolates the *reframe* Gemini call (step 2) from the queue and from step 1, and
hammers it N times across a few variants so we can tell apart:

  * server-side intermittent  -> mixed pass/fail, ~75% success (retry masks it)
  * deterministic content bug  -> one variant fails 100%, another passes 100%

Variants (each run N times):
  full        : pre-padded canvas + full reframe prompt (exactly what prod sends)
  minimal     : pre-padded canvas + a short generic outpaint prompt
  no-canvas   : raw source image (no canvas) + full reframe prompt
  no-regions  : pre-padded canvas + reframe prompt with NO reserved-region text

Usage (from mithril-backend/, inside the backend env where deps are installed):

  python scripts/diagnose_reframe_400.py --image <s3-key|https-url|local-path> \
      [--api-key KEY] [--runs 8] [--target-width 800] [--aspect-ratio 0.75] \
      [--variants full,minimal,no-canvas,no-regions]

If --api-key is omitted, settings.gemini_api_key (GEMINI_API_KEY) is used.
"""

import argparse
import asyncio
import os
import sys
from collections import Counter
from pathlib import Path

# Make `app` importable when run as a plain script from mithril-backend/.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.workers.handlers.webtoon_reframe_generation import (  # noqa: E402
    _build_reframe_prompt,
    _compose_reframe_canvas,
    _downscale_for_gemini,
    _call_gemini_generate,
)


async def _load_image(image_arg: str) -> bytes:
    """Load the probe image from a local path, https URL, or S3 key."""
    if os.path.exists(image_arg):
        return Path(image_arg).read_bytes()
    from app.services.s3 import download_image, get_image_url

    url = image_arg if image_arg.startswith("https://") else get_image_url(image_arg)
    return await download_image(url)


_MINIMAL_PROMPT = (
    "Outpaint this image to fill the full canvas. Extend the existing background "
    "naturally to the edges. Keep the original art, style, and colors. Do not add "
    "new characters or objects."
)


def _build_inputs(
    variant: str,
    source_bytes: bytes,
    target_width: int,
    target_height: int,
    prod_prompt: str,
) -> tuple[list[tuple[bytes, str]], str]:
    """Return (input_images, prompt) for a given variant."""
    if variant == "no-canvas":
        mime, data = _downscale_for_gemini(source_bytes, "image/png")
        return [(data, mime)], prod_prompt

    canvas = _compose_reframe_canvas(source_bytes, target_width, target_height)
    mime, data = _downscale_for_gemini(canvas, "image/png")
    inputs = [(data, mime)]

    if variant == "minimal":
        return inputs, _MINIMAL_PROMPT
    return inputs, prod_prompt  # "full" == current prod prompt


async def _run_variant(
    variant: str,
    inputs: list[tuple[bytes, str]],
    prompt: str,
    api_key: str,
    runs: int,
) -> Counter:
    outcomes: Counter = Counter()
    for i in range(runs):
        try:
            data, _ = await _call_gemini_generate(
                input_images=inputs,
                prompt=prompt,
                api_key=api_key,
                is_nsfw=False,
                job_id=f"probe-{variant}",
                step=f"reframe/{variant}",
            )
            outcomes["ok"] += 1
            print(f"  [{variant}] run {i + 1}/{runs}: OK ({len(data)} bytes)")
        except Exception as exc:  # noqa: BLE001
            key = "400" if "INVALID_ARGUMENT" in str(exc) or "400" in str(exc)[:8] else type(exc).__name__
            outcomes[key] += 1
            print(f"  [{variant}] run {i + 1}/{runs}: FAIL ({key}) -> {str(exc)[:160]}")
    return outcomes


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--image", required=True, help="local path, https URL, or S3 key")
    parser.add_argument("--api-key", default=None)
    parser.add_argument("--runs", type=int, default=8)
    parser.add_argument("--target-width", type=int, default=800)
    parser.add_argument("--aspect-ratio", type=float, default=0.75, help="W/H")
    parser.add_argument("--variants", default="full,minimal,no-canvas")
    args = parser.parse_args()

    api_key = args.api_key
    if not api_key:
        from app.config import get_settings

        api_key = get_settings().gemini_api_key
    if not api_key:
        print("ERROR: no API key (pass --api-key or set GEMINI_API_KEY)")
        sys.exit(2)

    target_width = args.target_width
    target_height = int(round(target_width / max(args.aspect_ratio, 0.01)))

    print(f"Loading image: {args.image}")
    source_bytes = await _load_image(args.image)
    print(f"Loaded {len(source_bytes)} bytes; target {target_width}x{target_height}\n")

    # "full" now sends the current prod reframe prompt (post-fix: concise).
    prod_prompt = _build_reframe_prompt(style_prompt=None, is_nsfw=False)

    summary: dict[str, Counter] = {}
    for variant in [v.strip() for v in args.variants.split(",") if v.strip()]:
        print(f"=== variant: {variant} ({args.runs} runs) ===")
        inputs, prompt = _build_inputs(
            variant, source_bytes, target_width, target_height, prod_prompt
        )
        summary[variant] = await _run_variant(variant, inputs, prompt, api_key, args.runs)
        print()

    print("================ SUMMARY ================")
    for variant, outcomes in summary.items():
        ok = outcomes.get("ok", 0)
        total = sum(outcomes.values())
        detail = ", ".join(f"{k}={v}" for k, v in outcomes.items())
        print(f"  {variant:12} {ok}/{total} ok   ({detail})")
    print("\nReading the result:")
    print("  - all variants ~mixed     -> server-side intermittent; rely on retries")
    print("  - 'full' 0/N but others ok -> deterministic; the failing factor is isolated")


if __name__ == "__main__":
    asyncio.run(main())

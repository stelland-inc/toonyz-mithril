"""Does Gemini accept the RC3 staging response schema for each gate combination? (PAID, tiny)

Gemini refuses a response schema whose constraint has "too many states for serving", before any
generation; unit tests cannot see that limit. On 2026-11-14 the full QA gate set was refused on
every scene (the V2 line fields together with the W5 nuance path). Run this after any change to
the staging schema, before a paid run:

    python scripts/probe_staging_schema.py --env-file sandbox/.env

Cost: a refused schema is rejected before generation; an accepted one is cut at a few output
tokens (well under $0.01 per combination at Gemini 2.5 Pro prices). Prints accepted / REJECTED per
combination and exits 1 if the full set is refused. Update ``ACCEPTED_ENUM_VALUES`` in
``tests/test_rc3_staging_schema_budget.py`` only after this passes.
"""

from __future__ import annotations

import argparse
import sys

FULL = {"performance": True, "transitions": True, "voice": True, "world": True, "expression": True, "abilities": True,
        "identities": True, "dream_enter": True}
COMBOS = [
    ("staging only", {}),
    ("performance + transitions", {"performance": True, "transitions": True}),
    ("+ voice", {"performance": True, "transitions": True, "voice": True}),
    ("+ voice + world + verbs", {"performance": True, "transitions": True, "voice": True, "world": True,
                                 "abilities": True, "identities": True, "dream_enter": True}),
    ("full QA set (+ expression path)", {"performance": True, "transitions": True, "voice": True, "world": True,
                                         "expression": True, "abilities": True, "identities": True,
                                         "dream_enter": True}),
    # The v4 path, as it runs, then with the fields of ``rc3_staging_first_picture_enabled``.
    ("v4", {**FULL, "constrained_v4": True}),
    ("v4 + first picture", {**FULL, "constrained_v4": True, "first_picture": True}),
]


def main() -> int:
    parser = argparse.ArgumentParser(description="Probe Gemini's acceptance of the RC3 staging schema (paid, tiny).")
    parser.add_argument("--env-file")
    parser.add_argument("--model", default="gemini-3.8-flash")
    args = parser.parse_args()
    if args.env_file:
        from dotenv import load_dotenv

        if not load_dotenv(args.env_file, override=True):
            parser.error(f"--env-file {args.env_file}: not found or empty")
    from google import genai
    from google.genai import types

    from app.config import get_settings
    from app.prompts import rc3_first_picture_blocks, rc3_staging

    client = genai.Client(api_key=get_settings().gemini_api_key)
    full_ok = True
    for name, flags in COMBOS:
        flags = dict(flags)
        first_picture = flags.pop("first_picture", False)
        _template, schema, _validator = rc3_staging.staging_bundle(
            performance=flags.pop("performance", False), transitions=flags.pop("transitions", False), **flags
        )
        schema = rc3_first_picture_blocks.with_fields(schema) if first_picture else schema
        schema = {k: v for k, v in schema.items() if k != "$schema"}
        try:
            client.models.generate_content(
                model=args.model,
                contents="Reply with the smallest valid object.",
                config=types.GenerateContentConfig(
                    response_mime_type="application/json", response_json_schema=schema, max_output_tokens=200,
                    thinking_config=types.ThinkingConfig(thinking_budget=128),
                ),
            )
            verdict = "accepted"
        except Exception as exc:  # noqa: BLE001 - a verdict, not a crash
            text = str(exc)
            verdict = "REJECTED (too many states)" if "too many states" in text else f"error: {text[:120]}"
            if name.startswith("full"):
                full_ok = False
        print(f"{name:34} {verdict}")
    return 0 if full_ok else 1


if __name__ == "__main__":
    sys.exit(main())

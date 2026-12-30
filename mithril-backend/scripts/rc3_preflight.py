#!/usr/bin/env python
"""
RC3 preflight: are the provider keys set and accepted? (audio design §5 L6; ops)

Free: each check is an authenticated GET that bills nothing. The checks live in
app/services/provider_readiness.py, which Generate also runs (audit P0.1).
- Gemini: list models.
- The RC3 video model (RC3_VIDEO_PROVIDER), Ark (Seedance) or DashScope (HappyWan): the status of a task id that does not exist (404 = the key is fine, 401/403 = not).
- ElevenLabs: the account (`/v1/user`).

Prints one line per provider and exits 1 when any key is missing or refused, so it can run
before a paid QA run or in a deploy check. Keys are never printed.

Usage:
    python scripts/rc3_preflight.py --env-file sandbox/.env
"""

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from app.services.provider_readiness import verdict  # noqa: E402,F401  (kept for callers)


async def check(settings) -> dict[str, str]:
    """One line per provider: the same checks Generate runs (app/services/provider_readiness.py)."""
    import httpx

    from app.services.credits import video_provider_id
    from app.services.provider_readiness import _check_live

    out: dict[str, str] = {}
    video = "dashscope" if video_provider_id(settings) == "happywan" else "ark"
    async with httpx.AsyncClient() as client:
        for provider in ("gemini", video, "elevenlabs"):
            record = await _check_live(provider, settings, client)
            out[provider] = record["status"] + (f" ({record['reason']})" if record.get("reason") else "")
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="RC3 provider key preflight (free).")
    parser.add_argument("--env-file")
    args = parser.parse_args()
    if args.env_file:
        from dotenv import load_dotenv

        if not load_dotenv(args.env_file, override=True):
            parser.error(f"--env-file {args.env_file}: not found or empty")
    from app.config import get_settings

    results = asyncio.run(check(get_settings()))
    for provider, result in results.items():
        print(f"{provider:<11} {result}")
    return 0 if all(r == "ok" for r in results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())

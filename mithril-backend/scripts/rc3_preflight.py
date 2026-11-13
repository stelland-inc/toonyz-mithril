#!/usr/bin/env python
"""
RC3 preflight: are the provider keys set and accepted? (audio design §5 L6; ops)

Free: each check is an authenticated GET that bills nothing.
- Gemini: list models.
- Ark (Seedance): the status of a task id that does not exist (404 = the key is fine, 401/403 = not).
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

GEMINI_MODELS = "https://generativelanguage.googleapis.com/v1beta/models"
ARK_PROBE = "https://ark.ap-southeast.bytepluses.com/api/v3/contents/generations/tasks/cgt-preflight-0000"
ELEVENLABS_USER = "https://api.elevenlabs.io/v1/user"


def verdict(status: int | None, *, missing_ok: bool = False) -> str:
    """``ok`` / ``refused`` / ``error``. ``missing_ok``: a 404 means the key passed (Ark probe)."""
    if status is None:
        return "error"
    if status == 200 or (missing_ok and status == 404):
        return "ok"
    if status in (401, 403):
        return "refused"
    return "error"


async def _status(client, url: str, **kwargs) -> int | None:
    status, _ = await _status_and_reason(client, url, **kwargs)
    return status


async def _status_and_reason(client, url: str, **kwargs) -> tuple[int | None, str]:
    """The status, and the provider's refusal reason when it gives one (never the key)."""
    try:
        response = await client.get(url, timeout=20.0, **kwargs)
    except Exception:
        return None, ""
    reason = ""
    if response.status_code in (401, 403):
        try:
            detail = response.json().get("detail")
            reason = str(detail.get("status") or "") if isinstance(detail, dict) else ""
        except Exception:
            reason = ""
    return response.status_code, reason


async def check(settings) -> dict[str, str]:
    import httpx

    out: dict[str, str] = {}
    async with httpx.AsyncClient() as client:
        if not settings.gemini_api_key:
            out["gemini"] = "missing"
        else:
            out["gemini"] = verdict(await _status(client, GEMINI_MODELS, params={"key": settings.gemini_api_key}))
        if not settings.ark_api_key:
            out["ark"] = "missing"
        else:
            status = await _status(client, ARK_PROBE, headers={"Authorization": f"Bearer {settings.ark_api_key}"})
            out["ark"] = verdict(status, missing_ok=True)
        if not settings.elevenlabs_api_key:
            out["elevenlabs"] = "missing"
        else:
            status, reason = await _status_and_reason(
                client, ELEVENLABS_USER, headers={"xi-api-key": settings.elevenlabs_api_key}
            )
            out["elevenlabs"] = verdict(status) + (f" ({reason})" if reason else "")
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

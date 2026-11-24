#!/usr/bin/env python
"""
Set up the RC3 voice list on the ElevenLabs account (#1033, plan step 3).

A Voice Library voice speaks through the API only after it is added to the account. This script
reports the account's voice slots and which of the 13 listed voices are on it, adds the missing
ones, and runs the health check.

Default (no flag): read only. Prints the subscription's voice counters and, per listed voice,
whether it is on the account and its library owner ID. No writes, no credits.
``--add``: adds each missing voice (free, but it changes the shared account and uses one of the
``max_voice_add_edits``), then fills ``publicOwnerId`` in ``app/core/rc3_voices.json``.
``--check``: the daily health check; exit code 1 when any voice is unhealthy.

Usage:
    python scripts/rc3_voice_setup.py --env-file <env>
    python scripts/rc3_voice_setup.py --env-file <env> --add
    python scripts/rc3_voice_setup.py --env-file <env> --check
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).parent.parent))

from app.core import rc3_voices  # noqa: E402

API = "https://api.elevenlabs.io"
VOICES_PATH = Path(rc3_voices.__file__).with_name("rc3_voices.json")


async def on_account(client: httpx.AsyncClient, voice_id: str) -> bool:
    """True when the voice is on the account under its own ID (a redirect does not count)."""
    response = await client.get(f"{API}/v1/voices/{voice_id}")
    return response.status_code == 200 and response.json().get("voice_id") == voice_id


async def library_owner(client: httpx.AsyncClient, voice: dict) -> str | None:
    """The Voice Library ``public_owner_id`` of ``voice``, found by searching its name."""
    response = await client.get(
        f"{API}/v1/shared-voices",
        params={"search": voice["name"], "language": "ko", "page_size": 100},
    )
    if response.status_code != 200:
        return None
    for found in response.json().get("voices", []):
        if found.get("voice_id") == voice["id"]:
            return found.get("public_owner_id")
    return None


async def run(api_key: str, add: bool, check: bool, only: str | None = None) -> int:
    async with httpx.AsyncClient(timeout=30.0, headers={"xi-api-key": api_key}) as client:
        if check:
            problems = await rc3_voices.check_rc3_voices(api_key, client)
            print("\n".join(problems) if problems else "13 of 13 voices healthy")
            return 1 if problems else 0

        sub = (await client.get(f"{API}/v1/user/subscription")).json()
        print(
            f"tier {sub.get('tier')}: voice_limit {sub.get('voice_limit')}, "
            f"voice_add_edit_counter {sub.get('voice_add_edit_counter')} / "
            f"max_voice_add_edits {sub.get('max_voice_add_edits')}"
        )

        voices = json.loads(VOICES_PATH.read_text(encoding="utf-8"))
        missing = 0
        for voice in voices:
            if only and voice["name"].lower() != only.lower():
                continue
            present = await on_account(client, voice["id"])
            owner = voice.get("publicOwnerId") or await library_owner(client, voice)
            print(
                f"{voice['name']:<10} {voice['id']}  "
                f"{'on account' if present else 'MISSING'}  owner {owner or 'not found'}"
            )
            if not present:
                missing += 1
                if add and owner:
                    added = await client.post(
                        f"{API}/v1/voices/add/{owner}/{voice['id']}",
                        json={"new_name": voice["name"]},
                    )
                    print(f"  add -> HTTP {added.status_code} {added.text[:200]}")
                    present = added.status_code == 200
                    missing -= int(present)
            voice["publicOwnerId"] = owner

        if add:
            lines = ",\n".join("  " + json.dumps(v, ensure_ascii=False) for v in voices)
            VOICES_PATH.write_text(f"[\n{lines}\n]\n", encoding="utf-8")
            print(f"publicOwnerId written to {VOICES_PATH.name}")
        print(f"{missing} voices not on the account")
        return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="RC3 voice list setup and health (#1033).")
    parser.add_argument("--env-file", default=None, help="dotenv to read settings from")
    parser.add_argument("--add", action="store_true", help="Add missing voices to the account")
    parser.add_argument("--only", default=None, help="Only the voice with this name")
    parser.add_argument("--check", action="store_true", help="Health check; exit 1 on a problem")
    args = parser.parse_args()
    if args.env_file:
        from dotenv import load_dotenv

        if not load_dotenv(args.env_file, override=True):
            parser.error(f"--env-file {args.env_file}: not found or empty")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    from app.config import get_settings

    api_key = get_settings().elevenlabs_api_key
    if not api_key:
        parser.error("ELEVENLABS_API_KEY is not set")
    sys.exit(asyncio.run(run(api_key, args.add, args.check, args.only)))


if __name__ == "__main__":
    main()

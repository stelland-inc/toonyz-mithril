#!/usr/bin/env python
"""
Make the RC3 voice samples (#1033, plan step 4).

Speaks one short fixed Korean line in each of the 13 listed voices with ``eleven_multilingual_v2``
and uploads ``rc3/voice-samples/{voiceId}.mp3`` to the videos bucket of the env file's S3
(CloudFront). The Sheets-step picker plays that static file, so a play makes no ElevenLabs call.
The same line for every voice, so they compare fairly. Not booked on a project ledger.

Dry run by default: lists the 13 keys and the credit estimate, makes no call. ``--apply``
synthesizes and uploads; a key already in the bucket is skipped (``--force`` redoes it).
Run once per environment: the sandbox env file, then the production one.

Usage:
    python scripts/rc3_voice_samples.py --env-file <env>
    python scripts/rc3_voice_samples.py --env-file <env> --apply [--force] [--only NAME]
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).parent.parent))

from app.core import rc3_voices  # noqa: E402

SAMPLE_LINE = "안녕, 반가워."
SAMPLE_PREFIX = "rc3/voice-samples"
MODEL_ID = "eleven_multilingual_v2"
TTS_URL = "https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"


def sample_key(voice_id: str) -> str:
    """The S3 key of a voice's sample; the frontend builds the same path."""
    return f"{SAMPLE_PREFIX}/{voice_id}.mp3"


def sample_keys() -> list[tuple[dict, str]]:
    """Every listed voice (narrator included) with its sample key, in list order."""
    return [(voice, sample_key(voice["id"])) for voice in rc3_voices.load_voices()]


async def synthesize(client: httpx.AsyncClient, voice_id: str) -> bytes:
    response = await client.post(
        TTS_URL.format(voice_id=voice_id), json={"text": SAMPLE_LINE, "model_id": MODEL_ID}
    )
    if response.status_code >= 400:
        raise RuntimeError(f"ElevenLabs TTS error {response.status_code}: {response.text[:300]}")
    return response.content


def exists(key: str) -> bool:
    from botocore.exceptions import ClientError

    from app.config import get_settings
    from app.services.s3 import get_s3_client

    try:
        get_s3_client().head_object(Bucket=get_settings().videos_bucket, Key=key)
        return True
    except ClientError:
        return False


async def run(api_key: str, apply: bool, force: bool, only: str | None) -> int:
    from app.services.s3 import upload_binary_object

    todo = [
        (voice, key)
        for voice, key in sample_keys()
        if not only or voice["name"].lower() == only.lower()
    ]
    chars = len(SAMPLE_LINE) * len(todo)
    print(f"{len(todo)} samples of 「{SAMPLE_LINE}」, about {chars} credits")
    failed = 0
    async with httpx.AsyncClient(timeout=60.0, headers={"xi-api-key": api_key}) as client:
        for voice, key in todo:
            if not apply:
                print(f"  would make {key}  ({voice['name']})")
                continue
            if not force and exists(key):
                print(f"  skip {key}  ({voice['name']}, already there)")
                continue
            try:
                audio = await synthesize(client, voice["id"])
                url = await upload_binary_object(key, audio, content_type="audio/mpeg")
                print(f"  made {key}  ({voice['name']}, {len(audio)} bytes) {url}")
            except Exception as exc:  # report and go on; the rest still get made
                failed += 1
                print(f"  FAILED {key}  ({voice['name']}): {exc}")
    if not apply:
        print("dry run: no ElevenLabs call, no upload (use --apply)")
    return 1 if failed else 0


def main() -> None:
    parser = argparse.ArgumentParser(description="RC3 voice samples (#1033).")
    parser.add_argument("--env-file", default=None, help="dotenv to read settings from")
    parser.add_argument("--apply", action="store_true", help="Synthesize and upload")
    parser.add_argument("--force", action="store_true", help="Redo samples already in S3")
    parser.add_argument("--only", default=None, help="Only the voice with this name")
    args = parser.parse_args()
    if args.env_file:
        from dotenv import load_dotenv

        if not load_dotenv(args.env_file, override=True):
            parser.error(f"--env-file {args.env_file}: not found or empty")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    from app.config import get_settings

    api_key = get_settings().elevenlabs_api_key
    if args.apply and not api_key:
        parser.error("ELEVENLABS_API_KEY is not set")
    sys.exit(asyncio.run(run(api_key, args.apply, args.force, args.only)))


if __name__ == "__main__":
    main()

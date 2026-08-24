"""Shared TTS-synth + ffmpeg mux helpers (#795, extracted for #801).

Pure orchestration of ElevenLabs synthesis and ffmpeg muxing — no Firestore
reads/writes and no S3 uploads beyond the download helper. Callers own
staging, caching, and persisting results; this module only raises on
failure and lets the caller decide the soft-fail fallback.
"""

import asyncio
import logging

from botocore.exceptions import ClientError

from app.config import get_settings
from app.models.job import JobDocument
from app.services.s3 import get_s3_client, upload_video
from app.services.tts import synthesize_dialogue

logger = logging.getLogger(__name__)
settings = get_settings()


async def download_s3_object(s3_key: str, dest_path: str) -> None:
    """Download an object from the videos bucket to a local path."""

    def _fetch() -> bytes:
        client = get_s3_client()
        response = client.get_object(Bucket=settings.videos_bucket, Key=s3_key)
        return response["Body"].read()

    data = await asyncio.to_thread(_fetch)
    with open(dest_path, "wb") as f:
        f.write(data)


def tts_cache_key(project_id: str, dialogue_hash: str) -> str:
    """Content-addressed S3 key for a pre-synthesized (dialogue, voiceId) TTS result.

    Keyed purely by hash, not by job/clip — lets a #800 prewarm task (fired the
    moment dialogue+voiceId are known, in parallel with video generation) and
    the later mux job rendezvous without any direct coordination between them.
    """
    return f"projects/{project_id}/audio-embed/tts-cache/{dialogue_hash}.mp3"


async def try_download_tts_cache(project_id: str, dialogue_hash: str, dest_path: str) -> bool:
    """Best-effort download of a content-addressed cached TTS result.

    Returns True if the cache had it (already downloaded to dest_path), False
    if it's missing (not yet synthesized, or never prewarmed) — caller falls
    back to synthesizing inline.
    """
    key = tts_cache_key(project_id, dialogue_hash)

    def _fetch() -> bytes | None:
        client = get_s3_client()
        try:
            response = client.get_object(Bucket=settings.videos_bucket, Key=key)
            return response["Body"].read()
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "")
            if code in ("NoSuchKey", "404"):
                return None
            raise

    data = await asyncio.to_thread(_fetch)
    if data is None:
        return False
    with open(dest_path, "wb") as f:
        f.write(data)
    return True


async def upload_tts_cache(project_id: str, dialogue_hash: str, audio_bytes: bytes) -> str:
    """Upload synthesized audio to the content-addressed TTS cache, return its key."""
    key = tts_cache_key(project_id, dialogue_hash)
    await upload_video(audio_bytes, key, "audio/mpeg")
    return key


async def run_ffmpeg(args: list[str], label: str) -> None:
    """Run ffmpeg as an async subprocess, raising on non-zero exit."""
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg",
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _stdout, stderr = await proc.communicate()
    if proc.returncode != 0:
        raise RuntimeError(
            f"ffmpeg {label} failed (rc={proc.returncode}): "
            f"{stderr.decode(errors='replace')[-2000:]}"
        )


async def synthesize_and_mux(
    video_path: str,
    output_path: str,
    dialogue: str,
    voice_id: str,
    tts_key: str,
    tmpdir: str,
    label: str,
) -> bytes:
    """Synthesize `dialogue` via ElevenLabs and mux it onto `video_path`.

    Writes the muxed result to `output_path` and returns the raw synthesized
    mp3 bytes so the caller can cache/upload them. Raises on TTS or ffmpeg
    failure — the caller decides the soft-fail fallback (e.g. ship the
    original silent video untouched).
    """
    import os

    audio_bytes = await synthesize_dialogue(dialogue, voice_id, tts_key)
    audio_path = os.path.join(tmpdir, f"audio_{label.replace(' ', '_')}.mp3")
    with open(audio_path, "wb") as f:
        f.write(audio_bytes)

    await run_ffmpeg(
        [
            "-y",
            "-i", video_path,
            "-i", audio_path,
            "-c:v", "copy", "-c:a", "aac",
            "-shortest",
            "-movflags", "+faststart",
            output_path,
        ],
        label=f"mux {label}",
    )
    return audio_bytes


async def mux_cached_audio(video_path: str, audio_path: str, output_path: str, label: str) -> None:
    """Mux a previously-synthesized audio file onto a video, no TTS call."""
    await run_ffmpeg(
        [
            "-y",
            "-i", video_path,
            "-i", audio_path,
            "-c:v", "copy", "-c:a", "aac",
            "-shortest",
            "-movflags", "+faststart",
            output_path,
        ],
        label=f"mux (cached) {label}",
    )


async def record_tts_credit(job: JobDocument, character_count: int) -> None:
    try:
        from app.services.credits import get_credits_service, get_tts_cost

        await get_credits_service().record_credit(
            user_id=job.user_id,
            project_id=job.project_id,
            job_id=job.id,
            job_type=job.type.value,
            provider_id="elevenlabs",
            cost_usd=get_tts_cost(character_count),
        )
    except Exception:
        logger.warning(f"Failed to record TTS credit for job {job.id}", exc_info=True)

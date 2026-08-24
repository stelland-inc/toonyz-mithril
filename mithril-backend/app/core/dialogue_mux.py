"""Shared TTS-synth + ffmpeg mux helpers (#795, extracted for #801).

Pure orchestration of ElevenLabs synthesis and ffmpeg muxing — no Firestore
reads/writes and no S3 uploads beyond the download helper. Callers own
staging, caching, and persisting results; this module only raises on
failure and lets the caller decide the soft-fail fallback.
"""

import asyncio
import logging

from app.config import get_settings
from app.models.job import JobDocument
from app.services.s3 import get_s3_client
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

"""Shared TTS-synth + ffmpeg mux helpers (#795, extracted for #801).

Pure orchestration of ElevenLabs synthesis and ffmpeg muxing — no Firestore
reads/writes and no S3 uploads beyond the download helper. Callers own
staging, caching, and persisting results; this module only raises on
failure and lets the caller decide the soft-fail fallback.
"""

import asyncio
import hashlib
import json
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


# ---------------------------------------------------------------------------
# Lip-sync caches (#1009) — eleven_v3 audio and transcripts, content-addressed
# ---------------------------------------------------------------------------
#
# Keyed by (spoken_text, voice_id, model, tag), so changing the PD delivery tag
# re-synthesizes and an unchanged line is never paid for twice across regenerations.
# Kept apart from `tts-cache/` so the #800/#801 keys and their tests are untouched.


def lipsync_cache_hash(text: str, voice_id: str, model_id: str, tag: str) -> str:
    """Stable hash of everything that changes the synthesized audio."""
    payload = json.dumps([text, voice_id, model_id, tag], ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]


def tts_v3_cache_key(project_id: str, cache_hash: str) -> str:
    return f"projects/{project_id}/audio-embed/tts-v3-cache/{cache_hash}.mp3"


def tts_v3_transcript_key(project_id: str, cache_hash: str) -> str:
    """Word transcript of the cached audio, same hash as the audio it describes."""
    return f"projects/{project_id}/audio-embed/tts-v3-cache/{cache_hash}.transcript.json"


async def _get_object_or_none(key: str) -> bytes | None:
    def _fetch() -> bytes | None:
        client = get_s3_client()
        try:
            response = client.get_object(Bucket=settings.videos_bucket, Key=key)
            return response["Body"].read()
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code", "") in ("NoSuchKey", "404"):
                return None
            raise

    return await asyncio.to_thread(_fetch)


async def get_tts_v3_cache(project_id: str, cache_hash: str) -> bytes | None:
    return await _get_object_or_none(tts_v3_cache_key(project_id, cache_hash))


async def put_tts_v3_cache(project_id: str, cache_hash: str, audio_bytes: bytes) -> str:
    key = tts_v3_cache_key(project_id, cache_hash)
    await upload_video(audio_bytes, key, "audio/mpeg")
    return key


async def get_tts_v3_transcript(project_id: str, cache_hash: str) -> list[dict] | None:
    data = await _get_object_or_none(tts_v3_transcript_key(project_id, cache_hash))
    return None if data is None else json.loads(data.decode("utf-8"))


async def put_tts_v3_transcript(project_id: str, cache_hash: str, words: list[dict]) -> str:
    key = tts_v3_transcript_key(project_id, cache_hash)
    body = json.dumps(words, ensure_ascii=False).encode("utf-8")
    await upload_video(body, key, "application/json")
    return key


# ---------------------------------------------------------------------------
# TTS prewarm lock (#800) — one synth per (dialogue, voiceId), not one per job
# ---------------------------------------------------------------------------
#
# Generating variants A-D of a clip fires four prewarm jobs whose dialogue and
# voice are identical, so all four hash the same and all four would probe the
# still-empty cache and then synthesize the same audio — 4x the ElevenLabs
# charge for one clip's line, against a 121k credit/mo cap. This Redis SET NX
# lets exactly one of them do the work; the rest no-op and pick the result up
# from the content-addressed cache.

TTS_PREWARM_LOCK_TTL_SECONDS = 300


def _tts_prewarm_lock_key(project_id: str, dialogue_hash: str) -> str:
    return f"audio_embed:tts_prewarm:{project_id}:{dialogue_hash}"


async def acquire_tts_prewarm_lock(project_id: str, dialogue_hash: str) -> bool:
    """Claim the right to synthesize this (dialogue, voiceId). True if claimed.

    False means another prewarm job already holds it — the caller must skip,
    not synthesize. Fails CLOSED: if Redis is unreachable we return False so
    the worst case is "no prewarm, mux synthesizes inline once" rather than
    "every variant synthesizes". (Redis is also the Taskiq broker, so a real
    outage means no jobs are running at all.)
    """
    from app.core.rate_limiter import get_redis

    try:
        claimed = await get_redis().set(
            _tts_prewarm_lock_key(project_id, dialogue_hash),
            "1",
            nx=True,
            ex=TTS_PREWARM_LOCK_TTL_SECONDS,
        )
        return bool(claimed)
    except Exception:
        logger.warning(
            f"TTS prewarm lock unavailable for {dialogue_hash}, skipping prewarm",
            exc_info=True,
        )
        return False


async def release_tts_prewarm_lock(project_id: str, dialogue_hash: str) -> None:
    """Drop the prewarm claim. Best-effort — the TTL reaps it either way."""
    from app.core.rate_limiter import get_redis

    try:
        await get_redis().delete(_tts_prewarm_lock_key(project_id, dialogue_hash))
    except Exception:
        logger.warning(
            f"Failed to release TTS prewarm lock for {dialogue_hash}", exc_info=True
        )


async def _tts_prewarm_in_flight(project_id: str, dialogue_hash: str) -> bool:
    """True while some prewarm job holds the synth claim for this hash."""
    from app.core.rate_limiter import get_redis

    try:
        return bool(await get_redis().exists(_tts_prewarm_lock_key(project_id, dialogue_hash)))
    except Exception:
        return False


async def await_tts_cache(
    project_id: str,
    dialogue_hash: str,
    dest_path: str,
    timeout_seconds: float = 20.0,
    poll_seconds: float = 1.0,
) -> bool:
    """Fetch the cached TTS result, briefly waiting on an in-flight prewarm.

    The mux job is the rendezvous point between video generation and the #800
    prewarm. Normally the prewarm (~1-3s) finished minutes ago and this returns
    on the first probe. If a prewarm is still running — a retried clip, a very
    fast video provider — waiting out its remaining second or two is strictly
    better than synthesizing the same line a second time and paying twice.
    Returns False once nothing is in flight and the cache is still empty; the
    caller then synthesizes inline.
    """
    if await try_download_tts_cache(project_id, dialogue_hash, dest_path):
        return True
    if not await _tts_prewarm_in_flight(project_id, dialogue_hash):
        return False

    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout_seconds
    while loop.time() < deadline:
        await asyncio.sleep(poll_seconds)
        if await try_download_tts_cache(project_id, dialogue_hash, dest_path):
            return True
        if not await _tts_prewarm_in_flight(project_id, dialogue_hash):
            # Lock gone: either the upload landed between our two checks, or
            # the prewarm failed. One last look settles it.
            return await try_download_tts_cache(project_id, dialogue_hash, dest_path)

    logger.warning(
        f"TTS prewarm for {dialogue_hash} still in flight after "
        f"{timeout_seconds}s, synthesizing inline"
    )
    return False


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


def build_mux_args(video_path: str, audio_path: str, output_path: str, delay_sec: float = 0.0) -> list[str]:
    """ffmpeg args to lay `audio_path` over `video_path` at the VIDEO's duration.

    Two details carry the whole behaviour:

    `-af apad` pads the audio track with silence indefinitely. A one-second line
    on a five-second clip would otherwise end the shortest stream after one
    second and `-shortest` would cut the video down to match it — the clip came
    back a second long. With apad the audio never ends on its own, so the video
    is the only finite stream and `-shortest` lands exactly on its duration.
    (Dialogue LONGER than the clip is still trimmed to the video; the line gets
    cut off rather than the clip stretched.)

    The explicit `-map`s pin the output to input 0's video and input 1's audio.
    Without them ffmpeg picks the "best" audio across all inputs, so re-muxing a
    clip that already carries an audio track could silently keep the old one.
    """
    return [
        "-y",
        "-i", video_path,
        "-i", audio_path,
        "-map", "0:v:0", "-map", "1:a:0",
        "-c:v", "copy", "-c:a", "aac",
        # Audio V0: a fallback line starts where the render starts speaking.
        "-af", f"adelay={int(round(delay_sec * 1000))}:all=1,apad" if delay_sec > 0 else "apad",
        "-shortest",
        "-movflags", "+faststart",
        output_path,
    ]


BED_RATE = 48000


def _bed_format(channels: int | None) -> str:
    """One track in the bed's format (48 kHz stereo), at its own level: a mono track is copied to both sides
    unchanged (ffmpeg's own upmix would lower it by 3 dB); stereo is kept as it is."""
    if channels == 1:
        return f"aformat=sample_rates={BED_RATE},pan=stereo|c0=c0|c1=c0"
    return f"aformat=sample_rates={BED_RATE}:channel_layouts=stereo"


def build_bed_args(voiced_path: str, raw_path: str, output_path: str, bed_volume: str, *,
                   voice_channels: int | None = None, bed_channels: int | None = None) -> list[str]:
    """CC-13 (owner, 2026-12-15, Q2): ffmpeg args that put the render's own soundtrack (``raw_path``'s audio, Seedance's
    effects and ambience) back under a re-voiced clip (``voiced_path``), at ``bed_volume`` (a ``volume`` expression of
    ``t``, evaluated per frame: ducked while a voice speaks). The voiced clip's picture and its voice track are kept as
    they are (same timing, same level); the result ends with the video, as ``build_mux_args`` does.
    ``voice_channels``/``bed_channels``: each track's channel count, so a mono one keeps its level."""
    return [
        "-y", "-v", "error",
        "-i", voiced_path,
        "-i", raw_path,
        "-filter_complex",
        # Both tracks in one format first (review L-2): Seedance's track is 48 kHz stereo, a laid voice may be mono.
        f"[0:a:0]{_bed_format(voice_channels)}[voice];"
        f"[1:a:0]{_bed_format(bed_channels)},volume='{bed_volume}':eval=frame[bed];"
        "[voice][bed]amix=inputs=2:normalize=0:duration=first:dropout_transition=0,apad[a]",
        "-map", "0:v:0", "-map", "[a]",
        "-c:v", "copy", "-c:a", "aac",
        "-shortest",
        "-movflags", "+faststart",
        output_path,
    ]


def line_starts(line_secs: list[float], gap_s: float) -> list[float]:
    """Start of each line on the (un-sped) dialogue track: back to back, ``gap_s`` apart."""
    starts, t = [], 0.0
    for sec in line_secs:
        starts.append(round(t, 3))
        t += sec + gap_s
    return starts


def build_lines_mux_args(
    audio_paths: list[str],
    line_secs: list[float],
    out_wav: str,
    duration_s: float,
    *,
    gap_s: float,
    speedup: float = 1.0,
) -> list[str]:
    """Render several dialogue lines to one WAV of ``duration_s`` (#1030 D6, R3).

    Line i starts at ``line_starts(...)[i]`` (0, then each line's end + ``gap_s``) on a silent
    ``anullsrc`` bed; the summed track is then played ``speedup`` times faster (``atempo``, only
    when above 1) and trimmed to the clip. Audio-only, then swapped onto the video
    (``build_lines_swap_args``): the #1009 warp found a one-pass audio+video graph corrupts the
    mp4's audio ``start_time``, and ``amix`` without a bed from t=0 shifts every line early.
    """
    starts = line_starts(line_secs, gap_s)
    # Bed long enough that after atempo the track still covers the whole clip.
    bed_s = duration_s * max(speedup, 1.0)
    chains, labels = [], []
    for i, start in enumerate(starts):
        chains.append(
            f"[{i}:a]aresample=44100,aformat=channel_layouts=mono,"
            f"adelay={round(start * 1000)}:all=1[l{i}]"
        )
        labels.append(f"[l{i}]")
    bed = f"anullsrc=r=44100:cl=mono,atrim=end={bed_s:.3f}[bed]"
    tempo = f"atempo={speedup:.4f}," if speedup > 1.0 + 1e-6 else ""
    mix = (
        f"[bed]{''.join(labels)}amix=inputs={len(starts) + 1}:normalize=0:duration=first,"
        f"{tempo}atrim=end={duration_s:.3f},asetpts=N/SR/TB[a]"
    )
    inputs: list[str] = []
    for path in audio_paths:
        inputs += ["-i", path]
    return [
        "-y", "-v", "error",
        *inputs,
        "-filter_complex", ";".join([bed, *chains, mix]),
        "-map", "[a]", "-c:a", "pcm_s16le",
        out_wav,
    ]


def build_lines_swap_args(video: str, wav: str, out: str) -> list[str]:
    """Replace the clip's audio with the lines WAV; video copied, the clip's own length kept."""
    return [
        "-y", "-v", "error",
        "-i", video, "-i", wav,
        "-map", "0:v:0", "-map", "1:a:0",
        "-c:v", "copy", "-c:a", "aac",
        "-af", "apad",
        "-shortest", "-movflags", "+faststart",
        out,
    ]


async def mux_lines(
    video_path: str,
    audio_paths: list[str],
    line_secs: list[float],
    duration_s: float,
    out_path: str,
    tmpdir: str,
    *,
    gap_s: float,
    speedup: float = 1.0,
    label: str = "lines",
) -> None:
    """Lay several lines over a clip (two ffmpeg passes: lines WAV, then audio swap)."""
    import os

    wav = os.path.join(tmpdir, f"lines_{label.replace(' ', '_')}.wav")
    await run_ffmpeg(
        build_lines_mux_args(
            audio_paths, line_secs, wav, duration_s, gap_s=gap_s, speedup=speedup
        ),
        f"lines wav {label}",
    )
    await run_ffmpeg(build_lines_swap_args(video_path, wav, out_path), f"lines swap {label}")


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
        build_mux_args(video_path, audio_path, output_path),
        label=f"mux {label}",
    )
    return audio_bytes


async def mux_cached_audio(
    video_path: str, audio_path: str, output_path: str, label: str, delay_sec: float = 0.0
) -> None:
    """Mux a previously-synthesized audio file onto a video, no TTS call."""
    await run_ffmpeg(
        build_mux_args(video_path, audio_path, output_path, delay_sec),
        label=f"mux (cached) {label}",
    )


async def record_tts_credit(job: JobDocument, character_count: int) -> None:
    try:
        from app.services import cost_ledger
        from app.services.credits import get_credits_service, get_tts_cost

        cost = get_tts_cost(character_count)
        # 12-17 (cost ledger): ElevenLabs bills characters; the rate is the plan's blended in-plan price (an estimate).
        ledger = cost_ledger.job_record(job, provider="elevenlabs", model=None, task="tts", cost_usd=cost,
                                        estimated=True, characters=character_count, source="tts")
        with cost_ledger.ledger_scope(ledger):
            await get_credits_service().record_credit(
                user_id=job.user_id,
                project_id=job.project_id,
                job_id=job.id,
                job_type=job.type.value,
                provider_id="elevenlabs",
                cost_usd=cost,
            )
    except Exception:
        logger.warning(f"Failed to record TTS credit for job {job.id}", exc_info=True)


def build_layer_args(
    video_path: str,
    has_audio: bool,
    layers: list[tuple[str, float]],
    out_path: str,
    duration_sec: float,
) -> list[str]:
    """Audio V6: the clip with each laid line mixed in at its start time (seconds).

    Lines are delayed with ``adelay`` and summed with ``amix`` (no normalisation, so each line
    keeps its level) over the clip's own audio when it has any; the result is cut to the clip.
    """
    args = ["-y", "-v", "error", "-i", video_path]
    for path, _ in layers:
        args += ["-i", path]
    filters, labels = [], []
    for index, (_, start) in enumerate(layers, start=1):
        filters.append(f"[{index}:a]adelay={max(0, round(start * 1000))}:all=1[l{index}]")
        labels.append(f"[l{index}]")
    inputs = ("[0:a]" if has_audio else "") + "".join(labels)
    count = len(labels) + (1 if has_audio else 0)
    filters.append(f"{inputs}amix=inputs={count}:normalize=0:dropout_transition=0,apad[mix]")
    return args + [
        "-filter_complex", ";".join(filters),
        "-map", "0:v", "-map", "[mix]",
        "-t", f"{duration_sec:.3f}",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
        out_path,
    ]

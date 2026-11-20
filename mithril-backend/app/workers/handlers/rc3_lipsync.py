"""RC3 side of the lip-sync stage (#1009 R1, R4, R11-R13, R16-R20; #1030 R1-R3).

Glue between `rc3_clip_generation.py` and the shared `lipsync_dialogue.run_lipsync`. The clip
handler stays orchestration; this module owns the lines (script beats, voices, tag), the
ElevenLabs audio and its caches, the Seedance reference, the duration fit check, and what ships
when lip-sync is not used: the plain `eleven_multilingual_v2` mux of every line, sped up by at
most 1.15x (#1030 D6), then silence if even that breaks.

`measure` is shared with the video plan job (#1030 D3): both read the same S3 caches, so the
audio the plan measured is the audio the clip ships.

Nothing here books credits itself. Callers pass ``on_tts(character_count)``, which fires only when
ElevenLabs audio is freshly synthesized (a cache hit costs nothing); the RC3 handlers book it
on the ledger (#1014). ``None`` books nothing, as ``trailer_lipsync`` relies on.
"""

from __future__ import annotations

import asyncio
import logging
import os
from datetime import UTC, datetime
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from app.config import get_settings
from app.core import dialogue_mux, lipsync_warp, rc3_dialogue, rc3_voices
from app.core.rc3_script import UNKNOWN_SPEAKER
from app.core.rc3_voices import NARRATOR_VOICE_ID
from app.core.voice_assignment import glossary_genders
from app.services.firestore import get_id_converter_service, get_rc3_run_service
from app.services.s3 import get_video_url, upload_video
from app.services.stt import transcribe_words
from app.services.tts import ELEVENLABS_MODEL_ID, ELEVENLABS_V3_MODEL_ID, synthesize_dialogue
from app.workers.handlers.lipsync_dialogue import LineAudio, LipsyncParams, Media

logger = logging.getLogger(__name__)

OnTts = Callable[[int], Awaitable[None]]

REASON_NO_KEY = "no_key"
REASON_PREPARE_FAILED = "prepare_failed"

# Seedance rejects a reference audio shorter than 1.8s (r2v); pad the copy it receives.
MIN_REFERENCE_AUDIO_S = 1.8
REFERENCE_PAD_TARGET_S = 2.0


@dataclass
class VoicedLine:
    """One line as it is spoken: its text and the voice that says it (narrator for unknown)."""

    beat_id: str
    text: str
    speaker: str | None
    voice_id: str


@dataclass
class Prepared:
    """Everything the render loop and the fallback need for one clip."""

    text: str
    speaker: str
    beats: list[dict]
    voice_id: str
    tag: str
    line: LineAudio
    reference_url: str


@dataclass
class MuxOnly:
    """#1030 D7: several speakers or an unknown one. Every line muxed, not lip-synced."""

    reason: str
    lines: list[VoicedLine]
    # The D6 factor the clip's length needs (1.0 = none); the mux re-derives it on the clip.
    speedup: float = 1.0


@dataclass
class Skipped:
    """Lip-sync not attempted. `text`/`voice_id` (or `lines`) are set when a mux is possible."""

    reason: str
    text: str | None = None
    voice_id: str | None = None
    # Set for line_too_long: the measured line and the limit it missed, in seconds.
    line_sec: float | None = None
    limit_sec: float | None = None
    # #1030: the lines to mux; `speedup` None = the dialogue cannot fit (D6: stop before render).
    lines: list[VoicedLine] | None = None
    speedup: float | None = 1.0

    def mux_lines(self) -> list[VoicedLine]:
        """The lines the plain mux lays down: ``lines``, else the single ``text`` line."""
        if self.lines:
            return self.lines
        if self.text and self.voice_id:
            return [VoicedLine("", self.text, None, self.voice_id)]
        return []


@dataclass
class Measure:
    """What a shot's dialogue measures (#1030 D3): the v3 line (lipsync) and every v2 line."""

    mode: str
    lines: list[VoicedLine]
    v3: LineAudio | None
    v3_sec: float | None
    v2_paths: list[str]
    v2_secs: list[float]
    # Every dialogue beat the shot speaks (a lipsync shot speaks them as one joined line).
    beat_ids: list[str] = field(default_factory=list)

    @property
    def need_sec(self) -> float:
        return rc3_dialogue.dialogue_need(self.mode, self.v3_sec, self.v2_secs)


def delivery_override(plan_doc: dict[str, Any], plan_job: dict[str, Any]) -> str | None:
    """The PD's tag for this job: ``plan_doc.dialogueDelivery[job_id]`` (D6)."""
    return ((plan_doc.get("dialogueDelivery") or {}).get(plan_job.get("job_id"))) or None


async def speaker_gender(project_id: str, speaker: str) -> str | None:
    """The speaker's gender from the project glossary, or None (fail-open: any error or gap)."""
    try:
        doc = await get_id_converter_service().get_data(project_id)
        return glossary_genders((doc or {}).get("glossary")).get(speaker)
    except Exception:
        logger.warning("[RC3-LIPSYNC] could not read the glossary gender for %s", speaker, exc_info=True)
        return None


_voice_check_day: str | None = None
_voice_check_tasks: set[asyncio.Task] = set()


async def _run_voice_check(api_key: str) -> None:
    try:
        problems = await rc3_voices.check_rc3_voices(api_key)
    except Exception:
        logger.warning("[RC3-VOICES] health check failed to run", exc_info=True)
        return
    for problem in problems:
        logger.warning("[RC3-VOICES] unhealthy voice: %s", problem)
    if not problems:
        logger.info("[RC3-VOICES] health check: all listed voices healthy")


def maybe_check_voices(now: datetime | None = None) -> bool:
    """#1033 R8: the first RC3 dialogue job of each UTC day checks the listed voices.

    Runs in the background so the job never waits on it; the result is only logged. Once per
    worker process per day. Returns True when a check was started.
    """
    global _voice_check_day
    api_key = get_settings().elevenlabs_api_key
    day = (now or datetime.now(UTC)).strftime("%Y-%m-%d")
    if not api_key or _voice_check_day == day:
        return False
    _voice_check_day = day
    task = asyncio.get_running_loop().create_task(_run_voice_check(api_key))
    _voice_check_tasks.add(task)
    task.add_done_callback(_voice_check_tasks.discard)
    return True


async def read_voice_context(project_id: str) -> tuple[dict, dict, dict]:
    """What picks a speaker's voice, each read once and fail-open (#1033): the glossary genders
    and descriptions, the character props' descriptions (``name`` = variant ID) and the PD's
    picks. A read that fails or finds nothing is an empty map; the voice is then automatic."""
    genders: dict[str, str] = {}
    glossary_text: dict[str, str] = {}
    prop_text: dict[str, str] = {}
    picks: dict[str, str] = {}
    try:
        doc = await get_id_converter_service().get_data(project_id)
        glossary = (doc or {}).get("glossary")
        genders = glossary_genders(glossary)
        glossary_text = rc3_voices.glossary_descriptions(glossary)
    except Exception:
        logger.warning("[RC3-LIPSYNC] could not read the glossary for %s", project_id, exc_info=True)
    try:
        runs = get_rc3_run_service()
        picks = await runs.get_rc3_voice_picks(project_id)
        for prop in await runs.list_character_props(project_id):
            name, text = prop.get("name"), prop.get("description")
            if isinstance(name, str) and isinstance(text, str) and text.strip():
                prop_text[name.strip()] = text
    except Exception:
        logger.warning("[RC3-LIPSYNC] could not read voice picks/props for %s", project_id, exc_info=True)
    return genders, {**glossary_text, **prop_text}, picks


async def voiced_lines(project_id: str, found: dict[str, Any]) -> list[VoicedLine]:
    """The lines to speak with their voices (#1030 D8: the narrator for an unknown speaker).

    A ``lipsync`` job speaks one joined line in its speaker's voice (as #1009 does); a ``mux``
    job speaks each beat in its own speaker's voice. Voice order (#1033): the PD's pick, else
    the automatic voice by gender (glossary, then the sheet description, else any character voice).
    """
    maybe_check_voices()
    genders, descriptions, picks = await read_voice_context(project_id)

    def voice(speaker: str | None) -> str:
        if not speaker or speaker == UNKNOWN_SPEAKER:
            return NARRATOR_VOICE_ID
        return rc3_voices.resolve_voice(
            speaker, picks, gender=genders.get(speaker), description=descriptions.get(speaker)
        )

    if found["mode"] == rc3_dialogue.MODE_LIPSYNC:
        first = found["lines"][0]
        text = " ".join(line["text"] for line in found["lines"])
        return [VoicedLine(first["beat_id"], text, found["speaker"], voice(found["speaker"]))]
    return [
        VoicedLine(line["beat_id"], line["text"], line["speaker"], voice(line["speaker"]))
        for line in found["lines"]
    ]


async def measure(
    *,
    project_id: str,
    mode: str,
    lines: list[VoicedLine],
    tag: str,
    api_key: str,
    tmpdir: str,
    media: Media,
    on_tts: OnTts | None = None,
) -> Measure:
    """Make or reuse the syntheses a shot ships with and return their lengths (#1030 D3).

    ``lipsync``: the v3 line (+ transcript) and its v2 fallback. ``mux``: the v2 line of each
    beat. Fresh audio fires ``on_tts`` once per synthesis; a cache hit books nothing.
    """
    v3 = None
    v3_sec = None
    if mode == rc3_dialogue.MODE_LIPSYNC:
        line = lines[0]
        v3 = await v3_line(project_id, line.text, line.voice_id, tag, api_key, on_tts)
        v3_sec = max((w["end"] for w in v3.words), default=0.0)
    paths: list[str] = []
    secs: list[float] = []
    for i, line in enumerate(lines):
        path = os.path.join(tmpdir, f"line_v2_{i}.mp3")
        await v2_line(project_id, line.text, line.voice_id, api_key, path, on_tts)
        paths.append(path)
        secs.append(await media.video_duration(path))
    return Measure(mode, lines, v3, v3_sec, paths, secs)


async def prepare(
    *,
    project_id: str,
    plan_doc: dict[str, Any],
    plan_job: dict[str, Any],
    direction_doc: dict[str, Any],
    script: dict[str, Any],
    duration_sec: float,
    tmpdir: str,
    media: Media,
    on_tts: OnTts | None = None,
) -> Prepared | MuxOnly | Skipped | None:
    """Decide and prepare the clip's dialogue; ``None`` means there is no dialogue at all.

    ``Prepared``: lip-sync. ``MuxOnly``: several speakers or an unknown one, every line muxed.
    ``Skipped``: lip-sync not attempted; a ``line_too_long`` with ``speedup=None`` cannot fit
    even sped up, and the clip must stop before its render (#1030 D6).
    """
    settings = get_settings()
    found = rc3_dialogue.shot_lines(plan_job, direction_doc.get("direction") or {}, script)
    if found["mode"] is None:
        return None
    lines = await voiced_lines(project_id, found)
    api_key = settings.elevenlabs_api_key
    if not api_key:
        return Skipped(REASON_NO_KEY)

    tag = lipsync_warp.delivery_tag(delivery_override(plan_doc, plan_job), None)
    lipsync = found["mode"] == rc3_dialogue.MODE_LIPSYNC
    first = lines[0]
    try:
        measured = await measure(
            project_id=project_id,
            mode=found["mode"],
            lines=lines,
            tag=tag,
            api_key=api_key,
            tmpdir=tmpdir,
            media=media,
            on_tts=on_tts,
        )
    except Exception:
        logger.warning("[RC3-LIPSYNC] prepare failed; shipping the plain mux", exc_info=True)
        if lipsync:
            return Skipped(REASON_PREPARE_FAILED, first.text, first.voice_id, lines=lines)
        return Skipped(REASON_PREPARE_FAILED, lines=lines)

    # D6: the mux (the fallback, or the only path) must fit at up to 1.15x, or nothing renders.
    mux_need = max(measured.v2_secs) if lipsync else measured.need_sec
    speedup = rc3_dialogue.mux_factor(mux_need, duration_sec)
    if speedup is None:
        return Skipped(
            rc3_dialogue.LINE_TOO_LONG,
            first.text if lipsync else None,
            first.voice_id if lipsync else None,
            line_sec=mux_need,
            limit_sec=(duration_sec - rc3_dialogue.MUX_TAIL_S) * rc3_dialogue.MUX_SPEEDUP_MAX,
            lines=lines,
            speedup=None,
        )
    if not lipsync:
        return MuxOnly(found["reason"], lines, speedup)

    # R17: the v3 line must fit before anything is paid on Seedance.
    line_sec = measured.v3_sec or 0.0
    if not rc3_dialogue.fits_duration(line_sec, duration_sec, settings.lipsync_stretch_max):
        return Skipped(
            rc3_dialogue.LINE_TOO_LONG,
            first.text,
            first.voice_id,
            line_sec=line_sec,
            limit_sec=rc3_dialogue.max_line_sec(duration_sec, settings.lipsync_stretch_max),
            lines=lines,
            speedup=speedup,
        )
    try:
        ref_url = await reference_url(
            project_id, first.text, first.voice_id, api_key, tmpdir, media, on_tts,
            local_path=measured.v2_paths[0],
        )
    except Exception:
        logger.warning("[RC3-LIPSYNC] reference failed; shipping the plain mux", exc_info=True)
        return Skipped(REASON_PREPARE_FAILED, first.text, first.voice_id, lines=lines)

    beats = [{"id": line["beat_id"], "text": line["text"]} for line in found["lines"]]
    assert measured.v3 is not None
    return Prepared(first.text, found["speaker"], beats, first.voice_id, tag, measured.v3, ref_url)


async def v3_line(
    project_id: str,
    text: str,
    voice_id: str,
    tag: str,
    api_key: str,
    on_tts: OnTts | None = None,
) -> LineAudio:
    """The eleven_v3 line and its transcript (cached). Shared with `trailer_lipsync`.

    `on_tts(character_count)` is called only when audio is freshly synthesized (a cache hit
    costs nothing), so a caller that books credits can do it there.
    """
    cache_hash = dialogue_mux.lipsync_cache_hash(text, voice_id, ELEVENLABS_V3_MODEL_ID, tag)
    audio = await dialogue_mux.get_tts_v3_cache(project_id, cache_hash)
    if audio is None:
        spoken = lipsync_warp.tagged_line(tag, text)
        audio = await synthesize_dialogue(
            spoken, voice_id, api_key, model_id=ELEVENLABS_V3_MODEL_ID
        )
        if on_tts is not None:
            await on_tts(len(spoken))
        await dialogue_mux.put_tts_v3_cache(project_id, cache_hash, audio)
    words = await dialogue_mux.get_tts_v3_transcript(project_id, cache_hash)
    if words is None:
        words = await transcribe_words(audio, api_key)
        await dialogue_mux.put_tts_v3_transcript(project_id, cache_hash, words)
    return LineAudio(audio=audio, words=words)


async def v2_line(
    project_id: str,
    text: str,
    voice_id: str,
    api_key: str,
    dest_path: str,
    on_tts: OnTts | None = None,
) -> str:
    """The plain ``eleven_multilingual_v2`` line at `dest_path`; returns its content hash."""
    cache_hash = dialogue_mux.lipsync_cache_hash(text, voice_id, ELEVENLABS_MODEL_ID, "")
    if not await dialogue_mux.try_download_tts_cache(project_id, cache_hash, dest_path):
        audio = await synthesize_dialogue(text, voice_id, api_key)
        if on_tts is not None:
            await on_tts(len(text))
        await dialogue_mux.upload_tts_cache(project_id, cache_hash, audio)
        with open(dest_path, "wb") as f:
            f.write(audio)
    return cache_hash


async def reference_url(
    project_id: str,
    text: str,
    voice_id: str,
    api_key: str,
    tmpdir: str,
    media: Media,
    on_tts: OnTts | None = None,
    *,
    local_path: str | None = None,
) -> str:
    """Public URL of the v2 line (D5), padded to Seedance's minimum length when short.

    ``local_path``: the v2 line already on disk (made or fetched by ``measure``), so it is not
    fetched again.
    """
    if local_path:
        path = local_path
        cache_hash = dialogue_mux.lipsync_cache_hash(text, voice_id, ELEVENLABS_MODEL_ID, "")
    else:
        path = os.path.join(tmpdir, "reference_v2.mp3")
        cache_hash = await v2_line(project_id, text, voice_id, api_key, path, on_tts)
    if await media.video_duration(path) >= MIN_REFERENCE_AUDIO_S:
        return get_video_url(dialogue_mux.tts_cache_key(project_id, cache_hash))
    padded = os.path.join(tmpdir, "reference_v2_padded.mp3")
    await media.run_ffmpeg(
        ["-y", "-i", path, "-af", f"apad=whole_dur={REFERENCE_PAD_TARGET_S}", padded],
        f"pad lipsync reference {cache_hash[:8]}",
    )
    key = f"projects/{project_id}/audio-embed/revoice-ref/{cache_hash}.mp3"
    with open(padded, "rb") as f:
        await upload_video(f.read(), key, "audio/mpeg")
    return get_video_url(key)


def params_for(
    prepared: Prepared, tmpdir: str, label: str, *, native_first: bool = False
) -> LipsyncParams:
    settings = get_settings()
    return LipsyncParams(
        spoken_text=prepared.text,
        tmpdir=tmpdir,
        label=label,
        beats=prepared.beats,
        max_regenerations=settings.lipsync_max_regenerations,
        stretch_min=settings.lipsync_stretch_min,
        stretch_max=settings.lipsync_stretch_max,
        max_audio_early_ms=settings.lipsync_max_audio_early_ms,
        max_audio_late_ms=settings.lipsync_max_audio_late_ms,
        cer_max=settings.lipsync_word_cer_max,
        verify_sample_rate=settings.lipsync_verify_sample_rate,
        native_first=native_first,
    )


async def plain_mux(
    *,
    raw_path: str,
    out_path: str,
    project_id: str,
    lines: list[VoicedLine],
    tmpdir: str,
    media: Media,
    on_tts: OnTts | None = None,
) -> float | None:
    """Every line's v2 audio over the clip, in order, 0.3 s apart (#1030 D6, R3).

    The track is sped up by the smallest factor that ends it 0.3 s before the clip does, at most
    1.15x (the plan and ``prepare`` already stopped anything that needs more; past that the end
    is trimmed). Falls back to the clip with its audio stripped.

    Returns the speed-up used (1.0 = none) when the lines were laid down, else ``None``.
    Never raises: the clip must still ship.
    """
    try:
        if not lines:
            raise ValueError("no line to mux")
        api_key = get_settings().elevenlabs_api_key
        paths: list[str] = []
        secs: list[float] = []
        for i, line in enumerate(lines):
            path = os.path.join(tmpdir, f"plain_v2_{i}.mp3")
            await v2_line(project_id, line.text, line.voice_id, api_key, path, on_tts)
            paths.append(path)
            secs.append(await media.video_duration(path))
        duration = await media.video_duration(raw_path)
        need = rc3_dialogue.dialogue_need(rc3_dialogue.MODE_MUX, None, secs)
        speedup = rc3_dialogue.mux_factor(need, duration)
        if speedup is None:
            logger.warning(
                "[RC3-LIPSYNC] %.2fs of dialogue on a %.2fs clip needs more than %.2fx; "
                "the end is trimmed",
                need,
                duration,
                rc3_dialogue.MUX_SPEEDUP_MAX,
            )
            speedup = rc3_dialogue.MUX_SPEEDUP_MAX
        await dialogue_mux.mux_lines(
            raw_path,
            paths,
            secs,
            duration,
            out_path,
            tmpdir,
            gap_s=rc3_dialogue.LINE_GAP_S,
            speedup=speedup,
            label="rc3 plain",
        )
        return speedup
    except Exception:
        logger.warning("[RC3-LIPSYNC] plain mux failed; shipping the clip silent", exc_info=True)
    # The Seedance render carries its own voice; strip it so a failure never ships that voice.
    await media.run_ffmpeg(
        ["-y", "-v", "error", "-i", raw_path, "-an", "-c:v", "copy", out_path], "strip audio"
    )
    return None

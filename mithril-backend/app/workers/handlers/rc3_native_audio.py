"""RC3 native audio orchestration (#1041 D5, D7, D8).

Seedance's own soundtrack ships when STT hears exactly the script's lines. This module owns
the loops the clip handler would otherwise carry: native multi-speaker, native effects (no
dialogue), and the refusal fallback. Native single runs through
`lipsync_dialogue.run_lipsync(native_first=True)`.

Every side effect is injected, as in `lipsync_dialogue`:

    render_fn        submit + poll + download one native Seedance render (books its own cost)
    silent_render_fn the same for today's silent request (D8)
    transcribe_fn    speech-to-text with word times
    mux_fn           lay every line over a raw render (`rc3_lipsync.plain_mux` bound to its lines)
    before_regen     caller's veto before a paid extra render (RC3: budget + cancel)
"""

from __future__ import annotations

import logging
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.core import lipsync_warp
from app.core import rc3_native_audio as core
from app.services.s3 import get_video_url, upload_video
from app.workers.handlers import rc3_lipsync
from app.workers.handlers.lipsync_dialogue import (
    BeforeRegen,
    Media,
    RenderFn,
    ReportSink,
    TranscribeFn,
)

logger = logging.getLogger(__name__)

MuxFn = Callable[[str, str], Awaitable[float | None]]   # (raw_path, out_path) -> speedup


@dataclass
class NativeResult:
    """What a native loop ships. `video_path` is None only when nothing could be rendered."""

    video_path: str | None
    raw_video_path: str | None
    audio_source: str | None = None        # core.SOURCE_*
    native_reason: str | None = None       # core.REASON_*
    dialogue_timing: list[dict] = field(default_factory=list)
    renders: int = 0
    speedup: float | None = None
    stopped: str | None = None             # why a needed render was not made (veto / error)
    report: dict[str, Any] = field(default_factory=dict)
    report_key: str | None = None
    attempts: list[dict] = field(default_factory=list)   # failed renders: {attempt, reason}

    @property
    def native(self) -> bool:
        return self.audio_source == core.SOURCE_NATIVE


@dataclass
class SpeakerReference:
    speaker: str
    voice_id: str
    name: str
    url: str


async def prepare_multi(
    *,
    project_id: str,
    found: dict[str, Any],
    mux_lines: list[rc3_lipsync.VoicedLine],
    names: dict[str, str],
    tmpdir: str,
    media: Media,
    api_key: str,
    on_tts: rc3_lipsync.OnTts | None = None,
) -> list[SpeakerReference]:
    """One reference per speaker (D5): their v2 lines in script order, joined and padded.

    The v2 lines are the ones the mux ships, so a cache hit books nothing. Raises on a failed
    synthesis or ffmpeg; the caller falls back to the plain mux.
    """
    voices = {line.beat_id: line for line in mux_lines}
    refs: list[SpeakerReference] = []
    for index, (speaker, lines) in enumerate(core.speaker_groups(found["lines"]).items(), start=1):
        paths: list[str] = []
        hashes: list[str] = []
        voice_id = voices[lines[0]["beat_id"]].voice_id
        for i, line in enumerate(lines):
            path = os.path.join(tmpdir, f"native_ref_{index}_{i}.mp3")
            hashes.append(
                await rc3_lipsync.v2_line(project_id, line["text"], voice_id, api_key, path, on_tts)
            )
            paths.append(path)
        joined = os.path.join(tmpdir, f"native_ref_{index}.mp3")
        await media.run_ffmpeg(core.join_reference_args(paths, joined), f"native reference {index}")
        key = f"projects/{project_id}/audio-embed/revoice-ref/{'-'.join(h[:12] for h in hashes)}.mp3"
        with open(joined, "rb") as f:
            await upload_video(f.read(), key, "audio/mpeg")
        refs.append(
            SpeakerReference(
                speaker, voice_id, core.speaker_label(names, speaker, index), get_video_url(key)
            )
        )
    return refs


async def _transcribe(
    video_path: str, tag: str, tmpdir: str, media: Media, transcribe_fn: TranscribeFn
) -> list[dict]:
    wav = Path(tmpdir) / f"{tag}_native.wav"
    await media.extract_wav(video_path, str(wav))
    return await transcribe_fn(wav.read_bytes(), wav.name)


async def strip_audio(media: Media, raw_path: str, out_path: str) -> None:
    """Ship the render silent: a voice that failed the check must not ship."""
    await media.run_ffmpeg(
        ["-y", "-v", "error", "-i", raw_path, "-an", "-c:v", "copy", out_path], "strip audio"
    )


async def _finish(
    result: NativeResult,
    report: dict[str, Any],
    report_sink: ReportSink | None,
    label: str,
    status: str,
) -> NativeResult:
    report["status"], report["renders"] = status, result.renders
    report["audioSource"], report["nativeReason"] = result.audio_source, result.native_reason
    result.report = report
    if report_sink is not None:
        try:
            result.report_key = await report_sink(report)
        except Exception:
            logger.warning("native audio report upload failed", exc_info=True)
    logger.info(
        "[NATIVE-AUDIO] %s %s source=%s reason=%s renders=%s",
        label, status, result.audio_source, result.native_reason, result.renders,
    )
    return result


async def refusal_fallback(
    *,
    silent_render_fn: RenderFn,
    attempt: int,
    result: NativeResult,
    mux_fn: MuxFn | None,
    tmpdir: str,
    before_regen: BeforeRegen | None,
) -> NativeResult:
    """D8: a refused native render re-renders once as today's silent request and muxes.

    `mux_fn` None (no dialogue to mux) ships the silent render as is. A vetoed or failed
    re-render leaves `video_path` None and `stopped` set, for the caller to raise.
    """
    result.native_reason = core.REASON_REFUSED
    if before_regen is not None:
        stop = await before_regen(attempt)
        if stop:
            result.stopped = stop
            return result
    outcome = await silent_render_fn(attempt)
    result.renders += 1
    if outcome.video_path is None:
        result.stopped = outcome.error or "error"
        return result
    result.raw_video_path = outcome.video_path
    if mux_fn is None:
        result.video_path = outcome.video_path
        result.audio_source = core.SOURCE_SILENT
        return result
    out = os.path.join(tmpdir, "refusal_plain.mp4")
    result.speedup = await mux_fn(outcome.video_path, out)
    result.video_path = out
    result.audio_source = core.SOURCE_MUX
    return result


async def run_native_multi(
    *,
    lines: list[dict[str, Any]],
    tmpdir: str,
    label: str,
    max_regenerations: int,
    render_fn: RenderFn,
    silent_render_fn: RenderFn,
    transcribe_fn: TranscribeFn,
    media: Media,
    mux_fn: MuxFn,
    before_regen: BeforeRegen | None = None,
    report_sink: ReportSink | None = None,
) -> NativeResult:
    """D5: render, exact-check every line in order; a miss regenerates, the last miss muxes."""
    texts = [line["text"] for line in lines]
    beats = [{"id": line["beat_id"], "text": line["text"]} for line in lines]
    result = NativeResult(None, None)
    report: dict[str, Any] = {"lines": texts, "attempts": []}

    for attempt in range(1, max_regenerations + 2):
        entry: dict[str, Any] = {"attempt": attempt}
        report["attempts"].append(entry)
        if attempt > 1 and before_regen is not None:
            stop = await before_regen(attempt)
            if stop:
                entry["stopped"] = stop
                break   # mux what the last render has, below
        outcome = await render_fn(attempt)
        result.renders += 1
        entry["cost_usd"] = outcome.cost_usd
        if outcome.moderation:
            entry["reasons"] = ["moderation"]
            await refusal_fallback(
                silent_render_fn=silent_render_fn, attempt=attempt + 1, result=result,
                mux_fn=mux_fn, tmpdir=tmpdir, before_regen=before_regen,
            )
            return await _finish(result, report, report_sink, label, "fallback")
        if outcome.video_path is None:
            entry["error"] = outcome.error
            result.attempts.append({"attempt": attempt, "reason": "error"})
            continue
        result.raw_video_path = outcome.video_path
        try:
            words = await _transcribe(
                outcome.video_path, f"{label}_a{attempt}", tmpdir, media, transcribe_fn
            )
        except Exception as exc:  # STT/ffmpeg hiccup: a failed render, never a crash
            logger.warning("native multi attempt %s errored: %s", attempt, exc, exc_info=True)
            entry["error"] = str(exc)[:300]
            result.attempts.append({"attempt": attempt, "reason": "error"})
            continue
        ok, cer, heard = core.exact_check(texts, words)
        entry["native"] = {"heard": heard, "cer": cer, "ok": ok}
        if ok:
            result.video_path = outcome.video_path
            result.audio_source = core.SOURCE_NATIVE
            result.dialogue_timing = lipsync_warp.beat_timing(beats, words)
            return await _finish(result, report, report_sink, label, "applied")
        result.attempts.append({"attempt": attempt, "reason": lipsync_warp.WRONG_LINE})

    if result.raw_video_path is None:
        result.stopped = result.stopped or "no_render"
        return await _finish(result, report, report_sink, label, "failed")
    out = os.path.join(tmpdir, "native_multi_plain.mp4")
    result.speedup = await mux_fn(result.raw_video_path, out)
    result.video_path = out
    result.audio_source = core.SOURCE_MUX
    result.native_reason = core.REASON_CHECK_FAILED
    return await _finish(result, report, report_sink, label, "fallback")


async def run_native_effects(
    *,
    tmpdir: str,
    label: str,
    render_fn: RenderFn,
    silent_render_fn: RenderFn,
    transcribe_fn: TranscribeFn,
    media: Media,
    before_regen: BeforeRegen | None = None,
    report_sink: ReportSink | None = None,
) -> NativeResult:
    """D7: no dialogue. Keep Seedance's sound when STT hears no word; one re-render if it does."""
    result = NativeResult(None, None)
    report: dict[str, Any] = {"lines": [], "attempts": []}
    for attempt in (1, 2):
        entry: dict[str, Any] = {"attempt": attempt}
        report["attempts"].append(entry)
        if attempt == 2 and before_regen is not None:
            stop = await before_regen(attempt)
            if stop:
                entry["stopped"] = stop
                break
        outcome = await render_fn(attempt)
        result.renders += 1
        entry["cost_usd"] = outcome.cost_usd
        if outcome.moderation:
            await refusal_fallback(
                silent_render_fn=silent_render_fn, attempt=attempt + 1, result=result,
                mux_fn=None, tmpdir=tmpdir, before_regen=before_regen,
            )
            return await _finish(result, report, report_sink, label, "fallback")
        if outcome.video_path is None:
            entry["error"] = outcome.error
            if attempt == 1:
                result.stopped = outcome.error or "error"
                return await _finish(result, report, report_sink, label, "failed")
            break
        result.raw_video_path = outcome.video_path
        words = await _transcribe(
            outcome.video_path, f"{label}_a{attempt}", tmpdir, media, transcribe_fn
        )
        heard = core.heard_speech(words)
        entry["native"] = {"heard": core.heard_text(words), "ok": not heard}
        if not heard:
            result.video_path = outcome.video_path
            result.audio_source = core.SOURCE_NATIVE
            return await _finish(result, report, report_sink, label, "applied")
        result.attempts.append({"attempt": attempt, "reason": core.REASON_INVENTED_SPEECH})

    if result.raw_video_path is None:
        return await _finish(result, report, report_sink, label, "failed")
    out = os.path.join(tmpdir, "native_effects_silent.mp4")
    await strip_audio(media, result.raw_video_path, out)
    result.video_path = out
    result.audio_source = core.SOURCE_SILENT
    result.native_reason = core.REASON_INVENTED_SPEECH
    return await _finish(result, report, report_sink, label, "fallback")

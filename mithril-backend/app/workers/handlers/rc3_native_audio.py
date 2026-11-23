"""RC3 native audio orchestration (#1041).

Seedance makes the clip's dialogue and effects in the render itself and what it makes ships as
is: no transcript gate, no warp, no mux, no stripped audio. The only fallback is a refusal of the
voice references (the audio copyright filter): one re-render without them, audio still Seedance's.
The word transcript is taken once for caption timing and never blocks the clip.

Every side effect is injected, as in `lipsync_dialogue`.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.core import lipsync_warp
from app.core import rc3_native_audio as core
from app.core.rc3_dialogue import MODE_MUX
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


@dataclass
class NativeResult:
    """What the native loop ships. `video_path` is None only when nothing could be rendered."""

    video_path: str | None
    raw_video_path: str | None = None
    native_reason: str | None = None       # core.REASON_*
    dialogue_timing: list[dict] = field(default_factory=list)
    renders: int = 0
    stopped: str | None = None             # why a needed render was not made (veto / error)
    report: dict[str, Any] = field(default_factory=dict)
    report_key: str | None = None


@dataclass
class SpeakerReference:
    speaker: str
    voice_id: str
    name: str
    url: str


async def prepare_references(
    *,
    project_id: str,
    found: dict[str, Any],
    labels: dict[str | None, str],
    tmpdir: str,
    media: Media,
    api_key: str,
    on_tts: rc3_lipsync.OnTts | None = None,
) -> list[SpeakerReference]:
    """One voice reference per known speaker (at most 3): the PD-picked voice saying their lines.

    Fail-open: no ElevenLabs key or a failed synthesis means no references, and Seedance
    chooses the voices itself. The clip is never stopped for it.
    """
    groups = core.speaker_groups(found["lines"])
    if not groups or not api_key:
        return []
    try:
        voiced = await rc3_lipsync.voiced_lines(project_id, {**found, "mode": MODE_MUX})
        voices = {line.beat_id: line.voice_id for line in voiced}
        refs: list[SpeakerReference] = []
        for index, (speaker, lines) in enumerate(
            list(groups.items())[: core.MAX_REFERENCES], start=1
        ):
            voice_id = voices[lines[0]["beat_id"]]
            paths: list[str] = []
            hashes: list[str] = []
            for i, line in enumerate(lines):
                path = os.path.join(tmpdir, f"native_ref_{index}_{i}.mp3")
                hashes.append(
                    await rc3_lipsync.v2_line(
                        project_id, line["text"], voice_id, api_key, path, on_tts
                    )
                )
                paths.append(path)
            joined = os.path.join(tmpdir, f"native_ref_{index}.mp3")
            await media.run_ffmpeg(
                core.join_reference_args(paths, joined), f"native reference {index}"
            )
            key = (
                f"projects/{project_id}/audio-embed/revoice-ref/"
                f"{'-'.join(h[:12] for h in hashes)}.mp3"
            )
            with open(joined, "rb") as f:
                await upload_video(f.read(), key, "audio/mpeg")
            refs.append(SpeakerReference(speaker, voice_id, labels[speaker], get_video_url(key)))
        return refs
    except Exception:
        logger.warning(
            "[NATIVE-AUDIO] voice references failed; Seedance picks the voices", exc_info=True
        )
        return []


async def _transcribe(
    video_path: str, tag: str, tmpdir: str, media: Media, transcribe_fn: TranscribeFn
) -> list[dict]:
    wav = Path(tmpdir) / f"{tag}_native.wav"
    await media.extract_wav(video_path, str(wav))
    return await transcribe_fn(wav.read_bytes(), wav.name)


async def run_seedance_only(
    *,
    lines: list[dict[str, Any]],
    tmpdir: str,
    label: str,
    has_references: bool,
    render_fn: RenderFn,
    no_ref_render_fn: RenderFn,
    transcribe_fn: TranscribeFn,
    media: Media,
    before_regen: BeforeRegen | None = None,
    report_sink: ReportSink | None = None,
) -> NativeResult:
    """Render once and ship Seedance's own audio as is.

    A refused render with voice references re-renders once without them (budget and cancel
    checked first). Captions: with lines, the audio is transcribed once for word times; a failure
    there leaves the clip without timing, it never stops it.
    """
    result = NativeResult(None)
    report: dict[str, Any] = {"lines": [line["text"] for line in lines], "attempts": []}
    outcome = await render_fn(1)
    result.renders = 1
    report["attempts"].append({"attempt": 1, "cost_usd": outcome.cost_usd, "error": outcome.error})
    if outcome.moderation and has_references:
        stop = await before_regen(2) if before_regen is not None else None
        if stop:
            result.stopped = stop
            return await _finish(result, report, report_sink, label)
        result.native_reason = core.REASON_REFUSED
        outcome = await no_ref_render_fn(2)
        result.renders = 2
        report["attempts"].append(
            {
                "attempt": 2,
                "cost_usd": outcome.cost_usd,
                "error": outcome.error,
                "no_references": True,
            }
        )
    if outcome.video_path is None:
        result.stopped = outcome.error or "error"
        return await _finish(result, report, report_sink, label)
    result.video_path = result.raw_video_path = outcome.video_path
    if lines:
        try:
            words = await _transcribe(outcome.video_path, label, tmpdir, media, transcribe_fn)
            beats = [{"id": line["beat_id"], "text": line["text"]} for line in lines]
            result.dialogue_timing = lipsync_warp.beat_timing(beats, words)
            report["heard"] = " ".join(str(w.get("text", "")) for w in words)
        except Exception:
            logger.warning("[NATIVE-AUDIO] %s caption timing failed", label, exc_info=True)
    return await _finish(result, report, report_sink, label)


async def _finish(
    result: NativeResult, report: dict[str, Any], report_sink: ReportSink | None, label: str
) -> NativeResult:
    report["renders"], report["nativeReason"] = result.renders, result.native_reason
    result.report = report
    if report_sink is not None:
        try:
            result.report_key = await report_sink(report)
        except Exception:
            logger.warning("native audio report upload failed", exc_info=True)
    logger.info(
        "[NATIVE-AUDIO] %s shipped=%s reason=%s renders=%s",
        label, result.video_path is not None, result.native_reason, result.renders,
    )
    return result

"""Lip-sync orchestration for Seedance dialogue clips (#1009).

A helper module, not a job type: `video_generation.py` and `rc3_clip_generation.py` call
`run_lipsync` between "Seedance finished" and "upload". Everything with a side effect is
injected so the loop is testable without Seedance, ElevenLabs or ffmpeg:

    render_fn        submit + poll + download one Seedance render
    transcribe_fn    speech-to-text with word times
    media            ffmpeg/ffprobe operations
    before_regen     caller's veto before a paid regeneration (RC3: budget + cancel)
    on_render_cost   caller books each render's cost (RC3: `history[]`)

Per attempt: render, transcribe Seedance, word check, warp the v3 line onto Seedance's word
timing, swap it in, re-transcribe what ships, evaluate. A miss regenerates (at most
`max_regenerations` times). After that the raw clip is returned as `fallback` and the caller
ships it silent and lets the plain mux run.

TTS is synthesized once per call (the line never changes between attempts). The caller may
pass `line` to skip it (RC3 synthesizes before submit to check the duration fits, R17).
"""

from __future__ import annotations

import logging
import random
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from app.core import lipsync_warp as warp

logger = logging.getLogger(__name__)

# Fallback / skip reasons that are not per-render failures.
REASON_MODERATION = "moderation"
REASON_ERROR = "error"
REASON_BUDGET = "budget"
REASON_COST_UNKNOWN = "cost_unknown"
REASON_REF_MISMATCH = "ref_transcript_mismatch"
# Audit P0.1 (VOX-06): the checker could not run (ElevenLabs refused, out of quota, or down).
REASON_CHECKER_UNAVAILABLE = "checker_unavailable"


def _syllable_gate() -> bool:
    """Audit P1.5 (VOX-07): Korean lines are matched by syllables with the duration planner on."""
    from app.config import get_settings

    return get_settings().rc3_duration_planner_enabled


async def _checker_unavailable(exc: BaseException) -> str | None:
    """The kind of ElevenLabs failure that makes every further check fail too, or None.

    Auth and quota also trip the readiness breaker, so the rest of the run fails fast.
    """
    from app.services import provider_readiness

    message = str(exc)
    # Only an HTTP answer from ElevenLabs says the service, not this render, is the problem. A
    # check that ran and found nothing (no words in a silent render) is still a failed render.
    if "elevenlabs" not in message.lower() or not re.search(r"error \d{3}", message.lower()):
        return None
    kind = provider_readiness.classify_elevenlabs(message)
    if kind in ("auth", "quota"):
        await provider_readiness.mark_refused("elevenlabs", kind)
        return kind
    return kind if kind in ("transient", "rate_limited") else None


@dataclass
class RenderOutcome:
    """One Seedance render, already downloaded to `video_path`."""

    video_path: str | None
    cost_usd: float | None = None   # None = no token usage reported
    moderation: bool = False        # provider refused the request
    error: str | None = None


@dataclass
class LineAudio:
    """The eleven_v3 line and its word transcript (the warp's source timing)."""

    audio: bytes
    words: list[dict]


@dataclass
class LipsyncParams:
    spoken_text: str
    tmpdir: str
    label: str = "clip"
    beats: list[dict] = field(default_factory=list)   # [{"id", "text"}] for dialogueTiming
    max_regenerations: int = 2
    stretch_min: float = warp.STRETCH_MIN
    stretch_max: float = warp.STRETCH_MAX
    max_audio_early_ms: float = warp.MAX_AUDIO_EARLY_MS
    max_audio_late_ms: float = warp.MAX_AUDIO_LATE_MS
    cer_max: float = warp.WORD_CER_MAX
    verify_sample_rate: float = 1.0
    # Audio V0: a reference transcript that cannot line up renders once for the fallback mux,
    # instead of leaving the caller with no clip.
    render_on_mismatch: bool = False
    # Owner review 2026-12-20 (rc4_mouth_voice): a warp past the strict check is still laid within the relaxed limits.
    relaxed: bool = False
    # Owner review of 3-1 2027-01-01 (rc4_line_acting_enabled): words side by side share one pace, as far as the mouth allows.
    even: bool = False


@dataclass
class LipsyncResult:
    status: str                      # "applied" | "fallback" | "skipped"
    video_path: str | None           # shipped file when applied, else the raw render
    raw_video_path: str | None       # the unmodified Seedance render that was used
    attempts: list[dict] = field(default_factory=list)   # failed renders: {attempt, reason}
    reason: str | None = None        # why not applied
    renders: int = 0
    cost_unknown: bool = False
    dialogue_timing: list[dict] = field(default_factory=list)
    # Audio V4: where the shipped timing came from ("alignment" or "stt") and the alignment loss.
    timing_source: str | None = None
    alignment_loss: float | None = None
    report_key: str | None = None
    report: dict[str, Any] = field(default_factory=dict)

    @property
    def applied(self) -> bool:
        return self.status == "applied"


class Media(Protocol):
    async def video_duration(self, path: str) -> float: ...
    async def extract_wav(self, media_path: str, wav_path: str) -> None: ...
    async def run_ffmpeg(self, args: list[str], label: str) -> None: ...
    async def audio_stream(self, path: str) -> dict[str, Any] | None:
        """`{"start_time", "duration", "video_duration"}` or None when there is no audio."""
        ...


RenderFn = Callable[[int], Awaitable[RenderOutcome]]
TranscribeFn = Callable[[bytes, str], Awaitable[list[dict]]]
BeforeRegen = Callable[[int], Awaitable[str | None]]
OnRenderCost = Callable[[int, float | None], Awaitable[None]]
ReportSink = Callable[[dict], Awaitable[str | None]]
ArchiveRender = Callable[[int, str], Awaitable[str | None]]   # (attempt, path) -> S3 key
# Audio V4: (audio, filename, text) -> the text's word times, or None when they cannot be matched.
AlignFn = Callable[[bytes, str, str], Awaitable[list[dict] | None]]


async def run_lipsync(
    params: LipsyncParams,
    *,
    line: LineAudio,
    render_fn: RenderFn,
    transcribe_fn: TranscribeFn,
    media: Media,
    first_render: RenderOutcome | None = None,
    before_regen: BeforeRegen | None = None,
    on_render_cost: OnRenderCost | None = None,
    report_sink: ReportSink | None = None,
    archive_render: ArchiveRender | None = None,
    rng: Callable[[], float] = random.random,
    align_fn: AlignFn | None = None,
) -> LipsyncResult:
    """Run the attempts loop. Never raises for a bad clip; returns `fallback` instead.

    Audio V4: with ``align_fn`` (forced alignment of the known text) word times come from it;
    STT only checks the words were said."""
    result = LipsyncResult(status="fallback", video_path=None, raw_video_path=None)
    report: dict[str, Any] = {
        "spoken_text": params.spoken_text,
        "ref_words": line.words,
        "attempts": [],
    }
    result.report = report

    async def finish(status: str, reason: str | None = None) -> LipsyncResult:
        result.status, result.reason = status, reason
        report["status"], report["reason"] = status, reason
        report["renders"] = result.renders
        if report_sink is not None:
            try:
                result.report_key = await report_sink(report)
            except Exception:
                logger.warning("lipsync report upload failed", exc_info=True)
        logger.info(
            "[LIPSYNC] %s %s reason=%s renders=%s failed=%s report=%s",
            params.label, status, reason, result.renders,
            [a["reason"] for a in result.attempts], result.report_key,
        )
        return result

    # The reference transcript must line up word for word with the spoken text, or no
    # Seedance render can ever pass. Catch it before paying for one.
    if len(line.words) != len(params.spoken_text.split()):
        if first_render is not None:
            result.raw_video_path = result.video_path = first_render.video_path
        elif params.render_on_mismatch:
            outcome = await render_fn(1)
            result.renders += 1
            report["attempts"].append({"attempt": 1, "reasons": [REASON_REF_MISMATCH], "cost_usd": outcome.cost_usd})
            if on_render_cost is not None:
                await on_render_cost(1, outcome.cost_usd)
            if outcome.cost_usd is None:
                result.cost_unknown = True
            if outcome.video_path is not None:
                result.raw_video_path = result.video_path = outcome.video_path
            return await finish("fallback", REASON_REF_MISMATCH)
        return await finish("skipped", REASON_REF_MISMATCH)

    ref_path = Path(params.tmpdir) / f"{params.label}_ref_v3.mp3"
    ref_path.write_bytes(line.audio)

    total_attempts = params.max_regenerations + 1
    for attempt in range(1, total_attempts + 1):
        attempt_report: dict[str, Any] = {"attempt": attempt}
        report["attempts"].append(attempt_report)

        if attempt == 1 and first_render is not None:
            outcome = first_render
        else:
            if attempt > 1 and before_regen is not None:
                stop = await before_regen(attempt)
                if stop:
                    attempt_report["stopped"] = stop
                    return await finish("fallback", stop)
            outcome = await render_fn(attempt)

        result.renders += 1
        attempt_report["cost_usd"] = outcome.cost_usd
        if archive_render is not None and outcome.video_path is not None:
            # Audit copy of every render, so a failed attempt can be listened to later.
            try:
                attempt_report["raw_key"] = await archive_render(attempt, outcome.video_path)
            except Exception:
                logger.warning("lipsync render archive failed (attempt %s)", attempt, exc_info=True)
        if on_render_cost is not None:
            await on_render_cost(attempt, outcome.cost_usd)
        if outcome.cost_usd is None:
            result.cost_unknown = True

        if outcome.moderation:
            # A refusal will repeat; do not spend renders on it. A render made without the
            # refused audio (audio V0) is still the clip to fall back on.
            if outcome.video_path is not None:
                result.raw_video_path = result.video_path = outcome.video_path
            result.attempts.append({"attempt": attempt, "reason": REASON_MODERATION})
            attempt_report["reasons"] = [REASON_MODERATION]
            return await finish("fallback", REASON_MODERATION)

        failures: list[str] = []
        if outcome.video_path is None:
            failures = [REASON_ERROR]
            attempt_report["error"] = outcome.error
        else:
            result.raw_video_path = result.video_path = outcome.video_path
            try:
                failures = await _check_attempt(
                    params, line, ref_path, outcome.video_path, attempt, attempt_report,
                    result, transcribe_fn, media, rng, align_fn,
                )
            except Exception as exc:  # ffmpeg/STT/provider hiccup — treat as a failed render
                logger.warning("lipsync attempt %s errored: %s", attempt, exc, exc_info=True)
                attempt_report["error"] = str(exc)[:300]
                checker = await _checker_unavailable(exc)
                if checker:
                    # Audit P0.1 (VOX-06): the checker (ElevenLabs STT or alignment) is refused or
                    # down, so another render could not be judged either. Stop instead of paying.
                    attempt_report["reasons"] = [REASON_CHECKER_UNAVAILABLE]
                    attempt_report["checker"] = checker
                    result.attempts.append({"attempt": attempt, "reason": REASON_CHECKER_UNAVAILABLE})
                    return await finish("fallback", REASON_CHECKER_UNAVAILABLE)
                failures = [REASON_ERROR]

        if not failures:
            return await finish("applied")

        attempt_report["reasons"] = failures
        result.attempts.append({"attempt": attempt, "reason": failures[0]})
        _log_failed_attempt(params, attempt, total_attempts, attempt_report)

        if outcome.cost_usd is None and attempt < total_attempts:
            # Cannot cost another render, so cannot check it against the budget.
            return await finish("fallback", REASON_COST_UNKNOWN)

    last = result.attempts[-1]["reason"] if result.attempts else REASON_ERROR
    return await finish("fallback", last)


def _log_failed_attempt(
    params: LipsyncParams, attempt: int, total: int, attempt_report: dict[str, Any]
) -> None:
    """One line per failed render: what failed and the numbers behind it."""
    tempos = attempt_report.get("tempos") or []
    errors = attempt_report.get("word_errors_ms") or []
    heard = " ".join(
        str(w.get("text", "")) for w in attempt_report.get("seed_words") or [] if isinstance(w, dict)
    )
    logger.info(
        "[LIPSYNC] %s attempt %s/%s failed reasons=%s cer=%s tempo=%s word_errors_ms=%s "
        "cost_usd=%s error=%s expected=%r heard=%r",
        params.label, attempt, total, attempt_report.get("reasons"), attempt_report.get("cer"),
        f"{min(tempos):.2f}-{max(tempos):.2f}" if tempos else None,
        errors or None,
        attempt_report.get("cost_usd"), attempt_report.get("error"),
        params.spoken_text[:120], heard[:120],
    )


async def _check_attempt(
    params: LipsyncParams,
    line: LineAudio,
    ref_path: Path,
    video_path: str,
    attempt: int,
    attempt_report: dict[str, Any],
    result: LipsyncResult,
    transcribe_fn: TranscribeFn,
    media: Media,
    rng: Callable[[], float],
    align_fn: AlignFn | None = None,
) -> list[str]:
    """One attempt's checks. Returns failure reasons; on pass sets result fields."""
    tmp = Path(params.tmpdir)
    tag = f"{params.label}_a{attempt}"

    seed_wav = tmp / f"{tag}_seed.wav"
    await media.extract_wav(video_path, str(seed_wav))
    seed_words = await transcribe_fn(seed_wav.read_bytes(), seed_wav.name)
    attempt_report["seed_words"] = seed_words

    ok, cer = warp.word_check(
        params.spoken_text, seed_words, params.cer_max, same_count=align_fn is None,
        syllables=_syllable_gate(),
    )
    attempt_report["cer"] = cer
    if not ok:
        return [warp.WRONG_LINE]
    if align_fn is not None:
        # Audio V4: Seedance said the line; its word times come from aligning the known text.
        aligned = await align_fn(seed_wav.read_bytes(), seed_wav.name, params.spoken_text)
        attempt_report["seed_aligned"] = aligned is not None
        if aligned is not None:
            attempt_report["seed_stt_words"] = seed_words
            seed_words = aligned
            attempt_report["seed_words"] = seed_words

    try:
        if params.relaxed:
            # Owner, 2026-12-31: a word stretched much more than its neighbours shares an even pace with one.
            from app.core import rc4_voice_sync

            segments = rc4_voice_sync.even_segments(
                line.words, seed_words, params.even, await media.video_duration(video_path) if params.even else None)
        else:
            segments = warp.seamless_segments(line.words, seed_words)
    except ValueError:
        return [warp.WRONG_LINE]
    attempt_report["segments"] = segments

    duration = await media.video_duration(video_path)
    warped_wav = tmp / f"{tag}_line.wav"
    shipped = tmp / f"{tag}_shipped.mp4"
    await media.run_ffmpeg(
        warp.build_warp_args(str(ref_path), str(warped_wav), segments, duration),
        f"lipsync warp {tag}",
    )
    await media.run_ffmpeg(
        warp.build_swap_args(video_path, str(warped_wav), str(shipped)), f"lipsync swap {tag}"
    )

    # The re-transcribe check is the only one that measures what ships; its sample rate is
    # configurable. When skipped, timing is assumed (shipped == Seedance) and only the
    # stretch and stream checks can fail.
    timing_source = "stt"
    if align_fn is not None:
        # Audio V4: the shipped audio is always aligned (it is the timing source); STT checks the
        # words at the sample rate.
        check_wav = tmp / f"{tag}_check.wav"
        await media.extract_wav(str(shipped), str(check_wav))
        aligned = await align_fn(check_wav.read_bytes(), check_wav.name, params.spoken_text)
        if rng() < params.verify_sample_rate:
            heard = await transcribe_fn(check_wav.read_bytes(), check_wav.name)
            ok, shipped_cer = warp.word_check(params.spoken_text, heard, params.cer_max, same_count=False)
            attempt_report["shipped_cer"] = shipped_cer
            if not ok:
                return [warp.WRONG_LINE]
        else:
            heard = None
            attempt_report["verified"] = False
        shipped_words = aligned or heard or seed_words
        timing_source = "alignment" if aligned else "stt"
        attempt_report["word_errors_ms"] = warp.word_errors_ms(shipped_words, seed_words)
    elif rng() < params.verify_sample_rate:
        check_wav = tmp / f"{tag}_check.wav"
        await media.extract_wav(str(shipped), str(check_wav))
        shipped_words = await transcribe_fn(check_wav.read_bytes(), check_wav.name)
        attempt_report["word_errors_ms"] = warp.word_errors_ms(shipped_words, seed_words)
    else:
        shipped_words = seed_words
        attempt_report["verified"] = False

    stream = await media.audio_stream(str(shipped))
    reasons = warp.evaluate(
        segments, shipped_words, seed_words, stream,
        stretch_min=params.stretch_min,
        stretch_max=params.stretch_max,
        max_audio_early_ms=params.max_audio_early_ms,
        max_audio_late_ms=params.max_audio_late_ms,
    )
    attempt_report["tempos"] = [s["tempo"] for s in segments]
    if reasons and params.relaxed:
        from app.core import rc4_mouth_voice

        if rc4_mouth_voice.relaxed(reasons, segments, shipped_words, seed_words):
            # Closer to the mouths than the line laid unwarped, which is what a refusal ships.
            attempt_report["relaxed"] = reasons
            reasons = []
    if reasons:
        return reasons

    result.raw_video_path = video_path
    result.video_path = str(shipped)
    result.dialogue_timing = warp.beat_timing(params.beats, shipped_words)
    result.timing_source = timing_source
    losses = [w["loss"] for w in shipped_words if isinstance(w.get("loss"), (int, float))]
    result.alignment_loss = round(sum(losses) / len(losses), 4) if losses else None
    return []


# Audio V5: the attempt checks on a render that already exists (re-voice onto a stored raw render).
check_render = _check_attempt

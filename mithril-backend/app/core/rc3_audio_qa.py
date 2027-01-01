"""Audio V5 (intent rc3-audio-ships-unchecked-and-costs-a-render-to-fix): measured audio, warn-only.

One ffmpeg pass per file (``ebur128`` with true peak, ``astats``, ``silencedetect``), parsed from
stderr in the format ffmpeg 7.1 prints (checked on 2026-11-14 against a tone, a gap and a hard
clip). The checks turn the numbers into an audio QA record (audit §7.5):

``{"checks": [{kind, level, value, target, message, action}], "level", "measuredAt", "tool",
"calibrated": false}``

Every level is ``ok``, ``warn`` or ``fail`` but nothing blocks: the thresholds are the audit's
initial ones (§11, test 10) until PD labels calibrate them, as batch 6 did for vision checks.
"""

from __future__ import annotations

import asyncio
import re
from typing import Any

TOOL = "ffmpeg ebur128+astats+silencedetect"
SILENCE_DB = -45
SILENCE_MIN_SEC = 0.5
TRUE_PEAK_MAX = -1.0          # dBTP (test 10)
LOUDNESS_TOLERANCE_LU = 1.0   # the cut against its target (test 10)
CLIP_PEAK_DB = -0.1           # a peak at full scale with flat runs is clipping
CLIP_FLAT_FACTOR = 1.0
QUIET_LINE_LUFS = -35.0       # a voiced clip this quiet is not heard
SILENT_SHARE = 0.9            # a voiced clip this silent has no line
TAIL_MIN_SEC = 0.1            # the last word must end this long before the clip ends (test 10)
CER_MAX = 0.15                # intelligibility (test 10)
LEVELS = ("ok", "warn", "fail")

_FLOAT = r"(-?(?:\d+(?:\.\d+)?|inf))"


def measure_args(path: str) -> list[str]:
    return [
        "-hide_banner", "-nostats", "-i", path, "-vn",
        "-af",
        f"ebur128=peak=true:framelog=quiet,astats=metadata=0:reset=0:measure_perchannel=none,"
        f"silencedetect=n={SILENCE_DB}dB:d={SILENCE_MIN_SEC}",
        "-f", "null", "-",
    ]


def _number(pattern: str, text: str) -> float | None:
    found = re.findall(pattern, text)
    if not found:
        return None
    value = found[-1]
    return float("-inf") if value == "-inf" else float(value)


def parse(stderr: str) -> dict[str, Any]:
    """The measurements in ``stderr``; any missing value is None."""
    duration = None
    times = re.findall(r"time=(\d+):(\d+):(\d+(?:\.\d+)?)", stderr)
    if times:
        h, m, s = times[-1]
        duration = int(h) * 3600 + int(m) * 60 + float(s)
    silences: list[dict[str, float | None]] = []
    for line in stderr.splitlines():
        start = re.search(r"silence_start: " + _FLOAT, line)
        end = re.search(r"silence_end: " + _FLOAT + r" \| silence_duration: " + _FLOAT, line)
        if start:
            silences.append({"start": float(start.group(1)), "end": None})
        elif end and silences and silences[-1]["end"] is None:
            silences[-1]["end"] = float(end.group(1))
    if silences and silences[-1]["end"] is None and duration is not None:
        silences[-1]["end"] = duration  # silence until the end
    return {
        "lufs": _number(r"I:\s+" + _FLOAT + r" LUFS", stderr),
        "lra": _number(r"LRA:\s+" + _FLOAT + r" LU\b", stderr),
        "truePeak": _number(r"Peak:\s+" + _FLOAT + r" dBFS", stderr),
        "peakDb": _number(r"Peak level dB: " + _FLOAT, stderr),
        "rmsDb": _number(r"RMS level dB: " + _FLOAT, stderr),
        "flatFactor": _number(r"Flat factor: " + _FLOAT, stderr),
        "duration": duration,
        "silences": [s for s in silences if s["end"] is not None],
    }


async def run_measure(path: str, timeout_sec: float = 300.0) -> dict[str, Any]:
    """Run the pass on ``path``; raises RuntimeError when ffmpeg fails or times out."""
    process = await asyncio.create_subprocess_exec(
        "ffmpeg", *measure_args(path), stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE
    )
    try:
        _, err = await asyncio.wait_for(process.communicate(), timeout=timeout_sec)
    except TimeoutError:
        process.kill()
        raise RuntimeError("audio measurement timed out") from None
    text = err.decode("utf-8", "replace")
    if process.returncode != 0:
        raise RuntimeError(f"ffmpeg exited {process.returncode}: {text[-300:]}")
    return parse(text)


def _check(kind: str, level: str, value: Any, target: Any, message: str, action: str | None) -> dict[str, Any]:
    return {"kind": kind, "level": level, "value": value, "target": target, "message": message, "action": action}


def _peak_checks(m: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    peak = m.get("truePeak")
    if peak is not None and peak != float("-inf"):
        over = peak > TRUE_PEAK_MAX
        out.append(_check("true_peak", "warn" if over else "ok", round(peak, 2), TRUE_PEAK_MAX,
                          f"True peak {peak:.1f} dBTP" + (" is above the limit" if over else ""),
                          "re-mix with a limiter" if over else None))
    # 0.0 dB is the clipped case itself, so a missing value is told apart by None, not falsiness.
    peak_db = m.get("peakDb")
    flat = m.get("flatFactor")
    clipped = peak_db is not None and peak_db >= CLIP_PEAK_DB and flat is not None and flat > CLIP_FLAT_FACTOR
    out.append(_check("clipping", "fail" if clipped else "ok", m.get("flatFactor"), CLIP_FLAT_FACTOR,
                      "The audio clips (flat runs at full scale)" if clipped else "No clipping",
                      "re-voice or lower the gain" if clipped else None))
    return out


def silent_share(m: dict[str, Any]) -> float | None:
    duration = m.get("duration")
    if not duration:
        return None
    total = sum(max(0.0, (s["end"] or 0) - (s["start"] or 0)) for s in m.get("silences") or [])
    return round(min(1.0, total / duration), 3)


def clip_checks(
    m: dict[str, Any],
    *,
    voiced: bool,
    clip_sec: float | None = None,
    last_word_end: float | None = None,
    cer: float | None = None,
) -> list[dict[str, Any]]:
    """A finished clip's checks. ``voiced``: the clip ships a spoken line."""
    out = _peak_checks(m)
    if voiced:
        share = silent_share(m)
        lufs = m.get("lufs")
        if share is not None and share >= SILENT_SHARE:
            out.append(_check("silence", "fail", share, SILENT_SHARE, f"{share:.0%} of the clip is silent",
                              "re-voice the line"))
        elif lufs is not None and lufs != float("-inf") and lufs < QUIET_LINE_LUFS:
            out.append(_check("loudness", "warn", round(lufs, 1), QUIET_LINE_LUFS,
                              f"The line is very quiet ({lufs:.1f} LUFS)", "re-voice the line"))
        end = clip_sec if clip_sec is not None else m.get("duration")
        if last_word_end is not None and end:
            tail = round(end - last_word_end, 3)
            short = tail < TAIL_MIN_SEC
            out.append(_check("truncation", "warn" if short else "ok", tail, TAIL_MIN_SEC,
                              f"The last word ends {tail:.2f} s before the clip ends",
                              "shorten the line or lengthen the shot" if short else None))
        if cer is not None:
            unclear = cer > CER_MAX
            out.append(_check("intelligibility", "warn" if unclear else "ok", cer, CER_MAX,
                              f"Character error rate {cer:.2f}", "re-voice the line" if unclear else None))
    return out


def mouth_check(gap: dict[str, int], noticeable: bool) -> dict[str, Any]:
    """Whether a line laid outside the lip-sync checks meets its mouth (``rc4_voice_sync.off_mouth``)."""
    start, past = gap["startMs"] / 1000, gap["pastEndMs"] / 1000
    return _check("mouth", "warn" if noticeable else "ok", round(max(abs(start), past), 2), None,
                  f"The voice starts {abs(start):.2f} s {'before' if start < 0 else 'after'} the mouth and ends "
                  f"{abs(past):.2f} s {'before' if past < 0 else 'after'} it",
                  "re-voice the line; if it stays off, make the clip again" if noticeable else None)


def pace_check(pace: dict[str, Any]) -> dict[str, Any]:
    """Whether the clip gives a line time enough (``rc4_voice_sync.pace``)."""
    return _check("pace", "warn" if pace["tooFast"] else "ok", pace["tempo"], None,
                  f"The voice is played {pace['tempo']:.2f} times as fast as it was spoken, to keep to the mouth",
                  "make the shot longer and draw the clip again: the mouth has too little time for the line" if pace["tooFast"] else None)


def melody_check(melody: dict[str, Any]) -> dict[str, Any]:
    """Whether a voice rises and falls as much as its feeling asks (``rc4_voice_melody``)."""
    move = (melody["takes"][melody["take"]] or {}).get("move")
    return _check("melody", "warn" if melody["flat"] else "ok", move, melody["move"],
                  "The voice was not measured" if move is None else f"The voice moves {move:.0f} semitones; its feeling asks for {melody['move']:.0f}",
                  "change how the line is said, or choose a more lively voice" if melody["flat"] else None)


def cut_checks(m: dict[str, Any], target_lufs: float | None) -> list[dict[str, Any]]:
    """A final cut's checks: loudness against its target, true peak, clipping."""
    out = []
    lufs = m.get("lufs")
    if target_lufs is not None and lufs is not None and lufs != float("-inf"):
        off = round(abs(lufs - target_lufs), 2)
        level = "ok" if off <= LOUDNESS_TOLERANCE_LU else "warn"
        out.append(_check("loudness", level, round(lufs, 1), target_lufs,
                          f"Integrated loudness {lufs:.1f} LUFS ({off:.1f} LU from the target)",
                          "turn on the master pass" if level == "warn" else None))
    return out + _peak_checks(m)


def record(checks: list[dict[str, Any]], at: str, *, error: str | None = None) -> dict[str, Any]:
    """The QA record; ``level`` is the worst check's."""
    worst = max((LEVELS.index(c["level"]) for c in checks), default=0)
    return {
        "checks": checks,
        "level": "warn" if error else LEVELS[worst],
        "measuredAt": at,
        "tool": TOOL,
        "calibrated": False,
        "error": error,
    }


def line_cer(report: dict[str, Any] | None) -> float | None:
    """The shipped attempt's character error rate from the lip-sync report: the shipped audio's
    (audio V4) when measured, else Seedance's."""
    for attempt in reversed((report or {}).get("attempts") or []):
        if attempt.get("reasons"):
            continue
        value = attempt.get("shipped_cer", attempt.get("cer"))
        if isinstance(value, (int, float)):
            return float(value)
    return None

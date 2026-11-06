#!/usr/bin/env python3
"""
Probe: re-voice on Seedance for lip motion, then swap the ElevenLabs line back in.

Context
-------
#799's probes (`probe_seedance_reference_audio.py`, `probe_seedance_voice_stability.py`)
established on `dreamina-seedance-2-0-fast-260128`:

  * image + audio_url(reference_audio) + generate_audio=True -> the clip speaks the
    referenced line, with a stable but NOT ElevenLabs voice
  * generate_audio=False + reference -> no measurable lip effect, so lip motion only
    comes with Seedance speaking
  * speech onset is unpredictable: 0.02s to 2.34s across five identical runs

The workflow under test:

  1. ElevenLabs synth of the Korean line            (exact text, chosen voice)
  2. upload as reference_audio to Seedance 2.0
  3. generate_audio=True so the mouth follows the line
  4. replace Seedance's audio track with the ElevenLabs file via ffmpeg

Step 4 only works if the ElevenLabs line lands where Seedance's mouth moves. That
needs two things this script measures, and one it compares:

  pacing     Seedance speech span / ElevenLabs speech span, and drift between the
             first-half and second-half cross-correlation lags. If Seedance says the
             words at its own speed, aligning the start is not enough.
  alignment  shift ElevenLabs so its onset lands on Seedance's detected onset (what a
             pipeline would do), then measure the residual lag left by envelope
             cross-correlation. That residual is the visible sync error.
  lip-sync   mouth-region motion energy vs the audio that actually ships, correlated.
             Arms:
               remux    re-voiced clip + aligned ElevenLabs   (the new path)
               control  plain clip + ElevenLabs at t=0        (today's dialogue_mux.py)
               ceiling  re-voiced clip + Seedance's own audio (best the lips can do)
               null     re-voiced clip + a DIFFERENT line      (chance level)

Thresholds are fixed below BEFORE any paid run (see CRITERIA). Change them in code
review, not after reading the numbers.

Findings (2026-11-05, fast model, one RC3 frame, n=1 to 3)
---------------------------------------------------------
  * Reference audio alone does not pin the words: with no line in the prompt
    Seedance invented its own line, and in a voice that fit the FRAME (female),
    not the male reference. Reference audio is not a voice ID.
  * With the line also in the prompt (--line-in-prompt), 4/4 clips said it verbatim.
  * Seedance re-paces the line (1.32x span, longer pauses), so `analyze`'s single
    onset shift leaves the last word ~1.2s off. CRITERIA fail; that is the result.
  * `warp` fits ElevenLabs onto Seedance's STT word timing instead. Sentence level
    failed 1/3 (120ms); word level passed (≤80ms) but stuttered; `seamless`
    (midpoint joins + 10ms crossfade, split at pauses) is ≤60ms and sounds clean.

Phases
------
  generate   paid: synth, upload, Seedance, download. Writes summary.json.
  analyze    free: reads summary.json and the downloaded files, remuxes, scores.
             Re-run it freely with a different --mouth-box; it spends nothing.
  warp       STT only: sentence / word / seamless warps into remux/, each checked
             by re-transcribing what ships and by an audio-stream timestamp check.

Without --mouth-box the lip-sync arm is skipped; pacing and alignment still run.
Use --check-box to draw the box on the first frame of a clip and check it by eye.

Requirements
------------
  pip install requests boto3 numpy
  ffmpeg + ffprobe on PATH
  export ARK_API_KEY=... ELEVENLABS_API_KEY=...
  AWS credentials for --bucket (Seedance fetches the mp3 server-side, it must be public)

Usage
-----
  # 1. plan only, no spend
  python -m scripts.probe_seedance_lipsync_remux generate --dry-run --image URL

  # 2. paid run: 5 lines x 3 re-voiced + 5 controls = 20 fast-model clips
  python -m scripts.probe_seedance_lipsync_remux generate \
      --image "https://.../frame.webp" \
      --bucket toonyzvideosbucket --cloudfront d3uvbun1kv4j3g.cloudfront.net \
      --out ./seedance_lipsync_remux

  # 3. pick the mouth box (normalized x,y,w,h), check it, then score
  python -m scripts.probe_seedance_lipsync_remux check-box \
      --out ./seedance_lipsync_remux --mouth-box 0.44,0.52,0.12,0.08
  python -m scripts.probe_seedance_lipsync_remux analyze \
      --out ./seedance_lipsync_remux --mouth-box 0.44,0.52,0.12,0.08
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

SEEDANCE_MODEL_FAST = "dreamina-seedance-2-0-fast-260128"

# Josh from DEFAULT_VOICE_POOL (src/utils/voiceAssignment.ts) — the voice #799's
# stability run used, so this run's re-voiced timbre is already characterized.
VOICE_JOSH = "TxGEqnHWrfWFTfGW9XjX"
VOICE_RACHEL = "21m00Tcm4TlvDq8ikWAM"
VOICES = {"josh": VOICE_JOSH, "rachel": VOICE_RACHEL}

PROMPT = (
    "the character in the reference image speaks a line to camera, "
    "natural lip movement, subtle head motion, steady framing"
)


@dataclass(frozen=True)
class Line:
    key: str
    text: str
    duration: int  # Seedance clip seconds


# Short to long, plus one with an internal pause — a pause is where a model that
# re-paces the line would show it. L1 cleared moderation 8/8 in #799.
LINES = (
    Line("L1-short", "형, 진짜로 여기서 멈출 거야?", 5),
    Line("L2-tiny", "정말이야?", 5),
    Line("L3-medium", "나는 아직 포기 못 해. 여기까지 온 이유를 잊었어?", 5),
    Line("L4-pause", "잠깐만... 지금 뭐라고 했어?", 5),
    Line("L5-long", "형, 진짜로 여기서 멈출 거야? 나는 아직 포기 못 해. 여기까지 온 이유를 잊었어?", 8),
)

# Not in the default plan; pick with --lines. Run 1 showed Seedance ignoring a
# reference line that did not fit the frame (young male "형" over an angry older
# woman) and inventing its own. F1 fits that frame: use with --voice rachel.
EXTRA_LINES = (
    Line("F1-angry", "감히 내 앞에서 거짓말을 해? 다시는 용서하지 않겠다.", 5),
)
ALL_LINES = {ln.key: ln for ln in (*LINES, *EXTRA_LINES)}

# Fixed before the paid run.
CRITERIA = {
    "span_ratio_lo": 0.9,          # Seedance span / ElevenLabs span
    "span_ratio_hi": 1.1,
    "max_abs_drift_ms": 80,        # second-half lag minus first-half lag
    "max_abs_residual_ms": 80,     # sync error left after onset alignment
    "share_within": 0.8,           # share of clips that must meet each bound
    "min_lipsync_delta": 0.10,     # mean r(remux) - mean r(control), and > spread
}

SAMPLE_RATE = 16000
HOP_SECONDS = 0.02
ONSET_THRESHOLD = 0.08          # fraction of peak RMS that counts as speech
ALIGN_MAX_LAG_SECONDS = 0.5     # residual search window after onset shift
LIPSYNC_MAX_LAG_SECONDS = 0.2   # mouth may lead/lag sound slightly; same window every arm


# ---------------------------------------------------------------------------
# Pure signal helpers (pinned by tests/test_probe_seedance_lipsync_remux.py)
# ---------------------------------------------------------------------------

def rms_envelope(samples: np.ndarray, hop: int) -> np.ndarray:
    usable = (len(samples) // hop) * hop
    if usable == 0:
        return np.zeros(0, dtype=np.float32)
    return np.sqrt((samples[:usable].reshape(-1, hop) ** 2).mean(axis=1))


def speech_bounds(env: np.ndarray, threshold: float = ONSET_THRESHOLD) -> tuple[int, int] | None:
    """First and one-past-last hop above `threshold * peak`, or None if silent."""
    if env.size == 0 or float(env.max()) == 0.0:
        return None
    loud = np.where(env >= env.max() * threshold)[0]
    return int(loud[0]), int(loud[-1]) + 1


def best_lag(ref: np.ndarray, other: np.ndarray, max_lag: int) -> tuple[int, float]:
    """Lag (in hops) that best aligns `other` onto `ref`, and the Pearson r there.

    Positive lag: `other` is LATE relative to `ref` — `other[i + lag]` matches `ref[i]`.
    """
    best = (0, -2.0)
    n = min(len(ref), len(other))
    for lag in range(-max_lag, max_lag + 1):
        if lag >= 0:
            a, b = ref[: n - lag], other[lag:n]
        else:
            a, b = ref[-lag:n], other[: n + lag]
        r = pearson(a, b)
        if r > best[1]:
            best = (lag, r)
    return best


def pearson(a: np.ndarray, b: np.ndarray) -> float:
    if len(a) < 3 or len(a) != len(b):
        return 0.0
    sa, sb = float(np.std(a)), float(np.std(b))
    if sa == 0.0 or sb == 0.0:
        return 0.0
    return float(np.mean((a - a.mean()) * (b - b.mean())) / (sa * sb))


def place(env: np.ndarray, shift_hops: int, length: int) -> np.ndarray:
    """Envelope as it sits on a clip of `length` hops after delaying it `shift_hops`
    (negative trims the head). Mirrors what `build_remux_args` does to the audio."""
    out = np.zeros(length, dtype=np.float32)
    if shift_hops >= 0:
        src = env[: max(0, length - shift_hops)]
        out[shift_hops: shift_hops + len(src)] = src
    else:
        src = env[-shift_hops: -shift_hops + length]
        out[: len(src)] = src
    return out


def pacing(seed_env: np.ndarray, eleven_env: np.ndarray) -> dict | None:
    """Span ratio, onset shift, residual and drift for one re-voiced clip."""
    sb, eb = speech_bounds(seed_env), speech_bounds(eleven_env)
    if sb is None or eb is None:
        return None
    seed_span, eleven_span = sb[1] - sb[0], eb[1] - eb[0]
    shift = sb[0] - eb[0]
    placed = place(eleven_env, shift, len(seed_env))
    max_lag = int(ALIGN_MAX_LAG_SECONDS / HOP_SECONDS)
    residual, r_align = best_lag(seed_env, placed, max_lag)

    # Drift: split the ElevenLabs speech span in half at its placed position and
    # align each half separately. Equal lags = same pace; a gap = re-paced line.
    start, mid, end = sb[0], sb[0] + eleven_span // 2, min(sb[0] + eleven_span, len(seed_env))
    drift = None
    if mid - start >= 10 and end - mid >= 10:
        half = max(4, max_lag // 2)
        lag1, _ = best_lag(seed_env[start:mid], placed[start:mid], half)
        lag2, _ = best_lag(seed_env[mid:end], placed[mid:end], half)
        drift = lag2 - lag1

    return {
        "seed_onset_s": round(sb[0] * HOP_SECONDS, 3),
        "eleven_onset_s": round(eb[0] * HOP_SECONDS, 3),
        "seed_span_s": round(seed_span * HOP_SECONDS, 3),
        "eleven_span_s": round(eleven_span * HOP_SECONDS, 3),
        "span_ratio": round(seed_span / eleven_span, 3),
        "shift_s": round(shift * HOP_SECONDS, 3),
        "residual_ms": round(residual * HOP_SECONDS * 1000),
        "residual_r": round(r_align, 3),
        "drift_ms": None if drift is None else round(drift * HOP_SECONDS * 1000),
    }


def lipsync_r(mouth: np.ndarray, audio_per_frame: np.ndarray, fps: float) -> float:
    """Best Pearson r of mouth motion vs audio energy within ±LIPSYNC_MAX_LAG."""
    n = min(len(mouth), len(audio_per_frame))
    max_lag = max(1, round(LIPSYNC_MAX_LAG_SECONDS * fps))
    return round(best_lag(audio_per_frame[:n], mouth[:n], max_lag)[1], 3)


def build_remux_args(video: str, audio: str, out: str, shift_s: float) -> list[str]:
    """`dialogue_mux.build_mux_args` plus the onset shift. Positive shift delays the
    line; negative trims its head. `apad` + `-shortest` keep the clip's own length."""
    if shift_s >= 0:
        audio_filter = f"adelay={round(shift_s * 1000)}:all=1,apad"
    else:
        audio_filter = f"atrim=start={-shift_s:.3f},asetpts=PTS-STARTPTS,apad"
    return [
        "-y", "-v", "error",
        "-i", video, "-i", audio,
        "-map", "0:v:0", "-map", "1:a:0",
        "-c:v", "copy", "-c:a", "aac",
        "-af", audio_filter,
        "-shortest", "-movflags", "+faststart",
        out,
    ]


def share(values: list, ok) -> float | None:
    vals = [v for v in values if v is not None]
    return None if not vals else round(sum(1 for v in vals if ok(v)) / len(vals), 3)


def verdict(revoiced: list[dict], controls: list[dict], submits: int, rejects: int) -> dict:
    c = CRITERIA
    ratios = [r["pacing"]["span_ratio"] for r in revoiced if r.get("pacing")]
    drifts = [r["pacing"]["drift_ms"] for r in revoiced if r.get("pacing")]
    residuals = [r["pacing"]["residual_ms"] for r in revoiced if r.get("pacing")]

    out: dict = {
        "clips_scored": len(ratios),
        "span_ratio_median": None if not ratios else round(float(np.median(ratios)), 3),
        "span_ratio_min_max": None if not ratios else [min(ratios), max(ratios)],
        "share_ratio_ok": share(ratios, lambda v: c["span_ratio_lo"] <= v <= c["span_ratio_hi"]),
        "share_drift_ok": share(drifts, lambda v: abs(v) <= c["max_abs_drift_ms"]),
        "share_residual_ok": share(residuals, lambda v: abs(v) <= c["max_abs_residual_ms"]),
        "moderation_rejects": f"{rejects}/{submits}",
    }
    out["pacing_pass"] = bool(
        out["share_ratio_ok"] is not None
        and out["share_ratio_ok"] >= c["share_within"]
        and (out["share_drift_ok"] or 0) >= c["share_within"]
    )
    out["alignment_pass"] = bool((out["share_residual_ok"] or 0) >= c["share_within"])

    r_new = [r["lipsync"]["remux"] for r in revoiced if r.get("lipsync")]
    r_ceiling = [r["lipsync"]["ceiling"] for r in revoiced if r.get("lipsync")]
    r_null = [r["lipsync"]["null"] for r in revoiced if r.get("lipsync") and r["lipsync"].get("null") is not None]
    r_ctl = [r["lipsync"]["control"] for r in controls if r.get("lipsync")]
    if r_new and r_ctl:
        delta = float(np.mean(r_new) - np.mean(r_ctl))
        spread = float(np.std(r_new))
        out.update({
            "r_remux_mean": round(float(np.mean(r_new)), 3),
            "r_control_mean": round(float(np.mean(r_ctl)), 3),
            "r_ceiling_mean": round(float(np.mean(r_ceiling)), 3),
            "r_null_mean": None if not r_null else round(float(np.mean(r_null)), 3),
            "lipsync_delta": round(delta, 3),
            "lipsync_spread": round(spread, 3),
            "lipsync_pass": bool(delta >= c["min_lipsync_delta"] and delta > spread),
        })
    else:
        out["lipsync_pass"] = None  # not scored — no --mouth-box, or no controls
    out["go"] = bool(out["pacing_pass"] and out["alignment_pass"] and out["lipsync_pass"])
    return out


# ---------------------------------------------------------------------------
# ffmpeg I/O
# ---------------------------------------------------------------------------

def decode_audio(path: Path) -> np.ndarray | None:
    proc = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-vn",
         "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "s16le", "-"],
        capture_output=True,
    )
    if proc.returncode != 0 or not proc.stdout:
        return None
    return np.frombuffer(proc.stdout, dtype=np.int16).astype(np.float32) / 32768.0


def video_info(path: Path) -> tuple[int, int, float, float]:
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=width,height,avg_frame_rate:format=duration",
         "-of", "json", str(path)],
        capture_output=True, text=True, check=True,
    )
    data = json.loads(proc.stdout)
    stream = data["streams"][0]
    num, den = stream["avg_frame_rate"].split("/")
    return (int(stream["width"]), int(stream["height"]),
            float(num) / float(den), float(data["format"]["duration"]))


def crop_px(box: tuple[float, float, float, float], width: int, height: int) -> tuple[int, int, int, int]:
    x, y, w, h = box
    return (round(x * width), round(y * height),
            max(2, round(w * width)) // 2 * 2, max(2, round(h * height)) // 2 * 2)


def mouth_motion(path: Path, box: tuple[float, float, float, float]) -> tuple[np.ndarray, np.ndarray, float]:
    """Per-frame motion energy inside the mouth box, and over the whole frame.

    The whole-frame series is the contamination check: if it correlates with the
    audio as well as the mouth does, head motion is driving the score, not lips.
    """
    width, height, fps, _ = video_info(path)
    x, y, w, h = crop_px(box, width, height)

    def frames(vf: str, fw: int, fh: int) -> np.ndarray:
        proc = subprocess.run(
            ["ffmpeg", "-v", "error", "-i", str(path), "-vf", vf,
             "-f", "rawvideo", "-pix_fmt", "gray", "-"],
            capture_output=True, check=True,
        )
        return np.frombuffer(proc.stdout, dtype=np.uint8).reshape(-1, fh, fw).astype(np.float32)

    mouth = frames(f"crop={w}:{h}:{x}:{y}", w, h)
    whole = frames("scale=160:-2", 160, round(height * 160 / width) // 2 * 2)
    m = np.abs(np.diff(mouth, axis=0)).mean(axis=(1, 2))
    g = np.abs(np.diff(whole, axis=0)).mean(axis=(1, 2))
    # diff[i] is the change INTO frame i+1; pad so index == frame index.
    return np.concatenate([[0.0], m]), np.concatenate([[0.0], g]), fps


def audio_per_frame(samples: np.ndarray, fps: float, frames: int) -> np.ndarray:
    hop = SAMPLE_RATE / fps
    out = np.zeros(frames, dtype=np.float32)
    for i in range(frames):
        seg = samples[int(i * hop): int((i + 1) * hop)]
        if seg.size:
            out[i] = float(np.sqrt((seg ** 2).mean()))
    return out


def run_ffmpeg(args: list[str]) -> None:
    proc = subprocess.run(["ffmpeg", *args], capture_output=True)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.decode(errors="replace")[-1000:])


# ---------------------------------------------------------------------------
# Phases
# ---------------------------------------------------------------------------

def build_plan(repeats: int, controls: int, keys: list[str] | None) -> list[dict]:
    if keys:
        unknown = [k for k in keys if k not in ALL_LINES]
        if unknown:
            sys.exit(f"unknown --lines {unknown}; valid: {', '.join(ALL_LINES)}")
    lines = [ALL_LINES[k] for k in keys] if keys else list(LINES)
    plan = []
    for ln in lines:
        plan += [{"label": f"{ln.key}-r{i + 1}", "line": ln.key, "arm": "revoice"} for i in range(repeats)]
        plan += [{"label": f"{ln.key}-c{i + 1}", "line": ln.key, "arm": "control"} for i in range(controls)]
    return plan


def build_payload(arm: str, image_url: str, audio_url: str | None, duration: int,
                  line_text: str | None = None) -> dict:
    """`line_text` puts the line in the prompt in Seedance's native `{…}` speech
    syntax (#799 arm E) alongside the reference audio — the pipeline always knows
    the dialogue, so this is the realistic configuration."""
    text = PROMPT if not line_text else f"{PROMPT}; the character speaks: {{{line_text}}}"
    content: list[dict] = [
        {"type": "text", "text": text},
        {"type": "image_url", "image_url": {"url": image_url}, "role": "reference_image"},
    ]
    if arm == "revoice":
        content.append({"type": "audio_url", "audio_url": {"url": audio_url}, "role": "reference_audio"})
    return {
        "model": SEEDANCE_MODEL_FAST,
        "content": content,
        "ratio": "16:9",
        "duration": duration,
        "watermark": False,
        # Control = today's path: a clip made with no knowledge of the line.
        "generate_audio": arm == "revoice",
    }


def cmd_generate(args: argparse.Namespace) -> None:
    from scripts.probe_seedance_reference_audio import (
        download,
        extract_video_url,
        poll,
        submit,
        synthesize,
        upload_to_s3,
    )

    keys = args.lines.split(",") if args.lines else None
    plan = build_plan(args.repeats, args.controls, keys)
    lines = ALL_LINES
    voice_id = VOICES[args.voice]
    print(f"voice={args.voice} line_in_prompt={args.line_in_prompt}")
    print(f"{len(plan)} Seedance generations planned "
          f"({sum(p['arm'] == 'revoice' for p in plan)} re-voiced, "
          f"{sum(p['arm'] == 'control' for p in plan)} control):")
    for p in plan:
        print(f"  {p['label']:<16}{p['arm']:<9}{lines[p['line']].duration}s  {lines[p['line']].text}")

    if args.dry_run:
        print("\nsample payloads:")
        for arm in ("revoice", "control"):
            line = lines[plan[0]["line"]].text if args.line_in_prompt and arm == "revoice" else None
            print(json.dumps(build_payload(arm, args.image, "https://example/line.mp3", 5, line),
                             ensure_ascii=False, indent=2))
        print("\nCRITERIA:", json.dumps(CRITERIA))
        return

    ark_key = args.ark_key or sys.exit("Missing ARK_API_KEY")
    el_key = args.elevenlabs_key or sys.exit("Missing ELEVENLABS_API_KEY")
    if not (args.bucket and args.cloudfront):
        sys.exit("Need --bucket and --cloudfront so Seedance can fetch the mp3")

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")

    # One synth per line, reused by every repeat, so repeat-to-repeat variation is
    # Seedance's. Reuse an earlier run's mp3 when present: ElevenLabs is not
    # deterministic and #799 saw a fresh synth flip the moderation classifier.
    refs: dict[str, dict] = {}
    for key in dict.fromkeys(p["line"] for p in plan):
        local = out / f"ref_{key}_{args.voice}.mp3"
        url_file = out / f"ref_{key}_{args.voice}.url"
        if local.exists() and url_file.exists():
            refs[key] = {"file": str(local), "url": url_file.read_text().strip()}
            print(f"reusing {local.name}")
            continue
        audio = synthesize(lines[key].text, voice_id, el_key)
        local.write_bytes(audio)
        url = upload_to_s3(audio, args.bucket,
                           f"probes/seedance-lipsync-remux/{stamp}_{key}.mp3", args.cloudfront)
        url_file.write_text(url)
        refs[key] = {"file": str(local), "url": url}
        print(f"synthesized {local.name} -> {url}")

    results = []
    for i, p in enumerate(plan, start=1):
        ln = lines[p["line"]]
        print(f"\n=== [{i}/{len(plan)}] {p['label']} ===", flush=True)
        line_text = ln.text if args.line_in_prompt and p["arm"] == "revoice" else None
        payload = build_payload(p["arm"], args.image, refs[ln.key]["url"], ln.duration, line_text)
        entry = {**p, "text": ln.text, "duration": ln.duration, "ref": refs[ln.key],
                 "voice": args.voice, "line_in_prompt": bool(line_text)}
        task_id, error = submit(payload, ark_key)
        if error:
            print(f"  REJECTED: {error}")
            results.append({**entry, "submit_error": error})
            continue
        task, error = poll(task_id, ark_key)
        if error:
            print(f"  FAILED: {error}")
            results.append({**entry, "task_id": task_id, "task_error": error})
            continue
        url = extract_video_url(task)
        if not url:
            results.append({**entry, "task_id": task_id, "task_error": "no video url"})
            continue
        dest = out / f"{p['label']}_{stamp}.mp4"
        download(url, dest)
        print(f"  -> {dest.name}")
        results.append({**entry, "task_id": task_id, "video": str(dest),
                        "total_tokens": task.get("usage", {}).get("total_tokens")})

    summary = out / "summary.json"
    previous = json.loads(summary.read_text(encoding="utf-8")) if summary.exists() else {"runs": []}
    previous["runs"].append({"run": stamp, "image": args.image, "results": results})
    summary.write_text(json.dumps(previous, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nsummary -> {summary}\nnext: check-box, then analyze (both free)")


def parse_box(text: str | None) -> tuple[float, float, float, float] | None:
    if not text:
        return None
    parts = [float(v) for v in text.split(",")]
    if len(parts) != 4 or not all(0 <= v <= 1 for v in parts):
        sys.exit("--mouth-box is x,y,w,h as fractions of the frame, e.g. 0.44,0.52,0.12,0.08")
    return parts[0], parts[1], parts[2], parts[3]


def load_results(out: Path) -> list[dict]:
    summary = out / "summary.json"
    if not summary.exists():
        sys.exit(f"no {summary} — run generate first")
    return [r for run in json.loads(summary.read_text(encoding="utf-8"))["runs"] for r in run["results"]]


def cmd_check_box(args: argparse.Namespace) -> None:
    out = Path(args.out)
    box = parse_box(args.mouth_box) or sys.exit("--mouth-box required")
    video = next((Path(r["video"]) for r in load_results(out) if r.get("video")), None)
    if video is None:
        sys.exit("no downloaded clip in summary.json")
    width, height, _, _ = video_info(video)
    x, y, w, h = crop_px(box, width, height)
    dest = out / "mouth_box.png"
    run_ffmpeg(["-y", "-v", "error", "-i", str(video), "-vf",
                f"drawbox=x={x}:y={y}:w={w}:h={h}:color=red:t=2", "-frames:v", "1", str(dest)])
    print(f"{dest}  ({video.name}, box {x},{y} {w}x{h}px on {width}x{height})")


def cmd_analyze(args: argparse.Namespace) -> None:
    out = Path(args.out)
    box = parse_box(args.mouth_box)
    results = load_results(out)
    remux_dir = out / "remux"
    remux_dir.mkdir(exist_ok=True)
    hop = int(SAMPLE_RATE * HOP_SECONDS)

    refs = {r["line"]: r["ref"]["file"] for r in results}
    ref_samples = {k: decode_audio(Path(v)) for k, v in refs.items()}
    revoiced, controls = [], []

    for r in results:
        if not r.get("video"):
            continue
        video = Path(r["video"])
        eleven = ref_samples[r["line"]]
        row = {"label": r["label"], "arm": r["arm"]}

        if r["arm"] == "control":
            # Today's dialogue_mux.py: line at t=0 on a clip that never heard it.
            muxed = remux_dir / f"{r['label']}_mux.mp4"
            run_ffmpeg(build_remux_args(str(video), r["ref"]["file"], str(muxed), 0.0))
            row["file"] = str(muxed)
            if box:
                mouth, whole, fps = mouth_motion(video, box)
                shipped = decode_audio(muxed)
                apf = audio_per_frame(shipped, fps, len(mouth))
                row["lipsync"] = {"control": lipsync_r(mouth, apf, fps),
                                  "whole_frame": lipsync_r(whole, apf, fps)}
            controls.append(row)
            continue

        seed = decode_audio(video)
        if seed is None:
            row["error"] = "no audio track on re-voiced clip"
            revoiced.append(row)
            continue
        row["pacing"] = pacing(rms_envelope(seed, hop), rms_envelope(eleven, hop))
        if row["pacing"] is None:
            row["error"] = "silent audio"
            revoiced.append(row)
            continue

        muxed = remux_dir / f"{r['label']}_remux.mp4"
        run_ffmpeg(build_remux_args(str(video), r["ref"]["file"], str(muxed), row["pacing"]["shift_s"]))
        row["file"] = str(muxed)

        if box:
            mouth, whole, fps = mouth_motion(video, box)
            n = len(mouth)
            shipped = audio_per_frame(decode_audio(muxed), fps, n)
            other_key = next((k for k in ref_samples if k != r["line"]), None)
            null = None
            if other_key:
                # A different line at t=0 — chance-level correlation for this mouth.
                null = lipsync_r(mouth, audio_per_frame(ref_samples[other_key], fps, n), fps)
            row["lipsync"] = {
                "remux": lipsync_r(mouth, shipped, fps),
                "ceiling": lipsync_r(mouth, audio_per_frame(seed, fps, n), fps),
                "null": null,
                "whole_frame": lipsync_r(whole, shipped, fps),
            }
        revoiced.append(row)

    submits = len(results)
    rejects = sum(1 for r in results if r.get("submit_error") or "sensitive" in str(r.get("task_error", ""))
                  or "copyright" in str(r.get("task_error", "")))
    v = verdict(revoiced, controls, submits, rejects)

    print(f"\n{'clip':<16}{'ratio':<8}{'shift':<8}{'resid':<8}{'drift':<8}{'remux':<7}{'ceil':<7}{'null':<7}{'frame':<7}")
    for row in revoiced:
        pc, ls = row.get("pacing") or {}, row.get("lipsync") or {}
        print(f"{row['label']:<16}{pc.get('span_ratio', '-')!s:<8}{pc.get('shift_s', '-')!s:<8}"
              f"{pc.get('residual_ms', '-')!s:<8}{pc.get('drift_ms', '-')!s:<8}"
              f"{ls.get('remux', '-')!s:<7}{ls.get('ceiling', '-')!s:<7}{ls.get('null', '-')!s:<7}"
              f"{ls.get('whole_frame', '-')!s:<7}{row.get('error', '')}")
    for row in controls:
        ls = row.get("lipsync") or {}
        print(f"{row['label']:<16}{'control':<32}{ls.get('control', '-')!s:<21}{ls.get('whole_frame', '-')!s:<7}")

    print("\nCRITERIA:", json.dumps(CRITERIA))
    print("VERDICT:", json.dumps(v, indent=2))
    if not box:
        print("\nlip-sync not scored — pass --mouth-box (check it first with check-box)")
    print("\n'frame' is whole-frame motion vs the same audio. If it tracks 'remux' closely, "
          "head motion is driving the score. Watch remux/*.mp4 before trusting any number.")

    (out / "analysis.json").write_text(
        json.dumps({"mouth_box": args.mouth_box, "criteria": CRITERIA, "verdict": v,
                    "revoiced": revoiced, "controls": controls}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"analysis -> {out / 'analysis.json'}")


# ---------------------------------------------------------------------------
# Warp: fit the ElevenLabs line onto Seedance's own word timing
# ---------------------------------------------------------------------------
#
# Run 2 showed Seedance saying the right words at its own pace (1.32x span, a
# 0.94s pause where ElevenLabs had 0.42s), so one global shift leaves the last
# word ~0.9s off the lips. Warping keeps Seedance's timing and moves the
# ElevenLabs audio to it: STT both tracks with word timestamps, cut ElevenLabs
# into pieces (per sentence or per word), stretch each piece to the length
# Seedance spoke it in, and place it where Seedance said it. Silence fills gaps.

STT_URL = "https://api.elevenlabs.io/v1/speech-to-text"
PIECE_LEAD_S = 0.04      # start each cut slightly early so onsets are not clipped
PIECE_TAIL_S = 0.08      # and end slightly late so trailing consonants survive
SENTENCE_END = ("?", "!", ".", "…")


def transcribe(path: Path, api_key: str) -> list[dict]:
    """Word-level STT (ElevenLabs scribe_v1). Returns [{text, start, end}] words only."""
    import requests

    with open(path, "rb") as f:
        response = requests.post(
            STT_URL, headers={"xi-api-key": api_key},
            data={"model_id": "scribe_v1", "language_code": "kor",
                  "timestamps_granularity": "word"},
            files={"file": f}, timeout=180,
        )
    if not response.ok:
        raise RuntimeError(f"STT {response.status_code}: {response.text[:300]}")
    return [{"text": w["text"], "start": w["start"], "end": w["end"]}
            for w in response.json().get("words", []) if w.get("type") == "word"]


def _norm(word: str) -> str:
    return "".join(ch for ch in word if ch.isalnum())


def group_words(words: list[dict], level: str) -> list[list[int]]:
    """Index groups: one per word, or one per sentence (split after . ? ! …)."""
    if level == "word":
        return [[i] for i in range(len(words))]
    groups, current = [], []
    for i, w in enumerate(words):
        current.append(i)
        if w["text"].rstrip().endswith(SENTENCE_END):
            groups.append(current)
            current = []
    if current:
        groups.append(current)
    return groups


JOIN_GAP_S = 0.15     # word gaps shorter than this (on both sides) are joined, not split
XFADE_S = 0.010       # crossfade at a join: each side extends half of it and fades


def seamless_segments(ref_words: list[dict], seed_words: list[dict]) -> list[dict]:
    """Word-level warp without the stutter.

    Plain word warp cut every word at STT word edges, which are ±20ms and fall
    inside connected Korean syllables, so it clipped sounds at each of seven seams.
    Here, inside a phrase (gap < JOIN_GAP_S on both tracks) the cut sits at the
    midpoint of the gap, pieces abut with no gap and no overlap, and a short
    crossfade hides the join. Across a real pause the pieces split as before and the
    seam falls in silence.
    """
    if [_norm(w["text"]) for w in ref_words] != [_norm(w["text"]) for w in seed_words]:
        raise ValueError("transcripts differ — Seedance did not say the reference line")
    n = len(ref_words)
    joined = [
        (ref_words[i + 1]["start"] - ref_words[i]["end"]) < JOIN_GAP_S
        and (seed_words[i + 1]["start"] - seed_words[i]["end"]) < JOIN_GAP_S
        for i in range(n - 1)
    ]

    def left_edge(words: list[dict], i: int) -> float:
        if i > 0 and joined[i - 1]:
            return (words[i - 1]["end"] + words[i]["start"]) / 2 - XFADE_S / 2
        prev_end = words[i - 1]["end"] if i > 0 else 0.0
        return words[i]["start"] - min(PIECE_LEAD_S, max(0.0, words[i]["start"] - prev_end))

    def right_edge(words: list[dict], i: int) -> float:
        if i < n - 1 and joined[i]:
            return (words[i]["end"] + words[i + 1]["start"]) / 2 + XFADE_S / 2
        if i == n - 1:
            return words[i]["end"] + PIECE_TAIL_S
        return words[i]["end"] + min(PIECE_TAIL_S, max(0.0, words[i + 1]["start"] - words[i]["end"]))

    segments = []
    for i in range(n):
        ref_start, ref_end = max(0.0, left_edge(ref_words, i)), right_edge(ref_words, i)
        seed_start, seed_end = max(0.0, left_edge(seed_words, i)), right_edge(seed_words, i)
        segments.append({
            "text": ref_words[i]["text"],
            "ref_start": round(ref_start, 3), "ref_end": round(ref_end, 3),
            "seed_start": round(seed_start, 3), "seed_end": round(seed_end, 3),
            "tempo": round((ref_end - ref_start) / (seed_end - seed_start), 4),
            "fade_in": i > 0 and joined[i - 1],
            "fade_out": i < n - 1 and joined[i],
        })
    return segments


def warp_segments(ref_words: list[dict], seed_words: list[dict], level: str) -> list[dict]:
    """Pair each ElevenLabs piece with the span Seedance said it in.

    Both transcripts must contain the same words in the same order — a mismatch
    means Seedance did not say our line, and there is nothing to align to.
    """
    if [_norm(w["text"]) for w in ref_words] != [_norm(w["text"]) for w in seed_words]:
        raise ValueError("transcripts differ — Seedance did not say the reference line")
    segments = []
    groups = group_words(ref_words, level)
    for g, idx in enumerate(groups):
        first, last = idx[0], idx[-1]
        prev_end = ref_words[first - 1]["end"] if first > 0 else 0.0
        next_start = ref_words[last + 1]["start"] if last + 1 < len(ref_words) else None
        lead = min(PIECE_LEAD_S, max(0.0, ref_words[first]["start"] - prev_end))
        tail = PIECE_TAIL_S if next_start is None else min(PIECE_TAIL_S, max(0.0, next_start - ref_words[last]["end"]))
        ref_start, ref_end = ref_words[first]["start"] - lead, ref_words[last]["end"] + tail
        seed_start, seed_end = seed_words[first]["start"] - lead, seed_words[last]["end"] + tail
        ref_len, seed_len = ref_end - ref_start, seed_end - seed_start
        segments.append({
            "text": " ".join(ref_words[i]["text"] for i in idx),
            "ref_start": round(ref_start, 3), "ref_end": round(ref_end, 3),
            "seed_start": round(max(0.0, seed_start), 3), "seed_end": round(seed_end, 3),
            # atempo > 1 speeds up, < 1 slows down: output length = input / tempo.
            "tempo": round(ref_len / seed_len, 4) if seed_len > 0 else 1.0,
        })
    return segments


def build_warp_args(audio: str, out_wav: str, segments: list[dict], duration_s: float) -> list[str]:
    """Render the warped line to a plain WAV: trim + stretch + place every piece, sum.

    Audio-only on purpose. Doing this in the same pass as the video mux wrote an
    mp4 whose audio start_time was garbage (2e14 s, negative duration) — players
    stalled the picture while the line played. A WAV has no timestamps to corrupt;
    `build_remux_args(..., 0.0)` then muxes it exactly like the plain remux.
    """
    chains, labels = [], []
    for i, s in enumerate(segments):
        tempo = min(max(s["tempo"], 0.5), 2.0)  # atempo's comfortable single-stage range
        delay = round(s["seed_start"] * 1000)
        fades = ""
        if s.get("fade_in"):
            fades += f",afade=t=in:st=0:d={XFADE_S}"
        if s.get("fade_out"):
            out_len = (s["ref_end"] - s["ref_start"]) / tempo
            fades += f",afade=t=out:st={max(0.0, out_len - XFADE_S):.4f}:d={XFADE_S}"
        chains.append(
            f"[0:a]atrim=start={s['ref_start']:.3f}:end={s['ref_end']:.3f},asetpts=PTS-STARTPTS,"
            f"atempo={tempo:.4f}{fades},adelay={delay}:all=1[p{i}]"
        )
        labels.append(f"[p{i}]")
    # Silent bed from t=0 for the clip's full length. Without it amix starts its
    # output at the FIRST piece's delay, and the timestamp reset below pulled every
    # word 0.54s early (measured on run 2).
    bed = f"anullsrc=r=44100:cl=mono,atrim=end={duration_s:.3f}[bed]"
    mix = (f"[bed]{''.join(labels)}amix=inputs={len(segments) + 1}:normalize=0:duration=first,"
           f"atrim=end={duration_s:.3f},asetpts=N/SR/TB[a]")
    return [
        "-y", "-v", "error",
        "-i", audio,
        "-filter_complex", ";".join([bed, *chains, mix]),
        "-map", "[a]", "-c:a", "pcm_s16le",
        out_wav,
    ]


def check_audio_stream(path: Path) -> str | None:
    """None if the audio track starts at ~0 and runs the clip's length. STT on an
    extracted WAV cannot see broken timestamps (it ignores them), so check directly."""
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a:0",
         "-show_entries", "stream=start_time,duration", "-of", "json", str(path)],
        capture_output=True, text=True, check=True,
    )
    streams = json.loads(proc.stdout).get("streams", [])
    if not streams:
        return "no audio stream"
    start, duration = float(streams[0].get("start_time", 0)), float(streams[0].get("duration", 0))
    video_duration = video_info(path)[3]
    if abs(start) > 0.05 or abs(duration - video_duration) > 0.15:
        return f"audio start_time={start} duration={duration} (video {video_duration:.3f}s)"
    return None


def cmd_warp(args: argparse.Namespace) -> None:
    out = Path(args.out)
    api_key = args.elevenlabs_key or sys.exit("Missing ELEVENLABS_API_KEY")
    remux_dir = out / "remux"
    remux_dir.mkdir(exist_ok=True)
    report = []

    for r in load_results(out):
        if r.get("arm") != "revoice" or not r.get("video"):
            continue
        video, ref = Path(r["video"]), Path(r["ref"]["file"])
        cache = out / f"{r['label']}_transcripts.json"
        if cache.exists():
            tx = json.loads(cache.read_text(encoding="utf-8"))
        else:
            seed_wav = out / f"{r['label']}_seed.wav"
            run_ffmpeg(["-y", "-v", "error", "-i", str(video), "-vn", "-ac", "1", "-ar", "16000", str(seed_wav)])
            tx = {"ref": transcribe(ref, api_key), "seed": transcribe(seed_wav, api_key)}
            cache.write_text(json.dumps(tx, ensure_ascii=False, indent=2), encoding="utf-8")

        print(f"\n=== {r['label']} ===")
        try:
            levels = {lvl: warp_segments(tx["ref"], tx["seed"], lvl) for lvl in ("sentence", "word")}
            levels["seamless"] = seamless_segments(tx["ref"], tx["seed"])
        except ValueError as exc:
            print(f"  skipped: {exc}")
            report.append({"label": r["label"], "error": str(exc)})
            continue

        entry = {"label": r["label"], "levels": {}}
        for level, segments in levels.items():
            dest = remux_dir / f"{r['label']}_warp_{level}.mp4"
            warped_wav = out / f"{r['label']}_warp_{level}_line.wav"
            run_ffmpeg(build_warp_args(str(ref), str(warped_wav), segments, video_info(video)[3]))
            run_ffmpeg(build_remux_args(str(video), str(warped_wav), str(dest), 0.0))
            stream_problem = check_audio_stream(dest)
            if stream_problem:
                raise RuntimeError(f"{dest.name}: {stream_problem}")
            print(f"  {level}: {dest}")
            for s in segments:
                print(f"    {s['seed_start']:5.2f}s  tempo {s['tempo']:.2f}  {s['text']}")

            # Check what ships: transcribe the warped output and compare each word's
            # start with when Seedance's mouth said it.
            check_wav = out / f"{r['label']}_warp_{level}.wav"
            run_ffmpeg(["-y", "-v", "error", "-i", str(dest), "-vn", "-ac", "1", "-ar", "16000", str(check_wav)])
            shipped = transcribe(check_wav, api_key)
            errors = None
            # Compare by position when the count matches — STT mishears the odd
            # syllable (감히 -> 감이) on re-encoded audio, which is not a timing fault.
            if len(shipped) == len(tx["seed"]):
                errors = [round((a["start"] - b["start"]) * 1000) for a, b in zip(shipped, tx["seed"], strict=True)]
                misheard = [a["text"] for a, b in zip(shipped, tx["seed"], strict=True)
                            if _norm(a["text"]) != _norm(b["text"])]
                print(f"    word-start error vs Seedance (ms): {errors}  "
                      f"max |err| {max(abs(e) for e in errors)}ms"
                      + (f"  (STT heard differently: {misheard})" if misheard else ""))
            else:
                print(f"    warped transcript differs: {' '.join(w['text'] for w in shipped)}")
            entry["levels"][level] = {"file": str(dest), "segments": segments,
                                      "word_start_error_ms": errors}
        report.append(entry)

    (out / "warp.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nwarp -> {out / 'warp.json'}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)

    gen = sub.add_parser("generate", help="paid: synth + Seedance + download")
    gen.add_argument("--image", required=True, help="public reference frame URL")
    gen.add_argument("--bucket")
    gen.add_argument("--cloudfront")
    gen.add_argument("--repeats", type=int, default=3)
    gen.add_argument("--controls", type=int, default=1, help="plain clips per line (today's path)")
    gen.add_argument("--lines", help=f"subset of {','.join(ALL_LINES)}")
    gen.add_argument("--voice", choices=sorted(VOICES), default="josh")
    gen.add_argument("--line-in-prompt", action="store_true",
                     help="also put the line in the prompt as {…} (re-voiced arm only)")
    gen.add_argument("--ark-key", default=os.environ.get("ARK_API_KEY", ""))
    gen.add_argument("--elevenlabs-key", default=os.environ.get("ELEVENLABS_API_KEY", ""))
    gen.add_argument("--dry-run", action="store_true")

    box = sub.add_parser("check-box", help="free: draw --mouth-box on a frame")
    box.add_argument("--mouth-box", required=True)

    ana = sub.add_parser("analyze", help="free: remux + score")
    ana.add_argument("--mouth-box")

    warp = sub.add_parser("warp", help="cheap (STT only): fit ElevenLabs onto Seedance's word timing")
    warp.add_argument("--elevenlabs-key", default=os.environ.get("ELEVENLABS_API_KEY", ""))

    for p in (gen, box, ana, warp):
        p.add_argument("--out", default="./seedance_lipsync_remux")

    args = parser.parse_args()
    {"generate": cmd_generate, "check-box": cmd_check_box, "analyze": cmd_analyze,
     "warp": cmd_warp}[args.cmd](args)


if __name__ == "__main__":
    main()

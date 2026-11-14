"""Pure helpers for lip-synced dialogue (#1009): fit an ElevenLabs line onto Seedance's mouth.

No I/O, no genai, no credits. Ported from `scripts/probe_seedance_lipsync_remux.py`, whose
2026-11-05 runs chose the seamless warp (sentence level failed 1/3 at 120ms, word level
stuttered, seamless was <=60ms and clean).

Word dicts are `{"text", "start", "end"}` (seconds), as returned by speech-to-text.
"""

from __future__ import annotations

from typing import Any

# --- thresholds (config overrides these at the call site) --------------------------------
STRETCH_MIN = 0.70
STRETCH_MAX = 1.35
# Sync limit per word, asymmetric like human perception (ITU-R BT.1359 detectability:
# audio ~45ms early, ~125ms late). Error = shipped start - Seedance start; > 0 is late.
# 80ms symmetric failed a clip PD heard as in sync (+100ms late on the first word, #1009).
MAX_AUDIO_EARLY_MS = 45
MAX_AUDIO_LATE_MS = 125
WORD_CER_MAX = 0.15
STREAM_START_MAX_S = 0.05
STREAM_DURATION_TOLERANCE_S = 0.15

# --- warp geometry -----------------------------------------------------------------------
PIECE_LEAD_S = 0.04   # start each cut slightly early so onsets are not clipped
# Lead before the line's first word and after a pause. STT marks a word that follows silence
# ~100-150ms after its audible onset, so a 40ms lead cut off the start of S02_SH05's first
# word (#1009). Taken in silence, equal on both tracks, never into the previous piece's tail.
PAUSE_LEAD_S = 0.20
PIECE_TAIL_S = 0.08   # end slightly late so trailing consonants survive
JOIN_GAP_S = 0.15     # word gaps shorter than this (on both tracks) are joined, not split
XFADE_S = 0.010       # crossfade at a join

# --- failure reasons (the `lipsync_attempts[].reason` vocabulary) ------------------------
WRONG_LINE = "wrong_line"
STRETCH_OUT_OF_RANGE = "stretch_out_of_range"
SYNC_OVER_LIMIT = "sync_over_80ms"  # stored code kept for old clip docs; the limit is no longer 80ms
STREAM_TIMESTAMPS = "stream_timestamps"


def _norm(text: str) -> str:
    return "".join(ch for ch in text if ch.isalnum())


def _edit_distance(a: str, b: str) -> int:
    if not a:
        return len(b)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        cur = [i]
        for j, cb in enumerate(b, start=1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


# ---------------------------------------------------------------------------
# D7: did Seedance say the line?
# ---------------------------------------------------------------------------

def _hangul_syllables(text: str) -> int:
    return sum(1 for ch in text if "가" <= ch <= "힣")


def same_length(spoken_text: str, seed_words: list[dict], syllables: bool = False) -> bool:
    """Whether STT heard as much as was written. Whitespace words, or (audit P1.5, VOX-07) for a
    Korean line Hangul syllables: STT splits Korean into words its own way, so ordinary lines failed."""
    if syllables and _hangul_syllables(spoken_text):
        want = _hangul_syllables(spoken_text)
        heard = _hangul_syllables("".join(w["text"] for w in seed_words))
        return abs(want - heard) <= max(1, round(0.1 * want))
    return len(spoken_text.split()) == len(seed_words)


def word_check(
    spoken_text: str, seed_words: list[dict], cer_max: float = WORD_CER_MAX, *, same_count: bool = True,
    syllables: bool = False,
) -> tuple[bool, float]:
    """Same word count and character error rate <= `cer_max` (punctuation/spacing removed).

    STT mishears the odd syllable (`감히` -> `감이`), so an exact match would regenerate
    good clips. Returns (ok, cer).

    Audio V4: with forced alignment the timing comes from the known text, so STT only has to
    show the right words: ``same_count=False`` checks the character error rate alone.
    """
    expected = _norm(spoken_text)
    heard = _norm("".join(w["text"] for w in seed_words))
    if not expected:
        return False, 1.0
    cer = _edit_distance(expected, heard) / len(expected)
    counted = not same_count or same_length(spoken_text, seed_words, syllables)
    return (counted and cer <= cer_max), round(cer, 4)


# ---------------------------------------------------------------------------
# D8: seamless warp
# ---------------------------------------------------------------------------

def seamless_segments(ref_words: list[dict], seed_words: list[dict]) -> list[dict]:
    """Pair each reference (ElevenLabs) word with the span Seedance said it in.

    Inside a phrase (gap < JOIN_GAP_S on both tracks) the cut sits at the midpoint of the
    gap, pieces abut, and a short crossfade hides the join. Across a real pause the pieces
    split and the seam falls in silence. Word counts must match; the text may differ by an
    STT mishearing, which `word_check` already judged.
    """
    if len(ref_words) != len(seed_words) or not ref_words:
        raise ValueError("word counts differ — Seedance did not say the reference line")
    n = len(ref_words)
    joined = [
        (ref_words[i + 1]["start"] - ref_words[i]["end"]) < JOIN_GAP_S
        and (seed_words[i + 1]["start"] - seed_words[i]["end"]) < JOIN_GAP_S
        for i in range(n - 1)
    ]

    def silence_before(words: list[dict], i: int) -> float:
        """Room before word i that the previous piece's tail does not use."""
        if i == 0:
            return words[0]["start"]
        gap = max(0.0, words[i]["start"] - words[i - 1]["end"])
        return max(0.0, gap - min(PIECE_TAIL_S, gap))

    def left_edge(words: list[dict], i: int) -> float:
        if i > 0 and joined[i - 1]:
            return (words[i - 1]["end"] + words[i]["start"]) / 2 - XFADE_S / 2
        prev_end = words[i - 1]["end"] if i > 0 else 0.0
        short = min(PIECE_LEAD_S, max(0.0, words[i]["start"] - prev_end))
        # Same lead on both tracks keeps the word's offset inside the piece consistent.
        long = min(PAUSE_LEAD_S, silence_before(ref_words, i), silence_before(seed_words, i))
        return words[i]["start"] - max(short, long)

    def right_edge(words: list[dict], i: int) -> float:
        if i < n - 1 and joined[i]:
            return (words[i]["end"] + words[i + 1]["start"]) / 2 + XFADE_S / 2
        if i == n - 1:
            return words[i]["end"] + PIECE_TAIL_S
        return words[i]["end"] + min(
            PIECE_TAIL_S, max(0.0, words[i + 1]["start"] - words[i]["end"])
        )

    segments = []
    for i in range(n):
        ref_start, ref_end = max(0.0, left_edge(ref_words, i)), right_edge(ref_words, i)
        seed_start, seed_end = max(0.0, left_edge(seed_words, i)), right_edge(seed_words, i)
        seed_len = seed_end - seed_start
        segments.append({
            "text": ref_words[i]["text"],
            "ref_start": round(ref_start, 3), "ref_end": round(ref_end, 3),
            "seed_start": round(seed_start, 3), "seed_end": round(seed_end, 3),
            # atempo > 1 speeds up, < 1 slows down: output length = input / tempo.
            "tempo": round((ref_end - ref_start) / seed_len, 4) if seed_len > 0 else 1.0,
            "fade_in": i > 0 and joined[i - 1],
            "fade_out": i < n - 1 and joined[i],
        })
    return segments


def build_warp_args(audio: str, out_wav: str, segments: list[dict], duration_s: float) -> list[str]:
    """Render the warped line to a plain WAV: trim + stretch + place every piece, sum.

    Audio-only on purpose. Doing this in the same pass as the video mux wrote an mp4 whose
    audio start_time was garbage (2e14 s, negative duration). A WAV has no timestamps to
    corrupt; `build_swap_args` then muxes it with the video copied.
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
    # Silent bed from t=0 for the clip's full length. Without it amix starts its output at
    # the FIRST piece's delay and the timestamp reset pulled every word 0.54s early.
    bed = f"anullsrc=r=44100:cl=mono,atrim=end={duration_s:.3f}[bed]"
    mix = (
        f"[bed]{''.join(labels)}amix=inputs={len(segments) + 1}:normalize=0:duration=first,"
        f"atrim=end={duration_s:.3f},asetpts=N/SR/TB[a]"
    )
    return [
        "-y", "-v", "error",
        "-i", audio,
        "-filter_complex", ";".join([bed, *chains, mix]),
        "-map", "[a]", "-c:a", "pcm_s16le",
        out_wav,
    ]


def build_swap_args(video: str, wav: str, out: str) -> list[str]:
    """Replace the clip's audio with the warped WAV; video stream copied untouched.

    Same pinning as `dialogue_mux.build_mux_args`: video from input 0, audio from input 1,
    `apad` + `-shortest` keep the clip's own length.
    """
    return [
        "-y", "-v", "error",
        "-i", video, "-i", wav,
        "-map", "0:v:0", "-map", "1:a:0",
        "-c:v", "copy", "-c:a", "aac",
        "-af", "apad",
        "-shortest", "-movflags", "+faststart",
        out,
    ]


# ---------------------------------------------------------------------------
# D10: checks on what ships
# ---------------------------------------------------------------------------

def stream_problem(
    start_time: float | None, duration: float | None, video_duration: float
) -> str | None:
    """None if the audio track starts at ~0 and runs the clip's length.

    STT on an extracted WAV cannot see broken timestamps, so the stream is checked directly.
    `None` start/duration means no audio stream.
    """
    if start_time is None or duration is None:
        return "no audio stream"
    if (
        abs(start_time) > STREAM_START_MAX_S
        or abs(duration - video_duration) > STREAM_DURATION_TOLERANCE_S
    ):
        return f"audio start_time={start_time} duration={duration} (video {video_duration:.3f}s)"
    return None


def evaluate(
    segments: list[dict],
    shipped_words: list[dict],
    seed_words: list[dict],
    stream: dict[str, Any] | None,
    *,
    stretch_min: float = STRETCH_MIN,
    stretch_max: float = STRETCH_MAX,
    max_audio_early_ms: float = MAX_AUDIO_EARLY_MS,
    max_audio_late_ms: float = MAX_AUDIO_LATE_MS,
) -> list[str]:
    """Failure reasons for one attempt; empty means pass.

    `stream` is `{"start_time", "duration", "video_duration"}` from ffprobe, or None.
    Word starts are compared by position — STT mishears syllables on re-encoded audio,
    which is not a timing fault — so a differing word count means the timing is unverifiable.
    """
    reasons: list[str] = []
    if any(not (stretch_min <= s["tempo"] <= stretch_max) for s in segments):
        reasons.append(STRETCH_OUT_OF_RANGE)

    if len(shipped_words) != len(seed_words) or not seed_words:
        reasons.append(SYNC_OVER_LIMIT)
    else:
        errors = [
            round((a["start"] - b["start"]) * 1000)
            for a, b in zip(shipped_words, seed_words, strict=True)
        ]
        if max(errors) > max_audio_late_ms or -min(errors) > max_audio_early_ms:
            reasons.append(SYNC_OVER_LIMIT)

    if stream is None or stream_problem(
        stream.get("start_time"), stream.get("duration"), stream.get("video_duration", 0.0)
    ):
        reasons.append(STREAM_TIMESTAMPS)
    return reasons


def word_errors_ms(shipped_words: list[dict], seed_words: list[dict]) -> list[int] | None:
    """Per-word start error for the report; None when the counts differ."""
    if len(shipped_words) != len(seed_words):
        return None
    return [
        round((a["start"] - b["start"]) * 1000)
        for a, b in zip(shipped_words, seed_words, strict=True)
    ]


# ---------------------------------------------------------------------------
# D6: delivery tag
# ---------------------------------------------------------------------------

# Code constant, not a prompt. Used for the Korean-vs-English tag arm (spec §7): eleven_v3
# may read Korean bracket text aloud, in which case the mapped English tag is the fallback.
EMOTION_TAGS_EN: dict[str, str] = {
    "울먹이며": "tearful",
    "울면서": "tearful",
    "화난": "angry",
    "화내며": "angry",
    "분노하며": "angry",
    "속삭이며": "whispering",
    "웃으며": "laughing",
    "차갑게": "cold",
    "떨리는 목소리로": "trembling",
    "소리치며": "shouting",
    "한숨 쉬며": "sighing",
    "담담하게": "calm",
    "놀라며": "surprised",
    "슬프게": "sad",
    "기쁘게": "happy",
}


def _bracket(tag: str) -> str:
    inner = tag.strip().strip("[]()").strip()
    inner = inner.replace("[", "").replace("]", "")
    return f"[{inner}]" if inner else ""


def delivery_tag(
    override: str | None, parsed_emotion: str | None, *, english: bool = False
) -> str:
    """PD override if set, else the parsed emotion, else "" (an empty tag is valid).

    Returned in brackets (`[angry]`). With `english=True` a known Korean emotion is mapped
    through `EMOTION_TAGS_EN`; unknown ones pass through as written.
    """
    source = (override or "").strip() or (parsed_emotion or "").strip()
    if not source:
        return ""
    bare = source.strip("[]() ").strip()
    if english:
        bare = EMOTION_TAGS_EN.get(bare, bare)
    return _bracket(bare)


def tagged_line(tag: str, text: str) -> str:
    return f"{tag} {text}".strip() if tag else text


# ---------------------------------------------------------------------------
# R20: measured dialogue timing
# ---------------------------------------------------------------------------

def beat_timing(beats: list[dict], words: list[dict]) -> list[dict]:
    """Assign shipped word times to dialogue beats, in order.

    `beats` is `[{"id", "text"}]`. When the whitespace word count of all beats equals the
    transcript's, words are split by count; otherwise by cumulative character share.
    Returns `[{"beatId", "startSec", "endSec"}]`, empty when there are no words or beats.
    """
    if not beats or not words:
        return []
    counts = [len(b["text"].split()) for b in beats]
    if sum(counts) != len(words):
        lengths = [max(1, len(_norm(b["text"]))) for b in beats]
        total = sum(lengths)
        counts, used, acc = [], 0, 0
        for i, length in enumerate(lengths):
            acc += length
            upto = len(words) if i == len(lengths) - 1 else round(acc / total * len(words))
            counts.append(max(0, upto - used))
            used += counts[-1]
    out, pos = [], 0
    for beat, count in zip(beats, counts, strict=True):
        chunk = words[pos: pos + count]
        pos += count
        if chunk:
            out.append({
                "beatId": beat["id"],
                "startSec": round(chunk[0]["start"], 3),
                "endSec": round(chunk[-1]["end"], 3),
            })
    return out


# ---------------------------------------------------------------------------
# R4: the line in the Seedance prompt
# ---------------------------------------------------------------------------

def speak_prompt(prompt: str, spoken_text: str) -> str:
    """Append the spoken line to the prompt Seedance receives. A code constant, not an LLM prompt."""
    return f"{prompt}; the character speaks: {{{spoken_text}}}"

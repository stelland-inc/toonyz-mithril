"""RC3 native audio: pure logic (#1041 D2, D3, D5, D6, D7).

Seedance makes the clip's dialogue and effects in the render itself. This module holds the
parts with no provider, Firestore, S3, ffmpeg or credit call: which path a shot takes, the exact
check on what Seedance said, and the code-constant prompt strings.
"""

from __future__ import annotations

from typing import Any

from app.core.lipsync_warp import _edit_distance, _norm

# Paths (D2).
PATH_EFFECTS = "effects"   # no spoken line: Seedance's effects, no speech allowed
PATH_SINGLE = "single"     # one known speaker
PATH_MULTI = "multi"       # 2..MAX_NATIVE_SPEAKERS known speakers
PATH_TODAY = "today"       # a narrator line, or too many speakers: today's path unchanged

# Seedance takes at most 3 audio references (third-party doc claim, #1041 fact 3).
MAX_NATIVE_SPEAKERS = 3

# `Rc3Clip.audioSource` / `nativeReason` vocabulary (D10).
SOURCE_NATIVE = "native"
SOURCE_WARP = "warp"
SOURCE_MUX = "mux"
SOURCE_SILENT = "silent"
REASON_CHECK_FAILED = "check_failed"
REASON_INVENTED_SPEECH = "invented_speech"
REASON_REFUSED = "refused"

# D6: appended to every native prompt. No `audio_intent`; music belongs to task 2b.
SOUND_SUFFIX = (
    "Sound: natural sound effects and ambience of the scene; no music; "
    "no speech other than the lines above."
)
SOUND_SUFFIX_NO_LINE = "Sound: natural sound effects and ambience of the scene; no music; no speech."


def route(found: dict[str, Any]) -> str:
    """Which native path a shot takes, from `rc3_dialogue.shot_lines` (D2, R4)."""
    lines = found.get("lines") or []
    if not lines:
        return PATH_EFFECTS
    if any(not line.get("speaker") for line in lines):
        return PATH_TODAY  # narrator is off screen; a native render would voice a character
    count = len(speaker_groups(lines))
    if count == 1:
        return PATH_SINGLE
    if count <= MAX_NATIVE_SPEAKERS:
        return PATH_MULTI
    return PATH_TODAY


def speaker_groups(lines: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Lines per speaker, speakers in order of first line, lines in script order (D5)."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for line in lines:
        groups.setdefault(line["speaker"], []).append(line)
    return groups


def heard_text(words: list[dict]) -> str:
    return " ".join(str(w.get("text", "")) for w in words)


def exact_check(texts: list[str], words: list[dict]) -> tuple[bool, float, str]:
    """D3: the clip's transcript equals the script lines joined in order. CER must be 0.

    Compared on `lipsync_warp._norm` text (spaces and punctuation dropped) and the word count.
    Returns (ok, cer, heard). `cer` is reported for the log; ok needs exact equality.
    """
    expected = _norm("".join(texts))
    heard = _norm("".join(str(w.get("text", "")) for w in words))
    if not expected:
        return False, 1.0, heard_text(words)
    cer = _cer(expected, heard)
    same_count = sum(len(t.split()) for t in texts) == len(words)
    return (expected == heard and same_count), round(cer, 4), heard_text(words)


def _cer(expected: str, heard: str) -> float:
    return _edit_distance(expected, heard) / len(expected)


def heard_speech(words: list[dict]) -> bool:
    """D7: did STT hear any word at all?"""
    return any(_norm(str(w.get("text", ""))) for w in words)


def with_sound_suffix(prompt: str, *, has_line: bool) -> str:
    return f"{prompt}; {SOUND_SUFFIX if has_line else SOUND_SUFFIX_NO_LINE}"


def speak_lines_prompt(prompt: str, lines: list[dict[str, Any]]) -> str:
    """D5: the prompt names every line in order with its speaker. A code constant."""
    spoken = "; ".join(f"{line['speaker']} says: {{{line['text']}}}" for line in lines)
    return f"{prompt}; in order, {spoken}"


def audio_roster(speakers: list[str]) -> str:
    """D5: one `Audio N` line per reference, in speaker order."""
    return " ".join(f"Audio {i}: {name} (voice)." for i, name in enumerate(speakers, start=1))


# D5: a speaker's reference is their v2 lines in script order, this far apart, at least this long.
REFERENCE_GAP_S = 0.3
REFERENCE_MIN_S = 1.8
REFERENCE_PAD_S = 2.0


def join_reference_args(paths: list[str], out_path: str) -> list[str]:
    """ffmpeg args joining one speaker's v2 lines, `REFERENCE_GAP_S` apart, padded past 1.8 s."""
    args = ["-y", "-v", "error"]
    for path in paths:
        args += ["-i", path]
    gapped = [f"[{i}:a]apad=pad_dur={REFERENCE_GAP_S}[g{i}]" for i in range(len(paths) - 1)]
    labels = [f"[g{i}]" for i in range(len(paths) - 1)] + [f"[{len(paths) - 1}:a]"]
    chain = ";".join(
        gapped + [f"{''.join(labels)}concat=n={len(paths)}:v=0:a=1,apad=whole_dur={REFERENCE_PAD_S}[out]"]
    )
    return args + ["-filter_complex", chain, "-map", "[out]", out_path]


def speaker_label(names: dict[str, str], speaker: str, index: int) -> str:
    """The name Seedance reads for a speaker; never an ID (`Speaker N` when none is known)."""
    return (names.get(speaker) or "").strip() or f"Speaker {index}"

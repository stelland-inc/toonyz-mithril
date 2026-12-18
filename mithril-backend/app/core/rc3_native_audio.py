"""RC3 native audio: pure logic (#1041).

Seedance makes the clip's dialogue and effects in the render itself, and what it makes ships as
is. This module holds the parts with no provider, Firestore, S3, ffmpeg or credit call: the
code-constant prompt strings and the per-speaker reference naming.
"""

from __future__ import annotations

from typing import Any

from app.core.rc3_dialogue import MOUTH, NARRATION, OFF_SCREEN

# Seedance takes at most 3 audio references (third-party doc claim, #1041).
MAX_REFERENCES = 3

# `Rc3Clip.audioSource` / `nativeReason` vocabulary.
SOURCE_NATIVE = "native"
REASON_REFUSED = "refused"   # the voice references were refused; re-rendered without them

NARRATOR_LABEL = "Narrator"

# Appended to every native prompt. No `audio_intent`; music belongs to task 2b.
SOUND_SUFFIX = (
    "Sound: natural sound effects and ambience of the scene; no music; "
    "no speech other than the lines above."
)
SOUND_SUFFIX_NO_LINE = "Sound: natural sound effects and ambience of the scene; no music; no speech."


def speaker_groups(lines: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Lines per known speaker, speakers in order of first line, lines in script order."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for line in lines:
        if line.get("speaker"):
            groups.setdefault(line["speaker"], []).append(line)
    return groups


def speaker_label(names: dict[str, str], speaker: str, index: int) -> str:
    """The name Seedance reads for a speaker; never an ID (`Speaker N` when none is known)."""
    return (names.get(speaker) or "").strip() or f"Speaker {index}"


def label_map(lines: list[dict[str, Any]], names: dict[str, str]) -> dict[str | None, str]:
    """Speaker ID -> the name sent to Seedance; a line with no known speaker is the narrator."""
    labels: dict[str | None, str] = {None: NARRATOR_LABEL}
    for index, speaker in enumerate(speaker_groups(lines), start=1):
        labels[speaker] = speaker_label(names, speaker, index)
    return labels


def with_sound_suffix(prompt: str, *, has_line: bool) -> str:
    return f"{prompt}; {SOUND_SUFFIX if has_line else SOUND_SUFFIX_NO_LINE}"


def _sourced_line(name: str, text: str, source: str) -> str:
    """One line with whose mouth, if any, moves for it."""
    if source == NARRATION:
        return f"{name} in voice-over, heard only, nobody's mouth moves: {{{text}}}"
    if source == OFF_SCREEN:
        return f"{name}, not visible, says: {{{text}}}, nobody in the picture speaks it"
    return f"{name} says: {{{text}}}, only {name}'s mouth moves"


def speak_lines_prompt(prompt: str, lines: list[dict[str, Any]], labels: dict[str | None, str],
                       sources: dict[str, str] | None = None) -> str:
    """The prompt names every line in order with its speaker. A code constant. ``sources``
    (``rc3_dialogue.line_sources``, rc4_native_line_wording_enabled): and whose mouth moves for it."""
    parts = []
    for line in lines:
        name = labels.get(line.get("speaker") or None, NARRATOR_LABEL)
        if sources is None:
            parts.append(f"{name} says: {{{line['text']}}}")
        else:
            source = NARRATION if not line.get("speaker") else sources.get(line.get("beat_id"), MOUTH)
            parts.append(_sourced_line(name, line["text"], source))
    return f"{prompt}; in order, {'; '.join(parts)}"


def audio_roster(names: list[str]) -> str:
    """One `Audio N` line per voice reference, in order."""
    return " ".join(f"Audio {i}: {name} (voice)." for i, name in enumerate(names, start=1))


def native_prompt(
    prompt: str,
    lines: list[dict[str, Any]],
    labels: dict[str | None, str],
    reference_names: list[str],
    sources: dict[str, str] | None = None,
) -> str:
    """The prompt Seedance gets: the scene, every line with its speaker, the voice roster, sound."""
    if not lines:
        return with_sound_suffix(prompt, has_line=False)
    text = speak_lines_prompt(prompt, lines, labels, sources)
    if reference_names:
        text = f"{text}; {audio_roster(reference_names)}"
    return with_sound_suffix(text, has_line=True)


# A speaker's reference is their v2 lines in script order, this far apart, at least this long.
REFERENCE_GAP_S = 0.3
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

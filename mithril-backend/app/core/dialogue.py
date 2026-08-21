"""Parse storyboard dialogue lines into speaker, emotion, and spoken text.

Storyboard dialogue is authored with the speaker and an acting note inline, and
the format is not consistent across projects. Observed shapes:

    SPEAKER: [emotion] text
    SPEAKER: text
    [SPEAKER][emotion] text
    SPEAKER [emotion]: text
    내레이션(아렐): text
    SPEAKER[emotion](text)
    text

All of it used to be sent to ElevenLabs verbatim, so the voice read the speaker
id and the emotion marker out loud as part of the line. Only the spoken text
should reach TTS; the speaker and emotion are metadata.
"""

import re
from dataclasses import dataclass

# A leading "[...]" group, e.g. "[C_LEON_TEEN]" or "[속삭이며]".
_LEADING_BRACKET = re.compile(r"^\s*\[([^\]]*)\]\s*")

# A speaker prefix terminated by a colon: "YOONBOHAE_LEVEL1:", "윤보해 [울먹이며]:",
# "내레이션(아렐):". Kept short and punctuation-free so ordinary dialogue that
# merely contains a colon is not mistaken for a speaker label.
_SPEAKER_COLON = re.compile(r"^\s*([^:\n]{1,40}):\s*")

# A speaker id with no colon, optionally followed by bracket/paren groups:
# "C_YI_HYUN_INJURED[아픔](으... 큭, 컥!)". Requires the id to look like an id —
# uppercase letters, digits, underscores — so prose is never consumed.
_SPEAKER_ID = re.compile(r"^\s*([A-Z][A-Z0-9_]{2,})\s*(?=[\[(])")

# Sentence punctuation that disqualifies a colon prefix from being a speaker.
_SENTENCE_PUNCT = re.compile(r"[.!?…。！？]")

# A speaker id looks like C_LEON_TEEN / YOONBOHAE_LEVEL1; an emotion does not.
_ID_LIKE = re.compile(r"^[A-Z][A-Z0-9_]*$")


@dataclass(frozen=True)
class ParsedDialogue:
    """One dialogue line split into its parts."""

    text: str          # what should actually be spoken
    speaker: str | None
    emotion: str | None


def _has_speech(text: str) -> bool:
    """True when text still holds something pronounceable, not just punctuation."""
    return bool(re.search(r"\w", text, re.UNICODE))


def _classify(tag: str, speaker: str | None, emotion: str | None):
    """Route a bracket tag to speaker or emotion, first one wins."""
    tag = tag.strip()
    if not tag:
        return speaker, emotion
    if _ID_LIKE.match(tag) and speaker is None:
        return tag, emotion
    if emotion is None:
        return speaker, tag
    return speaker, emotion


def _unwrap_parens(text: str) -> str:
    """Unwrap "(spoken text)" when the parens enclose the whole line."""
    if not (text.startswith("(") and text.endswith(")")):
        return text
    depth = 0
    for i, ch in enumerate(text):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0 and i != len(text) - 1:
                return text  # closes early — not a single wrapping pair
    return text[1:-1].strip() if depth == 0 else text


def parse_dialogue(raw: str) -> ParsedDialogue:
    """Split a raw storyboard dialogue line into spoken text plus metadata.

    Never raises and never returns empty text for a non-empty input: if the line
    does not match any known shape it is returned unchanged, so an unrecognized
    format degrades to today's behaviour rather than silently dropping a line.
    """
    original = (raw or "").strip()
    if not original:
        return ParsedDialogue(text="", speaker=None, emotion=None)

    text = original
    speaker: str | None = None
    emotion: str | None = None

    # 1. Leading bracket groups: "[C_LEON_TEEN][경멸] ..."
    while match := _LEADING_BRACKET.match(text):
        speaker, emotion = _classify(match.group(1), speaker, emotion)
        text = text[match.end():]

    # 2. Bare speaker id followed by a bracket/paren group, no colon.
    if match := _SPEAKER_ID.match(text):
        if speaker is None:
            speaker = match.group(1).strip()
        text = text[match.end():]
        while bracket := _LEADING_BRACKET.match(text):
            if not _has_speech(text[bracket.end():]):
                break
            speaker, emotion = _classify(bracket.group(1), speaker, emotion)
            text = text[bracket.end():]
        # "SPEAKER [note]: text" — the colon survives the bracket strip above.
        text = re.sub(r"^\s*:\s*", "", text)

    # 3. Speaker prefix ending in a colon.
    if match := _SPEAKER_COLON.match(text):
        prefix = match.group(1).strip()
        if not _SENTENCE_PUNCT.search(prefix):
            for inner in re.findall(r"[\[(]([^\])]*)[\])]", prefix):
                speaker, emotion = _classify(inner, speaker, emotion)
            bare = re.sub(r"[\[(][^\])]*[\])]", "", prefix).strip()
            if bare and speaker is None:
                speaker = bare
            text = text[match.end():]

    # 4. An emotion tag can follow the colon: "SPEAKER: [한숨 쉬며] text"
    #    Stop if stripping would leave nothing speakable — in a line like
    #    "[Release]." the bracket holds the spoken word, not a stage direction.
    while match := _LEADING_BRACKET.match(text):
        if not _has_speech(text[match.end():]):
            break
        speaker, emotion = _classify(match.group(1), speaker, emotion)
        text = text[match.end():]

    # 5. Spoken content wrapped in parens: "SPEAKER[아픔](으... 큭!)"
    text = _unwrap_parens(text.strip())

    # 6. A lone bracketed word is the line itself — drop only the brackets.
    text = re.sub(r"^\[([^\]]*)\]", r"\1", text.strip())

    if not text.strip():
        # Nothing recognisable left — better to speak the original than nothing.
        return ParsedDialogue(text=original, speaker=speaker, emotion=emotion)

    return ParsedDialogue(text=text.strip(), speaker=speaker, emotion=emotion)


def spoken_text(raw: str) -> str:
    """Convenience wrapper: just the part that should be synthesized."""
    return parse_dialogue(raw).text

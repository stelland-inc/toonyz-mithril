"""Detect and trim runaway free-text in parsed structured LLM output (#940).

Gemini sometimes falls into a repetition loop (or dumps unrelated text) inside one
free-text field of a structured response, then closes the JSON, so the response parses
as valid and no exception-driven retry fires. This module is the post-parse check:
pure, no genai, no credits, no I/O. The handler decides what to do with a finding
(regenerate through its retry budget, else trim with `sanitize`).

A string is degenerate when it is longer than a ceiling, when one fixed-size chunk
of it recurs many times, or when it carries the model's own output-format chatter (a code
fence, "No further text or explanation") instead of content. An array is degenerate when
it holds more items than a cap.
"""

import re
from collections import Counter
from dataclasses import dataclass
from typing import Any

# Free-text fields in the story-adaptation schemas are one to a few sentences; the
# longest legitimate ones (`source_excerpt`, `shots[].content`) stay well under this.
MAX_STRING_CHARS = 2000
# Fields that may legitimately run longer than the default ceiling, keyed by the last
# path segment (snake_case from the LLM, camelCase once persisted).
STRING_CEILING_OVERRIDES: dict[str, int] = {
    "source_excerpt": 6000,
    "sourceExcerpt": 6000,
}
# Scenes per part, clips per scene, shots per clip, beats per action script all sit far
# below this; a runaway array loops on item count and blows past it.
MAX_ARRAY_ITEMS = 100

# Repetition: a chunk of this many chars recurring this many times. Overlapping chunks,
# so a loop is caught whatever its phase.
REPEAT_CHUNK_CHARS = 32
REPEAT_MIN_COUNT = 8
# A looping chunk must hold at least this many distinct chars. Short-cycle runs are
# normal in verbatim web-novel dialogue (#937/#938) — "ㅋㅋㅋ…", "으아아아…악!",
# "두근 두근 …", "안돼! 안돼! …", "……" — and overlapping chunks of them recur
# trivially; a real model loop repeats a whole varied sentence.
REPEAT_MIN_DISTINCT_CHARS = 8
# Strings shorter than this are not scanned for repetition: a loop this short is
# harmless, and the length ceiling still bounds everything.
REPEAT_MIN_STRING_CHARS = 200

# Instruction echo: the model narrating its own output format into a field, e.g. a scene
# emotion stored as 'resolve → " and → is the only thing outputted. No further text or
# explanation. ```'. Kept to phrases no story text would plausibly contain — a code fence,
# and the "output only this" boilerplate — so source dialogue and narration never match.
META_LEAK_RE = re.compile(
    r"```"
    r"|\bno further (?:text|explanation|commentary)\b"
    r"|\bthe only thing (?:output|outputted|returned|printed)\b",
    re.IGNORECASE,
)

REASON_TOO_LONG = "too_long"
REASON_REPEATED = "repeated"
REASON_META_LEAK = "meta_leak"
REASON_TOO_MANY_ITEMS = "too_many_items"


@dataclass(frozen=True)
class Degeneration:
    """One flagged field. `length` is chars for strings, item count for arrays."""

    path: str
    reason: str
    length: int

    def to_dict(self) -> dict:
        return {"path": self.path, "reason": self.reason, "length": self.length}


def _ceiling_for(path: str, default: int) -> int:
    last = path.rsplit(".", 1)[-1].split("[", 1)[0]
    return STRING_CEILING_OVERRIDES.get(last, default)


def _repeat_start(text: str) -> int | None:
    """Index where a recurring chunk first begins, or None when nothing recurs enough.

    The index is the earliest position whose chunk occurs `REPEAT_MIN_COUNT`+ times
    anywhere in the string, i.e. where the loop starts.
    """
    if len(text) < REPEAT_MIN_STRING_CHARS:
        return None
    n = REPEAT_CHUNK_CHARS
    counts = Counter(text[i : i + n] for i in range(len(text) - n + 1))
    looping = {
        chunk for chunk, c in counts.items()
        if c >= REPEAT_MIN_COUNT and len(set(chunk)) >= REPEAT_MIN_DISTINCT_CHARS
    }
    if not looping:
        return None
    for i in range(len(text) - n + 1):
        if text[i : i + n] in looping:
            return i
    return None


def _clean_prefix(text: str, ceiling: int) -> str:
    """The part of `text` before a loop starts, or "" when no clean prefix fits `ceiling`.

    Only text before a detected loop is trusted. When the string is over the ceiling
    with no loop inside it (an unrepeated junk dump, e.g. invented JavaScript), the first
    `ceiling` chars are as suspect as the rest — keeping them would still feed junk to
    the storyboard / DA prompts — so the field is cleared instead.
    """
    cut = _repeat_start(text)
    if cut is None or cut > ceiling:
        return ""
    return text[:cut].rstrip()


def _walk(
    node: Any,
    path: str,
    findings: list[Degeneration],
    fix: bool,
    max_chars: int,
    max_items: int,
) -> Any:
    if isinstance(node, str):
        ceiling = _ceiling_for(path, max_chars)
        if len(node) > ceiling:
            findings.append(Degeneration(path, REASON_TOO_LONG, len(node)))
            return _clean_prefix(node, ceiling) if fix else node
        if _repeat_start(node) is not None:
            findings.append(Degeneration(path, REASON_REPEATED, len(node)))
            return _clean_prefix(node, ceiling) if fix else node
        if META_LEAK_RE.search(node):
            # The chatter can start mid-value (after a plausible first token), so no
            # prefix is trustworthy; clear the field like an unrepeated junk dump.
            findings.append(Degeneration(path, REASON_META_LEAK, len(node)))
            return "" if fix else node
        return node
    if isinstance(node, dict):
        out = {
            key: _walk(value, f"{path}.{key}" if path else str(key), findings, fix, max_chars, max_items)
            for key, value in node.items()
        }
        return out if fix else node
    if isinstance(node, list):
        items = node
        if len(items) > max_items:
            findings.append(Degeneration(path, REASON_TOO_MANY_ITEMS, len(items)))
            items = items[:max_items]
        out = [_walk(v, f"{path}[{i}]", findings, fix, max_chars, max_items) for i, v in enumerate(items)]
        return out if fix else node
    return node


def find_degeneration(
    data: Any,
    *,
    max_chars: int = MAX_STRING_CHARS,
    max_items: int = MAX_ARRAY_ITEMS,
) -> list[Degeneration]:
    """Every runaway string / oversized array in `data`, in document order. Read-only."""
    findings: list[Degeneration] = []
    _walk(data, "", findings, False, max_chars, max_items)
    return findings


def sanitize(
    data: Any,
    *,
    max_chars: int = MAX_STRING_CHARS,
    max_items: int = MAX_ARRAY_ITEMS,
) -> tuple[Any, list[Degeneration]]:
    """Copy of `data` with each runaway string cut to its clean prefix (or cleared when it
    has none), each instruction-echo string cleared, and each oversized array cut to
    `max_items`, plus the findings. `data` is not mutated."""
    findings: list[Degeneration] = []
    cleaned = _walk(data, "", findings, True, max_chars, max_items)
    return cleaned, findings

"""Step 3 M0 (S3-004 a): the Step 3 look reading, backend copy. Deferred support code: used by tests only.

The Step 3 page classifies at runtime (``src/lib/rc3/sheetLook.ts``); no live backend path imports this module (a
test checks that). It reads the same list file, ``rc3_step3_look_terms.json``, and builds the same patterns, so the
two readings can be held to the same answers in tests (``tests/test_rc3_step3_look.py``); that is a test of the two
implementations against each other and against independently written answers, not a runtime guarantee. The keyframe
LOOK filter (``rc3_scene_graph.identity_text``) and the Step 1 glossary check
(``character_facts_lint.find_transient_state_terms``) keep their own lists, unchanged by M0; changing those changes
live requests and Step 1, which needs the owner's decision. Part b (the prompt guard) has no backend copy.

Matching is bounded, never a bare substring; see the list file's ``_comment`` for the entry forms. Python reads the
patterns with ``re.ASCII`` and both sides use one explicit space class, so case folding and spaces mean the same on
both sides.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

TERMS: dict[str, Any] = json.loads(
    Path(__file__).with_name("rc3_step3_look_terms.json").read_text(encoding="utf-8")
)

_HANGUL = "가-힣"
SP = "[ \\t\\n\\r\\f\\v" + "\\" + "u00a0" + "\\" + "u3000]"  # written as escapes on purpose: the page builds the same text
_SPECIAL = set(".*+?^${}()|[]\\")
_FLAGS = re.IGNORECASE | re.ASCII


def _escape(text: str) -> str:
    """Escape the regex specials only, exactly as the page does (``re.escape`` would also escape spaces and '-')."""
    return "".join("\\" + ch if ch in _SPECIAL else ch for ch in text)


def _ko(text: str) -> str:
    return _escape(text).replace(" ", SP + "*")


def _en(text: str) -> str:
    return _escape(text).replace(" ", SP + "+")


def _raw(pattern: str) -> str:
    """A list ``pattern`` with its ``\\s`` read as the shared space class."""
    return pattern.replace(r"\s", SP)


def _before(entry: dict[str, Any]) -> list[str]:
    words = [w for name in entry.get("beforeSets") or [] for w in TERMS["modifiers"][name]]
    return words + list(entry.get("before") or [])


def entry_pattern(entry: dict[str, Any]) -> str:
    """The regex source of one list entry; the page builds the very same string (sheetLook.ts ``entryPattern``)."""
    if "pattern" in entry:
        return _raw(entry["pattern"])
    before = _before(entry)
    if "ko" in entry:
        core = _ko(entry["ko"])
        if entry.get("between"):
            core = "(?:(?:" + "|".join(_ko(w) for w in entry["between"]) + ")" + SP + "*)?" + core
        if before:
            core = "(?:" + "|".join(_ko(w) for w in before) + ")" + SP + "*" + core
        not_before = "".join(f"(?<!{_escape(w)})(?<!{_escape(w)} )" for w in entry.get("notBefore") or [])
        left = "" if entry.get("inside") else f"(?<![{_HANGUL}])"
        not_after = (
            "(?!" + SP + "*(?:" + "|".join(_ko(w) for w in entry["notAfter"]) + "))" if entry.get("notAfter") else ""
        )
        after = (
            "(?=" + SP + "*(?:" + "|".join(_ko(w) for w in entry.get("afterParticles") or []) + ")" + SP + "*(?:"
            + "|".join(_ko(w) for w in entry["afterWords"]) + "))"
            if entry.get("afterWords")
            else ""
        )
        right = "(?:" + "|".join(TERMS["particles"]) + f")?(?![{_HANGUL}])" if entry.get("end") else ""
        return not_before + left + core + not_after + after + right
    core = _en(entry["en"])
    if before:
        core = "(?:" + "|".join(_en(w) for w in before) + ")(?:-|" + SP + ")+" + core
    not_after = (
        "(?!" + SP + "+(?:" + "|".join(_en(w) for w in entry["notAfter"]) + ")(?![A-Za-z]))"
        if entry.get("notAfter")
        else ""
    )
    after = (
        "(?=" + SP + "+(?:" + "|".join(_en(w) for w in entry["afterWords"]) + ")(?![A-Za-z]))"
        if entry.get("afterWords")
        else ""
    )
    return "(?<![A-Za-z])" + core + "(?![A-Za-z])" + not_after + after


def category_entries(category: dict[str, Any]) -> list[dict[str, Any]]:
    """A look category's entries: its plain Korean and English terms, then its special entries."""
    return (
        [{"ko": t} for t in category.get("ko") or []]
        + [{"en": t} for t in category.get("en") or []]
        + list(category.get("entries") or [])
    )


def _compile(entries: list[dict[str, Any]]) -> re.Pattern[str]:
    return re.compile("|".join(f"(?:{entry_pattern(e)})" for e in entries), _FLAGS)


LOOK_CATEGORIES: tuple[str, ...] = tuple(TERMS["look"])
_LOOK = {name: _compile(category_entries(TERMS["look"][name])) for name in LOOK_CATEGORIES}
_NOT_LOOK = _compile(TERMS["notLook"]["hiddenFace"] + TERMS["notLook"]["sceneSetting"])
_LASTING = re.compile(
    "|".join(_en(m) for m in sorted(TERMS["sceneStates"]["lastingMarks"], key=len, reverse=True)), _FLAGS
)
_SCENE_STATES = [(s["label"], _compile(s["entries"])) for s in TERMS["sceneStates"]["labels"]]


def without_not_look(text: str, keep_face: bool = True) -> str:
    """The text with its hidden-face and scene-setting phrases replaced by a break. With ``keep_face`` the word
    얼굴 / face of a hidden-face phrase stays, so a stated face shape is still read as a look."""

    def replace(match: re.Match[str]) -> str:
        kept = next((g for g in match.groups() if g is not None), None) if keep_face else None
        return (kept or "") + " , "

    return _NOT_LOOK.sub(replace, text)


def look_of(description: Any) -> dict[str, Any]:
    """Which kinds of look the description states, in list order. A hidden face or a dream setting is not a look;
    an empty description states nothing."""
    text = without_not_look(description if isinstance(description, str) else "")
    categories = [name for name in LOOK_CATEGORIES if _LOOK[name].search(text)]
    return {"stated": bool(categories), "categories": categories}


def scene_state_terms(text: Any) -> list[str]:
    """Labels of the scene states and temporary injuries in ``text``, each once, in list order (information only)."""
    if not isinstance(text, str) or not text:
        return []
    masked = _LASTING.sub(" ", text)
    return [label for label, pattern in _SCENE_STATES if pattern.search(masked)]

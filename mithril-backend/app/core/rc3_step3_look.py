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


def _longest_first(words: list[str]) -> list[str]:
    """Longest first, ties in list order (a stable sort; the page sorts the same way)."""
    return sorted(words, key=len, reverse=True)


def _vowel_final(word: str) -> bool:
    """Whether the word ends in a Hangul syllable with no final consonant (대머리, 미녀; not 흑발)."""
    code = ord(word[-1]) - 0xAC00 if word else -1
    return 0 <= code < 11172 and code % 28 == 0


def _forms(vowel: bool) -> str:
    words = TERMS["particleStacks"] + TERMS["copulas"] + (TERMS["vowelCopulas"] if vowel else []) + TERMS["particles"]
    return "|".join(_ko(w) for w in _longest_first(words))


# S3-004a CP2.1 (O-5): what may end a Korean look word: at most one particle form, then no Hangul. After a syllable
# with no final consonant the vowel copulas (다, 였다 …) may follow too (fix pass, B-1).
PARTICLE_FORMS = _forms(False)
PARTICLE_FORMS_VOWEL = _forms(True)


def stem_endings(entry: dict[str, Any]) -> list[str]:
    """A stem's endings: its own ``endings`` for the two stems that are not 하다-stems (잘생, 주름), otherwise the shared
    ``stemEndings`` plus its ``moreEndings``, added in order and never replacing them (곱슬; second correction, F-1)."""
    if entry.get("endings"):
        return list(entry["endings"])
    out = list(TERMS["stemEndings"])
    for word in entry.get("moreEndings") or []:
        if word not in out:
            out.append(word)
    return out


def _right(entry: dict[str, Any]) -> str:
    """The right boundary of a bounded Korean entry, then no Hangul syllable:
    - a stem: one of its endings, then at most one particle form (no vowel copula: 날씬한, never 날씬다);
    - ``needsForm``: a particle form is required (가면을);
    - otherwise: a compound suffix with the particle forms its last syllable allows, or the term's own particle forms
      (the vowel copulas only after a syllable with no final consonant: 대머리였다, 단발머리였다)."""
    hangul = f"(?![{_HANGUL}])"
    if entry.get("stem"):
        return "(?:" + "|".join(_ko(w) for w in stem_endings(entry)) + ")?(?:" + PARTICLE_FORMS + ")?" + hangul
    own = PARTICLE_FORMS_VOWEL if _vowel_final(entry["ko"]) else PARTICLE_FORMS
    if entry.get("needsForm"):
        return "(?:" + own + ")" + hangul
    joins = []
    vowel = [w for w in TERMS["compoundSuffixes"] if _vowel_final(w)]
    other = [w for w in TERMS["compoundSuffixes"] if not _vowel_final(w)]
    if vowel:
        joins.append("(?:" + "|".join(_ko(w) for w in vowel) + ")(?:" + PARTICLE_FORMS_VOWEL + ")?")
    if other:
        joins.append("(?:" + "|".join(_ko(w) for w in other) + ")(?:" + PARTICLE_FORMS + ")?")
    return "(?:" + "|".join([*joins, "(?:" + own + ")"]) + ")?" + hangul


def _after(entry: dict[str, Any]) -> str:
    """What must follow an entry with ``afterWords``: spaces, one of its particles, spaces, one of those words. An
    empty particle ("", or no ``afterParticles``) means "no particle". It is written as an optional group rather than
    as "spaces, nothing, spaces": two space runs in a row backtrack quadratically on a long run of spaces (S3-004a
    audit, 2026-11-24). The answers are the same; the page builds the same string (sheetLook.ts ``afterLookahead``)."""
    listed = entry.get("afterParticles") or [""]
    particles = [_ko(w) for w in listed if w != ""]
    words = "(?:" + "|".join(_ko(w) for w in entry["afterWords"]) + ")"
    if len(particles) == len(listed):
        return "(?=" + SP + "*(?:" + "|".join(particles) + ")" + SP + "*" + words + ")"
    if particles:
        return "(?=" + SP + "*(?:(?:" + "|".join(particles) + ")" + SP + "*)?" + words + ")"
    return "(?=" + SP + "*" + words + ")"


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
        # Third correction (G-4): what may not follow with no space in between (안대고, not 안대 고정끈).
        not_right = "(?!(?:" + "|".join(_ko(w) for w in entry["notRightAfter"]) + "))" if entry.get("notRightAfter") else ""
        not_after = (
            "(?!" + SP + "*(?:" + "|".join(_ko(w) for w in entry["notAfter"]) + "))" if entry.get("notAfter") else ""
        )
        after = _after(entry) if entry.get("afterWords") else ""
        right = _right(entry) if entry.get("end") or entry.get("stem") or entry.get("needsForm") else ""
        return not_before + left + core + not_right + not_after + after + right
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


def _english_form_entries(category: dict[str, Any]) -> list[dict[str, Any]]:
    """The generated English entries of a category (``enForms``), in list order, without any already listed: -s (-es
    after s, x, z, ch, sh) for ``s`` and -ed (-d after e) for ``ed``. Each keeps the ``notAfter`` of its base entry
    (coat → coats keeps "of arms"). A form of an ``enVerbBases`` word (also a verb: mask, coat, dress …) may also not
    be followed by an ``enVerbContext`` word (masks his, dressed his wounds): there it is a verb, not a look (B-4). Other
    plurals keep reading as looks (skirts that …; second correction, F-2)."""
    forms = category.get("enForms") or {}
    bases = {e["en"]: e for e in category.get("entries") or [] if "en" in e}
    pairs = [(w, w + ("es" if re.search("(?:s|x|z|ch|sh)$", w) else "s")) for w in forms.get("s") or []]
    pairs += [(w, w + ("d" if w.endswith("e") else "ed")) for w in forms.get("ed") or []]
    out: list[dict[str, Any]] = []
    seen = set(category.get("en") or [])
    for base, word in pairs:
        if word not in seen:
            seen.add(word)
            not_after = list(bases.get(base, {}).get("notAfter") or [])
            if base in TERMS["enVerbBases"]:
                not_after += TERMS["enVerbContext"]
            out.append({"en": word, "notAfter": not_after} if not_after else {"en": word})
    return out


def english_forms(category: dict[str, Any]) -> list[str]:
    """The generated English forms of a category (see ``_english_form_entries``)."""
    return [e["en"] for e in _english_form_entries(category)]


def _bounded(entry: dict[str, Any]) -> dict[str, Any]:
    """A Korean look entry ends its word by default (O-5); a ``pattern`` or English entry is as written, and so is an
    entry with ``afterWords``: what it requires next already bounds it (키가 큰, 키가큰; fix pass, B-3)."""
    bounded = "ko" in entry and "pattern" not in entry and not entry.get("afterWords")
    return {**entry, "end": True} if bounded else entry


def category_entries(category: dict[str, Any]) -> list[dict[str, Any]]:
    """A look category's entries: its plain Korean terms, its stems, its English terms and their generated forms,
    then its special entries. Every Korean one ends its word (see ``_right``)."""
    return (
        [{"ko": t, "end": True} for t in category.get("ko") or []]
        + [{"ko": t, "stem": True, "end": True} for t in category.get("stems") or []]
        + [{"en": t} for t in category.get("en") or []]
        + _english_form_entries(category)
        + [_bounded(e) for e in category.get("entries") or []]
    )


def _compile(entries: list[dict[str, Any]]) -> re.Pattern[str]:
    return re.compile("|".join(f"(?:{entry_pattern(e)})" for e in entries), _FLAGS)


LOOK_CATEGORIES: tuple[str, ...] = tuple(TERMS["look"])
_LOOK = {name: _compile(category_entries(TERMS["look"][name])) for name in LOOK_CATEGORIES}
_EXCLUSIONS = _compile(TERMS["lookExclusions"])
_NOT_LOOK = _compile(TERMS["notLook"]["hiddenFace"] + TERMS["notLook"]["sceneSetting"])
_LASTING_SOURCE = "|".join(_en(m) for m in _longest_first(TERMS["sceneStates"]["lastingMarks"]))
_LASTING = re.compile(_LASTING_SOURCE, _FLAGS)
_SCENE_STATES = [(s["label"], _compile(s["entries"])) for s in TERMS["sceneStates"]["labels"]]


def pattern_sources() -> list[str]:
    """Every pattern this module builds, in list order, plus the flags: what the parity hash covers. The page returns
    the very same strings (sheetLook.ts ``patternSources``)."""
    sources = [entry_pattern(e) for n in LOOK_CATEGORIES for e in category_entries(TERMS["look"][n])]
    sources += [entry_pattern(e) for e in TERMS["lookExclusions"]]
    sources += [entry_pattern(e) for e in TERMS["notLook"]["hiddenFace"] + TERMS["notLook"]["sceneSetting"]]
    sources += [entry_pattern(e) for s in TERMS["sceneStates"]["labels"] for e in s["entries"]]
    return sources + [_LASTING_SOURCE, "flags: ignore case; ASCII-only case folding and classes"]


def without_exclusions(text: str) -> str:
    """The text with its exclusion phrases (idioms such as 머리가 좋은, follows suit) replaced by a break. Read by
    ``look_of`` only (O-5): the hidden-face and scene phrases and the prompt guard do not use it."""
    return _EXCLUSIONS.sub(" , ", text)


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
    text = without_not_look(without_exclusions(description if isinstance(description, str) else ""))
    categories = [name for name in LOOK_CATEGORIES if _LOOK[name].search(text)]
    return {"stated": bool(categories), "categories": categories}


def scene_state_terms(text: Any) -> list[str]:
    """Labels of the scene states and temporary injuries in ``text``, each once, in list order (information only)."""
    if not isinstance(text, str) or not text:
        return []
    masked = _LASTING.sub(" ", text)
    return [label for label, pattern in _SCENE_STATES if pattern.search(masked)]


# --- S3-004a CP2.2: generated cases, every vocabulary unit (tests and the snapshot generator only) ---------------------

NEIGHBOUR = "뷁"  # a Hangul syllable that starts no suffix, ending or particle form
UNLISTED_STACK = "도가"  # two particles in a row that no list allows (O-5: no arbitrary stacking)
_SPACES = (" ", "　")


def _blocked(form: str, entry: dict[str, Any]) -> bool:
    """Whether a form after the term starts with one of the entry's ``notAfter`` words (spaces ignored)."""
    squeezed = form.replace(" ", "")
    if any(form.startswith(w) for w in entry.get("notRightAfter") or []):
        return True
    return any(squeezed.startswith(w.replace(" ", "")) for w in entry.get("notAfter") or [])


def _bases(entry: dict[str, Any]) -> list[str]:
    term = entry.get("ko", entry.get("en", ""))
    words = _before(entry)
    if words:
        return [f"{w} {term}" for w in words]
    if entry.get("afterWords"):
        return [f"{term}{p} {w}" for p in entry.get("afterParticles") or [""] for w in entry["afterWords"]]
    return [term]


def generated_cases() -> list[dict[str, Any]]:
    """Every vocabulary unit (each term, each modifier + term, each term + following word) with the forms the O-5
    rules allow (positive) and the neighbours they rule out (negative), in list order. ``entry`` is the unit's
    position in ``category_entries``; ``match`` is whether that entry's own pattern must find the text. The page builds
    the very same list (sheetLook.test.ts ``generatedCases``)."""
    out: list[dict[str, Any]] = []

    def add(category: str, index: int, text: str, match: bool) -> None:
        out.append({"category": category, "entry": index, "text": text, "match": match})

    for name in LOOK_CATEGORIES:
        for index, entry in enumerate(category_entries(TERMS["look"][name])):
            if "pattern" in entry:
                add(name, index, entry["probe"], True)
                continue
            bases = _bases(entry)
            needs = bool(entry.get("needsForm"))
            vowel = "ko" in entry and not entry.get("stem") and _vowel_final(entry["ko"])
            forms = TERMS["particles"] + TERMS["copulas"] + (TERMS["vowelCopulas"] if vowel else []) + TERMS["particleStacks"]
            # A needsForm term stands only with a particle form after it (가면을), so the bare term is a negative.
            first = forms[0] if needs else ""
            for base in bases:
                add(name, index, base, not needs)
                for space in _SPACES:
                    if " " in base:
                        add(name, index, base.replace(" ", space), not needs)
                if "en" in entry:
                    add(name, index, base.upper(), True)
                    add(name, index, base + "의", True)
                    add(name, index, f"({base})", True)
                    add(name, index, "x" + base, False)
                    add(name, index, base + "x", False)
                    for word in entry.get("notAfter") or []:
                        add(name, index, f"{base} {word}", False)
                    continue
                if not entry.get("afterWords"):
                    if entry.get("stem"):
                        joins = stem_endings(entry)
                    else:
                        joins = [] if needs else TERMS["compoundSuffixes"]
                    for form in joins + forms:
                        add(name, index, base + form, not _blocked(form, entry))
                    if not vowel:
                        # The vowel copulas never follow a final consonant or a stem (흑발다, 날씬다).
                        for form in TERMS["vowelCopulas"]:
                            add(name, index, base + form, False)
                    add(name, index, base + NEIGHBOUR, False)
                    add(name, index, base + UNLISTED_STACK, False)
                if not entry.get("inside"):
                    # A shorter modifier of the same entry after a space still matches (뷁떡 벌어진 어깨: 벌어진 어깨).
                    shorter = any(b != base and base.endswith(" " + b) for b in bases)
                    add(name, index, NEIGHBOUR + base + first, shorter)
                for word in entry.get("notBefore") or []:
                    add(name, index, f"{word} {base}{first}", False)
    return out


def generated_digest(cases: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Per category: how many generated cases, and the SHA-256 of every case's text and ``look_of`` answer, one JSON
    line each, in order. The page computes the same digest; equal digests mean equal answers on every case."""
    import hashlib

    lines: dict[str, list[str]] = {name: [] for name in LOOK_CATEGORIES}
    for case in cases:
        got = look_of(case["text"])
        lines[case["category"]].append(
            json.dumps([case["text"], got["stated"], got["categories"]], ensure_ascii=False, separators=(",", ":"))
        )
    return {
        name: {"count": len(rows), "sha256": hashlib.sha256("".join(r + "\n" for r in rows).encode("utf-8")).hexdigest()}
        for name, rows in lines.items()
    }

"""A2 tag fidelity (audit RC3-01): did a tagged chunk keep its original, changing only names and pronouns into IDs?

The tag-only pass re-emits every chunk of the story with glossary IDs in place of names (``prompts/id_converter.py``).
Its output used to be accepted when it was not empty, so a model could drop a clause, add words or turn a
description into an ID, and RC3 then wrote the script from that text. This module compares the original chunk with
the tagged one, deterministically:

1. Both texts are normalised the same way: NFC, line endings, runs of spaces, curly quotes and the ellipsis
   character. Words, particles, digits, punctuation other than quotes, and line breaks are compared as written.
2. The texts are aligned word by word (whitespace tokens, each line break its own token). Equal stretches pass.
3. Every stretch that differs must be explained by ID substitutions alone. Each ID on the tagged side stands for one
   allowed surface form of its own entity on the original side, followed by the same particle:
   - the glossary name, any word of a multi-word name that is not an owner ("나린의"), the given name of a Korean
     full name ("은호" for "백은호");
   - for places and items, the head word after a possessive pronoun ("그녀의 자취방");
   - for characters, a personal or reflexive pronoun (그녀, 그, 그분, 자신, 자기, 제, 저).
   Particle allomorphs count as the same particle (은/는, 이/가, 을/를, 과/와, 으로/로, 이었/였, …) and a copula
   이 may be dropped or added, because the ID's last letter decides which allomorph the tagger writes.
4. A pronoun may become an ID only after the entity's name has appeared earlier in the original text, so the tagger
   cannot reveal who someone is before the story does.

Everything else is a violation (``Violation.kind``):
- ``deleted_text`` / ``added_text``: words missing from, or added to, the tagged chunk;
- ``added_reference``: an ID where the original had nothing ("C_NARIN_CHILD의 볼우물이");
- ``reference_replaced``: an ID standing for words that are not the entity's name or a pronoun — a description,
  a common noun, a time ("싱그러운 5월의" → "L_DREAM_OUTDOORS의", "얼굴이 보이지 않는 그 남자아이는" →
  "C_EUNHO_CHILD는");
- ``premature_identity``: a pronoun resolved to an entity the story has not named yet;
- ``unknown_id``: an ID that is not in the glossary; ``id_in_dialogue``: an ID inside double quotes;
- ``line_break_changed``: a line break added or removed.

Pure functions; no I/O. The A2 handler decides what to do with a failing chunk.
"""

from __future__ import annotations

import difflib
import re
import unicodedata
from dataclasses import dataclass
from typing import Any

from app.core import english_text as en

PRONOUNS = ("그녀", "그분", "그자", "그놈", "그애", "자신", "자기", "그", "제", "저")
# Possessive pronouns that may stand before a place's or an item's head word ("그녀의 자취방" for "나린의 자취방").
POSSESSIVE_PRONOUNS = ("그녀의", "그분의", "자신의", "자기의", "그의", "제")
# First syllables of Korean surnames, for the given-name form of a full name ("은호" for "백은호").
_SURNAMES_1 = set(
    "김이박최정강조윤장임한오서신권황안송류전홍고문양손배백허유남심노하곽성차주우구민진나지엄채원천방공현함변염여추도소석선설마길연위표명기반왕금옥육인맹제모탁국어은편용예경봉사부"
)
_SURNAMES_2 = {"남궁", "제갈", "선우", "독고", "황보", "사공", "서문"}
_HANGUL = re.compile(r"^[가-힣]+$")

# An ID as the tagger writes it: uppercase words joined by underscores, never touching another [A-Za-z0-9_].
_ID_PATTERN = re.compile(r"(?<![A-Za-z0-9_])([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)(?![A-Za-z0-9_])")
_TOKEN = re.compile(r"\n|[^\s]+")
_QUOTES = str.maketrans({"“": '"', "”": '"', "„": '"', "‟": '"', "＂": '"', "‘": "'", "’": "'", "‚": "'", "‛": "'"})

# Leading particle allomorphs, longest first; each maps to one canonical spelling.
_ALLOMORPHS = (
    ("이었", "이었"), ("였", "이었"),
    ("이라고", "이라고"), ("라고", "이라고"),
    ("이라는", "이라는"), ("라는", "이라는"),
    ("이랑", "이랑"), ("랑", "이랑"),
    ("이란", "이란"), ("란", "이란"),
    ("이나", "이나"), ("나", "이나"),
    ("이여", "이여"), ("여", "이여"),
    ("으로", "으로"), ("로", "으로"),
    ("는", "은"), ("가", "이"), ("를", "을"), ("와", "과"), ("야", "아"),
)


@dataclass(frozen=True)
class Violation:
    kind: str
    original: str
    tagged: str

    def to_dict(self) -> dict[str, str]:
        return {"kind": self.kind, "original": self.original[:200], "tagged": self.tagged[:200]}


@dataclass(frozen=True)
class _Entity:
    type: str
    names: tuple[str, ...]  # name forms (no pronouns), longest first
    forms: tuple[str, ...]  # every allowed surface form, longest first
    pronouns: frozenset[str]  # the forms in ``forms`` that need the entity to be named first


def normalize(text: str) -> str:
    """Normalise without hiding a meaningful change: line endings, spaces, curly quotes, the ellipsis character."""
    t = unicodedata.normalize("NFC", text or "").replace("\r\n", "\n").replace("\r", "\n")
    t = re.sub("[\u200b\u200c\u200d\u2060\ufeff]", "", t)  # invisible: carries nothing
    t = t.translate(_QUOTES).replace("…", "...")
    t = re.sub(r"[ \t 　]+", " ", t)
    # A line break between two lines must stay; how many empty lines separate them carries no story content
    # (the tagger often writes one where a novel had three).
    t = re.sub(r" *\n[ \n]*", "\n", t)
    return t.strip()


def _given_name(name: str) -> str | None:
    if not _HANGUL.match(name):
        return None
    if len(name) == 3 and name[0] in _SURNAMES_1:
        return name[1:]
    if len(name) == 4 and name[:2] in _SURNAMES_2:
        return name[2:]
    return None


def _lower_case(words: list[str]) -> set[str]:
    """An English place or thing as a story writes it: "Red Umbrella" is "the red umbrella", then "the umbrella"."""
    kept = [w for w in words if w.lower() not in en.ARTICLES]
    joined = next((i for i, w in enumerate(kept) if i and w.lower() in en.FUNCTION_WORDS), len(kept))
    head = kept[joined - 1] if kept else ""
    owner = next((i + 1 for i, w in enumerate(kept[:-1]) if w.endswith(("'s", "s'"))), 0)
    forms = {" ".join(kept), " ".join([*kept[:owner], *(w.lower() for w in kept[owner:])]),
             " ".join(w.lower() for w in kept[owner:]), head.lower()}
    return {f for f in forms if len(f) >= 3}


def _entity_forms(entity_type: str, name: str) -> _Entity:
    name = normalize(name)
    names: set[str] = {name} if name else set()
    words = name.split()
    if len(words) > 1:
        # A word of the name may stand alone ("블레미르", "후작"), except an owner ("나린의") or a single syllable.
        # In English also never an article, a joining word or a title ("The House of Glass", "Mrs. Cross").
        names.update(w for w in words if len(w) >= 2 and not w.endswith(("의", "'s", "s'"))
                     and w.lower().strip(".") not in en.FUNCTION_WORDS | en.HONORIFICS)
    given = _given_name(name)
    if given:
        names.add(given)
    if entity_type == "CHARACTER" and len(name) == 2 and _HANGUL.match(name):
        # A given name in the glossary may appear with its surname in the text ("이수완" for "수완").
        names.update(f"{surname}{name}" for surname in _SURNAMES_1)
    if entity_type != "CHARACTER" and name and name.isascii():
        names.update(_lower_case(words))
    forms = set(names)
    pronouns: set[str] = set()
    if entity_type == "CHARACTER":
        # Only a person's pronoun can reveal who someone is, so only these wait until the name has appeared.
        pronouns.update(PRONOUNS)
    elif len(words) > 1 and len(words[-1]) >= 2:
        # "그녀의 자취방" for "나린의 자취방": the head word is in the text, only the owner is a pronoun.
        forms.update(f"{p} {words[-1]}" for p in POSSESSIVE_PRONOUNS)
    forms.update(pronouns)
    by_length = lambda s: (-len(s), s)  # noqa: E731
    return _Entity(
        type=entity_type,
        names=tuple(sorted(names, key=by_length)),
        forms=tuple(sorted(forms, key=by_length)),
        pronouns=frozenset(pronouns),
    )


def glossary_index(glossary: Any) -> dict[str, _Entity]:
    """``{variant id: allowed forms}`` for every variant of every glossary entity."""
    index: dict[str, _Entity] = {}
    for entity in glossary or []:
        if not isinstance(entity, dict):
            continue
        forms = _entity_forms(str(entity.get("type") or "").upper(), str(entity.get("name") or ""))
        for variant in entity.get("variants") or []:
            if isinstance(variant, dict) and variant.get("id"):
                index[str(variant["id"])] = forms
    return index


def _canon_suffix(suffix: str) -> str:
    """One spelling for a particle whatever the noun before it ended in.

    After a vowel the copula / subject 이 is dropped ("그녀다" vs "C_X이다"), and a consonant-final given name often
    takes the friendly -이 ("수완이가", "나린이는"); after an ID the tagger writes neither or the plain form. So: map the
    leading allomorph, drop one leading 이, and do it once more for "이가" → "가" → "이" → "".
    """
    for _ in range(2):
        for spelled, canonical in _ALLOMORPHS:
            if suffix.startswith(spelled):
                suffix = canonical + suffix[len(spelled):]
                break
        if suffix.startswith("이"):
            suffix = suffix[1:]
    return suffix


def _pieces(token: str) -> list[str]:
    """``token`` split into literal text and IDs: [lit, id, lit, id, lit, …] (always odd length)."""
    pieces: list[str] = []
    last = 0
    for match in _ID_PATTERN.finditer(token):
        pieces.append(token[last:match.start()])
        pieces.append(match.group(1))
        last = match.end()
    pieces.append(token[last:])
    return pieces


def _is_reference_only(token: str) -> bool:
    """An ID plus at most a particle or punctuation, e.g. ``C_NARIN_CHILD의``."""
    pieces = _pieces(token)
    return len(pieces) == 3 and not pieces[0] and not re.search(r"[가-힣]{3,}|[A-Za-z0-9]", pieces[2])


class _Matcher:
    """Explains one differing stretch: does ``original`` read as ``tagged`` with each ID put back as one of its forms?"""

    def __init__(self, index: dict[str, _Entity]):
        self.index = index
        self.used: list[tuple[str, str, int]] = []  # (id, form, offset in the stretch)

    def match(self, original: str, tagged: list[str]) -> bool:
        self.used = []
        return self._tokens(original, 0, tagged, 0)

    def _tokens(self, s: str, pos: int, tokens: list[str], k: int) -> bool:
        if k == len(tokens):
            return pos == len(s)
        if k > 0:
            if not s.startswith(" ", pos):
                return False
            pos += 1
        pieces = _pieces(tokens[k])
        if len(pieces) == 1:
            return s.startswith(tokens[k], pos) and self._boundary(s, pos + len(tokens[k])) and self._tokens(
                s, pos + len(tokens[k]), tokens, k + 1
            )
        return self._pieces(s, pos, pieces, 0, tokens, k)

    @staticmethod
    def _boundary(s: str, pos: int) -> bool:
        return pos == len(s) or s[pos] == " "

    def _pieces(self, s: str, pos: int, pieces: list[str], j: int, tokens: list[str], k: int) -> bool:
        literal = pieces[j]
        if j == len(pieces) - 1:
            # The particle after the last ID runs to the end of the original word.
            end = s.find(" ", pos)
            end = len(s) if end == -1 else end
            if _canon_suffix(s[pos:end]) != _canon_suffix(literal):
                return False
            return self._tokens(s, end, tokens, k + 1)
        if not s.startswith(literal, pos):
            return False
        pos += len(literal)
        entity = self.index.get(pieces[j + 1])
        if entity is None:
            return False
        for form in entity.forms:
            if s.startswith(form, pos):
                self.used.append((pieces[j + 1], form, pos))
                if self._pieces(s, pos + len(form), pieces, j + 2, tokens, k):
                    return True
                self.used.pop()
        return False


def _dialogue_flags(tokens: list[str]) -> list[bool]:
    """Whether each token sits inside double quotes (reset at every line break)."""
    flags: list[bool] = []
    inside = False
    for token in tokens:
        if token == "\n":
            inside = False
            flags.append(False)
            continue
        opened = inside
        for ch in token:
            if ch == '"':
                inside = not inside
        flags.append(opened or inside or token.count('"') >= 2)
    return flags


def check_chunk(
    original: str,
    tagged: str,
    glossary: Any,
    preceding_original: str = "",
    accepted: list[dict[str, str]] | None = None,
) -> list[Violation]:
    """Every violation in ``tagged`` against ``original``; [] when the chunk only swapped names and pronouns for IDs.

    ``preceding_original`` is the original text before this chunk: a pronoun may become an ID only for an entity
    already named there or earlier in this chunk. ``accepted``, when given, receives every swap that passed:
    ``{id, form, kind ("name" | "pronoun" | "possessive"), context}``.
    """
    index = glossary_index(glossary)
    a = _TOKEN.findall(normalize(original))
    b = _TOKEN.findall(normalize(tagged))
    violations: list[Violation] = []

    in_dialogue = _dialogue_flags(b)
    for token, quoted in zip(b, in_dialogue):
        for match in _ID_PATTERN.finditer(token):
            if match.group(1) not in index:
                violations.append(Violation("unknown_id", "", token))
            elif quoted:
                violations.append(Violation("id_in_dialogue", "", token))

    preceding = normalize(preceding_original)
    matcher = _Matcher(index)
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op == "equal":
            continue
        a_span, b_span = a[i1:i2], b[j1:j2]
        a_text, b_text = " ".join(a_span), " ".join(b_span)
        if a_span.count("\n") != b_span.count("\n"):
            violations.append(Violation("line_break_changed", a_text, b_text))
            continue
        if not b_span:
            violations.append(Violation("deleted_text", a_text, ""))
            continue
        if not a_span:
            kind = "added_reference" if all(_is_reference_only(t) for t in b_span) else "added_text"
            violations.append(Violation(kind, "", b_text))
            continue
        if not any(_ID_PATTERN.search(t) for t in b_span):
            violations.append(Violation("added_text" if len(b_span) > len(a_span) else "deleted_text", a_text, b_text))
            continue
        # Same line breaks on both sides: explain each line of the stretch on its own.
        a_lines, b_lines = _split_lines(a_span), _split_lines(b_span)
        prefix = " ".join(a[:i1])
        for a_line, b_line in zip(a_lines, b_lines):
            stretch = " ".join(a_line)
            if not matcher.match(stretch, b_line):
                violations.append(Violation("reference_replaced", stretch, " ".join(b_line)))
            else:
                for vid, form, offset in matcher.used:
                    entity = index[vid]
                    if form in entity.pronouns and not _named_before(entity, preceding, f"{prefix} {stretch[:offset]}"):
                        violations.append(Violation("premature_identity", form, vid))
                    elif accepted is not None:
                        kind = "pronoun" if form in entity.pronouns else "name" if form in entity.names else "possessive"
                        context = f"{prefix[-80:]} ⟦{stretch}⟧"
                        accepted.append({"id": vid, "form": form, "kind": kind, "context": context})
            prefix = f"{prefix} {stretch}"
    return violations


def _split_lines(tokens: list[str]) -> list[list[str]]:
    lines: list[list[str]] = [[]]
    for token in tokens:
        if token == "\n":
            lines.append([])
        else:
            lines[-1].append(token)
    return lines


def _named_before(entity: _Entity, preceding: str, before: str) -> bool:
    text = f"{preceding} {before}"
    return any(name in text for name in entity.names)


def summarize(violations: list[Violation]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for violation in violations:
        counts[violation.kind] = counts.get(violation.kind, 0) + 1
    return counts

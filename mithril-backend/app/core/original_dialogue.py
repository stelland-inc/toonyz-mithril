"""Glossary-ID detection and original-wording recovery for quoted lines (#936, epic #899).

IdConverter tags names with glossary IDs (`C_` character, `L_` location, `I_`
item), so Story Adaptation and the Storyboard only ever see the tagged text.
That loses the speaker's own form of address: `윤태섭이는` became
`C_TAESEOP_PRESENT_POLICE는`. Two pure helpers give the later stages what they
need to write clean dialogue:

- `find_glossary_ids` finds leftover IDs in text that should be plain words.
- `original_quoted_lines` maps each quoted line of a tagged part back to the
  original quoted line, so the model can copy dialogue verbatim.

Pure functions only: no I/O, no LLM calls, no credits.
"""

import re

# Lookbehind instead of `\b`: an ID is usually glued to a Korean particle
# (`C_AREL_YOUNG_CHILD가`), which `\b` does not split. The lookbehind also keeps
# an ID-shaped tail of a longer identifier (`HI_C_THERE`) from matching.
_GLOSSARY_ID = re.compile(r"(?<![A-Za-z0-9_])[CIL]_[A-Z0-9]+(?:_[A-Z0-9]+)*")

# Quoted spans: curly dialogue/thought, then straight double and single. A
# straight single quote must not touch a word on either side, so apostrophes
# (`don't`) are never read as an opening quote.
_QUOTE_PATTERNS = (
    re.compile(r"“([^“”\n]+)”"),
    re.compile(r"‘([^‘’\n]+)’"),
    re.compile(r'"([^"\n]+)"'),
    re.compile(r"(?<![\w'])'([^'\n]+)'(?![\w'])"),
)

# The run glued to an ID with no space or punctuation: its particle, possibly
# changed by the name's own form of address (`는` -> `이는`).
_ID_WITH_SUFFIX = re.compile(_GLOSSARY_ID.pattern + r"[가-힣]*")
# One word, optionally followed by a second one: an ID can stand for a spaced
# name or a name plus title (`피넬리아 공녀`).
_WILDCARD_WORD = r"[^\s“”‘’\"']"
_WILDCARD = rf"{_WILDCARD_WORD}{{1,16}}(?: {_WILDCARD_WORD}{{1,8}})?"

# Share of the original line's words a tagged line must cover when the tagger
# dropped words and an exact wildcard match is therefore impossible.
_MIN_COVERAGE = 0.6
# Fewer literal words than this cannot identify a line on their own.
_MIN_LITERAL_WORDS = 2

_PUNCT = re.compile(r"[^\w\s]", re.UNICODE)


def find_glossary_ids(text: str) -> list[str]:
    """Glossary IDs in `text`, in order of first appearance, deduplicated."""
    return list(dict.fromkeys(_GLOSSARY_ID.findall(text or "")))


def _quoted_spans(text: str) -> list[tuple[int, str]]:
    """Quoted spans as `(start offset, inner text)` in document order."""
    spans: list[tuple[int, str]] = []
    for pattern in _QUOTE_PATTERNS:
        for m in pattern.finditer(text or ""):
            inner = " ".join(m.group(1).split())
            if inner:
                spans.append((m.start(), inner))
    spans.sort(key=lambda s: s[0])
    return spans


def _wildcard_regex(tagged: str) -> re.Pattern[str]:
    """Regex matching the original wording of a tagged span (IDs are wildcards)."""
    out: list[str] = []
    pos = 0
    for m in _ID_WITH_SUFFIX.finditer(tagged):
        out.append(re.escape(tagged[pos:m.start()]))
        out.append(_WILDCARD)
        pos = m.end()
    out.append(re.escape(tagged[pos:]))
    return re.compile("".join(out))


def _literal_words(tagged: str) -> list[str]:
    """Tagged words that are not ID-bearing, punctuation stripped."""
    words = []
    for token in tagged.split():
        if _GLOSSARY_ID.search(token):
            continue
        token = _PUNCT.sub("", token)
        if token:
            words.append(token)
    return words


def _original_words(original: str) -> list[str]:
    return [w for w in (_PUNCT.sub("", t) for t in original.split()) if w]


def _is_subsequence_match(tagged: str, original: str) -> bool:
    """Tagged line lost words: every literal word must still appear, in order."""
    literals = _literal_words(tagged)
    if len(literals) < _MIN_LITERAL_WORDS:
        return False
    original_words = _original_words(original)
    if not original_words:
        return False
    cursor = 0
    for word in literals:
        for i in range(cursor, len(original_words)):
            if original_words[i] == word:
                cursor = i + 1
                break
        else:
            return False
    # An ID-bearing word stands for one original word, so it counts as covered.
    covered = len(literals) + sum(1 for t in tagged.split() if _GLOSSARY_ID.search(t))
    return covered / len(original_words) >= _MIN_COVERAGE


def _literal_pieces(tagged: str) -> list[str]:
    """The literal stretches between ID wildcards, for a cheap `in` prefilter."""
    return [p for p in _ID_WITH_SUFFIX.split(tagged) if p.strip()]


def _candidates(tagged: str, originals: list[str]) -> list[int]:
    """Indices of every original the tagged span could have come from.

    Exact wildcard matches win; the word-level pass (for a tagged line that
    lost words) runs only when there is none.
    """
    pattern = _wildcard_regex(tagged)
    pieces = _literal_pieces(tagged)
    longest = max(pieces, key=len) if pieces else ""
    exact = [
        i for i, original in enumerate(originals)
        if longest in original and pattern.fullmatch(original)
    ]
    if exact:
        return exact
    literals = _literal_words(tagged)
    if len(literals) < _MIN_LITERAL_WORDS:
        return []
    anchor = max(literals, key=len)
    return [
        i for i, original in enumerate(originals)
        if anchor in original and _is_subsequence_match(tagged, original)
    ]


def _resolve(candidates: list[int], lo: int, hi: int, cursor: int) -> int | None:
    """Pick one candidate inside the part's region [lo, hi], in reading order.

    The first candidate at or after `cursor` wins, else the nearest one before
    it. None when no candidate falls inside the region.
    """
    inside = [i for i in candidates if lo <= i <= hi]
    if not inside:
        return None
    after = [i for i in inside if i >= cursor]
    return after[0] if after else inside[-1]


def original_quoted_lines(original_text: str, tagged_part: str) -> list[str]:
    """Original wording of every quoted line in `tagged_part`.

    Each quoted span of the tagged part is matched to the original span it came
    from, with glossary IDs (and the particle glued to them) as wildcards.
    Output keeps the quote marks of the original and the order of the tagged
    part. The tagger can repeat text from `PREVIOUS CONTEXT` (#897), so counts
    need not agree and a repeated original is returned once.

    `original_text` is the whole novel while `tagged_part` is one part of it, so
    a short span can fit several originals (`“C_SUWAN_PRESENT, 괜찮아?”` fits
    `“엄마, 괜찮아?”` in chapter 1 as well as `“수완아, 괜찮아?”` in chapter 2).
    Spans with exactly one candidate anchor the part's region of the original;
    an ambiguous span resolves only inside that region, and is skipped, never
    guessed, when the part has no anchor or no candidate falls inside it.
    """
    if not original_text or not tagged_part:
        return []
    originals = _quoted_spans(original_text)
    tagged = _quoted_spans(tagged_part)
    if not originals or not tagged:
        return []

    original_inner = [inner for _, inner in originals]
    closing = {"“": "”", "‘": "’", '"': '"', "'": "'"}

    per_span = [_candidates(span, original_inner) for _, span in tagged]
    # Identical wording at several places is not ambiguous — any of them reads
    # the same — so only a span whose candidates disagree in text needs the region.
    anchors = [c[0] for c in per_span if len(c) == 1]
    # The part's spans sit within one part-length of its anchors. No anchor
    # leaves an empty region, so only unambiguous spans resolve.
    slack = len(tagged)
    lo, hi = (min(anchors) - slack, max(anchors) + slack) if anchors else (0, -1)

    result: list[str] = []
    seen: set[str] = set()
    cursor = 0
    for candidates in per_span:
        if not candidates:
            continue
        index = _resolve(candidates, lo, hi, cursor)
        if index is None:
            if len({original_inner[i] for i in candidates}) > 1:
                continue
            index = candidates[0]
        cursor = index + 1
        found = original_inner[index]
        if found in seen:
            continue
        seen.add(found)
        opening = original_text[originals[index][0]]
        result.append(f"{opening}{found}{closing[opening]}")
    return result


def annotate_glossary_id_leaks(
    scenes: list[dict], fields: tuple[str, ...] = ("dialogue", "internalThought")
) -> int:
    """Record glossary IDs left in `fields` (default `dialogue` / `internalThought`) on each clip (#937, #938).

    Sets `glossaryIdLeaks: {"dialogue": [...], ...}` on a clip
    that has any, listing only the field(s) that leak; a clean clip is left without
    the key (and loses a stale one). Warn-only: no text is retried or rewritten.
    Returns the number of clips with a leak, for the per-job log line.
    """
    leaking = 0
    for scene in scenes:
        for clip in scene.get("clips") or []:
            leaks = {
                field: ids
                for field in fields
                if (ids := find_glossary_ids(clip.get(field) or ""))
            }
            if leaks:
                clip["glossaryIdLeaks"] = leaks
                leaking += 1
            else:
                clip.pop("glossaryIdLeaks", None)
    return leaking


def _is_character_id(value: str) -> bool:
    match = _GLOSSARY_ID.fullmatch(value.strip())
    return bool(match) and value.strip().startswith("C_")


def _flag_non_ids(target: dict, values: list[object], allowed: set[str]) -> bool:
    """Set or clear `target["nonIdCharacters"]`; True when something was flagged."""
    bad = list(dict.fromkeys(
        str(v).strip() for v in values
        if v and str(v).strip()
        and (not _is_character_id(str(v)) or (allowed and str(v).strip() not in allowed))
    ))
    if bad:
        target["nonIdCharacters"] = bad
        return True
    target.pop("nonIdCharacters", None)
    return False


def annotate_non_id_characters(scenes: list[dict], source_text: str = "") -> int:
    """Record character-field values that are not this part's `C_` IDs (#954).

    Checks the scene-level `charactersFeatured` (it feeds `characterSummary`) and, per
    clip, `charactersFeatured`, `focusCharacter`, `speaker` and the keys of
    `characterEmotions`. A value is flagged when it is not a `C_` ID, or — when
    `source_text` carries `C_` tags — an ID the source never uses (a guessed `C_SUWAN`).
    Sets `nonIdCharacters: [...]` (deduped, first-appearance order) on the scene or clip
    that has any; a clean one loses a stale key. Warn-only: a plain name is never
    rewritten, since it cannot be mapped to one ID (`수완` is both `_PRESENT` and
    `_PAST`). Returns the number of clips flagged, for the job log.
    """
    allowed = {i for i in find_glossary_ids(source_text) if i.startswith("C_")}
    flagged = 0
    for scene in scenes:
        _flag_non_ids(scene, list(scene.get("charactersFeatured") or []), allowed)
        for clip in scene.get("clips") or []:
            values: list[object] = list(clip.get("charactersFeatured") or [])
            values += [clip.get("focusCharacter"), clip.get("speaker")]
            emotions = clip.get("characterEmotions")
            values += list(emotions) if isinstance(emotions, dict) else []
            flagged += _flag_non_ids(clip, values, allowed)
    return flagged

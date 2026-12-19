"""RC3-01 span tagging: the model points at references, the backend tags the original story, which never changes.

The A2 tag-only pass used to re-emit every chunk of the story with IDs in place of names. On 288 real sandbox
chunks, 49 of the 50 RC3 chunks came back with descriptions, common nouns, times or dialogue turned into IDs, or
with words changed (audit RC3-01). In span mode the model returns a list of references instead::

    {"references": [{"line": 12, "text": "나린은", "occurrence": 1, "id": "C_NARIN_PRESENT",
                     "kind": "name", "evidence": "…"}],
     "unresolved": [{"line": 40, "text": "그의", "occurrence": 1, "reason": "…"}]}

and this module checks each reference against the original chunk and the glossary and applies the ones that pass:

1. ``line`` is a numbered (non-empty) line of the chunk, as shown to the model; ``text`` is found in it as whole
   words, at least ``occurrence`` times. Model offsets are never used.
2. ``id`` is a glossary variant; a ``pronoun`` only for a CHARACTER.
3. The reference is not inside quotation marks (dialogue and thoughts stay as written).
4. The words end in an allowed form of that entity (``tag_fidelity``: its glossary name, a word of the name, a given
   name, a surname plus a given name, or for a character a pronoun), followed only by particles or punctuation.
   Words before the form ("시녀장" in "시녀장 마리를", "알람이 … 울리고 있는" before "핸드폰뿐이었다.") stay as
   written: only the form becomes the ID.
5. A pronoun only once the story has named the entity (in this chunk or before it), and never against a gender the
   glossary states (그녀 is not a man, 그 is not a woman).
6. Two references on overlapping words with different IDs are both rejected.

Accepted forms are replaced by their IDs from the end of the chunk backwards, so no offset shifts, and the result is
checked: putting each form back where its ID stands must give the original chunk byte for byte. If it does not, or
the reply cannot be read at all, the chunk stays the original text, untagged. Nothing here calls a model, and a
failed chunk is never sent again.

``derive_references`` turns a legacy rewritten chunk (the old tag-only output) into references, so the repair of old
output goes through exactly the same checks.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from app.core import english_text as en
from app.core import tag_fidelity as tf

KINDS = ("name", "alias", "title", "pronoun")
# The pronouns a glossary gender can contradict.
_PRONOUN_GENDER = {"그녀": "female", "그": "male", "그자": "male", "그놈": "male"}
# Quotation marks; each one toggles "inside quotes" within a line (Korean novels often close with the opening mark).
_QUOTES = set("“”\"＂‘’「」『』")
_PUNCTUATION = set(".,!?…~·:;'\"“”‘’)]}」』>》〉-—–")
_OPENING = set("([{<《〈-―—–")  # opening brackets, and the dash that opens a phone or message line
# Syllables of the particles and copula endings that can follow a name or a pronoun of two or more syllables.
# A word continues a form only through these, so "엘리사표" is not 엘리사 + a particle.
_PARTICLE_SYLLABLES = set("은는이가을를의에서게로으와과도만까지부터나랑한테께처럼보다야아여며고었였니라란뿐든요죠인던기엔써조차마저밖하큼선겐입")
# After a one-syllable form (the pronouns 그, 제, 저, or a one-syllable name such as 원) only whole particles count:
# "그날", "그때", "그만", "그야", "그나마", "제일", "저기" are words of their own.
_ONE_SYLLABLE_PARTICLES = frozenset({
    "", "는", "은", "가", "이", "를", "을", "의", "에", "에서", "에게", "에게는", "에게도", "에게서", "에게만", "에겐",
    "도", "와", "과", "와는", "과는", "와의", "과의", "랑", "이랑", "한테", "한테는", "한테도", "한테서", "조차",
    "마저", "까지", "처럼", "보다", "로서", "로서는", "으로서", "였다", "이었다", "였던", "이었던", "였기에",
    "이었기에", "였지만", "이었지만", "이다", "였고", "이었고",
})
# Invisible characters some texts put before a word ("\u200b리테가").
_INVISIBLE = "\u200b\u200c\u200d\u2060\ufeff"
_ID_TOKEN = re.compile(r"(?<![A-Za-z0-9_])[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+(?![A-Za-z0-9_])")


@dataclass
class Line:
    number: int
    start: int  # offset of the line in the chunk
    text: str


@dataclass
class ChunkResult:
    """What span tagging made of one chunk. ``text`` is what downstream reads."""

    text: str
    status: str  # "tagged" | "fallback_original"
    accepted: list[dict[str, Any]] = field(default_factory=list)
    rejected: list[dict[str, Any]] = field(default_factory=list)
    unresolved: list[dict[str, Any]] = field(default_factory=list)
    spans: list[dict[str, Any]] = field(default_factory=list)  # {start, end, form, id, kind}, offsets in the original
    reason: str | None = None  # why the chunk fell back

    def report(self, index: int) -> dict[str, Any]:
        reasons: dict[str, int] = {}
        for item in self.rejected:
            reasons[item["reason"]] = reasons.get(item["reason"], 0) + 1
        return {
            "index": index,
            "status": self.status,
            "reason": self.reason,
            "accepted": len(self.accepted),
            "rejected": len(self.rejected),
            "unresolved": len(self.unresolved),
            "rejectedByReason": reasons,
            "rejectedItems": self.rejected[:50],
            "unresolvedItems": self.unresolved[:50],
            "spans": self.spans,
        }


# --- lines -------------------------------------------------------------------------------------------------------


def numbered_lines(chunk: str) -> list[Line]:
    """The chunk's non-empty lines, numbered from 1, with their offsets (``\\r`` stays part of the line text)."""
    lines: list[Line] = []
    offset = 0
    for raw in chunk.split("\n"):
        if raw.strip():
            lines.append(Line(len(lines) + 1, offset, raw))
        offset += len(raw) + 1
    return lines


def render_lines(lines: list[Line]) -> str:
    return "\n".join(f"{line.number}| {line.text.rstrip()}" for line in lines)


_DOUBLE = set("“”\"＂「」『』")


def _is_letter_of_a_word(text: str, i: int, opened_by: str | None) -> bool:
    """A single mark that opens or closes nothing: the apostrophe of an English word ("didn't", "Elena’s", "the boys'
    room"), or English words quoted inside a line of speech ("He said 'go' to me")."""
    if text[i] not in "'’‘":
        return False
    before = "a" <= text[i - 1:i].lower() <= "z" if i else False
    after = "a" <= text[i + 1:i + 2].lower() <= "z"
    if opened_by in _DOUBLE:
        return before or after
    return text[i] != "‘" and before and (after or (opened_by is None and text[i + 1:i + 2] in ("", *" ,.;:!?")))


def _quoted_ranges(text: str) -> list[tuple[int, int]]:
    # A line that opens with a dash is speech too (phone calls, messages: "-이수아, 넌 …").
    if text.lstrip(" \t\u3000" + _INVISIBLE)[:1] in ("-", "―", "—", "–"):
        return [(0, len(text))]
    ranges: list[tuple[int, int]] = []
    start: int | None = None
    # A straight single quote is speech only in an English line, and only when it closes ("'I can't,' he thought.").
    single = "'" if "'" in text and en.is_english(text) else ""
    for i, ch in enumerate(text):
        if ch == "'" and (not single or (start is None and not re.search(r"'(?![A-Za-z])", text[i + 1:]))):
            continue
        if (ch in _QUOTES or ch == single) and not _is_letter_of_a_word(text, i, None if start is None else text[start]):
            if start is None:
                start = i
            else:
                ranges.append((start, i + 1))
                start = None
    if start is not None:  # an unclosed quote protects the rest of the line
        ranges.append((start, len(text)))
    return ranges


def _words(text: str) -> list[tuple[str, int]]:
    return [(m.group(0), m.start()) for m in re.finditer(r"\S+", text)]


# --- the glossary ------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Variant:
    id: str
    type: str
    gender: str | None
    entity: Any  # tag_fidelity._Entity


def _variants(glossary: Any) -> dict[str, _Variant]:
    out: dict[str, _Variant] = {}
    index = tf.glossary_index(glossary)
    for entity in glossary or []:
        if not isinstance(entity, dict):
            continue
        for variant in entity.get("variants") or []:
            if isinstance(variant, dict) and variant.get("id") in index:
                vid = str(variant["id"])
                gender = variant.get("gender") if variant.get("gender") in ("male", "female") else None
                out[vid] = _Variant(vid, str(entity.get("type") or "").upper(), gender, index[vid])
    return out


def named_entities(text: str, glossary: Any) -> list[str]:
    """Names of the glossary entities whose name appears in ``text`` (for the prompt's "named so far")."""
    seen: list[str] = []
    for entity in glossary or []:
        if isinstance(entity, dict) and entity.get("type") in ("CHARACTER", "character"):
            forms = tf._entity_forms("CHARACTER", str(entity.get("name") or ""))
            if any(_named_in(name, text) for name in forms.names) and entity.get("name") not in seen:
                seen.append(str(entity.get("name")))
    return seen


def _named_in(name: str, text: str) -> bool:
    if not name or name not in text:
        return False
    # An English name is a word of its own: "Ann" is not named by "Anna".
    return not name.isascii() or re.search(rf"(?<![A-Za-z]){re.escape(name)}(?![A-Za-z])", text) is not None


def variants_in_use(tagged: str, glossary: Any) -> dict[str, str]:
    """``{entity name: the variant ID used last}`` in a tagged chunk (the hint for the next chunk)."""
    owner = {
        str(v.get("id")): str(e.get("name"))
        for e in glossary or [] if isinstance(e, dict)
        for v in e.get("variants") or [] if isinstance(v, dict) and v.get("id")
    }
    last: dict[str, str] = {}
    for match in _ID_TOKEN.finditer(tagged or ""):
        if match.group(0) in owner:
            last[owner[match.group(0)]] = match.group(0)
    return last


def name_mentions(text: str, glossary: Any, types: tuple[str, ...] = ("ITEM",)) -> list[str]:
    """Variant IDs of the ``types`` entities named in ``text`` outside quotation marks, in reading order.

    Only entities with a single variant: a name alone cannot say which variant is meant. The same form and particle
    rules as a model reference (a word of the name followed only by particles), so "핸드폰을" names
    "나린의 핸드폰" and "핸드폰케이스" does not.
    """
    variants = [v for v in _variants(glossary).values() if v.type in types]
    count: dict[int, int] = {}
    for v in variants:
        count[id(v.entity)] = count.get(id(v.entity), 0) + 1
    single = [v for v in variants if count[id(v.entity)] == 1]
    found: list[str] = []
    if not single:
        return found
    for line in (text or "").split("\n"):
        quoted = _quoted_ranges(line)
        for word, start in _words(line):
            lead = len(word) - len(word.lstrip("".join(_OPENING) + _INVISIBLE))
            if any(a <= start + lead < b for a, b in quoted):
                continue
            for v in single:
                if v.id not in found and _form_at(word[lead:], v, "name") is not None:
                    found.append(v.id)
    return found


# --- the reply ---------------------------------------------------------------------------------------------------


def parse_reply(raw: Any) -> dict[str, Any] | None:
    """The model's JSON object, or None when it cannot be read. Never calls a model."""
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    fenced = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.S)
    if fenced:
        text = fenced.group(1)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        value = json.loads(text[start:end + 1])
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


# --- checking and applying ---------------------------------------------------------------------------------------


def _form_at(word_text: str, variant: _Variant, kind: str) -> tuple[str, str] | None:
    """``(form, particle)`` when ``word_text`` is one of the variant's forms followed only by particles."""
    entity = variant.entity
    if kind == "pronoun":
        forms = [f for f in entity.forms if f in entity.pronouns]
    else:
        forms = [f for f in entity.forms if f in entity.names]
    for form in forms:  # longest first
        if not word_text.startswith(form):
            continue
        rest = word_text[len(form):]
        core = rest.rstrip("".join(_PUNCTUATION))
        if len(form) == 1:
            # A bare 그 / 저 is far more often "that" before a noun ("그 순간", "저 남자") than a pronoun, so it needs a
            # particle; a bare 제 ("my") is always the pronoun.
            if not core and form in ("그", "저"):
                continue
            if core in _ONE_SYLLABLE_PARTICLES and all(c in _PUNCTUATION for c in rest[len(core):]):
                return form, rest
            continue
        if core in ("'s", "’s"):
            return form, rest  # an English possessive ("Narin’s")
        if all(c in _PARTICLE_SYLLABLES for c in core) and all(c in _PUNCTUATION for c in rest[len(core):]):
            return form, rest
    return None


def _matches(line: Line, text: str) -> list[tuple[int, int]]:
    """Every match of ``text`` in the line as whole words, offsets in the line. Models often leave the particle off
    the last word ("엘리사" for "엘리사의"), so when no whole-word match exists, the last word may be the start of a
    word; the form check then still requires that only particles follow."""
    target = text.split()
    if not target:
        return []
    words = _words(line.text)
    exact: list[tuple[int, int]] = []
    prefix: list[tuple[int, int]] = []
    strip = "".join(_QUOTES | _OPENING) + _INVISIBLE
    target = [target[0].lstrip(strip) or target[0], *target[1:]]
    for i in range(len(words) - len(target) + 1):
        seq = words[i:i + len(target)]
        # An opening quote or bracket glued to the first word does not stop a match: the dialogue check rejects it.
        first = seq[0][0].lstrip(strip) or seq[0][0]
        found = [first, *(w for w, _ in seq[1:])]
        if any(w != t for w, t in zip(found[:-1], target[:-1])):
            continue
        last_word, last_start = seq[-1]
        last = found[-1]
        span = (words[i][1], last_start + len(last_word))
        if last == target[-1]:
            exact.append(span)
        elif last.startswith(target[-1]):
            prefix.append(span)
    return exact or prefix


def _pick(matches: list[tuple[int, int]], occurrence: int) -> tuple[int, int] | None:
    """The ``occurrence``-th match; the only match when the model miscounted but nothing else could be meant."""
    if occurrence <= len(matches):
        return matches[occurrence - 1]
    return matches[0] if len(matches) == 1 else None


def _locate(line: Line, text: str, occurrence: int) -> tuple[int, int] | None:
    """Offsets (in the line) of the ``occurrence``-th match of ``text``."""
    return _pick(_matches(line, text), occurrence)


def _check(ref: Any, lines: dict[int, Line], variants: dict[str, _Variant], chunk: str, preceding: str):
    """``(accepted span dict, None)`` or ``(None, reason)`` for one reference."""
    if not isinstance(ref, dict):
        return None, "malformed"
    line_no, text, vid, kind = ref.get("line"), ref.get("text"), ref.get("id"), ref.get("kind")
    occurrence = ref.get("occurrence") or 1
    if not isinstance(line_no, int) or not isinstance(text, str) or not text.strip() or not isinstance(vid, str):
        return None, "malformed"
    if kind not in KINDS or not isinstance(occurrence, int) or occurrence < 1:
        return None, "malformed"
    line = lines.get(line_no)
    if line is None:
        return None, "line_missing"
    where = _locate(line, text, occurrence)
    if where is None and _matches(line, text):
        return None, "occurrence_missing"
    if where is None and kind != "pronoun":
        # Models often number a line one or two off. A name is accepted from a nearby line only when it is the one
        # match there; a pronoun never is (which "그" was meant is exactly what a wrong line would change).
        nearby = [(n, m) for n in range(line_no - 2, line_no + 3) if n != line_no and n in lines
                  for m in _matches(lines[n], text)]
        if len(nearby) == 1:
            (line_no, where), line = nearby[0], lines[nearby[0][0]]
    if where is None:
        return None, "text_not_found"
    variant = variants.get(vid)
    if variant is None:
        return None, "unknown_id"
    if kind == "pronoun" and variant.type != "CHARACTER":
        return None, "type_mismatch"
    start, end = where
    words = _words(line.text[start:end])
    # The first word of the text that holds a form: the form runs to the end of the text when it has spaces
    # ("로잘린 드 아나타를"), or is that one word with its particle. Every other word stays as written ("시녀장 마리를"
    # tags only "마리", "지훈 오빠가" only "지훈").
    for first_word, first_start in words:
        lead = len(first_word) - len(first_word.lstrip("".join(_OPENING | _QUOTES) + _INVISIBLE))
        found = _form_at(line.text[start + first_start + lead:end], variant, kind)  # the particle never holds a space
        if found is None:
            found = _form_at(first_word[lead:], variant, kind)
        if found is None:
            continue
        form, _particle = found
        form_start = line.start + start + first_start + lead
        break
    else:
        return None, "not_a_name" if kind != "pronoun" else "not_a_pronoun"
    in_line = form_start - line.start
    if any(a <= in_line < b for a, b in _quoted_ranges(line.text)):
        return None, "in_dialogue"
    if kind == "pronoun":
        if not tf._named_before(variant.entity, preceding, chunk[:form_start]):
            return None, "premature_identity"
        expected = _PRONOUN_GENDER.get(form)
        if expected and variant.gender and variant.gender != expected:
            return None, "gender_conflict"
    return {"start": form_start, "end": form_start + len(form), "form": form, "id": vid, "kind": kind,
            "line": line_no, "text": text}, None


def apply_references(chunk: str, reply: Any, glossary: Any, preceding_original: str = "") -> ChunkResult:
    """Check every reference in ``reply`` against ``chunk`` and the glossary, and tag the ones that pass."""
    parsed = parse_reply(reply)
    if parsed is None or not isinstance(parsed.get("references", []), list):
        return ChunkResult(text=chunk, status="fallback_original", reason="unreadable_reply")
    lines = {line.number: line for line in numbered_lines(chunk)}
    variants = _variants(glossary)
    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    for ref in parsed.get("references") or []:
        span, reason = _check(ref, lines, variants, chunk, preceding_original)
        if span is None:
            rejected.append({**({k: ref.get(k) for k in ("line", "text", "occurrence", "id", "kind")}
                                if isinstance(ref, dict) else {}), "reason": reason})
        else:
            accepted.append(span)
    accepted, conflicts = _resolve_overlaps(accepted)
    rejected.extend(conflicts)
    unresolved = [
        {k: u.get(k) for k in ("line", "text", "occurrence", "reason")}
        for u in parsed.get("unresolved") or [] if isinstance(u, dict)
    ]
    text = chunk
    for span in sorted(accepted, key=lambda s: s["start"], reverse=True):
        text = text[:span["start"]] + span["id"] + text[span["end"]:]
    spans = [{k: s[k] for k in ("start", "end", "form", "id", "kind")} for s in sorted(accepted, key=lambda s: s["start"])]
    if restore(text, spans) != chunk:
        return ChunkResult(text=chunk, status="fallback_original", reason="invariant_failed", rejected=rejected)
    return ChunkResult(text=text, status="tagged", accepted=accepted, rejected=rejected, unresolved=unresolved,
                       spans=spans)


def _resolve_overlaps(spans: list[dict[str, Any]]):
    kept: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    by_start = sorted(spans, key=lambda s: (s["start"], s["end"]))
    for span in by_start:
        clash = [k for k in kept if k["start"] < span["end"] and span["start"] < k["end"]]
        if not clash:
            kept.append(span)
            continue
        if all(k["id"] == span["id"] and (k["start"], k["end"]) == (span["start"], span["end"]) for k in clash):
            continue  # the same reference twice
        for k in clash:
            if k in kept:
                kept.remove(k)
                rejected.append({**{x: k[x] for x in ("line", "text", "id", "kind")}, "reason": "conflict"})
        rejected.append({**{x: span[x] for x in ("line", "text", "id", "kind")}, "reason": "conflict"})
    return kept, rejected


def restore(tagged: str, spans: list[dict[str, Any]]) -> str:
    """The original chunk: each ID in ``tagged`` put back as the form it replaced (``spans`` in original offsets)."""
    out: list[str] = []
    cursor = 0  # in tagged
    previous_end = 0  # in the original
    for span in sorted(spans, key=lambda s: s["start"]):
        gap = span["start"] - previous_end
        out.append(tagged[cursor:cursor + gap])
        cursor += gap
        if tagged[cursor:cursor + len(span["id"])] != span["id"]:
            return "\0"  # the ID is not where the map says: never equal to a chunk
        out.append(span["form"])
        cursor += len(span["id"])
        previous_end = span["end"]
    out.append(tagged[cursor:])
    return "".join(out)


# --- repairing legacy rewritten output ---------------------------------------------------------------------------


def derive_references(original: str, rewritten: str, glossary: Any) -> dict[str, Any]:
    """References implied by a legacy rewritten chunk, for ``apply_references`` to check like any model reply.

    Each ID the rewrite put where the original had one of the entity's forms becomes a reference to the original
    word(s); inside a stretch the checker rejects, the original words that start with a name of an ID the rewrite
    used there become references too. Pronoun, dialogue and particle rules are left to ``apply_references``.
    """
    lines = numbered_lines(original)
    index = tf.glossary_index(glossary)
    refs: list[dict[str, Any]] = []

    # Original words with their line, kept in reading order, for occurrence counting.
    words: list[tuple[str, int, int]] = []  # (word, line number, offset in the line)
    for line in lines:
        for word, offset in _words(line.text):
            words.append((word, line.number, offset))

    def occurrence_of(position: int, count: int) -> tuple[int, str, int]:
        line_no = words[position][1]
        text = " ".join(w for w, _, _ in words[position:position + count])
        same_line = [i for i, (_, n, _) in enumerate(words) if n == line_no]
        occ = 0
        for i in same_line:
            if i > position:
                break
            if " ".join(w for w, _, _ in words[i:i + count]) == text:
                occ += 1
        return line_no, text, occ

    a_norm = [tf.normalize(w) for w, _, _ in words]
    b_norm = [t for t in tf._TOKEN.findall(tf.normalize(rewritten)) if t != "\n"]
    matcher = tf._Matcher(index)
    for op, i1, i2, j1, j2 in tf.difflib.SequenceMatcher(None, a_norm, b_norm, autojunk=False).get_opcodes():
        if op == "equal" or i1 == i2 or j1 == j2:
            continue
        b_span = b_norm[j1:j2]
        ids = [m.group(1) for t in b_span for m in tf._ID_PATTERN.finditer(t) if m.group(1) in index]
        if not ids:
            continue
        # Per original line, so a reference never spans a line break.
        groups: list[list[int]] = []
        for i in range(i1, i2):
            if groups and words[groups[-1][-1]][1] == words[i][1]:
                groups[-1].append(i)
            else:
                groups.append([i])
        explained = len(groups) == 1 and matcher.match(" ".join(a_norm[i1:i2]), b_span)
        if explained:
            stretch_positions = groups[0]
            offsets, cursor = [], 0
            for i in stretch_positions:
                offsets.append(cursor)
                cursor += len(a_norm[i]) + 1
            for vid, form, at in matcher.used:
                first = max(k for k, o in enumerate(offsets) if o <= at)
                end_at = at + len(form)
                last = max(k for k, o in enumerate(offsets) if o < end_at)
                position = stretch_positions[first]
                line_no, text, occ = occurrence_of(position, last - first + 1)
                kind = "pronoun" if form in index[vid].pronouns else "name"
                refs.append({"line": line_no, "text": text, "occurrence": occ, "id": vid, "kind": kind})
            continue
        for group in groups:
            for i in group:
                for vid in dict.fromkeys(ids):
                    if any(a_norm[i].startswith(name) for name in index[vid].names):
                        line_no, text, occ = occurrence_of(i, 1)
                        refs.append({"line": line_no, "text": text, "occurrence": occ, "id": vid, "kind": "name"})
                        break
    return {"references": refs, "unresolved": []}


def repair(original: str, rewritten: str, glossary: Any, preceding_original: str = "") -> ChunkResult:
    """The original chunk with only the verifiable tags of a legacy rewrite; every other change is undone."""
    return apply_references(original, derive_references(original, rewritten, glossary), glossary, preceding_original)


def summarize(reports: list[dict[str, Any]]) -> dict[str, Any]:
    """Totals over per-chunk reports, for the job and the IdConverter doc."""
    reasons: dict[str, int] = {}
    for report in reports:
        for reason, n in (report.get("rejectedByReason") or {}).items():
            reasons[reason] = reasons.get(reason, 0) + n
    return {
        "chunks": len(reports),
        "chunksTagged": sum(1 for r in reports if r.get("status") == "tagged"),
        "chunksFallback": [r["index"] for r in reports if r.get("status") == "fallback_original"],
        "accepted": sum(r.get("accepted", 0) for r in reports),
        "rejected": sum(r.get("rejected", 0) for r in reports),
        "unresolved": sum(r.get("unresolved", 0) for r in reports),
        "rejectedByReason": reasons,
    }

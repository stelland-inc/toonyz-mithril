"""Step 3 M1, unit U1: the text context of a story quote, and the binding of a script run to its original text.

Pure: no I/O, wired into nothing. The owner's decisions it follows (slice plan, section 5):

- **D-1 (b)** (confirmed 2026-11-26): a story quote is checked against the episode's original text, cut into the same part
  and split by the same rule as the script run it comes from. A run gives story evidence only when the server has checked,
  by content, that the run's tagged text is that original with words replaced by IDs and nothing else changed. A paragraph
  is named by its **text context** (project, the original part's digest, the split rule) and its number.
- **U-2** (confirmed 2026-11-26): an episode is a project. The project ID is the logical identity; a text context always
  belongs to exactly one project. This module makes text contexts only; a confirmation's episode is a project ID, made
  elsewhere.
- **U1 authorization** (2026-11-26): the context is written ``tx-{l|b}-{64 hex digest}-{projectId}``. M1-1's evidence field
  holds at most 128 characters, so a project ID longer than 58 characters fails closed. A run tagged in repair mode fails
  safely: no missing span map is rebuilt by comparing texts.

**A binding** (condition C4) is verified only when every check passes:

1. the run's tagged text is the one its run recorded (SHA-256 of its UTF-8 bytes);
2. the run was written from the story that is applied now (its ``sourceRevision``);
3. the conversion is span-tagged, and every chunk has its report, with every replaced word. A replaced word is what span
   tagging writes: a word with a letter or digit, no space at either end, no line break, as long as its place, and
   neither the start of its ID nor starting with it, for an ID of at most ``MAX_ID`` characters. Putting each word back where its ID stands must give a text whose
   words stand exactly at their places;
4. the original rebuilt from all chunks is the stored original: for a one-file story the file, whose SHA-256 is the
   applied ``sourceRevision``; for a Single Chapter story the chapter files in their analysed order, whose IDs make the
   ``sourceRevision`` (``sha256("chapters:" + ids)``, as the Story setup page writes it);
5. the run's tagged text is found in the conversion, at most ``MAX_PLACES`` times with no edge inside an ID (and at most
   ``MAX_MATCHES`` times in all), and every such place gives
   **one and the same** original. Two different originals behind the same tagged text (a name and a pronoun replaced by
   one ID) are refused. A part's position is never used;
6. the original part and the tagged text, split by the run's rule, have the same paragraphs, pair by pair: each tagged
   paragraph is its original paragraph with the map's words swapped for their IDs, in order, and nothing else.

Everything that fails is returned as a verdict with its reason, never raised: the caller decides what to store. A read the
caller could not make is the caller's, and is never passed in as a missing object.
"""

from __future__ import annotations

import bisect
import hashlib
import re
from collections.abc import Iterator
from typing import Any

from app.core import rc3_script, span_tagging
from app.core import rc3_step3_facts as facts

SCHEMA = "rc3.source.binding.v1"
VERIFIED, UNVERIFIED = "verified", "unverified"

# Why a binding is not verified.
INPUT = "INPUT"
PROJECT_ID = "PROJECT_ID"
PROJECT_ID_TOO_LONG = "PROJECT_ID_TOO_LONG"
SPLIT = "SPLIT"
TAGGED_DIGEST = "TAGGED_DIGEST"
STORY_UNKNOWN = "STORY_UNKNOWN"
STORY_CHANGED = "STORY_CHANGED"
NOT_SPAN_TAGGED = "NOT_SPAN_TAGGED"
REPAIR_MODE = "REPAIR_MODE"
REPORT_INCOMPLETE = "REPORT_INCOMPLETE"
RESTORE_FAILED = "RESTORE_FAILED"
ORIGINAL_DIGEST = "ORIGINAL_DIGEST"
CHAPTERS_CHANGED = "CHAPTERS_CHANGED"
ORIGINAL_MISMATCH = "ORIGINAL_MISMATCH"
PART_NOT_FOUND = "PART_NOT_FOUND"
AMBIGUOUS_PART = "AMBIGUOUS_PART"
PARAGRAPHS = "PARAGRAPHS"
REASONS = (INPUT, PROJECT_ID, PROJECT_ID_TOO_LONG, SPLIT, TAGGED_DIGEST, STORY_UNKNOWN, STORY_CHANGED, NOT_SPAN_TAGGED,
           REPAIR_MODE, REPORT_INCOMPLETE, RESTORE_FAILED, ORIGINAL_DIGEST, CHAPTERS_CHANGED, ORIGINAL_MISMATCH,
           PART_NOT_FOUND, AMBIGUOUS_PART, PARAGRAPHS)

SPAN_MODE, REPAIR = "span", "repair"
FILE, CHAPTERS = "file", "chapters"
CHAPTER, CHAPTER_CONTENT = "chapter", "chapterContent"
TAGGED, FALLBACK = "tagged", "fallback_original"
# A part found at more places than this is refused: no real part repeats so often.
MAX_PLACES = 100
# The search stops, refused, after this many matches of any kind (also inside IDs), so crafted input cannot keep it busy.
MAX_MATCHES = 10_000
# An ID longer than this is no glossary ID.
MAX_ID = 128

# --- the text context ----------------------------------------------------------------------------

_LETTER = {rc3_script.PARAGRAPH_SPLIT_LINE: "l", rc3_script.PARAGRAPH_SPLIT_BLANK: "b"}
_SPLIT_OF = {letter: split for split, letter in _LETTER.items()}
MAX_CONTEXT = 128  # M1-1's evidence field (``rc3_step3_facts.EPISODE``)
MAX_PROJECT_ID = MAX_CONTEXT - len("tx-l-") - 64 - len("-")  # 58
DIGEST = re.compile(r"[0-9a-f]{64}")
# A project ID as the planner accepts it (Firestore keeps ``__…__`` for itself), at most 128 characters.
_PROJECT_FORM = re.compile(r"(?!__[A-Za-z0-9_-]*__\Z)[A-Za-z0-9_-]{1,128}")
_CONTEXT = re.compile(r"tx-([lb])-([0-9a-f]{64})-([A-Za-z0-9_-]+)")
# A Single Chapter file's ID, as the upload route accepts it (``src/app/api/mithril/s3/text/route.ts``): never a comma.
_CHAPTER_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
_PROJECT_MESSAGE = {PROJECT_ID: "this is no project ID",
                    PROJECT_ID_TOO_LONG: f"a project ID has at most {MAX_PROJECT_ID} characters in a text context"}


class ContextError(ValueError):
    """A text context that cannot be made or read. ``code`` names the rule."""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code


def text_digest(text: str) -> str:
    """SHA-256 of a text's exact UTF-8 bytes, as the run records its own (``source.textDigest``)."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _storable(text: Any) -> bool:
    """A string that can be written as UTF-8 (a lone surrogate cannot)."""
    if not isinstance(text, str):
        return False
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _project_problem(project_id: Any) -> str | None:
    if not isinstance(project_id, str) or not _PROJECT_FORM.fullmatch(project_id):
        return PROJECT_ID
    if len(project_id) > MAX_PROJECT_ID:
        return PROJECT_ID_TOO_LONG
    return None


def _letter(split: Any) -> str | None:
    return _LETTER.get(split) if isinstance(split, str) else None


def make_context(project_id: Any, split: Any, digest: Any) -> str:
    """``tx-{l|b}-{digest}-{projectId}``: the text context of one original part, split by one rule, in one project."""
    problem = _project_problem(project_id)
    if problem:
        raise ContextError(problem, _PROJECT_MESSAGE[problem])
    letter = _letter(split)
    if letter is None:
        raise ContextError(SPLIT, "a split rule is line or blank")
    if not isinstance(digest, str) or not DIGEST.fullmatch(digest):
        raise ContextError("DIGEST", "a digest is 64 lowercase hex characters")
    return f"tx-{letter}-{digest}-{project_id}"


def parse_context(value: Any) -> tuple[str, str, str]:
    """``(project_id, split, digest)`` of a text context; refused when it is none."""
    found = _CONTEXT.fullmatch(value) if isinstance(value, str) else None
    if found is None or _project_problem(found.group(3)) is not None:
        raise ContextError("CONTEXT", "this is no text context")
    return found.group(3), _SPLIT_OF[found.group(1)], found.group(2)


def is_context(value: Any) -> bool:
    """Whether ``value`` is written as a text context. Its form alone does not say it is one: a store accepts a context
    only from a verified binding it has read, never because a value looks like one."""
    try:
        parse_context(value)
    except ContextError:
        return False
    return True


# --- the binding ---------------------------------------------------------------------------------


def _refused(reason: str, detail: str = "") -> dict[str, Any]:
    return {"schema": SCHEMA, "status": UNVERIFIED, "reason": reason, "detail": detail}


def _word_ok(form: Any, id_: Any, start: int, stop: int) -> bool:
    """A replaced word as span tagging writes one (section 3 of the module text)."""
    return (isinstance(form, str) and isinstance(id_, str) and len(id_) <= MAX_ID
            and span_tagging._ID_TOKEN.fullmatch(id_) is not None and len(form) == stop - start and form == form.strip() and "\n" not in form and "\r" not in form
            and any(c.isalnum() for c in form) and not id_.startswith(form) and not form.startswith(id_))


def _spans_of(report: Any, index: int) -> list[dict[str, Any]] | None:
    """A chunk's replaced words, checked for shape and order; None when the report cannot be trusted."""
    if not isinstance(report, dict) or type(report.get("index")) is not int or report["index"] != index:
        return None
    spans = report.get("spans")
    if report.get("status") not in (TAGGED, FALLBACK) or not isinstance(spans, list) or (
            report["status"] == FALLBACK and spans):
        return None
    out: list[dict[str, Any]] = []
    end = 0
    for span in spans:
        if not isinstance(span, dict):
            return None
        start, stop, form, id_ = span.get("start"), span.get("end"), span.get("form"), span.get("id")
        if type(start) is not int or type(stop) is not int or not end <= start < stop or not _word_ok(form, id_, start, stop):
            return None
        out.append({"start": start, "end": stop, "form": form, "id": id_})
        end = stop
    return out


def _tag(original: str, spans: list[dict[str, Any]]) -> str:
    """The tagged text: each replaced word of ``original`` swapped for its ID."""
    out, cursor = [], 0
    for span in spans:
        out.append(original[cursor:span["start"]])
        out.append(span["id"])
        cursor = span["end"]
    out.append(original[cursor:])
    return "".join(out)


def _restored(tagged: str, spans: list[dict[str, Any]]) -> str | None:
    """The original of a tagged text whose words stand exactly at their places; None when they do not."""
    original = span_tagging.restore(tagged, spans)
    if any(original[s["start"]:s["end"]] != s["form"] for s in spans):
        return None  # span_tagging's failure mark "\0" holds no word either
    return original


class _Conversion:
    """The conversion as one text: tagged and original, and where each ID stands in both."""

    def __init__(self) -> None:
        self.tagged: list[str] = []
        self.original: list[str] = []
        self.t_len = 0
        self.o_len = 0
        self.spans: list[tuple[int, int, int, int, str, str]] = []  # tagged start, end; original start, end; form; id

    def add(self, tagged: str, original: str, spans: list[dict[str, Any]]) -> None:
        shift = 0  # tagged minus original, inside the chunk
        for span in spans:
            t_start = self.t_len + span["start"] + shift
            self.spans.append((t_start, t_start + len(span["id"]), self.o_len + span["start"], self.o_len + span["end"],
                               span["form"], span["id"]))
            shift += len(span["id"]) - len(span["form"])
        self.tagged.append(tagged)
        self.original.append(original)
        self.t_len += len(tagged)
        self.o_len += len(original)

    def finish(self) -> None:
        self.t_text = "".join(self.tagged)
        self.o_text = "".join(self.original)
        self._t_starts = [s[0] for s in self.spans]
        self._o_starts = [s[2] for s in self.spans]

    def to_original(self, at: int) -> int | None:
        """The original place of a tagged place; None inside an ID, where no word of the story begins or ends."""
        k = bisect.bisect_right(self._t_starts, at) - 1
        if k < 0:
            return at
        t_start, t_end, o_start, o_end = self.spans[k][:4]
        if at == t_start:
            return o_start
        if at < t_end:
            return None
        return o_end + (at - t_end)

    def to_tagged(self, at: int) -> int | None:
        """The tagged place of an original place; None inside a replaced word."""
        k = bisect.bisect_right(self._o_starts, at) - 1
        if k < 0:
            return at
        t_start, t_end, o_start, o_end = self.spans[k][:4]
        if at == o_start:
            return t_start
        if at < o_end:
            return None
        return t_end + (at - o_end)

    def inside(self, t_from: int, t_to: int) -> list[tuple[int, int, int, int, str, str]]:
        """The replaced words inside a tagged stretch whose ends are not inside an ID."""
        return self.spans[bisect.bisect_left(self._t_starts, t_from):bisect.bisect_left(self._t_starts, t_to)]

    def part_spans(self, t_from: int, t_to: int) -> list[dict[str, Any]]:
        """The replaced words inside a tagged stretch, in the original part's own places."""
        o_from = self.to_original(t_from)
        return [{"start": o_s - o_from, "end": o_e - o_from, "form": form, "id": id_}
                for _, _, o_s, o_e, form, id_ in self.inside(t_from, t_to)]


def _occurrences(text: str, inside: str) -> Iterator[int]:
    """Where ``text`` starts in ``inside``, overlapping ones too."""
    at = inside.find(text)
    while at != -1:
        yield at
        at = inside.find(text, at + 1)


def _paragraphs_match(originals: list[dict[str, str]], tagged: list[dict[str, str]], spans: list[dict[str, Any]]) -> bool:
    """Whether each tagged paragraph is its original paragraph with the map's words, in order, swapped for their IDs, and
    every word of the map is inside one paragraph. Linear: one walk over both texts."""
    if len(originals) != len(tagged):
        return False
    k = 0
    for o_paragraph, t_paragraph in zip(originals, tagged):
        o, t, i, j = o_paragraph["text"], t_paragraph["text"], 0, 0
        while i < len(o) or j < len(t):
            if k < len(spans) and o.startswith(spans[k]["form"], i) and t.startswith(spans[k]["id"], j):
                i, j, k = i + len(spans[k]["form"]), j + len(spans[k]["id"]), k + 1
            elif i < len(o) and j < len(t) and o[i] == t[j]:
                i, j = i + 1, j + 1
            else:
                return False
    return k == len(spans)


def bind(*, project_id: Any, run_text: Any, run_text_digest: Any, run_source_revision: Any, split: Any,
         story_revision: Any, conversion: Any, origin: Any) -> dict[str, Any]:
    """The binding of one script run to its original part, verified or refused with its reason.

    - ``run_text``, ``run_text_digest``, ``run_source_revision``, ``split``: the run's stored tagged text, and its run
      document's ``source.textDigest``, ``source.sourceRevision`` and ``source.paragraphSplit``;
    - ``story_revision``: ``idConverter/data.sourceRevision`` as it is now;
    - ``conversion``: ``{"mode": "span" | "repair" | None, "chunks": [{"text", "report"}, …]}``, the tagged chunks of the
      current conversion job and each one's tag report, in chunk order;
    - ``origin``: ``{"kind": "file", "text"}`` for a one-file story, or ``{"kind": "chapters", "chapters": [{"id", "text"},
      …]}`` for a Single Chapter story, in the analysed order.
    """
    problem = _project_problem(project_id)
    if problem:
        return _refused(problem)
    if _letter(split) is None:
        return _refused(SPLIT)
    if not _storable(run_text) or not run_text or not isinstance(run_text_digest, str):
        return _refused(INPUT, "the run's tagged text and its digest")
    if text_digest(run_text) != run_text_digest:
        return _refused(TAGGED_DIGEST)
    if not isinstance(run_source_revision, str) or not run_source_revision:
        return _refused(STORY_UNKNOWN)
    if run_source_revision != story_revision:
        return _refused(STORY_CHANGED)
    if not isinstance(conversion, dict) or not isinstance(conversion.get("chunks"), list):
        return _refused(INPUT, "the conversion")
    if conversion.get("mode") == REPAIR:
        return _refused(REPAIR_MODE)
    if conversion.get("mode") != SPAN_MODE:
        return _refused(NOT_SPAN_TAGGED)
    if not conversion["chunks"]:
        return _refused(REPORT_INCOMPLETE, "no chunks")

    whole = _Conversion()
    for index, chunk in enumerate(conversion["chunks"]):
        tagged = chunk.get("text") if isinstance(chunk, dict) else None
        spans = _spans_of(chunk.get("report") if isinstance(chunk, dict) else None, index)
        if not isinstance(tagged, str) or spans is None:
            return _refused(REPORT_INCOMPLETE, f"chunk {index}")
        original = _restored(tagged, spans)
        if original is None:
            return _refused(RESTORE_FAILED, f"chunk {index}")
        whole.add(tagged, original, spans)
    whole.finish()

    regions = _regions(whole, origin, story_revision)
    if isinstance(regions, str):
        return _refused(regions)

    # Every place the run's text stands with no edge inside an ID, and the original each one gives. Only such places count
    # towards the limit, which bounds the work (independent re-review, findings A and B).
    found: dict[str, list[dict[str, Any]]] = {}
    first: dict[str, tuple[int, int]] = {}
    count = matches = 0
    for kind, ref, t_from, t_to, exact in regions:
        starts = ([t_from] if whole.t_text[t_from:t_to] == run_text else []) if exact else _occurrences(run_text, whole.t_text)
        for s in starts:
            matches += 1
            if matches > MAX_MATCHES:
                return _refused(AMBIGUOUS_PART, f"more than {MAX_MATCHES} matches")
            e = s + len(run_text)
            o_s, o_e = whole.to_original(s), whole.to_original(e)
            if o_s is None or o_e is None:
                continue
            count += 1
            if count > MAX_PLACES:
                return _refused(AMBIGUOUS_PART, f"more than {MAX_PLACES} places")
            part = whole.o_text[o_s:o_e]
            first.setdefault(part, (s, e))
            found.setdefault(part, []).append({"kind": kind, "ref": ref, "start": o_s, "end": o_e})
    content = _chapter_content(whole, origin, run_text)
    if content is not None:
        found.setdefault(content, []).append({"kind": CHAPTER_CONTENT, "ref": None, "start": 0, "end": len(content)})
    if not found:
        return _refused(PART_NOT_FOUND)
    if len(found) > 1:
        return _refused(AMBIGUOUS_PART, f"{len(found)} different originals")
    (part, places), = found.items()

    spans = whole.part_spans(*first[part]) if part in first else _content_spans(whole, origin)
    if _restored(run_text, spans) != part:
        return _refused(RESTORE_FAILED, "the part")

    original_paragraphs = rc3_script.split_paragraphs(part, split)
    if not _paragraphs_match(original_paragraphs, rc3_script.split_paragraphs(run_text, split), spans):
        return _refused(PARAGRAPHS)

    digest = text_digest(part)
    return {
        "schema": SCHEMA,
        "status": VERIFIED,
        "reason": None,
        "context": make_context(project_id, split, digest),
        "digest": digest,
        "split": split,
        "paragraphs": len(original_paragraphs),
        "fingerprints": [facts.paragraph_fingerprint(p["text"]) for p in original_paragraphs],
        "map": spans,
        "origin": {"kind": origin["kind"], "sourceRevision": story_revision, "places": places},
        "tagged": {"digest": run_text_digest, "chunks": len(conversion["chunks"])},
    }


def _regions(whole: _Conversion, origin: Any, story_revision: Any) -> list[tuple[str, Any, int, int, bool]] | str:
    """Where the run's text may stand, ``(kind, ref, tagged from, tagged to, whole only)``, once the rebuilt original is
    checked against the stored one; or the reason it is not."""
    if not isinstance(origin, dict):
        return INPUT
    if origin.get("kind") == FILE:
        text = origin.get("text")
        if not _storable(text):
            return INPUT
        if text_digest(text) != story_revision:
            return ORIGINAL_DIGEST
        if whole.o_text != text:
            return ORIGINAL_MISMATCH
        return [(FILE, None, 0, len(whole.t_text), False)]
    chapters = origin.get("chapters")
    if origin.get("kind") != CHAPTERS or not isinstance(chapters, list) or not chapters or not all(
            isinstance(c, dict) and isinstance(c.get("id"), str) and _CHAPTER_ID.fullmatch(c["id"]) and _storable(c.get("text"))
            for c in chapters):
        return INPUT
    if text_digest("chapters:" + ",".join(c["id"] for c in chapters)) != story_revision:
        return CHAPTERS_CHANGED
    if whole.o_text != "".join(c["text"] for c in chapters):
        return ORIGINAL_MISMATCH
    ends, o_at = [0], 0
    for chapter in chapters:
        o_at += len(chapter["text"])
        ends.append(o_at)
    edges = [whole.to_tagged(at) for at in ends]
    if None in edges:
        return ORIGINAL_MISMATCH  # a chapter cannot end inside a replaced word
    return [(CHAPTER, c["id"], edges[n], edges[n + 1], True) for n, c in enumerate(chapters)]


def _chapter_texts(whole: _Conversion, origin: dict[str, Any]) -> list[tuple[str, str, int, int]]:
    """``(tagged, original, tagged from, tagged to)`` of each chapter that has text, in order (the Story setup page leaves
    out the empty ones). Called once the chapters are checked."""
    out, o_at = [], 0
    for chapter in origin["chapters"]:
        o_to = o_at + len(chapter["text"])
        t_from, t_to = whole.to_tagged(o_at), whole.to_tagged(o_to)
        if t_from != t_to:
            out.append((whole.t_text[t_from:t_to], chapter["text"], t_from, t_to))
        o_at = o_to
    return out


def _chapter_content(whole: _Conversion, origin: dict[str, Any], run_text: str) -> str | None:
    """The original of the chapter document (the chapters' tagged texts joined by a blank line) when it is the run's."""
    if origin["kind"] != CHAPTERS:
        return None
    texts = _chapter_texts(whole, origin)
    if len(texts) < 2 or "\n\n".join(t[0] for t in texts) != run_text:
        return None
    return "\n\n".join(t[1] for t in texts)


def _content_spans(whole: _Conversion, origin: dict[str, Any]) -> list[dict[str, Any]]:
    """The replaced words of the chapter document, in its own places."""
    spans, o_shift = [], 0
    for _, original, t_from, t_to in _chapter_texts(whole, origin):
        spans += [{**s, "start": s["start"] + o_shift, "end": s["end"] + o_shift} for s in whole.part_spans(t_from, t_to)]
        o_shift += len(original) + 2
    return spans

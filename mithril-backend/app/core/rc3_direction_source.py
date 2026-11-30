"""E-02 (roadmap SC-1, decision D9, the 03 part): the source paragraphs a script's scenes cite, for Direction (03).

Pure: no provider, Firestore or S3 call. Behind ``rc4_direction_source_paragraphs_enabled`` (off by default; off never
calls this module).

**What is sent.** A scene cites paragraphs through its own ``source_refs`` and its beats' ``source_refs`` (the
paragraph IDs ``P0001``… of ``rc3_script.split_paragraphs``). 03 receives exactly the paragraphs some scene cites,
once each, in story order (the source's order), each with its ID, the scenes that cite it and its text. Nothing else
of the story is sent: a paragraph no scene cites is never in the request, and a cited ID the source does not have is
left out (and recorded). A scene that cites nothing gets nothing; when no scene cites a known paragraph, nothing is
sent at all and the request is the one sent with the switch off.

**Size budget, measured as sent.** The block, serialized the way the request is (``json.dumps``, non-ASCII kept), is
at most ``MAX_BLOCK_CHARS`` characters: the IDs, the scene lists, the keys and every escape count, not only the text.
One paragraph's text is at most ``MAX_PARAGRAPH_CHARS``. The texts get the room left after the block's frame (every
entry with an empty text and a truncation mark) and after their own JSON escapes. When the cited texts do not fit,
every paragraph is still sent with its ID, and the longest are cut to one shared length, the largest that fits (water
filling): a paragraph shorter than that length is sent whole, every longer one is cut to its first ``cutTo``
characters and marked ``"truncated": true``. So the cut falls on the longest paragraphs first and evenly, and a short
line of dialogue is never cut to make room for a long one. When even the frame does not fit (hundreds of cited
paragraphs), nothing is sent (``over_budget``) rather than a list of IDs without text.

**Integrity.** When the run recorded how many paragraphs its source had (``source.paragraphCount``) and the stored
text now splits into a different number, the IDs may no longer point at the same text: nothing is sent
(``source_mismatch``). A source that cannot be read sends nothing either (``unavailable``). The job never fails for it.
"""

from __future__ import annotations

import json
from typing import Any

VERSION = "e02.v1"
# The 03 user payload's key for the block, and the direction doc's key for what was sent.
PAYLOAD_KEY = "source_paragraphs"
RECORD_KEY = "sourceParagraphs"
# Characters as Python string length (code points), the way Korean text is cut. The block's limit is on its serialized
# form, so it bounds what 03's user text grows by (plus the key, ``SEPARATOR_CHARS``).
MAX_BLOCK_CHARS = 12000
MAX_PARAGRAPH_CHARS = 2000
# ``, "source_paragraphs": `` between the five inputs and the block in the sent JSON.
SEPARATOR_CHARS = len(', "' + PAYLOAD_KEY + '": ')

SENT = "sent"
NONE_CITED = "none_cited"
UNAVAILABLE = "unavailable"
SOURCE_MISMATCH = "source_mismatch"
OVER_BUDGET = "over_budget"


def sent_size(value: Any) -> int:
    """Characters ``value`` takes in the request: ``json.dumps`` as ``call_stage`` sends it."""
    return len(json.dumps(value, ensure_ascii=False))


def _escapes(text: str) -> int:
    """Characters JSON escaping adds to ``text`` (quotes, backslashes, line breaks, control characters)."""
    return sent_size(text) - 2 - len(text)


def _refs(value: Any) -> list[str]:
    return [ref for ref in value if isinstance(ref, str)] if isinstance(value, list) else []


def scene_citations(script: dict[str, Any]) -> dict[str, list[str]]:
    """Each scene's cited paragraph IDs: the scene's ``source_refs``, then each beat's, first seen, no repeats.

    Scenes that cite nothing are left out. Read leniently: a missing or malformed field cites nothing.
    """
    out: dict[str, list[str]] = {}
    for scene in (script or {}).get("scenes") or []:
        if not isinstance(scene, dict):
            continue
        refs: list[str] = []
        for ref in [*_refs(scene.get("source_refs")),
                    *(r for beat in scene.get("beats") or [] if isinstance(beat, dict)
                      for r in _refs(beat.get("source_refs")))]:
            if ref not in refs:
                refs.append(ref)
        if refs:
            out[str(scene.get("scene_id"))] = refs
    return out


def cut_length(lengths: list[int], total: int, per: int = MAX_PARAGRAPH_CHARS) -> int | None:
    """The one length the longest texts are cut to, or ``None`` when every text fits whole.

    The largest ``c <= per`` with ``sum(min(n, c)) <= total``. Ascending, a text is kept whole while every text left
    could be at least as long as it; the first one that cannot sets the shared length for itself and all after it.
    The capped texts are over the total here, so that first one always exists before the list ends.
    """
    capped = [min(n, per) for n in lengths]
    if sum(capped) <= total:
        return per if any(n > per for n in lengths) else None
    ordered = sorted(capped)
    remaining, index = total, 0
    while ordered[index] * (len(ordered) - index) <= remaining:
        remaining -= ordered[index]
        index += 1
    return remaining // (len(ordered) - index)


def build(
    script: dict[str, Any],
    paragraphs: list[dict[str, str]] | None,
    recorded_count: Any = None,
    *,
    budget: int = MAX_BLOCK_CHARS,
    per: int = MAX_PARAGRAPH_CHARS,
) -> tuple[list[dict[str, Any]] | None, dict[str, Any]]:
    """The block for 03 (``None`` = send nothing) and the record of what was sent, for the direction doc.

    ``paragraphs`` is the run's source split by the run's own rule; ``None`` when it could not be read.
    ``recorded_count`` is the run's ``source.paragraphCount`` (checked only when it is an int).
    """
    record: dict[str, Any] = {
        "version": VERSION,
        "status": NONE_CITED,
        "paragraphIds": [],
        "truncated": [],
        "unknownRefs": [],
        "cutTo": None,
        "chars": 0,
        "blockChars": 0,
        "budget": {"blockChars": budget, "paragraphChars": per},
    }
    if paragraphs is None:
        return None, {**record, "status": UNAVAILABLE}
    if isinstance(recorded_count, int) and not isinstance(recorded_count, bool) and recorded_count != len(paragraphs):
        return None, {**record, "status": SOURCE_MISMATCH,
                      "paragraphCount": {"recorded": recorded_count, "found": len(paragraphs)}}
    order = {p["id"]: n for n, p in enumerate(paragraphs)}
    citing: dict[str, list[str]] = {}
    unknown: list[str] = []
    for scene_id, refs in scene_citations(script).items():
        for ref in refs:
            if ref not in order:
                if ref not in unknown:
                    unknown.append(ref)
                continue
            # A scene's refs are already without repeats (scene_citations), so each scene is listed once.
            citing.setdefault(ref, []).append(scene_id)
    record["unknownRefs"] = unknown
    if not citing:
        return None, record
    cited = sorted(citing, key=order.__getitem__)
    texts = {ref: paragraphs[order[ref]]["text"] for ref in cited}
    frame = sent_size([{"id": ref, "scene_ids": citing[ref], "text": "", "truncated": True} for ref in cited])
    room = budget - frame - sum(_escapes(texts[ref]) for ref in cited)
    if room < 0:
        return None, {**record, "status": OVER_BUDGET, "frameChars": frame, "citedIds": cited}
    cut = cut_length([len(texts[ref]) for ref in cited], room, per)
    block: list[dict[str, Any]] = []
    for ref in cited:
        text = texts[ref]
        entry: dict[str, Any] = {"id": ref, "scene_ids": citing[ref], "text": text}
        if cut is not None and len(text) > cut:
            entry["text"] = text[:cut]
            entry["truncated"] = True
            record["truncated"].append(ref)
        block.append(entry)
    record.update({
        "status": SENT,
        "paragraphIds": cited,
        "cutTo": cut,
        "chars": sum(len(entry["text"]) for entry in block),
        "blockChars": sent_size(block),
    })
    return block, record

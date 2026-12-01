"""E-02 (roadmap SC-1, decision D9, the 03 part): the source paragraphs a script's scenes cite, for Direction (03).

Pure: no provider, Firestore or S3 call. Behind ``rc4_direction_source_paragraphs_enabled`` (off by default; off never
calls this module).

**What is sent.** A scene cites paragraphs through its own ``source_refs`` and its beats' ``source_refs`` (the
paragraph IDs ``P0001``… of ``rc3_script.split_paragraphs``). 03 receives exactly the paragraphs some scene cites,
once each, in story order (the source's order), each under its ID, and for each citing scene the IDs it cites, in story
order. Nothing else of the story is sent: a paragraph no scene cites is never in the request, and a cited ID the
source does not have is left out (and recorded). A scene that cites nothing gets nothing; when no scene cites a known
paragraph, nothing is sent at all and the request is the one sent with the switch off. The block (E-02b, compact)::

    {"paragraphs": {"P0001": "<text>", ...}, "scenes": {"E1_S01": ["P0001", ...], ...},
     "truncated": ["P0004", ...], "omitted": {"from": "P0156", "count": 12}}

``truncated`` (IDs sent cut) appears only when not empty, ``omitted`` only when cited paragraphs were left out for
size: they are always the latest in story order, so the block names the first of them and how many (the record keeps
every ID). A paragraph costs its ID twice and its text (about 23 characters of frame), so the frame stays small on
episodes of short lines (review M-1: the first format repeated keys and scene lists per paragraph, about 60 each).

**Size budget, measured as sent.** The block, serialized the way the request is (``json.dumps``, non-ASCII kept), is
at most ``MAX_BLOCK_CHARS`` characters: the IDs, the scene lists, the keys and every escape count, not only the text.
One paragraph's text is at most ``MAX_PARAGRAPH_CHARS``. The texts get the room left after the frame (every kept
paragraph with an empty text, the scene lists, the ``omitted`` list, and a ``truncated`` mark for every paragraph long
enough to be cut) and after their own JSON escapes. When the cited texts do not fit:

1. the longest are cut to one shared length, the largest that fits (water filling): a paragraph shorter than that
   length is sent whole, every longer one is cut to its first ``cutTo`` characters and listed in ``truncated``. A short
   line of dialogue is never cut to make room for a long one;
2. the shared length never goes below ``MIN_CUT_CHARS`` (or the paragraph cap, if smaller), so no paragraph is sent
   as a stub: when it would, the latest cited paragraphs in story order are left out whole, one at a time, and listed
   in ``omitted``, until the rest fit;
3. when not even the first cited paragraph fits, nothing is sent (``over_budget``).

**Integrity.** When the run recorded how many paragraphs its source had (``source.paragraphCount``) and the stored
text now splits into a different number, the IDs may no longer point at the same text: nothing is sent
(``source_mismatch``). A source that cannot be read sends nothing either (``unavailable``). The job never fails for it.
"""

from __future__ import annotations

import json
from typing import Any

VERSION = "e02.v2"
# The 03 user payload's key for the block, and the direction doc's key for what was sent.
PAYLOAD_KEY = "source_paragraphs"
RECORD_KEY = "sourceParagraphs"
# Characters as Python string length (code points), the way Korean text is cut. The block's limit is on its serialized
# form, so it bounds what 03's user text grows by (plus the key, ``SEPARATOR_CHARS``).
MAX_BLOCK_CHARS = 12000
MAX_PARAGRAPH_CHARS = 2000
# The shortest length a cut paragraph is sent at (rule 2); shorter paragraphs are never cut.
MIN_CUT_CHARS = 200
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


def _scene_lists(scene_order: list[str], citing: dict[str, list[str]], kept: list[str]) -> dict[str, list[str]]:
    """Each citing scene's kept IDs, scenes in script order, IDs in story order (``kept`` is in story order); a scene
    left with no kept ID is dropped."""
    out: dict[str, list[str]] = {scene_id: [] for scene_id in scene_order}
    for ref in kept:
        for scene_id in citing[ref]:
            out[scene_id].append(ref)
    return {scene_id: refs for scene_id, refs in out.items() if refs}


def _block(texts: dict[str, str], scenes: dict[str, list[str]], truncated: list[str],
           omitted: list[str]) -> dict[str, Any]:
    block: dict[str, Any] = {"paragraphs": texts, "scenes": scenes}
    if truncated:
        block["truncated"] = truncated
    if omitted:
        block["omitted"] = {"from": omitted[0], "count": len(omitted)}
    return block


def build(
    script: dict[str, Any],
    paragraphs: list[dict[str, str]] | None,
    recorded_count: Any = None,
    *,
    budget: int = MAX_BLOCK_CHARS,
    per: int = MAX_PARAGRAPH_CHARS,
    min_cut: int = MIN_CUT_CHARS,
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """The block for 03 (``None`` = send nothing) and the record of what was sent, for the direction doc.

    ``paragraphs`` is the run's source split by the run's own rule; ``None`` when it could not be read.
    ``recorded_count`` is the run's ``source.paragraphCount`` (checked only when it is an int).
    """
    record: dict[str, Any] = {
        "version": VERSION,
        "status": NONE_CITED,
        "paragraphIds": [],
        "omittedIds": [],
        "truncated": [],
        "unknownRefs": [],
        "cutTo": None,
        "chars": 0,
        "blockChars": 0,
        "budget": {"blockChars": budget, "paragraphChars": per, "minCutChars": min_cut},
    }
    if paragraphs is None:
        return None, {**record, "status": UNAVAILABLE}
    if isinstance(recorded_count, int) and not isinstance(recorded_count, bool) and recorded_count != len(paragraphs):
        return None, {**record, "status": SOURCE_MISMATCH,
                      "paragraphCount": {"recorded": recorded_count, "found": len(paragraphs)}}
    order = {p["id"]: n for n, p in enumerate(paragraphs)}
    citing: dict[str, list[str]] = {}
    unknown: list[str] = []
    citations = scene_citations(script)
    for scene_id, refs in citations.items():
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
    floor = min(per, min_cut)
    scene_order = list(citations)

    def fit(keep: int) -> tuple[dict[str, Any], int | None] | None:
        """The block with the first ``keep`` cited paragraphs, and its cut length; ``None`` when they do not fit."""
        kept, omitted = cited[:keep], cited[keep:]
        scenes = _scene_lists(scene_order, citing, kept)
        may_cut = [ref for ref in kept if len(texts[ref]) > floor]
        frame = sent_size(_block({ref: "" for ref in kept}, scenes, may_cut, omitted))
        room = budget - frame - sum(_escapes(texts[ref]) for ref in kept)
        # A negative room gives a negative cut (``cut_length``), so the floor check also refuses a frame over budget.
        cut = cut_length([len(texts[ref]) for ref in kept], room, per)
        if cut is not None and cut < floor:
            return None
        sent = {ref: texts[ref][:cut] for ref in kept}  # ``[:None]`` is the whole text
        return _block(sent, scenes, [ref for ref in kept if len(sent[ref]) < len(texts[ref])], omitted), cut

    # Fewer paragraphs never fit worse (a smaller frame, fewer escapes, more room each), so the most that fit is found
    # by bisection: ``low`` always fits (0 = nothing), ``high`` never does.
    low, high, best = 0, len(cited) + 1, None
    while high - low > 1:
        middle = (low + high) // 2
        result = fit(middle)
        if result is None:
            high = middle
        else:
            low, best = middle, result
    if best is not None:
        block, cut = best
        record.update({
            "status": SENT,
            "paragraphIds": cited[:low],
            "omittedIds": cited[low:],
            "truncated": block.get("truncated", []),
            "cutTo": cut,
            "chars": sum(len(text) for text in block["paragraphs"].values()),
            "blockChars": sent_size(block),
        })
        return block, record
    return None, {**record, "status": OVER_BUDGET, "citedIds": cited}

"""What a story part is told about the parts before it (#1143). Pure: no I/O.

A chapter is cut into parts and each part is adapted by its own RC3 run. ``build`` makes the ``earlier_parts`` block that
01 and 02 get for part 2 or later, in one of two forms:

- ``text``: the earlier parts' text, whole;
- ``memory``: how the previous part ended, the last place named, and what 01 understood of each earlier part.

Paragraph and event IDs restart in every run, so none is carried: the same ID would point at another text. Character and
place IDs are carried, as all parts share one glossary.

Part indexes are from 0, as on the run doc; part numbers in the block and the record are from 1, as a reader counts.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any

from app.core import rc3_source_version as sv
from app.core.place_continuity import carried_place, location_names

OFF, TEXT, MEMORY = "off", "text", "memory"
MODES = (OFF, TEXT, MEMORY)

# Characters of the block as it is sent (JSON, Korean kept as is).
MAX_CHARS = {TEXT: 20_000, MEMORY: 12_000}
MAX_ENDING_CHARS = 600

SENT, SKIPPED = "sent", "skipped"
BASIS_RUN, BASIS_TEXT_ONLY = "run", "text_only"

_PARAGRAPH_ID = r"P\d{4,}"
_SENTENCE_END = re.compile(r"[.!?…][\"'”’」』)]*\s+")


@dataclass(frozen=True)
class EarlierParts:
    block: dict[str, Any] | None  # None: nothing is sent
    record: dict[str, Any]  # the run doc's ``earlierParts``; holds no story text


def skipped(mode: str, reason: str) -> EarlierParts:
    return EarlierParts(None, {"mode": mode, "status": SKIPPED, "reason": reason})


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def ending(text: str) -> str:
    """The last lines of ``text``, at most ``MAX_ENDING_CHARS``, from a line start (else a sentence start)."""
    text = text.strip()
    if len(text) <= MAX_ENDING_CHARS:
        return text
    start = len(text) - MAX_ENDING_CHARS
    tail = text[start:]
    if text[start - 1] == "\n":
        return tail.strip()
    line = tail.find("\n")
    if line >= 0:
        return tail[line:].strip()
    sentence = _SENTENCE_END.search(tail)
    return tail[sentence.end():] if sentence and sentence.end() < len(tail) else tail


def last_place(earlier_texts: list[str], glossary: Any) -> dict[str, Any] | None:
    """The last place ID named before this part, however many parts back."""
    for index in range(len(earlier_texts) - 1, -1, -1):
        place_id = carried_place(earlier_texts[index])
        if place_id:
            name = location_names(glossary).get(place_id)
            return {"id": place_id, **({"name": name} if name else {}), "from_part": index + 1}
    return None


def is_approved(run: dict[str, Any]) -> bool:
    """Approved, and for the script the run has now."""
    digest = (run.get("approval") or {}).get("scriptDigest")
    return bool(digest) and digest == (run.get("views") or {}).get("scriptDigest")


def choose_run(
    runs: list[dict[str, Any]], index: int, text: str, *, current_revision: str | None, glossary: Any
) -> dict[str, Any] | None:
    """The run that stands for part ``index``: the newest approved one, else the newest ready one, and only of a run
    made from this part's text as it is now, with the current story and glossary."""
    digest = sv.part_digests([text])[0]
    glossary_digest = sv.glossary_digest(glossary)
    usable = []
    for run in runs:
        source = run.get("source") or {}
        if run.get("status") != "ready" or not isinstance(run.get("storyPack"), dict):
            continue
        if (source.get("partIndex") or 0) != index or source.get("textDigest") != digest:
            continue
        match, _ = sv.source_match(
            run, current_revision=current_revision, digests=[digest], current_glossary_digest=glossary_digest
        )
        if match == sv.CURRENT:
            usable.append(run)
    if not usable:
        return None
    return max(usable, key=lambda run: (is_approved(run), sv._millis(run.get("createdAt")) or 0.0))


def _without_ids(text: Any, event_ids: list[str]) -> str:
    """Free text of 01 without the run's paragraph and event IDs (``(P0012, P0013)``, ``EV0002``)."""
    one = "|".join([_PARAGRAPH_ID, *(re.escape(i) for i in sorted(event_ids, key=len, reverse=True))])
    token = rf"(?<![A-Za-z0-9_])(?:{one})(?![A-Za-z0-9_])"
    group = rf"{token}(?:\s*[,~·-]\s*{token})*"
    out = re.sub(rf"\s*[(\[]\s*{group}\s*[)\]]", "", str(text or ""))
    return re.sub(r"[ \t]{2,}", " ", re.sub(group, "", out)).strip()


def part_record(number: int, story_pack: dict[str, Any]) -> dict[str, Any]:
    """What 01 understood of one earlier part, without the IDs that restart."""

    def rows(key: str) -> list[dict[str, Any]]:
        return [row for row in story_pack.get(key) or [] if isinstance(row, dict)]

    event_ids = [str(e["event_id"]) for e in rows("events") if e.get("event_id")]

    def clean(value: Any) -> str:
        return _without_ids(value, event_ids)

    return {
        "part": number,
        "basis": BASIS_RUN,
        "entities": [
            {"id": e.get("entity_id"), "name": e.get("display_name"), "facts": clean(e.get("facts"))}
            for e in rows("entities")
        ],
        "locations": [{"id": x.get("location_id"), "facts": clean(x.get("facts"))} for x in rows("locations")],
        "events": [{k: clean(e.get(k)) for k in ("cause", "result", "knowledge_state")} for e in rows("events")],
    }


def _text_block(texts: list[str], this_part: int) -> tuple[dict[str, Any], list[int]]:
    """The earlier texts in story order; over the limit, the oldest go first. ``(block, part numbers left out)``."""
    parts = [{"part": i + 1, "text": text} for i, text in enumerate(texts)]
    left_out: list[int] = []
    while True:
        block = {"mode": TEXT, "this_part": this_part, "parts": parts}
        if not parts or len(_dumps(block)) <= MAX_CHARS[TEXT]:
            return block, left_out
        left_out.append(parts[0]["part"])
        parts = parts[1:]


def _memory_block(
    texts: list[str], this_part: int, chosen: dict[int, dict[str, Any]], glossary: Any
) -> tuple[dict[str, Any], list[int]]:
    """The ending and the place always; then the parts' records, most recent first, while they fit."""
    parts = [
        part_record(i + 1, chosen[i]["storyPack"]) if i in chosen else {"part": i + 1, "basis": BASIS_TEXT_ONLY}
        for i in range(len(texts) - 1, -1, -1)
    ]
    left_out: list[int] = []
    while True:
        block = {
            "mode": MEMORY,
            "this_part": this_part,
            "previous_ending": ending(texts[-1]),
            "last_place": last_place(texts, glossary),
            "parts": parts,
        }
        if not parts or len(_dumps(block)) <= MAX_CHARS[MEMORY]:
            return block, left_out
        left_out.append(parts[-1]["part"])
        parts = parts[:-1]


def build(
    mode: str,
    *,
    text: str,
    part_index: int | None,
    part_texts: list[str],
    runs: list[dict[str, Any]] | None = None,
    glossary: Any = None,
    current_revision: str | None = None,
) -> EarlierParts:
    """The block for the run of ``text``, and what the run doc records about it.

    ``part_texts`` is the current split; ``runs`` are the project's run docs, each with its ``runId`` (``memory`` only).
    """
    if mode not in (TEXT, MEMORY):
        raise ValueError(f"unknown earlier-parts mode {mode!r}")
    if not part_texts:
        return skipped(mode, "no_split")
    index = part_index or 0
    if not 0 <= index < len(part_texts) or part_texts[index] != text:
        return skipped(mode, "not_a_current_part")
    if index == 0:
        return skipped(mode, "first_part")

    earlier = part_texts[:index]
    chosen: dict[int, dict[str, Any]] = {}
    if mode == TEXT:
        block, left_out = _text_block(earlier, index + 1)
        if not block["parts"]:
            return skipped(mode, "too_large")
    else:
        for i, part in enumerate(earlier):
            run = choose_run(runs or [], i, part, current_revision=current_revision, glossary=glossary)
            if run is not None:
                chosen[i] = run
        block, left_out = _memory_block(earlier, index + 1, chosen, glossary)

    sent = _dumps(block)
    record: dict[str, Any] = {
        "mode": mode,
        "status": SENT,
        "thisPart": index + 1,
        "parts": [
            {
                "part": part["part"],
                "basis": part.get("basis", TEXT),
                **(
                    {"runId": chosen[part["part"] - 1].get("runId"), "approved": is_approved(chosen[part["part"] - 1])}
                    if part["part"] - 1 in chosen
                    else {}
                ),
            }
            for part in block["parts"]
        ],
        "leftOut": sorted(left_out),
        "chars": len(sent),
        "digest": hashlib.sha256(sent.encode("utf-8")).hexdigest(),
    }
    if block.get("last_place"):
        record["place"] = {"id": block["last_place"]["id"], "fromPart": block["last_place"]["from_part"]}
    return EarlierParts(block, record)

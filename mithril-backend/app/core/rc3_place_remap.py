"""Audit P2.5 (SER-01/02): a place keeps its ID across script reruns. Pure: no I/O.

Prompt 01 names a place the glossary lacks ``L_NEW_*``, and picks a new name each run
(``L_NEW_DREAMSCAPE``, then ``L_NEW_DREAM_FIELD``), so the sheet drawn for the first name is orphaned.
After 01, a new place ID is mapped back onto the ID an earlier run used for the same place, when
that ID has a sheet:

- **slug**: the same name once ``NEW_`` is dropped (``L_NEW_HOSPITAL`` → ``L_HOSPITAL``);
- **source**: the place cites mostly the same source paragraphs as exactly one earlier place
  (overlap ≥ ``SURE_OVERLAP`` of the smaller set). Paragraph IDs (``P0001``…) are positions in a text, so only
  earlier runs of the same part text, cut the same way, are compared (``same_text_runs``, audit F3); a place of
  another story or part never matches by paragraph.

A place that shares paragraphs with an earlier one but less clearly, or with more than one, is not
changed: it goes to the PD's queue (``unsure``). Only exact copies of an ID are rewritten.
"""

from __future__ import annotations

import copy
from typing import Any

from app.prompts.rc3_place_ids import NEW_PLACE_PREFIX

SURE_OVERLAP = 0.6


def _slug(location_id: str) -> str:
    text = str(location_id or "").upper()
    if text.startswith(NEW_PLACE_PREFIX):
        text = "L_" + text[len(NEW_PLACE_PREFIX):]
    return text


def same_text_runs(runs: list[dict[str, Any]], current: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Audit F3: the runs whose paragraph IDs name the same paragraphs as ``current``'s: the same part text
    (``source.textDigest``) cut by the same rule (``source.paragraphSplit``). Empty when ``current`` has no text record."""
    from app.core.rc3_script import paragraph_split_mode

    digest = ((current or {}).get("source") or {}).get("textDigest")
    if not digest:
        return []
    split = paragraph_split_mode(current)
    return [r for r in runs if ((r.get("source") or {}).get("textDigest") == digest
                                and paragraph_split_mode(r) == split)]


def known_places(runs: list[dict[str, Any]], sheet_ids: set[str]) -> list[dict[str, Any]]:
    """``[{id, refs, runId}]``: places of earlier runs (newest first) whose ID has a sheet."""
    out: dict[str, dict[str, Any]] = {}
    for run in runs:
        for location in ((run.get("storyPack") or {}).get("locations") or []):
            location_id = str(location.get("location_id") or "")
            if location_id in sheet_ids and location_id not in out:
                out[location_id] = {"id": location_id, "refs": set(location.get("source_refs") or []),
                                    "runId": run.get("runId")}
    return list(out.values())


def plan(
    story_pack: dict[str, Any],
    known: list[dict[str, Any]],
    glossary_ids: set[str],
    source_known: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """``(repairs, unsure)``: ``[{from, to, by, overlap?}]`` and ``[{id, candidates:[{id, overlap}]}]``.

    ``known`` serves the name (slug) match; ``source_known``, when given, the paragraph match (audit F3: the places of
    runs of the same text only). Without it, ``known`` serves both, as before."""
    known_ids = {k["id"] for k in known} | set(glossary_ids)
    by_source = known if source_known is None else source_known
    by_slug = {_slug(k): k for k in known_ids}
    repairs, unsure = [], []
    for location in story_pack.get("locations") or []:
        location_id = str(location.get("location_id") or "")
        if not location_id or location_id in known_ids:
            continue
        twin = by_slug.get(_slug(location_id))
        if twin:
            repairs.append({"from": location_id, "to": twin, "by": "slug"})
            continue
        refs = set(location.get("source_refs") or [])
        scored = []
        for k in by_source:
            shared = refs & k["refs"]
            if shared:
                scored.append({"id": k["id"], "overlap": round(len(shared) / min(len(refs), len(k["refs"])), 2)})
        sure = [s for s in scored if s["overlap"] >= SURE_OVERLAP]
        if len(scored) == 1 and sure:
            repairs.append({"from": location_id, "to": sure[0]["id"], "by": "source", "overlap": sure[0]["overlap"]})
        elif scored:
            unsure.append({"id": location_id, "candidates": sorted(scored, key=lambda s: -s["overlap"])})
    return repairs, unsure


def _replace(value: Any, mapping: dict[str, str]) -> Any:
    if isinstance(value, str):
        return mapping.get(value, value)
    if isinstance(value, list):
        return [_replace(v, mapping) for v in value]
    if isinstance(value, dict):
        return {k: _replace(v, mapping) for k, v in value.items()}
    return value


def apply(story_pack: dict[str, Any], repairs: list[dict[str, Any]]) -> dict[str, Any]:
    """The story pack with every exact copy of a repaired ID replaced; two places that became one
    are merged (facts joined, source refs united)."""
    if not repairs:
        return story_pack
    out = _replace(copy.deepcopy(story_pack), {r["from"]: r["to"] for r in repairs})
    merged: dict[str, dict[str, Any]] = {}
    for location in out.get("locations") or []:
        location_id = location.get("location_id")
        if location_id in merged:
            first = merged[location_id]
            if location.get("facts") and location["facts"] not in (first.get("facts") or ""):
                first["facts"] = f"{first.get('facts') or ''} {location['facts']}".strip()
            first["source_refs"] = list(dict.fromkeys([*(first.get("source_refs") or []), *(location.get("source_refs") or [])]))
        else:
            merged[location_id] = location
    if "locations" in out:
        out["locations"] = list(merged.values())
    return out

"""Audit P3.2: cross-episode evaluation of a series. Pure: no I/O.

Over the W2 identity index (``story_entities.series_index``), every episode's sheets and the
series' Voice Bible, per recurring entity:

- **identity similarity** (characters): the cosine similarity of the face embeddings of the
  character's sheets in consecutive episodes (1.0 for the same image; None when not measured);
- **place reuse** (places): whether a later episode uses the same background image as the episode
  before (the series library copy, or the same file), or drew it again;
- **voice continuity** (characters): whether one Voice Bible profile speaks for the character in
  every episode.
"""

from __future__ import annotations

import math
from typing import Any

from app.core.rc3_series_assets import sheet_index


def recurring(index: dict[str, Any]) -> dict[str, dict[str, list[str]]]:
    """``{entityKey: {projectId: [ids]}}`` for keys used by two or more episodes."""
    by_key: dict[str, dict[str, list[str]]] = {}
    for project, keys in (index.get("keys") or {}).items():
        for entity_id, key in keys.items():
            by_key.setdefault(key, {}).setdefault(project, []).append(entity_id)
    return {k: v for k, v in by_key.items() if len(v) >= 2}


def cosine(a: list[float] | None, b: list[float] | None) -> float | None:
    if not a or not b or len(a) != len(b):
        return None
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return round(dot / norm, 4) if norm else None


def _sheet(sheets: dict[str, dict[str, Any]], ids: list[str], kind: str) -> dict[str, Any] | None:
    return next((sheets[i] for i in ids if i in sheets and sheets[i]["kind"] == kind), None)


def _voice(profiles: list[dict[str, Any]], ids: list[str]) -> str | None:
    found = {p.get("docId") for p in profiles if set(ids) & set(p.get("variantIds") or [])}
    return found.pop() if len(found) == 1 else ("several" if found else None)


def evaluate(
    index: dict[str, Any],
    sheets_by_project: dict[str, dict[str, list[dict[str, Any]]]],
    voice_profiles: list[dict[str, Any]],
    embeddings: dict[str, list[float] | None] | None = None,
) -> dict[str, Any]:
    """``{entities: [...], summary}``. ``embeddings`` maps a sheet image to its face embedding."""
    projects = list(index.get("projects") or [])
    order = {p: i for i, p in enumerate(projects)}
    sheets = {p: sheet_index(sheets_by_project.get(p) or {}) for p in projects}
    embeddings = embeddings or {}
    rows, similarities, reuse, continuity = [], [], [], []
    for key, used in sorted(recurring(index).items()):
        letter = key.split(":", 1)[0]
        kind = {"C": "character", "L": "place", "I": "item"}.get(letter)
        if kind is None:
            continue
        episodes = sorted(used, key=lambda p: order.get(p, len(order)))
        row: dict[str, Any] = {"entityKey": key, "kind": kind, "episodes": [order.get(p, -1) + 1 for p in episodes]}
        drawn = [(p, _sheet(sheets.get(p) or {}, used[p], kind)) for p in episodes]
        row["withSheet"] = sum(1 for _, s in drawn if s)
        pairs = [(a, b) for (_, a), (_, b) in zip(drawn, drawn[1:]) if a and b]
        if kind == "character":
            scores = []
            for a, b in pairs:
                if a["imageRef"] == b["imageRef"]:
                    scores.append(1.0)
                else:
                    scores.append(cosine(embeddings.get(a["imageRef"]), embeddings.get(b["imageRef"])))
            measured = [s for s in scores if s is not None]
            row["identitySimilarity"] = round(sum(measured) / len(measured), 4) if measured else None
            if measured:
                similarities.append(row["identitySimilarity"])
            voices = [_voice(voice_profiles, used[p]) for p in episodes]
            row["voices"] = voices
            row["voiceContinuous"] = bool(voices) and None not in voices and "several" not in voices and len(set(voices)) == 1
            continuity.append(row["voiceContinuous"])
        elif kind == "place":
            same = [a["imageRef"] == b["imageRef"] or bool((b["doc"].get("seriesSource") or {}).get("imageRef") == a["imageRef"])
                    for a, b in pairs]
            row["reused"] = sum(same)
            row["pairs"] = len(pairs)
            reuse.extend(same)
        rows.append(row)
    summary = {
        "episodes": len(projects),
        "recurring": len(rows),
        "identitySimilarityMean": round(sum(similarities) / len(similarities), 4) if similarities else None,
        "identityMeasured": len(similarities),
        "placeReuseRate": round(sum(reuse) / len(reuse), 3) if reuse else None,
        "placePairs": len(reuse),
        "voiceContinuity": round(sum(continuity) / len(continuity), 3) if continuity else None,
        "voiceCharacters": len(continuity),
    }
    return {"entities": rows, "summary": summary}

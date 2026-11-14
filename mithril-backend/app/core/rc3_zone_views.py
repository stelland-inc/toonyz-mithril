"""Per-zone background views (intent rc3-one-background-for-every-zone). Pure: no I/O.

A location has one RC3 background, its ``medium`` angle, but staging splits a place into zones (the
flat and the hallway outside its door). Every frame of the location was sent the medium image, so
a hallway shot drew its own hallway and its own door each time (QA Q2: SH008, SH009 and SH011 each
had a different door, and SH008 put the visitor inside the room).

The PD can give a background more views: an ``angles`` entry with ``rc3View: true``, a
``description`` of what it shows and an ``imageRef``. A frame is sent the view whose description
shares the most words with the zone on screen; the medium angle (described by the background's own
description) wins ties and is used when no view fits better.
"""

from __future__ import annotations

import re
from typing import Any

MEDIUM = "medium"
VIEW_PREFIX = "view:"

# Words that say nothing about which part of a place is shown.
_STOP = {
    "a", "an", "the", "of", "and", "or", "with", "in", "on", "at", "to", "from", "for", "by", "its", "it",
    "is", "are", "as", "into", "onto", "this", "that", "there", "seen", "view", "shot", "scene", "empty",
    "unoccupied", "no", "people", "person", "visible", "one",
}


def _words(text: Any) -> set[str]:
    out = set()
    for word in re.findall(r"[a-z]+|[가-힣]+", str(text or "").lower()):
        if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
            word = word[:-1]
        if len(word) > 1 and word not in _STOP:
            out.add(word)
    return out


def views_of(background: dict[str, Any] | None) -> list[dict[str, str]]:
    """``[{view, description, imageRef}]``: the medium angle first, then the PD's RC3 views."""
    doc = background or {}
    angles = [a for a in doc.get("angles") or [] if isinstance(a, dict) and str(a.get("imageRef") or "").strip()]
    medium = next((a for a in angles if a.get("angle") == MEDIUM), None)
    out = []
    if medium:
        out.append({"view": MEDIUM, "description": str(doc.get("description") or ""), "imageRef": medium["imageRef"]})
    for a in angles:
        if a.get("rc3View") and str(a.get("description") or "").strip():
            out.append({"view": str(a.get("angle")), "description": str(a["description"]), "imageRef": a["imageRef"]})
    return out


def pick_view(views: list[dict[str, str]], place: str | None) -> dict[str, str] | None:
    """The view for a place: the most shared words; the first view (medium) unless another beats it."""
    if not views:
        return None
    if not place:
        return views[0]
    wanted = _words(place)
    best, best_score = views[0], len(wanted & _words(views[0]["description"]))
    for view in views[1:]:
        score = len(wanted & _words(view["description"]))
        if score > best_score:
            best, best_score = view, score
    return best


def sources_for_shot(
    sources: dict[str, dict[str, Any]], backgrounds: list[dict[str, Any]], place: str | None
) -> dict[str, dict[str, Any]]:
    """The asset sources with each background swapped to the view that fits ``place``.

    A background whose doc is missing, or which has no RC3 view, is left as the direction pinned
    it. The chosen view is recorded as ``view`` and travels into the frame's ``references``.
    """
    docs = {str(b.get("id") or ""): b for b in backgrounds}
    out = dict(sources)
    for asset_id, source in sources.items():
        if source.get("sheetType") != "background":
            continue
        views = views_of(docs.get(str(source.get("docId") or "")))
        if len(views) < 2:
            continue
        chosen = pick_view(views, place)
        if chosen and chosen["view"] != MEDIUM:
            out[asset_id] = {**source, "imageRef": chosen["imageRef"], "view": chosen["view"]}
        else:
            out[asset_id] = {**source, "view": MEDIUM}
    return out


def add_view(
    background: dict[str, Any], name: str, description: str, image_ref: str, prompt: str, drawn_at: int
) -> list[dict[str, Any]]:
    """The background's ``angles`` with the view ``name`` added, or replaced if it exists."""
    angle = VIEW_PREFIX + name
    kept = [a for a in background.get("angles") or [] if not (isinstance(a, dict) and a.get("angle") == angle)]
    return [*kept, {"angle": angle, "rc3View": True, "description": description, "imageRef": image_ref,
                    "prompt": prompt, "sheetDrawnAt": drawn_at, "status": "completed"}]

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
            view = {"view": str(a.get("angle")), "description": str(a["description"]), "imageRef": a["imageRef"]}
            base = a.get("baseImageRef")
            if base and medium and base != medium.get("imageRef"):
                # R0.4: drawn from an earlier master picture (as ``pd_views``' ``stale``).
                view["stale"] = True
            out.append(view)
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


def pick_for_places(views: list[dict[str, str]], places: list[str]) -> dict[str, str] | None:
    """The view for every zone a shot shows. One view must fit them all; a shot that looks across
    an opening (Narin inside the flat, the visitor in the hallway) keeps the medium angle, the
    location's own picture, which shows the door between them. QA Q2's SH009 got the hallway view
    from the visitor's zone alone, and Narin was drawn sitting in the hallway."""
    if not views:
        return None
    picks = {pick_view(views, place)["view"] for place in places} if places else {MEDIUM}
    if len(picks) != 1:
        return views[0]
    only = next(iter(picks))
    return next(v for v in views if v["view"] == only)


def sources_for_shot(
    sources: dict[str, dict[str, Any]], backgrounds: list[dict[str, Any]], places: list[str] | str | None,
    skip_stale: bool = False, locked: frozenset[str] | set[str] = frozenset(),
) -> dict[str, dict[str, Any]]:
    """The asset sources with each background swapped to the view that fits the zones on screen.

    A background whose doc is missing, or which has no RC3 view, is left as the direction pinned
    it. The chosen view is recorded as ``view`` and travels into the frame's ``references``.
    R0.4 (with reference integrity on): a view drawn from an earlier master is never chosen (``skip_stale``), and a
    background in ``locked`` (an active state sheet, decision D7) is never swapped.
    """
    places = [places] if isinstance(places, str) else [p for p in places or [] if p]
    docs = {str(b.get("id") or ""): b for b in backgrounds}
    out = dict(sources)
    for asset_id, source in sources.items():
        if source.get("sheetType") != "background" or asset_id in locked:
            continue
        views = [v for v in views_of(docs.get(str(source.get("docId") or ""))) if not (skip_stale and v.get("stale"))]
        if len(views) < 2:
            continue
        chosen = pick_for_places(views, places)
        if chosen and chosen["view"] != MEDIUM:
            out[asset_id] = {**source, "imageRef": chosen["imageRef"], "view": chosen["view"]}
        else:
            out[asset_id] = {**source, "view": MEDIUM}
    return out


def add_view(
    background: dict[str, Any], name: str, description: str, image_ref: str, prompt: str, drawn_at: int,
    base_image_ref: str | None = None, pose: dict[str, Any] | None = None, layout_match: float | None = None,
) -> list[dict[str, Any]]:
    """The background's ``angles`` with the view ``name`` added, or replaced if it exists.

    ``base_image_ref`` is the medium image the view was drawn from: a view whose base is no longer
    the medium image is shown to the PD as drawn from an older background. ``pose``: the camera of the approved layout
    it was drawn from (``{roomKey, layoutDigest, x, y, z, yaw, hfov, pitch}``), which its place record entry needs;
    ``layout_match``: how much of that layout's lines the picture has (``rc3_posed_view.follows``).
    """
    angle = VIEW_PREFIX + name
    kept = [a for a in background.get("angles") or [] if not (isinstance(a, dict) and a.get("angle") == angle)]
    return [*kept, {"angle": angle, "rc3View": True, "description": description, "imageRef": image_ref,
                    "prompt": prompt, "sheetDrawnAt": drawn_at, "status": "completed",
                    "baseImageRef": base_image_ref, **({"pose": dict(pose)} if pose else {}),
                    **({"layoutMatch": layout_match} if layout_match is not None else {})}]


# A view name becomes part of an angle name and an S3 key: lower-case letters, digits and dashes.
NAME_PATTERN = r"^[a-z0-9][a-z0-9-]{0,31}$"


def _rc3_view(angle: Any, name: str) -> bool:
    return isinstance(angle, dict) and bool(angle.get("rc3View")) and angle.get("angle") == VIEW_PREFIX + name


def has_view(background: dict[str, Any] | None, name: str) -> bool:
    return any(_rc3_view(a, name) for a in (background or {}).get("angles") or [])


def remove_view(background: dict[str, Any], name: str) -> list[dict[str, Any]]:
    """The background's ``angles`` without the RC3 view ``name`` (other angles are never touched)."""
    return [a for a in background.get("angles") or [] if not _rc3_view(a, name)]


def describe_view(background: dict[str, Any], name: str, description: str) -> list[dict[str, Any]]:
    """The background's ``angles`` with the RC3 view ``name`` matched by a new description."""
    return [{**a, "description": description} if _rc3_view(a, name) else a for a in background.get("angles") or []]


def medium_angle(background: dict[str, Any] | None) -> dict[str, Any] | None:
    return next((a for a in (background or {}).get("angles") or []
                 if isinstance(a, dict) and a.get("angle") == MEDIUM and str(a.get("imageRef") or "").strip()), None)


def pd_views(background: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The PD's RC3 views as the page shows them: name, description, image, when, and whether the
    medium image was redrawn since (the view no longer matches the room it was drawn from)."""
    medium = medium_angle(background)
    out = []
    for a in (background or {}).get("angles") or []:
        if isinstance(a, dict) and a.get("rc3View") and str(a.get("angle") or "").startswith(VIEW_PREFIX):
            base = a.get("baseImageRef")
            out.append({
                "name": str(a["angle"])[len(VIEW_PREFIX):],
                "description": str(a.get("description") or ""),
                "imageRef": a.get("imageRef") or None,
                "drawnAt": a.get("sheetDrawnAt"),
                "stale": bool(base and medium and base != medium.get("imageRef")),
                # Audit P1.4: the wall the plate faces (from the master's camera) and its people check.
                "faces": a.get("faces"),
                "peopleCheck": a.get("peopleCheck"),
                **({"pose": a["pose"]} if a.get("pose") else {}),
                **({"layoutMatch": a["layoutMatch"]} if a.get("layoutMatch") is not None else {}),
            })
    return out


def set_view_fields(background: dict[str, Any], name: str, fields: dict[str, Any]) -> list[dict[str, Any]]:
    """Audit P1.4: the background's ``angles`` with fields (``faces``, ``peopleCheck``) set on one view."""
    return [{**a, **fields} if _rc3_view(a, name) else a for a in background.get("angles") or []]


def view_prompt(style: str, place: str, description: str) -> str:
    """The text for a new view: the same place as the reference image, seen where the zone is. With this and the one
    reference, the model keeps the reference's camera and its door (Guardians ep.1): a view that must look another way
    is drawn from the approved layout instead (``rc3_posed_view``)."""
    head = f"{style.rstrip('.')}. " if style else ""
    return (
        f"{head}{description.rstrip('.')}. This is another part of the same place as the reference image "
        f"({place.rstrip('.')}): keep its architecture, materials, colours, light and its front door exactly "
        "as in the reference (same door colour, panels, glass and handle). Background only: no people, no "
        "characters, no animals, no text or lettering."
    )


def style_of(medium: dict[str, Any] | None) -> str:
    """The style sentence the medium image was drawn with (RC3 background prompts start with it)."""
    prompt = str((medium or {}).get("prompt") or "")
    return prompt.split(". ", 1)[0] if ". " in prompt else ""

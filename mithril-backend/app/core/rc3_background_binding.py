"""R0.3 of the room audit (owner 2026-11-19: "Approve all, build R0"): every shot carries its own scene's background.

The direction links each shot to the background of its scene's place by code (``rc3_direction.link_asset_ids``). After
that nothing checked it: a PD direction edit could drop that background or swap another place's in, and prompt 05 could
leave it out of a frame or name another scene's (``check_frames`` only checks that an id is one of the direction's
assets). The keyframe then drew the room from prose alone, or another room's plate and SET.

The expected background of a shot is the background asset of its scene's ``location_ref`` (the same rule as
``link_asset_ids``). Codes, per shot:
- ``*_BACKGROUND_MISSING`` (error): the place has a background asset and the shot has no background at all;
- ``*_BACKGROUND_FOREIGN`` (error): the shot has another place's background and not its own;
- ``*_BACKGROUND_EXTRA`` (warning, decision D5): its own background plus another place's;
- ``PLACE_WITHOUT_BACKGROUND`` (warning): the scene's place has no background sheet at all (already listed in the
  direction's ``missing.locations``); nothing can be expected of the shot.
A shot the PD marked "no background" with a reason (decision D4, storyboard ``bindingExceptions``) is ``exempt``.

Pure: no Firestore, no settings.
"""

from __future__ import annotations

from typing import Any

SHOT_PREFIX, FRAME_PREFIX = "SHOT", "FRAME"
MISSING, FOREIGN, EXTRA = "BACKGROUND_MISSING", "BACKGROUND_FOREIGN", "BACKGROUND_EXTRA"
PLACE_WITHOUT_BACKGROUND = "PLACE_WITHOUT_BACKGROUND"
OK, EXEMPT, NO_SHEET = "ok", "exempt", "no_sheet"
ERRORS = (MISSING, FOREIGN)
BINDING_MESSAGE = (
    "This shot's frame does not use its scene's background. Put the scene's background back, "
    "or mark the shot as having no background, before drawing it."
)


def backgrounds_by_place(assets: list[dict[str, Any]] | None) -> dict[str, str]:
    """``{place id: background asset id}`` (as ``rc3_direction._asset_index``)."""
    return {a["entity_ref"]: a["asset_id"] for a in assets or [] if a.get("kind") == "background" and a.get("entity_ref")}


def scene_places(script: dict[str, Any] | None) -> dict[str, Any]:
    return {s.get("scene_id"): s.get("location_ref") for s in (script or {}).get("scenes") or [] if isinstance(s, dict)}


def expected_background(shot: dict[str, Any], script: dict[str, Any] | None,
                        assets: list[dict[str, Any]] | None) -> tuple[str | None, str | None]:
    """``(the scene's place, its background asset id or None)`` for a direction shot."""
    place = scene_places(script).get(shot.get("scene_id"))
    return place, backgrounds_by_place(assets).get(place or "")


def binding(asset_ids: list[str] | None, place: str | None, expected: str | None,
            background_ids: set[str], exception: dict[str, Any] | None = None) -> dict[str, Any]:
    """``{status, code, expected, found, place}`` for one shot's asset list. ``status`` is ``ok``, ``exempt``,
    ``no_sheet``, or the code's kind (``missing``/``foreign``/``extra``); ``code`` is the unprefixed code or None."""
    found = [a for a in asset_ids or [] if a in background_ids]
    out: dict[str, Any] = {"place": place, "expected": expected, "found": found}
    if exception and exception.get("kind") == "no_background" and not found:
        return {**out, "status": EXEMPT, "code": None}
    if expected is None:
        return {**out, "status": NO_SHEET, "code": PLACE_WITHOUT_BACKGROUND if place else None}
    if expected in found:
        return {**out, "status": "extra" if len(found) > 1 else OK, "code": EXTRA if len(found) > 1 else None}
    if found:
        return {**out, "status": "foreign", "code": FOREIGN}
    return {**out, "status": "missing", "code": MISSING}


def _details(prefix: str, items: list[tuple[str, dict[str, Any]]]) -> tuple[list[str], list[dict[str, Any]]]:
    errors: list[str] = []
    details: list[dict[str, Any]] = []
    for shot_id, result in items:
        code = result.get("code")
        if not code:
            continue
        full = code if code == PLACE_WITHOUT_BACKGROUND else f"{prefix}_{code}"
        details.append({"shotId": shot_id, "code": full, "expected": result.get("expected"),
                        "found": result.get("found"), "place": result.get("place")})
        if code in ERRORS and full not in errors:
            errors.append(full)
    return errors, details


def direction_check(direction: dict[str, Any] | None, script: dict[str, Any] | None,
                    assets: list[dict[str, Any]] | None) -> tuple[list[str], list[dict[str, Any]]]:
    """``(error codes, per-shot details)`` for a direction's shots: ``SHOT_BACKGROUND_MISSING`` / ``_FOREIGN`` are
    errors; ``_EXTRA`` and ``PLACE_WITHOUT_BACKGROUND`` are details only."""
    ids = set(backgrounds_by_place(assets).values())
    items = []
    for shot in (direction or {}).get("shots") or []:
        place, expected = expected_background(shot, script, assets)
        items.append((shot.get("shot_id"), binding(shot.get("asset_ids"), place, expected, ids)))
    return _details(SHOT_PREFIX, items)


def frames_check(frames: list[dict[str, Any]] | None, direction: dict[str, Any] | None, script: dict[str, Any] | None,
                 assets: list[dict[str, Any]] | None,
                 exceptions: dict[str, dict[str, Any]] | None = None) -> tuple[list[str], list[dict[str, Any]]]:
    """``(error codes, per-shot details)`` for 05's frames: ``FRAME_BACKGROUND_MISSING`` / ``_FOREIGN`` are errors
    unless the PD marked the shot "no background"; ``_EXTRA`` and ``PLACE_WITHOUT_BACKGROUND`` are details only."""
    ids = set(backgrounds_by_place(assets).values())
    shots = {s.get("shot_id"): s for s in (direction or {}).get("shots") or []}
    items = []
    for frame in frames or []:
        shot = shots.get(frame.get("shot_id"))
        if shot is None:
            continue  # coverage is check_frames' own code
        place, expected = expected_background(shot, script, assets)
        items.append((frame.get("shot_id"), binding(frame.get("asset_ids"), place, expected, ids,
                                                    (exceptions or {}).get(frame.get("shot_id")))))
    return _details(FRAME_PREFIX, items)


def frame_binding(frame: dict[str, Any] | None, direction: dict[str, Any] | None, script: dict[str, Any] | None,
                  assets: list[dict[str, Any]] | None, exception: dict[str, Any] | None = None) -> dict[str, Any]:
    """One frame's binding (for the keyframe's ``envTrace`` and the frame job's refusal)."""
    frame = frame or {}
    shot = next((s for s in (direction or {}).get("shots") or [] if s.get("shot_id") == frame.get("shot_id")), {})
    place, expected = expected_background(shot, script, assets)
    return binding(frame.get("asset_ids"), place, expected, set(backgrounds_by_place(assets).values()), exception)


def use_scene_background(frame: dict[str, Any], expected: str, background_ids: set[str]) -> dict[str, Any]:
    """The explicit repair (decision D3): the frame with every background replaced by its scene's own, appended last
    as ``link_asset_ids`` places it. Fixes a missing and a foreign background alike."""
    ids = [a for a in frame.get("asset_ids") or [] if a not in background_ids and a != expected]
    return {**frame, "asset_ids": [*ids, expected]}

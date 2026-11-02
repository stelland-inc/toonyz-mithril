"""RC3 direction (03): pure logic (#981).

No provider, Firestore, S3 or credit calls. Builds the RC3 asset list from the project's
character props and backgrounds, fills each shot's ``asset_ids`` from it, and runs the
package's ``check_direction``. The package under ``app/prompts/rc3`` is used as delivered.
"""

from __future__ import annotations

import copy
from typing import Any

from app.prompts.rc3 import contracts

CHARACTER_PREFIX = "CHAR:"
BACKGROUND_PREFIX = "BG:"
# Provisional until the PD answers which sheets count as source designs (spec §5.2).
DESIGN_ORIGIN = "test_design"


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _first_angle_image(background: dict[str, Any]) -> str:
    for angle in background.get("angles") or []:
        if isinstance(angle, dict) and _text(angle.get("imageRef")):
            return angle["imageRef"]
    return ""


def _asset(asset_id: str, entity_ref: str, kind: str, description: str) -> dict[str, Any]:
    return {
        "asset_id": asset_id,
        "entity_ref": entity_ref,
        "state_ref": entity_ref,
        "kind": kind,
        "description": description or entity_ref,
        "design_origin": DESIGN_ORIGIN,
        "source_refs": [],
    }


def build_assets(props: list[dict[str, Any]], backgrounds: list[dict[str, Any]]) -> dict[str, Any]:
    """RC3 assets from sheets (spec §5.2).

    Props and backgrounds are Firestore dicts carrying their doc ``id``. Returns
    ``{assets, assetSources, unused, unlinked}``: ``unused`` are backgrounds that lost to
    another background for the same place, ``unlinked`` have an image but no
    ``matchedLocationId`` (never guessed from ``name``).
    """
    assets: list[dict[str, Any]] = []
    sources: dict[str, dict[str, Any]] = {}

    for prop in sorted(props, key=lambda p: (_text(p.get("name")), str(p.get("id") or ""))):
        name = _text(prop.get("name"))
        image = _text(prop.get("designSheetImageRef"))
        if prop.get("category") != "character" or not name or not image:
            continue
        asset_id = CHARACTER_PREFIX + name
        if asset_id in sources:
            continue
        assets.append(_asset(asset_id, name, "character", _text(prop.get("description"))))
        sources[asset_id] = {
            "sheetType": "prop",
            "docId": str(prop.get("id") or ""),
            "name": name,
            "imageRef": image,
        }

    by_place: dict[str, list[dict[str, Any]]] = {}
    unlinked: list[dict[str, str]] = []
    for background in backgrounds:
        image = _first_angle_image(background)
        if not image:
            continue
        place = _text(background.get("matchedLocationId"))
        if not place:
            unlinked.append(
                {"docId": str(background.get("id") or ""), "name": _text(background.get("name"))}
            )
            continue
        by_place.setdefault(place, []).append(background)

    unused: list[dict[str, str]] = []
    for place in sorted(by_place):
        ranked = sorted(
            by_place[place],
            key=lambda b: (
                b["partIndex"] if isinstance(b.get("partIndex"), int) else 10**9,
                _text(b.get("name")),
                str(b.get("id") or ""),
            ),
        )
        chosen = ranked[0]
        asset_id = BACKGROUND_PREFIX + place
        assets.append(_asset(asset_id, place, "background", _text(chosen.get("description"))))
        sources[asset_id] = {
            "sheetType": "background",
            "docId": str(chosen.get("id") or ""),
            "name": _text(chosen.get("name")),
            "imageRef": _first_angle_image(chosen),
        }
        unused.extend(
            {
                "docId": str(other.get("id") or ""),
                "name": _text(other.get("name")),
                "locationId": place,
            }
            for other in ranked[1:]
        )

    return {"assets": assets, "assetSources": sources, "unused": unused, "unlinked": unlinked}


def _asset_index(assets: list[dict[str, Any]], kind: str) -> dict[str, str]:
    return {a["entity_ref"]: a["asset_id"] for a in assets if a.get("kind") == kind}


def link_asset_ids(
    direction: dict[str, Any], script: dict[str, Any], assets: list[dict[str, Any]]
) -> dict[str, Any]:
    """Copy of ``direction`` with every shot's ``asset_ids`` rebuilt from the sheets (D5).

    Order: actors of the shot's beats, then ``acting`` actors, then the scene's background;
    de-duplicated. Refs with no asset are skipped. The model's own ids are dropped.
    """
    characters = _asset_index(assets, "character")
    backgrounds = _asset_index(assets, "background")
    beats = {b["beat_id"]: b for b in contracts.beats(script)}
    locations = {s["scene_id"]: s.get("location_ref") for s in script.get("scenes", [])}

    linked = copy.deepcopy(direction)
    for shot in linked.get("shots", []):
        refs: list[str] = []
        for beat_id in shot.get("primary_beat_ids", []):
            refs.extend((beats.get(beat_id) or {}).get("actor_refs", []))
        refs.extend(a["actor_ref"] for a in shot.get("acting", []))
        ids: list[str] = []
        for ref in refs:
            asset_id = characters.get(ref)
            if asset_id and asset_id not in ids:
                ids.append(asset_id)
        background = backgrounds.get(locations.get(shot.get("scene_id")) or "")
        if background and background not in ids:
            ids.append(background)
        shot["asset_ids"] = ids
    return linked


def missing_entities(script: dict[str, Any], assets: list[dict[str, Any]]) -> dict[str, list[str]]:
    """Script actors and places with no sheet, in order of first appearance (R7)."""
    characters = _asset_index(assets, "character")
    backgrounds = _asset_index(assets, "background")
    missing_characters: list[str] = []
    missing_locations: list[str] = []
    for scene in script.get("scenes", []):
        place = scene.get("location_ref")
        if place and place not in backgrounds and place not in missing_locations:
            missing_locations.append(place)
        for beat in scene.get("beats", []):
            for ref in beat.get("actor_refs", []):
                if ref not in characters and ref not in missing_characters:
                    missing_characters.append(ref)
    return {"characters": missing_characters, "locations": missing_locations}


def run_check_direction(
    direction: dict[str, Any], script: dict[str, Any], assets: list[dict[str, Any]]
) -> list[str]:
    """``check_direction`` against the snapshot's asset IDs (R6)."""
    return contracts.check_direction(direction, script, [a["asset_id"] for a in assets])


def direction_payload(run: dict[str, Any]) -> dict[str, Any]:
    """Prompt 03 user payload: exactly the five RC3 inputs (R4); presets are off."""
    return {
        "brief": run.get("brief") or {},
        "script": run["script"],
        "story_view": (run.get("views") or {})["story"],
        "StoryPack": run["storyPack"],
        "preset_candidates": [],
    }


def direction_digest(direction: dict[str, Any]) -> str:
    return contracts.digest(direction)

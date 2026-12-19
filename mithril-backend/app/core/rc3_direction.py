"""RC3 direction (03): pure logic (#981).

No provider, Firestore, S3 or credit calls. Builds the RC3 asset list from the project's
character props, item props (#999) and backgrounds, fills each shot's ``asset_ids`` from it,
and runs the package's ``check_direction``. The package under ``app/prompts/rc3`` is used as delivered.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Iterable
from typing import Any

from app.prompts.rc3 import contracts

CHARACTER_PREFIX = "CHAR:"
ITEM_PREFIX = "ITEM:"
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


# S3-007 (owner decisions O-7..O-10, 2026-11-23): the marker a direction gets when it is made while sheet image
# pinning is enforced (O-8, forward only). Only a marked direction is ever refused for its pinned image.
SHEET_PIN_IMAGE_MARK = "sheetPinImage"

# The characters an image address is trimmed of before it is compared (O-7): Python's ``str.isspace`` set and
# JavaScript's ``String.prototype.trim`` set together, so this side and the page (``rc3Runs.ts``,
# ``IMAGE_ADDRESS_SPACE``) trim exactly the same characters.
IMAGE_ADDRESS_SPACE = (
    "\t\n\x0b\x0c\r\x1c\x1d\x1e\x1f \x85\xa0\u1680"
    "\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a"
    "\u2028\u2029\u202f\u205f\u3000\ufeff"
)


def normalize_image_address(value: Any) -> str:
    """S3-007 (O-7): an image address as the sheet check compares it. Never stored: ``imageRef`` stays as written.

    Trimmed of ``IMAGE_ADDRESS_SPACE``, then every query parameter whose name is exactly ``t`` (the older screens'
    cache-busting ``?t=<time>``) is dropped. Everything else is kept byte for byte: the other parameters, their values,
    their case and their order, and a ``#`` fragment. A parameter's name is what comes before its first ``=`` (a bare
    ``t`` is a name too), parameters are split on ``&`` only, and the query is what follows the first ``?`` before the
    first ``#``. So ``?t=1&v=2`` and ``?v=2&t=1`` read ``?v=2``; ``?T=1``, ``?tt=1`` and ``?v=1`` are kept; ``?t`` and
    ``?t=1?t=2`` (the same screen saving twice) leave the bare address. A non-string reads as ``""``.
    """
    if not isinstance(value, str):
        return ""
    text = value.strip(IMAGE_ADDRESS_SPACE)
    cut = text.find("#")
    head, fragment = (text, "") if cut < 0 else (text[:cut], text[cut:])
    mark = head.find("?")
    if mark < 0:
        return text
    kept = [part for part in head[mark + 1 :].split("&") if part.split("=", 1)[0] != "t"]
    return head[:mark] + ("?" + "&".join(kept) if kept else "") + fragment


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


def beat_items(
    script: dict[str, Any], item_refs: dict[str, list[str]] | None
) -> dict[str, list[str]]:
    """Items each beat reaches through its ``source_refs`` paragraphs (#999 D3).

    ``item_refs`` is the run's ``sourceItemRefs`` (paragraph id → item IDs). Order: the
    beat's ``source_refs`` order, then each paragraph's order; no repeats. Beats with no item
    are left out.
    """
    out: dict[str, list[str]] = {}
    if not item_refs:
        return out
    for beat in contracts.beats(script):
        items: list[str] = []
        for paragraph_id in beat.get("source_refs") or []:
            for item in item_refs.get(paragraph_id) or []:
                if item not in items:
                    items.append(item)
        if items:
            out[beat["beat_id"]] = items
    return out


def script_items(script: dict[str, Any], item_refs: dict[str, list[str]] | None) -> list[str]:
    """Every item the script's beats reach, first-seen order (#999 D3, D8)."""
    items: list[str] = []
    for found in beat_items(script, item_refs).values():
        items.extend(i for i in found if i not in items)
    return items


ITEM_ID_PREFIX = "I_"


def is_item_ref(ref: Any) -> bool:
    """An ``I_`` glossary ID is an item, never a character (#1039 D1)."""
    return str(ref).strip().startswith(ITEM_ID_PREFIX)


def _keys(doc: dict[str, Any], field: str) -> list[str]:
    """Batch 12 (intent rc3-sheets-are-orphaned-when-an-id-changes): the doc's own script ID,
    then every earlier ID the PD linked it to (``rc3Aliases``), without blanks or repeats."""
    out: list[str] = []
    for key in [doc.get(field), *(doc.get("rc3Aliases") or [])]:
        key = _text(key)
        if key and key not in out:
            out.append(key)
    return out


# Merge of origin/sandbox (#1024) into integration: the "has a sheet" predicates read the same keys as
# ``build_assets`` (the name or place, then the ``rc3Aliases``), so ``sheet_exists`` still never drifts from the
# build. Without aliases they are exactly #1024's predicates.
def _is_character_sheet(prop: dict[str, Any]) -> bool:
    return (
        prop.get("category") == "character"
        and not is_item_ref(prop.get("name") or "")
        and bool(_keys(prop, "name"))
        and bool(_text(prop.get("designSheetImageRef")))
    )


def _is_item_sheet(prop: dict[str, Any], wanted: set[str] | frozenset[str]) -> bool:
    return (
        prop.get("category") == "object"
        and any(key in wanted for key in _keys(prop, "name"))
        and bool(_text(prop.get("designSheetImageRef")))
    )


def _place_text(background: dict[str, Any]) -> str:
    """A place's description, with the places it opens onto when the page keeps them (``connectedTo``, script IDs): how
    the model knows that a door here leads there. Without any, the description alone, as before."""
    description = _text(background.get("description"))
    linked = background.get("connectedTo")
    names = [v.strip() for v in linked if isinstance(v, str) and v.strip()] if isinstance(linked, list) else []
    if not names:
        return description
    return f"{description} Opens directly onto: {', '.join(names)}.".strip()


def _background_places(background: dict[str, Any]) -> list[str]:
    """The places a background's sheet counts for: its ``matchedLocationId`` and the earlier IDs it was linked to,
    only when some angle has an image. Empty when it has no image or no link (never guessed from ``name``)."""
    if not _first_angle_image(background):
        return []
    return _keys(background, "matchedLocationId")


def sheet_exists(
    kind: str,
    ref: str,
    props: list[dict[str, Any]],
    backgrounds: list[dict[str, Any]],
) -> bool:
    """Whether ``build_assets`` would make an asset for ``ref`` (#1024 S3).

    ``kind`` is ``"character"``, ``"item"`` or ``"background"``. One definition of "has a
    sheet", shared with ``build_assets`` so a check built on it cannot drift from the build.
    """
    ref = _text(ref)
    if not ref:
        return False
    if kind == "character":
        return any(_is_character_sheet(p) and ref in _keys(p, "name") for p in props)
    if kind == "item":
        return any(_is_item_sheet(p, {ref}) for p in props)
    if kind == "background":
        return any(ref in _background_places(b) for b in backgrounds)
    return False


def build_assets(
    props: list[dict[str, Any]],
    backgrounds: list[dict[str, Any]],
    items: list[str] | tuple[str, ...] = (),
) -> dict[str, Any]:
    """RC3 assets from sheets (spec §5.2).

    Props and backgrounds are Firestore dicts carrying their doc ``id``. Returns
    ``{assets, assetSources, unused, unlinked, sheetPin}``: ``sheetPin`` is what the direction
    pins about each sheet it used (#1000 D8); ``unused`` are backgrounds that lost to
    another background for the same place, ``unlinked`` have an image but no
    ``matchedLocationId`` (never guessed from ``name``).

    ``items`` are the item IDs the script reaches (#999 D4). An object prop whose ``name`` is
    one of them and that has a sheet image becomes an ``ITEM:`` asset of kind ``prop``; other
    object props are ignored. Empty ``items`` gives exactly the pre-#999 result.
    """
    assets: list[dict[str, Any]] = []
    sources: dict[str, dict[str, Any]] = {}

    for prop in sorted(props, key=lambda p: (_text(p.get("name")), str(p.get("id") or ""))):
        image = _text(prop.get("designSheetImageRef"))
        if not _is_character_sheet(prop):
            continue
        for name in _keys(prop, "name"):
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

    wanted = set(items)
    for prop in sorted(props, key=lambda p: (_text(p.get("name")), str(p.get("id") or ""))):
        image = _text(prop.get("designSheetImageRef"))
        if not _is_item_sheet(prop, wanted):
            continue
        for name in _keys(prop, "name"):
            if name not in wanted:
                continue
            asset_id = ITEM_PREFIX + name
            if asset_id in sources:
                continue
            assets.append(_asset(asset_id, name, "prop", _text(prop.get("description"))))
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
        places = _background_places(background)
        if not places:
            unlinked.append(
                {"docId": str(background.get("id") or ""), "name": _text(background.get("name"))}
            )
            continue
        for place in places:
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
        assets.append(_asset(asset_id, place, "background", _place_text(chosen)))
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

    pin: dict[str, dict[str, Any]] = {}
    docs: dict[tuple[str, str], dict[str, Any]] = {}
    for prop in props:
        docs.setdefault(("prop", str(prop.get("id") or "")), prop)
    for background in backgrounds:
        docs.setdefault(("background", str(background.get("id") or "")), background)
    for asset_id, source in sources.items():
        doc = docs.get((source["sheetType"], source["docId"]))
        if doc is not None:
            pin[asset_id] = _sheet_state(source["sheetType"], doc)

    return {
        "assets": assets,
        "assetSources": sources,
        "unused": unused,
        "unlinked": unlinked,
        "sheetPin": pin,
    }


def _stamp(value: Any) -> int | float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value


def _sheet_state(sheet_type: str, doc: dict[str, Any]) -> dict[str, Any]:
    """What a direction pins about one sheet (#1000 D8): the raw description and the RC3 draw
    stamp. Backgrounds keep the stamp on their ``medium`` angle."""
    raw = doc.get("description")
    if sheet_type == "background":
        medium = next(
            (
                a
                for a in doc.get("angles") or []
                if isinstance(a, dict) and a.get("angle") == "medium"
            ),
            None,
        )
        drawn_at = _stamp(medium.get("sheetDrawnAt")) if medium else None
    else:
        drawn_at = _stamp(doc.get("sheetDrawnAt"))
    return {"description": raw if isinstance(raw, str) else "", "drawnAt": drawn_at}


def _sheet_images(sheet_type: str, doc: dict[str, Any]) -> set[str]:
    """S3-007 (O-9): the normalized image addresses a sheet doc holds now. A prop has one (``designSheetImageRef``,
    ``""`` when it has none); a background has one per angle with an image, or ``{""}`` when no angle has one."""
    if sheet_type == "background":
        images = {
            address
            for angle in doc.get("angles") or []
            if isinstance(angle, dict) and (address := normalize_image_address(angle.get("imageRef")))
        }
        return images or {""}
    return {normalize_image_address(doc.get("designSheetImageRef"))}


def sheet_pin_image_enforced(direction: dict[str, Any], enforcement: bool) -> bool:
    """S3-007 (O-8, O-10): the pinned image counts for this direction. ``enforcement`` is the foundation and the
    enforcement switches ANDed (the caller reads them); the direction must also carry the marker it got when it was
    made with both on. An unmarked direction (made before, or while enforcement was off) never counts."""
    return bool(enforcement) and direction.get(SHEET_PIN_IMAGE_MARK) is True


def _pinned_changes(
    direction: dict[str, Any],
    pin: dict[str, Any],
    props: list[dict[str, Any]],
    backgrounds: list[dict[str, Any]],
    compare_image: bool,
) -> list[str]:
    sources = direction.get("assetSources") or {}
    docs: dict[tuple[str, str], dict[str, Any]] = {}
    for prop in props:
        docs.setdefault(("prop", str(prop.get("id") or "")), prop)
    for background in backgrounds:
        docs.setdefault(("background", str(background.get("id") or "")), background)

    changed: list[str] = []
    for asset_id, pinned in pin.items():
        source = sources.get(asset_id) or {}
        sheet_type = source.get("sheetType") or ""
        doc = docs.get((sheet_type, str(source.get("docId") or "")))
        if doc is None:
            changed.append(asset_id)
            continue
        now = _sheet_state(sheet_type, doc)
        if _text(now["description"]) != _text(pinned.get("description")) or now[
            "drawnAt"
        ] != _stamp(pinned.get("drawnAt")):
            changed.append(asset_id)
        elif (
            compare_image
            and isinstance(source.get("imageRef"), str)
            and normalize_image_address(source["imageRef"]) not in _sheet_images(sheet_type, doc)
        ):
            changed.append(asset_id)
    return changed


def direction_sheets_current(
    direction: dict[str, Any],
    props: list[dict[str, Any]],
    backgrounds: list[dict[str, Any]],
    *,
    pin_image: bool = False,
) -> list[str]:
    """Asset ids whose sheet changed since the direction read it (#1000 D9). Empty = current.

    No ``sheetPin`` (a direction made before #1000) is current. A pinned sheet changed when its
    doc is gone, its trimmed description differs, or its draw stamp differs (``None`` vs a number
    counts). Prompt and reference edits are not pinned, so they never show up here.

    ``pin_image`` (Step 3 M0, S3-007): sheet image pinning is enforced, i.e. the foundation and the enforcement
    switches are both on (O-10; the caller ANDs them). Even then the image counts only for a direction marked
    ``sheetPinImage`` when it was made (O-8, forward only): ``sheet_pin_image_enforced``. For such a direction a
    pinned sheet also changed when the image its snapshot took (``assetSources[id].imageRef``) is no longer on the
    sheet: the snapshot's address, normalized (``normalize_image_address``, O-7), is none of the sheet's normalized
    addresses now (O-9: a prop's one image; any angle of a background). So a cache-busting ``?t=``, stray spaces, or
    filling an earlier empty angle of a background is not a change; a new address, an emptied image or removed angles
    is. A source whose ``imageRef`` is not a string (never written by ``build_assets``) is not compared. Known limit
    (accepted with O-9): a picture redrawn at the same address with the same stamp is invisible. Off, or for an
    unmarked direction: exactly the check before M0.

    After the pinned changes come the sheets that appeared for something the direction listed in
    ``missing`` (#1024). An empty pin (``{}``, a direction run when no sheet existed) is checked
    for those; only an absent pin is skipped.
    """
    pin = direction.get("sheetPin")
    if not isinstance(pin, dict):
        return []
    changed = _pinned_changes(
        direction, pin, props, backgrounds, sheet_pin_image_enforced(direction, pin_image)
    )
    changed.extend(a for a in sheets_appeared(direction, props, backgrounds) if a not in changed)
    return changed


def _sheet_image(sheet_type: str, doc: dict[str, Any]) -> str:
    """The image ``build_assets`` takes from a sheet doc: a prop's design sheet, a background's
    first angle."""
    if sheet_type == "background":
        return _first_angle_image(doc)
    return _text(doc.get("designSheetImageRef"))


PLAN_READ = "placePlanRead"  # {place: rc3_place_plan.told_digest} of the place plan a direction was told
REPINS = "sheetRepins"


def repinned(direction: dict[str, Any] | None, background: dict[str, Any], place: str, digest: str, at: str) -> dict[str, Any] | None:
    """The fields that let a direction go on with a place's new picture, or None to leave it as it is.

    Owner decision of 2026-12-20: a direction is made from words, so a planned place whose picture is drawn again while its
    list stays the same does not ask for a new (paid) direction. The direction then pins the new picture in place of the old
    one, so every later step reads the new one whatever its switches; what it replaced is kept in ``sheetRepins``. Anything
    else that changed (the list, the description, another angle in use as the place's picture, a direction that does not say
    what it read) changes nothing here, and the direction is out of date as before."""
    asset_id = BACKGROUND_PREFIX + place
    pin, source = ((direction or {}).get(k) for k in ("sheetPin", "assetSources"))
    pinned = pin.get(asset_id) if isinstance(pin, dict) else None
    used = source.get(asset_id) if isinstance(source, dict) else None
    if not isinstance(pinned, dict) or not isinstance(used, dict) or not digest or used.get("sheetType") != "background" \
            or (direction.get(PLAN_READ) or {}).get(place) != digest or used.get("docId") != background.get("id"):
        return None
    image, now = _first_angle_image(background), _sheet_state("background", background)
    medium = next((a for a in background.get("angles") or [] if isinstance(a, dict) and a.get("angle") == "medium"), {})
    if not image or medium.get("imageRef") != image or _text(now["description"]) != _text(pinned.get("description")):
        return None
    if used.get("imageRef") == image and _stamp(pinned.get("drawnAt")) == now["drawnAt"]:
        return None
    return {"assetSources": {**source, asset_id: {**used, "imageRef": image}},
            "sheetPin": {**pin, asset_id: {**pinned, "drawnAt": now["drawnAt"]}},
            REPINS: [*(direction.get(REPINS) or []), {"assetId": asset_id, "at": at, "planDigest": digest,
                                                      "from": {"imageRef": used.get("imageRef"), "drawnAt": pinned.get("drawnAt")},
                                                      "to": {"imageRef": image, "drawnAt": now["drawnAt"]}}]}


def live_asset_sources(
    direction: dict[str, Any],
    props: list[dict[str, Any]],
    backgrounds: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """The direction's ``assetSources`` with each ``imageRef`` read from the sheet doc now (#1027 S9).

    Frame draws and clip renders use this in place of the snapshot, so a redraw reaches them
    without a new direction. An asset keeps its snapshot when it is not pinned, its doc is gone,
    its description changed (that stales the whole direction instead, S10) or the doc has no image
    now. A direction without ``sheetPin`` (made before #1000) returns the snapshot as it is.
    """
    sources = direction.get("assetSources") or {}
    pin = direction.get("sheetPin")
    if not isinstance(pin, dict) or not pin:
        return sources
    docs: dict[tuple[str, str], dict[str, Any]] = {}
    for prop in props:
        docs.setdefault(("prop", str(prop.get("id") or "")), prop)
    for background in backgrounds:
        docs.setdefault(("background", str(background.get("id") or "")), background)

    live = copy.deepcopy(sources)
    for asset_id, pinned in pin.items():
        source = live.get(asset_id)
        if not isinstance(source, dict):
            continue
        sheet_type = source.get("sheetType") or ""
        doc = docs.get((sheet_type, str(source.get("docId") or "")))
        if doc is None:
            continue
        if _text(_sheet_state(sheet_type, doc)["description"]) != _text(pinned.get("description")):
            continue
        image = _sheet_image(sheet_type, doc)
        if image:
            source["imageRef"] = image
    return live


def direction_image_changes(
    direction: dict[str, Any],
    props: list[dict[str, Any]],
    backgrounds: list[dict[str, Any]],
) -> list[str]:
    """S3-007 shadow mode (O-8): the asset ids the image comparison would add to ``direction_sheets_current`` if it
    counted for this direction, marker and switches aside. Logged, never refused, for a direction the image does not
    count for. Asset ids already changed by description, stamp, a gone doc or #1024 are not repeated."""
    pin = direction.get("sheetPin")
    if not isinstance(pin, dict):
        return []
    plain = set(direction_sheets_current(direction, props, backgrounds))
    return [a for a in _pinned_changes(direction, pin, props, backgrounds, True) if a not in plain]


def sheets_appeared(
    direction: dict[str, Any],
    props: list[dict[str, Any]],
    backgrounds: list[dict[str, Any]],
) -> list[str]:
    """Asset ids of ``missing`` entries that have a sheet now (#1024).

    Order: characters, items, locations, then each list's own order; no repeats. A direction
    with no ``missing`` or no ``items`` key (made before #999) contributes nothing for them. An
    entity in no ``missing`` list (one the script never uses) is never reported.
    """
    missing = direction.get("missing")
    if not isinstance(missing, dict):
        return []
    found: list[str] = []
    for key, kind, prefix in (
        ("characters", "character", CHARACTER_PREFIX),
        ("items", "item", ITEM_PREFIX),
        ("locations", "background", BACKGROUND_PREFIX),
    ):
        for ref in missing.get(key) or []:
            if not isinstance(ref, str) or not sheet_exists(kind, ref, props, backgrounds):
                continue
            asset_id = prefix + _text(ref)
            if asset_id not in found:
                found.append(asset_id)
    return found


def _asset_index(assets: list[dict[str, Any]], kind: str) -> dict[str, str]:
    return {a["entity_ref"]: a["asset_id"] for a in assets if a.get("kind") == kind}


def link_asset_ids(
    direction: dict[str, Any],
    script: dict[str, Any],
    assets: list[dict[str, Any]],
    item_refs: dict[str, list[str]] | None = None,
) -> dict[str, Any]:
    """Copy of ``direction`` with every shot's ``asset_ids`` rebuilt from the sheets (D5).

    Order: actors of the shot's beats, then ``acting`` actors, then the items its
    ``primary_beat_ids`` reach (#999 D5, needs ``item_refs``), then the scene's background;
    de-duplicated. Refs with no asset are skipped. The model's own ids are dropped.
    """
    characters = _asset_index(assets, "character")
    props = _asset_index(assets, "prop")
    items_by_beat = beat_items(script, item_refs)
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
            asset_id = props.get(ref) if is_item_ref(ref) else characters.get(ref)
            if asset_id and asset_id not in ids:
                ids.append(asset_id)
        for beat_id in shot.get("primary_beat_ids", []):
            for item in items_by_beat.get(beat_id, []):
                asset_id = props.get(item)
                if asset_id and asset_id not in ids:
                    ids.append(asset_id)
        background = backgrounds.get(locations.get(shot.get("scene_id")) or "")
        if background and background not in ids:
            ids.append(background)
        shot["asset_ids"] = ids
    return linked


def any_sheet_drawn(script: dict[str, Any], assets: list[dict[str, Any]]) -> bool:
    """True when at least one of the script's characters or places has a sheet in ``assets``.

    An auto-started direction (#1023) with none would link no sheet to any shot; the PD then has
    to run direction again after drawing them (2026-11-13 batch 1 run).
    """
    characters = _asset_index(assets, "character")
    backgrounds = _asset_index(assets, "background")
    for scene in script.get("scenes", []):
        if scene.get("location_ref") in backgrounds:
            return True
        for beat in scene.get("beats", []):
            if any(ref in characters for ref in beat.get("actor_refs", [])):
                return True
    return False


def missing_entities(
    script: dict[str, Any],
    assets: list[dict[str, Any]],
    item_refs: dict[str, list[str]] | None = None,
    item_ids: Iterable[str] | None = None,
) -> dict[str, list[str]]:
    """Script actors and places with no sheet, in order of first appearance (R7).

    With ``item_refs`` (the run's ``sourceItemRefs``, #999 D8) also ``items``: the items the
    script's beats reach with no item sheet. Without it the result has no ``items`` key.

    IA (owner decisions F-1..F-3, 2026-11-19): the script may name an item as a beat actor ("she
    reacts to the phone"). An actor is an item when ``item_ids`` (the glossary's ITEM ids) or
    ``item_refs`` name it (F-2); an object sheet alone does not make it one, as the page's shared
    cases say (``rc3_missing_sheet_cases.json``). Such an actor is never a missing character; with an
    ``items`` key it is listed there when it has no item sheet. Items never hold the automatic
    start (#1025 D1).
    """
    characters = _asset_index(assets, "character")
    backgrounds = _asset_index(assets, "background")
    props = _asset_index(assets, "prop")
    known_items = set(item_ids or ())
    known_items.update(i for found in (item_refs or {}).values() for i in found or [])
    missing_characters: list[str] = []
    missing_locations: list[str] = []
    item_actors: list[str] = []
    for scene in script.get("scenes", []):
        place = scene.get("location_ref")
        if place and place not in backgrounds and place not in missing_locations:
            missing_locations.append(place)
        for beat in scene.get("beats", []):
            for ref in beat.get("actor_refs", []):
                # #1039 D1: an ``I_`` ID is always an item; IA F-2: so is a glossary item. Either drawn as a character
                # is missing nowhere.
                if (is_item_ref(ref) or ref in known_items) and ref not in characters:
                    if ref not in item_actors:
                        item_actors.append(ref)
                elif ref not in characters and ref not in missing_characters:
                    missing_characters.append(ref)
    missing: dict[str, list[str]] = {
        "characters": missing_characters,
        "locations": missing_locations,
    }
    if item_refs is not None:
        items = [i for i in script_items(script, item_refs) if i not in props]
        items.extend(i for i in item_actors if i not in props and i not in items)
        missing["items"] = items
    return missing


def auto_start_blockers(missing: dict[str, Any] | None) -> dict[str, list[str]]:
    """What holds an automatic Direction start: script characters and places with no sheet.

    ``items`` are ignored on purpose (#1025 D1): a missing item sheet never holds the start.
    """
    missing = missing or {}
    return {
        "characters": [r for r in missing.get("characters") or [] if isinstance(r, str) and r],
        "locations": [r for r in missing.get("locations") or [] if isinstance(r, str) and r],
    }


def run_check_direction(
    direction: dict[str, Any],
    script: dict[str, Any],
    assets: list[dict[str, Any]],
    *,
    shot_rules: bool = False,
    brief: dict[str, Any] | None = None,
) -> list[str]:
    """``check_direction`` against the snapshot's asset IDs (R6). R0.3: with the background binding check on, a shot
    whose own scene background is missing or replaced by another place's is a check error too.

    ``shot_rules`` (Step 4 direction reading, a marked direction only): the one-framing rule
    (``SHOT_MULTI_FRAMING:<shot_id>``), the brief's ``text_policy`` (``SHOT_TEXT_POLICY:<shot_id>``) and the shot
    budget against ``brief.target_duration_sec`` (``SHOT_BUDGET``) are check errors too. Never for an unmarked direction, so an older one is never refused for a rule it was not
    made under."""
    from app.config import get_settings

    errors = contracts.check_direction(direction, script, [a["asset_id"] for a in assets])
    if get_settings().rc3_background_binding_check_enabled and not any(e.startswith("SCHEMA") for e in errors):
        from app.core import rc3_background_binding

        binding_errors, _details = rc3_background_binding.direction_check(direction, script, assets)
        errors = [*errors, *(e for e in binding_errors if e not in errors)]
    if shot_rules and not any(e.startswith("SCHEMA") for e in errors):
        from app.core import rc3_direction_reading

        errors = [*errors, *(e for e in rc3_direction_reading.shot_rule_codes(direction, brief, script) if e not in errors)]
    return errors


def direction_payload(run: dict[str, Any], source_paragraphs: dict[str, Any] | None = None) -> dict[str, Any]:
    """Prompt 03 user payload: exactly the five RC3 inputs (R4); presets are off.

    E-02 (D9): ``source_paragraphs`` (``rc3_direction_source.build``) is added last, only when it holds a paragraph;
    ``None`` or empty gives exactly the five inputs.
    """
    payload = {
        "brief": run.get("brief") or {},
        "script": run["script"],
        "story_view": (run.get("views") or {})["story"],
        "StoryPack": run["storyPack"],
        "preset_candidates": [],
    }
    if source_paragraphs:
        payload["source_paragraphs"] = source_paragraphs
    return payload


def direction_digest(direction: dict[str, Any]) -> str:
    return contracts.digest(direction)


def canonical(value: Any) -> str:
    """Stable JSON text for a pin: sorted keys, no spaces, non-ASCII kept (#1027 S4, S6)."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def beats_text(script: dict[str, Any], shot: dict[str, Any]) -> str:
    """The beat text one shot reads (#1027 S1): its ``primary_beat_ids`` in order.

    One line per beat: ``beat_id``, speaker refs, text, tab separated. A beat ID the script no
    longer holds reads as empty text. A shot with no beats is ``""``.
    """
    # Read leniently: a scene without ``beats`` reads as no beats (the pin is a note, never a crash).
    beats = {
        b.get("beat_id"): b
        for scene in (script or {}).get("scenes") or []
        for b in scene.get("beats") or []
    }
    lines = []
    for beat_id in shot.get("primary_beat_ids") or []:
        beat = beats.get(beat_id) or {}
        speaker = ",".join(beat.get("actor_refs") or [])
        lines.append(f"{beat_id}\t{speaker}\t{beat.get('text') or ''}")
    return "\n".join(lines)


def shot_beats(direction: dict[str, Any], script: dict[str, Any]) -> dict[str, str]:
    """The ``shotBeats`` a new direction pins: every shot's beat text (#1027 S1)."""
    return {
        shot["shot_id"]: beats_text(script, shot)
        for shot in direction.get("shots") or []
        if shot.get("shot_id")
    }


# --------------------------------------------------------------------------- PD edits (#996)

SHOT_TEXT_FIELDS = (
    "purpose",
    "entry_state",
    "exit_state",
    "camera_movement",
    "focus",
    "composition",
    "audio_intent",
)
_EDITABLE_FIELDS = {*SHOT_TEXT_FIELDS, "acting", "asset_ids"}


class Rc3DirectionEditError(Exception):
    """A PD edit the core refuses. ``code`` is the stable machine-readable reason."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code


def _find_shot(direction: dict[str, Any], shot_id: str) -> dict[str, Any]:
    for shot in direction.get("shots") or []:
        if shot.get("shot_id") == shot_id:
            return shot
    raise Rc3DirectionEditError("shot_not_found", shot_id)


def _acting_key(entry: dict[str, Any]) -> str:
    return f"{entry.get('beat_id')}|{entry.get('actor_ref')}"


def _record(
    shot_id: str | None, field: str | None, before: Any, after: Any, acting_key: str | None = None
) -> dict:
    return {
        "kind": "edit",
        "shotId": shot_id,
        "field": field,
        "actingKey": acting_key,
        "before": before,
        "after": after,
    }


def apply_shot_edit(
    direction: dict[str, Any],
    shot_id: str,
    fields: dict[str, Any],
    asset_ids_allowed: list[str],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Change one shot's editable fields on a copy of ``direction`` (D2-D4, D11).

    ``fields`` holds any of the seven text fields, ``acting`` (same entries, same order,
    only ``instruction`` changed) and ``asset_ids`` (unique, a subset of
    ``asset_ids_allowed``, PD order). Returns ``(new_direction, records)``, one record per
    text field, per changed ``acting`` entry, and one for ``asset_ids`` if it changed.
    Never re-links assets (D11). Raises ``Rc3DirectionEditError``: ``shot_not_found``,
    ``unknown_field``, ``empty_text``, ``acting_locked``, ``asset_unknown``,
    ``nothing_to_change``.
    """
    unknown = sorted(set(fields) - _EDITABLE_FIELDS)
    if unknown:
        raise Rc3DirectionEditError("unknown_field", ", ".join(unknown))

    new_direction = copy.deepcopy(direction)
    shot = _find_shot(new_direction, shot_id)
    records: list[dict[str, Any]] = []

    for name in SHOT_TEXT_FIELDS:
        if name not in fields:
            continue
        value = fields[name]
        if not isinstance(value, str) or not value.strip():
            raise Rc3DirectionEditError("empty_text", name)
        if value != shot.get(name):
            records.append(_record(shot_id, name, shot.get(name), value))
            shot[name] = value

    if "acting" in fields:
        incoming = fields["acting"]
        current = shot.get("acting") or []
        if not isinstance(incoming, list) or len(incoming) != len(current):
            raise Rc3DirectionEditError("acting_locked", "entries cannot be added or removed")
        for entry, new in zip(current, incoming):
            if not isinstance(new, dict) or set(new) - {"beat_id", "actor_ref", "instruction"}:
                raise Rc3DirectionEditError("acting_locked", "only instruction can change")
            if (
                new.get("beat_id") != entry.get("beat_id")
                or new.get("actor_ref") != entry.get("actor_ref")
            ):
                raise Rc3DirectionEditError("acting_locked", "entries cannot be reordered")
            instruction = new.get("instruction")
            if not isinstance(instruction, str) or not instruction.strip():
                raise Rc3DirectionEditError("empty_text", "acting")
            if instruction != entry.get("instruction"):
                records.append(
                    _record(
                        shot_id, "acting", entry.get("instruction"), instruction,
                        acting_key=_acting_key(entry),
                    )
                )
                entry["instruction"] = instruction

    if "asset_ids" in fields:
        ids = fields["asset_ids"]
        if (
            not isinstance(ids, list)
            or len(set(ids)) != len(ids)
            or any(i not in asset_ids_allowed for i in ids)
        ):
            raise Rc3DirectionEditError("asset_unknown")
        before = list(shot.get("asset_ids") or [])
        if ids != before:
            records.append(_record(shot_id, "asset_ids", before, list(ids)))
            shot["asset_ids"] = list(ids)

    if not records:
        raise Rc3DirectionEditError("nothing_to_change")
    return new_direction, records


def shot_text(direction: dict[str, Any], shot_id: str) -> str:
    """The direction text a frame reads for one shot (#1027 S4).

    Canonical JSON of the seven text fields, ``acting`` and ``asset_ids``. ``""`` for an
    unknown shot.
    """
    for shot in direction.get("shots") or []:
        if shot.get("shot_id") == shot_id:
            return canonical(
                {
                    **{name: shot.get(name) for name in SHOT_TEXT_FIELDS},
                    "acting": shot.get("acting") or [],
                    "asset_ids": shot.get("asset_ids") or [],
                }
            )
    return ""


def beats_changed(direction_doc: dict[str, Any], script: dict[str, Any]) -> list[str]:
    """Shot IDs whose beat text differs from the direction's pin, in shot order (#1027 S3).

    Empty for a direction without ``shotBeats`` (made before #1027): it stays on the digest rule
    and shows no per-shot note.
    """
    pinned = direction_doc.get("shotBeats")
    if not isinstance(pinned, dict):
        return []
    current = shot_beats(direction_doc.get("direction") or {}, script)
    return [sid for sid, text in current.items() if pinned.get(sid) != text]


def refresh_shot_beats(
    direction_doc: dict[str, Any],
    direction: dict[str, Any],
    script: dict[str, Any],
    shot_ids: list[str],
) -> dict[str, str] | None:
    """The ``shotBeats`` entries an edit, reset or keep writes for ``shot_ids`` (#1027 S3).

    ``None`` for a direction without ``shotBeats``: it gets no pin from an edit.
    """
    if not isinstance(direction_doc.get("shotBeats"), dict):
        return None
    current = shot_beats(direction, script)
    return {sid: current[sid] for sid in shot_ids if sid in current}


def keep_shot(
    direction_doc: dict[str, Any], script: dict[str, Any], shot_id: str
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The PD keeps one shot as it is after a beat edit (#1027 S3).

    The direction is returned unchanged (a copy) with one ``keep`` record; the caller refreshes
    ``shotBeats`` for the shot. Raises ``shot_not_found``, and ``nothing_to_change`` when the shot
    shows no note (including a direction made before #1027).
    """
    direction = copy.deepcopy(direction_doc.get("direction") or {})
    _find_shot(direction, shot_id)
    if shot_id not in beats_changed(direction_doc, script):
        raise Rc3DirectionEditError("nothing_to_change")
    return direction, [
        {"kind": "keep", "shotId": shot_id, "field": None, "actingKey": None,
         "before": None, "after": None}
    ]


def _require_model(model_direction: dict[str, Any] | None) -> dict[str, Any]:
    if not model_direction:
        raise Rc3DirectionEditError("no_model_direction")
    return model_direction


def reset_shot(
    direction: dict[str, Any], model_direction: dict[str, Any] | None, shot_id: str
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Restore one shot's editable fields from the model copy."""
    model = _require_model(model_direction)
    new_direction = copy.deepcopy(direction)
    shot = _find_shot(new_direction, shot_id)
    original = _find_shot(model, shot_id)
    if shot == original:
        raise Rc3DirectionEditError("nothing_to_change")
    for name in (*SHOT_TEXT_FIELDS, "acting", "asset_ids"):
        if name in original:
            shot[name] = copy.deepcopy(original[name])
    return new_direction, [
        {"kind": "reset_shot", "shotId": shot_id, "field": None, "actingKey": None,
         "before": None, "after": None}
    ]


def reset_all(
    direction: dict[str, Any], model_direction: dict[str, Any] | None
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Replace the whole direction with the model copy."""
    model = _require_model(model_direction)
    if direction == model:
        raise Rc3DirectionEditError("nothing_to_change")
    return copy.deepcopy(model), [
        {"kind": "reset_all", "shotId": None, "field": None, "actingKey": None,
         "before": None, "after": None}
    ]


def storyboard_is_current(direction: dict[str, Any], storyboard: dict[str, Any]) -> bool:
    """D7, #1027 S4: whether the storyboard still fits the direction.

    A storyboard with ``shotDirections`` is current while its keys are exactly the direction's
    shot IDs: a #996 edit cannot add, remove or reorder shots, so an edit leaves it current and
    ``direction_changed_shots`` notes the touched frame. Without it (made before #1027) the
    storyboard pins the direction's digest.

    Both rules fail open when what they compare is missing, like ``direction_is_current``.
    """
    pinned_shots = storyboard.get("shotDirections")
    if isinstance(pinned_shots, dict):
        shots = (direction.get("direction") or {}).get("shots")
        if not shots:
            return True
        return set(pinned_shots) == {s.get("shot_id") for s in shots}
    current = direction.get("directionDigest")
    pinned = storyboard.get("directionDigest")
    if not current or not pinned:
        return True
    return pinned == current

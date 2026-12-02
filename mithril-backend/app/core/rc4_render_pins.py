"""C-07 (S3-407A, M7): the pictures and record versions a keyframe or clip used, pinned, and what changed since.

The Step 3 proposal, section 9.5: "the picture itself is pinned (today an image replaced from the older screen goes
unnoticed, R-11), and so are views, crops and room versions (today they are read live, audit 9.4)". The master plan's
C-07 row: "Pin views, crops and versions", acceptance "A changed view or crop is detected".

**What is pinned** (``pins_of``), for one draw, from the references it sent and the Step 3 package (K-3, A-19) built for
it:

- ``records``: each entity the draw shows (the character, item and place IDs of its pictures, and the cast the shot's
  scene names), with the record that stands for it in the package (``lookup``), whether it is approved there, and its
  approved ``version`` and ``digest`` and the sheet card the package pins for it (``pins.records``, ``pins.sheets``).
  An entity with no record in the package is pinned as such (``recordKey`` None): a record linked later is a change;
- ``views``: each background picture sent (a zone view, a place plate, the master), by its view name and its address;
- ``crops``: each identity crop sent, with the sheet it was cut from and the crop cache key;
- ``sheets``: each whole sheet sent (a character or item sheet, or an approved state sheet in its place).

Every picture is pinned, approved or not: rooms are not in the package yet (``pins.rooms`` is None until K-4b reaches
it, A19-D1), so pinning only approved pictures would pin no view at all. Each picture says whether it is the approved
one: its sheet document is the card the package pins for its entity's approved record (``approved``).

Addresses are compared as the sheet pin compares them (S3-007, O-7, ``rc3_direction.normalize_image_address``): spaces
trimmed, the cache-busting ``?t=`` dropped. Known limit, as S3-007's (O-9): a picture redrawn at the same address is
not seen.

**What changed** (``changes``): the pinned entries read again now (a record's version, a view's picture, a crop's
picture and the sheet it was cut from, a sheet's picture), compared one by one. Only what was pinned is compared: a
picture added since is not a change of this draw. A change is reported, never acted on: nothing here redraws anything.

**The record on a document** (``record``): every key of ``RECORD_KEYS`` is written on each draw, a refusal's lists
empty, so a merge write (``upsert_frame`` is ``set(merge=True)``) never keeps another draw's pins (the C-05 review's
C05-R-M1). The lists are lists, not maps, for the same reason: Firestore merges maps key by key. A keyframe's record
carries the draw's ``imageKey``; its pins are read back only for the picture the frame holds now (``unchecked``).

Pure: no I/O, no clock, no settings. The reads are ``app.services.rc4_render_pins``.
"""

from __future__ import annotations

from typing import Any

from app.core import rc3_identity
from app.core.rc3_direction import BACKGROUND_PREFIX, CHARACTER_PREFIX, ITEM_PREFIX, normalize_image_address
from app.core import rc3_zone_views
from app.core.rc3_zone_views import MEDIUM, VIEW_PREFIX

SCHEMA = "rc4.render_pins.v1"
PREFIXES = (CHARACTER_PREFIX, ITEM_PREFIX, BACKGROUND_PREFIX)

# Why a draw pinned nothing (besides the package's own refusals: OFF, NOT_OPTED_IN, SCRIPT, PARAGRAPHS).
SOURCE_UNAVAILABLE = "source_unavailable"  # the run's text (the package's paragraphs) could not be read
READ_FAILED = "read_failed"  # the package could not be read
BUILD_FAILED = "build_failed"  # the pins could not be made from what was read

# Why a keyframe's pins were not checked by its clip.
NO_PINS = "no_pins"  # the frame has no pins (drawn with the switch off, or before C-07)
PINS_REFUSED = "pins_refused"  # the frame's draw pinned nothing (a refusal)
OTHER_DRAW = "other_draw"  # the pins belong to another draw than the picture the frame holds now

# What changed since a draw.
RECORD_CHANGED = "record_changed"  # another record, state, version, digest or sheet card stands for the entity
RECORD_NOT_APPROVED = "record_not_approved"  # the entity's record was approved and is not any more
VIEW_CHANGED, VIEW_GONE = "view_changed", "view_gone"
CROP_CHANGED, CROP_SHEET_CHANGED, CROP_GONE = "crop_changed", "crop_sheet_changed", "crop_gone"
SHEET_CHANGED, SHEET_GONE = "sheet_changed", "sheet_gone"

RECORD_KEYS = ("schema", "imageKey", "jobId", "refused", "package", "records", "views", "crops", "sheets", "keyframe")
PICTURES = ("views", "crops", "sheets")
_RECORD_FIELDS = ("recordKey", "stateKey", "approved", "version", "digest", "cardId")


def entity_of(asset_id: Any) -> str | None:
    """The script ID a picture's asset stands for (``CHAR:C_HAYUN`` -> ``C_HAYUN``), or None for any other asset."""
    if not isinstance(asset_id, str):
        return None
    for prefix in PREFIXES:
        if asset_id.startswith(prefix) and len(asset_id) > len(prefix):
            return asset_id[len(prefix):]
    return None


def entities_of(references: Any, names: Any = ()) -> list[str]:
    """The entities a draw shows: those of its pictures and the cast ``names`` (entity IDs) of its scene, once each."""
    found = {entity_of(r.get("assetId")) for r in references or [] if isinstance(r, dict)}
    found |= {n for n in names or () if isinstance(n, str) and n}
    return sorted(e for e in found if e)


def records_of(package: dict[str, Any], ids: list[str]) -> list[dict[str, Any]]:
    """Each ID with the record that stands for it in ``package`` and, when approved there, its pinned version, digest
    and sheet card. An ID no link holds is pinned with no record."""
    lookup = package.get("lookup") or {}
    pins = package.get("pins") or {}
    versions, sheets = pins.get("records") or {}, pins.get("sheets") or {}
    out = []
    for script_id in ids:
        item = lookup.get(script_id) or {}
        key, state = item.get("recordKey"), item.get("stateKey")
        approved = item.get("approved") is True
        version = versions.get(key) or {} if approved else {}
        card = ((sheets.get(key) or {}).get("record" if state is None else state) or {}).get("cardId") if approved else None
        out.append({"id": script_id, "recordKey": key, "stateKey": state, "approved": approved,
                    "version": version.get("version"), "digest": version.get("digest"), "cardId": card})
    return out


def _kind(reference: Any) -> str | None:
    """``views``, ``crops`` or ``sheets`` for a picture of a character, item or place; None for anything else (an
    ability's effect, a text card)."""
    if not isinstance(reference, dict) or entity_of(reference.get("assetId")) is None or not reference.get("imageRef"):
        return None
    if reference.get("crop"):
        return "crops"
    if reference.get("role") == "background" or str(reference["assetId"]).startswith(BACKGROUND_PREFIX):
        return "views"
    return "sheets" if reference.get("role", "sheet") == "sheet" else None


def pins_of(package: dict[str, Any], *, entities: list[str], references: Any,
            sources: dict[str, Any] | None) -> dict[str, Any]:
    """What one draw used: ``{package, records, views, crops, sheets}``. ``references`` are the pictures it sent, as
    sent (crops in place of sheets); ``sources`` the asset sources it drew from (each picture's sheet document)."""
    records = records_of(package, entities)
    by_id = {r["id"]: r for r in records}
    found: dict[str, list[dict[str, Any]]] = {kind: [] for kind in PICTURES}
    for reference in references or []:
        kind = _kind(reference)
        if kind is None:
            continue
        source = (sources or {}).get(reference["assetId"])
        source = source if isinstance(source, dict) else {}
        record = by_id.get(entity_of(reference["assetId"])) or {}
        doc = source.get("docId") or None
        picture = {"assetId": reference["assetId"], "sheetType": source.get("sheetType") or None, "docId": doc,
                   "sheetState": reference.get("stateKey") or source.get("stateKey") or None,
                   "recordKey": record.get("recordKey"),
                   "approved": bool(record.get("approved") and doc and doc == record.get("cardId")),
                   "image": normalize_image_address(reference["imageRef"])}
        if kind == "views":
            picture["view"] = reference.get("view") or None
        elif kind == "crops":
            sheet = reference.get("sheetImageRef")
            picture.update(crop=reference["crop"], sheetImage=normalize_image_address(sheet),
                           cropKey=rc3_identity.crop_key(sheet) if isinstance(sheet, str) and sheet else None)
        found[kind].append(picture)
    return {"package": {"schema": package.get("schema"), "digest": package.get("digest")}, "records": records,
            **found}


def record(found: dict[str, Any] | None = None, *, image_key: str | None = None, job_id: str | None = None,
           refused: str | None = None, keyframe: dict[str, Any] | None = None) -> dict[str, Any]:
    """The ``renderPins`` a draw writes: every key of ``RECORD_KEYS``. A refusal pins nothing."""
    out: dict[str, Any] = {"schema": SCHEMA, "imageKey": image_key, "jobId": job_id, "refused": refused,
                           "package": None, "records": [], "views": [], "crops": [], "sheets": [], "keyframe": keyframe}
    if found is not None and refused is None:
        out.update({k: found[k] for k in ("package", "records", *PICTURES)})
    return out


def unchecked(stored: Any, image_key: Any) -> str | None:
    """Why a frame's pins cannot be checked for the picture it holds now (``image_key``), or None when they can."""
    if not isinstance(stored, dict) or stored.get("schema") != SCHEMA:
        return NO_PINS
    if stored.get("refused") is not None:
        return PINS_REFUSED
    if not image_key or stored.get("imageKey") != image_key:
        return OTHER_DRAW
    return None


def _by(entries: Any, *keys: str) -> dict[tuple, dict[str, Any]]:
    return {tuple(e.get(k) for k in keys): e for e in entries or [] if isinstance(e, dict)}


def changes(pinned: dict[str, Any], now: dict[str, Any]) -> list[dict[str, Any]]:
    """What changed of what ``pinned`` holds, read again as ``now`` (``pins_of``'s shape, or the services' reading):
    records, then views, crops and sheets, each in its pinned order. [] when nothing pinned changed."""
    out: list[dict[str, Any]] = []
    records = _by(now.get("records"), "id")
    for was in pinned.get("records") or []:
        is_ = records.get((was["id"],)) or {}
        if tuple(was.get(k) for k in _RECORD_FIELDS) != tuple(is_.get(k) for k in _RECORD_FIELDS):
            kind = RECORD_NOT_APPROVED if was.get("approved") and not is_.get("approved") else RECORD_CHANGED
            out.append({"kind": kind, "id": was["id"], "recordKey": was.get("recordKey")})
    views = _by(now.get("views"), "assetId", "view")
    for was in pinned.get("views") or []:
        is_ = views.get((was["assetId"], was.get("view"))) or {}
        if not is_.get("image"):
            out.append({"kind": VIEW_GONE, "assetId": was["assetId"], "view": was.get("view")})
        elif is_["image"] != was.get("image"):
            out.append({"kind": VIEW_CHANGED, "assetId": was["assetId"], "view": was.get("view")})
    crops = _by(now.get("crops"), "assetId", "crop")
    for was in pinned.get("crops") or []:
        is_ = crops.get((was["assetId"], was["crop"])) or {}
        kind = (CROP_SHEET_CHANGED if is_.get("sheetImage") != was.get("sheetImage") else
                CROP_GONE if not is_.get("image") else
                CROP_CHANGED if is_["image"] != was.get("image") else None)
        if kind:
            out.append({"kind": kind, "assetId": was["assetId"], "crop": was["crop"]})
    sheets = _by(now.get("sheets"), "assetId")
    for was in pinned.get("sheets") or []:
        is_ = sheets.get((was["assetId"],)) or {}
        if not is_.get("image"):
            out.append({"kind": SHEET_GONE, "assetId": was["assetId"]})
        elif is_["image"] != was.get("image"):
            out.append({"kind": SHEET_CHANGED, "assetId": was["assetId"]})
    return out


def sheet_image(sheet_type: Any, doc: Any) -> str:
    """The picture a sheet document holds now, as a direction takes it (``rc3_direction.build_assets``): a prop's design
    sheet, a background's first angle with an image. "" when it has none."""
    if not isinstance(doc, dict):
        return ""
    if sheet_type == "background":
        angles = doc.get("angles")
        return next((a["imageRef"] for a in angles if isinstance(a, dict) and isinstance(a.get("imageRef"), str)
                     and a["imageRef"].strip()), "") if isinstance(angles, list) else ""
    image = doc.get("designSheetImageRef")
    return image.strip() if isinstance(image, str) else ""


def view_image(background: Any, view: Any, source_image: Any) -> str:
    """The picture a background shows now under ``view`` (normalized, "" when it has none): the angle of that name (a
    zone view keeps its ``view:`` prefix, a place plate is named without it), or, for a picture sent with no view
    name, the image the direction's source reads now."""
    if not view:
        return normalize_image_address(source_image)
    angles = background.get("angles") if isinstance(background, dict) else None
    for angle in angles if isinstance(angles, list) else []:
        if isinstance(angle, dict) and angle.get("angle") in (view, VIEW_PREFIX + str(view)):
            return normalize_image_address(angle.get("imageRef"))
    return ""


def _sheet_now(picture: dict[str, Any], docs: dict[tuple, Any], state_sheets: Any) -> str:
    """The sheet a picture's asset would be sent now (normalized): its sheet document's picture, or, for a picture sent
    as an approved state sheet (W4), that state sheet while it is still drawn from that picture
    (``rc3_state_refs.sources_for_shot``'s rule)."""
    base = sheet_image(picture.get("sheetType"), docs.get((picture.get("sheetType"), picture.get("docId"))))
    if picture.get("sheetState"):
        sheet = next((s for s in state_sheets or [] if isinstance(s, dict) and s.get("status") == "approved"
                      and s.get("assetId") == picture["assetId"] and s.get("stateKey") == picture["sheetState"]), None)
        if sheet and sheet.get("imageRef") and sheet.get("baseImageRef") == base:
            return normalize_image_address(sheet["imageRef"])
    return normalize_image_address(base)


def _view_now(picture: dict[str, Any], docs: dict[tuple, Any], state_sheets: Any) -> str:
    """The picture a background picture reads as now, by how it was obtained (review C07-R-M1), not by the labels later
    steps keep: a zone view or a plate (a named angle other than ``medium``) is that angle, even when the source still
    carries the state sheet it replaced (reference integrity off); any other picture is what the source held before
    the views, that is the approved state sheet while it is still drawn from the live sheet (W4), else the live sheet
    (the first angle with a picture). ``medium`` names no picture of its own: the word match keeps the picture the
    source held, and the people fallback sends the medium angle, so a ``medium`` picture is unchanged while it is
    either one."""
    room = docs.get(("background", picture.get("docId")))
    view = picture.get("view")
    if view and view != MEDIUM:
        return view_image(room, view, None)
    held = [_sheet_now({**picture, "sheetType": "background"}, docs, state_sheets)]
    if view == MEDIUM:
        held.append(normalize_image_address((rc3_zone_views.medium_angle(room) or {}).get("imageRef")))
    was = picture.get("image")
    return was if was and was in held else next((h for h in held if h), "")


def now_of(pinned: dict[str, Any], package: dict[str, Any], *, props: Any, backgrounds: Any, state_sheets: Any,
           crop_docs: dict[str, Any]) -> dict[str, Any]:
    """What ``pinned`` reads as now, in ``pins_of``'s shape, for ``changes``: each pinned record in ``package`` (built
    now), each view from its background document by how it was obtained (``_view_now``), each sheet from its sheet document (or state sheet), each crop from
    the crop cache document of the sheet it was cut from (``crop_docs``, by cache key; a crop the PD rejected reads as
    none) together with the sheet its asset would be sent now."""
    docs: dict[tuple, Any] = {}
    for sheet_type, listed in (("prop", props), ("background", backgrounds)):
        for doc in listed or []:
            if isinstance(doc, dict):
                docs.setdefault((sheet_type, str(doc.get("id") or "")), doc)
    views = [{"assetId": v["assetId"], "view": v.get("view"), "image": _view_now(v, docs, state_sheets)}
             for v in pinned.get("views") or []]
    crops = []
    for c in pinned.get("crops") or []:
        doc = crop_docs.get(c.get("cropKey"))
        cut = (doc.get("crops") or {}).get(c["crop"]) if rc3_identity.usable(doc) else None
        crops.append({"assetId": c["assetId"], "crop": c["crop"], "image": normalize_image_address(cut),
                      "sheetImage": _sheet_now(c, docs, state_sheets)})
    sheets = [{"assetId": s["assetId"], "image": _sheet_now(s, docs, state_sheets)} for s in pinned.get("sheets") or []]
    return {"records": records_of(package, [r["id"] for r in pinned.get("records") or []]), "views": views,
            "crops": crops, "sheets": sheets}

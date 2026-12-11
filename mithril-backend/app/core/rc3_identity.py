"""Audit P1.3 (RC-03): identity assets. Pure apart from Pillow, with no network or database I/O.

A character sheet is a PD document: one page of turnaround, expression, mouth-shape and pose panels.
Sent whole as a keyframe or clip reference, it brought its printed labels, its layout and up to 25
figures into the frame (VIS-04). One vision call per sheet image returns the boxes of the panels a
frame needs. Code cuts each box onto plain grey:

- **face:** the neutral, front-facing face close-up;
- **body:** one standing, head-to-toe figure;
- **torso:** the neck-down front view, used only for a character whose face is never shown.

Once a sheet has crops, keyframes and clips receive them and never the sheet. A sheet without crops,
or with crops the PD rejected, is still sent as before, and the frame records ``legacyReference``.

**Source constraints outrank sheets and cards (VIS-14).** A character whose face the source never
shows is sent without a face crop, and the prompt says so.

**Outfits (VIS-12).** A source-changed outfit with no drawn image of its own is sent as the face crop
only. The body crop would pin the sheet's costume; the outfit itself comes from the text.
"""

from __future__ import annotations

import hashlib
import io
from typing import Any

FACE, BODY, TORSO = "face", "body", "torso"
KINDS = (FACE, BODY, TORSO)
GREY = (128, 128, 128)
SCALE = 1000
MIN_SIDE = 30  # of SCALE: a box under 3 % of the page on a side is not a panel
GROW = 0.02  # each box grows this share of its size, so a figure's edge is not shaved off
MARGIN = 0.08  # grey border around each crop, as a share of its longer side

AUTO, APPROVED, REJECTED = "auto", "approved", "rejected"
DECISIONS = (APPROVED, REJECTED)

FACE_HIDDEN = "face_hidden"
CONSTRAINT_KINDS = (FACE_HIDDEN,)

HAIR_COLOURS = ("black", "brown", "blonde", "red", "light", "blue", "green", "purple", "pink", "other")
EYE_COLOURS = ("black", "brown", "blue", "green", "grey", "red", "gold", "purple", "other")

VARIANT_HAIR = "VARIANT_HAIR_COLOUR"
VARIANT_EYES = "VARIANT_EYE_COLOUR"

MAX_AGE_NOTE = 120
MAX_CONSTRAINT_NOTE = 200


def crop_key(image_ref: str) -> str:
    """The cache key: the exact sheet image the crops were cut from (a redrawn sheet gets new crops)."""
    return hashlib.sha1(f"crop|{image_ref}".encode()).hexdigest()[:32]


# --- the vision reply ----------------------------------------------------------------------------

def _box_schema() -> dict[str, Any]:
    return {"type": "array", "items": {"type": "integer"}}


def reply_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "required": ["face", "body", "torso", "hair_colour", "eye_colour", "printed_text"],
        "properties": {
            "face": _box_schema(),
            "body": _box_schema(),
            "torso": _box_schema(),
            "hair_colour": {"type": "string", "enum": list(HAIR_COLOURS)},
            "eye_colour": {"type": "string", "enum": list(EYE_COLOURS)},
            "printed_text": {"type": "boolean"},
        },
    }


def _is_box(value: Any, allow_empty: bool = False) -> bool:
    if allow_empty and value == []:
        return True
    return isinstance(value, list) and len(value) == 4 and all(isinstance(v, int) for v in value)


def reply_errors(reply: Any) -> list[str]:
    if not isinstance(reply, dict):
        return ["SCHEMA:not an object"]
    errors = [f"SCHEMA:$.{k}" for k in (FACE, BODY) if not _is_box(reply.get(k))]
    if not _is_box(reply.get(TORSO), allow_empty=True):
        errors.append("SCHEMA:$.torso")
    return errors


def box_errors(kind: str, box: Any, width: int, height: int) -> list[str]:
    """Why a box cannot be the panel it names, or [] when it can.

    Boxes are ``[ymin, xmin, ymax, xmax]`` on a 0–1000 scale (the vision model's convention). The
    shape checks are loose: they catch a box around the wrong kind of panel, not a slightly loose one.
    """
    tag = kind.upper()
    if not _is_box(box):
        return [f"{tag}_BOX_MISSING"]
    ymin, xmin, ymax, xmax = box
    if not (0 <= ymin < ymax <= SCALE and 0 <= xmin < xmax <= SCALE):
        return [f"{tag}_BOX_OUT_OF_PAGE"]
    if ymax - ymin < MIN_SIDE or xmax - xmin < MIN_SIDE:
        return [f"{tag}_BOX_TOO_SMALL"]
    w = (xmax - xmin) / SCALE * width
    h = (ymax - ymin) / SCALE * height
    ratio = w / h
    if kind == FACE and not 0.5 <= ratio <= 1.6:
        return [f"{tag}_BOX_NOT_A_FACE"]
    if kind == BODY and ratio > 1 / 1.3:
        return [f"{tag}_BOX_NOT_STANDING"]
    if kind == TORSO and ratio > 1 / 0.8:
        return [f"{tag}_BOX_NOT_A_FIGURE"]
    return []


def image_size(image: bytes) -> tuple[int, int]:
    from PIL import Image

    with Image.open(io.BytesIO(image)) as im:
        return im.size


def cut(image: bytes, box: list[int]) -> bytes:
    """One panel of the sheet on plain grey, as PNG: the box, grown a little, centred with a grey border."""
    from PIL import Image

    with Image.open(io.BytesIO(image)) as im:
        page = im.convert("RGB")
    width, height = page.size
    ymin, xmin, ymax, xmax = box
    left, top = xmin / SCALE * width, ymin / SCALE * height
    right, bottom = xmax / SCALE * width, ymax / SCALE * height
    grow_x, grow_y = (right - left) * GROW, (bottom - top) * GROW
    left, top = max(0, int(left - grow_x)), max(0, int(top - grow_y))
    right, bottom = min(width, int(right + grow_x + 0.999)), min(height, int(bottom + grow_y + 0.999))
    panel = page.crop((left, top, right, bottom))
    margin = int(max(panel.size) * MARGIN)
    canvas = Image.new("RGB", (panel.width + 2 * margin, panel.height + 2 * margin), GREY)
    canvas.paste(panel, (margin, margin))
    out = io.BytesIO()
    canvas.save(out, format="PNG")
    return out.getvalue()


def checked(reply: dict[str, Any], width: int, height: int) -> dict[str, Any]:
    """What the crop doc stores about the reply: the boxes that pass, every error, the colours."""
    boxes: dict[str, list[int]] = {}
    errors: list[str] = []
    for kind in KINDS:
        box = reply.get(kind)
        if kind == TORSO and box == []:
            continue
        found = box_errors(kind, box, width, height)
        if found:
            errors.extend(found)
        else:
            boxes[kind] = list(box)
    return {
        "boxes": boxes,
        "errors": errors,
        "hairColour": reply.get("hair_colour") if reply.get("hair_colour") in HAIR_COLOURS else None,
        "eyeColour": reply.get("eye_colour") if reply.get("eye_colour") in EYE_COLOURS else None,
        "printedText": bool(reply.get("printed_text")),
    }


def usable(doc: dict[str, Any] | None) -> bool:
    """Crops a frame may use: a face and a body cut, and not rejected by the PD."""
    if not doc or doc.get("status") == REJECTED:
        return False
    crops = doc.get("crops") or {}
    return bool(crops.get(FACE) and crops.get(BODY))


# --- which crops stand in for a sheet ------------------------------------------------------------

def choose(
    doc: dict[str, Any] | None, *, face_hidden: bool = False, outfit_without_image: bool = False, clip: bool = False
) -> dict[str, Any]:
    """Which crops replace one character's sheet: ``{"use": [kinds], "reason": str}``.

    ``use`` is None when the sheet itself must be sent (no usable crops: ``legacyReference``), and []
    when no image of the character may be sent at all (a hidden face with no neck-down view).
    """
    if not usable(doc):
        return {"use": None, "reason": "no_crops"}
    crops = (doc or {}).get("crops") or {}
    if face_hidden:
        return {"use": [TORSO] if crops.get(TORSO) else [], "reason": FACE_HIDDEN}
    if outfit_without_image:
        return {"use": [FACE], "reason": "outfit_not_drawn"}
    if clip:
        # Sandbox QA 2026-11-15: a body crop can be the neck-down view, so a clip gets the face too;
        # ``fit_limit`` drops faces again when Seedance's reference limit is reached.
        return {"use": [FACE, BODY], "reason": "clip"}
    return {"use": [FACE, BODY], "reason": "crops"}


def fit_limit(picks: list[list[str] | None], fixed: int, limit: int) -> list[list[str] | None]:
    """Picks that fit ``limit`` references with ``fixed`` others: the last characters' face crops go first.

    ``None`` is a character sent as its whole sheet (one image). A character keeps its body crop.
    """
    out = [list(p) if p is not None else None for p in picks]
    total = fixed + sum(len(p) if p is not None else 1 for p in out)
    for pick in reversed(out):
        if total <= limit:
            break
        if pick and FACE in pick and len(pick) > 1:
            pick.remove(FACE)
            total -= 1
    return out


def label(kind: str, name: str) -> str:
    return {
        FACE: f"{name}'s face",
        BODY: f"{name}, head to toe",
        TORSO: f"{name}'s outfit and build (the face is never shown)",
    }[kind]


def replace(reference: dict[str, Any], doc: dict[str, Any], use: list[str], name: str) -> list[dict[str, Any]]:
    """The crops that stand in for one sheet reference, in the reference's place."""
    crops = doc.get("crops") or {}
    return [
        {**reference, "imageRef": crops[kind], "crop": kind, "name": label(kind, name), "sheetImageRef": reference.get("imageRef")}
        for kind in use
        if crops.get(kind)
    ]


# --- CD-109 (``rc3_step45_consistency_enabled``): hair and outfit only -------------------------------------------------

# A close-up's partner at the frame edge: its images marked, labelled for hair and outfit only. A face-hidden character
# (in frame or at the edge) is never sent a head-to-toe crop, the whole sheet or the face crop: both show the face
# (VIS-14; ``choose`` sends the neck-down torso crop or nothing). Its hair reaches the prompt as the LOOK text line.
EDGE_MARK = "edge"


def hair_outfit_label(name: str, edge: bool = False) -> str:
    """The label of a reference used for hair and outfit only: never the face."""
    where = "at the frame edge only; " if edge else ""
    return f"{name}'s hair and outfit only ({where}never copy or show the face)"


def edge_references(references: list[dict[str, Any]], partners: dict[str, str],
                    face_hidden: set[str] | frozenset[str] = frozenset()) -> list[dict[str, Any]]:
    """CD-109 A: the references with each close-up partner's (``partners``: entity ID → name) face crop left out and
    its other images (a body or torso crop, or the whole sheet) marked ``edge`` and labelled for hair and outfit only:
    the partner is a blurred shoulder at the frame edge, never a face. A partner whose face the source hides
    (``face_hidden``, review B2) keeps its torso crop alone: its body crop and its whole sheet show the face and are left
    out. Every other reference unchanged. A copy."""
    out = []
    for r in references:
        asset_id = str(r.get("assetId") or "")
        entity = asset_id.split(":", 1)[1] if asset_id.startswith("CHAR:") else None
        if r.get("role", "sheet") != "sheet" or entity not in partners:
            out.append(r)
            continue
        if r.get("crop") == FACE or (entity in face_hidden and r.get("crop") != TORSO):
            continue
        out.append({**r, EDGE_MARK: True, "name": hair_outfit_label(partners[entity], edge=True)})
    return out


# --- source constraints --------------------------------------------------------------------------

def face_hidden_ids(records: dict[str, dict[str, Any]] | None) -> set[str]:
    return {
        entity_id for entity_id, record in (records or {}).items()
        if any(c.get("kind") == FACE_HIDDEN for c in record.get("constraints") or [])
    }


def constraint_block(names: list[str]) -> str | None:
    """The prompt lines for characters whose face the source never shows."""
    if not names:
        return None
    lines = [
        f"{n}'s face is never shown: draw {n} from behind, in shadow, or with the face out of frame." for n in names
    ]
    return "\n".join(["SOURCE CONSTRAINTS (these win over every reference image):", *lines])


def leads_to(start: Any, target: str, records: dict[str, dict[str, Any]] | None) -> bool:
    """Whether following the saved variant links from ``start`` reaches ``target`` (``start`` itself included).

    Step 3 M0 (S3-005): the walk stops at a character already seen, so links that already loop elsewhere never hang it.
    """
    seen: set[str] = set()
    at = start
    while isinstance(at, str) and at and at not in seen:
        if at == target:
            return True
        seen.add(at)
        at = ((records or {}).get(at) or {}).get("inheritsFrom")
    return False


def clean_record(
    raw: Any,
    entity_id: str,
    known: set[str],
    records: dict[str, dict[str, Any]] | None = None,
    stored: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """A PD-edited identity record: who this character is a variant of, the age note, the constraints.

    Step 3 M0 (S3-005): with ``records`` (the project's saved records), a NEW or CHANGED base whose saved links already
    lead back to this character is refused (``INHERITS_FROM_LOOP``), however long the chain. Fix pass 5: with
    ``stored`` (this character's record as stored now), a base equal to the stored one is unchanged: it adds no link,
    so it can make no new loop, and it is kept even when that base has no drawn sheet at the moment, so the other
    fields can still be saved. A stored link is never changed or dropped here; only the PD's own choice changes it.
    """
    if not isinstance(raw, dict):
        return {}, ["NOT_AN_OBJECT"]
    errors: list[str] = []
    inherits = raw.get("inheritsFrom") or None
    unchanged = isinstance(inherits, str) and inherits == ((stored or {}).get("inheritsFrom") or None)
    if inherits is not None and not unchanged and (
        not isinstance(inherits, str) or inherits == entity_id or inherits not in known
    ):
        errors.append("INHERITS_FROM_UNKNOWN")
        inherits = None
    if inherits is not None and not unchanged and records is not None and leads_to(inherits, entity_id, records):
        errors.append("INHERITS_FROM_LOOP")
        inherits = None
    age = str(raw.get("ageNote") or "").strip()
    if len(age) > MAX_AGE_NOTE:
        errors.append("AGE_NOTE_TOO_LONG")
        age = age[:MAX_AGE_NOTE]
    constraints = []
    for c in raw.get("constraints") or []:
        if not isinstance(c, dict) or c.get("kind") not in CONSTRAINT_KINDS:
            errors.append("CONSTRAINT_UNKNOWN")
            continue
        note = str(c.get("note") or "").strip()[:MAX_CONSTRAINT_NOTE]
        constraints.append({"kind": c["kind"], **({"note": note} if note else {})})
    return {"inheritsFrom": inherits, "ageNote": age, "constraints": constraints}, errors


RECORD_CHANGED = "RECORD_CHANGED"
# Too many saves of one project at the same moment: every attempt collided with another save; nothing was written.
RECORD_BUSY = "RECORD_BUSY"
MAX_DECISIONS = 20


def plan_save(
    raw: Any,
    entity_id: str,
    known: set[str],
    records: dict[str, dict[str, Any]],
    editor: dict[str, Any],
    base_version: int | None = None,
) -> tuple[dict[str, Any] | None, list[str]]:
    """Step 3 M0 (S3-005, fix pass 5): what one record save writes, decided from ``records`` as read INSIDE the
    transaction that writes it (``Rc3RunService.save_identity_record``), so the check and the write are one step.

    ``base_version`` is the version the PD's form started from: when the record was saved again since, nothing is
    written (``RECORD_CHANGED``), so a stale form never overwrites newer settings. Otherwise the record is cleaned
    against the stored records and this character's stored record (``clean_record``), and the stored document is
    returned with the next version and the decision trail (the last ``MAX_DECISIONS`` saves)."""
    old = records.get(entity_id) or {}
    current = int(old.get("version") or 0)
    if base_version is not None and base_version != current:
        return None, [RECORD_CHANGED]
    record, errors = clean_record(raw, entity_id, known, records, stored=old)
    if errors:
        return None, errors
    version = current + 1
    decisions = [*(old.get("decisions") or [])][-(MAX_DECISIONS - 1):]
    decisions.append({"version": version, "by": editor, "record": record})
    return {**record, "entityId": entity_id, "version": version, "updatedBy": editor, "decisions": decisions}, []


# --- variants ------------------------------------------------------------------------------------

def variant_findings(
    records: dict[str, dict[str, Any]] | None, crops_by_entity: dict[str, dict[str, Any]] | None
) -> list[dict[str, Any]]:
    """Child and adult must share hair and eye colour (VIS-08, SER-04). Warn-only.

    Compares the colours the crop call read from each variant's sheet with the sheet it inherits from.
    "other" and unknown colours are never a finding.
    """
    out = []
    crops = crops_by_entity or {}
    for entity_id, record in sorted((records or {}).items()):
        base = record.get("inheritsFrom")
        mine, theirs = crops.get(entity_id) or {}, crops.get(base) or {}
        if not base or not mine or not theirs:
            continue
        for code, field in ((VARIANT_HAIR, "hairColour"), (VARIANT_EYES, "eyeColour")):
            a, b = mine.get(field), theirs.get(field)
            if a and b and "other" not in (a, b) and a != b:
                out.append({"entityId": entity_id, "inheritsFrom": base, "code": code, "detail": f"{b} → {a}"})
    return out

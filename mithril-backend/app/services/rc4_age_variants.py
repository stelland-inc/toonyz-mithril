"""CC-12 (``rc4_age_variants_enabled``): the reads of age variants (``app/core/rc4_age_variants.py``).

``base_faces`` gives a keyframe the base face of each variant it draws (the base state's approved face crop, CC-2), read
from the base state's picture pin, with exactly the bytes the owner approved; ``list_bases`` gives the character page the
same for each variant's sheet. Both are fail-open: a variant whose base face cannot be read, is not approved, changed
bytes, or does not fit gets none, and the draw goes on as it would without the switch (the anchor is never required).
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from app.core import rc4_age_variants as core
from app.core import rc4_picture_pins as pins_core

logger = logging.getLogger(__name__)

# Why a variant's keyframe got no base face (``trace``).
BASE_IN_FRAME = "base_in_frame"  # the base state's own ID is in the shot: its own pictures are sent
NO_FACE = "no_approved_base_face"  # the base state has no current pin with approved crops holding a face
BYTES_CHANGED = "base_face_bytes_changed"  # the crop at that address is not the one the owner approved
UNREADABLE = "base_face_unreadable"
# D-1 (#1097 D14 under the switch): the variant's own face is never shown (``rc3_identity.FACE_HIDDEN``), so nothing of
# the base's face is sent for it; its hair and build reach the draw as they did before CC-12.
FACE_HIDDEN = "variant_face_hidden"
NO_ROOM = "no_room"  # the budget is full: the anchor is optional


async def read_pin(project_id: str, record_key: str, state_key: str) -> dict[str, Any] | None:
    """The picture pin of one record state, or None (no pin, or not readable)."""
    from app.services.firestore import get_db

    key = pins_core.doc_id(record_key, state_key)
    if key is None:
        return None
    try:
        snap = await get_db().document(f"projects/{project_id}/{pins_core.COLLECTION}/{key}").get()
        return snap.to_dict() if snap.exists else None
    except Exception:  # noqa: BLE001 - not readable: no base face
        logger.warning(f"[RC4-AGES] the picture pin {key} of {project_id} could not be read", exc_info=True)
        return None


async def _pin_of(project_id: str, package: dict[str, Any], variant: dict[str, Any],
                  pins: dict[str, Any] | None) -> dict[str, Any] | None:
    """The base state's pin: one already read for a base ID (``pins`` by ``CHAR:<id>``), else read."""
    for base_id in variant["baseIds"]:
        pin = (pins or {}).get(f"CHAR:{base_id}")
        if isinstance(pin, dict):
            return pin
    return await read_pin(project_id, variant["recordKey"], variant["baseState"])


async def base_faces(project_id: str, package: dict[str, Any] | None, script_ids: Any, *,
                     pins: dict[str, Any] | None, names: dict[str, str] | None, room: int,
                     download: Callable[[str], Awaitable[bytes]],
                     face_hidden: Any = ()) -> dict[str, Any]:
    """``{refs, bytes, trace}``: a labelled reference of the base face for each variant among ``script_ids`` (at most
    ``room``), the approved bytes of each by address (sent as they are), and per variant what was done. D-1: a variant
    in ``face_hidden`` (the IDs whose face the source never shows) gets none, its pin and bytes unread."""
    refs: list[dict[str, Any]] = []
    sent_bytes: dict[str, bytes] = {}
    trace: list[dict[str, Any]] = []
    ids = sorted({i for i in script_ids or () if isinstance(i, str) and i})
    for script_id, variant in core.variants(package, ids).items():
        said = {"scriptId": script_id, "baseState": variant["baseState"]}
        if script_id in face_hidden:
            trace.append({**said, "reason": FACE_HIDDEN})
            continue
        if set(variant["baseIds"]) & set(ids):
            trace.append({**said, "reason": BASE_IN_FRAME})
            continue
        face = core.base_face(await _pin_of(project_id, package, variant, pins), package, variant)
        if face is None:
            trace.append({**said, "reason": NO_FACE})
            continue
        if len(refs) >= room:
            trace.append({**said, "reason": NO_ROOM})
            continue
        address, sha, sheet = face
        try:
            data = await download(address)
        except Exception:  # noqa: BLE001 - optional: never a reason to stop a draw
            logger.warning(f"[RC4-AGES] the base face of {script_id} could not be read", exc_info=True)
            trace.append({**said, "reason": UNREADABLE})
            continue
        if hashlib.sha256(data).hexdigest() != sha:
            trace.append({**said, "reason": BYTES_CHANGED})
            continue
        refs.append(core.anchor_reference(script_id, address, sheet, (names or {}).get(script_id)))
        sent_bytes[address] = data
        trace.append({**said, "sent": address})
    return {"refs": refs, "bytes": sent_bytes, "trace": trace}


def page_on(settings: Any) -> bool:
    """Review L-3: the character page's anchors from the record, by the config's own rule: the age switch, and the Step 3
    records the package is read from. Otherwise the identity list is the one before CC-12 (its ``inheritsFrom``
    anchors and findings), never an empty one."""
    return (settings.rc4_age_variants_enabled is True and settings.rc3_step3_foundation_enabled is True
            and settings.rc3_step3_records_enabled is True)


async def list_bases(project_id: str, package: dict[str, Any] | None, *,
                     download: Callable[[str], Awaitable[bytes]] | None = None) -> dict[str, dict[str, Any]]:
    """The character page's variant anchors: ``{scriptId: {baseId, recordKey, stateKey, baseState, sharedAnchors,
    faceUrl, faceSha256}}`` for each variant of the package; ``faceUrl`` the base state's approved face crop, or None (the
    page then says the anchor is not used, ``faceRefused`` why). ``baseId`` is the first approved ID of the base state.

    Review M-1: the face is given only when its bytes, read now, are the ones the owner approved (``faceSha256``, the
    approved digest, travels with it), so a crop rewritten at its address is never offered to a draw."""
    if download is None:
        from app.services.s3 import download_image as download
    out: dict[str, dict[str, Any]] = {}
    for script_id, variant in core.variants(package).items():
        if not variant["baseIds"]:
            continue
        face = core.base_face(await read_pin(project_id, variant["recordKey"], variant["baseState"]), package, variant)
        row = {"baseId": variant["baseIds"][0], "recordKey": variant["recordKey"], "stateKey": variant["stateKey"],
               "baseState": variant["baseState"], "sharedAnchors": variant["sharedAnchors"], "faceUrl": None,
               "faceSha256": None}
        if face is None:
            row["faceRefused"] = NO_FACE
        else:
            try:
                data = await download(face[0])
            except Exception:  # noqa: BLE001 - the page then anchors nothing on it
                logger.warning(f"[RC4-AGES] the base face of {script_id} could not be read", exc_info=True)
                data = None
            if data is None:
                row["faceRefused"] = UNREADABLE
            elif hashlib.sha256(data).hexdigest() != face[1]:
                row["faceRefused"] = BYTES_CHANGED
            else:
                row.update(faceUrl=face[0], faceSha256=face[1])
        out[script_id] = row
    return out

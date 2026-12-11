"""CC-1 (``rc4_picture_pins_enabled``): the owner pins the exact picture of an approved character state
(``app/core/rc4_picture_pins.py``).

**Gate, in this order, each before anything is read.** ``rc3_enabled`` (the RC3 router gate); CC-1's own switch (else
404 ``picture_pins_disabled``); then Step 3's own rule for a decision (``rc3_step3_records._allowed`` with ``write``: the
records switch, the opt-in list, the project's owner, the writers list), the Store's approver allowlist (only a person on
it decides), and a session reference (``_decided_in``): the same person and conditions as approving the record.

``POST /rc4-picture-pins`` pins the picture the state's sheet card holds now, under the record's current approved
version; ``GET /rc4-picture-pins?project_id=`` lists the project's pins for the page. A pin is never written by a model,
a draw or any other route.
"""

from __future__ import annotations

import hashlib
import logging
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from app.api.deps import AuthenticatedUser
from app.api.rc3_session_ref import SessionReference
from app.api.routes import rc3_step3_records as step3_routes
from app.config import get_settings
from app.core import rc3_step3_approvers as approvers
from app.core import rc3_step3_versions as versions
from app.core import rc4_picture_pins as core

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/rc4-picture-pins", tags=["rc4-picture-pins"])

MOST_PINS = 500


class PicturePinRequest(BaseModel):
    project_id: str
    record_key: str = Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")
    state_key: str = Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")
    # Review H-1: what the owner saw, as preconditions only (the server pins its own read, never a picture the body
    # names): the picture the page showed and the approved version it showed it under.
    image_ref: str = Field(min_length=1, max_length=2048)
    version: int = Field(ge=1)


def _refused(code: str, message: str, http: int = status.HTTP_409_CONFLICT) -> HTTPException:
    return HTTPException(status_code=http, detail={"code": code, "message": message})


def _on() -> None:
    if not get_settings().rc4_picture_pins_enabled:
        raise _refused("picture_pins_disabled", "Picture pins are off for this deployment", status.HTTP_404_NOT_FOUND)


async def _sheet_card(project_id: str, card_id: str) -> dict[str, Any] | None:
    """The sheet document ``card_id`` of the project, with its ``id``, or None."""
    from app.services.firestore import get_rc3_run_service

    runs = get_rc3_run_service()
    for prop in [*await runs.list_character_props(project_id), *await runs.list_object_props(project_id)]:
        if prop.get("id") == card_id:
            return prop
    return None


async def _image_sha(url: str) -> str | None:
    from app.services.s3 import download_image

    try:
        return hashlib.sha256(await download_image(url)).hexdigest()
    except Exception:  # noqa: BLE001 - a picture that cannot be read is not pinned
        logger.warning("[RC4-PIN] the sheet picture could not be read", exc_info=True)
        return None


async def _store(path: str, pin: dict[str, Any]) -> dict[str, Any]:
    """Write the pin with the earlier pins it replaces, in one transaction (review L-2: two pins at once keep both)."""
    from google.cloud import firestore

    from app.services.firestore import get_db

    db = get_db()
    ref = db.document(path)

    @firestore.async_transactional
    async def _txn(transaction: Any) -> dict[str, Any]:
        earlier = await ref.get(transaction=transaction)
        doc = core.with_history(earlier.to_dict() if earlier.exists else None, pin)
        transaction.set(ref, doc)
        return doc

    return await _txn(db.transaction())


@router.post("")
async def pin_picture(body: PicturePinRequest, user: AuthenticatedUser, session_ref: SessionReference) -> dict:
    _on()
    root = await step3_routes._allowed(body.project_id, user, write=True)
    by = step3_routes.writer(user)
    if approvers.approver_id(by, approvers.configured()) is None:
        raise _refused("not_an_approver", "Only the approver may pin a picture", status.HTTP_403_FORBIDDEN)
    decided_in = step3_routes._decided_in(session_ref)
    read = await step3_routes.read_for_page(root, body.record_key)
    if not read.exists or read.history is None or read.stored_errors or read.seal_errors:
        raise _refused("record_unreadable", "This record cannot be read")
    number = read.history["head"]["approvedVersion"]
    if not number:
        raise _refused(core.NOT_APPROVED, "This record has no approved version")
    if number != body.version:
        raise _refused(core.RECORD_CHANGED, "This look was approved again since the page was read")
    approved = versions.approved(read.history, number)
    state = next((s for s in (approved.get("content") or {}).get("states") or []
                  if isinstance(s, dict) and s.get("stateKey") == body.state_key), None)
    card = ((state or {}).get("sheet") or {}).get("cardId")
    prop = await _sheet_card(body.project_id, card) if isinstance(card, str) and card else None
    image = (prop or {}).get("designSheetImageRef")
    if isinstance(image, str) and image and image != body.image_ref:
        raise _refused(core.SHEET_CHANGED, "The sheet's picture changed since the page showed it")
    sha = await _image_sha(image) if isinstance(image, str) and image else None
    drawn = ((((prop or {}).get("sheetDraw") or {}).get("fromRecord") or {}).get("source") or {}).get("version")
    drawn_content = None
    if isinstance(drawn, int) and 1 <= drawn < number:
        try:
            drawn_content = versions.approved(read.history, drawn)["content"]
        except Exception:  # noqa: BLE001 - not an approved version: its look is not known, so the pin is refused
            drawn_content = None
    pin, refused = core.make(record_key=body.record_key, state_key=body.state_key, version=number, approved=approved,
                             prop=prop, sha256=sha, by=by, at=datetime.now(UTC).isoformat(), decided_in=decided_in,
                             drawn_content=drawn_content)
    if pin is None:
        raise _refused(refused or "refused", "This picture cannot be pinned")
    doc = await _store(f"{root}/{core.COLLECTION}/{core.doc_id(body.record_key, body.state_key)}", pin)
    logger.info(f"[RC4-PIN] {body.record_key}/{body.state_key} v{number} pinned in {body.project_id}")
    return {"pin": {k: v for k, v in doc.items() if k != "history"}}


@router.get("")
async def list_pins(project_id: str, user: AuthenticatedUser) -> dict:
    _on()
    root = await step3_routes._allowed(project_id, user, write=False)
    from app.services.firestore import get_db

    pins = []
    async for snap in get_db().collection(f"{root}/{core.COLLECTION}").limit(MOST_PINS).stream():
        doc = snap.to_dict() or {}
        if doc.get("schema") == core.SCHEMA:
            pins.append({k: doc.get(k) for k in ("recordKey", "stateKey", "version", "cardId", "imageRef", "drawnAt",
                                                 "at")})
    return {"pins": sorted(pins, key=lambda p: (str(p["recordKey"]), str(p["stateKey"])))}

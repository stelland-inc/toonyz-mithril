"""CC-1 (``rc4_picture_pins_enabled``): the owner pins the exact picture of an approved character state
(``app/core/rc4_picture_pins.py``).

**Gate, in this order, each before anything is read.** ``rc3_enabled`` (the RC3 router gate); CC-1's own switch (else
404 ``picture_pins_disabled``); then Step 3's own rule for a decision (``rc3_step3_records._allowed`` with ``write``: the
records switch, the opt-in list, the project's owner, the writers list), the Store's approver allowlist (only a person on
it decides), and a session reference (``_decided_in``): the same person and conditions as approving the record.

``POST /rc4-picture-pins`` pins the picture the state's sheet card holds now, under the record's current approved
version; ``GET /rc4-picture-pins?project_id=`` lists the project's pins for the page. A pin is never written by a model,
a draw or any other route.

CC-2 (``rc4_approved_crops_enabled``, else 404 ``approved_crops_disabled``; the same guards): ``POST
/rc4-picture-pins/crops`` cuts the identity crops of a pinned picture (one cheap vision call, booked, to new files; the
pinned bytes are checked first), kept in the pin as its latest cut; ``POST /rc4-picture-pins/crops/decision`` approves
(recording each crop's SHA-256) or rejects exactly the cut the owner saw. Drawing never cuts crops.
"""

from __future__ import annotations

import hashlib
import logging
import secrets
from datetime import UTC, datetime
from typing import Any, Literal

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


class CropCutRequest(BaseModel):
    project_id: str
    record_key: str = Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")
    state_key: str = Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")
    image_ref: str = Field(min_length=1, max_length=2048)  # the pinned picture the page showed (a precondition)
    force: bool = False  # cut again even when the pin has a cut


class CropDecisionRequest(BaseModel):
    project_id: str
    record_key: str = Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")
    state_key: str = Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")
    cut_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,64}$")  # the cut the page showed
    # Phase review M-2: "whole" sends the pinned picture itself for this look (no crops), the picture the page showed.
    decision: Literal["approved", "rejected", "whole"]
    image_ref: str | None = Field(default=None, max_length=2048)  # with "whole": the pinned picture the page showed


def _refused(code: str, message: str, http: int = status.HTTP_409_CONFLICT) -> HTTPException:
    return HTTPException(status_code=http, detail={"code": code, "message": message})


def _on() -> None:
    if not get_settings().rc4_picture_pins_enabled:
        raise _refused("picture_pins_disabled", "Picture pins are off for this deployment", status.HTTP_404_NOT_FOUND)


def _crops_on() -> None:
    if not get_settings().rc4_approved_crops_enabled:
        raise _refused("approved_crops_disabled", "Approved crops are off for this deployment", status.HTTP_404_NOT_FOUND)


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


async def _bytes_sha(url: str) -> tuple[bytes | None, str | None]:
    from app.services.s3 import download_image

    try:
        data = await download_image(url)
    except Exception:  # noqa: BLE001 - a picture that cannot be read is not cut or approved
        logger.warning("[RC4-PIN] a picture could not be read", exc_info=True)
        return None, None
    return data, hashlib.sha256(data).hexdigest()


async def _update(path: str, change: Any) -> tuple[dict[str, Any] | None, str | None]:
    """CC-2: read the pin and write ``change(pin)`` in one transaction: ``(the stored pin, None)`` or ``(None, refusal)``
    when ``change`` refuses (the pin changed since it was read)."""
    from google.cloud import firestore

    from app.services.firestore import get_db

    db = get_db()
    ref = db.document(path)

    @firestore.async_transactional
    async def _txn(transaction: Any) -> tuple[dict[str, Any] | None, str | None]:
        snap = await ref.get(transaction=transaction)
        doc, refused = change(snap.to_dict() if snap.exists else None)
        if doc is None:
            return None, refused
        transaction.set(ref, doc)
        return doc, None

    return await _txn(db.transaction())


async def _read_pin(path: str) -> dict[str, Any] | None:
    from app.services.firestore import get_db

    snap = await get_db().document(path).get()
    return snap.to_dict() if snap.exists else None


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
    # Review L-6 (CC-2): the crops (with who decided and the session) are not part of the pin's answer.
    return {"pin": {k: v for k, v in doc.items() if k not in ("history", core.CUT, core.CROPS)}}


async def _decider(project_id: str, user: AuthenticatedUser, session_ref: str | None) -> tuple[str, str, str]:
    """CC-2: ``(root, by, decided_in)`` under the same guards as a pin (the switches, Step 3's rule, the approver)."""
    _on()
    _crops_on()
    settings = get_settings()
    if not (settings.rc3_identity_assets_enabled and settings.rc4_fact_gate_enabled):
        # Review L-5: the same switches as the page; no paid cut while no draw would use the crops.
        raise _refused("approved_crops_disabled", "Approved crops are off for this deployment",
                       status.HTTP_404_NOT_FOUND)
    root = await step3_routes._allowed(project_id, user, write=True)
    by = step3_routes.writer(user)
    if approvers.approver_id(by, approvers.configured()) is None:
        raise _refused("not_an_approver", "Only the approver may decide a picture's crops", status.HTTP_403_FORBIDDEN)
    return root, by, step3_routes._decided_in(session_ref)


def _pin_path(root: str, record_key: str, state_key: str) -> str:
    return f"{root}/{core.COLLECTION}/{core.doc_id(record_key, state_key)}"


@router.post("/crops")
async def cut_crops(body: CropCutRequest, user: AuthenticatedUser, session_ref: SessionReference) -> dict:
    root, by, _decided = await _decider(body.project_id, user, session_ref)
    path = _pin_path(root, body.record_key, body.state_key)
    pin = await _read_pin(path)
    if not isinstance(pin, dict) or pin.get("schema") != core.SCHEMA:
        raise _refused(core.NO_PIN, "Pin the picture first")
    if pin.get("imageRef") != body.image_ref:
        raise _refused(core.SHEET_CHANGED, "The pinned picture changed since the page showed it")
    if not body.force and isinstance(pin.get(core.CUT), dict):
        return {"crops": core.crops_summary(pin)}  # nothing paid: the pin's cut as it is
    image, sha = await _bytes_sha(pin["imageRef"])
    if image is None or sha != pin.get("sha256"):
        raise _refused(core.SHEET_CHANGED, "The pinned picture's file is not the one the owner pinned; pin it again")
    # Handoff P0 (paid actions): the cut reads the picture with a paid vision call, so the balance is checked first,
    # as for every other paid start (#1053 gate). The page asks before it sends this.
    from app.api.rc3_spend import enforce_spend

    await enforce_spend(user.uid, "rc4_picture_crops")
    from app.services import rc3_identity_assets
    from app.services.firestore import get_rc3_run_service

    prop = await _sheet_card(body.project_id, pin.get("cardId")) if isinstance(pin.get("cardId"), str) else None
    cut_id = f"{datetime.now(UTC).strftime('%Y%m%d%H%M%S')}-{secrets.token_hex(4)}"
    doc = await rc3_identity_assets.crops_for(
        get_rc3_run_service(),
        rc3_identity_assets.ledger_job(f"identity-crop-{body.record_key}-{body.state_key}-{cut_id}", user.uid,
                                       body.project_id),
        body.project_id, str((prop or {}).get("name") or body.record_key), pin["imageRef"], image,
        force=True, cut_id=cut_id)
    cut = core.cut_of(pin, doc, cut_id, datetime.now(UTC).isoformat())
    if cut is None:
        raise _refused("crop_failed", "The crops could not be cut from the pinned picture", status.HTTP_502_BAD_GATEWAY)

    def change(now: dict[str, Any] | None) -> tuple[dict[str, Any] | None, str | None]:
        if not isinstance(now, dict) or now.get("imageRef") != pin["imageRef"] or now.get("sha256") != pin["sha256"]:
            return None, core.SHEET_CHANGED  # pinned again meanwhile: these crops are of another pin
        return {**now, core.CUT: cut}, None

    stored, refused = await _update(path, change)
    if stored is None:
        raise _refused(refused or core.SHEET_CHANGED, "The pin changed while the crops were cut")
    logger.info(f"[RC4-PIN] crops {cut_id} cut for {body.record_key}/{body.state_key} in {body.project_id} by {by}")
    return {"crops": core.crops_summary(stored)}


@router.post("/crops/decision")
async def decide_crops(body: CropDecisionRequest, user: AuthenticatedUser, session_ref: SessionReference) -> dict:
    root, by, decided_in = await _decider(body.project_id, user, session_ref)
    path = _pin_path(root, body.record_key, body.state_key)
    pin = await _read_pin(path)
    if body.decision == core.WHOLE:
        return await _decide_whole(body, path, pin, by, decided_in)
    shas: dict[str, str] = {}
    cut = (pin or {}).get(core.CUT) if isinstance(pin, dict) else None
    if body.decision == "approved" and isinstance(cut, dict) and cut.get("cutId") == body.cut_id:
        for kind, ref in sorted((cut.get("refs") or {}).items()):
            _data, sha = await _bytes_sha(ref)
            if sha is not None:
                shas[kind] = sha
    decision, refused = core.decide_crops(pin, body.cut_id, body.decision, shas, by=by,
                                          at=datetime.now(UTC).isoformat(), decided_in=decided_in)
    if decision is None:
        raise _refused(refused or "refused", "These crops cannot be decided")

    def change(now: dict[str, Any] | None) -> tuple[dict[str, Any] | None, str | None]:
        now_cut = (now or {}).get(core.CUT) if isinstance(now, dict) else None
        if (not isinstance(now_cut, dict) or now_cut.get("cutId") != body.cut_id
                or now.get("imageRef") != decision["imageRef"] or now.get("sha256") != decision["sheetSha256"]):
            return None, core.CUT_CHANGED
        return core.after_decision(now, decision), None

    stored, refused = await _update(path, change)
    if stored is None:
        raise _refused(refused or core.CUT_CHANGED, "The crops changed since the page showed them")
    logger.info(f"[RC4-PIN] crops {body.cut_id} {body.decision} for {body.record_key}/{body.state_key} "
                f"in {body.project_id}")
    return {"crops": core.crops_summary(stored)}


async def _decide_whole(body: CropDecisionRequest, path: str, pin: dict[str, Any] | None, by: str,
                        decided_in: str) -> dict:
    """Phase review M-2: the owner sends the pinned picture whole for this look, exactly the picture the page showed,
    with its bytes as pinned (checked now)."""
    if not isinstance(pin, dict) or pin.get("schema") != core.SCHEMA:
        raise _refused(core.NO_PIN, "Pin the picture first")
    if body.image_ref is None or pin.get("imageRef") != body.image_ref:
        raise _refused(core.SHEET_CHANGED, "The pinned picture changed since the page showed it")
    _image, sha = await _bytes_sha(pin["imageRef"])
    if sha != pin.get("sha256"):
        raise _refused(core.SHEET_CHANGED, "The pinned picture's file is not the one the owner pinned; pin it again")
    decision, refused = core.decide_whole(pin, by=by, at=datetime.now(UTC).isoformat(), decided_in=decided_in)
    if decision is None:
        raise _refused(refused or core.NO_PIN, "This picture cannot be sent whole")

    def change(now: dict[str, Any] | None) -> tuple[dict[str, Any] | None, str | None]:
        if not isinstance(now, dict) or now.get("imageRef") != pin["imageRef"] or now.get("sha256") != pin["sha256"]:
            return None, core.SHEET_CHANGED
        return {**now, core.CROPS: decision}, None

    stored, refused = await _update(path, change)
    if stored is None:
        raise _refused(refused or core.SHEET_CHANGED, "The pin changed since the page showed it")
    logger.info(f"[RC4-PIN] whole picture chosen for {body.record_key}/{body.state_key} in {body.project_id}")
    return {"crops": core.crops_summary(stored)}


@router.get("")
async def list_pins(project_id: str, user: AuthenticatedUser) -> dict:
    _on()
    root = await step3_routes._allowed(project_id, user, write=False)
    from app.services.firestore import get_db

    crops_on = get_settings().rc4_approved_crops_enabled
    pins = []
    async for snap in get_db().collection(f"{root}/{core.COLLECTION}").limit(MOST_PINS).stream():
        doc = snap.to_dict() or {}
        if doc.get("schema") == core.SCHEMA:
            pins.append({k: doc.get(k) for k in ("recordKey", "stateKey", "version", "cardId", "imageRef", "drawnAt",
                                                 "at")})
            if crops_on:
                pins[-1]["crops"] = core.crops_summary(doc)
    return {"pins": sorted(pins, key=lambda p: (str(p["recordKey"]), str(p["stateKey"])))}

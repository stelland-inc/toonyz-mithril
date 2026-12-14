"""Identity assets of a project's characters (audit P1.3, intent rc3-a-character-is-one-busy-image).

GET lists every character with a drawn sheet: its crops (if cut), its identity record, and the
variant colour findings. POST ``/crops`` cuts the crops of one sheet now: one cheap vision call,
booked on the ledger. POST ``/decision`` approves or rejects them. PUT ``/record`` stores a
character's variant link, age note and source constraints, checked and written in one transaction: it
refuses a new link that would make a loop and a form older than the stored record (Step 3 M0, S3-005), and a save that
kept colliding with other saves of the project (O-14).
Every write needs the project's owner or an admin.
"""

import logging
import re
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from app.api.deps import AuthenticatedUser
from app.api.rc3_access import require_project_access, require_project_decider
from app.config import get_settings
from app.core import rc3_direction
from app.core import rc3_identity as identity
from app.core import rc4_age_variants as age_variants
from app.services import rc3_identity_assets
from app.services import rc4_age_variants as age_variants_service
from app.services.firestore import get_rc3_run_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/rc3-identity", tags=["rc3-identity"])


class Rc3IdentityCropRequest(BaseModel):
    project_id: str
    entity_id: str
    force: bool = False


class Rc3IdentityDecisionRequest(BaseModel):
    project_id: str
    entity_id: str
    decision: Literal["approved", "rejected"]


class Rc3IdentityRecordRequest(BaseModel):
    project_id: str
    entity_id: str
    inherits_from: str | None = None
    age_note: str = Field(default="", max_length=400)
    constraints: list[dict[str, Any]] = Field(default_factory=list, max_length=10)
    editor_name: str = Field(default="", max_length=200)
    # Step 3 M0 (S3-005, fix pass 5): the record version the PD's form started from (0: no record yet). When the record
    # was saved again since, nothing is written (409 ``record_changed``). Absent: no such check, as before M0.
    base_version: int | None = Field(default=None, ge=0)


def _refused(code: str, message: str, http: int = status.HTTP_409_CONFLICT) -> HTTPException:
    return HTTPException(status_code=http, detail={"code": code, "message": message})


def _enabled() -> None:
    if not get_settings().rc3_identity_assets_enabled:
        raise _refused("identity_assets_disabled", "Identity assets are off for this deployment",
                       status.HTTP_404_NOT_FOUND)


async def _sheets(project_id: str) -> dict[str, dict[str, Any]]:
    """Entity id → the character's current sheet source, as a direction would bind it."""
    props = await get_rc3_run_service().list_character_props(project_id)
    sources = rc3_direction.build_assets(props, [], [])["assetSources"]
    return {
        asset_id.removeprefix(rc3_direction.CHARACTER_PREFIX): source
        for asset_id, source in sources.items()
        if asset_id.startswith(rc3_direction.CHARACTER_PREFIX)
    }


_RUN_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")


async def _variant_bases(project_id: str, run_id: str | None,
                         crops_by_entity: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """CC-12 (``rc4_age_variants_enabled``): the variants of the run's approved records, each with its base and the base
    state's approved face crop (what a variant's sheet is anchored on, in place of ``inheritsFrom``), and the colour
    findings compared by record. Without a run, or with no package, none (``variantBasesRefused`` says why): the page
    then anchors no variant's sheet, and never on ``inheritsFrom``."""
    from app.services import rc4_render_pins

    if not isinstance(run_id, str) or not _RUN_ID.fullmatch(run_id):
        return {"variantBases": {}, "findings": [], "variantBasesRefused": "no_run"}
    try:
        built, why = await rc4_render_pins.package_for(get_rc3_run_service(), project_id, run_id)
        if built is None:
            return {"variantBases": {}, "findings": [], "variantBasesRefused": why}
        return {"variantBases": await age_variants_service.list_bases(project_id, built),
                "findings": age_variants.findings(built, crops_by_entity)}
    except Exception:  # noqa: BLE001 - the list is still read; no variant is anchored
        logger.warning(f"[RC3-IDENTITY] the variants of {project_id} could not be read", exc_info=True)
        return {"variantBases": {}, "findings": [], "variantBasesRefused": "read_failed"}


@router.get("")
async def get_rc3_identity(project_id: str, user: AuthenticatedUser, run_id: str | None = None) -> dict:
    _enabled()
    await require_project_access(project_id, user)  # Phase 0 P0-4g (SR-22)
    service = get_rc3_run_service()
    sheets = await _sheets(project_id)
    records = await service.list_identity_records(project_id)
    rows = []
    crops_by_entity: dict[str, dict[str, Any]] = {}
    for entity_id, source in sorted(sheets.items()):
        crops = await service.get_identity_crop(project_id, identity.crop_key(source["imageRef"]))
        if crops:
            crops_by_entity[entity_id] = crops
        rows.append({
            "entityId": entity_id,
            "name": source.get("name") or entity_id,
            "sheetImageRef": source["imageRef"],
            "crops": crops,
            "usable": identity.usable(crops),
            "record": records.get(entity_id),
        })
    if age_variants_service.page_on(get_settings()):  # review L-3: the config's rule
        return {"rows": rows, "records": records, **await _variant_bases(project_id, run_id, crops_by_entity)}
    return {"rows": rows, "records": records, "findings": identity.variant_findings(records, crops_by_entity)}


@router.post("/crops")
async def post_rc3_identity_crops(request: Rc3IdentityCropRequest, user: AuthenticatedUser) -> dict:
    _enabled()
    await require_project_decider(request.project_id, user)
    source = (await _sheets(request.project_id)).get(request.entity_id)
    if not source:
        raise _refused("no_sheet", "This character has no drawn sheet", status.HTTP_404_NOT_FOUND)
    key = identity.crop_key(source["imageRef"])
    doc = await rc3_identity_assets.crops_for(
        get_rc3_run_service(),
        rc3_identity_assets.ledger_job(f"identity-crop-{key}", user.uid, request.project_id),
        request.project_id, source.get("name") or request.entity_id, source["imageRef"],
        force=request.force,
    )
    if doc is None:
        raise _refused("crop_failed", "The crops could not be cut; the sheet is still used as before",
                       status.HTTP_502_BAD_GATEWAY)
    logger.info(f"[RC3-IDENTITY] {request.project_id} {request.entity_id} crops {key} by {user.uid}")
    return {"crops": doc, "usable": identity.usable(doc)}


@router.post("/decision")
async def post_rc3_identity_decision(request: Rc3IdentityDecisionRequest, user: AuthenticatedUser) -> dict:
    _enabled()
    await require_project_decider(request.project_id, user)
    source = (await _sheets(request.project_id)).get(request.entity_id)
    if not source:
        raise _refused("no_sheet", "This character has no drawn sheet", status.HTTP_404_NOT_FOUND)
    doc = await get_rc3_run_service().decide_identity_crop(
        request.project_id, identity.crop_key(source["imageRef"]), request.decision, {"id": user.uid}
    )
    if doc is None:
        raise _refused("no_crops", "Cut the crops first", status.HTTP_404_NOT_FOUND)
    return {"crops": doc, "usable": identity.usable(doc)}


@router.put("/record")
async def put_rc3_identity_record(request: Rc3IdentityRecordRequest, user: AuthenticatedUser) -> dict:
    _enabled()
    await require_project_decider(request.project_id, user)
    known = set(await _sheets(request.project_id))
    # Step 3 M0 (S3-005, fix pass 5): the stored links are read, checked and written in one transaction
    # (``save_identity_record``), so a loop is refused even when two saves run at once or the page is bypassed. A base
    # equal to the stored one is unchanged and kept as it is; stored records are never rewritten to repair them.
    stored, errors = await get_rc3_run_service().save_identity_record(
        request.project_id,
        request.entity_id,
        {"inheritsFrom": request.inherits_from, "ageNote": request.age_note, "constraints": request.constraints},
        known | {request.entity_id},
        {"id": user.uid, "name": request.editor_name},
        base_version=request.base_version,
    )
    if identity.RECORD_CHANGED in errors:
        raise _refused("record_changed", identity.RECORD_CHANGED)
    if identity.RECORD_BUSY in errors:
        raise _refused("record_busy", identity.RECORD_BUSY, status.HTTP_503_SERVICE_UNAVAILABLE)
    if errors or stored is None:
        raise _refused("invalid_record", ", ".join(sorted(set(errors))), status.HTTP_422_UNPROCESSABLE_ENTITY)
    logger.info(f"[RC3-IDENTITY] {request.project_id} {request.entity_id} record v{stored['version']} by {user.uid}")
    return {"record": stored}

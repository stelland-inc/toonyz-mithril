"""Place sets (audit P1.4, intent rc3-a-place-is-one-camera-relative-picture).

GET returns one background's place record, its plates (the PD's views, with the wall each faces and
its people check) and the medium image's people check. POST ``/read`` reads the record from the medium
image (one cheap vision call). PUT ``/record`` stores the PD's record. POST ``/faces`` tags a plate
with the wall it faces. POST ``/people`` checks one image for people (one cheap vision call). Every
write needs the project's owner or an admin. GET ``/needs`` (B-3) lists the walls a direction's shots
face and which have no plate yet, before keyframes are drawn; it reads only and calls no provider.
"""

import logging
from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from app.api.deps import AuthenticatedUser
from app.api.rc3_access import require_project_access, require_project_decider
from app.config import get_settings
from app.core import rc3_places, rc3_video, rc3_zone_views
from app.services import rc3_places as places
from app.services.firestore import get_rc3_run_service
from app.services.rc3_identity_assets import ledger_job

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/rc3-places", tags=["rc3-places"])


class Rc3PlaceRequest(BaseModel):
    project_id: str
    background_id: str


class Rc3PlaceRecordRequest(Rc3PlaceRequest):
    record: dict[str, Any] = Field(default_factory=dict)
    editor_name: str = Field(default="", max_length=200)


class Rc3PlaceFacesRequest(Rc3PlaceRequest):
    view_name: str = Field(pattern=rc3_zone_views.NAME_PATTERN)
    faces: str | None = None


class Rc3PlacePeopleRequest(Rc3PlaceRequest):
    # None checks the medium (master) image.
    view_name: str | None = Field(default=None, pattern=rc3_zone_views.NAME_PATTERN)


def _refused(code: str, message: str, http: int = status.HTTP_409_CONFLICT) -> HTTPException:
    return HTTPException(status_code=http, detail={"code": code, "message": message})


def _enabled() -> None:
    if not get_settings().rc3_place_sets_enabled:
        raise _refused("place_sets_disabled", "Place sets are off for this deployment", status.HTTP_404_NOT_FOUND)


async def _background(project_id: str, background_id: str) -> dict[str, Any]:
    background = await get_rc3_run_service().get_background(project_id, background_id)
    if not background:
        raise _refused("not_found", "No such background", status.HTTP_404_NOT_FOUND)
    return {**background, "id": background_id}


async def _view(project_id: str, background: dict[str, Any]) -> dict[str, Any]:
    runs = get_rc3_run_service()
    medium = rc3_zone_views.medium_angle(background)
    medium_check = (
        await places.people_check(runs, None, project_id, medium["imageRef"], check_now=False,
                                  record=await runs.get_place_record(project_id, background["id"]))
        if medium else None
    )
    warn = rc3_video._warn_gate()
    return {
        "backgroundId": background["id"],
        "mediumImageRef": (medium or {}).get("imageRef") or None,
        "mediumPeopleCheck": rc3_places.people_status(medium_check, warn=warn),
        # #1120 D14: elements drawn more often than the place record, shown apart from people.
        **({"mediumDuplicates": (medium_check or {}).get("duplicates") or []} if warn else {}),
        "record": await runs.get_place_record(project_id, background["id"]),
        "plates": rc3_zone_views.pd_views(background),
        "walls": list(rc3_places.WALLS),
    }


@router.get("")
async def get_rc3_place(project_id: str, background_id: str, user: AuthenticatedUser) -> dict:
    _enabled()
    await require_project_access(project_id, user)  # Phase 0 P0-4g (SR-22)
    return await _view(project_id, await _background(project_id, background_id))


@router.get("/needs")
async def get_rc3_place_needs(project_id: str, run_id: str, direction_id: str, user: AuthenticatedUser) -> dict:
    """B-3: the walls a direction's shots face and which still have no plate, before keyframes are drawn. Read only."""
    _enabled()
    await require_project_access(project_id, user)  # Phase 0 P0-4g (SR-22)
    runs = get_rc3_run_service()
    direction = await runs.get_direction(project_id, run_id, direction_id)
    if not direction:
        raise _refused("not_found", "No such direction", status.HTTP_404_NOT_FOUND)
    return {"backgrounds": await places.walls_needed(runs, project_id, direction)}


@router.post("/read")
async def post_rc3_place_read(request: Rc3PlaceRequest, user: AuthenticatedUser) -> dict:
    _enabled()
    await require_project_decider(request.project_id, user)
    background = await _background(request.project_id, request.background_id)
    record = await places.read_record(
        get_rc3_run_service(), ledger_job(f"place-read-{request.background_id}", user.uid, request.project_id, "rc3_place_read"),
        request.project_id, background,
    )
    if record is None:
        raise _refused("read_failed", "The place could not be read; draw the background first",
                       status.HTTP_502_BAD_GATEWAY)
    stored = await get_rc3_run_service().set_place_record(
        request.project_id, request.background_id, record, {"id": user.uid, "by": "vision"}
    )
    return {**(await _view(request.project_id, background)), "record": stored}


@router.put("/record")
async def put_rc3_place_record(request: Rc3PlaceRecordRequest, user: AuthenticatedUser) -> dict:
    _enabled()
    await require_project_decider(request.project_id, user)
    background = await _background(request.project_id, request.background_id)
    record, errors = rc3_places.clean_record(request.record)
    if errors:
        raise _refused("invalid_record", ", ".join(sorted(set(errors))), status.HTTP_422_UNPROCESSABLE_ENTITY)
    stored = await get_rc3_run_service().set_place_record(
        request.project_id, request.background_id, record, {"id": user.uid, "name": request.editor_name}
    )
    logger.info(f"[RC3-PLACES] {request.project_id} {request.background_id} record v{stored['version']} by {user.uid}")
    return {**(await _view(request.project_id, background)), "record": stored}


@router.post("/faces")
async def post_rc3_place_faces(request: Rc3PlaceFacesRequest, user: AuthenticatedUser) -> dict:
    _enabled()
    await require_project_decider(request.project_id, user)
    if request.faces is not None and request.faces not in rc3_places.WALLS:
        raise _refused("invalid_wall", "A plate faces far, left, right or behind", status.HTTP_422_UNPROCESSABLE_ENTITY)
    background = await _background(request.project_id, request.background_id)
    if not rc3_zone_views.has_view(background, request.view_name):
        raise _refused("no_view", "No such view", status.HTTP_404_NOT_FOUND)
    written = await get_rc3_run_service().change_background_angles(
        request.project_id, request.background_id,
        lambda doc: rc3_zone_views.set_view_fields(doc, request.view_name, {"faces": request.faces}),
    )
    return await _view(request.project_id, {**(written or background), "id": request.background_id})


@router.post("/people")
async def post_rc3_place_people(request: Rc3PlacePeopleRequest, user: AuthenticatedUser) -> dict:
    _enabled()
    await require_project_decider(request.project_id, user)
    runs = get_rc3_run_service()
    background = await _background(request.project_id, request.background_id)
    if request.view_name:
        view = next((v for v in rc3_zone_views.pd_views(background) if v["name"] == request.view_name), None)
        image_ref = (view or {}).get("imageRef")
    else:
        image_ref = (rc3_zone_views.medium_angle(background) or {}).get("imageRef")
    if not image_ref:
        raise _refused("no_image", "There is no image to check", status.HTTP_404_NOT_FOUND)
    check = await places.people_check(
        runs, ledger_job(f"people-{request.background_id}", user.uid, request.project_id, "rc3_place_read"), request.project_id, image_ref,
        record=await runs.get_place_record(request.project_id, request.background_id),
    )
    if check is None:
        raise _refused("check_failed", "The people check could not run", status.HTTP_502_BAD_GATEWAY)
    if request.view_name:
        found = rc3_places.people_status(check, warn=rc3_video._warn_gate())
        written = await runs.change_background_angles(
            request.project_id, request.background_id,
            lambda doc: rc3_zone_views.set_view_fields(doc, request.view_name, {"peopleCheck": found}),
        )
        background = {**(written or background), "id": request.background_id}
    return {**(await _view(request.project_id, background)), "check": check}

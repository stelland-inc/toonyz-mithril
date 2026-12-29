"""Place sets (audit P1.4, intent rc3-a-place-is-one-camera-relative-picture).

GET returns one background's place record, its plates (the PD's views, with the wall each faces and
its people check) and the medium image's people check. POST ``/read`` reads the record from the medium
image (one cheap vision call). PUT ``/record`` stores the PD's record. POST ``/faces`` tags a plate
with the wall it faces. POST ``/people`` checks one image for people (one cheap vision call). Every
write needs the project's owner or an admin. GET ``/needs`` (B-3) lists the walls a direction's shots
face and which have no plate yet, before keyframes are drawn; it reads only and calls no provider.

``/plan`` (GET, POST, PATCH) and ``/plan/pictures`` (POST): the place plan, each place worked out from the script
(``app/services/rc3_place_plan.py``), behind its own switch.
"""

import logging
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from app.api.deps import AuthenticatedUser
from app.api.rc3_access import require_project_access, require_project_decider
from app.api.rc3_spend import enforce_spend
from app.config import get_settings
from app.core import rc3_place_plan as core_plan
from app.core import rc3_places, rc3_video, rc3_zone_views
from app.services import picture_price, rc3_room_check, rc3_step3_fill
from app.services import rc3_place_plan as place_plan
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


# --- the place plan (owner decision 2026-12-19): each place worked out from the script ----------------------------------


_PLACE_ID = r"^[A-Za-z0-9_-]{1,128}$"
_PLAN_REFUSALS = {
    place_plan.ALREADY_RUNNING: "This is being worked on already",
    place_plan.NOTHING_OPEN: "Every place is worked out already",
    place_plan.NO_STORY: "There is no story text to read yet",
    place_plan.NO_PLACES: "The script names no place yet",
    place_plan.NO_PLAN: "This place is not worked out yet",
    "no_place": "There is no such place", "not_found": "It is not there any more", "no_name": "Give it a name",
    "does_not_fit": "It does not fit in this place", "not_drawn": "Draw its pictures first",
}


class PlacePlanRequest(BaseModel):
    project_id: str
    run_id: str | None = Field(default=None, pattern=_PLACE_ID)
    # These places (and the ones joined to them) again, changed or not; none: every place that has no plan for the script
    # as it is now.
    places: list[str] | None = Field(default=None, min_length=1, max_length=40)


class PlacePicturesRequest(BaseModel):
    project_id: str
    place: str = Field(pattern=_PLACE_ID)
    rooms: list[str] | None = Field(default=None, min_length=1, max_length=40)
    # How many pictures the person said yes to: never more are drawn.
    count: int = Field(ge=1, le=40)
    # The art style chosen for the project, its words as the page sends them for every other sheet.
    project_style: str | None = Field(default=None, max_length=2000)


class PlaceText(BaseModel):
    ko: str = Field(default="", max_length=80)
    en: str = Field(default="", max_length=80)


class PlaceValues(BaseModel):
    """What the page lets a person change. The rest (sizes, how far along) is worked out."""

    label: PlaceText | None = None
    look: str | None = Field(default=None, max_length=200)
    where: Literal["far", "left", "right", "door", "middle"] | None = None
    opens: Literal["in", "out"] | None = None
    w: float | None = Field(default=None, gt=0, le=12)
    d: float | None = Field(default=None, gt=0, le=12)
    h: float | None = Field(default=None, gt=0, le=12)


class PlaceChangeRequest(BaseModel):
    project_id: str
    place: str = Field(pattern=_PLACE_ID)
    op: Literal["add", "edit", "remove"]
    target: str | None = Field(default=None, max_length=80)
    values: PlaceValues | None = None


def _plan_enabled() -> None:
    if not get_settings().rc3_place_plan_enabled:
        raise _refused("place_plan_disabled", "Place plans are off for this deployment", status.HTTP_404_NOT_FOUND)


def _plan_refused(code: str) -> HTTPException:
    http = status.HTTP_404_NOT_FOUND if code in (place_plan.NO_PLAN, "no_place", "not_found") else status.HTTP_409_CONFLICT
    return _refused(code, _PLAN_REFUSALS.get(code, "This cannot be done now"), http)


async def _plan_view(project_id: str, run_id: str | None) -> dict[str, Any]:
    from app.core import credit_limit
    from app.services.firestore import get_db

    await picture_price.use_project_model(project_id)
    known = await place_plan.records(project_id)
    read = await place_plan.sources(project_id, run_id)
    return {
        "plan": place_plan.for_page(await place_plan.read_state(get_db(), project_id, place_plan.PLAN), place_plan.PLAN),
        "pictures": place_plan.for_page(
            await place_plan.read_state(get_db(), project_id, place_plan.PICTURES), place_plan.PICTURES),
        "open": [p["id"] for p in place_plan.open_places(read, known)],
        "groups": [{"group": core_plan.script_places(r["plan"]), "version": r.get("version"),
                    "places": core_plan.summary(r),
                    "toDraw": [{"room": p["room"], "view": p["view"]} for p in place_plan.pictures_open(r)]}
                   for r in known],
        "planUsd": credit_limit.estimate_usd(core_plan.STAGE),
        "pictureUsd": picture_price.place_picture_usd(),
        # each new picture is looked at against its list: one that has no check yet says so
        **({"looksAtPictures": True} if rc3_room_check.enabled() else {}),
    }


@router.get("/plan")
async def get_place_plan(project_id: str, user: AuthenticatedUser, run_id: str | None = None) -> dict:
    """What is worked out of every place: what is on each wall, what its doors open onto, its two pictures; and how the
    last run stands. Free."""
    _plan_enabled()
    await require_project_access(project_id, user)
    return await _plan_view(project_id, run_id)


async def _start(project_id: str, kind: str, uid: str, **fields: Any) -> dict[str, Any]:
    from app.services.firestore import get_db
    from app.workers.tasks import process_rc3_place_plan

    try:
        run = await place_plan.begin(get_db(), project_id, kind, uid, **fields)
    except place_plan.PlanRefused as err:
        raise _plan_refused(err.code) from err
    try:
        await process_rc3_place_plan.kiq(project_id, kind, run["id"], uid)
    except Exception as err:
        await place_plan.finish(get_db(), project_id, kind, run["id"],
                                {"status": place_plan.FAILED, "error": "queue_failed"})
        raise _refused("busy", "The work could not be started; try again", status.HTTP_503_SERVICE_UNAVAILABLE) from err
    return run


@router.post("/plan")
async def post_place_plan(request: PlacePlanRequest, user: AuthenticatedUser) -> dict:
    """Work out the places from the script. Paid (one text call, at most one repair): the page asked for a yes to the cost
    before it sent this, and what is refused here is refused before anything is paid."""
    _plan_enabled()
    await require_project_decider(request.project_id, user)
    read = await place_plan.sources(request.project_id, request.run_id)
    if not read["places"]:
        raise _plan_refused(place_plan.NO_PLACES)
    places = place_plan.open_places(read, await place_plan.records(request.project_id), request.places)
    if not places:
        raise _plan_refused(place_plan.NOTHING_OPEN)
    if not await rc3_step3_fill.story_paragraphs(request.project_id, read["run"]):
        raise _plan_refused(place_plan.NO_STORY)
    await enforce_spend(user.uid, core_plan.STAGE)
    run = await _start(request.project_id, place_plan.PLAN, user.uid, runId=request.run_id, only=request.places,
                       count=len(places), places=[p["id"] for p in places])
    logger.info(f"[PLACE-PLAN] {request.project_id}: {len(places)} places, started by {user.uid}")
    return {"outcome": "started", "id": run["id"], "places": [p["id"] for p in places]}


class PlaceApproveRequest(BaseModel):
    project_id: str
    place: str = Field(pattern=_PLACE_ID)


def _group_view(stored: dict[str, Any]) -> dict[str, Any]:
    return {"group": core_plan.script_places(stored["plan"]), "version": stored["version"],
            "places": core_plan.summary(stored),
            "toDraw": [{"room": p["room"], "view": p["view"]} for p in place_plan.pictures_open(stored)]}


@router.post("/plan/approve")
async def post_place_approval(request: PlaceApproveRequest, user: AuthenticatedUser) -> dict:
    """The person approves a place's card as it stands. Free; a later change or a new picture asks again."""
    _plan_enabled()
    await require_project_decider(request.project_id, user)
    try:
        stored = await place_plan.approve(request.project_id, user.uid, request.place)
    except (place_plan.PlanRefused, core_plan.ChangeRefused) as err:
        raise _plan_refused(err.code) from err
    return _group_view(stored)


@router.patch("/plan")
async def patch_place_plan(request: PlaceChangeRequest, user: AuthenticatedUser) -> dict:
    """Add, change or remove one thing (or one doorway) of a place. Free."""
    _plan_enabled()
    await require_project_decider(request.project_id, user)
    values = request.values.model_dump(exclude_none=True) if request.values else {}
    try:
        stored = await place_plan.change(request.project_id, user.uid, request.place, request.op, request.target, values)
    except (place_plan.PlanRefused, core_plan.ChangeRefused) as err:
        raise _plan_refused(err.code) from err
    return _group_view(stored)


@router.post("/plan/pictures")
async def post_place_pictures(request: PlacePicturesRequest, user: AuthenticatedUser) -> dict:
    """Draw the two pictures of each room of a place's group that it lacks, or whose list changed since. Paid: only after
    the person said yes to how many and what they cost; a list that grew meanwhile is asked about again."""
    _plan_enabled()
    await require_project_decider(request.project_id, user)
    await picture_price.use_project_model(request.project_id)
    group = next((r for r in await place_plan.records(request.project_id)
                  if core_plan.room_by(r["plan"], request.place)), None)
    if group is None:
        raise _plan_refused(place_plan.NO_PLAN)
    todo = place_plan.pictures_open(group, request.rooms)
    if not todo:
        raise _plan_refused(place_plan.NOTHING_OPEN)
    if len(todo) > request.count:
        raise _refused("count_changed", "There are more pictures to draw than you said yes to", status.HTTP_409_CONFLICT)
    await enforce_spend(user.uid, place_plan.PICTURE_STAGE,
                        {"count": len(todo), "provider": picture_price.drawn_by(picture_price.PLACE),
                         **({"room_check": True} if rc3_room_check.enabled() else {})})
    run = await _start(request.project_id, place_plan.PICTURES, user.uid, place=request.place, only=request.rooms,
                       style=(request.project_style or "").strip() or None, count=len(todo), places=sorted({p["room"] for p in todo}))
    logger.info(f"[PLACE-PLAN] {request.project_id}: {len(todo)} pictures, started by {user.uid}")
    return {"outcome": "started", "id": run["id"], "count": len(todo)}

"""Drawing and keeping the PD's background views (intent rc3-one-background-for-every-zone).

One view is one paid Gemini image, drawn from the background's medium image as the reference so
the materials and light stay the same (and, for a view from an exact camera of the approved layout, from the layout
guide: ``rc3_posed_view``), booked on the credits ledger, uploaded to S3 and
stored as an ``angles`` entry with ``rc3View``. The rc3-world route and
``scripts/rc3_draw_background_view.py`` both draw through here.
"""

from __future__ import annotations

import logging
import time
import uuid
from typing import Any

from app.core import rc3_zone_views

logger = logging.getLogger(__name__)

VIEW_JOB_TYPE = "rc3_background_view"


class BackgroundViewError(Exception):
    """A refused view action; ``code`` is the reason the page shows."""

    def __init__(self, code: str, message: str, status: int = 409):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


def prompt_for(background: dict[str, Any], description: str) -> str:
    return rc3_zone_views.view_prompt(
        rc3_zone_views.style_of(rc3_zone_views.medium_angle(background)),
        str(background.get("description") or ""),
        description,
    )


async def layout_of(project_id: str, background: dict[str, Any]) -> tuple[dict[str, Any], str, dict[str, Any]]:
    """``(record, room key, approved room)``: the approved Step 3 layout whose place this background is. A view drawn
    from an exact camera needs it; nothing about the place is guessed, so no approved layout is a refusal."""
    from app.core import rc4_fact_gate as gate
    from app.core.rc3_direction import BACKGROUND_PREFIX, _background_places
    from app.services import rc4_fact_gate as places

    rooms = await places.approved_places(project_id)
    assets = [BACKGROUND_PREFIX + p for p in _background_places(background)]
    keys = sorted({k for a in assets for k in gate.bound_rooms(rooms, a)})
    record = places.place_world(rooms, assets) if len(keys) == 1 else None
    if record is None and not keys:
        planned = await _planned_layout(project_id, assets)
        if planned:
            return planned
    if record is None:
        raise BackgroundViewError("no_layout", "This place has no single approved place record with a layout: approve it "
                                               "at Step 3 first, or draw the view without a camera")
    return record, keys[0], rooms[keys[0]]


async def _planned_layout(project_id: str, assets: list[str]) -> tuple[dict[str, Any], str, dict[str, Any]] | None:
    """``layout_of`` for a place with no approved pack: the layout worked out from the script (``rc3_place_plan``), its
    room standing in for the approved one (``planned``). None with the switch off, or when the place has no plan."""
    from app.config import get_settings
    from app.core import rc3_place_plan
    from app.services.firestore import get_rc3_run_service

    if not get_settings().rc3_place_plan_enabled:
        return None
    for asset in assets:
        record = await get_rc3_run_service().get_world_record(project_id, asset)
        key = asset.split(":", 1)[-1]
        room = next((r for r in (record or {}).get("rooms") or [] if r.get("roomId") == key), None)
        if room and record.get("madeBy") == "place_plan":
            return record, key, {"planned": rc3_place_plan.layout_digest(record), "finishes": room.get("finishes") or ""}
    return None


def finishes_of(room: dict[str, Any]) -> str:
    """The approved floor, ceiling and wall finishes, in the record's own words."""
    if room.get("planned"):
        return str(room["finishes"])
    shape = (room.get("pack") or {}).get("room") or {}
    said = [f"{name}: {shape[name]}" for name in ("floor", "ceiling") if str(shape.get(name) or "").strip()]
    names = {"N": "north wall", "E": "east wall", "S": "south wall", "W": "west wall"}
    for key, wall in (room.get("walls") or {}).items():
        value = ((wall or {}).get("finish") or {}).get("value")
        words = (value.get("en") or next(iter(value.values()), "")) if isinstance(value, dict) else value
        if str(words or "").strip():
            said.append(f"{names.get(key, key)}: {words}")
    return "; ".join(said)


async def posed_request(project_id: str, background: dict[str, Any], description: str, pose: dict[str, Any],
                        doors: dict[str, str] | None = None) -> dict[str, Any]:
    """What a view from an exact camera of the approved layout sends: ``{prompt, guide, pose}``. Free."""
    from app.core import rc3_posed_view as posed
    from app.core import rc4_place_pack

    record, room_key, room = await layout_of(project_id, background)
    try:
        view_plan = posed.plan(record, room_key, pose, doors)
    except posed.PoseError as refused:
        raise BackgroundViewError(refused.code, str(refused), 422) from refused
    prompt = posed.prompt(record, view_plan, description=description, finishes=finishes_of(room),
                          style=rc3_zone_views.style_of(rc3_zone_views.medium_angle(background)))
    camera = {k: view_plan["pose"][k] for k in ("x", "y", "z", "yaw", "hfov", "pitch", "back") if k in view_plan["pose"]}
    return {"prompt": prompt, "guide": posed.guide(record, view_plan),
            "pose": {**camera, "roomKey": room_key, "layoutDigest": room.get("planned") or rc4_place_pack.layout_digest(room["pack"])}}


async def _store(image: bytes, key: str, cost: float) -> str:
    """Upload a picture that is already paid for. The upload is free, so a short network failure is tried again; a
    paid picture was lost to one (Guardians ep.1, 2026-12-17)."""
    from app.services.s3 import upload_image
    from app.workers.completion_guard import upload_with_retry

    try:
        return await upload_with_retry(lambda: upload_image(image, key, "image/png"), job_id=key, what="the view")
    except Exception as exc:
        logger.warning(f"[RC3-VIEWS] a paid view could not be stored as {key}", exc_info=True)
        raise BackgroundViewError(
            "store_error", f"The picture was drawn (${cost:.2f}) but could not be stored: "
                           f"{type(exc).__name__}"[:300], 502) from exc


async def paid_picture(project_id: str, user_id: str, prompt: str, images: list[bytes], labels: list[str],
                       place_id: str, name: str, api_key: str) -> tuple[bytes, str, float]:
    """One empty-place picture: asked for, booked, checked and stored. ``(picture, address, cost)``."""
    from app.core.validators import validate_image_output
    from app.providers.image import gemini_image_provider
    from app.providers.image.base import ImageGenerateRequest
    from app.providers.image.openai import draw_provider, draw_provider_id
    from app.services.credits import get_credits_service

    request = ImageGenerateRequest(
        prompt=prompt, reference_images=images, reference_labels=labels,
        reference_roles=["background"] * len(images), aspect_ratio="16:9", allow_fallback=False,
    )
    problem = draw_provider(gemini_image_provider, task="location_image").validate_request(request)
    if problem:
        raise BackgroundViewError("invalid_request", problem, 422)
    try:
        image = await draw_provider(gemini_image_provider, task="location_image").generate_image(request, api_key)
    except Exception as exc:
        logger.warning(f"[RC3-VIEWS] view {name} of {place_id} failed", exc_info=True)
        raise BackgroundViewError("provider_error", f"{type(exc).__name__}: {exc}"[:300], 502) from exc
    from app.services import cost_ledger
    from app.workers.handlers.rc3_calls import image_call, image_ledger

    # Audit P2.2 (VIS-24): the model that drew it, at its price.
    call = image_call()
    cost = call["costUsd"]
    # 12-17 (cost ledger): the model and usage of this view
    ledger = image_ledger(None, draw_provider_id(task="location_image"), task="background_image", call=call, ctx=cost_ledger.CostContext(
        project_id=project_id, user_id=user_id, job_type=VIEW_JOB_TYPE, task="background_image",
        call_key=f"{place_id}/{name}/{uuid.uuid4().hex}"))
    try:
        with cost_ledger.ledger_scope(ledger):
            await get_credits_service().record_credit(
                user_id=user_id, project_id=project_id, job_id="", job_type=VIEW_JOB_TYPE, provider_id=draw_provider_id(task="location_image"),
                cost_usd=cost, update_job_doc=False,
            )
    except Exception:  # record-only, like every RC3 booking
        logger.warning(f"[RC3-VIEWS] could not book a view for {project_id}", exc_info=True)
    validate_image_output(image)
    key = f"mithril/{project_id}/backgrounds/{place_id}/view_{name}_{uuid.uuid4().hex[:10]}.png"
    url = await _store(image, key, cost)
    return image, url, cost


async def draw_view(
    runs: Any, project_id: str, background_id: str, name: str, description: str, user_id: str,
    pose: dict[str, Any] | None = None, doors: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Draw (or redraw) the view ``name`` and store it; the stored view as the page shows it. With ``pose``, the camera
    is that one, of the place's approved layout: the layout guide drawn from it is the first reference and the main
    picture is only the look (``rc3_posed_view``). Without, as before: the main picture is the one reference."""
    from app.config import get_settings
    from app.core import rc3_posed_view as posed
    from app.services.s3 import download_image

    background = await runs.get_background(project_id, background_id)
    if not background:
        raise BackgroundViewError("not_found", "No such background", 404)
    medium = rc3_zone_views.medium_angle(background)
    if not medium:
        raise BackgroundViewError("no_base_image", "Draw the background itself first")
    api_key = get_settings().gemini_api_key or ""
    if not api_key:
        raise BackgroundViewError("no_key", "No Gemini API key configured")
    camera, match = None, None
    if pose is None:
        prompt = prompt_for(background, description)
        images, labels = [], [str(background.get("name") or "the place")]
    else:
        asked = await posed_request(project_id, background, description, pose, doors)
        prompt, camera = asked["prompt"], asked["pose"]
        images, labels = [asked["guide"]], [posed.GUIDE_LABEL, posed.LOOK_LABEL]
    images.append(await download_image(medium["imageRef"]))
    image, url, cost = await paid_picture(project_id, user_id, prompt, images, labels, background_id, name, api_key)
    if camera:
        # Stored either way (it is paid for); the person who puts it in the place record reads the number first.
        match = posed.follows(images[0], image)
        if match < posed.FOLLOWS:
            logger.warning(f"[RC3-VIEWS] view {name} of {background_id} does not have the asked camera: it has "
                           f"{match:.0%} of the layout's lines")
    drawn_at = int(time.time() * 1000)
    written = await runs.change_background_angles(
        project_id, background_id,
        lambda doc: rc3_zone_views.add_view(doc, name, description, url, prompt, drawn_at,
                                            base_image_ref=medium["imageRef"], pose=camera,
                                            layout_match=match),
    )
    if written is None:
        raise BackgroundViewError("not_found", "The background was removed while the view was drawn", 404)
    if get_settings().rc3_place_sets_enabled:
        # Audit P1.4 (VIS-02): every plate is checked for people before a frame may use it.
        from app.core import rc3_places as places_core
        from app.core import rc3_video
        from app.services import rc3_places as places
        from app.services.rc3_identity_assets import ledger_job

        record = await runs.get_place_record(project_id, background_id)
        # #1057 stage 7 follow-up: the check is a paid vision call; with no job it was never booked.
        payer = ledger_job(f"people-{background_id}", user_id, project_id, "rc3_place_read")
        check = await places.people_check(runs, payer, project_id, url, image, record=record)
        if check:
            found = places_core.people_status(check, warn=rc3_video._warn_gate())
            written = await runs.change_background_angles(
                project_id, background_id,
                lambda doc: rc3_zone_views.set_view_fields(doc, name, {"peopleCheck": found}),
            ) or written
    view = next(v for v in rc3_zone_views.pd_views(written) if v["name"] == name)
    return {**view, "costUsd": cost}


async def change_view(
    runs: Any, project_id: str, background_id: str, name: str, description: str | None = None
) -> dict[str, Any]:
    """Remove the view ``name`` (no ``description``) or give it a new description; free."""
    background = await runs.get_background(project_id, background_id)
    if not background:
        raise BackgroundViewError("not_found", "No such background", 404)
    if not rc3_zone_views.has_view(background, name):
        raise BackgroundViewError("no_view", "No such view", 404)
    if description is None:
        written = await runs.change_background_angles(
            project_id, background_id, lambda doc: rc3_zone_views.remove_view(doc, name))
    else:
        written = await runs.change_background_angles(
            project_id, background_id, lambda doc: rc3_zone_views.describe_view(doc, name, description))
    return {"views": rc3_zone_views.pd_views(written)}

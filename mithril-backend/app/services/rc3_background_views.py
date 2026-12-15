"""Drawing and keeping the PD's background views (intent rc3-one-background-for-every-zone).

One view is one paid Gemini image, drawn from the background's medium image as the reference so
the materials, light and the door stay the same, booked on the credits ledger, uploaded to S3 and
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


async def draw_view(
    runs: Any, project_id: str, background_id: str, name: str, description: str, user_id: str
) -> dict[str, Any]:
    """Draw (or redraw) the view ``name`` and store it; the stored view as the page shows it."""
    from app.config import get_settings
    from app.core.validators import validate_image_output
    from app.providers.image import gemini_image_provider
    from app.providers.image.base import ImageGenerateRequest
    from app.services.credits import get_credit_cost, get_credits_service
    from app.services.s3 import download_image, upload_image

    background = await runs.get_background(project_id, background_id)
    if not background:
        raise BackgroundViewError("not_found", "No such background", 404)
    medium = rc3_zone_views.medium_angle(background)
    if not medium:
        raise BackgroundViewError("no_base_image", "Draw the background itself first")
    api_key = get_settings().gemini_api_key or ""
    if not api_key:
        raise BackgroundViewError("no_key", "No Gemini API key configured")
    prompt = prompt_for(background, description)
    reference = await download_image(medium["imageRef"])
    request = ImageGenerateRequest(
        prompt=prompt, reference_images=[reference], reference_labels=[str(background.get("name") or "the place")],
        reference_roles=["background"], aspect_ratio="16:9", allow_fallback=False,
    )
    problem = gemini_image_provider.validate_request(request)
    if problem:
        raise BackgroundViewError("invalid_request", problem, 422)
    cost = get_credit_cost("image", "gemini")
    try:
        image = await gemini_image_provider.generate_image(request, api_key)
    except Exception as exc:
        logger.warning(f"[RC3-VIEWS] view {name} of {background_id} failed", exc_info=True)
        raise BackgroundViewError("provider_error", f"{type(exc).__name__}: {exc}"[:300], 502) from exc
    from app.workers.handlers.rc3_calls import image_call

    # Audit P2.2 (VIS-24): the model that drew it, at its price.
    cost = image_call()["costUsd"]
    try:
        await get_credits_service().record_credit(
            user_id=user_id, project_id=project_id, job_id="", job_type=VIEW_JOB_TYPE, provider_id="gemini",
            cost_usd=cost, update_job_doc=False,
        )
    except Exception:  # record-only, like every RC3 booking
        logger.warning(f"[RC3-VIEWS] could not book a view for {project_id}", exc_info=True)
    validate_image_output(image)
    key = f"mithril/{project_id}/backgrounds/{background_id}/view_{name}_{uuid.uuid4().hex[:10]}.png"
    url = await upload_image(image, key, "image/png")
    drawn_at = int(time.time() * 1000)
    written = await runs.change_background_angles(
        project_id, background_id,
        lambda doc: rc3_zone_views.add_view(doc, name, description, url, prompt, drawn_at,
                                            base_image_ref=medium["imageRef"]),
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

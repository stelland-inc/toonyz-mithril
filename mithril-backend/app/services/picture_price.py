"""What one picture is estimated at, by who draws it (owner 2026-12-19: the page said $0.17 for a keyframe OpenAI draws
for $0.06 to $0.09). ``credit_limit`` is pure and holds the two prices; the route is read here."""

from app.core import credit_limit
from app.core.image_models import SEEDREAM_5_5_IMAGE_MODEL
from app.core.model_routing import IMAGE_ADULT, IMAGE_CHOICE, IMAGE_CHOICES, route_for

KEYFRAME = "keyframe_image"
# The task a page's picture of a place is drawn as (``rc3_background_views``).
PLACE = "location_image"


async def use_project_model(project_id: str | None) -> None:
    """#1200: from here on in this job or request, pictures follow the project's choice; an adult project's stay on
    Gemini (D7). Call it after the access check."""
    from app.services.firestore import get_rc3_run_service

    choice, adult = None, False
    if project_id:
        runs = get_rc3_run_service()
        choice = await runs.get_image_model(project_id)
        # every adult ``ProjectType`` of the page (config/projectTypes.ts) has "nsfw" in its name
        adult = "nsfw" in str((await runs.get_project(project_id) or {}).get("projectType") or "")
    IMAGE_CHOICE.set(choice)
    IMAGE_ADULT.set(adult)


def page_models() -> dict:
    """What the page's picker shows: the server's own model, whether Seedream and OpenAI have a key, and one keyframe's price for
    each choice (a ``<TASK>_PROVIDER`` setting outranks a choice, so it is priced through the route)."""
    from app.config import get_settings

    frame, before = {}, IMAGE_CHOICE.get()
    try:
        for choice in (None, *IMAGE_CHOICES):
            IMAGE_CHOICE.set(choice)
            frame[choice] = drawn_by(KEYFRAME)
    finally:
        IMAGE_CHOICE.set(before)
    server = frame.pop(None)
    return {"default": "nano_banana" if server == "gemini" else server,
            "seedream": bool(get_settings().ark_api_key),
            "openai": bool(get_settings().openai_api_key),
            "frameUsd": {choice: credit_limit.picture_usd(provider) for choice, provider in frame.items()}}


def drawn_by(task: str, text_to_video: bool = True) -> str:
    """The provider, as ``credit_limit.picture_usd`` prices it: "seedream_5_5" apart from "seedream"."""
    from app.config import get_settings
    from app.providers.image.openai import drawing_provider

    drawer = drawing_provider(text_to_video, task)
    if drawer == "seedream" and route_for(task, settings=get_settings()).model == SEEDREAM_5_5_IMAGE_MODEL:
        return "seedream_5_5"
    return drawer


def frame_usd() -> float:
    """One keyframe, as the page says it before the person starts it and as the balance check counts it."""
    return credit_limit.picture_usd(drawn_by(KEYFRAME))


async def project_frame_usd(project_id: str | None) -> float:
    """One keyframe of another project, by that project's choice; this job's or request's own choice stays."""
    choice, adult = IMAGE_CHOICE.get(), IMAGE_ADULT.get()
    try:
        await use_project_model(project_id)
        return frame_usd()
    finally:
        IMAGE_CHOICE.set(choice)
        IMAGE_ADULT.set(adult)


def place_picture_usd() -> float:
    """One picture of a planned place, with the look at it when that is on (``rc3_room_check_enabled``)."""
    from app.services import rc3_room_check

    return credit_limit.picture_usd(drawn_by(PLACE)) + (credit_limit.ROOM_CHECK_USD if rc3_room_check.enabled() else 0.0)

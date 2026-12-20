"""What one picture is estimated at, by who draws it (owner 2026-12-19: the page said $0.17 for a keyframe OpenAI draws
for $0.06 to $0.09). ``credit_limit`` is pure and holds the two prices; the route is read here."""

from app.core import credit_limit

KEYFRAME = "keyframe_image"
# The task a page's picture of a place is drawn as (``rc3_background_views``).
PLACE = "location_image"


def openai_draws(task: str) -> bool:
    from app.providers.image.openai import draws_with_openai

    return draws_with_openai(task=task)


def frame_usd() -> float:
    """One keyframe, as the page says it before the person starts it and as the balance check counts it."""
    return credit_limit.picture_usd(openai_draws(KEYFRAME))


def place_picture_usd() -> float:
    """One picture of a planned place, with the look at it when that is on (``rc3_room_check_enabled``)."""
    from app.services import rc3_room_check

    return credit_limit.picture_usd(openai_draws(PLACE)) + (credit_limit.ROOM_CHECK_USD if rc3_room_check.enabled() else 0.0)

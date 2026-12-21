"""The PD's background views on the rc3-world route (intent rc3-one-background-for-every-zone).

The PD lists a background's views, draws one (one paid image, from the medium image as the
reference), changes what one shows, and removes one, without touching the medium angle or the
background's description: the direction's sheet pin reads those, so a view never makes a direction
stale.
"""

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routes import rc3_world as route
from app.core import rc3_direction
from app.core import rc3_zone_views as zv
from tests import test_rc3_frame_handler as frame_tests

# Phase 0 P0-4f: these tests reach past the story-world and Voice Bible routes' project check (tested on its own).
pytestmark = pytest.mark.usefixtures("rc3_world_access_allowed")

USER = SimpleNamespace(uid="u1", name="PD Kim", email=None)
ROOM = "A cramped tiny one-room studio apartment in Seoul, empty and unoccupied, the front door visible."
HALLWAY = "The narrow hallway outside the apartment's front door, seen from the hallway"


def room():
    return {"id": "bg1", "name": "나린의 자취방", "description": ROOM, "angles": [
        {"angle": "medium", "imageRef": "https://cdn/medium.webp", "sheetDrawnAt": 7,
         "prompt": "2D 한국 웹툰풍. A cramped tiny one-room studio apartment"},
        {"angle": "Worm View", "imageRef": "https://cdn/worm.png"},
    ]}


class Runs:
    def __init__(self):
        self.backgrounds = {"bg1": room()}
        self.writes = 0

    async def get_background(self, project_id, background_id):
        doc = self.backgrounds.get(background_id)
        return {**doc, "angles": [dict(a) for a in doc["angles"]]} if doc else None

    async def change_background_angles(self, project_id, background_id, change):
        doc = self.backgrounds.get(background_id)
        if doc is None:
            return None
        doc["angles"] = change({**doc})
        self.writes += 1
        return {**doc}


class Provider:
    def __init__(self, error=None):
        self.requests, self.error = [], error

    def validate_request(self, request):
        return None

    async def generate_image(self, request, api_key):
        self.requests.append(request)
        if self.error:
            raise self.error
        return frame_tests._png(32, 18)


@pytest.fixture
def world(monkeypatch):
    return fake_world(monkeypatch)


def fake_world(monkeypatch):
    runs, provider, booked = Runs(), Provider(), []
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: runs)
    settings = route.get_settings()
    monkeypatch.setattr(settings, "rc3_zone_views_enabled", True)
    monkeypatch.setattr(settings, "gemini_api_key", "key")

    async def download(url):
        return frame_tests._png(160, 90)

    async def upload(data, key, content_type="image/png"):
        return f"https://cdn/{key}"

    class Credits:
        async def record_credit(self, **fields):
            booked.append(fields)

    monkeypatch.setattr("app.providers.image.gemini_image_provider", provider)
    monkeypatch.setattr("app.services.s3.download_image", download)
    monkeypatch.setattr("app.services.s3.upload_image", upload)
    monkeypatch.setattr("app.services.credits.get_credits_service", lambda: Credits())
    return SimpleNamespace(runs=runs, provider=provider, booked=booked, settings=settings)


def ask(**kwargs):
    return route.BackgroundViewRequest(project_id="p1", background_id="bg1", **kwargs)


@pytest.mark.asyncio
async def test_the_pd_draws_a_view_from_the_room_image(world):
    listed = await route.background_views(ask(action="list"), USER)
    assert listed["views"] == [] and listed["mediumImageRef"] == "https://cdn/medium.webp" and listed["costUsd"] > 0
    drawn = await route.background_views(ask(action="draw", view_name="hallway", description=HALLWAY + "."), USER)
    assert drawn["name"] == "hallway" and drawn["description"] == HALLWAY and drawn["stale"] is False
    assert drawn["imageRef"].startswith("https://cdn/mithril/p1/backgrounds/bg1/view_hallway_")
    sent = world.provider.requests[0]
    assert sent.prompt.startswith("2D 한국 웹툰풍. The narrow hallway outside")
    assert "no people" in sent.prompt and sent.reference_roles == ["background"] and len(sent.reference_images) == 1
    assert world.booked[0]["job_type"] == "rc3_background_view" and world.booked[0]["user_id"] == "u1"
    # the medium angle, the description and the Pipeline A angle are as they were: the pin holds
    doc = world.runs.backgrounds["bg1"]
    assert rc3_direction._sheet_state("background", doc) == rc3_direction._sheet_state("background", room())
    assert [a["angle"] for a in doc["angles"]] == ["medium", "Worm View", "view:hallway"]
    assert [v["view"] for v in zv.views_of(doc)] == ["medium", "view:hallway"]


@pytest.mark.asyncio
async def test_the_pd_describes_redraws_and_removes_a_view(world):
    await route.background_views(ask(action="draw", view_name="hallway", description=HALLWAY), USER)
    described = await route.background_views(ask(action="describe", view_name="hallway",
                                                  description="The stairwell outside the flat"), USER)
    assert described["views"][0]["description"] == "The stairwell outside the flat"
    assert len(world.provider.requests) == 1  # describing is free
    await route.background_views(ask(action="draw", view_name="hallway", description=HALLWAY), USER)
    assert len([a for a in world.runs.backgrounds["bg1"]["angles"] if a.get("rc3View")]) == 1  # replaced
    # the room is redrawn: the view was drawn from an older room
    world.runs.backgrounds["bg1"]["angles"][0]["imageRef"] = "https://cdn/medium2.webp"
    assert (await route.background_views(ask(action="list"), USER))["views"][0]["stale"] is True
    removed = await route.background_views(ask(action="remove", view_name="hallway"), USER)
    assert removed == {"views": []}
    assert [a["angle"] for a in world.runs.backgrounds["bg1"]["angles"]] == ["medium", "Worm View"]


@pytest.mark.asyncio
async def test_refusals(world):
    cases = (
        (ask(action="paint", view_name="hallway"), 422, "unknown_action"),
        (route.BackgroundViewRequest(project_id="p1", action="list"), 422, "missing_fields"),
        (ask(action="draw"), 422, "missing_fields"),
        (ask(action="draw", view_name="hallway", description=" ."), 422, "missing_fields"),
        (ask(action="remove", view_name="stairs"), 404, "no_view"),
        (route.BackgroundViewRequest(project_id="p1", background_id="nope", action="list"), 404, "not_found"),
    )
    for request, code, reason in cases:
        with pytest.raises(HTTPException) as refused:
            await route.background_views(request, USER)
        assert (refused.value.status_code, refused.value.detail["code"]) == (code, reason), reason
    world.runs.backgrounds["bg1"]["angles"] = [{"angle": "Worm View", "imageRef": "https://cdn/worm.png"}]
    with pytest.raises(HTTPException) as no_room:
        await route.background_views(ask(action="draw", view_name="hallway", description=HALLWAY), USER)
    assert no_room.value.detail["code"] == "no_base_image" and world.provider.requests == []
    with pytest.raises(ValueError):
        ask(action="draw", view_name="Hallway View", description=HALLWAY)  # not a slug
    world.provider.error = RuntimeError("quota")
    world.runs.backgrounds["bg1"] = room()
    with pytest.raises(HTTPException) as failed:
        await route.background_views(ask(action="draw", view_name="hallway", description=HALLWAY), USER)
    assert failed.value.status_code == 502 and world.booked == [] and world.runs.writes == 0
    world.settings.rc3_zone_views_enabled = False
    with pytest.raises(HTTPException) as off:
        await route.background_views(ask(action="list"), USER)
    assert off.value.status_code == 403

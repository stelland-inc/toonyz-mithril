"""Mutation triage C (2026-12-17): ``rc3_background_views`` pinned where run-1's mutants survived.

Each refusal says what the page shows (code, status, words) and that nothing is paid or written; a drawn view is
booked, stored under its key and returned as the page lists it; the people check of a plate is booked as a place read
and kept on the view; the approved finishes are said in the record's own words; every warning an operator searches for
carries the ``[RC3-VIEWS]`` tag, what it is about and, for a failure, its traceback. Invented data only (P6). Offline
and $0: the provider, S3, the ledger and the approved places are the existing fakes of ``test_rc3_background_views``
and ``test_rc3_posed_view``.
"""

from __future__ import annotations

import logging
import re

import pytest

from app.core import rc3_posed_view as posed
from app.core import rc3_video
from app.services import rc3_background_views as views
from app.services import rc4_fact_gate as gate_service
from app.workers import completion_guard
from tests import test_rc3_background_views as old
from tests import test_rc3_posed_view as layout

DESCRIPTION = "The far corner of the test room, by the window"


def _room_doc(name="Test studio"):
    doc = old.room()
    doc["name"] = name
    doc["description"] = "A small invented test room with one window."
    return doc


@pytest.fixture
def world(monkeypatch):
    base = old.fake_world(monkeypatch)
    base.runs.backgrounds["bg1"] = _room_doc()
    base.settings.rc3_place_sets_enabled = False
    uploads = []

    async def upload(data, key, content_type="image/png"):
        uploads.append({"key": key, "content_type": content_type, "size": len(data)})
        return f"https://cdn/{key}"

    monkeypatch.setattr("app.services.s3.upload_image", upload)

    async def no_wait(_seconds):
        return None

    monkeypatch.setattr(completion_guard, "_sleep", no_wait)
    base.uploads = uploads
    return base


@pytest.fixture
def placed(world, monkeypatch):
    """The test room is bound to the approved flat of ``test_rc3_posed_view`` (a camera can be asked for)."""
    world.rooms = layout.rooms()
    world.runs.backgrounds["bg1"]["matchedLocationId"] = "L1"

    async def approved(project_id, strict=False):
        return world.rooms

    monkeypatch.setattr(gate_service, "approved_places", approved)
    return world


def draw(world, name="hallway", **kw):
    return views.draw_view(world.runs, "p1", "bg1", name, DESCRIPTION, "u1", **kw)


async def refusal(coro):
    with pytest.raises(views.BackgroundViewError) as refused:
        await coro
    return refused.value.code, refused.value.status, refused.value.message


def nothing_done(world):
    return world.provider.requests == [] and world.booked == [] and world.uploads == [] and world.runs.writes == 0


def _warnings(caplog):
    return [r for r in caplog.records if r.name == views.logger.name and r.levelno == logging.WARNING]


# --- refusals before anything is paid --------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_no_such_background_is_a_404_and_nothing_is_paid(world):
    del world.runs.backgrounds["bg1"]
    assert await refusal(draw(world)) == ("not_found", 404, "No such background")
    assert nothing_done(world)


@pytest.mark.asyncio
async def test_a_background_not_drawn_yet_is_refused_with_its_reason(world):
    world.runs.backgrounds["bg1"]["angles"] = [{"angle": "Worm View", "imageRef": "https://cdn/worm.png"}]
    assert await refusal(draw(world)) == ("no_base_image", 409, "Draw the background itself first")
    assert nothing_done(world)


@pytest.mark.asyncio
@pytest.mark.parametrize("key", ["", None])
async def test_no_api_key_is_refused_before_the_provider_is_called(world, key):
    world.settings.gemini_api_key = key
    assert await refusal(draw(world)) == ("no_key", 409, "No Gemini API key configured")
    assert nothing_done(world)


@pytest.mark.asyncio
async def test_a_request_the_provider_would_refuse_is_a_422_and_never_sent(world, monkeypatch):
    monkeypatch.setattr(world.provider, "validate_request", lambda request: "too many reference images")
    assert await refusal(draw(world)) == ("invalid_request", 422, "too many reference images")
    assert nothing_done(world)


@pytest.mark.asyncio
async def test_a_place_without_one_approved_layout_says_how_to_fix_it(placed):
    placed.rooms.clear()
    code, status, message = await refusal(draw(placed, pose=layout.WEST))
    assert (code, status) == ("no_layout", 409)
    assert message == ("This place has no single approved place record with a layout: approve it at Step 3 first, or "
                       "draw the view without a camera")
    assert nothing_done(placed)


# --- the provider fails -------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_provider_failure_is_a_502_naming_the_error_and_nothing_is_booked(world, caplog):
    world.provider.error = RuntimeError("quota")
    with caplog.at_level(logging.WARNING, logger=views.logger.name):
        assert await refusal(draw(world)) == ("provider_error", 502, "RuntimeError: quota")
    assert world.booked == [] and world.uploads == [] and world.runs.writes == 0
    (warned,) = _warnings(caplog)
    assert warned.getMessage().startswith("[RC3-VIEWS]") and "hallway" in warned.getMessage() \
        and "bg1" in warned.getMessage()
    assert warned.exc_info and warned.exc_info[0] is RuntimeError


@pytest.mark.asyncio
async def test_a_long_provider_error_is_cut_to_300_characters(world):
    world.provider.error = RuntimeError("q" * 500)
    code, _status, message = await refusal(draw(world))
    assert code == "provider_error" and len(message) == 300 and message.startswith("RuntimeError: qqq")


@pytest.mark.asyncio
async def test_an_empty_picture_is_never_stored(world, monkeypatch):
    async def empty(request, api_key):
        world.provider.requests.append(request)
        return b""

    monkeypatch.setattr(world.provider, "generate_image", empty)
    with pytest.raises(Exception) as failed:
        await draw(world)
    assert not isinstance(failed.value, views.BackgroundViewError)
    assert world.uploads == [] and world.runs.writes == 0


# --- a drawn view ---------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_drawn_view_is_booked_stored_and_returned_as_the_page_lists_it(world, monkeypatch):
    monkeypatch.setattr(views.time, "time", lambda: 1_700_000_000.25)
    drawn = await draw(world)  # no ``pose`` given: drawn as before, from the main picture alone
    (booked,) = world.booked
    assert booked == {"user_id": "u1", "project_id": "p1", "job_id": "", "job_type": "rc3_background_view",
                      "provider_id": "gemini", "cost_usd": booked["cost_usd"], "update_job_doc": False}
    assert booked["cost_usd"] > 0 and drawn["costUsd"] == booked["cost_usd"]
    (stored,) = world.uploads
    assert re.fullmatch(r"mithril/p1/backgrounds/bg1/view_hallway_[0-9a-f]{10}\.png", stored["key"])
    assert stored["content_type"] == "image/png"
    assert drawn["imageRef"] == f"https://cdn/{stored['key']}" and drawn["drawnAt"] == 1_700_000_000_250
    assert drawn["name"] == "hallway" and "pose" not in drawn and "layoutMatch" not in drawn
    (sent,) = world.provider.requests
    assert sent.reference_labels == ["Test studio"] and len(sent.reference_images) == 1


@pytest.mark.asyncio
async def test_a_background_with_no_name_is_called_the_place(world):
    world.runs.backgrounds["bg1"]["name"] = None
    await draw(world)
    assert world.provider.requests[0].reference_labels == ["the place"]


@pytest.mark.asyncio
async def test_the_view_returned_is_the_one_drawn_not_an_older_one(world):
    await draw(world, name="attic")
    drawn = await draw(world, name="hallway")
    assert drawn["name"] == "hallway" and drawn["imageRef"].endswith(".png") and "view_hallway_" in drawn["imageRef"]


@pytest.mark.asyncio
async def test_a_background_removed_while_the_view_was_drawn_is_a_404(world, monkeypatch):
    async def gone(project_id, background_id, change):
        return None

    monkeypatch.setattr(world.runs, "change_background_angles", gone)
    assert await refusal(draw(world)) == ("not_found", 404, "The background was removed while the view was drawn")
    assert len(world.uploads) == 1  # the paid picture was stored before the write found it gone


@pytest.mark.asyncio
async def test_a_booking_failure_is_logged_and_the_view_is_still_drawn(world, monkeypatch, caplog):
    class Broken:
        async def record_credit(self, **fields):
            raise ConnectionError("ledger down")

    monkeypatch.setattr("app.services.credits.get_credits_service", lambda: Broken())
    with caplog.at_level(logging.WARNING, logger=views.logger.name):
        drawn = await draw(world)
    assert drawn["name"] == "hallway" and len(world.uploads) == 1
    (warned,) = _warnings(caplog)
    assert warned.getMessage().startswith("[RC3-VIEWS]") and "p1" in warned.getMessage()
    assert warned.exc_info and warned.exc_info[0] is ConnectionError


@pytest.mark.asyncio
async def test_a_picture_that_cannot_be_stored_says_what_was_paid_and_logs_the_key(world, monkeypatch, caplog):
    async def upload(data, key, content_type="image/png"):
        world.uploads.append({"key": key})
        raise ConnectionError("network down")

    monkeypatch.setattr("app.services.s3.upload_image", upload)
    with caplog.at_level(logging.WARNING, logger=views.logger.name):
        code, status, message = await refusal(draw(world))
    cost = world.booked[0]["cost_usd"]
    assert (code, status) == ("store_error", 502)
    assert message == f"The picture was drawn (${cost:.2f}) but could not be stored: ConnectionError"
    key = world.uploads[0]["key"]
    mine = [r for r in _warnings(caplog) if key in r.getMessage()]
    assert len(mine) == 1 and mine[0].getMessage().startswith("[RC3-VIEWS]")
    assert mine[0].exc_info and mine[0].exc_info[0] is ConnectionError


@pytest.mark.asyncio
async def test_a_store_failure_message_is_cut_to_300_characters(world, monkeypatch):
    long_error = type("E" * 400, (Exception,), {})

    async def upload(data, key, content_type="image/png"):
        raise long_error("down")

    monkeypatch.setattr("app.services.s3.upload_image", upload)
    code, _status, message = await refusal(draw(world))
    assert code == "store_error" and len(message) == 300 and message.startswith("The picture was drawn ($")


# --- the people check of a plate (rc3_place_sets_enabled) ---------------------------------------------------------------


def _people(world, monkeypatch, result):
    world.settings.rc3_place_sets_enabled = True
    asked = []

    async def place_record(project_id, background_id):
        return {"placeId": background_id}

    async def people_check(runs, payer, project_id, url, image, *, record=None):
        asked.append({"payer": payer, "url": url, "record": record})
        return result

    monkeypatch.setattr(world.runs, "get_place_record", place_record, raising=False)
    monkeypatch.setattr("app.services.rc3_places.people_check", people_check)
    monkeypatch.setattr(rc3_video, "_warn_gate", lambda: False)
    return asked


@pytest.mark.asyncio
async def test_a_plate_s_people_check_is_booked_as_a_place_read_and_kept_on_the_view(world, monkeypatch):
    asked = _people(world, monkeypatch, {"status": "fail", "people": 2})
    drawn = await draw(world)
    (call,) = asked
    payer = call["payer"]
    assert (payer.id, payer.user_id, payer.project_id, payer.type.value) == ("people-bg1", "u1", "p1", "rc3_place_read")
    assert call["url"] == drawn["imageRef"] and call["record"] == {"placeId": "bg1"}
    assert drawn["peopleCheck"] == "fail"
    stored = next(a for a in world.runs.backgrounds["bg1"]["angles"] if a.get("angle") == "view:hallway")
    assert stored["peopleCheck"] == "fail" and world.runs.writes == 2


@pytest.mark.asyncio
async def test_no_people_check_result_writes_nothing_more(world, monkeypatch):
    _people(world, monkeypatch, None)
    drawn = await draw(world)
    assert drawn["peopleCheck"] is None and world.runs.writes == 1


@pytest.mark.asyncio
async def test_with_place_sets_off_no_people_check_is_made(world, monkeypatch):
    asked = _people(world, monkeypatch, {"status": "fail", "people": 2})
    world.settings.rc3_place_sets_enabled = False
    drawn = await draw(world)
    assert asked == [] and drawn["peopleCheck"] is None and world.runs.writes == 1


# --- a view from an exact camera ---------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_picture_that_follows_the_layout_is_kept_without_a_warning(placed, monkeypatch, caplog):
    async def the_guide_itself(request, api_key):
        placed.provider.requests.append(request)
        return request.reference_images[0]

    monkeypatch.setattr(placed.provider, "generate_image", the_guide_itself)
    with caplog.at_level(logging.WARNING, logger=views.logger.name):
        drawn = await draw(placed, name="west", pose=layout.WEST)
    assert drawn["layoutMatch"] >= posed.FOLLOWS and _warnings(caplog) == []


@pytest.mark.asyncio
async def test_a_picture_that_does_not_follow_the_layout_is_kept_and_said_so(placed, caplog):
    with caplog.at_level(logging.WARNING, logger=views.logger.name):
        drawn = await draw(placed, name="west", pose=layout.WEST)
    assert drawn["layoutMatch"] < posed.FOLLOWS and drawn["pose"]["roomKey"] == layout.FLAT
    (warned,) = _warnings(caplog)
    said = warned.getMessage()
    assert said.startswith("[RC3-VIEWS]") and "west" in said and "bg1" in said
    assert f"{drawn['layoutMatch']:.0%}" in said and warned.exc_info is None


@pytest.mark.asyncio
async def test_a_camera_drawn_from_further_back_keeps_how_far_back(placed):
    hall = placed.rooms[layout.HALL]["pack"]
    hall["room"]["polygon"] = [[4.0, 0.0], [8.0, 0.0], [8.0, 1.2], [4.0, 1.2]]  # 1.2 m deep: too near to show
    placed.runs.backgrounds["bg1"]["matchedLocationId"] = "L2"
    asked = await views.posed_request("p1", placed.runs.backgrounds["bg1"], DESCRIPTION, layout.ACROSS)
    assert asked["pose"]["roomKey"] == layout.HALL and asked["pose"]["back"] > 0
    assert {k: asked["pose"][k] for k in ("x", "y", "yaw")} == layout.ACROSS


# --- the approved finishes, in the record's own words -------------------------------------------------------------------


def test_the_finishes_are_said_in_english_else_the_record_s_own_words_and_blanks_are_left_out():
    room = {"pack": {"room": {"floor": "oak boards", "ceiling": "  "}}, "walls": {
        "N": {"finish": {"value": {"ko": "회벽", "en": "white plaster"}}},
        "E": {"finish": {"value": "blue tiles"}},
        "S": {"finish": {"value": {"ko": "붉은 벽돌"}}},
        "W": {"finish": {"value": {}}},
        "NE": {"finish": {"value": "glass"}},
        "X": {"finish": {"value": None}},
        "Y": {"finish": {"value": "   "}},
        "Z": None,
    }}
    assert views.finishes_of(room) == ("floor: oak boards; north wall: white plaster; east wall: blue tiles; south wall: "
                                       "붉은 벽돌; NE: glass")


def test_every_wall_is_named_and_a_missing_floor_or_ceiling_is_not_said():
    room = {"pack": {"room": {"ceiling": "white"}},
            "walls": {k: {"finish": {"value": v}} for k, v in (("W", "stone"), ("S", "brick"), ("E", "wood"))}}
    assert views.finishes_of(room) == "ceiling: white; west wall: stone; south wall: brick; east wall: wood"
    assert views.finishes_of({}) == ""

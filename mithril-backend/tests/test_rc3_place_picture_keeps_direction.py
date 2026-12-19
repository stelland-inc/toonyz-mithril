"""A planned place drawn again from the same list does not ask for a new Direction (owner decision of 2026-12-20): the
Direction goes on with the new picture, and so does every later step. Anything else that changed still puts it out of date."""

from __future__ import annotations

import copy

import pytest

from app.config import get_settings
from app.core import rc3_direction
from app.core import rc3_place_plan as core
from app.services import firestore as fs
from app.services import rc3_place_plan as service
from tests import test_rc3_place_plan_service as plans
from tests.test_rc3_place_plan import HALL, HOME

at = plans.at
run = plans.run
BG = f"BG:{HOME}"


def doc_of(project, direction="d1"):
    return project.db.docs[f"projects/{plans.PROJECT}/rc3Runs/r1/directions/{direction}"]


def a_direction(project, name="d1", read=True, **more):
    """A Direction made now, as the app makes it: its sheets pinned, and what it was told of the places."""
    built = rc3_direction.build_assets([], run(project.runs.list_backgrounds(plans.PROJECT)))
    project.db.docs[f"projects/{plans.PROJECT}/rc3Runs/r1"] = {"status": "ready"}
    project.db.docs[f"projects/{plans.PROJECT}/rc3Runs/r1/directions/{name}"] = {
        "status": "ready", "directionDigest": "dd", "approval": {"directionDigest": "dd", "by": "owner"}, "sheetPinImage": True,
        "assetSources": built["assetSources"], "sheetPin": built["sheetPin"],
        **({"placePlanRead": {HOME: core.told_digest(plans.stored(project))}} if read else {}), **more}


@pytest.fixture
def made(at, monkeypatch):
    """The place planned and drawn, and a Direction made and approved on it, with every sheet check on."""
    for name in ("rc3_step3_foundation_enabled", "rc3_step3_sheet_pin_enforcement_enabled"):
        monkeypatch.setattr(get_settings(), name, True)

    async def none(project_id):
        return []

    monkeypatch.setattr(at.runs, "list_character_props", none, raising=False)
    monkeypatch.setattr(at.runs, "list_object_props", none, raising=False)
    at.db.docs[f"{at.backgrounds}/b1"]["description"] = "A small room"
    clock = iter(range(1_000, 9_000))
    monkeypatch.setattr(service, "datetime", type("Clock", (plans.datetime,), {
        "now": classmethod(lambda cls, tz=None: plans.datetime.fromtimestamp(2_000_000_000 + next(clock), tz))}))
    plans.start()
    plans.work(at)
    plans.draw()
    plans.work(at)
    a_direction(at)
    assert changed(at) == []
    return at


def changed(project, name="d1"):
    return run(fs.changed_sheets(project.runs, plans.PROJECT, doc_of(project, name)))


def picture(project):
    return next(p["imageRef"] for p in plans.stored(project)["pictures"] if p["pictureId"] == f"{HOME}:in")


def again(project, **more):
    plans.draw(rooms=[HOME], **more)
    assert plans.work(project)["status"] == "done"


@pytest.mark.parametrize("per_shot", [False, True])
def test_only_the_picture_changed_and_the_direction_goes_on_with_the_new_one(made, monkeypatch, per_shot):
    monkeypatch.setattr(get_settings(), "rc3_per_shot_currency_enabled", per_shot)
    before, old = copy.deepcopy(doc_of(made)), picture(made)
    again(made)
    new, now = picture(made), doc_of(made)
    assert new != old and changed(made) == []
    # the trap: kept but unchanged, every later step would have drawn with the old room
    live = run(fs.live_asset_sources(made.runs, plans.PROJECT, now))
    assert live[BG]["imageRef"] == now["assetSources"][BG]["imageRef"] == new
    assert now["approval"] == before["approval"] and now["directionDigest"] == before["directionDigest"]
    (note,) = now["sheetRepins"]
    assert (note["assetId"], note["from"]["imageRef"], note["to"]["imageRef"]) == (BG, old, new)
    again(made)
    assert changed(made) == [] and [n["to"]["imageRef"] for n in doc_of(made)["sheetRepins"]] == [new, picture(made)]


def test_a_changed_list_still_asks_for_a_new_direction(made):
    plans.patch(op="edit", target="desk", values={"where": "left"})
    again(made)
    assert changed(made) == [BG] and "sheetRepins" not in doc_of(made)


def test_a_name_changed_in_one_language_only_is_a_changed_list(made):
    plans.patch(op="edit", target="desk", values={"label": {"ko": "낡은 책상", "en": "desk"}})
    again(made)
    assert changed(made) == [BG]


def test_the_next_places_list_counts_too(made):
    """What stands beyond the door is told with the place."""
    plans.run(plans.route.patch_place_plan(plans.route.PlaceChangeRequest(
        project_id=plans.PROJECT, place=HALL, op="add", values={"label": {"ko": "", "en": "bicycle"}, "where": "left"}), plans.USER))
    again(made)
    assert changed(made) == [BG]


def test_a_changed_description_still_asks_for_a_new_direction(made):
    made.db.docs[f"{made.backgrounds}/b1"]["description"] = "A large hall"
    again(made)
    assert changed(made) == [BG] and "sheetRepins" not in doc_of(made)


def test_a_direction_that_does_not_say_what_it_read_is_out_of_date_as_before(made):
    a_direction(made, "old", read=False)
    again(made)
    assert changed(made, "old") == [BG] and changed(made, "d1") == []


def test_another_angle_in_use_as_the_places_picture_is_left_alone(made):
    place = made.db.docs[f"{made.backgrounds}/b1"]
    place["angles"] = [{"angle": "Front View", "imageRef": "https://front.png"}, *place["angles"]]
    a_direction(made)
    again(made)
    assert "sheetRepins" not in doc_of(made) and changed(made) == [BG]


def test_a_picture_drawn_by_hand_or_taken_from_the_history_is_no_planned_one(made):
    place = made.db.docs[f"{made.backgrounds}/b1"]
    place["angles"][0].update(imageRef="https://mine.png", sheetDrawnAt=99)
    run(service.keep_directions(plans.PROJECT, HOME))
    assert changed(made) == [BG]


def test_work_that_stopped_halfway_keeps_nothing_until_it_is_finished(made):
    first, count = made.picture, {"n": 0}

    def stops(guide):
        count["n"] += 1
        if count["n"] == 2:
            raise RuntimeError("the provider is down")
        return first(guide)

    made.picture = stops
    plans.draw(rooms=[HOME])
    assert plans.work(made)["status"] == "failed" and changed(made) == [BG]
    made.picture = first
    again(made)
    assert changed(made) == []


def test_a_direction_that_cannot_be_written_never_fails_the_pictures(made, monkeypatch):
    async def down(*args):
        raise RuntimeError("the database is down")

    monkeypatch.setattr(made.runs, "repin_planned_picture", down)
    again(made)
    assert changed(made) == [BG]


def test_who_decided_a_thing_or_where_it_is_quoted_is_not_the_list(made):
    record = plans.stored(made)
    told = core.told_digest(record)
    for entry in [*record["rooms"], *record["openings"], *record["objects"]]:
        entry["source"] = {"basis": "user", "quote": "x", "paragraph": "P9"}
    assert core.told_digest(record) == told
    record["objects"][0]["look"] += " and red"
    assert core.told_digest(record) != told

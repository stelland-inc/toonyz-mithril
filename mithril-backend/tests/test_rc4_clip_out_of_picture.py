"""Research of the clip text 2026-12-30 (``rc4_clip_out_of_picture_enabled``): where the camera stays or comes closer, a clip
is not told by name of what its first picture does not show. In 3-4 the video model drew the door behind the camera into the
room. Offline, $0."""

from __future__ import annotations

import pytest

from app.config import Settings
from app.core import rc3_frame_prompt
from app.core import rc4_clip_review_words as rw
from app.core import rc4_clip_story as cs
from app.workers.handlers import rc3_clip_generation as handler
from tests import test_rc3_clip_handler as clip_tests
from tests.test_rc4_clip_story import INSIDE, _clip_env, _does, _place, doc, shot

GONE = f"{rc3_frame_prompt.NOT_DRAWN}Medicine Cabinet, Ward Door."
PLACE = ("PLACE: ward. The place is the same in every picture.\n- Iron Bed, on the left and low.\n"
         f"{GONE}\n- Other walls are plain: no door, window or furniture.")
PICTURE = f"SHOT: wide.\n\n{PLACE}\n\nLIGHT: dusk."
BEYOND = "what stands there is"
MOVES = ("static", "pan", "tilt", "dolly_in", "dolly_out", "track", "handheld")  # rc3_staging.schema.json


def _scene(direction):
    return next(iter(direction["sceneGraphs"].values()))["graph"]["scene"]


def _told(move="dolly_in", door="open", event=None):
    d, record = doc(shot(), door=door), _place()
    scene = _scene(d)
    scene["shots"][0]["events"] = [{**event, "target": scene["entry"]["openings"][0]["opening_id"]}] if event else []
    scene["shots"][0]["camera"] = {**(scene["shots"][0].get("camera") or {}), "move": move}
    record["openings"][0]["openingId"] = scene["entry"]["openings"][0]["opening_id"]
    record["objects"] = [{"label": "Water Cooler", "room": "hall"}]
    return d, record


@pytest.mark.parametrize("move", [*MOVES, None, "crane_up"])
def test_only_a_camera_that_stays_or_comes_closer_keeps_what_is_out_of_the_picture_out(move):
    assert cs.camera_keeps_in(_told(move)[0], "SH1") is (move in ("static", "dolly_in"))


def test_without_a_staging_nothing_is_known_of_the_camera():
    assert cs.camera_keeps_in(None, "SH1") is False and cs.camera_keeps_in({}, "SH1") is False


def test_what_stands_beyond_an_open_door_is_not_listed_but_what_it_is_made_of_is():
    d, record = _told()
    record["rooms"][1]["finishes"] = "bare brick"
    before, now = (cs.place_stays(d, "SH1", record, INSIDE, x) for x in (False, True))
    assert before == cs.place_stays(d, "SH1", record, INSIDE) and f"{BEYOND}: Water Cooler." in before
    assert now == before.replace("; should more of it come into view, what stands there is: Water Cooler", "")
    assert "Beyond the Ward Door is the hall (bare brick). Each side keeps its own walls." in now


def test_the_place_list_loses_only_what_is_not_drawn_and_says_what_comes_into_view():
    before, now = cs.place_drawn(PICTURE), cs.place_drawn(PICTURE, True)
    assert GONE in before and cs.UNCOVERED not in before
    assert now == before.replace(f"{GONE}\n", "") + f"\n{cs.UNCOVERED}"
    assert cs.place_drawn("SHOT: wide.", True) is None and cs.place_drawn("PLACE: ", True) is None


WARD = {"name": "Ward Door", "look": "Steel door", "width": 1.0, "height": 2.1, "way": None, "gap": False, "held": False}


@pytest.mark.parametrize("door,around,kept", [
    ({}, True, False),  # behind the camera, and still: the video model drew it into the room
    ({}, False, True),  # in the picture
    ({"way": "closes"}, True, True), ({"held": True}, True, True)])  # its movement is told on its line
def test_only_a_still_door_behind_the_camera_is_not_described(monkeypatch, door, around, kept):
    d = {**WARD, **door}
    monkeypatch.setattr(cs, "door_facts", lambda *a: [d])
    monkeypatch.setattr(rw, "camera_in_doorway", lambda *a: ["- doorway"] if around else [])
    before, now = (rw.block({}, "SH1", _place(), INSIDE, None, x) for x in (False, True))
    assert before == "\n".join([rw.HEAD, rw.door_line(d), *(["- doorway"] if around else [])])
    assert now == (before if kept else before.replace(f"{rw.door_line(d)}\n", ""))


def test_a_door_whose_width_is_not_known_is_not_the_one_around_the_camera(monkeypatch):
    other = {**WARD, "name": "Back Door", "width": None}
    monkeypatch.setattr(cs, "door_facts", lambda *a: [WARD, other])
    monkeypatch.setattr(rw, "camera_in_doorway", lambda *a: ["- doorway"])
    assert rw.block({}, "SH1", _place(), INSIDE, None, True) == "\n".join([rw.HEAD, rw.door_line(other), "- doorway"])


async def _sent(monkeypatch, on, *, move="dolly_in", drawn=True, picture=PICTURE, story=True, event=None,
                kind="door", place_ok=True):
    """The text of one clip whose camera stands in the doorway of an open door."""
    state = _clip_env(monkeypatch, story, sentPrompt=picture, worldModel={
        "ok": place_ok, "camera": INSIDE, "record": {"placeKey": "BG:L1", "version": 3}})
    for name, value in (("rc4_clip_out_of_picture_enabled", on), ("rc4_clip_place_drawn_enabled", drawn),
                        ("rc4_clip_review_words_enabled", True)):
        monkeypatch.setattr(handler.settings, name, value)
    monkeypatch.setattr(rw, "camera_in_doorway", lambda *a: ["- doorway"])
    scene = _scene(state.runs.direction)
    oid = scene["entry"]["openings"][0]["opening_id"]
    scene["entry"]["openings"][0]["state"] = "open"
    for s in scene["shots"]:
        s["events"] = [{**event, "target": oid}] if event and s["shot_id"] == "SH2" else []
        s["camera"] = {**(s.get("camera") or {}), "move": move}

    async def get_world_record(project_id, key):
        record = _place()
        record["openings"][0].update(openingId=oid, kind=kind)
        return {**record, "objects": [{"label": "Water Cooler", "room": "hall"}], "placeKey": key, "version": 3}

    state.runs.get_world_record = get_world_record
    await handler.process_rc3_clip("clip-SH2")
    return clip_tests.FakeSeedance.instances[-1].submits[0][0].prompt


DOOR = "- Ward Door: a single steel door"


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("move", ["static", "dolly_in"])
async def test_the_clip_is_told_nothing_by_name_that_its_picture_does_not_show(monkeypatch, move):
    off, on = await _sent(monkeypatch, False, move=move), await _sent(monkeypatch, True, move=move)
    assert GONE in off and DOOR in off and cs.UNCOVERED not in off and (BEYOND in off) is (move == "dolly_in")
    assert GONE not in on and DOOR not in on and BEYOND not in on and "- doorway" in on
    assert on.count(cs.UNCOVERED) == 1 and "- Iron Bed, on the left and low." in on
    # nothing else changed, and in the same order
    left = [line for line in on.split("\n") if line != cs.UNCOVERED]
    was = [line.replace("; should more of it come into view, what stands there is: Water Cooler", "")
           for line in off.split("\n") if line != GONE and not line.startswith(DOOR)]
    assert left == was


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("case", [{"move": "dolly_out"}, {"move": "pan"}, {"move": "handheld"}, {"drawn": False},
                                  {"picture": "SHOT: wide."}, {"story": False},
                                  {"kind": "window"}, {"place_ok": False}])  # no door of an approved place
async def test_every_other_clip_is_sent_the_same_text(monkeypatch, case):
    assert await _sent(monkeypatch, True, **case) == await _sent(monkeypatch, False, **case)


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_a_door_that_moves_keeps_its_line(monkeypatch):
    on = await _sent(monkeypatch, True, event=_does("close"))
    assert DOOR in on and "It closes once" in on and cs.UNCOVERED in on and GONE not in on


def test_the_switch_is_off():
    assert Settings.model_fields["rc4_clip_out_of_picture_enabled"].default is False

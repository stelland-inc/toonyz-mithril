"""Step 6 story audit (2026-12-19), after the paid test: the background of a picture is known thing by thing, asked for, and
compared with the earlier picture of the same view. Invented places and stories only. Offline and $0."""

from __future__ import annotations

import pytest

from app.config import get_settings
from app.core import rc3_frame_prompt, rc4_background
from app.core import rc3_world_model as wm
from app.services import rc3_world_model as service
from tests.test_rc4_same_view import HALL, WARD, place, planned, seen

# he in the hall and she in the ward behind him, seen from the hall; then she alone; then the two again
SHOTS = [seen("A", "MAN", size="MS", more=("NURSE",)), seen("B"), seen("C", "NURSE", size="MS", more=("MAN",), fromBehind=True)]


@pytest.mark.parametrize("hinge,into", [("left", HALL), ("right", HALL), ("right", WARD)])
def test_what_stands_beyond_a_door_is_found_however_the_door_hangs(monkeypatch, hinge, into):
    record = place(hinge=hinge, into=into)
    plan = planned(monkeypatch, record, SHOTS, "A")
    (gap,) = plan["gaps"]
    assert gap["room"] == WARD and gap["people"] == ["Ida"] and gap["things"]
    text = "\n".join(rc4_background.lines(record, plan, set()))
    for t in rc4_background.told(gap):
        assert t["label"] in text
    assert "Draw every one of them" in text


def test_a_wall_hides_and_a_person_in_front_hides_and_both_are_said(monkeypatch):
    record = place()
    plan = planned(monkeypatch, record, SHOTS, "A")
    board = next(o for o in record["objects"] if o["label"] == "notice board")  # behind the camera, in the hall
    assert rc4_background.shown(record, plan, board) is None
    window = next(o for o in record["objects"] if o["label"] == "window")
    cam, (x, y) = plan["camera"], wm._centre(window)
    in_the_way = {**plan["placed"]["NURSE"], "top": 2.4,  # somebody tall, halfway between the camera and the window
                  "x": (cam["x"] + x) / 2, "y": (cam["y"] + y) / 2}
    hidden = rc4_background.shown(record, {**plan, "placed": {"NURSE": in_the_way}}, window)
    assert hidden["behind"] == ["Ida"] and hidden["clear"] < rc4_background.shown(record, {**plan, "placed": {}}, window)["clear"]
    # somebody who stands there and is not in this picture yet hides nothing of it
    later = {**plan, "placed": {"LATER": in_the_way}}
    assert rc4_background.shown(record, later, window)["behind"] == []
    everything = [rc4_background.shown(record, plan, o) for o in record["objects"]]
    alone = {**plan, "placed": {}}
    without = [rc4_background.shown(record, alone, o) for o in record["objects"]]
    assert all((a or {}).get("clear", 0) <= (b or {}).get("clear", 0) for a, b in zip(everything, without, strict=True))
    shut = {**plan, "doors": {o["openingId"]: "closed" for o in record["openings"]}}
    assert rc4_background.gaps(record, shut) == []
    assert all(rc4_background.shown(record, shut, o) is None for o in record["objects"] if o["room"] == WARD and not o.get("doorOf"))


def test_the_request_no_longer_denies_what_it_names(monkeypatch):
    record = place()
    plan = planned(monkeypatch, record, SHOTS, "A")
    text = "\n".join(rc3_frame_prompt.place_lines(record, plan, set(), set()))
    for t in rc4_background.told(plan["gaps"][0]):
        line = next(x for x in text.splitlines() if x.startswith("- Through the"))
        assert t["label"] in line
        assert not any(t["label"] in x for x in text.splitlines() if "ut of sight" in x)
    assert "Apart from what is named here, the walls are plain" in text


def test_off_the_plan_and_its_words_are_as_they_were(monkeypatch):
    record = place()
    on, off = (planned(monkeypatch, record, SHOTS, "A", on=x) for x in (True, False))
    assert "gaps" in on and "gaps" not in off
    text = "\n".join(rc3_frame_prompt.place_lines(record, off, set(), set()))
    assert "Draw every one of them" not in text and "Apart from what is named here" not in text
    monkeypatch.setattr(get_settings(), "rc4_clip_joins_enabled", False)
    assert service.background_questions({}, record, off, "A", "16:9") == []


def test_the_check_asks_for_each_thing_the_picture_must_show_and_compares_it_with_the_earlier_one(monkeypatch):
    record = place()
    first = planned(monkeypatch, record, SHOTS, "A")
    later = planned(monkeypatch, record, SHOTS, "C")
    alone = rc4_background.questions(record, first)
    assert alone
    assert all("through the" in q["question"] for q in alone)
    sure = {t["label"] for t in rc4_background.in_sight(record, first).values() if t["sure"]}
    assert all(any(label in q["question"] for label in sure) and q["severity"] == "hard" and q["kind"] == wm.PLAN_CHECK for q in alone)
    both = rc4_background.questions(record, later, first)
    compared = [q for q in both if rc4_background.EARLIER in q["question"]]
    common = set(rc4_background.in_sight(record, later)) & set(rc4_background.in_sight(record, first))
    assert len(compared) == min(len(common), rc4_background.ASKED_MOST) and len(both) <= rc4_background.ASKED_MOST


def test_the_room_behind_a_door_is_asked_for_by_its_walls_and_floor_where_enough_of_it_shows(monkeypatch):
    record = place()
    plan = planned(monkeypatch, record, SHOTS, "A")
    for r in record["rooms"]:
        r["finishes"] = {WARD: "Pale green tiles, grey floor.", HALL: "White walls."}.get(r["roomId"], "")
    gap = {**plan["gaps"][0], "people": [], "inView": True}
    asked = rc4_background.far_room(record, {**plan, "gaps": [gap]})
    assert [q["expect"] for q in asked] == ["yes"] and "Pale green tiles, grey floor" in asked[0]["question"] and "White walls" not in asked[0]["question"]
    assert asked[0]["severity"] == "hard" and asked[0]["kind"] == wm.PLAN_CHECK and gap["label"] in asked[0]["correction"]
    for silent in ({**gap, "wide": 0.02}, {**gap, "inView": False}, {**gap, "people": ["Ida"]}):
        assert rc4_background.far_room(record, {**plan, "gaps": [silent]}) == []
    for r in record["rooms"]:
        r["finishes"] = ""
    assert rc4_background.far_room(record, {**plan, "gaps": [gap]}) == []  # nothing approved to compare with


# --- the room behind a door as it is on the plan (shot 3-6, 2026-12-20) ---------------------------------------------------


def test_a_thing_beyond_a_door_is_said_and_asked_to_face_as_it_does_on_the_plan(monkeypatch):
    record = place()
    plan = planned(monkeypatch, record, SHOTS, "A")
    thing = {**plan["gaps"][0]["things"][0], "front": "its front (doors) faces the left of the picture", "way": "left", "u0": 0.2, "u1": 0.6,
             "clear": 0.9, "share": 0.9}
    turned = {**plan, "gaps": [{**plan["gaps"][0], "things": [thing]}]}
    assert thing["front"] in "\n".join(rc4_background.lines(record, turned, set()))
    asked = [q for q in rc4_background.questions(record, turned) if "face the left" in q["question"]]
    assert len(asked) == 1 and asked[0]["severity"] == "hard" and thing["front"] in asked[0]["correction"]
    facing = {**turned, "gaps": [{**plan["gaps"][0], "things": [{**thing, "way": "camera"}]}]}
    assert not [q for q in rc4_background.questions(record, facing) if "face the" in q["question"]]


def test_a_wide_room_beyond_a_door_is_not_closed_by_a_wall_beside_the_gap():
    room = {"polygon": [[0, 0], [4, 0], [4, 5], [0, 5]]}
    pose = {"x": 2.0, "y": -1.0, "yaw": 0.0}
    walls = {side: rc4_background._wall_at({}, pose, room, (x, 0.0)) for side, x in (("left", 1.8), ("middle", 2.0), ("right", 3.2))}
    assert walls["left"][0] == walls["middle"][0] == "far" and walls["middle"][1] == pytest.approx(6.0)
    assert walls["right"][0] == "right"
    said = rc4_background.goes_on({"wide": 0.3, "walls": walls})
    assert "at the left" in said and "or the right" not in said and "6 m" in said
    assert rc4_background.goes_on({"wide": 0.3, "walls": {"right": walls["right"]}}) == ""
    assert rc4_background.goes_on({"wide": 0.01, "walls": walls}) == ""


# --- which face of a thing a doorway lets show (shot 3-1, 2026-12-20) -----------------------------------------------------


def flat(thing_wall="E", box=(3.0, 0.9, 3.6, 2.5), depth=4.6):
    """A room behind a door in its south wall at x 2.2 to 3.1, with one tall fitting; the camera stands in the hall before it."""
    size = {"w": 1.6, "d": 0.6, "h": 2.2}
    return {"schema": "rc4.world.v1", "madeBy": wm.PLANNED, "rooms": [
        {"roomId": WARD, "label": "ward", "polygon": [[0, 0], [3.6, 0], [3.6, depth], [0, depth]], "kind": "indoor"}],
        "objects": [{"objectId": "cupboards", "label": "cupboards", "category": "furniture", "room": WARD, "box": list(box), "size": size,
                     "wall": thing_wall, "base": 0.0}]}


OPENING = {"openingId": "ward", "span": [[2.2, 0.0], [3.1, 0.0]]}


def looking(x, y, yaw):
    return {"camera": {"x": x, "y": y, "z": 1.5, "yaw": yaw, "pitch": 0.0, "hfov": 60.0}, "aspect": 16 / 9}


def test_a_fitting_whose_front_the_doorway_hides_shows_only_its_plain_end():
    record = flat()
    (thing,) = record["objects"]
    said = rc4_background.front_through(record, looking(1.0, -1.3, 55.0), thing, OPENING)
    assert said and "only its plain end shows" in said and "to the left" in said
    # nearer the doorway some of its front is looked at through it, so nothing is taken from it
    assert rc4_background.front_through(record, looking(2.3, -1.5, 19.0), {**thing, "box": [3.0, 0.2, 3.6, 2.5]}, OPENING) is None
    # a low thing, or one that stands free, has no front to speak of
    assert rc4_background.front_through(record, looking(1.0, -1.3, 55.0), {**thing, "wall": None}, OPENING) is None


def test_a_near_wall_behind_the_doorway_is_said_to_end_the_look_and_the_check_refuses_a_deep_room(monkeypatch):
    record = place()
    plan = planned(monkeypatch, record, SHOTS, "A")
    gap = {"label": "ward door", "room": WARD, "roomLabel": "the ward", "inView": True, "wide": 0.3, "people": [], "deep": 1.6, "things": [],
           "walls": {"left": ("right", 3.4), "right": ("right", 3.0)}, "state": "open", "openingId": "ward"}
    assert "about 1.6 m" in rc4_background.goes_on(gap) and "is wide" not in rc4_background.goes_on(gap)
    assert not rc4_background.shallow({**gap, "deep": 4.0}) and not rc4_background.shallow({**gap, "deep": None})
    deep = [q for q in rc4_background.questions(record, {**plan, "gaps": [gap]}) if "go on deep behind it" in q["question"]]
    assert len(deep) == 1 and deep[0]["expect"] == "no" and deep[0]["severity"] == "hard"
    for silent in ({**gap, "deep": 4.0}, {**gap, "people": ["Ida"]}, {**gap, "inView": False}, {**gap, "wide": 0.02}):
        assert not [q for q in rc4_background.questions(record, {**plan, "gaps": [silent]}) if "go on deep" in q["question"]]


@pytest.mark.asyncio
async def test_the_picture_of_a_thing_whose_plain_end_shows_gives_only_its_colour(monkeypatch):
    import io

    from PIL import Image

    drawn = io.BytesIO()
    Image.new("RGB", (20, 20), "white").save(drawn, format="PNG")

    async def download(url):
        return drawn.getvalue()

    record = place()
    planned_shot = planned(monkeypatch, record, SHOTS, "A")
    record = {**record, "pictures": [
        {"pictureId": "P", "room": WARD, "imageRef": "https://cdn/p.png", "imageKey": "p.png", "size": [20, 20]}]}
    crop = {"pictureId": "P", "id": "cupboards", "label": "cupboards", "box": [0, 0, 10, 10]}

    async def label(things):
        plan = {**planned_shot, "references": {"whole": None, "crops": [crop]}, "gaps": [{"things": things}]}
        refs, _ = await service._references(record, plan, [], download, 16 / 9, False)
        return refs[0]["name"]

    assert "only its plain end shows" in await label([{"id": "cupboards", "endOnly": True}])
    assert "cut from the approved room picture" in await label([{"id": "cupboards"}])

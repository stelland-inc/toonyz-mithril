"""Paid clip test 6D, 2026-12-29: the last picture of a clip had its door turn on a line in the middle of the doorway, and passed the one
question about everything; and it could not follow a camera that slides. Invented words only. Offline, $0."""

from __future__ import annotations

import pytest

from app.core import rc4_end_picture as ep
from tests.test_rc4_clip_story import INSIDE, OUTSIDE, _does, _place, doc, shot

NOBODY = {"people": [], "items": []}


@pytest.mark.parametrize("words,ends", [
    ("", "stays"), ("고정.", "stays"), ("카메라 고정.", "stays"), ("Locked-off static camera.", "stays"), ("Straight down from above. Doesn't move.", "stays"),
    ("바로 위에서 내려다보는 고정 구도다.", "stays"), ("카메라는 바닥에 고정하고 초점만 먼 곳에서 가까운 곳으로 이동한다.", "stays"),
    ("Static camera with a deliberate rack focus from Ada to Bo.", "stays"), ("움직임 없이 두 사람을 지켜본다.", "stays"),
    ("고정. 도윤이 다가오면 초점만 따라온다.", "stays"), ("고정된 채 문틈으로 파고드는 발을 담는다.", "stays"),  # what a person does
    ("미라의 얼굴로 천천히 다가간다.", "closer"), ("두 사람을 향해 천천히 밀고 들어간다.", "closer"), ("미라의 눈으로 서서히 파고든다.", "closer"),
    ("Slow, steady push-in toward Ada's face.", "closer"), ("맞잡은 손으로 천천히 푸시 인.", "closer"), ("고정. 손이 멈출 때 아주 조금 다가간다.", "closer"),
    ("더미 모서리를 돌아 오른쪽으로 부드럽게 수평 이동해 앉은 사람을 드러낸 뒤 멈춘다.", "elsewhere"), ("왼쪽으로 빠르게 패닝한다.", "elsewhere"),
    ("고정된 상태에서 모니터 방향으로 미세하게 팬한다.", "elsewhere"), ("천천히 뒤로 물러난다.", "elsewhere"), ("아래로 자연스럽게 틸트한다.", "elsewhere"),
    ("미라가 고개를 들 때까지 고정했다가, 카메라를 천천히 위로 기울여 벽을 담는다.", "elsewhere"),
    ("Starts locked on Ada, then pans smoothly left as her head turns.", "elsewhere"), ("Static, then rises with her as she gets up.", "elsewhere"),
    ("Smooth lateral track right at eye level.", "elsewhere"), ("Quick handheld follow shifting left with her fall.", "elsewhere"),
    ("The camera slides left.", "elsewhere"), ("Widens to show the whole room.", "elsewhere"), ("카메라를 문 쪽으로 돌린다.", "elsewhere"),
    ("고정으로 시작해 왼쪽으로 돌린다.", "elsewhere"), ("손에서 얼굴로 올려다본다.", "elsewhere"), ("Locked at eye level, slides left with Ada.", "elsewhere"),
    ("The lens wanders wherever it likes.", "elsewhere"),  # words nobody thought of: no last picture, never a clip held for good
    ("카메라는 가만히 있고 미라가 천천히 다가온다.", "stays"), ("움직이지 않는다. 도윤이 다가온다.", "stays"), ("Unmoving camera; Ada moves closer to Bo.", "stays"),
    ("Static, no push-in.", "stays"), ("팬 없이 고정.", "stays"), ("미라에게 다가선다.", "closer"),
    ("흔들림 없이 미라와 나란히 간다.", "elsewhere"), ("No zoom; the camera sails over the wall.", "elsewhere"), ("팬 없이 뒤로 당겨진다.", "elsewhere"),
    ("Stays with Ada as she runs to the gate.", "elsewhere"), ("미라의 얼굴에 고정된 채 그녀와 함께 걷는다.", "elsewhere"),
    ("고정되어 있던 카메라가 문을 향한다.", "elsewhere"), ("Static, later opening up to the whole hall.", "elsewhere"),
    ("Pushes in on Ada and rises.", "elsewhere"), ("창문을 통과하며 방 안으로 파고든다.", "elsewhere"),
    ("고정한 채 두 사람의 대화를 담는다.", "stays"), ("The camera does not move.", "stays"),
    ("Pushes in on Ada, then pulls back.", "elsewhere"), ("미라를 따라 옆으로 이동하며 얼굴로 다가간다.", "elsewhere")])
def test_where_a_camera_ends_is_read_from_its_approved_words(words, ends):
    assert ep.camera_ends(words) == ends
    d = doc(shot(camera_movement=words))
    assert ep.camera_leaves(d, "SH1", True) is (ends == "elsewhere") and ep.camera_leaves(d, "SH1", False) is (ends != "stays")
    assert ep.moves_nearer(d, "SH1") == (words if ends == "closer" else None)


def test_no_shot_moves_no_camera():
    assert ep.camera_leaves(None, "SH1", False) is False and ep.moves_nearer(None, "SH1") is None


def _doors(event=None, *, door="closed", record=None, camera=INSIDE):
    d = doc(shot(entry="She waits.", exit_state="She stands by the door."), door=door, shots=("SH1",))
    scene = next(iter(d["sceneGraphs"].values()))["graph"]["scene"]
    oid = scene["entry"]["openings"][0]["opening_id"]
    scene["shots"][0]["events"] = [{**event, "target": oid}] if event else []
    if record:
        record["openings"][0]["openingId"] = oid
    return d, ep.doors_at_end(d, "SH1", record, camera)


def _asked(d, places, **kw):
    return {q["kind"]: q for q in ep.questions(d, "SH1", NOBODY, {}, [], places=places, **kw)}


@pytest.mark.parametrize("camera,edge,other,comes", [
    (INSIDE, "left", "right", "comes out into this room, on the camera's side of the wall, its free edge nearer to the camera and drawn taller"),
    (OUTSIDE, "right", "left", "goes back into the space beyond the doorway, on the far side of the wall, its free edge farther off and drawn shorter")])
def test_a_door_that_opened_is_told_how_it_stands_and_asked_one_fact_at_a_time(camera, edge, other, comes):
    d, places = _doors(_does("open"), record=_place(), camera=camera)
    (door,) = places
    assert (door["edge"], door["other"], door["moved"], door["state"]) == (edge, other, True, "open")
    told = ep.open_prompt(d, "SH1", places)
    assert f"hangs on the {edge} post of its doorway" in told and comes in told and "never beside the post it hangs on" in told
    asked = _asked(d, places)
    assert list(asked) == ["end_ending", "end_place", "end_doorway", "end_leaves", "end_hinge", "end_handle"]
    # asked for the fault: who only agrees with the question sends the picture back, and never lets a wrong door through
    assert all(asked[k]["expect"] == "no" and asked[k]["severity"] == "hard" and "unsure if" in asked[k]["question"]
               for k in ("end_doorway", "end_leaves", "end_hinge", "end_handle"))
    assert f"at the {edge} post" in asked["end_hinge"]["question"] and f"at the {other} post?" in asked["end_hinge"]["question"]


def test_a_door_at_rest_is_held_against_the_first_picture_and_a_shut_one_only_for_its_doorway():
    d, places = _doors(door="open", record=_place())
    assert list(_asked(d, places))[2:] == ["end_doorway", "end_leaf"] and ep.stands(places[0], places) is None
    d, places = _doors(record=_place())
    assert list(_asked(d, places))[2:] == ["end_doorway"] and ep.stands(places[0], places) is None
    d, places = _doors(_does("close"), door="open", record=_place())
    assert list(_asked(d, places))[2:] == ["end_doorway", "end_leaves"] and ep.stands(places[0], places) is None


def test_a_sliding_door_has_no_hinge_to_ask_about():
    d, places = _doors(_does("open"), record=_place(look="sliding glass door"))
    told = ep.stands(places[0], places)
    assert places[0]["edge"] is None and list(_asked(d, places))[2:] == ["end_doorway", "end_slides"]
    assert "It slides" in told and "hangs on" not in told and "handle" not in told


def test_a_door_that_moves_is_asked_about_though_the_planned_camera_looks_past_it():
    """The shot of test 6D: its words and its picture had the door in the middle, its planned camera beside it."""
    aside = {**INSIDE, "x": 4.6, "y": 0.8, "yaw": 315.0, "hfov": 50.0}
    d, places = _doors(_does("open"), record=_place(), camera=aside)
    assert [(p["edge"], p["where"], p["way"]) for p in places] == [("left", None, None)]
    told = ep.stands(places[0], places)
    assert "seen from here it" not in told and "nearer" not in told  # how its leaf stretches is not known then
    assert "only if the first picture shows this doorway" in told
    assert _doors(record=_place(), camera=aside)[1] == []  # one at rest that is not in the picture
    assert _doors(_does("open"), record=_place(), camera={**INSIDE, "yaw": 0.0})[1] == []  # behind the camera


def test_two_doors_are_told_apart_by_where_they_are():
    record = _place()
    d, places = _doors(_does("open"), record=record)
    two = [{**places[0], "where": "left"}, {**places[0], "where": "right", "moved": False}]
    kinds = [q["question"] for q in ep.questions(d, "SH1", NOBODY, {}, [], places=two)]
    assert any("(left in the picture)" in q for q in kinds) and any("(right in the picture)" in q for q in kinds)
    assert "in the picture)" not in " ".join(q["question"] for q in ep.questions(d, "SH1", NOBODY, {}, [], places=places)).replace("out of the picture)", "")


def test_a_picture_cut_closer_is_not_asked_how_wide_the_doorway_is():
    d, places = _doors(_does("open"), record=_place())
    assert "end_doorway" not in _asked(d, places, closer=True) and "end_hinge" in _asked(d, places, closer=True)


def test_a_door_in_no_approved_place_is_asked_what_is_true_of_every_door():
    """Many stories have no floor plan: none of the 88 stored shots with a door that moves was asked more than the one question of test 6D."""
    d, places = _doors(_does("open"))
    assert places == ep.doors_at_end(d, "SH1", _place(), None)  # a place without the camera it is seen by
    assert [(p["kind"], p["edge"], p["where"], p["moved"], p["wasShut"], p["state"]) for p in places] == [("hinged", None, None, True, True, "open")]
    assert list(_asked(d, places))[2:] == ["end_doorway", "end_leaves", "end_hinge", "end_handle"]
    told = ep.open_prompt(d, "SH1", places)
    assert "one of the two upright posts" in told and "never on a line inside the opening" in told and "only if the first picture shows this doorway" in told
    assert "None" not in told + "".join(q["question"] + q["correction"] for q in _asked(d, places).values())
    d, places = _doors(_does("open"), door="ajar")
    assert list(_asked(d, places))[2:] == ["end_doorway", "end_leaves", "end_leaf"] and ep.stands(places[0], places) is None
    d, places = _doors({**_does("close"), "to": "closed"}, door="open")
    assert [p["state"] for p in places] == ["closed"] and list(_asked(d, places))[2:] == ["end_doorway", "end_leaves"]


def test_a_door_nobody_says_the_making_of_is_not_faulted_for_sliding():
    """A plain "door" may be drawn as a sliding one: the first picture decides, and its open leaf is then no fault."""
    d, places = _doors(_does("open"))
    asked = _asked(d, places)
    assert all("if this door slides" in asked[k]["question"] for k in ("end_hinge", "end_handle"))
    assert "Where that is a door on hinges" in ep.stands(places[0], places)
    d, places = _doors(_does("open"), record=_place())  # a place that says where it hangs is sure of it
    assert not any("if this door slides" in q["question"] for k, q in _asked(d, places).items() if k != "end_leaves") and "Where that is" not in ep.stands(places[0], places)


def test_what_is_written_of_the_look_of_a_door_says_how_it_is_made(monkeypatch):
    d, _ = _doors(_does("open"))
    oid = next(iter(d["sceneGraphs"].values()))["graph"]["scene"]["entry"]["openings"][0]["opening_id"]
    monkeypatch.setattr(ep.rc3_state_review, "door_looks", lambda graph: {str(oid): "sliding glass door"})
    places = ep.doors_at_end(d, "SH1")
    assert places[0]["kind"] == "slides" and "slides" in ep.stands(places[0], places) and "end_slides" in _asked(d, places)


def test_a_stopped_door_of_no_approved_place_keeps_its_own_words(monkeypatch):
    d, _ = _doors(_does("open"))
    oid = next(iter(d["sceneGraphs"].values()))["graph"]["scene"]["entry"]["openings"][0]["opening_id"]
    monkeypatch.setattr(ep.rc4_clip_story, "stopped_doors", lambda *a: [str(oid)])
    places = ep.doors_at_end(d, "SH1")
    assert places[0]["held"] and ep.stands(places[0], places) is None


def test_a_door_of_the_approved_place_is_told_once():
    for camera in (INSIDE, {**INSIDE, "yaw": 0.0}):  # in the picture, and behind the camera
        assert len(_doors(_does("open"), record=_place(), camera=camera)[1]) == (camera is INSIDE)


def _two(first, second):
    """Two doors in no approved place, both opened in the shot."""
    d, _ = _doors(_does("open"))
    scene = next(iter(d["sceneGraphs"].values()))["graph"]["scene"]
    one = scene["geography"]["openings"][0]
    scene["geography"]["openings"] = [{**one, "description": first}, {**one, "opening_id": "O_2", "description": second}]
    scene["entry"]["openings"].append({**scene["entry"]["openings"][0], "opening_id": "O_2"})
    scene["shots"][0]["events"].append({**_does("open"), "target": "O_2", "event_id": "EV_2"})
    return ep.doors_at_end(d, "SH1")


def test_doors_no_name_tells_apart_and_what_is_no_door_are_left_out():
    assert [p["name"] for p in _two("Wooden door of the shed", "Iron gate of the yard")] == ["the wooden door", "Iron gate"]
    assert _two("Wooden door", "wooden door") == []
    # a name cut short is not one that fits the other door as well
    assert [p["name"] for p in _two("Door to the kitchen", "Iron door to the yard")] == ["Door to the kitchen", "Iron door"]
    assert [p["name"] for p in _two("Wooden door to the hall", "Old wooden door to the attic")][0] == "Wooden door to the hall"
    assert [p["name"] for p in _two("Tall sash window overlooking the yard", "Iron gate of the yard")] == ["Iron gate"]


def test_a_shot_no_door_moves_in_has_its_request_as_before():
    d, places = _doors()
    assert places == [] and ep.doors_at_end(d, "SH1", _place(), None) == [] and ep.doors_at_end(d, "SH1") == []
    kw = {"names": {}, "said": {}, "found": NOBODY, "beyond": {}, "doors": [], "look": None}
    assert ep.prompt(d, "SH1", **kw) == ep.prompt(d, "SH1", **kw, places=[])
    assert ep.questions(d, "SH1", NOBODY, {}, []) == ep.questions(d, "SH1", NOBODY, {}, [], places=[], closer=True)


def test_a_door_somebody_stops_keeps_its_own_words_and_the_others_get_theirs():
    d, places = _doors(_does("open"), record=_place())
    both = [{**places[0], "held": True}, {**places[0], "name": "Barn door"}]
    told = ep.prompt(d, "SH1", names={}, said={}, found=NOBODY, beyond={}, doors=[], look=None, places=both)
    assert "Ward Door" not in told and "Barn door" in told and "already stands open in the picture to edit" in told
    assert "Ward Door" not in ep.open_prompt(d, "SH1", both) and [p["name"] for p in ep.opened(both)] == ["Barn door"]


def test_a_door_that_stood_open_already_is_held_against_the_first_picture_that_shows_its_hinges():
    d, places = _doors(_does("open"), door="ajar", record=_place())
    assert places[0]["moved"] and not places[0]["wasShut"] and ep.stands(places[0], places) is None
    assert list(_asked(d, places))[2:] == ["end_doorway", "end_leaves", "end_leaf"]


@pytest.mark.parametrize("look", ["double sliding doors", "saloon doors", "heavy curtain", "garage door", "trapdoor", "tent flap", "Vinyl curtain door", "비닐 커튼 문"])
def test_what_is_not_one_leaf_on_one_post_is_not_told_or_asked_as_such(look):
    d, places = _doors(_does("open"), record=_place(look=look))
    assert places[0]["edge"] is None and ep.stands(places[0], places) is None and list(_asked(d, places))[2:] == ["end_doorway"]


def test_which_way_a_leaf_stands_is_said_only_where_it_is_known():
    """A place that does not say which way its door opens, a camera in a third room, and one that sees the leaf from the side."""
    record = _place()
    del record["openings"][0]["swingInto"]
    d, places = _doors(_does("open"), record=record)
    if places:  # (its hinges are still known: only the side is not)
        assert places[0]["into"] is None and places[0]["depth"] is None
        assert "From that post it" not in (ep.stands(places[0], places) or "")
    d, places = _doors(_does("open"), record=_place(), camera={**INSIDE, "room": "attic"})
    assert all(p["into"] is None and p["depth"] is None for p in places)
    d, places = _doors(_does("open"), record=_place(), camera={**INSIDE, "x": 4.8, "y": 0.9, "yaw": 262.0})
    told = [ep.stands(p, places) for p in places]
    assert places and all("nearer to the camera" not in t for t in told) and all("on the camera's side of the wall" in t for t in told)

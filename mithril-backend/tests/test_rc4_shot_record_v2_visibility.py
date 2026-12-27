"""Shot record v2: whether somebody is seen through a doorway, as one of four explicit answers (the owner's review of
2026-12-22, and the independent review of builder 2.3.0). Every scene goes through the full builder with the real walk: two
zones that staging describes, one door between them; some add a door or a room. Invented stories and sentences only, offline
and $0.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from app.core import rc3_handoff_carry, rc3_state_v2
from app.core import rc3_scene_graph as sg
from app.core import rc4_doorway_path as path
from app.core import rc4_doorway_words as words
from app.core import rc4_shot_record_v2 as v2
from scripts import shot_record_v2_owner_check as owner
from tests.rc4_e1_support import ev, graph, scene_input, shot
from tests.test_rc4_shot_record import BOTH, JUN, MINA, SAID, named, told

ALL = v2.Readers(agree=True, place_plan=True, first_frame=True, story_in_clips=True, shot_spec=True, handoff=True,
                 consistency=True, performance=True, scene_graph=True, hidden_face_rules=True, identity=True)
AS_STAGED = v2.Readers(**{**ALL.as_dict(), "agree": False})  # the scene is not made to follow the words
WORLD = v2.Readers(**{**ALL.as_dict(), "world_model": True})
ENTRY, HALL, DOOR = "zone_entry", "zone_hallway", "steel front door"
BED, LIVING = "zone_bedroom", "zone_living"
IN_THE_HALL = "복도에 카메라를 세워 둔다."
IN_THE_FLAT = "현관 안쪽에 카메라를 세워 둔다."
FACING = "문이 열려 있고 미나는 준호에게 손을 흔든다."


@pytest.fixture(autouse=True)
def readers(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})  # registered for these tests only
    rc3_state_v2.register_readers()


def scene(entry=FACING, camera_words="", *, door="open", events=(), in_frame=BOTH, assets=("BG:L_HALL",), mina=ENTRY,
          jun=HALL, stand=None, more=(), zones=None, between=(ENTRY, HALL)):
    """Mina inside her flat, Jun in the corridor outside it; ``door``: what staging has it at the start of the shot;
    ``more``: further doors, ``(id, zone, zone, name, state)``; ``zones``: more zones, by ID; ``stand``: the zone the owner put the camera in."""
    g = graph("S1", [named(MINA, mina, "Mina"), named(JUN, jun, "Jun")], [shot("SH1", list(events), in_frame=in_frame)],
              openings=[*([{"opening_id": "door_front", "state": door}] if door else []), *({"opening_id": m[0], "state": m[4]} for m in more)],
              zones={ENTRY: "Tiled entryway inside Mina's flat, just inside the front door",
                     HALL: "Building corridor outside Mina's front door", **({BED: "Small bedroom", LIVING: "Living room"} if more else {}),
                     **(zones or {})})
    g["scene"]["geography"]["openings"] = [
        {"opening_id": "door_front", "between": list(between) if isinstance(between, tuple) else between, "description": DOOR},
        *({"opening_id": m[0], "between": [m[1], m[2]], "description": m[3]} for m in more)]
    walked = rc3_state_v2.evaluate_episode([scene_input(g, "S1", release="all", with_room=False, with_beats=False)])
    return {"direction": {"shots": [told("SH1", entry=entry, composition="투샷.", camera_movement=camera_words, assets=assets)]},
            "sceneGraphs": {"S1": rc3_state_v2.scene_record(g, walked["scenes"][0])}, "assets": [],
            "sceneGraphDigest": "d1", "directionDigest": "d1",
            **({"viewpoints": {"SH1": {"stand": stand}}} if stand else {})}


def build(doc, readers=ALL, **extra):
    return v2.build(v2.Inputs(direction=doc, readers=readers, said_names=SAID, **extra))


def seen(record):
    """``{who: (status, reason)}``, and that the three fields agree with each other."""
    people = record["shots"]["SH1"]["state"]["visibility"]
    return {who: (v2.opening_status(p), (p["throughOpeningUnresolved"] or {}).get("reason")) for who, p in people.items()}


def why(record, who):
    return record["shots"]["SH1"]["state"]["visibility"][who]["throughOpeningUnresolved"]


YES, NO, ASKED_NOBODY = (v2.THROUGH, None), (v2.NOT_THROUGH, None), (v2.NOT_ASKED, None)


# --- the four answers --------------------------------------------------------------------------------------------------


def test_through_and_not_through_follow_the_camera_s_side():
    outside = build(scene(camera_words=IN_THE_HALL))
    assert outside["shots"]["SH1"]["state"]["camera"]["stand"] == HALL
    assert seen(outside) == {MINA: YES, JUN: NO}
    assert outside["shots"]["SH1"]["state"]["visibility"][MINA]["throughOpening"] == DOOR
    inside = build(scene(camera_words=IN_THE_FLAT))
    assert inside["shots"]["SH1"]["state"]["camera"]["stand"] == ENTRY and seen(inside) == {MINA: NO, JUN: YES}
    for record in (outside, inside):  # nothing open: complete, no limit, nothing for a person
        assert record["built"] is True and record["complete"] is True and "unresolved_visibility" not in record["limits"]
        assert record["visibility"] == {"through": 1, "not_through": 1, "unresolved": 0, "not_asked": 0}
        assert record["counts"][v2.HUMAN] == 0


def test_without_a_camera_side_it_is_unresolved_and_the_record_says_so_everywhere():
    record = build(scene())
    assert record["shots"]["SH1"]["state"]["camera"]["stand"] is None
    assert seen(record) == dict.fromkeys((MINA, JUN), (v2.UNRESOLVED, "no_camera_zone"))
    assert why(record, MINA) == {"reason": "no_camera_zone", "doors": [DOOR]}
    assert record["shots"]["SH1"]["state"]["visibility"][MINA]["throughOpening"] is None
    assert record["built"] is True and record["complete"] is False
    assert "unresolved_visibility" in record["limits"]
    assert record["visibility"] == {"through": 0, "not_through": 0, "unresolved": 2, "not_asked": 0}
    rows = [c for c in record["conflicts"] if c["kind"] == "through_opening"]
    assert [(c["shotId"], c["class"], c["who"], c["reason"], c["doors"]) for c in rows] == [
        ("SH1", v2.HUMAN, who, "no_camera_zone", [DOOR]) for who in (MINA, JUN)]
    assert {c["note"] for c in rows} == {"whether they are seen through the doorway is open: neither yes nor no"}
    assert record["counts"][v2.HUMAN] == 2


def test_a_shot_that_shows_no_zone_beyond_a_door_asks_nothing():
    record = build(scene("미나가 혼자 서 있다.", door="closed", in_frame=BOTH[:1]))
    assert seen(record)[MINA] == ASKED_NOBODY
    assert record["visibility"]["not_asked"] == len(seen(record)) and record["complete"] is True


def test_somebody_out_of_the_frame_is_not_seen_through_the_door():
    record = build(scene("준호가 서 있다.", in_frame=BOTH[1:]))
    people = record["shots"]["SH1"]["state"]["visibility"]
    assert people[MINA]["frame"] == v2.OUT and seen(record)[MINA] == NO
    assert seen(record)[JUN] == (v2.UNRESOLVED, "no_camera_zone")  # in it, with no camera side


@pytest.mark.parametrize("door,jun", [("open", YES), ("closed", NO)])
def test_somebody_only_partly_in_the_frame_is_in_the_picture_too(monkeypatch, door, jun):
    real = rc3_handoff_carry.facts_for_shot

    def facts(doc, shot_id, **kw):
        out = copy.deepcopy(real(doc, shot_id, **kw))
        start = ((out or {}).get("shotFacts") or {}).get("start_frame")
        if start:
            start["partly_in_frame"] = [{"ref": JUN, "shown_as": "a shoulder"}]
            for where in ("in_frame", "not_in_frame"):
                start[where] = [p for p in start.get(where) or [] if p["ref"] != JUN]
        return out

    monkeypatch.setattr(rc3_handoff_carry, "facts_for_shot", facts)
    record = build(scene("미나가 웃는다.", door=door, stand=ENTRY))
    assert record["shots"]["SH1"]["state"]["visibility"][JUN]["frame"] == v2.PARTLY
    assert seen(record) == {MINA: NO, JUN: jun}


# --- the words and staging disagree about the door at the start ----------------------------------------------------------


OPENS = [ev("open", MINA, target="door_front")]
PUSHES = "미나가 현관문을 밀어 열며 준호를 본다."


def test_a_door_the_words_open_as_the_shot_starts_leaves_it_unresolved():
    record = build(scene(PUSHES, door="closed", events=OPENS), AS_STAGED)
    door = record["shots"]["SH1"]["state"]["space"]["doors"][0]
    assert (door["start"]["state"], door["end"]["state"]) == ("closed", "open")  # staging: opened during the shot
    assert seen(record) == dict.fromkeys((MINA, JUN), (v2.UNRESOLVED, "door_state_source_disagreement"))
    assert why(record, JUN) == {"reason": "door_state_source_disagreement", "doors": [DOOR],
                                "sources": {"staging": "closed", "direction": "open"}}
    assert record["complete"] is False


def test_the_door_s_state_matters_only_to_somebody_across_it():
    record = build(scene(PUSHES, door="closed", events=OPENS, stand=HALL), AS_STAGED)
    assert seen(record) == {MINA: (v2.UNRESOLVED, "door_state_source_disagreement"), JUN: NO}


def test_the_agreement_does_not_settle_the_door_for_the_owner():
    """With ``rc4_shot_agreement`` on, both requests get the words' open door; staging has it closed. Neither wins: the
    answer is the same as with the switch off."""
    record = build(scene(PUSHES, IN_THE_HALL, door="closed", events=OPENS))
    assert record["shots"]["SH1"]["state"]["space"]["doors"][0]["start"]["state"] == "open"  # what the requests get
    assert seen(record) == {MINA: (v2.UNRESOLVED, "door_state_source_disagreement"), JUN: NO}
    assert why(record, MINA) == {"reason": "door_state_source_disagreement", "doors": [DOOR],
                                 "sources": {"staging": "closed", "direction": "open"}}
    assert record["complete"] is False
    assert [c["class"] for c in record["conflicts"] if c["kind"] == "door_at_start"] == [v2.DERIVED]


def test_a_door_closed_at_the_start_in_both_sources_shows_nobody_even_if_it_opens_later():
    assert seen(build(scene("닫힌 문 앞에 미나가 있고 준호는 복도에 있다.", door="closed", events=OPENS))) == {MINA: NO, JUN: NO}
    assert seen(build(scene("미나와 준호가 손을 흔든다.", door="closed", events=OPENS))) == {MINA: NO, JUN: NO}  # words silent


def test_a_door_the_words_have_shut_and_staging_open_is_unresolved_too():
    record = build(scene("미나가 닫힌 문 앞에서 준호를 부른다.", IN_THE_HALL))
    assert seen(record) == {MINA: (v2.UNRESOLVED, "door_state_source_disagreement"), JUN: NO}
    assert why(record, MINA)["sources"] == {"staging": "open", "direction": "closed"}


@pytest.mark.parametrize("entry,door", [
    ("닫힌 문을 열며 미나가 준호를 부른다.", "closed"), ("The closed door opens as Mina calls Jun.", "closed"),
    ("닫힌 문을 열며 미나가 준호를 부른다.", "open"),
    ("열린 문 너머 미나의 입이 굳게 닫혀 있다.", "closed"), ("The doors are open. Mina waves at Jun.", "closed")])
def test_words_with_another_state_beside_the_door_s_do_not_silence_the_difference(entry, door):
    """Both states said, closed lips, several doors: whatever of it staging does not have is a question."""
    record = build(scene(entry, door=door, stand=HALL), AS_STAGED)
    assert seen(record)[MINA] == (v2.UNRESOLVED, "door_state_source_disagreement")


@pytest.mark.parametrize("entry,door,mina", [
    ("미나가 입을 굳게 다물고 있고, 그 입이 닫혀 있다.", "open", YES), ("닫힌 창문 앞에 미나가 있다.", "open", YES),
    ("문이 닫혀 있지 않다. 미나가 웃는다.", "open", YES), ("미나가 창문을 열고 준호를 부른다.", "closed", NO),
    ("미나가 문을 열려고 손을 뻗는다.", "closed", NO), ("문이 열려 있지 않다. 미나가 기다린다.", "closed", NO),
    ("Mina reaches out to open the door.", "closed", NO), ("욕실 문이 닫혀 있다. 미나가 웃는다.", "open", YES)])
def test_a_window_a_mouth_another_door_or_an_intention_is_no_difference(entry, door, mina):
    assert seen(build(scene(entry, door=door, stand=HALL), AS_STAGED)) == {MINA: mina, JUN: NO}


BATH = ("door_bath", ENTRY, BED, "white bathroom door")


@pytest.mark.parametrize("entry,front,bath", [
    ("활짝 열린 현관문 너머의 준호를 미나가 부른다.", "closed", "open"), ("닫힌 현관문 앞에서 미나가 준호를 부른다.", "open", "closed"),
    ("Mina calls Jun through the wide open steel front door.", "closed", "open")])
def test_the_door_the_words_name_is_judged_among_several(entry, front, bath):
    record = build(scene(entry, door=front, stand=HALL, more=[(*BATH, bath)]), AS_STAGED)
    assert seen(record) == {MINA: (v2.UNRESOLVED, "door_state_source_disagreement"), JUN: NO}
    assert why(record, MINA)["doors"] == [DOOR]
    another = build(scene("욕실 문이 활짝 열려 있다. 미나가 준호를 부른다.", door=front, stand=HALL, more=[(*BATH, bath)]), AS_STAGED)
    if front == "open":
        assert seen(another)[MINA] == YES  # the bathroom's door disputes nothing about the front one
    else:
        assert seen(another)[MINA] == NO  # she is beside that door, and the front one is closed in both sources


# --- a door the walk records no far side of -------------------------------------------------------------------------------


def test_words_that_open_a_door_staging_has_closed_are_asked_about_even_with_nobody_shown_outside():
    """Both stand inside and the camera in the corridor: the walk records no far side of a closed door, and the words
    open it. This said ``not_asked``."""
    record = build(scene("미나와 준호가 활짝 열린 현관문 안쪽에 서 있다.", door="closed", jun=ENTRY, stand=HALL), AS_STAGED)
    assert seen(record) == dict.fromkeys((MINA, JUN), (v2.UNRESOLVED, "door_state_source_disagreement"))
    closed = build(scene("닫힌 현관문 안쪽에 미나와 준호가 서 있다.", door="closed", jun=ENTRY, stand=HALL), AS_STAGED)
    assert seen(closed) == {MINA: NO, JUN: NO} and closed["complete"] is True


def bedroom(entry="열린 방문 너머 침실에 미나가 보이고, 준호는 거실에 있다.", state="open", **more):
    return scene(entry, mina=BED, jun=more.pop("jun", LIVING), more=[("door_bed", BED, LIVING, "bedroom door", state)], **more)


def test_a_door_inside_the_flat_is_answered_by_the_zones_on_its_two_sides():
    record = build(bedroom(stand=LIVING))
    assert seen(record) == {MINA: YES, JUN: NO}
    assert record["shots"]["SH1"]["state"]["visibility"][MINA]["throughOpening"] == "bedroom door"
    assert seen(build(bedroom("방문이 열려 있다. 미나는 침실에, 준호는 거실에 있다.", stand=BED))) == {MINA: NO, JUN: YES}
    assert seen(build(bedroom(stand=BED)))[MINA] == POSITION  # beyond the door, and in the camera's own room
    assert seen(build(bedroom("준호가 미나를 부른다.", stand=LIVING))) == {MINA: YES, JUN: NO}  # across it: asked without a word
    assert seen(build(bedroom("닫힌 방문 앞에 준호가 있다.", "closed", stand=LIVING))) == {MINA: NO, JUN: NO}


def test_a_door_inside_the_flat_has_the_same_open_questions():
    assert seen(build(bedroom())) == dict.fromkeys((MINA, JUN), (v2.UNRESOLVED, "no_camera_zone"))
    assert seen(build(bedroom(state="closed", stand=LIVING))) == {MINA: (v2.UNRESOLVED, "door_state_source_disagreement"), JUN: NO}
    on_it = build(bedroom("열린 방문 문턱에 선 미나가 웃고, 준호는 거실에 있다.", stand=LIVING))
    assert seen(on_it) == {MINA: (v2.UNRESOLVED, "position_source_disagreement"), JUN: NO}
    far = build(bedroom(stand=ENTRY))  # the entry is on neither side of the bedroom's door
    assert seen(far) == dict.fromkeys((MINA, JUN), (v2.UNRESOLVED, "far_side_not_recorded"))


def test_a_door_nobody_speaks_of_and_nobody_stands_across_is_not_asked_about():
    record = build(bedroom("준호와 미나가 침대에 앉아 있다.", jun=BED, stand=BED))
    assert seen(record) == {MINA: ASKED_NOBODY, JUN: ASKED_NOBODY}


@pytest.mark.parametrize("opening_id,name,asked", [
    ("door_bed", "white panel", True), ("o1", "wide doorway", True), ("o1", "garden gate", True), ("o1", "방문", True),
    ("o1", "출입구", True), ("gap", "a gap between two old pines", False), ("window_1", "창문", False), ("o1", "outdoor steps", False)])
def test_only_a_door_or_a_doorway_is_asked_about(opening_id, name, asked):
    """Staging calls a window or a gap between trees an opening too: nobody is seen through a doorway there."""
    assert words.is_doorway(opening_id, name) is asked
    doc = scene("미나가 준호를 부른다.", door="closed", mina=BED, jun=LIVING, more=[(opening_id, BED, LIVING, name, "open")], stand=LIVING)
    assert seen(build(doc))[MINA] == (YES if asked else NO)


# --- the way between the camera and somebody, door by door ---------------------------------------------------------------

ZONES = {z: {"description": z} for z in "abcd"}
A_B, B_C, C_D = ("ab", "a", "b"), ("bc", "b", "c"), ("cd", "c", "d")


def way(zone, camera, *doors, open_ways=(), **states):
    scene_ways = [path.Way(i, f"door {i}", a, b, True) for i, a, b in doors] + [path.Way(i, i, a, b, False) for i, a, b in open_ways]
    return path.seen_through(zone, camera, ZONES, scene_ways, states)


def question(reason, *doors):
    return None, {"reason": reason, "doors": [f"door {d}" for d in doors]}


def test_one_open_door_on_the_only_way_is_seen_through():
    assert way("a", "b", A_B, ab="open") == ("ab", None) == way("b", "a", A_B, ab="ajar")
    assert way("a", "c", A_B, open_ways=[B_C], ab="open") == ("ab", None)  # past an archway, then the door
    assert way("a", "b", open_ways=[A_B]) == (None, None)  # an archway is no door
    assert way("a", "a", A_B, ab="open") == (None, None)


def test_a_closed_door_anywhere_on_the_only_way_shows_nobody():
    assert way("a", "b", A_B, ab="closed") == (None, None)
    assert way("a", "c", A_B, B_C, ab="open", bc="closed") == way("a", "c", A_B, B_C, ab="closed", bc="open") == (None, None)
    assert way("a", None, A_B, ab="closed") == way(None, "a", A_B, ab="closed") == (None, None)  # wherever they are


def test_two_doors_or_two_ways_choose_neither():
    assert way("a", "c", A_B, B_C, ab="open", bc="open") == question("several_doors", "ab", "bc")
    twice = ("ab2", "b", "a")
    assert way("a", "b", A_B, twice, ab="open", ab2="open") == question("several_doors", "ab", "ab2")
    assert way("a", "b", A_B, twice, ab="open", ab2="closed") == ("ab", None)
    assert way("a", "b", A_B, open_ways=[("gap", "a", "b")], ab="open") == question("several_doors", "ab")  # past it, or through


def test_zones_joined_in_too_many_ways_are_told_quickly():
    zones = [f"z{i}" for i in range(14)]
    every = [path.Way(f"{a}{b}", "door", a, b, True) for a in zones for b in zones if a < b]
    states = {w.id: "open" for w in every}
    assert path.seen_through("z0", "z9", dict.fromkeys(zones), every, states) == (None, {"reason": "several_doors", "doors": ["door"]})
    assert path.seen_through("z0", "z9", dict.fromkeys(zones), every, {**dict.fromkeys(states, "closed"), "z0z9": "open"}) == ("z0z9", None)


def test_what_staging_does_not_record_is_said():
    assert way("a", "b", A_B) == question("door_state_unknown", "ab")
    assert way("a", None, A_B, ab="open") == way("a", "z", A_B, ab="open") == question("no_camera_zone", "ab")
    assert way(None, "a", A_B, ab="open") == way("z", "a", A_B, ab="open") == way(["a"], "b", A_B, ab="open") == question("no_zone", "ab")
    assert way("d", "a", A_B, ab="open") == question("far_side_not_recorded", "ab")  # nothing joins them
    assert way("d", "a", A_B, C_D, ab="closed", cd="closed") == (None, None)


def test_the_ways_of_a_scene_are_its_openings_between_two_zones():
    openings = {"o1": {"between": ["a", "b"], "description": "Red door."}, "gap": {"between": ["b", "c"], "description": "a gap"},
                "window_1": {"between": ["a", "c"], "description": "창문"}, "door_9": {"between": ["c", "d"]},
                "gap_2": {"between": ["a"], "description": "a gap"}, "x3": "junk", "x4": {"between": ["a", "d"]}}
    assert path.ways(openings) == [path.Way("o1", "Red door", "a", "b", True), path.Way("gap", "a gap", "b", "c", False),
                                   path.Way("door_9", "door_9", "c", "d", True), path.Way("x4", "x4", "a", "d", True)]


@pytest.mark.parametrize("between,a,b", [
    (None, "?a door_1", "?b door_1"), ([], "?a door_1", "?b door_1"), ("ab", "?a door_1", "?b door_1"), (["a"], "a", "?b door_1"),
    (["a", None], "a", "?b door_1"), (["a", "a"], "a", "?b door_1"), (["a", "b", "c"], "?a door_1", "?b door_1"),
    ([["a"], "b"], "b", "?b door_1")])
def test_a_door_that_does_not_say_its_two_zones_is_kept_with_an_unknown_side(between, a, b):
    assert path.ways({"door_1": {"between": between, "description": "door"}}) == [path.Way("door_1", "door", a, b, True)]


@pytest.mark.parametrize("between", [None, [], ["zone_entry"], [ENTRY, None], [ENTRY, ENTRY], [ENTRY, HALL, BED], "zone_entry"])
def test_an_open_door_without_its_two_zones_answers_nothing(between):
    assert seen(build(scene("미나가 준호를 본다.", stand=ENTRY, between=between)))[JUN] == (v2.UNRESOLVED, "far_side_not_recorded")
    more = [("door_2", ENTRY, HALL, "back door", "closed")]
    assert seen(build(scene("미나가 준호를 본다.", stand=ENTRY, between=between, more=more)))[JUN] == (v2.UNRESOLVED, "far_side_not_recorded")  # the closed one is not the only way


def doorways(scene_ways, camera="a", said=(), threshold=(), places=(), people=(), **states):
    return path.Doorways(ways=scene_ways, zones=ZONES, camera=camera, states=states, staged={}, said=list(said),
                         threshold=list(threshold), places=list(places), widths={},
                         people={f"C_{i}": zone for i, zone in enumerate(people)})


def test_when_anybody_asks():
    door, gap = path.Way("d", "door", "a", "b", True), path.Way("g", "gap", "a", "b", False)
    said_open, said_closed = words.SaidDoor("open", None, frozenset()), words.SaidDoor("closed", None, frozenset())
    assert doorways([door], people="ab", d="closed").asked() and not doorways([door], people="aa", d="open").asked()
    assert not doorways([gap], people=["a", "b", None]).asked() and not doorways([], people=[None]).asked()
    assert doorways([door], camera=None, people="a", d="open").asked()
    assert not doorways([door], camera=None, people="a", d="closed").asked()
    assert doorways([door], people=["a", None], d="ajar").asked() and doorways([door], people=[None]).asked()  # no state: not a closed one
    assert doorways([], people="a", said=[said_open]).asked() and not doorways([], people="a", said=[said_closed]).asked()
    assert doorways([door], people="a", said=[said_closed], d="closed").asked()
    assert doorways([], people="a", threshold=[(frozenset({MINA}), frozenset())]).asked()
    outside = [(frozenset({"C_0"}), words.OUTSIDE)]
    assert doorways([door], people="a", places=outside, d="closed").asked()  # the words have them elsewhere
    assert not doorways([gap], people="a", places=outside).asked()
    assert not doorways([door], people="a", places=[(frozenset({"C_9"}), words.OUTSIDE)], d="closed").asked()


def test_a_door_elsewhere_says_nothing_of_a_way_without_one():
    assert way("a", "b", C_D, open_ways=[("gap", "a", "b")], cd="open") == (None, None)


def test_only_the_door_that_changes_the_answer_is_named():
    """One door between a and b, and further ones between c and d, all said open and staged closed."""
    said = [words.SaidDoor("open", None, frozenset())]

    def named(further):
        here = [path.Way("d0", "door 0", "a", "b", True), *(path.Way(f"d{i}", f"door {i}", "c", "d", True) for i in range(1, further + 1))]
        first = doorways(here, said=said, **{w.id: "closed" for w in here}).of(MINA, "b")[1]
        return [first["doors"], *(q["doors"] for q in first.get("also", []))]

    assert named(1) == named(3) == [["door 0"]]
    assert named(4) == [[f"door {i}"] for i in range(5)]  # too many to try: all of them


def test_a_door_without_a_state_is_unknown_and_not_in_dispute():
    said = [words.SaidDoor("closed", None, frozenset())]
    assert doorways([path.Way("d", "door", "a", "b", True)], said=said).of(MINA, "b") == (
        None, {"reason": "door_state_unknown", "doors": ["door"]})


def test_which_side_a_zone_is_on_by_its_description():
    zones = {"in": {"description": "Tiled entryway inside the flat"}, "out": {"description": "Building corridor"},
             "hint": {"description": "Small balcony"}, "none": {}}
    ways = doorways([path.Way("d", "door", "in", "out", True)])
    ways = path.Doorways(**{**{f: getattr(ways, f) for f in ways.__dataclass_fields__}, "zones": zones})
    assert [z for z in zones if ways._is(z, words.OUTSIDE, MINA)] == ["out", "hint"]
    assert [z for z in zones if ways._is(z, words.INSIDE, MINA)] == ["in"]  # one staging does not describe is neither


def test_somebody_without_a_point_in_the_plan_costs_the_others_nothing():
    for junk in ("junk", {}, {"x": 1}, {"x": 1, "y": None}):
        assert MINA in clear(*AT_BOTH, placed={JUN: junk, MINA: {"x": 0.02, "y": 1.0}})


def test_a_door_that_shares_its_name_is_not_looked_up_in_the_plan():
    twins = [*ONE_DOOR, path.Way("door_2", DOOR, BED, HALL, True)]
    plan = planned(*AT_BOTH)["plan_for"](None, None, None, None)
    found = path.widths(twins, {"door_front": "ajar", "door_2": "closed"}, SAID_HALF, [ajar()], place(), plan)
    assert found["door_front"]["seen"] == set()  # which of the two the row and the plan mean is not known
    two = path.widths(ONE_DOOR, {"door_front": "ajar"}, SAID_HALF, [ajar(), ajar()], place(), plan)
    assert two["door_front"]["seen"] == set()


def test_more_doors_in_dispute_than_can_be_tried_are_all_named():
    many = [path.Way(f"d{i}", f"door {i}", "a", "b", True) for i in range(5)]
    shut = {w.id: "closed" for w in many}
    said = [words.SaidDoor("open", None, frozenset())]
    _none, unresolved = doorways(many, said=said, **shut).of(MINA, "b")
    assert [unresolved["doors"], *(q["doors"] for q in unresolved["also"])] == [[w.name] for w in many]


# --- the independent review's scenes: more than one door, more than one zone --------------------------------------------

BATH_CLOSED = ("door_bath", ENTRY, BED, "white bathroom door", "closed")


def test_a_second_door_on_the_way_is_never_passed_over():
    shut = scene("미나가 준호를 본다.", mina=BED, stand=HALL, more=[BATH_CLOSED])
    assert seen(build(shut, AS_STAGED)) == {MINA: NO, JUN: NO} == seen(build(shut))
    both = scene("미나가 준호를 본다.", mina=BED, stand=HALL, more=[(*BATH_CLOSED[:4], "open")])
    assert seen(build(both)) == {MINA: (v2.UNRESOLVED, "several_doors"), JUN: NO}
    back = scene("미나가 준호를 본다.", mina=BED, stand=BED, more=[BATH_CLOSED])
    assert seen(build(back)) == {MINA: NO, JUN: NO}


@pytest.mark.parametrize("zones", [{"z_far": "Street outside the building"}, {"z_far": "Concrete stairwell landing"}, {"z_far": ""}])
def test_a_zone_no_opening_joins_is_on_no_known_side(zones):
    assert seen(build(scene("미나가 준호를 본다.", jun="z_far", stand=HALL, zones=zones))) == {
        MINA: YES, JUN: (v2.UNRESOLVED, "far_side_not_recorded")}
    assert seen(build(scene("미나가 준호를 본다.", stand="z_far", zones=zones))) == dict.fromkeys(
        (MINA, JUN), (v2.UNRESOLVED, "far_side_not_recorded"))


def test_two_doors_of_one_name_keep_their_own_states():
    def twins(first, second):
        return seen(build(scene("미나가 준호를 본다.", door="closed", jun=BED, stand=LIVING, more=[
            ("door_a", ENTRY, LIVING, "wooden door", first), ("door_b", LIVING, BED, "wooden door", second)])))

    assert twins("open", "closed") == {MINA: YES, JUN: NO} and twins("closed", "open") == {MINA: NO, JUN: YES}


def test_a_door_staging_gives_no_state_for_is_what_the_walk_says_closed():
    """The walk is the one authority on a door's state (``rc3_state_v2``: closed by default); nothing here reads past it."""
    assert seen(build(scene("미나가 준호를 본다.", door=None, stand=HALL))) == {MINA: NO, JUN: NO}
    assert seen(build(scene("열린 문 앞에서 미나가 준호를 본다.", door=None, stand=HALL), AS_STAGED))[MINA] == (
        v2.UNRESOLVED, "door_state_source_disagreement")


@pytest.mark.parametrize("entry,stand,who", [
    ("미나와 준호가 복도에 나란히 서 있다.", HALL, MINA), ("미나가 복도로 나와 웃는다.", HALL, MINA),
    ("Mina has stepped out into the corridor and stands beside Jun.", HALL, MINA),
    ("Both of them are inside the flat; Jun has already come in.", ENTRY, JUN), ("두 사람은 집 안에 있다.", ENTRY, JUN)])
def test_words_that_put_somebody_on_the_other_side_are_a_position_difference(entry, stand, who):
    record = build(scene(entry, stand=stand))
    assert seen(record) == {**dict.fromkeys((MINA, JUN), NO), who: (v2.UNRESOLVED, "position_source_disagreement")}
    assert why(record, who)["sources"]["direction"] == ("outside" if who == MINA else "inside")


@pytest.mark.parametrize("entry", [
    "미나가 복도 창문을 본다.", "안쪽에 선 미나가 복도에 있는 준호를 부른다.", "미나는 안쪽에 있고, 복도에 준호가 서 있다.",
    "복도 쪽에서 미나를 바라본 화면.", "Mina looks at the corridor window.", "Inside, Mina laughs. Jun waits outside.",
    "미나가 복도 쪽으로 손을 흔든다."])
def test_words_that_agree_or_only_look_there_are_no_position_difference(entry):
    assert seen(build(scene(entry, stand=HALL))) == {MINA: YES, JUN: NO}


def test_a_room_the_words_name_is_compared_only_where_staging_names_one():
    assert seen(build(bedroom("미나가 거실에서 웃고, 준호는 말이 없다.", stand=LIVING)))[MINA] == (v2.UNRESOLVED, "position_source_disagreement")
    assert seen(build(bedroom("미나가 부엌에서 웃고, 준호는 말이 없다.", stand=LIVING)))[MINA] == POSITION  # not the bedroom, wherever it is
    unnamed = scene("미나가 부엌에서 웃는다. 준호는 말이 없다.", stand=HALL)
    assert seen(build(unnamed)) == {MINA: YES, JUN: NO}  # staging says "entryway": no room there to differ from


def test_a_place_that_changes_nothing_is_no_question():
    assert seen(build(scene("미나와 준호가 복도에 나란히 서 있다.", door="closed", stand=HALL))) == {MINA: NO, JUN: NO}


def test_an_open_door_the_words_have_and_staging_does_not():
    gap = scene("활짝 열린 문 너머에 준호가 서 있다.", mina=BED, jun=LIVING, stand=BED, more=[("o1", BED, LIVING, "", "open")])
    assert seen(build(gap)) == {MINA: NO, JUN: YES}  # it has an ID and two zones: that may be it
    none = scene("활짝 열린 욕실 문 옆에 준호가 있다.", door="closed", mina=BED, jun=LIVING, stand=BED, more=[
        ("front_2", ENTRY, BED, "front door", "closed")])
    assert seen(build(none, AS_STAGED)) == {MINA: NO, JUN: (v2.UNRESOLVED, "far_side_not_recorded")}


POSITION, DOOR_STATE = (v2.UNRESOLVED, "position_source_disagreement"), (v2.UNRESOLVED, "door_state_source_disagreement")


@pytest.mark.parametrize("agree", [ALL, AS_STAGED])
@pytest.mark.parametrize("entry", [
    "열린 현관문 너머 복도에 준호가 서 있다. 미나는 안쪽에 있다.", "문이 열려 있고 준호가 복도에 서 있다. 미나는 안쪽에 있다.",
    "The front door is open and Jun stands in the corridor. Mina is inside."])
def test_a_place_and_a_door_that_differ_only_together_are_a_question(entry, agree):
    """Staging: both inside, the door closed. By the words alone Jun is seen through it."""
    record = build(scene(entry, door="closed", jun=ENTRY, stand=ENTRY), agree)
    assert seen(record)[JUN][0] == v2.UNRESOLVED and seen(record)[MINA] == NO
    row = record["shots"]["SH1"]["state"]["visibility"][JUN]["throughOpeningUnresolved"]
    assert {row["reason"], *(q["reason"] for q in row.get("also", []))} == {POSITION[1], DOOR_STATE[1]}


@pytest.mark.parametrize("entry", ["준호가 복도에 서 있다. 미나는 웃는다.", "Jun waits outside. Mina smiles.",
                                   "열린 문 너머에 준호가 서 있다. 미나가 그를 본다.", "Beyond the open door stands Jun. Mina looks at him.",
                                   "열린 문 사이로 준호가 보인다. 미나가 그를 본다."])
def test_somebody_the_words_alone_put_across_the_door_is_a_question(entry):
    """Staging has everybody and the camera in one zone: nothing there asks, the words do."""
    assert seen(build(scene(entry, jun=ENTRY, stand=ENTRY))) == {MINA: NO, JUN: POSITION}


def test_a_room_the_words_alone_put_somebody_in_is_a_question():
    record = build(scene("침실에 미나가 앉아 있다. 준호는 거실에 있다.", mina=LIVING, jun=LIVING, stand=LIVING,
                         more=[("door_bed", BED, LIVING, "bedroom door", "open")]))
    assert seen(record) == {MINA: POSITION, JUN: NO}


@pytest.mark.parametrize("entry", ["미나가 냉장고 문을 열고 있다. 준호는 거실에 있다.", "Mina opens the refrigerator door while Jun waits.",
                                   "The car door is open. Mina calls Jun.", "미나가 준호를 부른다."])
def test_a_thing_s_own_door_makes_no_doorway_of_an_archway(entry):
    arch = scene(entry, door="closed", mina=BED, jun=LIVING, stand=LIVING, more=[("arch", BED, LIVING, "wide open archway", "open")])
    assert seen(build(arch))[MINA][0] in (v2.NOT_THROUGH, v2.NOT_ASKED)


@pytest.mark.parametrize("entry", ["미나가 문을 연다. 준호가 서 있다.", "미나가 현관문을 활짝 젖힌 채 준호를 본다.",
                                   "미나가 문을 밀고 준호를 본다.", "문이 활짝 젖혀져 있고 미나가 준호를 본다.", "The door swings wide. Mina looks at Jun.",
                                   "With the front door flung wide, Mina looks at Jun."])
def test_a_plain_word_for_opening_is_read(entry):
    assert seen(build(scene(entry, door="closed", stand=HALL), AS_STAGED))[MINA] == DOOR_STATE


@pytest.mark.parametrize("entry", ["준호가 현관문을 두드린다. 미나가 웃는다.", "Jun knocks on the front door. Mina smiles."])
def test_somebody_who_knocks_has_a_closed_door_before_them(entry):
    assert seen(build(scene(entry, stand=HALL)))[MINA] == DOOR_STATE


@pytest.mark.parametrize("entry", [
    "복도에는 미나와 준호가 서 있다.", "문밖에는 미나와 준호가 서 있다.", "미나가 복도 한가운데 서 있다. 준호가 본다.",
    "미나가 복도까지 나와 준호를 본다.", "Mina is seen standing in the corridor beside Jun.",
    "A wide shot: Mina and Jun stand in the corridor.", "Mina stands in the hall. Jun waits.",
    "준호는 말없이 서 있고 복도에 미나가 나와 있다.", "준호는 웃고 문밖에 미나가 서 있다.",
    "복도. 미나와 준호가 마주 서 있다.", "Corridor, night. Mina and Jun face each other.", "미나가 거리로 나와 준호를 본다.",
    "미나가 계단에 앉아 있다. 준호가 본다.", "미나가 엘리베이터 앞에 서 있다. 준호가 본다.", "Mina leans against the corridor wall. Jun waits.",
    "Mina has come out onto the street and faces Jun.", "Mina stands by the elevator. Jun waits."])
def test_common_words_that_put_somebody_outside_are_read(entry):
    assert seen(build(scene(entry, stand=HALL)))[MINA] == POSITION


@pytest.mark.parametrize("entry", [
    "집 안에는 준호가 서 있다. 미나가 본다.", "현관 안에는 준호가 서 있다. 미나가 본다.", "준호가 집에 들어와 미나 앞에 선다.",
    "준호가 안으로 들어와 서 있다. 미나가 본다.", "준호가 현관에 앉아 신발을 벗는다. 미나가 본다.",
    "미나는 놀란 얼굴로 서 있고 집 안에 준호가 들어와 있다.", "준호가 카페 안에 앉아 있다. 미나가 본다.",
    "Jun has come into the cafe and stands next to Mina's table.", "Jun has come in and stands before Mina.", "Jun is seen inside the flat, facing Mina."])
def test_common_words_that_put_somebody_inside_are_read(entry):
    assert seen(build(scene(entry, stand=ENTRY)))[JUN] == POSITION


@pytest.mark.parametrize("entry", ["Mina and Jun sit together on the living room couch.", "미나가 거실 소파에 앉아 있다. 준호는 말이 없다.",
                                   "Mina lies on the living room floor. Jun waits.", "미나가 거실 안쪽에 서 있다. 준호가 본다.",
                                   "Mina stands inside the living room. Jun waits.", "Mina is on the balcony. Jun waits.", "Mina leans against the living room wall. Jun waits."])
def test_the_furniture_of_a_room_is_in_that_room(entry):
    assert seen(build(bedroom(entry, stand=LIVING)))[MINA] == POSITION


@pytest.mark.parametrize("entry", ["Mina holds the door open and looks up at Jun, who stands in the hallway.",
                                   "Jun raises an umbrella toward Mina, who stands barefoot in her entryway.",
                                   "Jun, standing in the corridor, watches Mina.", "From the corridor, Jun watches Mina.",
                                   "미나가 잠긴 목소리로 준호를 부른다.", "미나는 현관에 서 있고 복도에 준호가 서 있다.",
                                   "Jun waits in the corridor and Mina stands in the entryway.", "미나가 냉장고 앞에 서 있고 준호는 복도에 서 있다.", "미나가 준호를 본다. 복도에서 바라본 장면이다."])
def test_what_is_said_of_one_person_is_not_the_other_s(entry):
    assert seen(build(scene(entry, stand=HALL))) == {MINA: YES, JUN: NO}


@pytest.mark.parametrize("described,kind", [
    ("Living room next to the bedroom", "living room"), ("Living room that opens onto the bedroom", "living room"),
    ("Tiled entryway by the door to the corridor", "inside"), ("Just inside the bedroom", "bedroom"), ("Hospital room corridor", "outside"),
    ("School hallway outside the classroom", "outside"), ("Small balcony", "balcony"), ("Just outside the shop", None),
    ("Outside the meeting room", None), ("Area outside the hospital room", None), ("Stage", None),
    ("거실 옆 침실", "bedroom"), ("침실 밖 거실", "living room"), ("복도로 통하는 문 옆 현관", "inside"), ("침실, 거실 옆", "bedroom"),
    ("Corridor of the apartment floor", "outside"), ("Stairs in the apartment block", "outside"), ("Living room of the apartment", "living room"),
    ("Hallway of the classroom floor", "outside"), ("Open office around the meeting room", "office"), ("In front of the shop", "outside"), ("Front of the shop, by the road", "outside"),
    ("The far corner of the bedroom", "bedroom"), ("Bedroom side of the living room", "living room"),
    ("Kitchen end of the living room", "living room"), ("Classroom side of the hallway", "outside"), ("Back of the classroom", "classroom"), ("In the kitchen", "kitchen"),
    ("병실 복도", "outside"), ("거실과 침실 사이 복도", "outside"), ("아파트 복도.", "outside"), ("현관문 앞", None), ("침실 문 앞", None),
    ("가게 밖", None)])
def test_a_zone_is_what_its_description_says_it_is_not_what_is_beside_it(described, kind):
    assert words.kind_of(described) == kind


@pytest.mark.parametrize("name,entry", [("Just outside the shop", "Jun is standing in the shop. Mina waits."),
                                        ("Outside the meeting room", "Jun is standing in the meeting room. Mina waits."),
                                        ("병실 복도", "준호가 병실에 서 있다. 미나는 말이 없다.")])
def test_a_zone_outside_a_room_is_not_that_room(name, entry):
    assert seen(build(scene(entry, stand=ENTRY, zones={HALL: name})))[JUN] == POSITION


@pytest.mark.parametrize("entry", ["준호가 열린 현관문 너머에서 이쪽을 바라본다. 미나는 말이 없다.",
                                   "Jun is watching from beyond the open front door. Mina is silent.",
                                   "준호가 열린 현관문 너머에서 미나를 바라본다.", "준호는 열린 현관문 너머에 서서 미나를 부른다.", "Jun watches Mina from beyond the open front door."])
def test_the_one_who_looks_from_beyond_the_door_is_beyond_it(entry):
    assert seen(build(scene(entry, jun=ENTRY, stand=ENTRY))) == {MINA: NO, JUN: POSITION}


@pytest.mark.parametrize("entry", ["미나는 현관에 있고, 열린 현관문 너머에 준호가 서 있다.",
                                   "Mina ties her shoes while Jun can be seen through the open front door.",
                                   "Mina looks at her phone while Jun can be seen through the open front door.",
                                   "미나는 TV를 보고 있고, 열린 현관문 너머로 준호의 등이 보인다."])
def test_somebody_only_named_with_it_is_not_the_one_who_looks(entry):
    assert seen(build(scene(entry, mina=HALL, jun=ENTRY, stand=ENTRY)))[JUN] == POSITION


@pytest.mark.parametrize("name", ["Living room", "Living room next to the bedroom", "침실 옆 거실"])
def test_a_neighbour_named_in_the_description_is_not_the_zone(name):
    entry = "준호가 침실에 앉아 있다. 문은 열려 있다. 미나는 말이 없다."
    assert seen(build(bedroom(entry, stand=BED, zones={LIVING: name})))[JUN] == POSITION
    beside = {ENTRY: "Tiled entryway by the door to the corridor"}
    assert seen(build(scene("준호가 복도에 서 있다. 미나는 말이 없다.", jun=ENTRY, stand=ENTRY, zones=beside)))[JUN] == POSITION


@pytest.mark.parametrize("entry", [
    "Mina looks in through the open door. Jun is behind the counter.", "From the street, Mina looks in through the open door: Jun is asleep.",
    "미나가 열린 문 너머로 안을 들여다본다. 준호는 말이 없다."])
def test_the_one_who_looks_through_the_door_is_not_beyond_it(entry):
    assert seen(build(scene(entry, mina=HALL, stand=HALL))) == {MINA: NO, JUN: POSITION}


def test_the_one_looked_at_through_the_door_is_beyond_it():
    for entry in ("Mina looks through the open door at Jun.", "미나가 열린 문 너머로 준호를 본다."):
        assert seen(build(scene(entry, stand=ENTRY))) == {MINA: NO, JUN: YES}
        assert seen(build(scene(entry, jun=ENTRY, stand=ENTRY)))[JUN] == POSITION


def test_beyond_the_door_is_seen_from_the_camera_or_from_somebody_named_with_it():
    alone = "미나는 현관 안쪽에 서 있다. 열린 현관문 너머로 준호가 보인다."
    assert seen(build(scene(alone, mina=HALL, jun=ENTRY, stand=ENTRY))) == {MINA: POSITION, JUN: POSITION}
    from_him = "복도에 선 준호가 열린 문 너머로 미나를 본다."
    assert seen(build(scene(from_him, stand=ENTRY))) == {MINA: NO, JUN: YES}  # beyond it for him, not for the camera


def test_an_inner_room_nobody_staged_is_not_the_corridor():
    entry = "준호가 부엌에 서 있다. 문이 열려 있다. 미나는 말이 없다."
    assert seen(build(scene(entry, stand=ENTRY)))[JUN] == POSITION  # staged in the corridor
    assert seen(build(scene(entry, jun=ENTRY, stand=ENTRY)))[JUN] == NO  # some way inside, as staged


@pytest.mark.parametrize("entry", ["준호가 침실 침대 옆 의자에 앉아 미나를 본다.", "침실 안, 준호가 앉아 있다. 미나는 말이 없다.",
                                   "준호가 침실 창가 자리에 앉아 있다. 미나는 말이 없다."])
def test_a_place_inside_a_room_is_that_room(entry):
    assert seen(build(bedroom(entry, stand=BED)))[JUN] == POSITION


def test_leaning_on_the_frame_is_only_the_one_who_leans():
    assert seen(build(scene("준호가 문틀에 기대어 서서 미나를 내려다본다.", stand=HALL)))[MINA] == YES


@pytest.mark.parametrize("name,asked", [("sliding glass window", False), ("large window beside the front door", False),
                                        ("문 옆 창문", False), ("미닫이", True), ("metal shutter", True), ("창고 문", True)])
def test_an_opening_is_what_its_name_says_it_is(name, asked):
    assert [w.door for w in path.ways({"o1": {"between": ["a", "b"], "description": name}})] == ([True] if asked else [])


def test_two_doors_the_sources_differ_on_together_are_both_named():
    record = build(scene("현관문도 욕실 문도 활짝 열린 채, 문이 모두 열려 있다.", door="closed", mina=BED, stand=HALL,
                         more=[(*BATH_CLOSED[:4], "closed")]), AS_STAGED)
    unresolved = why(record, MINA)
    assert [unresolved["doors"], unresolved["also"][0]["doors"]] == [[DOOR], ["white bathroom door"]]
    assert {unresolved["reason"], unresolved["also"][0]["reason"]} == {"door_state_source_disagreement"}


# --- the words and staging disagree about where somebody stands ----------------------------------------------------------


@pytest.mark.parametrize("entry", [
    "열린 문 문턱에 선 미나가 고개를 든다. 준호는 복도에 있다.",
    "미나가 문턱을 막 넘고 있다. 준호는 바깥에서 기다린다.",
    "The door is open. Mina steps over the threshold; Jun waits outside.",
    "미나가 문턱 위에 서 있고, 준호는 복도에 있다.", "미나가 문턱을 밟고 웃는다. 준호는 복도에 있다.",
    "미나가 문간에 서 있다. 준호는 복도에 있다.", "미나가 문턱에 한 발을 걸치고 웃는다. 준호는 복도에 있다.",
    "Mina straddles the threshold. Jun waits outside.", "Mina stands in the open doorway. Jun waits outside.",
    "Mina has one foot over the threshold. Jun waits outside.", "Mina pauses on the threshold. Jun waits outside.",
    "Mina leans in the doorway. Jun waits outside.",
])
@pytest.mark.parametrize("camera,jun", [(IN_THE_HALL, NO), (IN_THE_FLAT, YES)])
def test_somebody_the_words_put_on_the_threshold_is_neither_yes_nor_no(entry, camera, jun):
    """Staging has Mina inside, the words on the threshold: no source wins, from either side, and Jun keeps his answer."""
    record = build(scene(entry, camera))
    assert seen(record) == {MINA: (v2.UNRESOLVED, "position_source_disagreement"), JUN: jun}
    assert why(record, MINA) == {"reason": "position_source_disagreement", "doors": [DOOR],
                                 "sources": {"staging": ENTRY, "direction": "on_the_threshold"}}
    assert record["complete"] is False and record["counts"][v2.HUMAN] == 1


def test_every_open_question_is_kept_behind_the_first():
    """The camera's side is asked for first; settling it does not hide that the words have her on the threshold."""
    assert why(build(scene("열린 문 문턱에 선 미나가 고개를 든다.")), MINA) == {
        "reason": "no_camera_zone", "doors": [DOOR],
        "also": [{"reason": "position_source_disagreement", "doors": [DOOR],
                  "sources": {"staging": ENTRY, "direction": "on_the_threshold"}}]}
    both = build(scene("미나가 문을 밀어 열며 문턱을 넘는다.", IN_THE_HALL, door="closed", events=OPENS))
    assert why(both, MINA) == {
        "reason": "position_source_disagreement", "doors": [DOOR], "sources": {"staging": ENTRY, "direction": "on_the_threshold"},
        "also": [{"reason": "door_state_source_disagreement", "doors": [DOOR], "sources": {"staging": "closed", "direction": "open"}}]}


@pytest.mark.parametrize("entry", [
    "미나가 문턱에 서 있다. 준호도 문턱에 서 있다.", "Jun stands in the doorway. Mina steps over the threshold.",
    "미나와 준호가 열린 문 문턱에 서 있다.", "두 사람이 문턱에 서 있다.",
    "열린 문. 미나는 놀란 얼굴로, 문턱에 서서 준호를 올려다본다.", "Mina freezes, standing on the threshold in front of Jun."])
def test_nobody_who_may_be_on_the_threshold_keeps_a_settled_answer(entry):
    """Whatever the place plan has: whom it stands in a doorway is its own choice."""
    plan = planned(*AT_BOTH, inDoorway={"entityId": JUN})
    assert seen(build(scene(entry, IN_THE_HALL), **plan)) == dict.fromkeys(
        (MINA, JUN), (v2.UNRESOLVED, "position_source_disagreement"))


@pytest.mark.parametrize("entry", [
    "미나가 문턱에 서 있지 않고 안쪽에 있다.", "현관문을 등진 미나가 방 안쪽으로 발걸음을 내딛는다.", "미나가 욕실 문턱에 서 있다.",
    "미나가 문틈에 발끝을 대고 웃는다.", "Mina is not standing on the threshold.", "문턱 너머에 미나가 있다.",
    "고양이가 문턱에 앉아 있다.", "Light falls across the threshold.", "Mina looks past the doorway."])
def test_a_threshold_nobody_stands_on_disputes_nothing(entry):
    """Not standing there, stepping back into the room, another door's, a foot in the gap (she stands on her own side)."""
    answer = seen(build(scene(entry, IN_THE_HALL)))
    assert answer[JUN] == NO and answer[MINA] in (YES, (v2.UNRESOLVED, "door_opening_angle_uncertain"))  # a gap is narrow


PEOPLE = {MINA: {"names": ["미나", "Mina"], "shared": []}, JUN: {"names": ["준호", "Jun"], "shared": []}}


@pytest.mark.parametrize("entry,who", [
    ("미나와 준호가 마주 선다.", []), ("준호가 온다. 문턱에 선 미나, 그 앞의 준호.", [{MINA}]), ("미나가 문턱에 서 있다.", [{MINA}]),
    ("문턱에 서 있는 미나 앞으로 준호가 온다", [{MINA, JUN}]), ("준호가 온다. 문턱에 서 있는 사람.", [{MINA, JUN}]),
    ("미나가 멈춘다. 문턱에 서서 준호를 본다.", [{MINA, JUN}]), ("Mina stops. She stands on the threshold by Jun.", [{MINA, JUN}]),
    ("미나가 온다. 그녀가 준호의 문턱에 선 채 웃는다.", [{MINA, JUN}]), ("Mina waits. On the threshold, Jun smiles.", [{MINA, JUN}]),
    ("Jun never stood in the doorway.", []), ("Mina crosses the threshold, Jun follows.", [{MINA}]),
    ("미나가 문턱에 선 남자를 올려다본다.", [{MINA, JUN}]), ("Mina looks up at the man in the doorway.", [{MINA, JUN}]),
    ("미나가 문가에 서 있다.", [{MINA}]), ("문턱의 미나가 웃는다.", [{MINA}]), ("Mina blocks the doorway.", [{MINA}]),
    ("Mina is halfway out the door.", [{MINA}]), ("미나가 문턱에 발을 올린다.", [{MINA}])])
def test_who_the_words_put_on_a_threshold(entry, who):
    """The one who acts in that part of the sentence; everybody it may be where the words leave it open."""
    assert [set(w) for w, _kinds in words.on_the_threshold(entry, PEOPLE)] == who


@pytest.mark.parametrize("entry,states", [
    ("열린 현관문", [("open", None, {"front"})]), ("활짝 열린 문", [("open", "wide", set())]), ("반쯤 열린 방문", [("open", "half", {"bed"})]),
    ("문이 살짝 열려 있다", [("open", "narrow", set())]), ("굳게 닫힌 욕실 문", [("closed", None, {"bath"})]),
    ("문이 닫혀 있지 않다", [("open", None, set())]), ("닫혀 있지 않은 문", [("open", None, set())]),
    ("문이 열려 있지 않다", [("closed", None, set())]), ("열려 있지 않은 문", [("closed", None, set())]),
    ("닫힌 문을 열며", [("closed", None, set()), ("open", None, set())]), ("문이 안 열린다", [("closed", None, set())]),
    ("문을 닫은 채", [("closed", None, set())]), ("문을 닫고 웃는다", [("closed", None, set())]), ("닫힌 철제문", [("closed", None, set())]),
    ("문이 닫힌 상태다", [("closed", None, set())]), ("닫힌 현관 앞", [("closed", None, {"front"})]), ("닫혀 있던 문", [("closed", None, set())]),
    ("문이 활짝 열린 상태다", [("open", "wide", set())]), ("문을 열었다", [("open", None, set())]), ("문을 열자", [("open", None, set())]),
    ("문이 빼꼼 열리자", [("open", "narrow", set())]), ("한 뼘쯤 열린 문", [("open", "narrow", set())]), ("반쯤 닫힌 문", [("open", "half", set())]),
    ("조금 닫혀 멈춘 낡은 문", [("open", "narrow", set())]), ("좁은 문틈으로 보이는 얼굴", [("open", "narrow", set())]),
    ("문 너머 미나가 웃는다", [("open", None, set())]), ("닫힌 문 너머 소리", [("closed", None, set())]), ("닫힌 문의 문틈", [("closed", None, set())]),
    ("문을 열려고 한다", [("closed", None, set())]), ("문을 닫으려고 한다", [("open", None, set())]), ("문을 열기 직전", [("closed", None, set())]),
    ("문이 닫히기 시작한다", [("open", None, set())]), ("문이 열리기 시작한다", [("unclear", None, set())]),
    ("문이 빠르게 닫혀 온다", [("open", None, set())]), ("현관문 아래쪽이 열려 있다", [("open", None, {"front"})]),
    ("침실이 어둡고 문이 닫혀 있다", [("closed", None, set())]), ("준호가 열어 둔 채 문 앞에 선다", [("unclear", None, set())]),
    ("현관문이 열려 있고 욕실 문은 닫혀 있다", [("open", None, {"front"}), ("closed", None, {"bath"})]),
    ("눈을 조금 뜬 채 열린 문 안쪽에 선다", [("open", None, set())]),
    ("닫힌 문을 등진 미나가 편지를 열며", [("closed", None, set())]), ("문을 바라보며 책을 열고", []),
    ("미나는 문제를 열고", []), ("창문을 열고", []), ("닫힌 창문 옆의 문", []), ("가방이 열려 있다", []), ("문을 여닫이로 바꾼다", []),
    ("the wide open front door", [("open", "wide", {"front"})]), ("a door slightly ajar", [("open", "narrow", set())]),
    ("the door is not closed", [("open", None, set())]), ("the door isn't open", [("closed", None, set())]),
    ("the car door is locked", [("closed", None, {"car"})]), ("the door's closed", [("closed", None, set())]),
    ("Mina closes the door on Jun", [("closed", None, set())]), ("about to open the door", [("closed", None, set())]),
    ("about to close the door", [("open", None, set())]), ("doesn't open the door", [("closed", None, set())]),
    ("the door starts to close", [("open", None, set())]), ("the door is closing", [("open", None, set())]),
    ("the door begins to open", [("unclear", None, set())]), ("the door behind Jun is open", [("open", None, set())]),
    ("the door to the bathroom is open", [("open", None, {"bath"})]), ("the door, half open, shows Mina", [("open", "half", set())]),
    ("the door is open just a crack", [("open", "narrow", set())]), ("the door is open a few inches", [("open", "narrow", set())]),
    ("the door is open halfway", [("open", "half", set())]), ("through the gap in the door", [("open", "narrow", set())]),
    ("past the front door", [("open", None, {"front"})]), ("her eyes on the door are closed", []),
    ("her mouth by the door is open", [("unclear", None, set())]), ("an open book by the door", []), ("she opens the letter at the door", []),
    ("a close-up of the door", []), ("arms open, she runs", [])])
def test_what_the_words_say_of_a_door(entry, states):
    assert [(d.state, d.width, set(d.kinds)) for d in words.said_doors(entry)] == states


def test_words_that_name_no_door_of_the_scene_s_kind_mean_any():
    assert words.means(frozenset(), DOOR) and words.means(frozenset({"bath"}), "grey door")
    assert words.means(frozenset({"front"}), DOOR) and not words.means(frozenset({"bath"}), DOOR)


# --- how far the door is open --------------------------------------------------------------------------------------------


HALF = "반쯤 열린 문 너머에 미나가 있고, 준호는 복도에 있다."


def place():
    """Two rooms of 4 m, the door 0.9 m wide in the wall between them (y = 0), its leaf turning into the corridor (y < 0)."""
    return {"placeKey": "BG:L_HALL", "status": "approved", "version": 1,
            "rooms": [{"roomId": "in", "polygon": [[-2, 0], [2, 0], [2, 4], [-2, 4]]},
                      {"roomId": "out", "polygon": [[-2, -4], [2, -4], [2, 0], [-2, 0]]}],
            "openings": [{"openingId": "front", "label": DOOR, "kind": "door", "span": [[0, 0], [0.9, 0]], "hinge": [0.9, 0],
                          "swingInto": "out", "rooms": ["in", "out"]}]}


def planned(at, mina, **more):
    def plan_for(record, doc, shot_id, carry):
        return {"ok": True, "camera": {"x": at[0], "y": at[1]}, "doors": {"front": "ajar"}, "view": {"items": []},
                "placed": {MINA: {"x": mina[0], "y": mina[1]}, JUN: {"x": -0.5, "y": -0.5}}, **more}

    return {"readers": WORLD, "places": {"BG:L_HALL": place()}, "plan_for": plan_for}


#: beside the hinge the leaf at 30 degrees hides Mina, at 50 it does not; straight before the free side it never does
AT_ONE_WIDTH, AT_BOTH = ((0.3, -1.2), (0.3, 1.0)), ((0.02, -1.2), (0.02, 1.0))


SAID_HALF = [words.SaidDoor("open", "half", frozenset())]


def ajar(**more):
    return {"door": DOOR, "start": {"state": "ajar", "width": {"staging": "narrow"}}, "design": {"openingId": "front"}, **more}


def clear(at, mina, where=None, **more):
    plan = planned(at, mina, **more)["plan_for"](None, None, None, None)
    return path.widths(ONE_DOOR, {"door_front": "ajar"}, SAID_HALF, [ajar()], where or place(), plan)["door_front"]["seen"]


ONE_DOOR = [path.Way("door_front", DOOR, ENTRY, HALL, True)]


def test_the_two_places_of_the_camera_are_what_they_are_said_to_be():
    assert clear(*AT_ONE_WIDTH) == set() and clear(*AT_BOTH) == {MINA}  # Jun is on the camera's side of the door


@pytest.mark.parametrize("camera,mina,free", [
    ((0.02, -1.2), (0.02, 1.0), True),
    ((0.0, -1.2), (0.6, 1.6), False),  # the leaf decides it from here
    ((0.4, -0.6), (-1.8, 0.3), False),  # and here the wall hides her, however wide the door is: that confirms nothing
    ((-0.9, -1.0), (1.7, 0.3), False),
    ((0.02, -1.2), (0.5, -2.0), False)])  # the plan has her on the camera's side: it contradicts the zones, and confirms nothing
def test_the_line_is_drawn_between_the_two_planned_points_through_the_walls_of_the_place(camera, mina, free):
    assert (MINA in clear(camera, mina)) is free


def test_only_the_door_the_sources_differ_on_is_tried_at_both_widths():
    """The leaf of another door stays as it is planned: its width is not in question."""
    other = {"openingId": "side", "label": "side door", "kind": "door", "span": [[-1.5, 0], [-0.6, 0]], "hinge": [-0.6, 0],
             "swingInto": "out", "rooms": ["in", "out"]}
    where = {**place(), "openings": [*place()["openings"], other]}
    line = ((0.02, -1.2), (0.02, 1.0))
    assert MINA in clear(*line, where, doors={"front": "ajar", "side": "ajar"})
    assert MINA in clear(*line, where, doors={"front": "ajar", "side": "closed"})
    aside = ((-1.45, -0.5), (-1.45, 1.0))  # straight through the side door: that says nothing of the front one
    assert MINA not in clear(*aside, where, doors={"front": "ajar", "side": "ajar"})


NAN, INF = float("nan"), float("inf")


@pytest.mark.parametrize("more", [
    {"camera": {"x": 0.02}}, {"camera": None}, {"placed": {MINA: {"x": 0.02, "y": None}}}, {"placed": {MINA: None}},
    {"camera": {"x": NAN, "y": -1.2}}, {"placed": {MINA: {"x": 0.02, "y": NAN}}}, {"placed": {MINA: {"x": INF, "y": 1.0}}},
    {"placed": {MINA: {"x": 0.02, "y": 10 ** 400}}}, {"placed": {MINA: {"x": True, "y": 1.0}}}, {"placed": ["junk"]}, {"placed": "junk"},
    {"placed": None}, {"doors": {"front": "closed"}}, {"doors": {}}, {"doors": None}, {"ok": False}])
def test_a_plan_that_cannot_say_confirms_nobody_and_breaks_nothing(more):
    assert MINA not in clear(*AT_BOTH, **more)
    record = build(scene(HALF, IN_THE_HALL, door="ajar"), **planned(*AT_BOTH, **more))
    assert seen(record)[MINA] == (v2.UNRESOLVED, "door_opening_angle_uncertain")


@pytest.mark.parametrize("change", [
    {"hinge": None}, {"hinge": [NAN, 0]}, {"hinge": "junk"}, {"span": None}, {"span": []}, {"kind": "arch"}])
def test_a_place_record_that_cannot_say_confirms_nobody_and_breaks_nothing(change):
    where = {**place(), "openings": [{**place()["openings"][0], **change}]}
    assert clear(*AT_BOTH, where) == set()
    assert clear(*AT_BOTH, {**place(), "rooms": [{"roomId": "in"}]}) == clear(*AT_BOTH, {**place(), "openings": [None]}) == set()


def test_which_widths_are_a_difference():
    def widths(state, *said, kind=(), rows=None):
        row = ajar(start={"state": state, "width": {"staging": state}})
        said_doors = [words.SaidDoor("open", w, frozenset(kind)) for w in said]
        return path.widths(ONE_DOOR, {"door_front": state}, said_doors, [row] if rows is None else rows, None, None).get("door_front")

    assert widths("ajar", "narrow") is widths("open", "wide") is widths("closed", "half") is widths("open", None) is None
    assert widths("open") is None and widths("open", "half", kind={"bath"}) is None
    assert widths("open", "half") == {"staging": "open", "direction": "half", "seen": set()}
    assert widths("open", "narrow")["direction"] == "narrow" and widths("ajar", "wide")["direction"] == "wide"
    assert widths("ajar", "narrow", "half")["direction"] == "half/narrow"
    assert widths("ajar", rows=[ajar(start={"width": {"staging": "narrow", "direction": "half"}})])["direction"] == "half"
    assert widths("ajar", rows=[{"door": DOOR, "end": {"state": "ajar"}}]) is None  # not there at the start


@pytest.mark.parametrize("entry", ["반쯤 열린 문 너머에 미나가 있다.", "살짝 열린 문 너머에 미나가 있다.",
                                   "Mina is seen past the slightly ajar door."])
def test_a_door_staging_has_wide_and_the_words_do_not_is_unresolved(entry):
    record = build(scene(entry, IN_THE_HALL))
    assert seen(record) == {MINA: (v2.UNRESOLVED, "door_opening_angle_uncertain"), JUN: NO}
    assert why(record, MINA)["sources"]["staging"] == "open"


def test_a_door_whose_width_decides_it_is_unresolved():
    record = build(scene(HALF, IN_THE_HALL, door="ajar"), **planned(*AT_ONE_WIDTH))
    assert record["shots"]["SH1"]["state"]["space"]["doors"][0]["start"]["width"] == {"staging": "narrow", "direction": "half"}
    assert seen(record) == {MINA: (v2.UNRESOLVED, "door_opening_angle_uncertain"), JUN: NO}
    assert why(record, MINA) == {"reason": "door_opening_angle_uncertain", "doors": [DOOR],
                                 "sources": {"staging": "narrow", "direction": "half"}}


def test_a_door_whose_width_changes_nothing_keeps_the_answer():
    assert seen(build(scene(HALF, IN_THE_HALL, door="ajar"), **planned(*AT_BOTH))) == {MINA: YES, JUN: NO}


@pytest.mark.parametrize("extra", [{}, planned(*AT_BOTH, ok=False), planned(*AT_BOTH, placed={})])
def test_without_a_plan_nobody_can_say_the_width_changes_nothing(extra):
    assert seen(build(scene(HALF, IN_THE_HALL, door="ajar"), **extra)) == {
        MINA: (v2.UNRESOLVED, "door_opening_angle_uncertain"), JUN: NO}


def test_one_width_in_every_source_is_no_question():
    record = build(scene("문틈 너머에 미나가 있고, 준호는 복도에 있다.", IN_THE_HALL, door="ajar"), **planned(*AT_ONE_WIDTH))
    assert seen(record) == {MINA: YES, JUN: NO}


# --- reading it --------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("status,door,reason", [
    ("through", DOOR, None), ("not_through", None, None), ("unresolved", None, {"reason": "no_zone"}), ("not_asked", None, None)])
def test_each_status_is_read_only_with_the_fields_that_belong_to_it(status, door, reason):
    row = {"throughOpeningStatus": status, "throughOpening": door, "throughOpeningUnresolved": reason}
    assert v2.opening_status(row) == status
    for wrong in ({"throughOpening": None if door else DOOR}, {"throughOpeningUnresolved": None if reason else {"reason": "x"}}):
        with pytest.raises(ValueError, match="no readable throughOpeningStatus"):
            v2.opening_status({**row, **wrong})


@pytest.mark.parametrize("row", [{}, {"throughOpening": None, "throughOpeningUnresolved": None}, {"throughOpeningStatus": "no"}])
def test_a_row_without_a_status_is_never_read_as_no(row):
    """Builder 2.2.0 wrote the second one for "no", for "cannot tell" and for "not asked"."""
    with pytest.raises(ValueError, match="no readable throughOpeningStatus"):
        v2.opening_status(row)


def test_the_refusal_shows_the_row_it_could_not_read():
    with pytest.raises(ValueError) as told:
        v2.opening_status({"throughOpeningStatus": "through", "throughOpeningUnresolved": {"reason": "no_zone"}})
    assert str(told.value) == "no readable throughOpeningStatus: 'through' with None and {'reason': 'no_zone'}"
    with pytest.raises(ValueError, match="with 'a door' and None"):
        v2.opening_status({"throughOpening": "a door"})


def test_no_app_code_reads_the_fields_past_the_status():
    """A future reader goes through ``opening_status``: the field names stay in the one module that writes them."""
    app = Path(v2.__file__).resolve().parents[1]
    found = {p.relative_to(app).as_posix() for p in app.rglob("*.py") if "throughOpening" in p.read_text(encoding="utf-8")}
    assert found == {"core/rc4_shot_record_v2.py"}


# --- the owner's decisions of 2026-12-22 ---------------------------------------------------------------------------------


DECIDED = json.loads(owner.DECISIONS.read_text(encoding="utf-8"))["decisions"]


def test_the_owner_s_decisions_are_twelve_approved_seven_unresolved_one_rejected():
    by = {k: [d["no"] for d in DECIDED if d["decision"] == k] for k in ("approved", "unresolved", "rejected")}
    assert by == {"approved": [1, 3, 4, 5, 6, 7, 14, 15, 16, 17, 18, 20], "unresolved": [8, 9, 10, 11, 12, 13, 19], "rejected": [2]}
    assert [d["no"] for d in DECIDED] == list(range(1, 21))
    for d in DECIDED:
        approved = {"ADDED": "through", "REMOVED": "not_through"}.get(d["proposed"])
        assert (d["status"], d["reason"] is None) == ((approved, True) if d["decision"] == "approved" else ("unresolved", False))


def _records():
    out: dict = {}
    for d in DECIDED:
        shot = out.setdefault(d["dataset"], {"shots": {}})["shots"].setdefault(d["shot"], {"state": {"visibility": {}}})
        shot["state"]["visibility"][d["who"]] = {
            "throughOpeningStatus": d["status"], "throughOpening": DOOR if d["status"] == "through" else None,
            "throughOpeningUnresolved": {"reason": d["reason"], "doors": [DOOR]} if d["reason"] else None}
    return out


def test_the_check_of_the_decisions_sees_every_way_one_is_not_kept():
    rows, undecided = owner.check(DECIDED, _records())
    assert len(rows) == 20 and all(r["kept"] for r in rows) and undecided == []

    def broken(no, **fields):
        records = _records()
        d = DECIDED[no - 1]
        records[d["dataset"]]["shots"][d["shot"]]["state"]["visibility"][d["who"]].update(fields)
        return [r["no"] for r in owner.check(DECIDED, records)[0] if not r["kept"]]

    assert broken(2, throughOpeningStatus="through", throughOpening=DOOR, throughOpeningUnresolved=None) == [2]
    assert broken(2, throughOpeningStatus="not_through", throughOpeningUnresolved=None) == [2]
    assert broken(8, throughOpeningUnresolved={"reason": "no_camera_zone", "doors": []}) == [8]  # another reason
    records = _records()
    del records["demo"]["shots"]["S03_SH03"]
    assert [r["no"] for r in owner.check(DECIDED, records)[0] if not r["kept"]] == [3, 4]  # a shot that is not there


def test_the_check_names_the_unresolved_people_nobody_decided_about(capsys, tmp_path):
    records = _records()
    more = copy.deepcopy(records["demo"]["shots"]["S03_SH07"])
    records["demo"]["shots"]["S09_SH01"] = more
    paths = []
    for name, record in records.items():
        (tmp_path / f"{name}.json").write_text(json.dumps(record), encoding="utf-8")
        paths.append(f"{name}={tmp_path / f'{name}.json'}")
    assert owner.main(paths) == 0
    said = capsys.readouterr().out
    assert said.count("ok  #") == 20 and said.count("undecided: demo S09_SH01") == 2
    assert owner.main(paths[:1]) == 1  # step6 is missing: its ten decisions are not kept
    assert capsys.readouterr().out.count("NOT #") == 10

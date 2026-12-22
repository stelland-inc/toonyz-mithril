"""Shot record v2: whether somebody is seen through a doorway, as one of four explicit answers (builder 2.3.0, the owner's
review of 2026-12-22). Every scene goes through the full builder with the real walk: two zones that staging describes, one
door between them. Invented stories only, offline and $0.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2
from app.core import rc4_shot_record_v2 as v2
from scripts import shot_record_v2_owner_check as owner
from tests.rc4_e1_support import ev, graph, scene_input, shot
from tests.test_rc4_shot_record import BOTH, JUN, MINA, SAID, named, told

ALL = v2.Readers(agree=True, place_plan=True, first_frame=True, story_in_clips=True, shot_spec=True, handoff=True,
                 consistency=True, performance=True, scene_graph=True, hidden_face_rules=True, identity=True)
AS_STAGED = v2.Readers(**{**ALL.as_dict(), "agree": False})  # the scene is not made to follow the words
WORLD = v2.Readers(**{**ALL.as_dict(), "world_model": True})
ENTRY, HALL, DOOR = "zone_entry", "zone_hallway", "steel front door"
IN_THE_HALL = "복도 쪽 눈높이에 카메라를 고정한다."
IN_THE_FLAT = "현관 안쪽에서 카메라를 고정한다."
FACING = "문이 열려 있고 미나와 준호가 마주 서 있다."


@pytest.fixture(autouse=True)
def readers(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})  # registered for these tests only
    rc3_state_v2.register_readers()


def scene(entry=FACING, camera_words="", *, door="open", events=(), in_frame=BOTH, assets=("BG:L_HALL",)):
    """Mina inside her flat, Jun in the corridor outside it; ``door``: what staging has it at the start of the shot."""
    g = graph("S1", [named(MINA, ENTRY, "Mina"), named(JUN, HALL, "Jun")],
              [shot("SH1", list(events), in_frame=in_frame)], openings=[{"opening_id": "door_front", "state": door}],
              zones={ENTRY: "Tiled entryway inside Mina's flat, just inside the front door",
                     HALL: "Building corridor outside Mina's front door"})
    g["scene"]["geography"]["openings"] = [{"opening_id": "door_front", "between": [ENTRY, HALL], "description": DOOR}]
    walked = rc3_state_v2.evaluate_episode([scene_input(g, "S1", release="all", with_room=False, with_beats=False)])
    return {"direction": {"shots": [told("SH1", entry=entry, composition="투샷.", camera_movement=camera_words, assets=assets)]},
            "sceneGraphs": {"S1": rc3_state_v2.scene_record(g, walked["scenes"][0])}, "assets": [],
            "sceneGraphDigest": "d1", "directionDigest": "d1"}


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
    owner_s = {"viewpoints": {"SH1": {"stand": HALL}}}  # the words' camera side is read at an open door only
    record = build({**scene(PUSHES, door="closed", events=OPENS), **owner_s}, AS_STAGED)
    assert seen(record) == {MINA: (v2.UNRESOLVED, "door_state_source_disagreement"), JUN: NO}


def test_a_door_the_agreement_opens_is_open_for_the_requests_and_its_difference_is_listed():
    """With ``rc4_shot_agreement`` on, both requests get the words' door: the answer is for that door, and the record keeps
    the difference as the server's."""
    record = build(scene(PUSHES, IN_THE_HALL, door="closed", events=OPENS))
    assert record["shots"]["SH1"]["state"]["space"]["doors"][0]["start"]["state"] == "open"
    assert seen(record) == {MINA: YES, JUN: NO}
    assert [(c["kind"], c["class"]) for c in record["conflicts"] if c["kind"] == "door_at_start"] == [("door_at_start", v2.DERIVED)]


def test_a_door_closed_at_the_start_in_both_sources_shows_nobody_even_if_it_opens_later():
    assert seen(build(scene("닫힌 문 앞에 미나가 있고 준호는 복도에 있다.", door="closed", events=OPENS))) == {MINA: NO, JUN: NO}
    assert seen(build(scene("미나와 준호가 마주 서 있다.", door="closed", events=OPENS))) == {MINA: NO, JUN: NO}  # words silent


def test_a_door_the_words_have_shut_and_staging_open_is_unresolved_too():
    record = build(scene("닫힌 문을 사이에 두고 미나와 준호가 마주 서 있다.", IN_THE_HALL))
    assert seen(record) == {MINA: (v2.UNRESOLVED, "door_state_source_disagreement"), JUN: NO}
    assert why(record, MINA)["sources"] == {"staging": "open", "direction": "closed"}


def test_words_that_say_both_or_agree_dispute_nothing():
    states = {"a": "closed", "b": "closed"}
    assert v2._said_doors({"entry_state": "열린 문"}, states) == {"a": "open", "b": "open"}
    assert v2._said_doors({"entry_state": "열린 문 옆의 닫힌 문"}, states) is None
    assert v2._said_doors({"entry_state": "열린 문"}, {"a": "closed", "b": "ajar"}) is None  # which door is not said
    assert v2._said_doors({"entry_state": "닫힌 문"}, {"a": "open", "b": "ajar"}) == {"a": "closed", "b": "closed"}
    assert v2._said_doors({"entry_state": "닫힌 문"}, states) is None
    assert v2._said_doors({}, states) is None and v2._said_doors({"entry_state": "열린 문"}, {}) is None


# --- the words and staging disagree about where somebody stands ----------------------------------------------------------


@pytest.mark.parametrize("entry", [
    "열린 문 문턱에 선 미나가 고개를 든다. 준호는 복도에 있다.",
    "미나가 문턱을 넘어 복도로 한 발을 내딛고 있으며, 준호가 문 밖에 서 있다.",
    "The door is open. Mina steps over the threshold; Jun waits outside.",
])
@pytest.mark.parametrize("camera,jun", [(IN_THE_HALL, NO), (IN_THE_FLAT, YES)])
def test_somebody_the_words_put_on_the_threshold_is_neither_yes_nor_no(entry, camera, jun):
    """Staging has Mina inside, the words on the threshold: no source wins, from either side, and Jun keeps his answer."""
    record = build(scene(entry, camera))
    assert seen(record) == {MINA: (v2.UNRESOLVED, "position_source_disagreement"), JUN: jun}
    assert why(record, MINA) == {"reason": "position_source_disagreement", "doors": [DOOR],
                                 "sources": {"staging": ENTRY, "direction": "on_the_threshold"}}
    assert record["complete"] is False and record["counts"][v2.HUMAN] == 1


def test_a_missing_camera_side_is_said_before_the_threshold():
    record = build(scene("열린 문 문턱에 선 미나가 고개를 든다."))
    assert seen(record)[MINA] == (v2.UNRESOLVED, "no_camera_zone")


def test_who_is_on_the_threshold_is_read_from_the_same_part_of_the_sentence():
    people = {MINA: {"names": ["미나"], "shared": []}, JUN: {"names": ["준호"], "shared": []}}

    def on(entry, plan=None):
        return v2._on_the_threshold({"entry_state": entry}, people, plan)

    by_plan = {"inDoorway": {"entityId": JUN}}
    assert on("미나와 준호가 마주 서 있다.") == set() and on("미나와 준호가 마주 서 있다.", by_plan) == set()
    assert on("준호가 온다. 문턱에 선 미나, 그 앞의 준호.") == {MINA}
    assert on("미나가 문턱에 서 있다.") == {MINA}  # from the first letter on
    assert on("문턱에 선 미나", by_plan) == {MINA}  # the words name one: the plan is not asked
    assert on("문턱에 서 있는 미나 앞으로 준호가 온다") == {MINA, JUN}
    assert on("문턱에 서 있는 미나 앞으로 준호가 온다", by_plan) == {JUN}
    assert on("준호가 온다. 문턱에 서 있는 사람.") == {MINA, JUN}  # nobody named there: anybody
    assert on("문턱에 서 있는 사람.", by_plan) == {JUN}
    assert on("문턱에 서 있는 사람.", {"inDoorway": {"entityId": "C_SORA"}}) == {MINA, JUN}  # not in this scene


# --- how far the door is open --------------------------------------------------------------------------------------------


HALF = "반쯤 열린 문 너머에 미나가 있고, 준호는 복도에 있다."


def place():
    """Two rooms of 4 m, the door 0.9 m wide in the wall between them (y = 0), its leaf turning into the corridor (y < 0)."""
    return {"placeKey": "BG:L_HALL", "status": "approved", "version": 1,
            "rooms": [{"roomId": "in", "polygon": [[-2, 0], [2, 0], [2, 4], [-2, 4]]},
                      {"roomId": "out", "polygon": [[-2, -4], [2, -4], [2, 0], [-2, 0]]}],
            "openings": [{"openingId": "front", "label": DOOR, "kind": "door", "span": [[0, 0], [0.9, 0]], "hinge": [0.9, 0],
                          "swingInto": "out", "rooms": ["in", "out"]}]}


def planned(camera, mina, **more):
    def plan_for(record, doc, shot_id, carry):
        return {"ok": True, "camera": {"x": camera[0], "y": camera[1]}, "doors": {"front": "ajar"}, "view": {"items": []},
                "placed": {MINA: {"x": mina[0], "y": mina[1]}, JUN: {"x": -0.5, "y": -0.5}}, **more}

    return {"readers": WORLD, "places": {"BG:L_HALL": place()}, "plan_for": plan_for}


#: beside the hinge the leaf at 30 degrees hides Mina, at 50 it does not; straight before the free side it never does
AT_ONE_WIDTH, AT_BOTH = ((0.3, -1.2), (0.3, 1.0)), ((0.02, -1.2), (0.02, 1.0))


def test_the_two_places_of_the_camera_are_what_they_are_said_to_be():
    doors = [{"door": DOOR, "start": {"agreed": False}, "design": {"openingId": "front"}}]
    for (camera, mina), same in ((AT_ONE_WIDTH, {JUN: True}), (AT_BOTH, {MINA: True, JUN: True})):
        assert v2._past_the_leaf(place(), planned(camera, mina)["plan_for"](None, None, None, None), doors) == {DOOR: same}


@pytest.mark.parametrize("camera,mina,same", [
    ((0.0, -1.2), (0.6, 1.6), False),  # the leaf decides it from here
    ((0.4, -0.6), (-1.8, 0.3), True),  # and here the wall hides her, however wide the door is
    ((-0.9, -1.0), (1.7, 0.3), True)])
def test_the_line_is_drawn_between_the_two_planned_points_through_the_walls_of_the_place(camera, mina, same):
    doors = [{"door": DOOR, "start": {"agreed": False}, "design": {"openingId": "front"}}]
    plan = planned(camera, mina)["plan_for"](None, None, None, None)
    assert (MINA in v2._past_the_leaf(place(), plan, doors)[DOOR]) is same


def test_only_the_door_the_sources_differ_on_is_tried_at_both_widths():
    """The leaf of another door decides nothing here: its width is not in question."""
    other = {"openingId": "side", "label": "side door", "kind": "door", "span": [[-1.5, 0], [-0.6, 0]], "hinge": [-0.6, 0],
             "swingInto": "out", "rooms": ["in", "out"]}
    where = {**place(), "openings": [*place()["openings"], other]}
    plan = {**planned((-1.0, -0.4), (1.5, 0.3))["plan_for"](None, None, None, None), "doors": {"front": "ajar", "side": "ajar"}}
    doors = [{"door": DOOR, "start": {"agreed": False}, "design": {"openingId": "front"}}]
    assert MINA in v2._past_the_leaf(where, plan, doors)[DOOR]


def test_doors_staged_in_two_states_are_both_named_against_the_words():
    far_side = [{"door": "a", "zones": ["studio"]}]
    zones, states = {"studio": {}, "hall": {}}, {"a": "open", "b": "ajar"}
    door, unresolved = v2._by_every_source(("a", None), MINA, "studio", "hall", far_side, zones, states,
                                           {"doors": {"a": "closed", "b": "closed"}})
    assert door is None and unresolved["sources"] == {"staging": "ajar/open", "direction": "closed"}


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
    assert v2._past_the_leaf(place(), None, [{"door": DOOR, "end": {"agreed": False}}]) == {}  # not there at the start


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
    assert owner.main(paths[:1]) == 1  # step6 is missing: its nine decisions are not kept
    assert capsys.readouterr().out.count("NOT #") == 10

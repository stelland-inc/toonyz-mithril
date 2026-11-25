"""Step 4 actor blocking (``app/core/rc3_blocking.py``): scenarios A to J, each valid and invalid.

Every valid scenario is checked three ways: a table written by hand, the independent oracle (``rc3_blocking_support``, no
``app`` import) and the findings. Every invalid one names the exact finding it must give. The graphs go through the real
engine (stamped) except where a test says it is the v1 path. Offline and $0."""

from __future__ import annotations

import copy
import json

import pytest

from app.core import rc3_blocking as blocking
from app.core import rc3_scene_graph as sg
from app.core import rc3_staging
from app.core import rc3_state_v2 as v2
from tests import rc3_blocking_support as t
from tests import rc4_e1_support as e1
from tests.rc3_blocking_support import CUP, PLACE, REF, ROOMS, YARD, A, B, C, act, do, on, prop, reply, take, who

TALK = [who(A, "z_entrance", facing=B), who(B, "z_sofa", facing=A, posture="sitting",
                                            interaction={"with": "obj_sofa", "kind": "sitting_on"})]


@pytest.fixture(autouse=True)
def _readers():
    """The v2 readers, as the API and the worker register them at startup; the registry is put back afterwards."""
    before = dict(sg._V2_READERS)
    v2.register_readers()
    yield
    sg._V2_READERS.clear()
    sg._V2_READERS.update(before)


def _plan(graph, *, scene=None, shots=None, sheets=None, script=None, rooms=ROOMS, v1=False, **extra):
    scene = scene or t.script_scene(graph["scene"]["scene_id"])
    rec = {"graph": copy.deepcopy(graph), "violations": [], "error": None} if v1 else t.record(graph, scene)
    return blocking.plan(t.doc((graph, rec), shots=shots, sheets=sheets, **extra), script or {"scenes": [scene]}, rooms)


def _codes(plan, *only):
    found = [(f["code"], f["shotId"], f["entity"]) for f in plan["findings"]]
    return sorted((f for f in found if not only or f[0] in only), key=str)


def _scene(plan, scene_id="S1"):
    return next(s for s in plan["scenes"] if s["sceneId"] == scene_id)


def _shot(plan, shot_id, scene_id="S1"):
    return next(s for s in _scene(plan, scene_id)["shots"] if s["shotId"] == shot_id)


def _actor(shot, cid):
    return next(a for a in shot["actors"] if a["id"] == cid)


def _matches_the_oracle(graph, plan):
    """The plan's start and end of every shot are the oracle's, actor by actor."""
    for expected, shot in zip(t.oracle(graph), _scene(plan, graph["scene"]["scene_id"])["shots"], strict=True):
        got = {a["id"]: {"zone": a["zone"], "posture": a["posture"], "facing": a["facing"] or "",
                         "holding": sorted(h["id"] for h in a["holding"])} for a in shot["actors"] if a["present"]}
        assert got == {cid: v for cid, v in expected["start"].items() if v["zone"] is not None}, shot["shotId"]
        ended = {e["id"]: e for e in shot["end"]}
        for cid, after in expected["end"].items():
            before = expected["start"][cid]
            if before == after:
                assert cid not in ended, (shot["shotId"], cid)
            else:
                assert ended[cid]["zone"] == after["zone"] and ended[cid]["posture"] == after["posture"]
                assert (ended[cid]["facing"] or "") == after["facing"]
                assert sorted(h["id"] for h in ended[cid]["holding"]) == after["holding"]


# --- A: two actors talking --------------------------------------------------------------------------------------------


def _talk(last):
    return reply("S1", TALK, [
        take("SH1", [on(A, "left"), on(B, "right")], kind="scene_change"),
        take("SH2", [on(B, "right", "mid")], toward=B, kind="shot_reverse_shot"),
        take("SH3", [on(A, "left", "mid")], toward=A, kind="shot_reverse_shot"),
        take("SH4", last, kind="cut_out"),
    ])


def test_a_two_actors_keep_their_places_and_sides_across_alternating_angles():
    graph = _talk([on(A, "left"), on(B, "right")])
    plan = _plan(graph)
    assert _codes(plan) == []
    _matches_the_oracle(graph, plan)
    for shot in _scene(plan)["shots"]:  # by hand: nobody moves in the whole scene
        assert [(a["id"], a["zone"], a["posture"], a["facing"]) for a in shot["actors"]] == [
            (A, "z_entrance", "standing", B), (B, "z_sofa", "sitting", A)]
        assert shot["relations"] == [{"a": A, "b": B, "distance": "same_room", "facing": "each_other"}]
        assert shot["changes"] == [] and shot["end"] == []
    assert _actor(_shot(plan, "SH2"), A)["inFrame"] is False and _actor(_shot(plan, "SH2"), A)["zone"] == "z_entrance"
    assert _actor(_shot(plan, "SH1"), B)["doing"] == {"kind": "sitting_on", "with": "obj_sofa"}


def test_a_a_swap_seen_only_after_two_singles_is_still_a_swap():
    graph = _talk([on(A, "right"), on(B, "left")])
    plan = _plan(graph)
    assert _codes(plan) == [("AXIS_CROSSED", "SH4", A)]
    assert next(f for f in plan["findings"])["detail"] == {"other": B, "since": "SH1"}
    # The check that exists today compares two neighbouring shots only, so it does not see it.
    assert not [v for v in sg.check(copy.deepcopy(graph), None, t.assets(A, B)) if v["code"] == "SIDES_SWAPPED"]


def test_a_a_single_on_the_wrong_side_is_named():
    graph = reply("S1", TALK, [take("SH1", [on(A, "left"), on(B, "right")], kind="scene_change"),
                               take("SH2", [on(B, "left")], toward=B, kind="shot_reverse_shot")])
    plan = _plan(graph)
    assert _codes(plan) == [("SINGLE_SIDE_FLIPPED", "SH2", B)]
    assert plan["findings"][0]["detail"] == {"other": A, "was": "right", "now": "left", "since": "SH1"}


@pytest.mark.parametrize("screen", ["center", "right"])
def test_a_a_single_in_the_middle_or_on_its_own_side_is_fine(screen):
    graph = reply("S1", TALK, [take("SH1", [on(A, "left"), on(B, "right")], kind="scene_change"),
                               take("SH2", [on(B, screen)], toward=B, kind="shot_reverse_shot")])
    assert _codes(_plan(graph)) == []


# --- B: a character enters and approaches -----------------------------------------------------------------------------

WAITING = [who(A, None, present=False), who(B, "z_sofa", facing="obj_door")]


def _entering(*events, frame=None, door="closed"):
    return reply("S1", WAITING, [take("SH1", frame or [on(B, "right")], *events, toward="obj_door", kind="scene_change"),
                                 take("SH2", [on(A, "left"), on(B, "right")], kind="cut_in")], door=door)


def test_b_a_character_comes_in_by_the_door_and_walks_up_to_the_other():
    graph = _entering(do("open", B, target="obj_door"), do("enter", A, to="z_entrance"), do("turn", A, target=B),
                      do("move", A, to="z_center"))
    plan = _plan(graph)
    assert _codes(plan) == []
    _matches_the_oracle(graph, plan)
    first, second = _scene(plan)["shots"]
    assert [a["id"] for a in first["actors"]] == [B]  # not in the room yet
    assert [(c["kind"], c["actor"], c["from"], c["to"], c["beats"]) for c in first["changes"]] == [
        ("door", B, None, None, ["S1_B01"]), ("enter", A, None, "z_entrance", ["S1_B01"]),
        ("turn", A, None, None, ["S1_B01"]), ("move", A, "z_entrance", "z_center", ["S1_B01"])]
    assert first["end"] == [{"id": A, "present": True, "zone": "z_center", "posture": "standing", "facing": B, "holding": []}]
    assert (_actor(second, A)["zone"], _actor(second, A)["facing"]) == ("z_center", B)
    assert first["doors"] == {"obj_door": "closed"} and second["doors"] == {"obj_door": "open"}


@pytest.mark.parametrize(("events", "expected"), [
    ((do("open", B, target="obj_door"), do("enter", A, to="z_sofa")), ("ENTERS_AWAY_FROM_DOOR", "SH1", A)),
    ((do("enter", A, to="z_entrance"),), ("DOOR_CLOSED", "SH1", A)),
    ((do("open", B, target="obj_door"), do("enter", A)), ("POSITION_UNKNOWN", "SH1", A)),
])
def test_b_an_entrance_that_is_not_one(events, expected):
    assert _codes(_plan(_entering(*events))) == [expected]


def test_b_a_door_that_opens_then_shuts_before_the_entrance_is_closed_again():
    graph = _entering(do("open", B, target="obj_door"), do("close", B, target="obj_door"), do("enter", A, to="z_entrance"))
    assert _codes(_plan(graph)) == [("DOOR_CLOSED", "SH1", A)]


def test_b_someone_who_appears_or_waits_outside_needs_no_door():
    graph = reply("S1", WAITING, [take("SH1", [on(A, "left"), on(B, "right")], do("appear", A, to="z_center"), kind="scene_change")])
    assert _codes(_plan(graph)) == []
    outside = reply("S1", WAITING, [take("SH1", [on(B, "right")], do("enter", A, to="ext_z_entrance"), kind="scene_change")])
    assert _codes(_plan(outside)) == []


def test_b_an_entrance_the_engine_refused_leaves_them_out_of_the_room():
    """The engine never applies an unsourced entrance; the plan says so, and the next shot still frames someone absent."""
    graph = _entering(do("enter", A, to="z_entrance", refs=False), door="open")
    plan = _plan(graph)
    assert _shot(plan, "SH1")["changes"][0]["applied"] is False
    assert _actor(_shot(plan, "SH2"), A)["present"] is False
    assert _codes(plan, "IN_FRAME_ABSENT") == [("IN_FRAME_ABSENT", "SH2", A)]


def test_b_leaving_needs_a_door_too():
    by = reply("S1", [who(A, "z_window", facing=B), who(B, "z_sofa", facing=A)],
               [take("SH1", [on(A, "left"), on(B, "right")], do("exit", A), kind="scene_change")], door="open")
    assert _codes(_plan(by)) == [("EXITS_AWAY_FROM_DOOR", "SH1", A)]
    right = reply("S1", [who(A, "z_window", facing=B), who(B, "z_sofa", facing=A)],
                  [take("SH1", [on(A, "left"), on(B, "right")], do("move", A, to="z_entrance"), do("exit", A),
                        kind="scene_change")], door="open")
    assert _codes(_plan(right)) == []


# --- C: sitting and standing -----------------------------------------------------------------------------------------


def _seated(*events):
    return reply("S1", TALK, [take("SH1", [on(A, "left"), on(B, "right")], kind="scene_change"),
                              take("SH2", [on(B, "right")], *events, toward=B, kind="cut_in"),
                              take("SH3", [on(A, "left"), on(B, "right")], kind="cut_out")])


def test_c_a_character_stands_up_then_walks():
    graph = _seated(do("stand", B), do("move", B, to="z_center"))
    plan = _plan(graph)
    assert _codes(plan) == []
    _matches_the_oracle(graph, plan)
    assert [(_actor(_shot(plan, s), B)["zone"], _actor(_shot(plan, s), B)["posture"]) for s in ("SH1", "SH2", "SH3")] == [
        ("z_sofa", "sitting"), ("z_sofa", "sitting"), ("z_center", "standing")]
    assert _actor(_shot(plan, "SH2"), B)["doing"] == {"kind": "sitting_on", "with": "obj_sofa"}
    assert _actor(_shot(plan, "SH3"), B)["doing"] is None


def test_c_walking_without_standing_up_is_named_once_and_the_state_shows_why():
    graph = _seated(do("move", B, to="z_center"), do("move", B, to="z_window"))
    plan = _plan(graph)
    assert _codes(plan) == [("MOVES_WHILE_SEATED", "SH2", B)]
    assert _actor(_shot(plan, "SH3"), B)["posture"] == "sitting"  # the engine keeps them seated, in another place


@pytest.mark.parametrize(("posture", "named"), [("sitting", True), ("lying", True), ("kneeling", False), ("fallen", False),
                                                ("standing", False)])
def test_c_only_a_posture_nobody_walks_in_is_judged(posture, named):
    graph = reply("S1", [who(A, "z_sofa", facing=B, posture=posture), who(B, "z_table", facing=A)],
                  [take("SH1", [on(A, "left"), on(B, "right")], do("move", A, to="z_center"), kind="scene_change")])
    assert bool(_codes(_plan(graph), "MOVES_WHILE_SEATED")) is named


def test_c_a_repositioning_that_stands_them_up_counts():
    graph = reply("S1", TALK, [
        take("SH1", [on(A, "left"), on(B, "right")], kind="scene_change"),
        take("SH2", [on(B, "right")], do("reblock", None, reason="story_beat", characters=[
            {"entity_id": B, "zone": "z_sofa", "posture": "standing", "facing": A, "movement": "stationary"}]),
            do("move", B, to="z_center"), toward=B)])
    plan = _plan(graph)
    assert _codes(plan) == []
    _matches_the_oracle(graph, plan)
    change = _shot(plan, "SH2")["changes"][0]
    assert (change["kind"], change["reason"], change["moves"]) == (
        "reblock", "story_beat", [{"id": B, "from": "z_sofa", "to": "z_sofa", "posture": "standing", "facing": A}])


@pytest.mark.parametrize("v1", [False, True])
def test_c_a_repositioning_says_where_it_moved_someone_from(v1):
    """The stamped state already holds a repositioning at the cut, so its start is not where they came from."""
    blocks = [do("reblock", None, reason="story_beat", characters=[
        {"entity_id": A, "zone": z, "posture": None, "facing": None, "movement": None}]) for z in ("z_window", "z_table")]
    graph = reply("S1", [who(A, "z_entrance", facing=B), who(B, "z_sofa", facing=A)], [
        take("SH1", [on(A, "left"), on(B, "right")], do("move", A, to="z_center"), kind="scene_change"),
        take("SH2", [on(B, "right")], *blocks, do("move", A, to="z_sofa"), toward=B)],
        zones=["z_entrance", "z_sofa", "z_window", "z_table", "z_center"])
    plan = _plan(graph, v1=v1)
    assert [(m["from"], m["to"]) for c in _shot(plan, "SH2")["changes"] for m in c.get("moves", [])] == [
        ("z_center", "z_window"), ("z_window", "z_table")]
    assert [(c["from"], c["to"]) for c in _shot(plan, "SH2")["changes"] if c["kind"] == "move"] == [("z_table", "z_sofa")]


def test_c_a_repositioning_that_opens_the_scene_moves_from_the_entry():
    graph = reply("S1", [who(A, "z_entrance", facing=B), who(B, "z_sofa", facing=A)], [
        take("SH1", [on(A, "left"), on(B, "right")], do("reblock", None, reason="story_beat", characters=[
            {"entity_id": A, "zone": "z_center", "posture": None, "facing": None, "movement": None}]), kind="scene_change")])
    assert [(m["from"], m["to"]) for m in _shot(_plan(graph), "SH1")["changes"][0]["moves"]] == [("z_entrance", "z_center")]


def test_c_sitting_down_where_nothing_says_on_what():
    def sits(zone, **kw):
        return reply("S1", [who(A, zone, facing=B), who(B, "z_sofa", facing=A)],
                     [take("SH1", [on(A, "left"), on(B, "right")], do("sit", A, **kw), kind="scene_change")])
    assert _codes(_plan(sits("z_center"))) == [("SEAT_UNKNOWN", "SH1", A)]
    assert _codes(_plan(sits("z_center", target="obj_sofa"))) == []
    assert _codes(_plan(sits("z_sofa"))) == []  # the area names its furniture
    up = reply("S1", [who(A, "z_center", facing=B, posture="lying"), who(B, "z_sofa", facing=A)],
               [take("SH1", [on(A, "left"), on(B, "right")], do("sit", A), kind="scene_change")])
    assert _codes(_plan(up)) == []  # sitting up where they lay


@pytest.mark.parametrize("v1", [False, True])
def test_c_what_someone_sits_on_is_kept_until_they_leave_it(v1):
    stand = do("stand", A)
    graph = reply("S1", [who(A, "z_center", facing=B), who(B, "z_sofa", facing=A)], [
        take("SH1", [on(A, "left"), on(B, "right")], do("move", A, to="z_sofa"), do("sit", A, target="obj_sofa"), kind="scene_change"),
        take("SH2", [on(A, "left"), on(B, "right")], do("turn", A, target=B)),
        take("SH3", [on(A, "left"), on(B, "right")], stand),
        take("SH4", [on(A, "left"), on(B, "right")], do("sit", A)),
        take("SH5", [on(A, "left"), on(B, "right")])], zones=["z_center", "z_sofa"])
    plan = _plan(graph, v1=v1)
    assert [_actor(_shot(plan, f"SH{i}"), A)["doing"] for i in range(1, 6)] == [
        None, {"kind": "sitting_on", "with": "obj_sofa"}, {"kind": "sitting_on", "with": "obj_sofa"}, None, None]
    assert [_actor(_shot(plan, f"SH{i}"), A)["posture"] for i in range(1, 6)] == ["standing", "sitting", "sitting", "standing", "sitting"]


@pytest.mark.parametrize(("change", "kept"), [
    ({"zone": "z_table", "posture": None}, False), ({"zone": None, "posture": "lying"}, False), ({"zone": None, "posture": None}, True)])
def test_c_being_placed_elsewhere_at_a_cut_ends_what_they_sat_on(change, kept):
    graph = reply("S1", [who(A, "z_sofa", facing=B), who(B, "z_sofa", facing=A)], [
        take("SH1", [on(A, "left"), on(B, "right")], do("sit", A, target="obj_sofa"), kind="scene_change"),
        take("SH2", [on(A, "left"), on(B, "right")], do("reblock", None, reason="story_beat", characters=[
            {"entity_id": A, "facing": B, "movement": None, **change}]))])
    assert (_actor(_shot(_plan(graph), "SH2"), A)["doing"] is not None) is kept


def test_c_a_seat_the_engine_refused_is_not_one():
    graph = reply("S1", [who(A, "z_sofa", facing=B, present=False), who(B, "z_sofa", facing=A)], [
        take("SH1", [on(B, "right")], do("sit", A, target="obj_sofa"), kind="scene_change"),
        take("SH2", [on(B, "right")], do("lie", B, target="obj_sofa")),
        take("SH3", [on(B, "right")])])
    plan = _plan(graph)
    assert [c["applied"] for c in _shot(plan, "SH1")["changes"]] == [False]
    assert _actor(_shot(plan, "SH3"), B)["doing"] == {"kind": "lying_on", "with": "obj_sofa"}


# --- D: an object is picked up, held, handed over and put down ---------------------------------------------------------


def _cup(a_zone="z_table"):
    return reply("S1", [who(A, a_zone, facing=B), who(B, "z_table", facing=A)], [
        take("SH1", [on(A, "left"), on(B, "right")], do("pick_up", A, target=CUP, carry="hand"), kind="scene_change"),
        take("SH2", [on(A, "left"), on(B, "right")], kind="continuous", toward="z_center"),
        take("SH3", [on(A, "left"), on(B, "right")], do("hand_over", A, target=CUP, to=B)),
        take("SH4", [on(B, "right")], do("put_down", B, target=CUP, to="z_table"), toward=B),
        take("SH5", [on(A, "left"), on(B, "right")], kind="cut_out"),
    ], props=[prop(CUP, zone="z_table")])


def test_d_the_cup_is_in_exactly_one_pair_of_hands_in_every_shot():
    graph = _cup()
    plan = _plan(graph, shots=t.direction_shots(graph, SH1={"asset_ids": [f"ITEM:{CUP}"]}), sheets=t.assets(A, B, items=(CUP,)))
    assert _codes(plan) == []
    _matches_the_oracle(graph, plan)
    held = {s["shotId"]: {a["id"]: [h["id"] for h in a["holding"]] for a in s["actors"]} for s in _scene(plan)["shots"]}
    assert held == {"SH1": {A: [], B: []}, "SH2": {A: [CUP], B: []}, "SH3": {A: [CUP], B: []},
                    "SH4": {A: [], B: [CUP]}, "SH5": {A: [], B: []}}
    assert _actor(_shot(plan, "SH2"), A)["holding"] == [{"id": CUP, "label": "a tea cup", "carry": "hand"}]


def test_d_handing_over_across_the_room_is_named():
    graph = reply("S1", [who(A, "z_window", facing=B, holding=[CUP]), who(B, "z_table", facing=A)], [
        take("SH1", [on(A, "left"), on(B, "right")], do("hand_over", A, target=CUP, to=B), kind="scene_change")],
        props=[prop(CUP, holder=A, carry="hand")])
    plan = _plan(graph)
    assert _codes(plan) == [("CONTACT_FROM_AFAR", "SH1", A)]
    assert plan["findings"][0]["detail"] == {"other": B, "verb": "hand_over", "distance": "same_room"}
    # The engine allows contact anywhere inside one room, so nothing else catches it.
    assert t.record(graph)["stateValidation"]["status"] == "accepted"


def test_d_walking_over_first_makes_it_possible():
    graph = reply("S1", [who(A, "z_window", facing=B, holding=[CUP]), who(B, "z_table", facing=A)], [
        take("SH1", [on(A, "left"), on(B, "right")], do("move", A, to="z_table"), do("hand_over", A, target=CUP, to=B),
             kind="scene_change")], props=[prop(CUP, holder=A, carry="hand")])
    plan = _plan(graph)
    assert _codes(plan) == []
    _matches_the_oracle(graph, plan)


def test_d_an_object_the_actor_cannot_reach_never_moves():
    graph = _cup(a_zone="z_window")
    plan = _plan(graph)
    assert [c["applied"] for c in _shot(plan, "SH1")["changes"]] == [False]
    assert all(a["holding"] == [] for s in _scene(plan)["shots"] for a in s["actors"])
    assert "NOT_REACHABLE" in str(t.record(graph)["stateValidation"]["findings"])


def test_d_an_item_the_shot_shows_but_staging_never_placed():
    graph = _talk([on(A, "left"), on(B, "right")])
    shots = t.direction_shots(graph, SH2={"asset_ids": [f"ITEM:{CUP}"]}, SH3={"asset_ids": [f"ITEM:{CUP}"]})
    assert _codes(_plan(graph, shots=shots, sheets=t.assets(A, B, items=(CUP,)))) == [("ITEM_NOT_STAGED", "SH2", CUP)]


# --- E: three actors -----------------------------------------------------------------------------------------------

TRIO = [who(A, "z_center", facing=B), who(B, "z_center", facing=A), who(C, "z_window", facing=A)]


def test_e_three_actors_each_pair_related_and_each_shot_shows_who_it_shows():
    graph = reply("S1", TRIO, [
        take("SH1", [on(A, "left"), on(B, "right"), on(C, "center", "back")], kind="establishing"),
        take("SH2", [on(A, "left"), on(B, "right")]),
        take("SH3", [on(C, "center")], toward=C, kind="reaction")])
    plan = _plan(graph, scene=t.script_scene(actors=(A, B, C)))
    assert _codes(plan) == []
    _matches_the_oracle(graph, plan)
    assert _shot(plan, "SH1")["relations"] == [
        {"a": A, "b": B, "distance": "same_area", "facing": "each_other"},
        {"a": A, "b": C, "distance": "same_room", "facing": "b_to_a"},
        {"a": B, "b": C, "distance": "same_room", "facing": "neither"}]
    assert [[a["id"] for a in s["actors"] if a["inFrame"]] for s in _scene(plan)["shots"]] == [[A, B, C], [A, B], [C]]


def test_e_a_third_person_who_is_not_there_is_not_shown():
    people = [*TRIO[:2], who(C, None, present=False)]
    graph = reply("S1", people, [take("SH1", [on(A, "left"), on(B, "right"), on(C, "center", "back")], kind="scene_change",
                                      toward=C)])
    assert _codes(_plan(graph, scene=t.script_scene(actors=(A, B, C)))) == [
        ("CAMERA_TARGET_ABSENT", "SH1", C), ("IN_FRAME_ABSENT", "SH1", C)]


def test_e_an_unknown_figure_in_the_frame_is_named():
    graph = reply("S1", TRIO[:2], [take("SH1", [on(A, "left"), on(B, "right"), on("C_NOBODY")], kind="scene_change")])
    assert _codes(_plan(graph)) == [("IN_FRAME_UNKNOWN", "SH1", "C_NOBODY")]


def test_e_a_witness_across_the_room_who_never_reacts():
    shout = do("push", A, target=B, salience="high")
    graph = reply("S1", TRIO, [
        take("SH1", [on(A, "left"), on(B, "right")], shout, kind="scene_change", acting=[act(A), act(B)])])
    plan = _plan(graph, scene=t.script_scene(actors=(A, B, C)))
    assert _codes(plan) == [("REACTION_MISSING", "SH1", C)]
    # v1's own rule needs the same zone, so a witness in another part of the room is never asked to react.
    assert not [v for v in sg.check_performance(copy.deepcopy(graph)) if v["code"] == "MISSING_REACTION" and C in v["message"]]


@pytest.mark.parametrize("where", ["same", "next"])
def test_e_a_reaction_in_this_shot_or_the_next_is_enough(where):
    react = act(C, "witness", intensity=4, gaze=A, reacts_to="SH1#0")
    graph = reply("S1", TRIO, [
        take("SH1", [on(A, "left"), on(B, "right"), *([on(C, "center", "back")] if where == "same" else [])],
             do("push", A, target=B, salience="high"), kind="scene_change",
             acting=[act(A), act(B), *([react] if where == "same" else [])]),
        take("SH2", [on(C, "center")], toward=C, kind="reaction", acting=[react if where == "next" else act(C)])])
    assert _codes(_plan(graph, scene=t.script_scene(actors=(A, B, C)))) == []


def test_e_an_actor_the_script_names_but_staging_leaves_out():
    graph = reply("S1", TALK, [take("SH1", [on(A, "left"), on(B, "right")], kind="scene_change")])
    assert _codes(_plan(graph, scene=t.script_scene(actors=(A, B, C)))) == [("ACTOR_NOT_STAGED", None, C)]


# --- F: crossing the room over several shots --------------------------------------------------------------------------


def test_f_a_character_crosses_the_room_shot_by_shot():
    graph = reply("S1", [who(A, "z_entrance", facing="obj_window"), who(B, "z_sofa", facing=A)], [
        take("SH1", [on(A, "left"), on(B, "right")], do("move", A, to="z_center"), kind="establishing", toward="z_center"),
        take("SH2", [on(A, "center")], do("move", A, to="z_window"), toward=A),
        take("SH3", [on(A, "center")], do("turn", A, target=B), toward=A)])
    plan = _plan(graph)
    assert _codes(plan) == []
    _matches_the_oracle(graph, plan)
    path = [(c["from"], c["to"]) for s in _scene(plan)["shots"] for c in s["changes"] if c["kind"] == "move"]
    assert path == [("z_entrance", "z_center"), ("z_center", "z_window")]
    assert [_actor(s, A)["zone"] for s in _scene(plan)["shots"]] == ["z_entrance", "z_center", "z_window"]


def test_f_a_jump_at_a_cut_with_no_reason_is_not_applied():
    graph = reply("S1", TALK, [
        take("SH1", [on(A, "left"), on(B, "right")], kind="scene_change"),
        take("SH2", [on(A, "left"), on(B, "right")], do("reblock", None, reason="cut_new_setup", characters=[
            {"entity_id": A, "zone": "z_window", "posture": None, "facing": None, "movement": None}]))])
    plan = _plan(graph)
    assert _shot(plan, "SH2")["changes"][0]["applied"] is False
    assert _actor(_shot(plan, "SH2"), A)["zone"] == "z_entrance"


def test_f_a_wall_is_never_walked_through():
    graph = reply("S1", TALK, [take("SH1", [on(A, "left"), on(B, "right")], do("move", A, to="ext_z_entrance"),
                                    kind="scene_change")])
    plan = _plan(graph)
    change = _shot(plan, "SH1")["changes"][0]
    assert change["applied"] is False and _shot(plan, "SH1")["end"] == []


# --- G: a reaction shot ---------------------------------------------------------------------------------------------


def _reaction(first_frame, second=None, toward=B, acting=None):
    shots = [take("SH1", first_frame, do("push", B, target=A, salience="high"), toward=toward, kind="scene_change",
                  acting=acting or [act(A, "reactor", intensity=4, gaze=B, reacts_to="SH1#0"), act(B, gaze=A)])]
    if second:
        shots.append(take("SH2", second, toward=A, kind="reaction", acting=[act(A, "reactor", gaze=B)]))
    return reply("S1", [who(A, "z_center", facing=B), who(B, "z_center", facing=A)], shots)


OVER_THE_SHOULDER = [on(A, "left", "fore"), on(B, "right", "mid")]


def test_g_a_reaction_filmed_from_behind_and_never_shown_is_named():
    plan = _plan(_reaction(OVER_THE_SHOULDER))
    assert _actor(_shot(plan, "SH1"), A)["view"] == "back"
    assert _codes(plan) == [("FACE_HIDDEN", "SH1", A)]


def test_g_the_next_shot_showing_the_face_is_enough():
    plan = _plan(_reaction(OVER_THE_SHOULDER, [on(A, "left", "mid")]))
    assert _codes(plan) == []
    assert _actor(_shot(plan, "SH2"), A)["view"] == "unknown"  # the camera is on them; which side is not in the data


def test_g_a_reaction_out_of_the_frame_is_named():
    assert _codes(_plan(_reaction([on(B, "center")]))) == [("REACTION_OFF_SCREEN", "SH1", A)]


@pytest.mark.parametrize("acting", [
    [act(A, "reactor", intensity=2, gaze=B, reacts_to="SH1#0"), act(B, gaze=A)],  # a small reaction
    [act(A, "actor", intensity=4, gaze=B, reacts_to="SH1#0"), act(B, gaze=A)],  # the one acting
])
def test_g_only_a_strong_reaction_of_someone_reacting_is_asked_for(acting):
    assert _codes(_plan(_reaction(OVER_THE_SHOULDER, acting=acting)), "FACE_HIDDEN", "REACTION_OFF_SCREEN") == []


def test_g_a_scripted_action_nobody_can_see_is_named_but_a_line_may_be_heard():
    graph = _talk([on(A, "left"), on(B, "right")])
    for kind, expected in (("action", [("ACTOR_OFF_SCREEN", "SH2", A)]), ("reaction", [("ACTOR_OFF_SCREEN", "SH2", A)]),
                           ("dialogue", [])):
        scene = t.script_scene(kind=kind)
        # SH3 shows A, so the note in SH2 is only a problem when the next shot does not.
        shots = t.direction_shots(graph, SH2={"acting": [{"actor_ref": A, "beat_id": "S1_B01", "instruction": "x"}]})
        assert _codes(_plan(graph, scene=scene, shots=shots)) == []
        alone = reply("S1", TALK, [take("SH1", [on(A, "left"), on(B, "right")], kind="scene_change"),
                                   take("SH2", [on(B, "right")], toward=B, kind="shot_reverse_shot")])
        shots = t.direction_shots(alone, SH2={"acting": [{"actor_ref": A, "beat_id": "S1_B01", "instruction": "x"}]})
        assert _codes(_plan(alone, scene=scene, shots=shots)) == expected


def test_g_the_faces_the_director_asked_for_are_staged():
    graph = _reaction(OVER_THE_SHOULDER, [on(A, "left", "mid")])
    reading = {"shots": [{"shot_id": "SH1", "take": {"faces_seen": [A, B]}}, {"shot_id": "SH2", "take": {"faces_seen": [B]}}]}
    plan = _plan(graph, reading=reading)
    assert _codes(plan) == [("FACE_NOT_STAGED", "SH1", A), ("FACE_NOT_STAGED", "SH2", B)]
    assert [f.get("detail") for f in plan["findings"]] == [{"view": "back"}, None]


def test_g_a_face_that_arrives_in_the_shot_is_not_missing():
    graph = _entering(do("open", B, target="obj_door"), do("enter", A, to="z_entrance"), frame=[on(A, "left"), on(B, "right")])
    assert _codes(_plan(graph, reading={"shots": [{"shot_id": "SH1", "take": {"faces_seen": [A]}}]})) == []
    # B faces the closed door the camera is aimed at, so the camera is behind them: that face is missing.
    assert _codes(_plan(graph, reading={"shots": [{"shot_id": "SH1", "take": {"faces_seen": [A, B]}}]})) == [
        ("FACE_NOT_STAGED", "SH1", B)]


def test_g_looking_at_someone_who_is_not_there():
    graph = reply("S1", WAITING, [take("SH1", [on(B, "right")], kind="scene_change", acting=[act(B, gaze=A)])])
    assert _codes(_plan(graph)) == [("GAZE_TARGET_ABSENT", "SH1", B)]
    coming = reply("S1", WAITING, [take("SH1", [on(B, "right")], do("open", B, target="obj_door"),
                                        do("enter", A, to="z_entrance"), kind="scene_change", acting=[act(B, gaze=A)])])
    assert _codes(_plan(coming)) == []


def test_g_a_body_left_facing_the_wrong_way_is_named_once_with_its_shots():
    people = [who(A, "z_center", facing="obj_window"), who(B, "z_sofa", facing=A)]
    acting = [act(A, gaze=B), act(B, gaze=A)]
    graph = reply("S1", people, [take(f"SH{i}", [on(A, "left"), on(B, "right")], acting=acting,
                                      kind="scene_change" if i == 1 else "cut_in") for i in (1, 2)])
    plan = _plan(graph)
    assert _codes(plan) == [("FACING_LEFT_BEHIND", "SH1", A)]
    assert plan["findings"][0]["detail"] == {"facing": "obj_window", "other": B, "shots": ["SH1", "SH2"]}


@pytest.mark.parametrize("facing", [B, "z_sofa", "obj_sofa", "up", "the camera"])
def test_g_facing_the_person_their_area_or_a_plain_direction_is_fine(facing):
    people = [who(A, "z_center", facing=facing), who(B, "z_sofa", facing=A)]
    graph = reply("S1", people, [take("SH1", [on(A, "left"), on(B, "right")], acting=[act(A, gaze=B), act(B, gaze=A)],
                                      kind="scene_change")])
    assert _codes(_plan(graph)) == []


def test_g_facing_the_open_door_someone_stands_behind_is_facing_them():
    people = [who(A, "z_entrance", facing="obj_door"), who(B, "ext_z_entrance", facing="obj_door")]
    graph = reply("S1", people, [take("SH1", [on(A, "left", "fore"), on(B, "center", "mid")], toward="obj_door",
                                      acting=[act(A, gaze=B), act(B, gaze=A)], kind="scene_change")], door="open")
    plan = _plan(graph)
    assert _codes(plan) == []
    assert (_actor(_shot(plan, "SH1"), A)["view"], _actor(_shot(plan, "SH1"), B)["view"]) == ("back", "front")
    assert _shot(plan, "SH1")["relations"] == [{"a": A, "b": B, "distance": "across_opening", "facing": "each_other"}]


# --- H: the camera reverses -------------------------------------------------------------------------------------------


def _reversal(*, move="static", kind="cut_in", angle="eye", second_move="static", event=None):
    return reply("S1", TALK, [
        take("SH1", [on(A, "left"), on(B, "right")], *([event] if event else []), kind="scene_change", move=second_move),
        take("SH2", [on(A, "right"), on(B, "left")], kind=kind, move=move, angle=angle)])


@pytest.mark.parametrize(("change", "reason"), [
    ({"move": "track"}, "camera_moves"), ({"move": "pan"}, "camera_moves"), ({"move": "handheld"}, "camera_moves"),
    ({"second_move": "track"}, "camera_moves"), ({"kind": "establishing"}, "establishing"),
    ({"kind": "time_skip"}, "time_skip"), ({"event": do("move", A, to="z_sofa")}, "actor_moved"),
])
def test_h_a_planned_reversal_is_explained_not_flagged(change, reason):
    plan = _plan(_reversal(**change))
    assert _codes(plan) == []
    assert [x["reason"] for x in _shot(plan, "SH2")["axis"]] == [reason]


@pytest.mark.parametrize("change", [{}, {"move": "dolly_in"}, {"move": "tilt"}, {"kind": "shot_reverse_shot"}])
def test_h_an_unexplained_reversal_is_flagged(change):
    plan = _plan(_reversal(**change))
    assert _codes(plan) == [("AXIS_CROSSED", "SH2", A)] and "axis" not in _shot(plan, "SH2")


def test_h_a_shot_from_above_resets_the_sides_for_the_one_after_it():
    graph = reply("S1", TALK, [take("SH1", [on(A, "left"), on(B, "right")], kind="scene_change"),
                               take("SH2", [on(A, "right"), on(B, "left")], angle="top"),
                               take("SH3", [on(A, "right"), on(B, "left")])])
    plan = _plan(graph)
    assert _codes(plan) == [] and [x["reason"] for x in _shot(plan, "SH3")["axis"]] == ["neutral_shot"]


def test_h_after_a_planned_reversal_the_new_sides_are_the_ones_to_keep():
    graph = _reversal(move="track")
    graph["scene"]["shots"].append(take("SH3", [on(A, "right"), on(B, "left")]))
    assert _codes(_plan(graph)) == []
    graph["scene"]["shots"].append(take("SH4", [on(A, "left"), on(B, "right")]))
    assert _codes(_plan(graph)) == [("AXIS_CROSSED", "SH4", A)]


def test_h_two_people_at_the_same_place_in_the_picture_say_nothing_about_sides():
    graph = reply("S1", TALK, [take("SH1", [on(A, "left"), on(B, "right")], kind="scene_change"),
                               take("SH2", [on(A, "center", "fore"), on(B, "center", "back")]),
                               take("SH3", [on(A, "left"), on(B, "right")])])
    assert _codes(_plan(graph)) == []


@pytest.mark.parametrize(("a", "b", "expected"), [
    (on(A, "left", "fore"), on(B, "right", "mid"), "back"), (on(A, "left", "mid"), on(B, "right", "mid"), "side"),
    (on(A, "left", "back"), on(B, "right", "mid"), "front"), (on(A, "left", "fore"), None, "unknown")])
def test_h_a_view_follows_from_depth_and_only_from_it(a, b, expected):
    graph = reply("S1", TALK, [take("SH1", [a, *([b] if b else [])], toward=B, kind="scene_change")])
    assert _actor(_shot(_plan(graph), "SH1"), A)["view"] == expected


@pytest.mark.parametrize(("facing", "angle", "depth", "expected"), [
    ("away from the camera", "eye", "mid", "back"), ("the camera", "eye", "mid", "front"), ("obj_window", "eye", "fore", "unknown"),
    ("z_window", "eye", "fore", "back"), ("z_window", "eye", "mid", "unknown"), ("z_window", "pov", "fore", "unknown")])
def test_h_a_view_of_someone_alone(facing, angle, depth, expected):
    graph = reply("S1", [who(A, "z_center", facing=facing), who(B, "z_sofa", facing=A)],
                  [take("SH1", [on(A, "center", depth)], toward="z_window", angle=angle, kind="scene_change")])
    assert _actor(_shot(_plan(graph), "SH1"), A)["view"] == expected


def test_h_someone_behind_a_door_that_opens_later_is_not_in_the_first_picture():
    """As recorded on the real model: the shot lists the visitor in the frame, and the door opens only during it."""
    people = [who(A, "z_center", facing="obj_door"), who(B, "ext_z_entrance", facing="obj_door")]

    def shown(frame, door="closed"):
        graph = reply("S1", people, [take("SH1", frame, do("move", A, to="z_entrance"), do("open", A, target="obj_door"),
                                          toward="obj_door", kind="scene_change")], door=door)
        plan = _plan(graph)
        assert _codes(plan) == []
        return {a["id"]: a["behind"] for a in _shot(plan, "SH1")["actors"]}
    assert shown([on(A, "left", "fore"), on(B, "center")]) == {A: None, B: "obj_door"}
    assert shown([on(A, "left"), on(B, "center", "fore")]) == {A: "obj_door", B: None}  # the camera is outside
    assert shown([on(A, "left"), on(B, "center")]) == {A: None, B: None}  # which side the camera is on is not known
    assert shown([on(A, "left", "fore"), on(B, "center")], door="ajar") == {A: None, B: None}
    assert shown([on(A, "left", "fore")]) == {A: None, B: None}  # not in the frame at all


def test_h_through_a_closed_door_only_the_camera_s_side_is_seen_from_behind():
    people = [who(A, "z_entrance", facing="obj_door"), who(B, "ext_z_entrance", facing="obj_door")]
    both = reply("S1", people, [take("SH1", [on(A, "left", "fore"), on(B, "center")], do("open", A, target="obj_door"),
                                     toward="obj_door", kind="scene_change")])
    plan = _plan(both)
    assert (_actor(_shot(plan, "SH1"), A)["view"], _actor(_shot(plan, "SH1"), B)["view"]) == ("back", "unknown")
    assert _codes(plan) == []  # the door opens in the shot
    alone = reply("S1", people, [take("SH1", [on(A, "left")], toward="obj_door", kind="scene_change")])
    assert _actor(_shot(_plan(alone), "SH1"), A)["view"] == "back"
    shut = reply("S1", people, [take("SH1", [on(A, "left", "fore"), on(B, "center")], toward="obj_door", kind="scene_change")])
    assert _codes(_plan(shut)) == [("BEHIND_CLOSED_DOOR", "SH1", B)]


# --- I: continuity over many shots --------------------------------------------------------------------------------------


def _long(**changes):
    people = [who(A, "z_center", facing=B, holding=[CUP]), who(B, "z_sofa", facing=A, posture="sitting",
                                                               interaction={"with": "obj_sofa", "kind": "sitting_on"})]
    shots = [take("SH1", [on(A, "left"), on(B, "right")], kind="scene_change")]
    shots += [take(f"SH{i}", [on(A, "left"), on(B, "right")], kind="continuous") for i in range(2, 7)]
    for shot_id, change in changes.items():
        shot = next(s for s in shots if s["shot_id"] == shot_id)
        for key, value in change.items():
            shot["camera" if key == "camera" else key] = {**shot["camera"], **value} if key == "camera" else value
    return reply("S1", people, shots, props=[prop(CUP, holder=A, carry="hand")])


def test_i_place_orientation_and_held_item_hold_over_six_shots():
    graph = _long()
    plan = _plan(graph)
    assert _codes(plan) == []
    _matches_the_oracle(graph, plan)
    rows = [[(a["id"], a["zone"], a["posture"], a["facing"], [h["id"] for h in a["holding"]]) for a in s["actors"]]
            for s in _scene(plan)["shots"]]
    assert len(rows) == 6 and all(r == [(A, "z_center", "standing", B, [CUP]), (B, "z_sofa", "sitting", A, [])] for r in rows)


def test_i_a_continuous_shot_cannot_change_the_setup_or_a_side():
    assert _codes(_plan(_long(SH4={"camera": {"size": "CU"}}))) == [("CONTINUOUS_SETUP_CHANGED", "SH4", None),
                                                                   ("CONTINUOUS_SETUP_CHANGED", "SH5", None)]
    jumped = _plan(_long(SH4={"in_frame": [on(A, "right")]}, SH5={"in_frame": [on(A, "right")]}, SH6={"in_frame": [on(A, "right")]}))
    assert _codes(jumped) == [("CONTINUOUS_SIDE_JUMP", "SH4", A)]


def test_i_a_moving_camera_or_a_step_explains_a_continuous_change():
    moving = _long(SH3={"camera": {"move": "track"}}, SH4={"camera": {"size": "CU"}, "in_frame": [on(A, "right")]},
                   SH5={"camera": {"size": "CU"}, "in_frame": [on(A, "right")]}, SH6={"camera": {"size": "CU"}, "in_frame": [on(A, "right")]})
    assert _codes(_plan(moving)) == []
    stepped = _long(SH3={"events": [do("move", A, to="z_table")]}, SH4={"in_frame": [on(A, "right")]},
                    SH5={"in_frame": [on(A, "right")]}, SH6={"in_frame": [on(A, "right")]})
    assert _codes(_plan(stepped)) == []


# --- J: scene to scene ----------------------------------------------------------------------------------------------------


class _Calls:
    """A fake staging call: one canned reply per scene. Records every payload."""

    def __init__(self, **replies):
        self.replies, self.payloads = replies, {}

    async def __call__(self, payload, scene_id, attempt):
        self.payloads[(scene_id, attempt)] = copy.deepcopy(payload)
        return copy.deepcopy(self.replies[scene_id])


async def _episode(first, second, next_scene):
    script = {"scenes": [t.script_scene("S1"), next_scene]}
    shots = [*t.direction_shots(first), *t.direction_shots(second)]
    calls = _Calls(S1=first, S2=second)
    graphs = await rc3_staging.stage_scenes(script=script, direction={"shots": shots}, assets=t.assets(A, B), paragraphs=[],
                                            call_pass=calls, with_time=True, v4=rc3_staging.V4Staging(rooms=ROOMS))
    stored = {**t.doc(shots=shots), "sceneGraphs": graphs}
    return calls, blocking.plan(stored, script, ROOMS)


def _crossing():
    return reply("S1", [who(A, "z_entrance", facing=B, holding=[CUP]), who(B, "z_sofa", facing=A)], [
        take("SH1", [on(A, "left"), on(B, "right")], do("move", A, to="z_center"), kind="scene_change")],
        props=[prop(CUP, holder=A, carry="hand")])


def _next(zone="z_center"):
    return reply("S2", [who(A, zone, facing=B, holding=[CUP]), who(B, "z_sofa", facing=A)],
                 [take("SH2", [on(A, "left"), on(B, "right")], kind="cut_in")], props=[prop(CUP, holder=A, carry="hand")])


@pytest.mark.asyncio
async def test_j_the_next_scene_starts_where_the_last_one_ended():
    calls, plan = await _episode(_crossing(), _next(), t.script_scene("S2", time="직후"))
    start = {c["entity_id"]: c for c in calls.payloads[("S2", 1)]["initial_state"]["characters"]}
    assert (start[A]["zone"], start[A]["carrying"][0]["prop_id"]) == ("z_center", CUP)  # what staging was told
    assert _scene(plan, "S2")["start"]["mode"] == "none" and _scene(plan, "S2")["start"]["changes"] == []
    assert _actor(_shot(plan, "SH2", "S2"), A)["zone"] == "z_center"
    assert [h["id"] for h in _actor(_shot(plan, "SH2", "S2"), A)["holding"]] == [CUP]
    assert _codes(plan) == []


@pytest.mark.asyncio
async def test_j_a_start_that_contradicts_the_last_scene_is_never_taken():
    calls, plan = await _episode(_crossing(), _next("z_window"), t.script_scene("S2", time="직후"))
    assert ("S2", 2) in calls.payloads  # the engine asked for a repair; the fake repeats itself, so it waits for an answer
    assert _actor(_shot(plan, "SH2", "S2"), A)["zone"] == "z_center"  # not z_window
    assert _scene(plan, "S2")["start"]["changes"] == []


@pytest.mark.asyncio
async def test_j_time_passing_may_place_people_anew_but_not_empty_their_hands():
    _calls, plan = await _episode(_crossing(), _next("z_window"), t.script_scene("S2", time="다음 날 아침"))
    start = _scene(plan, "S2")["start"]
    assert start["mode"] == "positions" and start["from"] == "S1"
    assert start["changes"] == [{"entity": A, "attribute": "zone", "from": "z_center", "to": "z_window"}]
    assert [h["id"] for h in _actor(_shot(plan, "SH2", "S2"), A)["holding"]] == [CUP]
    assert _codes(plan) == []


def _v1_pair(second, next_scene, opens="cut_in"):
    second["scene"]["shots"][0]["transition_in"]["kind"] = opens
    first = _crossing()
    rooms = {"z_entrance", "z_sofa", "z_window", "z_center"}
    for g in (first, second):
        g["scene"]["geography"]["zones"] = [{"zone_id": z, "description": z} for z in sorted(rooms)]
    stored = t.doc((first, {"graph": first, "violations": [], "error": None}), (second, {"graph": second, "violations": [], "error": None}))
    return blocking.plan(stored, {"scenes": [t.script_scene("S1"), next_scene]}, None)


def test_j_on_the_old_path_a_jump_between_scenes_is_named():
    plan = _v1_pair(_next("z_window"), t.script_scene("S2"))
    assert _codes(plan) == [("SCENE_START_CHANGED", None, A)]
    assert plan["findings"][0]["detail"] == {"attribute": "zone", "was": "z_center", "now": "z_window", "previous": "S1"}
    assert _codes(_v1_pair(_next(), t.script_scene("S2"))) == []


@pytest.mark.parametrize("change", [{"opens": "time_skip"}, {"next_scene": t.script_scene("S2", place=YARD)},
                                    {"next_scene": t.script_scene("S2", time="밤")}])
def test_j_a_skip_another_place_or_another_time_may_reset_the_room(change):
    assert _codes(_v1_pair(_next("z_window"), **{"next_scene": t.script_scene("S2"), **change})) == []


def test_j_a_dream_between_two_scenes_does_not_break_the_present():
    first, dream, third = _crossing(), reply("S2", [who(A, "z_window", facing=B), who(B, "z_table", facing=A)],
                                             [take("SHD", [on(A, "left"), on(B, "right")], kind="dream_enter")]), _next("z_window")
    third["scene"]["scene_id"] = "S3"
    scenes = [(g, {"graph": g, "violations": [], "error": None}) for g in (first, dream, third)]
    for g in (first, dream, third):
        g["scene"]["geography"]["zones"] = [{"zone_id": z, "description": z} for z in ("z_entrance", "z_sofa", "z_window", "z_center", "z_table")]
    stored = t.doc(*scenes, sceneTimelines={"S2": {"timeline": "dream"}})
    plan = blocking.plan(stored, {"scenes": [t.script_scene(s) for s in ("S1", "S2", "S3")]}, None)
    assert _codes(plan) == [("SCENE_START_CHANGED", None, A)]  # S3 against S1, never against the dream
    assert plan["findings"][0]["sceneId"] == "S3" and _scene(plan, "S2")["start"]["from"] is None


# --- what is missing is said, never filled in ----------------------------------------------------------------------------


def test_missing_places_and_directions_are_listed():
    graph = reply("S1", [who(A, None, facing=""), who(B, "z_sofa", facing="op_somewhere")],
                  [take("SH1", [on(A, "left"), on(B, "right")], kind="scene_change")])
    plan = _plan(graph)
    assert _codes(plan) == [("FACING_UNKNOWN", None, A), ("FACING_UNKNOWN", None, B), ("POSITION_UNKNOWN", None, A)]
    assert _actor(_shot(plan, "SH1"), A)["zone"] is None  # unknown, not guessed
    assert _shot(plan, "SH1")["relations"] == [{"a": A, "b": B, "distance": "unknown", "facing": "neither"}]


def test_a_camera_aimed_at_someone_staging_left_out_of_the_frame():
    graph = reply("S1", TALK, [take("SH1", [on(A, "left")], toward=B, kind="scene_change")])
    assert _codes(_plan(graph)) == [("CAMERA_TARGET_NOT_IN_FRAME", "SH1", B)]


def test_a_shot_or_a_scene_with_no_staging_is_named():
    graph = _talk([on(A, "left"), on(B, "right")])
    shots = [*t.direction_shots(graph), {"shot_id": "SH9", "scene_id": "S1", "acting": [], "asset_ids": []}]
    assert _codes(_plan(graph, shots=shots)) == [("SHOT_NOT_STAGED", "SH9", None)]
    failed = blocking.plan({**t.doc(shots=t.direction_shots(graph)), "sceneGraphs": {"S1": {"graph": None, "error": "timeout"}}},
                           {"scenes": [t.script_scene()]})
    assert _codes(failed) == [("SCENE_NOT_STAGED", None, None)] and failed["scenes"] == [{"sceneId": "S1", "status": "failed", "shots": []}]


def test_a_state_that_cannot_be_read_hides_only_its_own_scene():
    first, second = _talk([on(A, "left"), on(B, "right")]), _next()
    good, bad = t.record(first), t.record(second, t.script_scene("S2"))
    bad["graph"]["stamp"]["reader"].pop("entry")
    plan = blocking.plan(t.doc((first, good), (second, bad)), {"scenes": [t.script_scene("S1"), t.script_scene("S2")]}, ROOMS)
    assert [(s["sceneId"], s["status"]) for s in plan["scenes"]] == [("S1", "ok"), ("S2", "state_unavailable")]
    assert _codes(plan) == [("SCENE_NOT_STAGED", None, None)]


def test_a_stamped_scene_is_read_by_its_own_engine_registered_or_not_and_never_by_v1(monkeypatch):
    """Owner decision of 2026-11-25: the plan needs no setting, so not the one that registers the v2 readers either."""
    graph = _talk([on(A, "left"), on(B, "right")])
    stored, script = t.doc((graph, t.record(graph))), {"scenes": [t.script_scene()]}
    registered = blocking.plan(stored, script, ROOMS)
    assert [s["status"] for s in registered["scenes"]] == ["ok"]
    assert (v2._READERS["initial_state"], v2._READERS["walk"]) == blocking._engine(stored["sceneGraphs"]["S1"]["graph"])
    sg._V2_READERS.clear()

    def v1(*_args, **_kwargs):
        raise AssertionError("a stamped graph reached the v1 reader")

    monkeypatch.setattr(sg, "initial_state", v1)
    monkeypatch.setattr(sg, "walk", v1)
    assert blocking.plan(stored, script, ROOMS) == registered
    assert sg._V2_READERS == {}  # nothing was registered: every other reader still fails closed


def test_a_stamp_this_engine_does_not_know_is_still_never_read():
    graph = _talk([on(A, "left"), on(B, "right")])
    stored = t.doc((graph, t.record(graph)))
    stored["sceneGraphs"]["S1"]["graph"]["stamp"]["stateModel"] = "rc9.9"
    for clear in (False, True):
        if clear:
            sg._V2_READERS.clear()
        assert [s["status"] for s in blocking.plan(stored, {"scenes": [t.script_scene()]})["scenes"]] == ["state_unavailable"]


def test_the_layout_comes_from_the_room_and_says_what_it_does_not_know():
    graph = _talk([on(A, "left"), on(B, "right")])
    layout = _scene(_plan(graph))["layout"]
    assert (layout["source"], layout["roomId"], layout["layoutVersion"], layout["gaps"]) == (
        "room", "room_t", 2, [])  # the middle of the room has nothing in it, so it needs no wall
    assert {z["id"]: z.get("wall") for z in layout["zones"]} == {
        "z_entrance": "W", "z_sofa": "E", "z_window": "N", "z_table": "S", "z_center": None, "ext_z_entrance": None}
    assert [z["id"] for z in layout["zones"] if z["outside"]] == ["ext_z_entrance"]
    assert [(o["id"], o["between"], o["state"]) for o in layout["openings"]] == [("obj_door", ["z_entrance", "ext_z_entrance"], "closed")]
    assert _scene(_plan(graph, rooms=None))["layout"]["gaps"] == ["ROOM_NOT_READ"]
    for object_id, wall, gaps in (("obj_door", None, ["ZONE_WITHOUT_WALL:z_entrance"]), ("obj_sofa", "up", ["ZONE_WITHOUT_WALL:z_sofa"])):
        loose = copy.deepcopy(ROOMS)
        next(o for o in loose[PLACE]["version"]["objects"] if o["objectId"] == object_id)["against"] = wall
        assert _scene(_plan(graph, rooms=loose))["layout"]["gaps"] == gaps
    bare_walls = copy.deepcopy(ROOMS)
    for o in bare_walls[PLACE]["version"]["objects"]:
        o["against"] = None
    assert _scene(_plan(graph, rooms=bare_walls))["layout"]["gaps"] == ["NO_WALLS"]
    other = copy.deepcopy(ROOMS)
    other[PLACE]["roomId"] = "room_other"  # the place's room was swapped since staging: its walls are not this scene's
    assert _scene(_plan(graph, rooms=other))["layout"]["gaps"] == ["ROOM_NOT_READ"]
    bare = reply("S1", [who(A, "z_a", facing=B), who(B, "z_b", facing=A)], [take("SH1", [on(A, "left"), on(B, "right")], kind="scene_change")],
                 zones=["z_a", "z_b"], door="", openings=[{"opening_id": "o1", "between": ["z_a", "z_b"], "description": "a gate"}])
    layout = _scene(_plan(bare, v1=True))["layout"]
    assert (layout["source"], layout["gaps"], [z["id"] for z in layout["zones"]]) == ("staging", ["NO_ROOM"], ["z_a", "z_b"])
    assert [(o["id"], o["label"]) for o in layout["openings"]] == [("o1", "a gate")]


def test_without_a_room_two_areas_are_never_assumed_to_share_one():
    bare = reply("S1", [who(A, "z_a", facing=B, holding=[CUP]), who(B, "z_b", facing=A)],
                 [take("SH1", [on(A, "left"), on(B, "right")], do("hand_over", A, target=CUP, to=B), do("exit", A), kind="scene_change")],
                 zones=["z_a", "z_b"], door="", props=[prop(CUP, holder=A)])
    plan = _plan(bare, v1=True)
    assert _codes(plan) == [] and _shot(plan, "SH1")["relations"][0]["distance"] == "unknown"


def test_a_direction_edited_after_staging_is_planned_as_staged_and_says_so():
    graph = _talk([on(A, "left"), on(B, "right")])
    stored = {**t.doc((graph, t.record(graph))), "sceneGraphDigest": "older"}
    plan = blocking.plan(stored, {"scenes": [t.script_scene()]}, ROOMS)
    assert plan["current"] is False and _scene(plan)["status"] == "ok"


@pytest.mark.parametrize("empty", [None, {}, {"direction": None, "sceneGraphs": None, "assets": None, "reading": None}])
def test_an_empty_direction_is_an_empty_plan(empty):
    assert blocking.plan(empty, None) == {"version": 1, "current": False, "scenes": [], "findings": [], "counts": {}}


# --- what the mutation run asked for --------------------------------------------------------------------------------------


def _side(answer=None, **cross):
    """A crosses the open door to the outside, which the engine holds for the owner (D10 S2)."""
    graph = reply("S1", [who(A, "z_entrance", facing="obj_door"), who(B, "z_sofa", facing=A)],
                  [take("SH1", [on(A, "left"), on(B, "right")], do("cross", A, target="obj_door", **cross), kind="scene_change"),
                   take("SH2", [on(B, "right")], toward=B)], door="open")
    scene = t.script_scene()
    base = {"sceneId": "S1", "graph": graph, "room": v2.derive_room(t.bible_room()), "beats": scene["beats"], "release": "all",
            "decisionContinuous": False}
    result = v2.evaluate_scene(base, None)
    if answer:
        item = next(i for i in result["reviewItems"] if i["kind"] == "event")
        rec = {"answerId": "a1", "answer": answer, "inheritedValue": item.get("inherited"), "stagedValue": item.get("staged")}
        result = v2.evaluate_scene(base, None, answers={item["id"]: rec})
    stored = v2.scene_record(graph, result, base={"error": None})
    return blocking.plan(t.doc((graph, stored)), {"scenes": [scene]}, ROOMS)


@pytest.mark.parametrize("cross", [{"to": "ext_z_entrance"}, {}])
def test_a_crossing_waits_for_the_owner_and_then_happens(cross):
    waiting = _side(**cross)
    change = _shot(waiting, "SH1")["changes"][0]
    assert (change["kind"], change["from"], change["to"], change["applied"]) == ("move", "z_entrance", "ext_z_entrance", False)
    assert _actor(_shot(waiting, "SH2"), A)["zone"] == "z_entrance"
    accepted = _side("accept_staged", **cross)
    assert _shot(accepted, "SH1")["changes"][0]["applied"] is True
    assert _actor(_shot(accepted, "SH2"), A)["zone"] == "ext_z_entrance"
    kept = _side("keep_inherited", **cross)
    assert _shot(kept, "SH1")["changes"][0]["applied"] is False and _actor(_shot(kept, "SH2"), A)["zone"] == "z_entrance"


def test_a_crossing_with_no_way_through_from_here_has_no_destination():
    graph = reply("S1", TALK, [take("SH1", [on(A, "left"), on(B, "right")], do("stand", B), do("cross", B, target="obj_door"),
                                    kind="scene_change")], door="open")
    assert [c["to"] for c in _shot(_plan(graph), "SH1")["changes"] if c["verb"] == "cross"] == [None]


@pytest.mark.parametrize(("kind", "distance"), [("hugging", "contact"), ("holding_hands", "contact"), ("talking_to", "same_area")])
def test_two_people_holding_each_other_are_in_contact(kind, distance):
    graph = reply("S1", [who(A, "z_center", facing=B), who(B, "z_center", facing=A, interaction={"with": A, "kind": kind})],
                  [take("SH1", [on(A, "left"), on(B, "right")], kind="scene_change")])
    assert _shot(_plan(graph), "SH1")["relations"][0]["distance"] == distance


@pytest.mark.parametrize(("a_faces", "b_zone", "expected"), [
    (B, "z_sofa", "a_to_b"), ("z_sofa", "z_sofa", "a_to_b"), ("obj_sofa", "z_sofa", "a_to_b"), ("obj_window", "z_sofa", "neither"),
    ("", "z_sofa", "neither"), ("up", "z_sofa", "neither"), ("z_center", "z_center", "neither"), ("obj_door", "z_sofa", "neither"),
    ("obj_door", "ext_z_entrance", "a_to_b")])
def test_who_faces_whom(a_faces, b_zone, expected):
    """A faces B, B's area or something in it; a door counts only for someone on its other side."""
    graph = reply("S1", [who(A, "z_center", facing=a_faces), who(B, b_zone, facing="up")],
                  [take("SH1", [on(A, "left"), on(B, "right")], kind="scene_change")], door="open")
    assert _shot(_plan(graph), "SH1")["relations"][0]["facing"] == expected


def test_holding_someone_else_is_not_contact_with_this_one():
    graph = reply("S1", [who(A, "z_center", facing=B), who(B, "z_center", facing=A, interaction={"with": C, "kind": "hugging"}),
                         who(C, "z_center", facing=B)], [take("SH1", [on(A, "left"), on(B, "right")], kind="scene_change")])
    got = {(r["a"], r["b"]): r["distance"] for r in _shot(_plan(graph), "SH1")["relations"]}
    assert got == {(A, B): "same_area", (A, C): "same_area", (B, C): "contact"}


def test_an_actor_who_arrives_in_the_shot_is_marked_and_has_no_view_yet():
    graph = _entering(do("open", B, target="obj_door"), do("enter", A, to="z_entrance"), frame=[on(A, "left"), on(B, "right")])
    a = _actor(_shot(_plan(graph), "SH1"), A)
    assert (a["present"], a["arriving"], a["inFrame"], a["view"]) == (False, True, True, None)
    b = _actor(_shot(_plan(graph), "SH1"), B)
    assert b["arriving"] is False and _actor(_shot(_plan(graph), "SH2"), A)["arriving"] is False


def test_an_event_the_engine_refused_is_not_a_movement_to_judge():
    """Walking out while seated, unsourced: the engine held it back, so only its own review says why."""
    graph = reply("S1", TALK, [take("SH1", [on(A, "left"), on(B, "right")], do("exit", B, refs=False), kind="scene_change")])
    plan = _plan(graph)
    assert _shot(plan, "SH1")["changes"][0]["applied"] is False and _codes(plan) == []


def test_a_repositioning_at_the_cut_counts_for_reach():
    def graph(zone):
        return reply("S1", [who(A, "z_window", facing=B), who(B, "z_table", facing=A)], [
            take("SH1", [on(A, "left"), on(B, "right")], kind="scene_change"),
            take("SH2", [on(A, "left"), on(B, "right")], do("reblock", None, reason="story_beat", characters=[
                {"entity_id": A, "zone": zone, "posture": None, "facing": B, "movement": None}]), do("hug", A, target=B))])
    assert _codes(_plan(graph("z_table"))) == []
    assert _codes(_plan(graph("z_center"))) == [("CONTACT_FROM_AFAR", "SH2", A)]
    assert _codes(_plan(graph(None))) == [("CONTACT_FROM_AFAR", "SH2", A)]


def test_touching_someone_who_has_just_left_or_a_thing_is_not_judged():
    gone = reply("S1", [who(A, "z_entrance", facing=B), who(B, "z_sofa", facing=A)],
                 [take("SH1", [on(A, "left"), on(B, "right")], do("exit", A), do("push", B, target=A), kind="scene_change")], door="open")
    assert _codes(_plan(gone), "CONTACT_FROM_AFAR") == []
    thing = reply("S1", TALK, [take("SH1", [on(A, "left"), on(B, "right")], do("push", A, target="obj_door"), kind="scene_change")])
    assert _codes(_plan(thing)) == []


def test_what_an_item_a_turn_and_a_door_go_to_is_kept():
    graph = _cup()
    by = {c["verb"]: (c["target"], c["to"]) for s in _scene(_plan(graph))["shots"] for c in s["changes"]}
    assert by["hand_over"] == (CUP, B) and by["put_down"] == (CUP, "z_table") and by["pick_up"] == (CUP, None)
    entering = _entering(do("open", B, target="obj_door", to="ajar"), do("turn", B, to="z_window"))
    by = {c["verb"]: (c["target"], c["to"]) for c in _shot(_plan(entering), "SH1")["changes"]}
    assert by == {"open": ("obj_door", "ajar"), "turn": (None, "z_window")}


def test_a_door_that_opens_and_shuts_in_the_shot_still_shows_who_is_behind_it():
    people = [who(A, "z_entrance", facing="obj_door"), who(B, "ext_z_entrance", facing="obj_door")]

    def graph(*events):
        return reply("S1", people, [take("SH1", [on(A, "left", "fore"), on(B, "center")], *events, toward="obj_door", kind="scene_change")])
    assert _codes(_plan(graph(do("open", A, target="obj_door"), do("close", A, target="obj_door")))) == []
    assert _codes(_plan(graph(do("turn", A, target=B)))) == [("BEHIND_CLOSED_DOOR", "SH1", B)]
    ajar = graph(do("open", A, target="obj_door", to="ajar"))
    assert _codes(_plan(ajar)) == []


def test_turning_in_the_shot_is_not_being_left_facing_away():
    def graph(event):
        return reply("S1", [who(A, "z_center", facing="obj_window"), who(B, "z_sofa", facing=A)],
                     [take(s, [on(A, "left"), on(B, "right")], event, acting=[act(A, gaze=B), act(B, gaze=A)],
                           kind="scene_change" if s == "SH1" else "cut_in") for s in ("SH1", "SH2")])
    assert _codes(_plan(graph(do("turn", A, target=B)))) == []
    assert _codes(_plan(graph(do("turn", B, target=A)))) == [("FACING_LEFT_BEHIND", "SH1", A)]
    assert _codes(_plan(graph(do("move", A, to="z_sofa")))) == []
    assert _codes(_plan(graph(do("stand", A)))) == [("FACING_LEFT_BEHIND", "SH1", A)]


def _looking(facing, *, a="z_center", b="z_sofa", shots=2, rooms=ROOMS, extra=(), door="open", b_facing=A):
    graph = reply("S1", [who(A, a, facing=facing), who(B, b, facing=b_facing), *extra], [
        take(f"SH{i}", [on(A, "left"), on(B, "right")], acting=[act(A, gaze=B), act(B, gaze=A)],
             kind="scene_change" if i == 1 else "cut_in") for i in range(1, shots + 1)], door=door)
    return _codes(_plan(graph, rooms=rooms), "FACING_LEFT_BEHIND")


def test_a_body_is_called_turned_away_only_when_the_walls_say_so():
    left = [("FACING_LEFT_BEHIND", "SH1", A)]
    assert _looking("obj_window") == left and _looking("z_window") == left and _looking("obj_table") == left
    assert _looking("obj_window", shots=1) == []  # one shot may be a glance
    assert _looking("obj_window", rooms=None) == []  # no walls, no judgement
    assert _looking("z_center") == []  # their own area
    assert _looking("z_center", a="z_entrance") == []  # the middle of the room, perhaps on the way to them
    assert _looking("obj_door", a="z_window", b="z_entrance") == []  # the door the other stands at
    assert _looking("obj_door", a="z_window", b="ext_z_entrance") == []  # the door the other stands behind
    assert _looking("obj_door", a="z_window", b="z_sofa") == left
    assert _looking(C, extra=[who(C, "z_sofa", facing=A)]) == [] and _looking(C, extra=[who(C, "z_window", facing=A)]) == []  # a person
    assert _looking("obj_sofa") == [] and _looking("up") == [] and _looking("the camera") == [] and _looking("obj_unknown_thing") == []


def test_someone_whose_place_is_not_known_is_never_called_turned_away():
    for a, b in ((None, "z_sofa"), ("z_center", None)):
        assert _looking("obj_window", a=a, b=b) == []


def test_someone_who_comes_in_and_does_something_big_is_reacted_to():
    graph = reply("S1", WAITING, [take("SH1", [on(B, "right")], do("open", B, target="obj_door"), do("enter", A, to="z_entrance"),
                                       do("push", A, target="obj_door", salience="high"), kind="scene_change", acting=[act(B, gaze=A)])])
    assert _codes(_plan(graph)) == [("REACTION_MISSING", "SH1", B)]
    outside = reply("S1", [who(A, "ext_z_entrance", facing="obj_door"), who(B, "z_sofa", facing="obj_door")], [
        take("SH1", [on(B, "right")], do("push", A, target="obj_door", salience="high"), kind="scene_change", acting=[act(B)])])
    assert _codes(_plan(outside)) == []  # behind a closed door nobody sees it


def test_without_performances_no_reaction_is_asked_for():
    graph = reply("S1", TALK, [take("SH1", [on(A, "left"), on(B, "right")], do("fall", A, salience="high"), kind="scene_change")])
    assert _codes(_plan(graph)) == []


def test_a_performance_of_someone_unknown_is_left_alone_and_one_with_no_strength_is_weak():
    ghost = act("C_NOBODY", "reactor", intensity=5, reacts_to="SH1#0")
    weak = {**act(A, "reactor", gaze=B, reacts_to="SH1#0"), "intensity": None}
    graph = _reaction(OVER_THE_SHOULDER, acting=[ghost, weak, act(B, gaze=A)])
    assert _codes(_plan(graph)) == []


@pytest.mark.parametrize("event", [
    do("reblock", None, reason="story_beat", characters=[{"entity_id": A, "zone": "z_center", "posture": None, "facing": B, "movement": None}]),
    do("reblock", None, reason="story_beat", characters=[{"entity_id": A, "zone": None, "posture": "kneeling", "facing": B, "movement": None}]),
    do("reblock", None, reason="story_beat", characters=[{"entity_id": A, "zone": "z_sofa", "posture": None, "facing": B, "movement": None}]),
    do("hug", A, target=B), do("push", B, target=A), do("push", A, target="obj_door"), do("hug", A, target=C),
    do("enter", C, to="z_entrance")])
def test_h_which_events_explain_a_change_of_sides(event):
    people = [who(A, "z_sofa", facing=B), who(B, "z_sofa", facing=A), who(C, None, present=False)]
    graph = reply("S1", people, [take("SH1", [on(A, "left"), on(B, "right")], kind="scene_change"),
                                 take("SH2", [on(A, "right"), on(B, "left")], event)], door="open")
    codes = _codes(_plan(graph), "AXIS_CROSSED")
    # A third person's steps, pushing a door, hugging someone else and being placed where one already is move neither.
    unrelated = event["actor"] == C or event["target"] in ("obj_door", C) or (event["characters"] or [{}])[0].get("zone") == "z_sofa"
    assert codes == ([("AXIS_CROSSED", "SH2", A)] if unrelated else [])


def test_h_a_repositioning_that_only_turns_someone_explains_nothing():
    event = do("reblock", None, reason="story_beat", characters=[{"entity_id": A, "zone": None, "posture": None, "facing": B, "movement": None}])
    graph = reply("S1", TALK, [take("SH1", [on(A, "left"), on(B, "right")], kind="scene_change"),
                               take("SH2", [on(A, "right"), on(B, "left")], event)])
    assert _codes(_plan(graph), "AXIS_CROSSED") == [("AXIS_CROSSED", "SH2", A)]


def test_j_someone_absent_on_either_side_of_the_cut_is_not_a_jump():
    second = _next("z_window")
    second["scene"]["entry"]["characters"].append(who(C, "z_center", facing=A))
    second["scene"]["entry"]["characters"][1]["present"] = False
    plan = _v1_pair(second, t.script_scene("S2"))
    assert _codes(plan, "SCENE_START_CHANGED") == [("SCENE_START_CHANGED", None, A)]


def test_j_other_hands_are_named_on_the_old_path_and_other_words_are_not():
    second = _next()
    second["scene"]["entry"]["characters"][0].update(outfit="the same day clothes, in other words", holding=[])
    second["scene"]["entry"]["props"][0].update(holder=None, zone="z_center")
    plan = _v1_pair(second, t.script_scene("S2"))
    assert [f["detail"]["attribute"] for f in plan["findings"]] == ["holding"]
    reworded = _next("z_middle")  # staging's own name for a place the first scene called z_center
    first_zones = {"z_entrance", "z_sofa", "z_window", "z_center"}
    plan = _v1_pair(reworded, t.script_scene("S2"))
    assert first_zones and _codes(plan, "SCENE_START_CHANGED") == [("SCENE_START_CHANGED", None, A)]  # both scenes list z_center
    own = _next("z_middle")
    first = _crossing()
    first["scene"]["geography"]["zones"] = [{"zone_id": z, "description": z} for z in sorted(first_zones)]
    own["scene"]["geography"]["zones"] = [{"zone_id": z, "description": z} for z in ("z_middle", "z_couch")]
    own["scene"]["entry"]["characters"][1]["zone"] = "z_couch"
    stored = t.doc(*((g, {"graph": g, "violations": [], "error": None}) for g in (first, own)))
    assert _codes(blocking.plan(stored, {"scenes": [t.script_scene("S1"), t.script_scene("S2")]}, None), "SCENE_START_CHANGED") == []


def test_a_scene_with_no_shots_is_left_out_and_a_graph_with_an_error_is_not_used():
    graph = _talk([on(A, "left"), on(B, "right")])
    stored = t.doc((graph, t.record(graph)))
    plan = blocking.plan(stored, {"scenes": [t.script_scene(), t.script_scene("S2")]}, ROOMS)
    assert [s["sceneId"] for s in plan["scenes"]] == ["S1"]
    stored["sceneGraphs"]["S1"]["error"] = "timeout"
    assert [s["status"] for s in blocking.plan(stored, {"scenes": [t.script_scene()]}, ROOMS)["scenes"]] == ["failed"]


@pytest.mark.parametrize(("door", "distance"), [("open", "across_opening"), ("ajar", "across_opening"), ("closed", "behind_closed")])
@pytest.mark.parametrize("inside", ["z_entrance", "z_center"])
def test_someone_outside_is_across_the_door_from_everyone_inside(door, distance, inside):
    graph = reply("S1", [who(A, inside, facing=B), who(B, "ext_z_entrance", facing=A)],
                  [take("SH1", [on(A, "left")], kind="scene_change")], door=door)
    assert _shot(_plan(graph), "SH1")["relations"][0]["distance"] == distance


def test_without_a_room_crossing_puts_someone_on_the_other_side():
    people = [who(A, "z_a", facing="o1"), who(B, "z_b", facing="o1")]

    def graph(*events):
        g = reply("S1", people, [take("SH1", [on(A, "left"), on(B, "right")], do("open", A, target="o1"), *events,
                                      do("close", A, target="o1"), do("hug", A, target=B), toward="z_b", kind="scene_change")],
                  zones=["z_a", "z_b"], door="", openings=[{"opening_id": "o1", "between": ["z_a", "z_b"], "description": "a gate"}])
        g["scene"]["entry"]["openings"] = [{"opening_id": "o1", "state": "closed"}]
        return g
    assert _codes(_plan(graph(do("cross", A, target="o1", to="z_b")), v1=True)) == []
    # Nobody crossed, a crossing that leads nowhere, and a door that is not there: the engine leaves them where they were.
    for nothing in ((), (do("cross", A, target="o1"),), (do("cross", A, target="o_other"),)):
        assert _codes(_plan(graph(*nothing), v1=True), "CONTACT_FROM_AFAR") == [("CONTACT_FROM_AFAR", "SH1", A)]


def test_a_repositioning_that_leaves_the_posture_leaves_them_seated():
    graph = reply("S1", TALK, [
        take("SH1", [on(A, "left"), on(B, "right")], kind="scene_change"),
        take("SH2", [on(B, "right")], do("reblock", None, reason="story_beat", characters=[
            {"entity_id": B, "zone": "z_center", "posture": None, "facing": A, "movement": None}]),
            do("move", B, to="z_table"), toward=B)])
    assert _codes(_plan(graph)) == [("MOVES_WHILE_SEATED", "SH2", B)]


def test_another_door_opening_does_not_show_who_is_behind_this_one():
    people = [who(A, "z_a", facing="o1"), who(B, "z_b", facing="o1")]
    g = reply("S1", people, [take("SH1", [on(A, "left"), on(B, "right")], do("open", A, target="o2"), toward="o1", kind="scene_change")],
              zones=["z_a", "z_b", "z_c"], door="", openings=[{"opening_id": "o1", "between": ["z_a", "z_b"], "description": "a gate"},
                                                             {"opening_id": "o2", "between": ["z_a", "z_c"], "description": "a hatch"}])
    g["scene"]["entry"]["openings"] = [{"opening_id": "o1", "state": "closed"}, {"opening_id": "o2", "state": "closed"}]
    assert _codes(_plan(g, v1=True)) == [("BEHIND_CLOSED_DOOR", "SH1", B)]


def test_without_a_room_a_named_opening_still_says_who_is_on_which_side():
    people = [who(A, "z_a", facing="o1"), who(B, "z_b", facing="o1")]

    def graph(door, frame):
        g = reply("S1", people, [take("SH1", frame, toward="o1", kind="scene_change")], zones=["z_a", "z_b"], door="",
                  openings=[{"opening_id": "o1", "between": ["z_a", "z_b"], "description": "a gate"}])
        g["scene"]["entry"]["openings"] = [{"opening_id": "o1", "state": door}]
        return g
    near_a = [on(A, "left", "fore"), on(B, "right", "mid")]
    opened = _shot(_plan(graph("open", near_a), v1=True), "SH1")
    assert (_actor(opened, A)["view"], _actor(opened, B)["view"]) == ("back", "front")
    assert opened["relations"][0]["distance"] == "across_opening"
    shut = _plan(graph("closed", near_a), v1=True)
    assert _codes(shut) == [("BEHIND_CLOSED_DOOR", "SH1", B)] and _shot(shut, "SH1")["relations"][0]["distance"] == "behind_closed"
    level = _shot(_plan(graph("open", [on(A, "left"), on(B, "right")]), v1=True), "SH1")
    assert (_actor(level, A)["view"], _actor(level, B)["view"]) == ("unknown", "unknown")  # nobody is nearer: which side is not known


# --- what the independent review found -------------------------------------------------------------------------------------


@pytest.mark.parametrize("break_it", [
    lambda g: g["scene"]["shots"][0]["in_frame"].append(None),
    lambda g: g["scene"]["shots"].append(None),
    lambda g: g["scene"]["shots"][0].update(events=[None], performances=[None, {"entity_id": A, "intensity": "4", "role": "reactor", "reacts_to": "x"}]),
    lambda g: g["scene"]["shots"][0].update(camera=None, in_frame=None, transition_in=None, performances=None, events=None),
    lambda g: g["scene"]["shots"][0].pop("shot_id"),
    lambda g: g["scene"].update(entry=None),
    lambda g: g.update(scene=None),
])
def test_one_malformed_scene_never_hides_the_others(break_it):
    good, bad = _talk([on(A, "left"), on(B, "right")]), _next()
    records = [(good, t.record(good)), (bad, t.record(bad, t.script_scene("S2")))]
    shots = [x for g, _ in records for x in t.direction_shots(g)]
    break_it(records[1][1]["graph"])
    plan = blocking.plan(t.doc(*records, shots=shots), {"scenes": [t.script_scene("S1"), t.script_scene("S2")]}, ROOMS)
    assert [s["status"] for s in plan["scenes"]][0] == "ok" and len(plan["scenes"]) == 2
    assert plan["scenes"][1]["status"] in ("ok", "state_unavailable")
    assert json.loads(json.dumps(plan)) == plan


@pytest.mark.parametrize(("key", "value"), [
    ("assets", [None, "x"]), ("reading", {"shots": [None, {"take": None}, {"shot_id": "SH1", "take": {"faces_seen": [None, 3]}}]}),
    ("sceneTimelines", {"S1": None}), ("sceneGraphs", {"S1": "x"}), ("direction", {"shots": [None, {"scene_id": "S1"}]}),
])
def test_a_malformed_document_is_never_fatal(key, value):
    graph = _talk([on(A, "left"), on(B, "right")])
    plan = blocking.plan({**t.doc((graph, t.record(graph))), key: value}, {"scenes": [t.script_scene(), None]}, ROOMS)
    assert [s["sceneId"] for s in plan["scenes"]] == ["S1"]


def test_every_single_broken_value_in_a_stored_direction_is_survived():
    """Every value of a stored sample set to None, to a number and to a string, one at a time."""
    stored, script = t.sample()
    paths: list[tuple] = []

    def collect(node, path):
        for key, value in (node.items() if isinstance(node, dict) else enumerate(node) if isinstance(node, list) else ()):
            paths.append((*path, key))
            collect(value, (*path, key))
    collect({"doc": stored, "script": script}, ())
    paths = [p for p in paths if "stamp" not in p or "entry" in p][::5]  # a fifth of them, spread evenly: fast enough to run always
    assert len(paths) > 200
    for path in paths:
        for bad in (None, 7, "x"):
            broken = copy.deepcopy({"doc": stored, "script": script})
            node = broken
            for key in path[:-1]:
                node = node[key]
            node[path[-1]] = bad
            plan = blocking.plan(broken["doc"], broken["script"], ROOMS)
            json.dumps(plan)


@pytest.mark.parametrize("facing", [
    "camera left", "camera right", "off camera, to the right", "looking past the camera", "the security camera on the wall",
    "the lens shop", "away from Bora", "down, away from the window", "away", "카메라 반대쪽", "a viewer in the crowd"])
def test_words_that_only_mention_a_camera_settle_no_view(facing):
    graph = reply("S1", [who(A, "z_center", facing=facing), who(B, "z_sofa", facing=A)],
                  [take("SH1", [on(A, "center", "fore")], toward="z_window", kind="scene_change")])
    assert _actor(_shot(_plan(graph), "SH1"), A)["view"] == "unknown"


@pytest.mark.parametrize(("facing", "view"), [
    ("the camera", "front"), ("toward the camera", "front"), ("Camera", "front"), ("straight at the lens", "front"), ("카메라를 봄", "front"),
    ("away from the camera", "back"), ("back to camera", "back"), ("turned away from the camera", "back"), ("카메라를 등지고", "back")])
def test_words_that_say_exactly_that_do(facing, view):
    graph = reply("S1", [who(A, "z_center", facing=facing), who(B, "z_sofa", facing=A)],
                  [take("SH1", [on(A, "center", "mid")], toward="z_window", kind="scene_change")])
    assert _actor(_shot(_plan(graph), "SH1"), A)["view"] == view


def test_a_thing_in_the_hand_and_one_s_own_area_settle_no_view():
    def view(facing, **kw):
        graph = reply("S1", [who(A, "z_center", facing=facing, holding=[CUP]), who(B, "z_sofa", facing=A)],
                      [take("SH1", [on(A, "center", "fore")], toward=facing, kind="scene_change")], props=[prop(CUP, holder=A, carry="hand")])
        return _actor(_shot(_plan(graph), "SH1"), A)["view"]
    assert (view(CUP), view("z_center"), view("z_window")) == ("unknown", "unknown", "back")


def _refused(event, frame, *, toward="z_center", second=None, people=None, door="closed"):
    """A shot whose event the engine refused (no source), then maybe another shot."""
    graph = reply("S1", people or TALK, [take("SH1", frame, {**event, "source_refs": []}, toward=toward, kind="scene_change"),
                                         *([take("SH2", second)] if second else [])], door=door)
    plan = _plan(graph)
    assert _shot(plan, "SH1")["changes"][0]["applied"] is False
    return plan


def test_an_entrance_that_was_refused_brings_nobody_in():
    plan = _refused(do("enter", A, to="z_entrance"), [on(A, "left"), on(B, "right")], toward=A, people=WAITING, door="open")
    assert _codes(plan) == [("CAMERA_TARGET_ABSENT", "SH1", A), ("IN_FRAME_ABSENT", "SH1", A)]
    assert _actor(_shot(plan, "SH1"), A)["arriving"] is False


def test_a_door_that_was_refused_stays_shut():
    people = [who(A, "z_entrance", facing="obj_door"), who(B, "ext_z_entrance", facing="obj_door")]
    plan = _refused(do("open", A, target="obj_door"), [on(A, "left", "fore"), on(B, "center")], toward="obj_door", people=people)
    assert _codes(plan) == [("BEHIND_CLOSED_DOOR", "SH1", B)]


def test_leaving_that_was_refused_is_nothing_to_react_to_and_explains_no_swap():
    plan = _refused(do("exit", A, salience="high"), [on(A, "left"), on(B, "right")], second=[on(A, "right"), on(B, "left")])
    assert _codes(plan) == [("AXIS_CROSSED", "SH2", A)]


def test_a_declined_change_is_not_still_waiting():
    waiting, declined, accepted = (_shot(p, "SH1")["changes"][0] for p in (
        _side(to="ext_z_entrance"), _side("keep_inherited", to="ext_z_entrance"), _side("accept_staged", to="ext_z_entrance")))
    assert [(c["applied"], c["waiting"]) for c in (waiting, declined, accepted)] == [(False, True), (False, False), (True, False)]


def test_on_the_old_path_what_the_engine_refuses_did_not_happen():
    def first(*events, people=None, props=()):
        graph = reply("S1", people or [who(A, None, present=False), who(B, "z_sofa", facing="up")],
                      [take("SH1", [on(B, "right")], *events, kind="scene_change")], zones=["z_sofa", "z_center"], props=list(props))
        return _plan(graph, v1=True)
    changes = _shot(first(do("move", A, to="z_center"), do("move", B, to="z_nowhere"), do("pick_up", A, target=CUP), do("move", B, to="z_center"),
                          props=[prop(CUP, zone="z_sofa")]), "SH1")["changes"]
    assert [c["applied"] for c in changes] == [False, False, False, True]
    assert (changes[1]["from"], changes[1]["to"]) == ("z_sofa", None) and (changes[3]["from"], changes[3]["to"]) == ("z_sofa", "z_center")
    # v1 keeps an entering character's entry zone when the entrance names none, so their place is known.
    known = first(do("enter", A), people=[who(A, "z_center", present=False), who(B, "z_sofa", facing="up")])
    assert _codes(known, "POSITION_UNKNOWN") == [] and _shot(known, "SH1")["changes"][0]["to"] == "z_center"
    # An entrance of someone already there is refused, but still moves them: the state decides.
    twice = first(do("enter", B, to="z_center"))
    assert _shot(twice, "SH1")["changes"][0]["applied"] is True


def test_on_the_old_path_a_closed_door_is_not_walked_through():
    people = [who(A, "z_a", facing="o1"), who(B, "z_b", facing="o1")]
    g = reply("S1", people, [take("SH1", [on(A, "left")], do("cross", A, target="a gate", to="z_b"), do("cross", A, target="o1", to="z_b"),
                                  kind="scene_change")], zones=["z_a", "z_b"], door="",
              openings=[{"opening_id": "o1", "between": ["z_a", "z_b"], "description": "a gate"}])
    g["scene"]["entry"]["openings"] = [{"opening_id": "o1", "state": "closed"}]
    assert ("DOOR_CLOSED", "SH1", A) in _codes(_plan(g, v1=True))
    g["scene"]["entry"]["openings"] = [{"opening_id": "o1", "state": "open"}]
    assert "DOOR_CLOSED" not in [c for c, _s, _e in _codes(_plan(g, v1=True))]


def _edge_room(**zone):
    rooms = copy.deepcopy(ROOMS)
    version = rooms[PLACE]["version"]
    version["zones"].append({"zoneId": "z_arch", "label": "by the archway", "boundary": True, "connection": None, "anchors": [], **zone})
    return rooms


@pytest.mark.parametrize("zone", [{}, {"connection": {"toZone": "z_hall", "toRoom": "room_hall"}}])
def test_a_way_out_with_no_door_is_a_way_out(zone):
    rooms = _edge_room(**zone)
    scene = t.script_scene()
    graph = reply("S1", WAITING, [take("SH1", [on(B, "right")], do("enter", A, to="z_arch"), kind="scene_change")])
    result = v2.evaluate_scene({"sceneId": "S1", "graph": graph, "room": v2.derive_room(rooms[PLACE]), "beats": scene["beats"],
                                "release": "all", "decisionContinuous": False}, None)
    stored = t.doc((graph, v2.scene_record(graph, result, base={"error": None})))
    assert _codes(blocking.plan(stored, {"scenes": [scene]}, rooms)) == []


def test_another_room_s_area_is_never_this_room():
    """E5: ``ext_z_arch`` is another room's zone by alias; nobody there is said to share this room."""
    rooms = _edge_room(connection={"toZone": "z_hall", "toRoom": "room_hall"})
    scene = t.script_scene()
    graph = reply("S1", [who(A, "ext_z_arch", facing=B), who(B, "z_sofa", facing=A)], [take("SH1", [on(B, "right")], kind="scene_change")])
    result = v2.evaluate_scene({"sceneId": "S1", "graph": graph, "room": v2.derive_room(rooms[PLACE]), "beats": scene["beats"],
                                "release": "all", "decisionContinuous": False}, None)
    plan = blocking.plan(t.doc((graph, v2.scene_record(graph, result, base={"error": None}))), {"scenes": [scene]}, rooms)
    assert _actor(_shot(plan, "SH1"), A)["zone"] == "z_hall" and _shot(plan, "SH1")["relations"][0]["distance"] == "unknown"


@pytest.mark.parametrize(("first", "alone", "flagged"), [
    (("left", "center"), "left", False), (("left", "center"), "right", False), (("center", "right"), "left", True),
    (("left", "right"), "center", False)])
def test_someone_in_the_centre_has_no_side_to_keep(first, alone, flagged):
    graph = reply("S1", TALK, [take("SH1", [on(A, first[0]), on(B, first[1])], kind="scene_change"),
                               take("SH2", [on(B, alone)], toward=B, kind="shot_reverse_shot")])
    assert bool(_codes(_plan(graph), "SINGLE_SIDE_FLIPPED")) is flagged


@pytest.mark.parametrize(("change", "flagged"), [
    ({}, True), ({"kind": "reaction"}, True), ({"kind": "cut_in"}, True), ({"kind": "insert"}, False), ({"move": "track"}, False)])
def test_when_a_single_on_the_other_side_counts(change, flagged):
    graph = reply("S1", TALK, [take("SH1", [on(A, "left"), on(B, "right")], kind="scene_change"),
                               take("SH2", [on(B, "left")], toward=B, **{"kind": "shot_reverse_shot", **change})])
    assert bool(_codes(_plan(graph), "SINGLE_SIDE_FLIPPED")) is flagged
    walked = reply("S1", TALK, [take("SH1", [on(A, "left"), on(B, "right")], do("stand", B), do("move", B, to="z_window"), kind="scene_change"),
                                take("SH2", [on(B, "left")], toward=B, kind="shot_reverse_shot")])
    assert _codes(_plan(walked), "SINGLE_SIDE_FLIPPED") == []


def test_a_scene_s_first_shot_continues_nothing():
    graph = reply("S1", TALK, [take("SH1", [on(A, "left"), on(B, "right")], kind="continuous")])
    assert _codes(_plan(graph)) == []


def test_a_door_named_in_words_is_the_door():
    """The engine reads an opening by its name too; the entrance is through the door that was opened."""
    graph = _entering(do("open", B, target="front door"), do("enter", A, to="z_entrance"))
    assert [c["applied"] for c in _shot(_plan(graph), "SH1")["changes"]] == [True, True]
    assert _codes(_plan(graph)) == []
    people = [who(A, "z_entrance", facing="obj_door"), who(B, "ext_z_entrance", facing="obj_door")]
    both = reply("S1", people, [take("SH1", [on(A, "left", "fore"), on(B, "center")], do("open", A, target="front door"),
                                     do("close", A, target="front door"), toward="obj_door", kind="scene_change")])
    assert _codes(_plan(both)) == []


def test_a_direction_the_script_does_not_know_is_not_an_empty_plan():
    graph = _talk([on(A, "left"), on(B, "right")])
    stored = t.doc((graph, t.record(graph)))
    for script in (None, {}, {"scenes": [t.script_scene("S9")]}):
        plan = blocking.plan(stored, script, ROOMS)
        assert [(s["sceneId"], s["status"]) for s in plan["scenes"]] == [("S1", "ok")]
    unstaged = blocking.plan({**stored, "sceneGraphs": {}}, None, ROOMS)
    assert _codes(unstaged) == [("SCENE_NOT_STAGED", None, None)]


def test_whoever_is_behind_the_closed_door_is_named_whatever_the_order():
    people = [who(A, "z_entrance", facing="obj_door"), who(B, "z_center", facing=A), who(C, "ext_z_entrance", facing="obj_door")]
    for order in ((A, B, C), (B, A, C), (C, B, A)):
        graph = reply("S1", people, [take("SH1", [on(cid, "center", "back" if cid == C else "fore") for cid in order], kind="scene_change")])
        assert _codes(_plan(graph), "BEHIND_CLOSED_DOOR") == [("BEHIND_CLOSED_DOOR", "SH1", C)]


def test_bumping_into_something_while_seated_is_not_getting_up():
    graph = reply("S1", TALK, [
        take("SH1", [on(A, "left"), on(B, "right")], do("fall", B, detail="bumps into the table"), do("move", B, to="z_center"), kind="scene_change")])
    assert _codes(_plan(graph)) == [("MOVES_WHILE_SEATED", "SH1", B)]


def test_j_a_failed_scene_starts_every_chain_anew():
    first, dream = _crossing(), reply("S2", [who(A, "z_window", facing=B), who(B, "z_table", facing=A)],
                                      [take("SHD", [on(A, "left"), on(B, "right")], kind="dream_enter")])
    third, fourth = _next("z_window"), copy.deepcopy(dream)
    third["scene"]["scene_id"], fourth["scene"]["scene_id"] = "S3", "S4"
    fourth["scene"]["entry"]["characters"][0]["zone"] = "z_center"
    graphs = (first, dream, third, fourth)
    for g in graphs:
        g["scene"]["geography"]["zones"] = [{"zone_id": z, "description": z} for z in ("z_entrance", "z_sofa", "z_window", "z_center", "z_table")]
        g["scene"]["shots"][0]["shot_id"] = f"{g['scene']['scene_id']}_SH1"
        g["scene"]["shots"][0]["transition_in"]["kind"] = "cut_in"
    stored = t.doc(*((g, {"graph": g, "violations": [], "error": "timeout" if g is third else None}) for g in graphs),
                   sceneTimelines={"S2": {"timeline": "dream"}, "S4": {"timeline": "dream"}})
    script = {"scenes": [t.script_scene(s) for s in ("S1", "S2", "S3", "S4")]}
    plan = blocking.plan(stored, script, None)
    assert _codes(plan) == [("SCENE_NOT_STAGED", None, None)]  # the dream starts anew after the story returned
    stored["sceneGraphs"]["S3"]["error"] = None
    assert [f["sceneId"] for f in blocking.plan(stored, script, None)["findings"]] == ["S3"]


@pytest.mark.parametrize(("opens", "named"), [("scene_change", True), ("cut_in", True), ("establishing", False), ("time_skip", False)])
def test_j_which_cuts_let_the_old_path_start_anew(opens, named):
    assert bool(_codes(_v1_pair(_next("z_window"), t.script_scene("S2"), opens), "SCENE_START_CHANGED")) is named


@pytest.mark.parametrize("role", ["reactor", "listener", "witness"])
@pytest.mark.parametrize(("intensity", "named"), [(2, False), (3, True), (5, True), ("4", False), (None, False)])
def test_g_whose_reaction_and_how_strong(role, intensity, named):
    acting = [{**act(A, role, gaze=B, reacts_to="SH1#0"), "intensity": intensity}, act(B, gaze=A)]
    assert bool(_codes(_plan(_reaction(OVER_THE_SHOULDER, acting=acting)), "FACE_HIDDEN")) is named


def test_a_thing_s_id_is_not_called_unknown_when_the_room_was_not_read():
    graph = reply("S1", [who(A, "z_center", facing="obj_lamp"), who(B, "z_sofa", facing="op_gate")], [take("SH1", [on(A, "left"), on(B, "right")], kind="scene_change")])
    assert _codes(_plan(graph, rooms=None)) == [("FACING_UNKNOWN", None, B)]
    assert _codes(_plan(graph)) == [("FACING_UNKNOWN", None, A), ("FACING_UNKNOWN", None, B)]  # with the room read, there is no such lamp


def test_the_cut_s_own_changes_are_marked():
    graph = reply("S1", TALK, [take("SH1", [on(A, "left"), on(B, "right")], do("reblock", None, reason="story_beat", characters=[
        {"entity_id": A, "zone": "z_center", "posture": None, "facing": None, "movement": None}]), do("move", A, to="z_window"), kind="scene_change")])
    assert [c["atCut"] for c in _shot(_plan(graph), "SH1")["changes"]] == [True, False]
    assert [c["atCut"] for c in _shot(_plan(graph, v1=True), "SH1")["changes"]] == [False, False]  # v1 applies it in the shot


# --- the engine agrees, on every stored and reference graph -------------------------------------------------------------


def _stamped_fixtures():
    for label in ("run1", "run2"):
        inherited = None
        for scene_id, entry in e1.load("e1d_runs.json")[label].items():
            graph = entry["graph"]
            result = v2.evaluate_scene(e1.scene_input(graph, scene_id, release="all" if inherited is None else "none"), inherited)
            yield f"{label}:{scene_id}", scene_id, graph, v2.scene_record(graph, result, base={"error": None})
            inherited = result["effectiveExit"]
    for scene_id, graph, result in zip(("S02_MEETING", "S03_WARNING"), (e1.ref_s02(), e1.ref_s03()), e1.ref_episode()["scenes"], strict=True):
        yield f"ref:{scene_id}", scene_id, graph, v2.scene_record(graph, result, base={"error": None})


@pytest.mark.parametrize(("label", "scene_id", "graph", "rec"), list(_stamped_fixtures()), ids=lambda v: v if isinstance(v, str) else "")
def test_the_plan_is_the_engine_s_own_state_and_applied_events(label, scene_id, graph, rec):
    """Another independent check: shot starts are ``effective_states``, shot ends the engine's own truncated walk, and the
    events the plan calls applied are exactly the ones the engine applied."""
    scene = {"scene_id": scene_id, "location_ref": "L_HOST_STUDIO_APARTMENT", "beats": e1.beats(scene_id)}
    plan = blocking.plan(t.doc((graph, rec), shots=t.direction_shots(graph), sheets=[]), {"scenes": [scene]},
                         e1.load("bible_rooms.json"))
    stamped = rec["graph"]
    states, _exit = v2.effective_states(stamped)
    reader = v2.reader_context(stamped)
    for i, shot in enumerate(_scene(plan, scene_id)["shots"]):
        end = v2._shot_end_state(stamped, i)["characters"]
        for a in shot["actors"]:
            truth = states[i]["characters"][a["id"]]
            assert (a["present"], a["zone"], a["posture"]) == (truth["present"], truth["zone"], truth["posture"]), label
        for e in shot["end"]:
            assert (e["present"], e["zone"], e["posture"]) == (end[e["id"]]["present"], end[e["id"]]["zone"], end[e["id"]]["posture"])
        raw = stamped["scene"]["shots"][i]
        head = v2._cut_time_head(raw["events"], (raw.get("transition_in") or {}).get("kind"))
        applied = {j for j, _ in v2._applied_events(stamped, reader, raw)}
        assert {j for j, c in enumerate(shot["changes"]) if c["applied"] and j >= head} == applied, label


# --- properties -----------------------------------------------------------------------------------------------------------


def test_the_plan_changes_nothing_is_repeatable_and_is_plain_json():
    graph = _entering(do("open", B, target="obj_door"), do("enter", A, to="z_entrance"))
    stored, script, rooms = t.doc((graph, t.record(graph))), {"scenes": [t.script_scene()]}, copy.deepcopy(ROOMS)
    before = copy.deepcopy((stored, script, rooms))
    one, two = blocking.plan(stored, script, rooms), blocking.plan(stored, script, rooms)
    assert (stored, script, rooms) == before and one == two
    assert json.loads(json.dumps(one, ensure_ascii=False)) == one


def test_every_code_has_one_group_and_the_counts_are_the_findings():
    assert len(set(blocking.CODES)) == len(blocking.CODES) and set(blocking.GROUP_OF) == set(blocking.CODES)
    plan = _plan(_talk([on(A, "right"), on(B, "left")]))
    assert plan["counts"] == {"screen": 1}


def test_importing_the_module_never_loads_the_v2_engine():
    import subprocess
    import sys
    code = "import app.core.rc3_blocking, sys; sys.exit('app.core.rc3_state_v2' in sys.modules)"
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0


def test_the_reference_paragraph_is_the_one_the_beats_cite():
    assert t.script_scene()["beats"][0]["source_refs"] == [REF]

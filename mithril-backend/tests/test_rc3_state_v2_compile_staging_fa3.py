"""SA-P4 P4-F.a-3: ``compile_staging_v2``'s events and arrivals (QF-2, QF-W; D8 R1, R8; M50).

"In this shot" prints only the events the verified walk applied: never a rejected, unanswered or impossible one, never
the cut-time head (a reblock, an outfit change opening a skip shot), never a reblock at all, never an ID. "arriving
during the shot" marks only an in-frame character absent at the first frame whose arrival the walk applied. Plus the
QF-W wording for the new verbs and for containers, and the REF S02/S03 regressions. Registered only explicitly
(F.a-4). Offline and $0."""

from __future__ import annotations

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2 as v2
from tests import rc4_e1_support as s
from tests.rc4_e1_support import HOST, VISITOR, char, ev, graph, shot
from tests.test_rc3_state_v2_compile_staging_fa2 import _line, _ref

BOTH = [{"entity_id": HOST, "screen": "left"}, {"entity_id": VISITOR, "screen": "right"}]
ALONE = [{"entity_id": HOST}]
ZONES = {"z_bed": "the narrow bed", "z_hall": "the short hall", "z_bare": ""}
P = ["P1"]
ARRIVING = "arriving during the shot"


def _stamp(g: dict, answers: dict | None = None) -> tuple[dict, dict]:
    res = v2.evaluate_scene(s.scene_input(g, "S02_MEETING", release="all", with_room=False, with_beats=False), None,
                            answers=answers)
    return v2.scene_record(g, res)["graph"], res


def _events(block: str | None) -> str | None:
    """The block's "In this shot" line, or None."""
    return next((x for x in (block or "").splitlines() if x.startswith("In this shot: ")), None)


def _clip(stamped: dict, shot_id: str, names: dict | None = None, **kw) -> str:
    return v2.compile_staging_v2(stamped, shot_id, names or {}, **kw)


def _accept(item: dict) -> dict:
    return v2.build_answer_record(item, "accept_staged", reason="the owner checked the source", by={"uid": "owner-1"},
                                  at="2026-11-16T10:00:00Z", direction_digest="d")


def _front_door(g: dict, *extra: dict) -> dict:
    g["scene"]["geography"]["openings"] = [{"opening_id": "o_door", "between": ["z_bed", "z_hall"],
                                            "description": "the front door"}, *extra]
    return g


# --- arrivals versus first-frame presence -------------------------------------------------------------------------------


def _arrivals(second_cut: str = "cut_in") -> dict:
    return graph("S02_MEETING", [char(HOST, "z_bed"), char(VISITOR, None, present=False)], [
        shot("SH1", kind="scene_change", in_frame=BOTH),
        shot("SH2", [ev("enter", VISITOR, to="z_hall", refs=P)], in_frame=BOTH),
        shot("SH3", kind=second_cut, in_frame=BOTH),
        shot("SH4", [ev("exit", VISITOR, refs=P)], kind="time_skip", in_frame=BOTH),
        shot("SH5", [ev("enter", VISITOR, to="z_hall", refs=P)], kind="time_skip", in_frame=BOTH),
        shot("SH6", [ev("enter", VISITOR, to="z_hall", refs=P)], kind="scene_change", in_frame=BOTH),
        shot("SH7", [ev("exit", VISITOR, refs=P), ev("enter", VISITOR, to="z_hall", refs=P)], in_frame=BOTH),
    ], zones=ZONES)


def _present_at_first_frame(stamped: dict, shot_id: str, who: str) -> bool:
    index = next(i for i, x in enumerate(stamped["scene"]["shots"]) if x["shot_id"] == shot_id)
    return v2.walk_v2(stamped)[0][index]["characters"][who]["present"]


@pytest.mark.parametrize("second_cut", ["cut_in", "reaction", "time_skip", "scene_change"])
def test_an_arrival_is_marked_in_its_own_shot_and_the_arrival_is_present_after_any_cut(second_cut):
    stamped, _ = _stamp(_arrivals(second_cut))
    sh2 = _clip(stamped, "SH2")
    assert _line(sh2, VISITOR).endswith(f", {ARRIVING}.") and ARRIVING not in _line(sh2, HOST)
    assert _events(sh2) == f"In this shot: {VISITOR} comes in to the short hall."
    # Continuous or not, the next shot opens with the visitor already there: never "arriving" again.
    sh3 = _clip(stamped, "SH3")
    assert ARRIVING not in sh3 and _events(sh3) is None
    assert _present_at_first_frame(stamped, "SH3", VISITOR)


def test_someone_who_left_arrives_again_and_someone_present_at_the_first_frame_never_arrives():
    stamped, res = _stamp(_arrivals())
    assert ARRIVING not in _clip(stamped, "SH4") and _events(_clip(stamped, "SH4")) == f"In this shot: {VISITOR} leaves."
    sh5 = _clip(stamped, "SH5")  # absent at SH5's first frame (left in SH4), arrives again across a time skip
    assert _line(sh5, VISITOR).endswith(f", {ARRIVING}.")
    # SH6: already present, so the enter is rejected (ENTER_WHILE_PRESENT): no arrival, no event.
    assert ("ENTER_WHILE_PRESENT", "SH6") in [(f["rule"], f.get("shot")) for f in res["findings"]]
    sh6 = _clip(stamped, "SH6")
    assert ARRIVING not in sh6 and _events(sh6) is None
    # SH7: present at the first frame, leaves and comes back within the shot: both events, but not an arrival.
    sh7 = _clip(stamped, "SH7")
    assert ARRIVING not in sh7
    assert _events(sh7) == f"In this shot: {VISITOR} leaves. {VISITOR} comes in to the short hall."


def test_a_rejected_arrival_is_not_an_arrival():
    g = graph("S02_MEETING", [char(HOST, "z_bed"), char(VISITOR, None, present=False)], [
        shot("SH1", kind="scene_change", in_frame=ALONE),
        shot("SH2", [ev("enter", VISITOR, to="z_nowhere", refs=P)], in_frame=BOTH),
    ], zones=ZONES)
    stamped, res = _stamp(g)
    assert "UNKNOWN_ZONE" in [f["rule"] for f in res["findings"]]
    v1 = sg.compile_staging(g, "SH2", {})
    assert ARRIVING in v1 and "comes in to z_nowhere" in v1  # v1 believes staging
    block = _clip(stamped, "SH2")
    assert ARRIVING not in block and _events(block) is None and "z_nowhere" not in block


def test_a_keyframe_prints_no_event_and_shows_nobody_arriving():
    stamped, _ = _stamp(_arrivals())
    for shot_id in ("SH2", "SH4", "SH5", "SH7"):
        block = _clip(stamped, shot_id, first_frame=True)
        assert _events(block) is None and ARRIVING not in block, shot_id
    assert f"In frame: {VISITOR}" not in _clip(stamped, "SH2", first_frame=True)  # absent at the first frame


# --- verified versus rejected events ------------------------------------------------------------------------------------


def _rejections() -> dict:
    return _front_door(graph("S02_MEETING", [char(HOST, "z_bed", outfit="pyjamas"), char(VISITOR, None, present=False)], [
        shot("SH1", kind="scene_change", in_frame=ALONE),
        shot("SH2", [ev("sit", VISITOR, refs=P), ev("stand", HOST, refs=P)], in_frame=ALONE),
        shot("SH3", [ev("put_down", HOST, target="p_cup", refs=P), ev("sit", HOST, refs=P)], in_frame=ALONE),
        shot("SH4", [ev("block", HOST, target="o_door", refs=P), ev("stand", HOST, refs=P)], in_frame=ALONE),
        shot("SH5", [ev("change_outfit", HOST, outfit="raincoat")], in_frame=ALONE),
    ], props=[{"prop_id": "p_cup", "description": "a chipped cup", "zone": "z_bed", "holder": None, "condition": ""}],
        openings=[{"opening_id": "o_door", "state": "closed"}], zones=ZONES))


def test_a_rejected_event_is_never_printed_and_the_applied_ones_around_it_are():
    g = _rejections()
    stamped, res = _stamp(g)
    rules = {(f["rule"], f.get("shot")) for f in res["findings"]}
    assert {("ACTOR_ABSENT", "SH2"), ("NOT_HOLDING", "SH3"), ("BLOCK_CLOSED_DOOR", "SH4")} <= rules
    expected = {"SH2": f"In this shot: {HOST} stands up.", "SH3": f"In this shot: {HOST} sits down.",
                "SH4": f"In this shot: {HOST} stands up."}
    rejected = {"SH2": f"{VISITOR} sits down", "SH3": "puts down a chipped cup", "SH4": f"{HOST} block the front door"}
    for shot_id, line in expected.items():
        assert rejected[shot_id] in sg.compile_staging(g, shot_id, {})  # v1 prints whatever staging wrote
        assert _events(_clip(stamped, shot_id)) == line, shot_id


def test_an_unanswered_change_is_not_a_fact_until_the_owner_accepts_it():
    g = _rejections()
    stamped, res = _stamp(g)
    item = next(i for i in res["reviewItems"] if "OUTFIT_WITHOUT_SOURCE" in i["rules"])
    assert item["open"] and _events(_clip(stamped, "SH5")) is None  # awaiting the owner: not printed
    record = _accept(item)
    accepted, _ = _stamp(g, answers={record["itemId"]: record})
    assert _events(_clip(accepted, "SH5")) == f"In this shot: {HOST} is now wearing raincoat."


def test_an_accept_written_for_an_impossible_event_is_never_a_fact():
    g = _rejections()
    stamped, res = _stamp(g)
    impossible = next(i for i in res["reviewItems"] if "ACTOR_ABSENT" in i["rules"])
    assert "accept_staged" not in impossible["answers"]  # OD-1: not offered
    outfit = next(i for i in res["reviewItems"] if "OUTFIT_WITHOUT_SOURCE" in i["rules"])
    forged = {**_accept(outfit), "itemId": impossible["id"], "stagedValue": impossible.get("staged"),
              "inheritedValue": impossible.get("inherited")}
    tampered, _ = _stamp(g, answers={impossible["id"]: forged})
    assert impossible["id"] in tampered["stamp"]["reader"]["answers"]  # the walk sees it, and refuses it
    assert _events(_clip(tampered, "SH2")) == f"In this shot: {HOST} stands up."


# --- reblocks (D8 R1) and outfit changes at skip cuts (R8, M50) ---------------------------------------------------------


def _cut_time() -> dict:
    return graph("S02_MEETING", [char(HOST, "z_bed", outfit="pyjamas", posture="lying")], [
        shot("SH1", kind="scene_change", in_frame=ALONE),
        shot("SH2", [ev("reblock", None, reason="time_passes", refs=P,
                        characters=[{"entity_id": HOST, "zone": "z_hall", "posture": "standing"}]),
                     ev("change_outfit", HOST, refs=P, outfit="day clothes"), ev("sit", HOST, refs=P)],
             kind="time_skip", in_frame=ALONE),
        shot("SH3", [ev("change_outfit", HOST, refs=P, outfit="raincoat"), ev("stand", HOST, refs=P)], in_frame=ALONE),
        shot("SH4", [ev("sit", HOST, refs=P), ev("reblock", None, reason="time_passes", refs=P,
                                                  characters=[{"entity_id": HOST, "zone": "z_bed"}])], in_frame=ALONE),
        shot("SH5", [ev("stand", HOST, refs=P), ev("change_outfit", HOST, refs=P, outfit="nightwear")],
             kind="time_skip", in_frame=ALONE),
    ], zones=ZONES)


def test_a_reblock_at_the_cut_is_never_printed_as_action():
    g = _cut_time()
    stamped, _ = _stamp(g)
    assert f"{HOST} is now the short hall" in sg.compile_staging(g, "SH2", {})  # v1 prints the reblock as action
    block = _clip(stamped, "SH2")
    assert _events(block) == f"In this shot: {HOST} sits down."
    assert _line(block, HOST) == f"In frame: {HOST}, standing, wearing day clothes."  # the reblock is the first frame


def test_a_reblock_away_from_the_cut_is_never_printed_even_when_the_owner_accepts_it():
    g = _cut_time()
    stamped, res = _stamp(g)
    item = next(i for i in res["reviewItems"] if "REBLOCK_NOT_AT_CUT" in i["rules"])
    assert _events(_clip(stamped, "SH4")) == f"In this shot: {HOST} sits down."
    assert "accept_staged" in item["answers"]
    record = _accept(item)
    accepted, after = _stamp(g, answers={record["itemId"]: record})
    assert not next(i for i in after["reviewItems"] if i["id"] == item["id"])["open"]
    assert _events(_clip(accepted, "SH4")) == f"In this shot: {HOST} sits down."


def test_an_outfit_change_opening_a_skip_shot_is_in_the_first_frame_not_an_action():
    g = _cut_time()
    stamped, _ = _stamp(g)
    assert f"{HOST} is now wearing day clothes" in sg.compile_staging(g, "SH2", {})  # v1 prints it as action
    for first_frame in (False, True):
        block = _clip(stamped, "SH2", first_frame=first_frame)
        assert "wearing day clothes" in _line(block, HOST) and "is now wearing" not in block
    # An outfit change inside a shot (at the start of a continuous one, or after another event in a skip one) is action.
    assert _events(_clip(stamped, "SH3")) == f"In this shot: {HOST} is now wearing raincoat. {HOST} stands up."
    assert "wearing day clothes" in _line(_clip(stamped, "SH3"), HOST)
    assert _events(_clip(stamped, "SH5")) == f"In this shot: {HOST} stands up. {HOST} is now wearing nightwear."
    assert "wearing raincoat" in _line(_clip(stamped, "SH5"), HOST)


# --- the new verbs (QF-W) -----------------------------------------------------------------------------------------------


def _verbs() -> dict:
    return _front_door(graph("S02_MEETING", [char(HOST, "z_bed", outfit="pyjamas"), char(VISITOR, "z_hall")], [
        shot("SH1", kind="scene_change", in_frame=BOTH),
        shot("SH2", [ev("open", HOST, target="o_door", refs=P), ev("block", VISITOR, target="o_door", refs=P)],
             in_frame=BOTH),
        shot("SH3", [ev("unblock", VISITOR, target="o_door", refs=P),
                     ev("set_condition", HOST, refs=P, conditions=[{"text": "soaked", "kind": "temporary"},
                                                                     {"text": "shivering.", "kind": "temporary"}])],
             in_frame=BOTH),
        shot("SH4", [ev("set_condition", HOST, refs=P, conditions=[{"text": "calm", "kind": "temporary"}])],
             in_frame=BOTH),
        shot("SH5", [ev("set_condition", HOST, refs=P, conditions=[])], in_frame=BOTH),
    ], openings=[{"opening_id": "o_door", "state": "closed"}], zones=ZONES))


def test_block_unblock_and_set_condition_use_the_approved_wording():
    stamped, _ = _stamp(_verbs())
    assert _events(_clip(stamped, "SH2")) == \
        f"In this shot: {HOST} opens the front door. {VISITOR} holds the front door open."
    assert _events(_clip(stamped, "SH3")) == \
        f"In this shot: {VISITOR} lets go of the front door. {HOST} becomes soaked and shivering."
    assert _events(_clip(stamped, "SH4")) == f"In this shot: {HOST} becomes calm."
    # The event's result is the next shot's first frame: the door held ajar, then the condition parts.
    assert f"The front door is ajar at the start, held by {VISITOR}." in _clip(stamped, "SH3").splitlines()
    assert "soaked; shivering" in _line(_clip(stamped, "SH4", first_frame=True), HOST)
    assert _events(_clip(stamped, "SH5")) is None  # a set_condition with no part says nothing


def test_a_crossing_names_a_described_place_and_leaves_out_an_undescribed_one():
    g = _front_door(graph("S02_MEETING", [char(HOST, "z_bed")], [
        shot("SH1", kind="scene_change", in_frame=ALONE),
        shot("SH2", [ev("cross", HOST, target="o_door", to="z_hall", refs=P)], in_frame=ALONE),
        shot("SH3", [ev("cross", HOST, target="o_door", refs=P)], in_frame=ALONE),
        shot("SH4", [ev("cross", HOST, target="o_back", to="z_bare", refs=P)], in_frame=ALONE),
        shot("SH5", [ev("cross", HOST, target="o_back", refs=P), ev("sit", HOST, refs=P)], in_frame=ALONE),
    ], openings=[{"opening_id": "o_door", "state": "open"}, {"opening_id": "o_back", "state": "open"}], zones=ZONES),
        {"opening_id": "o_back", "between": ["z_bed", "z_bare"], "description": ""})
    stamped, res = _stamp(g)
    assert not [f for f in res["findings"] if f["level"] == "integrity"]
    assert _events(_clip(stamped, "SH2")) == f"In this shot: {HOST} goes through the front door to the short hall."
    assert _events(_clip(stamped, "SH3")) == f"In this shot: {HOST} goes through the front door."
    assert "goes through o_back to z_bare" in sg.compile_staging(g, "SH4", {})  # v1 prints the IDs
    assert _events(_clip(stamped, "SH4")) is None  # QF-W: a crossing to an undescribed place is left out
    assert _events(_clip(stamped, "SH5")) == f"In this shot: {HOST} goes through the doorway. {HOST} sits down."


# --- containment and carry ----------------------------------------------------------------------------------------------


def test_putting_on_putting_in_and_taking_out_follow_the_item_through_the_shot():
    g = graph("S02_MEETING", [char(HOST, "z_bed", outfit="pyjamas")], [
        shot("SH1", kind="scene_change", in_frame=ALONE),
        shot("SH2", [ev("pick_up", HOST, target="p_bag", carry="worn", refs=P),
                     ev("pick_up", HOST, target="p_key", refs=P),
                     ev("put_down", HOST, target="p_key", to="p_bag", refs=P),
                     ev("pick_up", HOST, target="p_key", refs=P),
                     ev("put_down", HOST, target="p_key", refs=P)], in_frame=ALONE),
        shot("SH3", [ev("pick_up", HOST, target="p_note", refs=P)], in_frame=ALONE),
    ], props=[{"prop_id": "p_bag", "description": "a canvas bag", "zone": "z_bed", "holder": None, "condition": ""},
              {"prop_id": "p_key", "description": "a brass key", "zone": "z_bed", "holder": None, "condition": ""},
              {"prop_id": "p_note", "description": "a folded note", "zone": None, "holder": None,
               "contained_in": "p_bag", "condition": ""}], zones=ZONES)
    stamped, res = _stamp(g)
    assert not [f for f in res["findings"] if f["level"] == "integrity"]
    assert _events(_clip(stamped, "SH2")) == (
        f"In this shot: {HOST} puts on a canvas bag. {HOST} picks up a brass key. {HOST} puts a brass key in a canvas "
        f"bag. {HOST} takes a brass key out of a canvas bag. {HOST} puts down a brass key.")
    v1 = _events(sg.compile_staging(g, "SH2", {}))
    assert "picks up a canvas bag" in v1 and "puts down a brass key" in v1 and " in a canvas bag" not in v1
    # The note started the scene inside the bag (M45): taken out of it, not picked up from nowhere.
    assert _events(_clip(stamped, "SH3")) == f"In this shot: {HOST} takes a folded note out of a canvas bag."


# --- no ID ever prints --------------------------------------------------------------------------------------------------


def test_no_event_ever_prints_an_id():
    g = graph("S02_MEETING", [char(HOST, "z_bed"), char(VISITOR, "z_bed"), char("C_NAMELESS", "z_bed")], [
        shot("SH1", kind="scene_change", in_frame=BOTH),
        shot("SH2", [ev("pick_up", HOST, target="p_bare", refs=P),
                     ev("hand_over", HOST, target="p_bare", to=VISITOR, refs=P),
                     ev("turn", VISITOR, target=HOST, refs=P), ev("turn", HOST, target="z_bare", refs=P),
                     ev("move", HOST, to="z_bare", refs=P), ev("move", HOST, to="z_hall", refs=P),
                     ev("sit", "C_NAMELESS", refs=P), ev("damage", None, target="p_bare", refs=P),
                     ev("damage", None, target="p_cup", refs=P), ev("burn", None, refs=P),
                     ev("use_ability", HOST, detail="AB_FIRE_01", refs=P),
                     ev("use_ability", HOST, detail="a burst of flame", refs=P),
                     ev("open", HOST, target="o_bare", refs=P), ev("hug", HOST, target="C_NAMELESS", refs=P),
                     ev("hug", HOST, target=VISITOR, refs=P)], in_frame=BOTH),
    ], props=[{"prop_id": "p_bare", "description": "", "zone": "z_bed", "holder": None, "condition": ""},
              {"prop_id": "p_cup", "description": "a chipped cup", "zone": "z_bed", "holder": None, "condition": ""}],
        openings=[{"opening_id": "o_bare", "state": "closed"}], zones=ZONES)
    for c in g["scene"]["entry"]["characters"]:
        c["name"] = {HOST: "Mina", VISITOR: "Jun", "C_NAMELESS": ""}[c["entity_id"]]
    g["scene"]["geography"]["openings"] = [{"opening_id": "o_bare", "between": ["z_bed", "z_hall"], "description": ""}]
    stamped, res = _stamp(g)
    assert not [f for f in res["findings"] if f["level"] == "integrity"]
    ids = ("p_bare", "z_bare", "o_bare", "C_NAMELESS", "AB_FIRE_01", HOST, VISITOR)
    v1 = _events(sg.compile_staging(g, "SH2", {}))
    assert all(x in v1 for x in ("p_bare", "z_bare", "o_bare", "C_NAMELESS", "AB_FIRE_01"))  # what v1 would print
    line = _events(_clip(stamped, "SH2"))
    assert line == ("In this shot: Jun turns toward Mina. Mina moves. Mina moves to the short hall. a chipped cup is "
                    "damaged. the place catches fire. Mina uses a burst of flame. Mina hugs Jun.")
    assert not any(x in line for x in ids)


def test_no_ref_event_line_prints_an_id():
    for stamped in _ref():
        for x in stamped["scene"]["shots"]:
            for continuity in (False, True):
                line = _events(_clip(stamped, x["shot_id"], continuity=continuity)) or ""
                for internal in ("obj_door", "p_host_bag", "I_HOST_PHONE", "ext_z_door", "z_door", "z_bed"):
                    assert internal not in line, (x["shot_id"], internal)


# --- REF S02/S03 regressions --------------------------------------------------------------------------------------------

REF_EVENTS = {
    "SH004": None,
    "SH005": f"In this shot: {HOST} sits down. {HOST} picks up the host's phone. {HOST} stands up.",
    "SH006": (f"In this shot: {HOST} puts on the host's shoulder bag. {HOST} puts the host's phone in the host's "
              f"shoulder bag. {VISITOR} comes in to outside the front door. {HOST} opens door. {HOST} bumps into "
              f"{VISITOR}, staying on their feet."),
    "SH007": f"In this shot: {HOST} turns toward {VISITOR}.",
    "SH008": None,
    "SH009": f"In this shot: {VISITOR} hugs {HOST}. {HOST} pushes {VISITOR}.",
    "SH010": f"In this shot: {HOST} closes door. {VISITOR} holds door open.",
    "SH011": f"In this shot: {VISITOR} lets go of door. {HOST} closes door. {VISITOR} leaves.",
    "SH012": f"In this shot: {HOST} takes the host's phone out of the host's shoulder bag.",
}


def test_ref_s02_s03_event_lines():
    s02, s03 = _ref()
    for stamped in (s02, s03):
        for x in stamped["scene"]["shots"]:
            assert _events(_clip(stamped, x["shot_id"], continuity=True)) == REF_EVENTS[x["shot_id"]], x["shot_id"]


def test_ref_sh006_the_cut_time_head_is_the_first_frame_and_the_visitor_arrives():
    s02, _ = _ref()
    raw = s.ref_s02()
    for x in raw["scene"]["shots"]:
        x["in_frame"] = BOTH
    v1 = _events(sg.compile_staging(raw, "SH006", {}))
    assert "is now wearing day clothes" in v1 and f"{HOST} is now" in v1.split(". ")[0]  # v1: the head as action
    block = _clip(s02, "SH006", continuity=True)
    host, visitor = _line(block, HOST), _line(block, VISITOR)
    assert "running" in host and "wearing day clothes" in host and ARRIVING not in host
    assert visitor.endswith(f", {ARRIVING}.")
    assert "is now" not in _events(block)
    assert ARRIVING not in _clip(s02, "SH007", continuity=True)  # present from SH007's first frame on


def test_without_an_explicit_registration_the_dispatch_still_fails_closed():
    assert "compile_staging" in v2._READERS and sg._V2_READERS == {}
    with pytest.raises(sg.StampedGraphError):
        sg.compile_staging(_ref()[1], "SH012", {})

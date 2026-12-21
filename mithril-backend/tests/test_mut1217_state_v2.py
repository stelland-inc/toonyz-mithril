"""Mutation triage C (2026-12-17): ``rc3_state_v2``'s ``walk_v2``, ``_unseen_at_start`` and ``shot_spec_v2`` pinned.

Run-1's survivors in these three functions: the walk's violations in v1's shape (a recorded finding is a warning, an
integrity finding an error, v1's ``SHOTS_MISMATCH`` first), who a door the shot opens still hides at its first frame
(only from staging's structure), and the shot spec of a stamped graph read whole (cast, the camera's subject, props, the
place and the zones). Invented scenes only (P6), built with the existing helpers of ``rc4_e1_support``,
``test_rc3_ledger_v2``, ``test_rc3_shot_spec_v2``, ``test_rc3_state_v2_readers_b2`` and ``test_rc3_unseen_at_start``.
Offline and $0.
"""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2 as v2
from tests import rc4_e1_support as s
from tests.rc4_e1_support import HOST, VISITOR, char, ev, graph, shot
from tests.test_rc3_ledger_v2 import ELSEWHERE, SCENE, ZONES, P, _prop, _stamp
from tests.test_rc3_shot_spec_v2 import THIRD
from tests.test_rc3_state_v2_episode_carry import _doc
from tests.test_rc3_state_v2_readers_b2 import _passthrough
from tests.test_rc3_unseen_at_start import OPEN
from tests.test_rc3_unseen_at_start import _doc as _door_doc

QUILL = "C_QUILL"


def _named(cid, zone, name, **kw):
    return {**char(cid, zone, **kw), "name": name}


# --- walk_v2: the walk's own findings, in v1's shape --------------------------------------------------------------------


def _findings_scene() -> dict:
    """SH1: a temporary condition sourced to another scene's paragraph (recorded); SH2: an unknown prop and verb."""
    return graph(SCENE, [char(HOST, "z_bed"), char(VISITOR, "z_bed")], [
        shot("SH1", [ev("set_condition", HOST, conditions=[{"text": "wet hair", "kind": "temporary"}], refs=ELSEWHERE)],
             kind="scene_change"),
        shot("SH2", [ev("pick_up", VISITOR, target="p_nothing", refs=P), ev("fly", HOST, refs=P)]),
    ], props=[_prop("p_cup", "a cup")], zones=ZONES)


WALK_FINDINGS = [("warning", "CONDITION_WITHOUT_SOURCE", "SH1"), ("error", "UNKNOWN_ENTITY", "SH2"),
                 ("error", "UNKNOWN_VERB", "SH2")]


def test_a_recorded_finding_is_a_warning_and_an_integrity_finding_an_error_each_with_its_shot_and_words():
    stamped, res = _stamp(_findings_scene())
    _states, violations = v2.walk_v2(stamped)
    assert [(v["level"], v["code"], v["shot_id"]) for v in violations] == WALK_FINDINGS
    assert set(violations[0]) == {"level", "code", "shot_id", "message"}
    # the words are the walk's own, the same the scene's evaluation reports for those shots
    assert violations == [v for v in res["violations"] if v["shot_id"] is not None]
    assert violations[0]["message"] == "a temporary condition with no paragraph of this scene (recorded, S5)"


@pytest.mark.parametrize("shot_ids", [None, ["SH1", "SH2"], ("SH1", "SH2")])
def test_the_graph_s_own_shots_are_no_mismatch(shot_ids):
    _states, violations = v2.walk_v2(_stamp(_findings_scene())[0], shot_ids)
    assert [(v["level"], v["code"], v["shot_id"]) for v in violations] == WALK_FINDINGS


@pytest.mark.parametrize("shot_ids", [["SH1"], ["SH2", "SH1"], [], ["SH1", "SH2", "SH3"]])
def test_other_shots_are_v1_s_shot_mismatch_first(shot_ids):
    g = _findings_scene()
    _states, violations = v2.walk_v2(_stamp(g)[0], shot_ids)
    v1 = next(v for v in sg.walk(g, shot_ids)[1] if v["code"] == "SHOTS_MISMATCH")  # the unstamped graph, read by v1
    assert violations[0] == v1 == {"level": sg.ERROR, "code": "SHOTS_MISMATCH", "shot_id": None,
                                   "message": f"graph shots ['SH1', 'SH2'] != direction shots {shot_ids}"}
    assert [(v["level"], v["code"], v["shot_id"]) for v in violations[1:]] == WALK_FINDINGS


@pytest.mark.parametrize("kind", ["ROOM_UNAVAILABLE", "ENGINE_ERROR"])
def test_a_scene_the_engine_did_not_walk_has_no_walk_and_no_shot_spec(kind, monkeypatch):
    inherited = s.ref_episode()["scenes"][0]["effectiveExit"]
    unwalked = v2.scene_record(s.ref_s03(), _passthrough(kind, inherited, monkeypatch))["graph"]
    with pytest.raises(sg.StampedGraphError, match=rf"^walk: a {kind} scene has no verified shot states$"):
        v2.walk_v2(unwalked)
    with pytest.raises(sg.StampedGraphError, match=rf"^shot spec: a {kind} scene has no verified shot states$"):
        v2.shot_spec_v2(_doc(("S03_WARNING", unwalked)), "SH010")


# --- who a door the shot opens still hides at its first frame -----------------------------------------------------------


def _unseen(doc) -> dict:
    states, _ = v2.walk_v2(doc["sceneGraphs"]["SCENE_03"]["graph"])
    return {e: c["unseenBehind"] for e, c in states[0]["characters"].items() if "unseenBehind" in c}


def test_the_shot_s_own_opening_of_the_door_hides_the_person_behind_it():
    assert _unseen(_door_doc(events=(OPEN,))) == {"C_MINA": "door_front"}


@pytest.mark.parametrize("verb", ["push", "turn", "use_ability", "close", "block", "unblock", "knock"])
def test_another_act_on_the_door_opens_nothing(verb):
    """Pushing at the closed door (an event the walk applies) or one it refuses: the door stays shut, so nobody is
    behind a door the shot opens."""
    event = {**OPEN, "verb": verb, "to": None, "detail": "a hard shove"}
    assert _unseen(_door_doc(events=(event,))) == {}


def _parts(jun="fore", stand=None):
    """The first frame of the door scene and its staging: Mina inside the closed door, Jun in the corridor."""
    doc = _door_doc(jun=jun, **({"stand": stand} if stand is not None else {}))
    g = doc["sceneGraphs"]["SCENE_03"]["graph"]
    state = copy.deepcopy(v2.walk_v2(g)[0][0])
    scene = g["scene"]
    return state, scene["shots"][0], sg._zones(scene), sg._openings(scene)


def test_the_person_is_hidden_by_the_door_between_them_and_the_camera_only():
    state, shot_, zones, openings = _parts()
    assert v2._unseen_at_start(state, shot_, zones, openings, {"door_front"}) == {"C_MINA": "door_front"}
    # an open door elsewhere (from Mina's side to a bathroom) does not let the camera see her
    openings = {**openings, "door_bath": {"opening_id": "door_bath", "between": ["zone_entry", "zone_bath"]}}
    state["openings"]["door_bath"] = "open"
    assert v2._unseen_at_start(state, shot_, zones, openings, {"door_front"}) == {"C_MINA": "door_front"}


def test_opening_another_door_hides_nobody():
    state, shot_, zones, openings = _parts()
    openings = {**openings, "door_bath": {"opening_id": "door_bath", "between": ["zone_entry", "zone_bath"]}}
    state["openings"]["door_bath"] = "closed"
    assert v2._unseen_at_start(state, shot_, zones, openings, {"door_bath"}) == {}


@pytest.mark.parametrize("outside", [None, ""])
def test_with_the_camera_s_side_unknown_even_a_door_to_outside_hides_nobody(outside):
    """Staging may write a door to the outside with no second zone. Nobody stands in the foreground, so the camera's
    side is not known, and nobody is hidden, whatever the shot opens."""
    state, shot_, zones, openings = _parts(jun="mid")
    openings = {**openings, "door_out": {"opening_id": "door_out", "between": ["zone_entry", outside]}}
    state["openings"]["door_out"] = "closed"
    assert v2._unseen_at_start(state, shot_, zones, openings, {"door_out", "door_front"}) == {}
    assert v2._unseen_at_start(state, shot_, zones, openings, {"door_out"}) == {}


def test_a_stand_that_is_not_a_name_is_ignored_and_the_foreground_decides():
    state, shot_, zones, openings = _parts()
    shot_ = {**shot_, "camera": {**shot_["camera"], "stand": {"zone": "zone_entry"}}}
    assert v2._unseen_at_start(state, shot_, zones, openings, {"door_front"}) == {"C_MINA": "door_front"}


# --- the shot spec, read whole ------------------------------------------------------------------------------------------


def _spec_scene() -> dict:
    """SH1: Dana takes a cup (hand), a bag (worn), a phone (pocket); Ori puts a key in a box. SH2: Dana alone in frame,
    the camera on Pim in the hall, who is not listed. SH3: nobody in frame (no events written at all). SH4: Quill, who
    stands in no zone, then Dana; a note lies in no zone; Dana held a pen from the start."""
    ms = {"size": "MS", "angle": "eye", "move": "dolly_in", "toward": HOST}
    both = [{"entity_id": HOST, "screen": "left", "depth": "fore"}, {"entity_id": VISITOR, "screen": "right", "depth": "mid"}]
    g = graph(SCENE, [_named(HOST, "z_bed", "Dana"), _named(VISITOR, "z_bed", "Ori"), _named(THIRD, "z_hall", "Pim"),
                      _named(QUILL, None, "Quill")], [
        shot("SH1", [ev("pick_up", HOST, target="p_cup", refs=P), ev("pick_up", HOST, target="p_bag", carry="worn", refs=P),
                     ev("pick_up", HOST, target="p_phone", carry="pocket", refs=P),
                     ev("pick_up", VISITOR, target="p_key", refs=P), ev("put_down", VISITOR, target="p_key", to="p_box",
                                                                         refs=P)],
             kind="scene_change", camera=ms, in_frame=both),
        shot("SH2", camera={"size": "WS", "angle": "high", "toward": THIRD},
             in_frame=[{"entity_id": HOST, "screen": "center", "depth": "mid"}]),
        shot("SH3", camera={"size": "LS", "angle": "low", "toward": "z_hall"}),
        shot("SH4", camera={"size": "MS", "angle": "eye", "toward": QUILL},
             in_frame=[{"entity_id": QUILL, "screen": "left", "depth": "mid"},
                       {"entity_id": HOST, "screen": "right", "depth": "mid"}]),
    ], props=[_prop("p_cup", "a chipped cup"), _prop("p_bag", "a shoulder bag"), _prop("p_phone", "a phone"),
              _prop("p_key", "a brass key"), _prop("p_box", "a wooden box"),
              {**_prop("p_book", "a red book"), "zone": "z_hall"}, {**_prop("p_note", "a folded note"), "zone": None},
              {**_prop("p_pen", "a pen"), "zone": None, "holder": HOST}], zones=ZONES)
    g["scene"]["shots"][2]["events"] = None
    # a zone staging wrote with no ID (never a place) and one with no description
    g["scene"]["geography"]["zones"] += [{"description": "a corner nobody named"}, {"zone_id": "z_attic"}]
    return g


@pytest.fixture(scope="module")
def spec_doc():
    stamped, res = _stamp(_spec_scene())
    assert [i for i in res["reviewItems"] if i.get("kind") == "event"] == []
    return _doc((SCENE, stamped))


KNOWN = {"knownCharacters": sorted([HOST, VISITOR, THIRD, QUILL]),
         "knownProps": ["p_bag", "p_book", "p_box", "p_cup", "p_key", "p_note", "p_pen", "p_phone"],
         "zones": {"z_bed": "the narrow bed", "z_hall": "the short hall", "z_attic": ""}}


def _member(entity, name, side, depth, zone, **extra):
    return {"entityId": entity, "name": name, "side": side, "depth": depth, "posture": "standing",
            "movement": "stationary", "zone": zone, **extra, "outfit": {"source": "sheet"}}


def _held(pid, description, holder):
    return {"entityId": pid, "heldBy": holder, "description": description}


def test_the_camera_s_unlisted_subject_is_seen_with_what_it_can_show(spec_doc):
    assert v2.shot_spec_v2(spec_doc, "SH2") == {
        "shotId": "SH2",
        "framing": {"size": "WS", "angle": "high", "move": None, "toward": "Pim"},
        "visibleCast": [_member(HOST, "Dana", "center", "mid", "z_bed"),
                        _member(THIRD, "Pim", None, None, "z_hall", subjectOnly=True)],
        # in hand and worn (never the pocketed phone or the key inside the box); what lies where the cast stands
        "props": [_held("p_bag", "a shoulder bag", HOST), _held("p_book", "a red book", None),
                  _held("p_box", "a wooden box", None), _held("p_cup", "a chipped cup", HOST),
                  _held("p_pen", "a pen", HOST)],
        "place": {"zone": "z_bed", "description": "the narrow bed"},
        **KNOWN,
    }


def test_a_frame_with_nobody_in_it_shows_no_prop_and_no_place(spec_doc):
    assert v2.shot_spec_v2(spec_doc, "SH3") == {
        "shotId": "SH3", "framing": {"size": "LS", "angle": "low", "move": None, "toward": "z_hall"},
        "visibleCast": [], "props": [], "place": {"zone": None, "description": None}, **KNOWN,
    }


def test_someone_in_no_zone_shows_no_loose_prop_and_the_place_is_the_first_zone_named(spec_doc):
    spec = v2.shot_spec_v2(spec_doc, "SH4")
    assert spec["visibleCast"] == [_member(QUILL, "Quill", "left", "mid", None), _member(HOST, "Dana", "right", "mid",
                                                                                         "z_bed")]
    assert spec["framing"] == {"size": "MS", "angle": "eye", "move": None, "toward": "Quill"}
    assert spec["place"] == {"zone": "z_bed", "description": "the narrow bed"}
    assert "p_note" not in {p["entityId"] for p in spec["props"]}  # lying in no zone: nowhere a cast member stands


def test_the_framing_names_the_listed_subject_and_says_how_the_camera_moves(spec_doc):
    spec = v2.shot_spec_v2(spec_doc, "SH1")
    assert spec["framing"] == {"size": "MS", "angle": "eye", "move": "dolly_in", "toward": "Dana"}
    assert [c["entityId"] for c in spec["visibleCast"]] == [HOST, VISITOR]
    assert all("subjectOnly" not in c for c in spec["visibleCast"])


def test_a_subject_who_is_not_present_is_not_added(spec_doc):
    doc = copy.deepcopy(spec_doc)
    entry = doc["sceneGraphs"][SCENE]["graph"]["stamp"]["reader"]["entry"]
    entry["characters"][THIRD]["present"] = False
    entry["characters"][THIRD]["zone"] = None
    spec = v2.shot_spec_v2(doc, "SH2")
    assert [c["entityId"] for c in spec["visibleCast"]] == [HOST] and spec["framing"]["toward"] == "Pim"


def test_the_door_that_hides_the_subject_is_named_else_called_the_door():
    doc = _door_doc()
    g = doc["sceneGraphs"]["SCENE_03"]["graph"]
    assert v2.shot_spec_v2(doc, "S03_SH01")["framing"]["toward"] == \
        "Pale wooden front door of Mina's flat with a steel lever handle"
    for o in g["scene"]["geography"]["openings"]:
        if o["opening_id"] == "door_front":
            o["description"] = ""
    g["stamp"]["reader"]["geo"]["openings"]["door_front"]["name"] = ""
    assert v2.shot_spec_v2(doc, "S03_SH01")["framing"]["toward"] == "the door"


@pytest.mark.parametrize("events", ["stand", ["stand"], [{"verb": "stand"}, 3]])
def test_malformed_events_in_any_shot_fail_closed_naming_the_shot(spec_doc, events):
    doc = copy.deepcopy(spec_doc)
    doc["sceneGraphs"][SCENE]["graph"]["scene"]["shots"][0]["events"] = events
    with pytest.raises(sg.StampedGraphError) as refused:
        v2.shot_spec_v2(doc, "SH2")
    assert str(refused.value) == "shot spec: the events of shot 'SH1' are malformed"


def test_a_shot_no_graph_holds_is_refused_as_the_shot_spec_s(spec_doc):
    with pytest.raises(sg.StampedGraphError) as refused:
        v2.shot_spec_v2(spec_doc, "SH9")
    assert str(refused.value) == "shot spec: no current scene graph holds shot 'SH9'"

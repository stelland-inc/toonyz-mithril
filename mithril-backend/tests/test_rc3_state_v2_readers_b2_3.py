"""SA-P4 B2-3: the ``places_for_shot`` and ``look_for_shot`` v2 readers (owner decisions Q-B2-3a to Q-B2-3d).

Both read the shot's **first frame** from ``walk_v2`` (Q-B2-3) and keep v1's selection and rendering. Places take
staging's own geography descriptions, as v1 (Q-B2-3a). The LOOK costume rule reads the verified walk: an outfit change
the walk did not apply is not one (Q-B2-3b). Malformed stamped state and ``in_frame`` fail closed (Q-B2-3d). Readers
are registered only into a monkeypatched registry here. Offline and $0: nothing calls a provider or Firestore."""

from __future__ import annotations

import asyncio
import copy
import os
import subprocess
import sys

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2 as v2
from app.workers.handlers.rc3_calls import zone_view_sources
from tests import rc4_e1_support as s
from tests.rc4_e1_support import HOST, VISITOR, char, ev, graph, shot
from tests.test_rc3_state_v2_readers import BACKEND, _roundtrip
from tests.test_rc3_state_v2_readers_b2 import _passthrough
from tests.test_rc3_zone_views import SOURCES, Runs, background

BOTH = [{"entity_id": HOST}, {"entity_id": VISITOR}]
ASSETS = [{"kind": "character", "entity_ref": HOST, "description": "adult, long black hair, dark eyes, tall"},
          {"kind": "character", "entity_ref": VISITOR, "description": "silver hair, grey eyes, a scar on the cheek"}]
Z_DOOR, Z_OUT = "inside the front door", "outside the front door (not modelled)"


def _doc(g: dict, scene_id: str = "S02_MEETING", assets=None) -> dict:
    return {"sceneGraphs": {scene_id: {"graph": g}}, "sceneGraphDigest": "d", "directionDigest": "d",
            "assets": ASSETS if assets is None else assets}


def _twin():
    """A graph both models read the same way: no cut-time change, no v4 verb, every event legal in both; a sourced
    outfit change and a sourced hair change (both applied by both models)."""
    return graph("S02_MEETING", [char(HOST, "z_bed", posture="lying", outfit="pyjamas"),
                                 char(VISITOR, None, present=False, outfit="dark coat")], [
        shot("SH1", kind="scene_change", in_frame=[{"entity_id": HOST}]),
        shot("SH2", [ev("stand", HOST), ev("change_outfit", HOST, refs=["P0036"], outfit="day clothes")],
             in_frame=[{"entity_id": HOST}]),
        shot("SH3", [ev("move", HOST, to="z_hall"), ev("enter", VISITOR, to="z_hall")], in_frame=BOTH),
        shot("SH4", [ev("change_hair", VISITOR, refs=["P0038"], detail="cropped silver hair")], in_frame=BOTH),
        shot("SH5", kind="cut_in", in_frame=[]),
    ], zones={"z_bed": "a narrow bed under the window", "z_hall": "the short hall by the door"})


def _stamp(g: dict, scene_id: str = "S02_MEETING", release: str = "all", **kw):
    res = v2.evaluate_scene(s.scene_input(g, scene_id, release=release, with_room=False, with_beats=False), None, **kw)
    return v2.scene_record(g, res)["graph"], res


def _ref_s02(describe_outside: bool = True):
    """REF S02 with frames and staging's geography: SH006 opens on a time skip whose cut-time reblock takes HOST to
    z_door (M50), and the visitor arrives during SH006 (M18) into the outside space."""
    g = s.ref_s02()
    for x in g["scene"]["shots"]:
        x["in_frame"] = copy.deepcopy(BOTH)
    zones = [("z_bed", "the bed"), ("z_door", Z_DOOR)] + ([("ext_z_door", Z_OUT)] if describe_outside else [])
    g["scene"]["geography"]["zones"] = [{"zone_id": z, "description": d} for z, d in zones]
    res = v2.evaluate_scene(s.scene_input(g, "S02_MEETING", release="all"), None)
    return g, v2.scene_record(g, res)["graph"], res


# --- places_for_shot ----------------------------------------------------------------------------------------------------


def test_places_twin_parity_with_v1():
    twin = _twin()
    stamped, res = _stamp(twin)
    assert res["status"] == "accepted"
    for x in twin["scene"]["shots"]:
        for first_frame in (False, True):
            assert v2.places_for_shot_v2(_doc(stamped), x["shot_id"], first_frame=first_frame) == \
                sg.places_for_shot(_doc(twin), x["shot_id"], first_frame=first_frame), (x["shot_id"], first_frame)
    assert v2.places_for_shot_v2(_doc(stamped), "SH5") == ["a narrow bed under the window"]  # nobody: the first zone


def test_the_keyframe_place_is_the_shot_s_first_frame_m50():
    unstamped, stamped, _ = _ref_s02()
    for first_frame in (True, False):
        assert sg.places_for_shot(_doc(unstamped), "SH006", first_frame=first_frame) == ["the bed"]  # v1: SH005's end
        assert v2.places_for_shot_v2(_doc(stamped), "SH006", first_frame=first_frame) == [Z_DOOR]


def test_outside_spaces_take_staging_s_description_else_the_room_s_own_words():
    _, stamped, _ = _ref_s02()
    assert v2.places_for_shot_v2(_doc(stamped), "SH009") == [Z_DOOR, Z_OUT]  # across the door: both, in frame order
    _, bare, _ = _ref_s02(describe_outside=False)
    # E2E 2026-11-18 (owner: "Pause, fix code first"), revising Q-B2-3a: a space staging did not describe takes the
    # room geometry's label for it, its "(not modelled)" note dropped; it was left out, and the hallway never had words.
    assert v2.places_for_shot_v2(_doc(bare), "SH009") == [Z_DOOR, "outside the front door"]


def test_places_read_the_stamp_not_a_tampered_graph_entry():
    _, stamped, _ = _ref_s02()
    tampered = copy.deepcopy(stamped)
    tampered["scene"]["entry"]["characters"][0]["zone"] = "z_door"
    tampered["scene"]["entry"]["characters"][1].update(present=True, zone="ext_z_door")
    for x in stamped["scene"]["shots"]:
        assert v2.places_for_shot_v2(_doc(tampered), x["shot_id"]) == v2.places_for_shot_v2(_doc(stamped), x["shot_id"])
    assert v2.places_for_shot_v2(_doc(tampered), "SH004") == ["the bed"]


# --- look_for_shot ------------------------------------------------------------------------------------------------------

CARDS = {HOST: {"hair": "long black", "eyes": "dark", "costume": "pyjamas"},
         VISITOR: {"hair": "silver", "eyes": "grey", "costume": "dark coat", "accessories": "a leather watch"}}


def test_look_twin_parity_with_v1_cards_or_sheets_and_a_missing_name():
    twin = _twin()
    twin["scene"]["entry"]["characters"][1]["name"] = ""  # a missing name falls back to the ID, as in v1
    stamped, res = _stamp(twin)
    assert res["status"] == "accepted"
    for x in twin["scene"]["shots"]:
        for first_frame in (False, True):
            for cards in (None, CARDS):
                assert v2.look_for_shot_v2(_doc(stamped), x["shot_id"], first_frame=first_frame, cards=cards) == \
                    sg.look_for_shot(_doc(twin), x["shot_id"], first_frame=first_frame, cards=cards), \
                    (x["shot_id"], first_frame, bool(cards))
    look = v2.look_for_shot_v2(_doc(stamped), "SH3", cards=CARDS)
    assert f"{VISITOR}: hair silver" in look and "wearing pyjamas" not in look  # the applied outfit change
    assert VISITOR not in (v2.look_for_shot_v2(_doc(stamped), "SH5", cards=CARDS) or "")  # changed hair: STAGING's


def test_the_keyframe_look_leaves_out_who_arrives_during_the_shot_m18():
    _, stamped, _ = _ref_s02()
    keyframe = v2.look_for_shot_v2(_doc(stamped), "SH006", first_frame=True)
    clip = v2.look_for_shot_v2(_doc(stamped), "SH006", first_frame=False)
    assert HOST in keyframe and VISITOR not in keyframe
    assert HOST in clip and VISITOR in clip


def test_a_change_outfit_the_walk_rejected_keeps_the_costume():
    rejected = graph("S02_MEETING", [char(HOST, "z_bed"), char(VISITOR, None, present=False, outfit="dark coat")], [
        shot("SH1", kind="scene_change", in_frame=[{"entity_id": HOST}]),
        shot("SH2", [ev("change_outfit", VISITOR, refs=["P0036"], outfit="raincoat"), ev("enter", VISITOR, to="z_bed")],
             in_frame=BOTH),
    ], zones={"z_bed": "the bed"})
    stamped, res = _stamp(rejected)
    assert "ACTOR_ABSENT" in [f["rule"] for f in res["findings"]]
    assert "wearing dark coat" not in sg.look_for_shot(_doc(rejected), "SH2", cards=CARDS)  # v1: staging's claim
    assert "wearing dark coat" in v2.look_for_shot_v2(_doc(stamped), "SH2", cards=CARDS)  # v2: nothing changed


def test_an_owner_accepted_outfit_change_leaves_the_costume_out():
    unsourced = graph("S02_MEETING", [char(HOST, "z_bed", outfit="pyjamas")], [
        shot("SH1", kind="scene_change", in_frame=[{"entity_id": HOST}]),
        shot("SH2", [ev("change_outfit", HOST, outfit="raincoat")], in_frame=[{"entity_id": HOST}]),
    ], zones={"z_bed": "the bed"})
    first = v2.evaluate_scene(s.scene_input(unsourced, "S02_MEETING", release="all", with_room=False, with_beats=False),
                              None)
    item = next(i for i in first["reviewItems"] if "OUTFIT_WITHOUT_SOURCE" in i["rules"])
    record = v2.build_answer_record(item, "accept_staged", reason="the owner checked the source", by={"uid": "owner-1"},
                                    at="2026-11-16T10:00:00Z", direction_digest="d")
    _, before = _stamp(unsourced)
    stamped, after = _stamp(unsourced, answers={record["itemId"]: record})
    assert before["effectiveExit"]["characters"][HOST]["outfit"] == "pyjamas"
    assert after["effectiveExit"]["characters"][HOST]["outfit"] == "raincoat"
    assert "wearing pyjamas" in sg.look_for_shot(_doc(unsourced), "SH2", cards=CARDS)  # v1: no source, no change
    assert "wearing pyjamas" not in v2.look_for_shot_v2(_doc(stamped), "SH2", cards=CARDS)  # v2: the owner applied it
    assert "wearing pyjamas" in v2.look_for_shot_v2(_doc(v2.scene_record(unsourced, before)["graph"]), "SH2",
                                                    cards=CARDS)  # unanswered: not applied


def test_a_cut_time_outfit_change_counts_as_applied():
    _, stamped, _ = _ref_s02()  # SH006 opens a time skip with HOST's sourced change_outfit at the cut (R8)
    look = v2.look_for_shot_v2(_doc(stamped), "SH005", cards=CARDS)
    assert f"{HOST}: hair long black; eyes dark." in look and "wearing pyjamas" not in look


@pytest.mark.parametrize("reader", ["places", "look"])
def test_malformed_stamped_state_or_in_frame_fails_closed(reader):
    call = (lambda d, sid: v2.places_for_shot_v2(d, sid)) if reader == "places" else \
        (lambda d, sid: v2.look_for_shot_v2(d, sid))
    _, stamped, _ = _ref_s02()
    corruptions = [
        lambda g: g["stamp"]["reader"]["entry"]["characters"].__setitem__(HOST, "x"),
        lambda g: g["stamp"]["reader"]["entry"].__setitem__("props", []),
        lambda g: g["stamp"]["reader"]["entry"]["characters"][HOST]["conditions"].append({"text": 5, "kind": None}),
        lambda g: g["scene"]["shots"][0].__setitem__("in_frame", "C_HOST_PRESENT"),
        lambda g: g["scene"]["shots"][0].__setitem__("in_frame", [{"entity_id": HOST}, "C_VISITOR_PRESENT"]),
    ]
    for corrupt in corruptions:
        broken = copy.deepcopy(stamped)
        corrupt(broken)
        with pytest.raises(sg.StampedGraphError):
            call(_doc(broken), "SH004")


@pytest.mark.parametrize("kind", ["ROOM_UNAVAILABLE", "ENGINE_ERROR"])
def test_both_readers_fail_closed_on_a_scene_the_engine_did_not_walk(kind, monkeypatch):
    res = _passthrough(kind, s.ref_episode()["scenes"][0]["effectiveExit"], monkeypatch)
    doc = _doc(v2.scene_record(s.ref_s03(), res)["graph"], "S03_WARNING")
    with pytest.raises(sg.StampedGraphError):
        v2.places_for_shot_v2(doc, "SH010")
    with pytest.raises(sg.StampedGraphError):
        v2.look_for_shot_v2(doc, "SH010")


def test_direct_calls_without_a_current_stamped_graph_or_shot_fail_closed():
    unstamped, stamped, _ = _ref_s02()
    no_graph = {"sceneGraphs": {}, "sceneGraphDigest": "d", "directionDigest": "d"}
    stale = {**_doc(stamped), "sceneGraphDigest": "old"}
    for doc, shot_id in ((no_graph, "SH004"), (_doc(unstamped), "SH004"), (_doc(stamped), "SH999"), (stale, "SH004")):
        with pytest.raises(sg.StampedGraphError):
            v2.places_for_shot_v2(doc, shot_id)
        with pytest.raises(sg.StampedGraphError):
            v2.look_for_shot_v2(doc, shot_id)


# --- through rc3_scene_graph, with an isolated registry -------------------------------------------------------------


@pytest.fixture
def registered(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})  # isolated: restored after the test
    v2.register_readers()
    return sg._V2_READERS


def test_json_round_trips_through_the_dispatch(registered, monkeypatch):
    def forbidden(*a, **k):
        raise AssertionError("a v1 state body ran on a stamped graph")
    for internal in ("apply_event", "_entry_violations"):
        monkeypatch.setattr(sg, internal, forbidden)
    for doc in (_doc(_stamp(_twin())[0]), _doc(_ref_s02()[1])):
        stored = _roundtrip(doc)
        for x in next(iter(doc["sceneGraphs"].values()))["graph"]["scene"]["shots"]:
            for first_frame in (False, True):
                assert sg.places_for_shot(stored, x["shot_id"], first_frame=first_frame) == \
                    v2.places_for_shot_v2(doc, x["shot_id"], first_frame=first_frame)
                for cards in (None, CARDS):
                    assert sg.look_for_shot(stored, x["shot_id"], first_frame=first_frame, cards=cards) == \
                        v2.look_for_shot_v2(doc, x["shot_id"], first_frame=first_frame, cards=cards)


def test_an_unknown_shot_through_the_dispatch_is_still_answered_by_v1(registered):
    doc = _doc(_ref_s02()[1])
    assert sg.places_for_shot(doc, "SH999") == [] and sg.look_for_shot(doc, "SH999") is None


def _visitor_alone():
    """REF S02 where SH008 frames only the visitor, outside the door."""
    g = _ref_s02()[0]
    g["scene"]["shots"][4]["in_frame"] = [{"entity_id": VISITOR}]
    res = v2.evaluate_scene(s.scene_input(g, "S02_MEETING", release="all"), None)
    return _doc(v2.scene_record(g, res)["graph"])


def test_the_zone_view_follows_the_verified_first_frame(registered):
    doc = _visitor_alone()
    assert v2.places_for_shot_v2(doc, "SH008", first_frame=True) == [Z_OUT]

    def view(shot_id):
        out = asyncio.run(zone_view_sources(Runs([background()]), "p", doc, shot_id, SOURCES, True, first_frame=True))
        return out["BG:L_FLAT"]["view"]

    assert view("SH008") == "view:hallway"  # only the visitor, outside the door
    assert view("SH004") == "medium"  # HOST in bed: the room's own image
    assert view("SH009") == "medium"  # across the door: one view must fit both places


def test_without_registration_the_zone_view_fails_closed_on_a_stamped_direction():
    assert sg._V2_READERS == {}
    with pytest.raises(sg.StampedGraphError):
        asyncio.run(zone_view_sources(Runs([background()]), "p", _visitor_alone(), "SH008", SOURCES, True, first_frame=True))


def test_a_fresh_process_registers_nothing_and_both_readers_fail_closed():
    code = (
        "import app.core.rc3_state_v2 as v2, app.core.rc3_scene_graph as sg\n"
        "import app.workers.handlers.rc3_calls, app.core.rc3_zone_views, app.core.rc3_sheet_cards\n"
        "from tests import rc4_e1_support as s\n"
        "assert sg._V2_READERS == {}, sg._V2_READERS\n"
        "g = v2.scene_record(s.ref_s02(), s.ref_episode()['scenes'][0])['graph']\n"
        "doc = {'sceneGraphs': {'S02_MEETING': {'graph': g}}, 'sceneGraphDigest': 'd', 'directionDigest': 'd'}\n"
        "for read in (lambda: sg.places_for_shot(doc, 'SH005'), lambda: sg.look_for_shot(doc, 'SH005', first_frame=True)):\n"
        "    try:\n"
        "        read()\n"
        "    except sg.StampedGraphError:\n"
        "        continue\n"
        "    raise SystemExit('a stamped direction was served without registration')\n"
        "assert sg._V2_READERS == {}\n"
        "print('isolated')\n"
    )
    done = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True,
                          env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}, check=False)
    assert done.returncode == 0 and done.stdout.strip() == "isolated", (done.stdout, done.stderr)

"""SA-P4 B2-4: the ``compile_performance`` v2 reader (owner decisions Q-B2-6, Q-B2-4a, Q-B2-4b).

v1's PERFORMANCE rendering over verified state: the verified entry's prop and character names, and with
``first_frame`` the shot's first-frame presence and cast (``walk_v2``); zone and door names stay staging's geography
descriptions (Q-B2-4b). ``performance_for_shot`` asks every graph of a direction for the shot, so a shot a graph does
not hold, or one with no performances, is ``None`` before the stamp is read (Q-B2-4a). Readers are registered only into
a monkeypatched registry here. Offline and $0: nothing calls a provider or Firestore."""

from __future__ import annotations

import copy
import os
import subprocess
import sys

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2 as v2
from tests import rc4_e1_support as s
from tests.rc4_e1_support import HOST, VISITOR, char, ev, graph, shot
from tests.test_rc3_state_v2_readers import BACKEND, _roundtrip
from tests.test_rc3_state_v2_readers_b2 import _passthrough

BOTH = [{"entity_id": HOST}, {"entity_id": VISITOR}]


def perf(eid: str, nuance: str, **kw) -> dict:
    return {"entity_id": eid, "nuance": nuance, "intensity": 3, **kw}


def _doc(*graphs) -> dict:
    return {"sceneGraphs": {f"S{i}": {"graph": g} for i, g in enumerate(graphs)}, "sceneGraphDigest": "d",
            "directionDigest": "d"}


def _twin():
    """A graph both models read the same way: performances with a path, a shift, intents and gazes at a zone, a door,
    a character and an unnamed ID; no cut-time change."""
    g = graph("S02_MEETING", [char(HOST, "z_bed", posture="lying"), char(VISITOR, None, present=False)], [
        shot("SH1", kind="scene_change", in_frame=[{"entity_id": HOST}]),
        shot("SH2", [ev("stand", HOST), ev("open", HOST, target="o_door")], in_frame=[{"entity_id": HOST}]),
        shot("SH3", [ev("enter", VISITOR, to="z_hall")], in_frame=BOTH),
    ], zones={"z_bed": "a narrow bed", "z_hall": "the short hall"})
    g["scene"]["geography"]["openings"] = [{"opening_id": "o_door", "between": ["z_bed", "z_hall"],
                                            "description": "the front door"}]
    g["scene"]["shots"][0]["performances"] = [perf(HOST, "neutral.calm", gaze="z_hall", intent="waking slowly.")]
    g["scene"]["shots"][1]["performances"] = [perf(HOST, "neutral.attentive", gaze="o_door", start_nuance="neutral.calm",
                                                   end_nuance="neutral.attentive")]
    g["scene"]["shots"][2]["performances"] = [
        perf(HOST, "neutral.attentive", gaze=VISITOR,
             nuance_path=[{"nuance": "neutral.calm", "at": 0}, {"nuance": "laugh.genuine", "at": 0.6, "cue": "the joke"}]),
        perf(VISITOR, "laugh.genuine", gaze="C_UNNAMED_ID")]
    return g


def _stamp(g: dict):
    res = v2.evaluate_scene(s.scene_input(g, "S02_MEETING", release="all", with_room=False, with_beats=False), None)
    return v2.scene_record(g, res)["graph"], res


@pytest.fixture
def registered(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})  # isolated: restored after the test
    v2.register_readers()
    return sg._V2_READERS


# --- v1 parity and the v1 contract -------------------------------------------------------------------------------------


def test_twin_parity_with_v1_on_all_six_comparisons():
    twin = _twin()
    stamped, res = _stamp(twin)
    assert res["status"] == "accepted"
    compared = 0
    for x in twin["scene"]["shots"]:
        for first_frame in (False, True):
            assert v2.compile_performance_v2(stamped, x["shot_id"], {}, first_frame=first_frame) == \
                sg.compile_performance(twin, x["shot_id"], {}, first_frame=first_frame), (x["shot_id"], first_frame)
            compared += 1
    assert compared == 6
    # The caller's names merge where v1 merges them: after the geography, before the characters.
    for extra in ({"z_hall": "a caller's hall"}, {HOST: "Caller Name"}):
        assert v2.compile_performance_v2(stamped, "SH1", extra) == sg.compile_performance(twin, "SH1", extra)


def test_a_shot_this_graph_does_not_hold_or_without_performances_is_none_before_the_stamp_is_read(monkeypatch):
    stamped, _ = _stamp(_twin())
    no_perf = copy.deepcopy(stamped)
    no_perf["scene"]["shots"][0]["performances"] = []
    p1_stamp = v2.stamp(_twin())  # no reader context
    corrupt = copy.deepcopy(stamped)
    corrupt["stamp"]["reader"]["entry"] = "broken"
    unwalked = [v2.scene_record(s.ref_s03(), _passthrough(kind, s.ref_episode()["scenes"][0]["effectiveExit"],
                                                          monkeypatch))["graph"]
                for kind in ("ROOM_UNAVAILABLE", "ENGINE_ERROR")]
    for g in (stamped, p1_stamp, corrupt, *unwalked):
        assert v2.compile_performance_v2(g, "SH999", {}) is None
        assert v2.compile_performance_v2(g, "SH999", {}, first_frame=True) is None
    assert v2.compile_performance_v2(no_perf, "SH1", {}) is None
    for g in unwalked:  # REF S03 has no performances: None, the stamp unread
        assert v2.compile_performance_v2(g, "SH010", {}) is None


# --- verified state ------------------------------------------------------------------------------------------------------


def test_names_come_from_the_verified_entry():
    s03 = s.ref_s03()  # staging leaves out the inherited visitor; HOST looks at him
    s03["scene"]["entry"]["characters"] = [c for c in s03["scene"]["entry"]["characters"] if c["entity_id"] != VISITOR]
    s03["scene"]["shots"][0]["in_frame"] = copy.deepcopy(BOTH)
    s03["scene"]["shots"][0]["performances"] = [perf(HOST, "neutral.attentive", gaze=VISITOR), perf(VISITOR, "neutral.calm")]
    res = v2.evaluate_scene(s.scene_input(s03, "S03_WARNING", release="none"), s.ref_episode()["scenes"][0]["effectiveExit"])
    stamped = v2.scene_record(s03, res)["graph"]
    assert "looking at" not in sg.compile_performance(s03, "SH010", {})  # v1: an unnamed ID-like gaze is dropped
    assert f"looking at {VISITOR}" in v2.compile_performance_v2(stamped, "SH010", {})  # v2: the verified entry names him


def test_first_frame_presence_is_verified_not_staging_s_claim():
    s03 = s.ref_s03()  # staging claims the visitor is present; the verified entry keeps him away
    s03["scene"]["shots"][0]["in_frame"] = copy.deepcopy(BOTH)
    s03["scene"]["shots"][0]["performances"] = [perf(HOST, "neutral.attentive"), perf(VISITOR, "laugh.genuine")]
    inherited = copy.deepcopy(s.ref_episode()["scenes"][0]["effectiveExit"])
    inherited["characters"][VISITOR]["present"] = False
    res = v2.evaluate_scene(s.scene_input(s03, "S03_WARNING", release="none"), inherited)
    stamped = v2.scene_record(s03, res)["graph"]
    assert VISITOR in sg.compile_performance(s03, "SH010", {}, first_frame=True)
    keyframe = v2.compile_performance_v2(stamped, "SH010", {}, first_frame=True)
    assert HOST in keyframe and VISITOR not in keyframe


def test_the_keyframe_leaves_out_who_arrives_during_the_shot_m18():
    g = s.ref_s02()  # the visitor arrives during SH006
    g["scene"]["shots"][2]["in_frame"] = copy.deepcopy(BOTH)
    g["scene"]["shots"][2]["performances"] = [perf(HOST, "neutral.attentive"), perf(VISITOR, "laugh.genuine")]
    res = v2.evaluate_scene(s.scene_input(g, "S02_MEETING", release="all"), None)
    stamped = v2.scene_record(g, res)["graph"]
    keyframe = v2.compile_performance_v2(stamped, "SH006", {}, first_frame=True)
    clip = v2.compile_performance_v2(stamped, "SH006", {})
    assert HOST in keyframe and VISITOR not in keyframe
    assert HOST in clip and VISITOR in clip


def test_a_tampered_graph_entry_changes_nothing_and_nothing_is_mutated():
    stamped, _ = _stamp(_twin())
    tampered = copy.deepcopy(stamped)
    for c in tampered["scene"]["entry"]["characters"]:
        c["name"] = "Someone Else"
        c["present"] = True
    before = copy.deepcopy(stamped)
    for x in stamped["scene"]["shots"]:
        for first_frame in (False, True):
            assert v2.compile_performance_v2(tampered, x["shot_id"], {}, first_frame=first_frame) == \
                v2.compile_performance_v2(stamped, x["shot_id"], {}, first_frame=first_frame)
    assert stamped == before  # the reader changed neither the graph nor its stamp


# --- fail closed ------------------------------------------------------------------------------------------------------


def test_malformed_state_in_frame_or_performances_fail_closed_when_the_shot_has_performances():
    stamped, _ = _stamp(_twin())
    corruptions = [
        lambda g: g["stamp"]["reader"]["entry"]["characters"].__setitem__(HOST, "x"),
        lambda g: g["stamp"]["reader"]["entry"].__setitem__("props", []),
        lambda g: g["stamp"]["reader"]["entry"]["characters"][HOST]["conditions"].append({"text": 5, "kind": None}),
        lambda g: g["scene"]["shots"][2].__setitem__("in_frame", "C_HOST_PRESENT"),
        lambda g: g["scene"]["shots"][2].__setitem__("in_frame", [{"entity_id": HOST}, VISITOR]),
        lambda g: g["scene"]["shots"][2].__setitem__("performances", "laugh"),
        lambda g: g["scene"]["shots"][2]["performances"].append("laugh.genuine"),
        lambda g: g.__setitem__("stamp", {"stateModel": "rc4.1", "doorModel": "v2"}),  # no reader context
    ]
    for corrupt in corruptions:
        broken = copy.deepcopy(stamped)
        corrupt(broken)
        for first_frame in (False, True):
            with pytest.raises(sg.StampedGraphError):
                v2.compile_performance_v2(broken, "SH3", {}, first_frame=first_frame)


@pytest.mark.parametrize("kind", ["ROOM_UNAVAILABLE", "ENGINE_ERROR"])
def test_an_unwalked_scene_with_performances_fails_closed(kind, monkeypatch):
    g = s.ref_s03()
    g["scene"]["shots"][0]["performances"] = [perf(HOST, "neutral.attentive")]
    stamped = v2.scene_record(g, _passthrough(kind, s.ref_episode()["scenes"][0]["effectiveExit"], monkeypatch))["graph"]
    for first_frame in (False, True):
        with pytest.raises(sg.StampedGraphError):
            v2.compile_performance_v2(stamped, "SH010", {}, first_frame=first_frame)


# --- through rc3_scene_graph ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("stamped_first", [True, False])
def test_performance_for_shot_over_a_mixed_direction_in_either_order(registered, stamped_first):
    twin = _twin()
    other = copy.deepcopy(twin)  # an unstamped scene with its own shot IDs
    for x in other["scene"]["shots"]:
        x["shot_id"] = "U" + x["shot_id"]
    stamped, _ = _stamp(twin)
    doc = _doc(stamped, other) if stamped_first else _doc(other, stamped)
    for x in twin["scene"]["shots"]:
        assert sg.performance_for_shot(doc, x["shot_id"], {}) == v2.compile_performance_v2(stamped, x["shot_id"], {})
        assert sg.performance_for_shot(doc, "U" + x["shot_id"], {}) == sg.compile_performance(other, "U" + x["shot_id"], {})
    assert sg.performance_for_shot(doc, "SH999", {}) is None


def test_json_round_trips_through_the_dispatch_and_no_v1_state_body_runs(registered, monkeypatch):
    def forbidden(*a, **k):
        raise AssertionError("a v1 state body ran on a stamped graph")
    for internal in ("apply_event", "_entry_violations"):
        monkeypatch.setattr(sg, internal, forbidden)
    stamped, _ = _stamp(_twin())
    stored = _roundtrip(stamped)
    for x in stamped["scene"]["shots"]:
        for first_frame in (False, True):
            assert sg.compile_performance(stored, x["shot_id"], {}, first_frame=first_frame) == \
                v2.compile_performance_v2(stamped, x["shot_id"], {}, first_frame=first_frame)
            assert sg.performance_for_shot(_doc(stored), x["shot_id"], {}, first_frame=first_frame) == \
                v2.compile_performance_v2(stamped, x["shot_id"], {}, first_frame=first_frame)


def test_without_registration_a_stamped_graph_still_fails_closed():
    stamped, _ = _stamp(_twin())
    assert sg._V2_READERS == {}
    with pytest.raises(sg.StampedGraphError):
        sg.compile_performance(stamped, "SH1", {})
    with pytest.raises(sg.StampedGraphError):
        sg.performance_for_shot(_doc(stamped), "SH1", {})


def test_a_fresh_process_registers_nothing_and_the_reader_fails_closed():
    code = (
        "import app.core.rc3_state_v2 as v2, app.core.rc3_scene_graph as sg\n"
        "import app.prompts.rc3_performance_lexicon\n"
        "from tests import test_rc3_state_v2_readers_b2_4 as t\n"
        "assert sg._V2_READERS == {}, sg._V2_READERS\n"
        "stamped, _ = t._stamp(t._twin())\n"
        "for read in (lambda: sg.compile_performance(stamped, 'SH1', {}), lambda: sg.performance_for_shot(t._doc(stamped), 'SH1', {})):\n"
        "    try:\n"
        "        read()\n"
        "    except sg.StampedGraphError:\n"
        "        continue\n"
        "    raise SystemExit('a stamped graph was served without registration')\n"
        "assert sg._V2_READERS == {}\n"
        "print('isolated')\n"
    )
    done = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True,
                          env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}, check=False)
    assert done.returncode == 0 and done.stdout.strip() == "isolated", (done.stdout, done.stderr)

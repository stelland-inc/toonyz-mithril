"""SA-P4 B2-1: the ``walk`` and ``initial_state`` v2 readers (owner decisions Q-B2-3, Q-B2-4, Q-B2-5).

``walk``'s ``states[i]`` is shot i's first frame, after cut-time changes, and ``states[n]`` the verified exit; the end
of a shot is a truncated re-walk, never ``states[i + 1]``. A scene the engine did not walk has no shot states (fail
closed); ``initial_state`` is then the inherited verified state. Readers are registered only into a monkeypatched
registry here; importing the engine registers nothing, and production keeps failing closed on stamped graphs.

F2 (an integration blocker, not addressed in B2-1): the S0 monitor (``rc3_scene_state.episode_state``) calls
``rc3_scene_graph.apply_event`` directly, which no stamp check guards. Pinned below: today it fails closed because
nothing is registered; with readers registered it would run v1 transitions on a stamped graph. It must be closed before
any production activation. Offline and $0: nothing calls a provider or Firestore."""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_scene_state as ss
from app.core import rc3_state_v2 as v2
from tests import rc4_e1_support as s
from tests.rc4_e1_support import HOST, VISITOR, char, ev, graph, shot
from tests.test_rc3_state_v2_readers import BACKEND, _ref_cases, _roundtrip, all_cases


def _record(case: int = 0):
    _, g, res = _ref_cases()[case]
    return v2.scene_record(g, res)["graph"], res


def _walked_cases():
    return [(label, g, res) for label, g, res in all_cases() if not res["reader"]["passthrough"]]


def _truncated(stamped: dict, shots: int) -> dict:
    out = copy.deepcopy(stamped)
    out["scene"]["shots"] = out["scene"]["shots"][:shots]
    return out


@pytest.fixture
def registered(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})  # isolated: restored after the test
    v2.register_readers()
    return sg._V2_READERS


# --- walk: state order (Q-B2-3) ---------------------------------------------------------------------------------------


def test_walk_returns_each_shot_s_first_frame_then_the_verified_exit():
    for label, g, res in _walked_cases():
        stamped = v2.scene_record(g, res)["graph"]
        states, _ = v2.walk_v2(stamped)
        geo = res["reader"]["geo"]
        assert len(states) == len(stamped["scene"]["shots"]) + 1, label
        assert states[:-1] == [v2.project_v1(state, geo) for state in res["states"]], label
        assert states[-1] == v2.project_v1(res["effectiveExit"], geo), label


def test_a_cut_time_change_is_in_the_next_first_frame_never_the_previous_shot_s_end():
    stamped, res = _record(0)  # REF S02: SH006 opens on a time skip with a cut-time reblock and outfit change (R8)
    states, _ = v2.walk_v2(stamped)
    _, end_of_sh005 = v2.effective_states(_truncated(stamped, 2))  # the end of shot 1: a truncated re-walk
    end = v2.project_v1(end_of_sh005, res["reader"]["geo"])["characters"][HOST]
    first_frame = states[2]["characters"][HOST]
    assert (end["zone"], end["outfit"], end["movement"], end["condition"]) == ("z_bed", "nightwear", "stationary", "drowsy")
    assert (first_frame["zone"], first_frame["outfit"], first_frame["movement"], first_frame["condition"]) == \
        ("z_door", s.OUTFIT_DAY, "running", "")
    assert states[2] != v2.project_v1(end_of_sh005, res["reader"]["geo"])


def test_walk_violations_are_the_walk_s_own_findings_and_v1_s_shot_mismatch():
    inherited = s.ref_episode()["scenes"][0]["effectiveExit"]
    g = s.run("run2")["S03_WARNING"]["graph"]
    res = v2.evaluate_scene(s.scene_input(g, "S03_WARNING", release="none"), inherited)
    stamped = v2.scene_record(g, res)["graph"]
    _, violations = v2.walk_v2(stamped)
    assert violations and violations == [v for v in res["violations"] if v["shot_id"] is not None]
    shot_ids = [x["shot_id"] for x in stamped["scene"]["shots"]]
    assert v2.walk_v2(stamped, shot_ids)[1] == violations
    mismatch = v2.walk_v2(stamped, shot_ids[:-1])[1]
    assert mismatch[0]["code"] == "SHOTS_MISMATCH" and mismatch[0]["level"] == sg.ERROR and mismatch[1:] == violations


# --- initial_state: the verified entry --------------------------------------------------------------------------------


def test_initial_state_is_the_verified_entry_projected():
    for label, g, res in _walked_cases():
        stamped = v2.scene_record(g, res)["graph"]
        assert v2.initial_state_reader(stamped) == v2.project_v1(res["reader"]["entry"], res["reader"]["geo"]), label


def test_a_tampered_graph_entry_reaches_neither_reader():
    stamped, _ = _record(1)
    tampered = copy.deepcopy(stamped)
    tampered["scene"]["entry"]["characters"][0]["zone"] = "z_corridor"
    tampered["scene"]["entry"]["props"] = []
    assert v2.walk_v2(tampered) == v2.walk_v2(stamped)
    assert v2.initial_state_reader(tampered) == v2.initial_state_reader(stamped)
    assert "z_corridor" not in json.dumps([v2.walk_v2(tampered), v2.initial_state_reader(tampered)])


# --- pass-through scenes and fail-closed stamps (Q-B2-4) ---------------------------------------------------------------


def _passthrough(kind: str, inherited, monkeypatch):
    scene = s.scene_input(s.ref_s03(), "S03_WARNING", release="none")
    if kind == "ROOM_UNAVAILABLE":
        return v2.evaluate_scene(dict(scene, roomUnavailable=True), inherited)

    def boom(*a, **k):
        raise KeyError("broken")
    with monkeypatch.context() as patch:
        patch.setattr(v2, "_evaluate", boom)
        return v2.evaluate_scene(scene, inherited)


@pytest.mark.parametrize("kind", ["ROOM_UNAVAILABLE", "ENGINE_ERROR"])
def test_a_scene_the_engine_did_not_walk_has_no_shot_states_but_keeps_the_inherited_entry(kind, monkeypatch):
    inherited = s.ref_episode()["scenes"][0]["effectiveExit"]
    res = _passthrough(kind, inherited, monkeypatch)
    assert res["reader"]["passthrough"] == kind
    stamped = v2.scene_record(s.ref_s03(), res)["graph"]
    with pytest.raises(sg.StampedGraphError):
        v2.walk_v2(stamped)
    assert v2.initial_state_reader(stamped) == v2.project_v1(inherited)  # no room geometry: no space or side
    nothing = v2.scene_record(s.ref_s03(), _passthrough(kind, None, monkeypatch))["graph"]
    with pytest.raises(sg.StampedGraphError):
        v2.initial_state_reader(nothing)  # nothing inherited: no verified entry, none invented


def test_both_readers_fail_closed_on_an_unreadable_stamp():
    stamped, _ = _record(0)
    p1_stamp = v2.stamp(s.ref_s02())
    partial = copy.deepcopy(stamped)
    del partial["stamp"]["reader"]["entry"]
    other = copy.deepcopy(stamped)
    other["stamp"]["stateModel"] = "rc9"
    for broken in (p1_stamp, partial, other):
        for reader in (v2.walk_v2, v2.initial_state_reader):
            with pytest.raises(sg.StampedGraphError):
                reader(broken)


# --- through rc3_scene_graph, with an isolated registry -------------------------------------------------------------


def test_json_round_trips_through_the_dispatch(registered, monkeypatch):
    def forbidden(*a, **k):
        raise AssertionError("a v1 state body ran on a stamped graph")
    for internal in ("apply_event", "_entry_violations"):
        monkeypatch.setattr(sg, internal, forbidden)
    for label, g, res in _walked_cases():
        stored = _roundtrip(v2.scene_record(g, res)["graph"])
        shot_ids = [x["shot_id"] for x in stored["scene"]["shots"]]
        states, violations = sg.walk(stored, shot_ids)  # a tuple, as v1's; JSON holds it as a list
        assert [states, violations] == _roundtrip(v2.walk_v2(v2.scene_record(g, res)["graph"], shot_ids)), label
        assert sg.initial_state(stored) == _roundtrip(v2.initial_state_reader(v2.scene_record(g, res)["graph"])), label


def test_twin_parity_with_v1_where_both_models_read_the_graph_the_same_way(registered):
    plain = graph("S02_MEETING", [char(HOST, "z_bed", posture="lying", outfit="nightwear"), char(VISITOR, None, present=False)],
                  [shot("SH1", kind="scene_change"),
                   shot("SH2", [ev("stand", HOST), ev("pick_up", HOST, target="p_cup"), ev("open", HOST, target="o_door")]),
                   shot("SH3", [ev("move", HOST, to="z_hall"), ev("enter", VISITOR, to="z_hall")])],
                  props=[{"prop_id": "p_cup", "description": "a cup", "zone": "z_bed", "holder": None, "condition": ""}],
                  openings=[{"opening_id": "o_door", "state": "closed"}], zones={"z_bed": "bed", "z_hall": "hall"})
    plain["scene"]["geography"]["openings"] = [{"opening_id": "o_door", "between": ["z_bed", "z_hall"], "description": "a door"}]
    res = v2.evaluate_scene(s.scene_input(plain, "S02_MEETING", release="all", with_room=False, with_beats=False), None)
    assert res["status"] == "accepted"
    stamped = v2.scene_record(plain, res)["graph"]
    (v2_states, v2_violations), (v1_states, v1_violations) = sg.walk(stamped), sg.walk(plain)
    assert len(v2_states) == len(v1_states) == 4 and v2_violations == v1_violations == []
    for i, (a, b) in enumerate(zip(v2_states, v1_states)):
        assert a["openings"] == b["openings"], i
        for cid in (HOST, VISITOR):
            for key in ("present", "zone", "posture", "holding", "outfit", "condition"):
                assert a["characters"][cid][key] == b["characters"][cid][key], (i, cid, key)
    v2_entry, v1_entry = sg.initial_state(stamped), sg.initial_state(plain)
    for cid in (HOST, VISITOR):
        for key, value in v1_entry["characters"][cid].items():
            assert v2_entry["characters"][cid][key] == value, (cid, key)


@pytest.mark.parametrize("only", ["walk", "initial_state"])
def test_one_reader_registered_alone_never_opens_the_other(only, monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers([only])
    stamped, _ = _record(1)
    served, closed = (sg.walk, sg.initial_state) if only == "walk" else (sg.initial_state, sg.walk)
    assert served(stamped)
    with pytest.raises(sg.StampedGraphError):
        closed(stamped)


# --- production isolation ---------------------------------------------------------------------------------------------


def test_a_fresh_process_registers_nothing_and_stamped_graphs_fail_closed():
    code = (
        "import app.core.rc3_state_v2 as v2, app.core.rc3_scene_graph as sg\n"
        "import app.core.rc3_staging, app.core.rc3_scene_state, app.core.rc3_visual_qa, app.core.rc3_shot_spec\n"
        "import app.core.rc3_vocal_plan, app.core.rc3_ledger, app.core.story_checks, app.core.rc3_episode_state\n"
        "import app.core.rc3_sound_plan\n"
        "from tests import rc4_e1_support as s\n"
        "assert sg._V2_READERS == {}, sg._V2_READERS\n"
        "res = s.ref_episode()['scenes'][0]\n"
        "g = v2.scene_record(s.ref_s02(), res)['graph']\n"
        "for read in (sg.walk, sg.initial_state, sg.end_state):\n"
        "    try:\n"
        "        read(g)\n"
        "    except sg.StampedGraphError:\n"
        "        continue\n"
        "    raise SystemExit(f'{read.__name__} served a stamped graph without registration')\n"
        "assert sg._V2_READERS == {}\n"
        "print('isolated')\n"
    )
    done = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True,
                          env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}, check=False)
    assert done.returncode == 0 and done.stdout.strip() == "isolated", (done.stdout, done.stderr)


def _stamped_direction():
    stamped, _ = _record(1)  # REF S03, stamped
    script = {"scenes": [next(x for x in s.load("script_scenes.json") if x["scene_id"] == "S03_WARNING")]}
    shots = [{"shot_id": x["shot_id"], "scene_id": "S03_WARNING"} for x in stamped["scene"]["shots"]]
    return script, {"direction": {"shots": shots}, "sceneGraphs": {"S03_WARNING": {"graph": stamped}}}


def test_f2_the_s0_monitor_fails_closed_on_a_stamped_direction_while_nothing_is_registered():
    script, doc = _stamped_direction()
    assert sg._V2_READERS == {}
    with pytest.raises(sg.StampedGraphError):
        ss.episode_state(script, doc)


@pytest.mark.xfail(strict=True, raises=AssertionError,
                   reason="F2, an integration blocker: the S0 monitor calls rc3_scene_graph.apply_event (unguarded) "
                          "after initial_state, so with readers registered v1 transitions run on a stamped graph")
def test_f2_the_s0_monitor_never_runs_v1_transitions_on_a_stamped_graph(registered, monkeypatch):
    script, doc = _stamped_direction()
    reached = []
    real = sg.apply_event

    def spy(state, event, shot_id, g):
        if sg._stamped(g):
            reached.append(event.get("verb"))
        return real(state, event, shot_id, g)

    monkeypatch.setattr(sg, "apply_event", spy)
    ss.episode_state(script, doc)
    assert reached == [], f"v1 apply_event ran on a stamped graph for {reached}"

"""SA-P4 increment 1 (P4-B1): the stamp's reader context (owner decision Q1), ``effective_states``, ``project_v1`` and
the ``end_state`` reader, with its isolation: importing the engine registers no reader, nothing in ``app`` registers
one, and a stamped graph still fails closed in production. Offline and $0: nothing calls a provider or Firestore."""

from __future__ import annotations

import ast
import copy
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2 as v2
from tests import rc4_e1_support as s
from tests.rc4_e1_support import HOST, VISITOR, char, ev, graph, shot

BACKEND = Path(__file__).resolve().parents[1]
APP = BACKEND / "app"
STAMP_LIMIT = 16 * 1024  # bytes, UTF-8 JSON: the plan's per-scene budget for the stamp (F14)


def _roundtrip(value):
    """As Firestore would hand it back: JSON types only."""
    return json.loads(json.dumps(value, ensure_ascii=False, default=str))


# --- every evaluated scene the tests reconstruct --------------------------------------------------------------------


def _ref_cases():
    scenes = [s.scene_input(s.ref_s02(), "S02_MEETING", release="all"),
              s.scene_input(s.ref_s03(), "S03_WARNING", release="none")]
    return [(f"REF {sc['sceneId']}", sc["graph"], res) for sc, res in zip(scenes, s.ref_episode()["scenes"])]


def _answered_case():
    """M93's positional acceptance: the owner's answer changes the walk (an engine-written owner_instruction)."""
    inherited = v2.evaluate_scene(s.scene_input(graph("S02_MEETING", [char(HOST, "z_door")],
                                                      [shot("SH1", kind="scene_change")]), "S02_MEETING"), None)["effectiveExit"]
    moved = s.scene_input(graph("S03_WARNING", [char(HOST, "z_window")],
                                [shot("SH9", kind="scene_change"), shot("SH10", [ev("sit", HOST, refs=["P0074"])])]),
                          "S03_WARNING", release="none")
    first = v2.evaluate_scene(moved, inherited)
    item = next(i for i in first["reviewItems"] if i.get("entity") == HOST and "ENTRY_DEPARTURE" in i["rules"])
    record = v2.build_answer_record(item, "accept_staged", reason="the owner checked the source", by={"uid": "owner-1"},
                                    at="2026-11-15T10:00:00Z", direction_digest="digest-1")
    second = v2.evaluate_scene(moved, inherited, answers={record["itemId"]: record})
    return [("answered: before", moved["graph"], first), ("answered: after", moved["graph"], second)]


def _stored_cases():
    """The five stored stagings' scenes, chained on effective exits as the v4 chain will be (the dry run's chain)."""
    rooms, scripts = s.load("bible_rooms.json"), s.load("script_scenes.json")
    build = v2.constrained_for_v4(rooms)
    out = []
    for label, staging in s.load("stored_stagings.json").items():
        previous, last = None, None
        for scene in scripts:
            g = (staging.get(scene["scene_id"]) or {}).get("graph")
            release = build(scene, previous, last, "main")["initial_state"]["release"]
            if g:
                res = v2.evaluate_scene({"sceneId": scene["scene_id"], "graph": g, "beats": scene.get("beats"),
                                         "room": v2.derive_room(rooms.get(scene.get("location_ref"))),
                                         "release": release, "decisionContinuous": release == "none"}, previous)
                out.append((f"{label} {scene['scene_id']}", g, res))
                previous = res["effectiveExit"]
            last = scene
    return out


def _passthrough_cases():
    inherited = s.ref_episode()["scenes"][0]["effectiveExit"]
    unreadable = dict(s.scene_input(s.ref_s03(), "S03_WARNING", release="none"), roomUnavailable=True)
    return [("ROOM_UNAVAILABLE", s.ref_s03(), v2.evaluate_scene(unreadable, inherited))]


def all_cases():
    return _ref_cases() + _answered_case() + _stored_cases() + _passthrough_cases()


# --- reconstruction (owner decision Q1) -----------------------------------------------------------------------------


def test_every_stamped_scene_reconstructs_its_evaluated_states_exactly():
    cases = all_cases()
    assert len(cases) >= 17
    for label, g, res in cases:
        record = _roundtrip(v2.scene_record(g, res))
        stamp = record["graph"]["stamp"]
        assert set(stamp["reader"]) == set(v2.READER_KEYS), label
        states, exit_state = v2.effective_states(record["graph"])
        assert [states, exit_state] == _roundtrip([res["states"], res["effectiveExit"]]), label


def test_an_engine_failure_reconstructs_as_the_inherited_state_passed_on(monkeypatch):
    def boom(*a, **k):
        raise KeyError("broken")
    monkeypatch.setattr(v2, "_evaluate", boom)
    inherited = s.ref_episode()["scenes"][0]["effectiveExit"]
    res = v2.evaluate_scene(s.scene_input(s.ref_s03(), "S03_WARNING", release="none"), inherited)
    assert res["findings"][0]["rule"] == "ENGINE_ERROR" and res["reader"]["passthrough"] == "ENGINE_ERROR"
    monkeypatch.undo()
    record = _roundtrip(v2.scene_record(s.ref_s03(), res))
    assert v2.effective_states(record["graph"]) == ([], _roundtrip(inherited))


def test_the_reader_context_is_rewritten_on_every_re_evaluation():
    (_, g, before), (_, _, after) = _answered_case()
    first = v2.scene_record(g, before)
    second = v2.scene_record(first["graph"], after)  # the stamped graph, re-evaluated with the owner's answer
    assert first["graph"]["stamp"]["reader"]["answers"] == {} and second["graph"]["stamp"]["reader"]["answers"]
    assert v2.effective_states(second["graph"]) == (after["states"], after["effectiveExit"])
    assert v2.effective_states(second["graph"]) != v2.effective_states(first["graph"])


def test_the_stamp_not_staging_s_entry_is_the_source_of_the_reconstructed_state():
    _, g, res = _ref_cases()[1]
    record = v2.scene_record(g, res)
    tampered = copy.deepcopy(record["graph"])
    tampered["scene"]["entry"]["characters"][0]["zone"] = "z_corridor"
    tampered["scene"]["entry"]["props"] = []
    assert v2.effective_states(tampered) == v2.effective_states(record["graph"])
    assert "z_corridor" not in json.dumps(v2.end_state_v2(tampered))


def test_a_stamp_without_a_complete_reader_context_fails_closed():
    _, g, res = _ref_cases()[0]
    with pytest.raises(sg.StampedGraphError):
        v2.effective_states(v2.stamp(g))  # a P1 stamp: no reader context
    partial = v2.scene_record(g, res)["graph"]
    del partial["stamp"]["reader"]["answers"]
    with pytest.raises(sg.StampedGraphError):
        v2.effective_states(partial)
    other = v2.scene_record(g, res)["graph"]
    other["stamp"]["stateModel"] = "rc9"
    with pytest.raises(sg.StampedGraphError):
        v2.end_state_v2(other)


def test_the_stamp_stays_within_its_size_budget():
    sizes = {label: len(json.dumps(v2.scene_record(g, res)["graph"]["stamp"], ensure_ascii=False,
                                   default=str).encode("utf-8"))
             for label, g, res in all_cases()}
    assert max(sizes.values()) <= STAMP_LIMIT, sizes


def test_stamping_copies_and_a_p1_stamp_is_unchanged():
    g = s.ref_s02()
    assert v2.stamp_of(v2.stamp(g)) == {"stateModel": "rc4.1", "doorModel": "v2"} and "stamp" not in g
    _, _, res = _ref_cases()[0]
    record = v2.scene_record(g, res)
    assert "stamp" not in g and record["graph"]["stamp"]["reader"] is not res["reader"]


# --- the v1 projection ----------------------------------------------------------------------------------------------

V1_CHARACTER = {"name": str, "present": bool, "posture": str, "facing": str, "holding": list, "outfit": str,
                "condition": str}
V1_PROP = {"description": str, "condition": str}


def test_the_projection_keeps_every_v1_key_and_type():
    for label, g, res in all_cases():
        projected = v2.project_v1(res["effectiveExit"])
        if projected is None:
            continue
        unstamped = sg.end_state(g)  # the v1 shape of the same graph (unstamped: the v1 body)
        assert {"characters", "props", "openings"} <= set(projected), label
        for cid, c in projected["characters"].items():
            for key, kind in V1_CHARACTER.items():
                assert isinstance(c[key], kind), (label, cid, key)
            assert "zone" in c and all(isinstance(p, str) for p in c["holding"])
        for pid, p in projected["props"].items():
            for key, kind in V1_PROP.items():
                assert isinstance(p[key], kind), (label, pid, key)
            assert "holder" in p and "zone" in p
        assert all(value in v2.POSITIONS for value in projected["openings"].values()), label
        for cid, c in (unstamped or {}).get("characters", {}).items():
            if cid in projected["characters"]:
                assert set(c) - {"interaction"} <= set(projected["characters"][cid]), (label, cid)


def test_the_projection_keeps_v1_s_holder_invariant_and_derives_contained_locations():
    exit_state = s.ref_episode()["scenes"][0]["effectiveExit"]
    projected = v2.project_v1(exit_state, s.room())
    host = projected["characters"][HOST]
    assert host["holding"] == ["p_host_bag"] and host["carrying"] == [{"prop_id": "p_host_bag", "carry": "worn"}]
    for pid, p in projected["props"].items():
        if p["holder"]:
            assert pid in projected["characters"][p["holder"]]["holding"], pid
    phone = projected["props"]["I_HOST_PHONE"]
    assert phone["holder"] is None and phone["contained_in"] == "p_host_bag" and phone["zone"] == host["zone"]
    assert projected["openings"] == {"obj_door": "open"}
    assert projected["openingsV2"] == {"obj_door": {"position": "open", "blockedBy": None}}
    assert (host["space"], host["side"]) == ("room", "interior")
    assert (projected["characters"][VISITOR]["space"], projected["characters"][VISITOR]["side"]) == ("ext_z_door", "exterior")
    assert "prov" not in projected


def test_the_projection_agrees_with_v1_where_both_models_say_the_same_thing():
    plain = graph("S02_MEETING", [char(HOST, "z_bed", posture="lying", outfit="nightwear"), char(VISITOR, None, present=False)],
                  [shot("SH1", kind="scene_change"),
                   shot("SH2", [ev("stand", HOST), ev("pick_up", HOST, target="p_cup"), ev("open", HOST, target="o_door"),
                                ev("move", HOST, to="z_hall"), ev("enter", VISITOR, to="z_hall")])],
                  props=[{"prop_id": "p_cup", "description": "a cup", "zone": "z_bed", "holder": None, "condition": ""}],
                  openings=[{"opening_id": "o_door", "state": "closed"}], zones={"z_bed": "bed", "z_hall": "hall"})
    plain["scene"]["geography"]["openings"] = [{"opening_id": "o_door", "between": ["z_bed", "z_hall"], "description": "a door"}]
    res = v2.evaluate_scene(s.scene_input(plain, "S02_MEETING", release="all", with_room=False, with_beats=False), None)
    assert res["status"] == "accepted", [f["rule"] for f in res["findings"]]  # both models accept every event
    v1 = sg.end_state(plain)
    projected = v2.project_v1(res["effectiveExit"])
    for cid in (HOST, VISITOR):
        for key in ("present", "zone", "posture", "holding", "outfit", "condition"):
            assert projected["characters"][cid][key] == v1["characters"][cid][key], (cid, key)
    assert projected["openings"] == v1["openings"] and projected["props"]["p_cup"]["holder"] == v1["props"]["p_cup"]["holder"]


# --- the end_state reader and its isolation -------------------------------------------------------------------------


def _stamped(case=1):
    _, g, res = _ref_cases()[case]
    return v2.scene_record(g, res)["graph"], res


def test_importing_the_engine_registers_no_reader():
    code = ("import app.core.rc3_state_v2, app.core.rc3_staging, app.core.rc3_scene_graph as sg; "
            "assert sg._V2_READERS == {}, sg._V2_READERS; print('isolated')")
    done = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True,
                          env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}, check=False)
    assert done.returncode == 0 and done.stdout.strip() == "isolated", done.stderr


def test_nothing_in_app_registers_a_v2_reader():
    callers = {}
    for path in APP.rglob("*.py"):
        text = path.read_text()
        for name in ("register_v2_reader", "register_readers"):
            if name in text:
                callers.setdefault(str(path.relative_to(APP)), set()).add(name)
    # SA-P4 P4-C-1 (owner-approved amendment): one production caller, the worker-startup hook.
    assert callers == {"core/rc3_scene_graph.py": {"register_v2_reader"},
                       "core/rc3_state_v2.py": {"register_v2_reader", "register_readers"},
                       "workers/worker_startup.py": {"register_readers"}}, callers
    # In the engine, only register_readers' own body registers, and nothing calls it at import time.
    tree = ast.parse((APP / "core" / "rc3_state_v2.py").read_text())
    top_level_calls = [n for n in tree.body if isinstance(n, ast.Expr) and isinstance(n.value, ast.Call)]
    assert top_level_calls == []
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "attr", getattr(n.func, "id", ""))
             in ("register_v2_reader", "register_readers")]
    register = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "register_readers")
    assert len(calls) == 1 and calls[0] in list(ast.walk(register))
    # The hook: one call of register_readers() with no arguments (every reader), inside the startup handler, after the
    # setting check; no register_v2_reader call, nothing at module level.
    tree = ast.parse((APP / "workers" / "worker_startup.py").read_text())
    assert [n for n in tree.body if isinstance(n, ast.Expr) and isinstance(n.value, ast.Call)] == []
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "attr", getattr(n.func, "id", ""))
             in ("register_v2_reader", "register_readers")]
    hook = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "register_state_v2_readers")
    assert len(calls) == 1 and calls[0] in list(ast.walk(hook))
    assert ast.unparse(calls[0].func) == "rc3_state_v2.register_readers"
    assert calls[0].args == [] and calls[0].keywords == []
    body = [n for n in hook.body if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant))]
    gate = body[0]
    assert isinstance(gate, ast.If) and ast.unparse(gate.test) == "not get_settings().rc3_state_v2_readers_enabled"
    assert [ast.unparse(n) for n in gate.body] == ["return []"] and gate.orelse == []
    assert calls[0].lineno > gate.end_lineno


def test_without_registration_a_stamped_graph_still_fails_closed():
    stamped, _ = _stamped()
    assert sg._V2_READERS == {}
    with pytest.raises(sg.StampedGraphError):
        sg.end_state(stamped)


@pytest.fixture
def registered(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})  # restored after the test: no registration leaks to other tests
    # SA-P4 increment 1, B2-1 to B2-4, P4-F.a-4, P4-F.b-2, P4-F.c-2b, P4-F.c-3 and P4-F.d-1 to P4-F.d-3: the 17 served;
    # CD-105: handoff_facts, the 18th.
    assert v2.register_readers() == ["ability_events", "audio_events", "clip_checklist", "compile_performance", "compile_staging", "condition_of",
                                     "end_state", "episode_end_state", "handoff_facts", "initial_state", "keyframe_checklist",
                                     "ledger_events", "look_for_shot", "names_for_shot", "places_for_shot", "shot_spec", "vocal_events",
                                     "walk"]
    return sg._V2_READERS


def test_the_registered_end_state_reader_serves_the_verified_exit(registered, monkeypatch):
    def forbidden(*a, **k):
        raise AssertionError("a v1 state body ran on a stamped graph")
    for internal in ("apply_event", "_entry_violations", "_on_screen", "_split_place", "_event_sentence"):
        monkeypatch.setattr(sg, internal, forbidden)
    for case in (0, 1):
        stamped, res = _stamped(case)
        assert sg.end_state(stamped) == v2.project_v1(res["effectiveExit"], res["reader"]["geo"])
    assert sg.end_state(_roundtrip(stamped)) == _roundtrip(v2.project_v1(res["effectiveExit"], res["reader"]["geo"]))


def test_check_still_fails_closed_when_every_served_reader_is_registered(registered):
    stamped, _ = _stamped()
    assert set(registered) == {"ability_events", "audio_events", "clip_checklist", "compile_performance", "compile_staging", "condition_of", "end_state",
                               "episode_end_state", "handoff_facts", "initial_state", "keyframe_checklist", "ledger_events",
                               "look_for_shot", "names_for_shot", "places_for_shot", "shot_spec", "vocal_events", "walk"}
    with pytest.raises(sg.StampedGraphError):
        sg.check(stamped, ["SH010"], [])  # owner decision Q-B2-2 A: no v2 reader
    assert "check" not in registered


def test_only_the_served_readers_exist(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})
    for names in (["check"], ["walk", "check"]):
        with pytest.raises(KeyError):
            v2.register_readers(names)
    assert sg._V2_READERS == {}  # an unknown name registers nothing, not even the known names before it


def test_unstamped_graphs_never_reach_the_registered_reader(registered, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("v2 reached for an unstamped graph")
    monkeypatch.setitem(registered, "end_state", boom)
    assert sg.end_state(s.ref_s02())["characters"]  # the v1 body ran; the registered reader was never consulted

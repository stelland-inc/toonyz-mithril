"""SA-P4 B2-2: the ``names_for_shot`` and ``condition_of`` v2 readers (owner decisions Q-B2-2a to Q-B2-2d).

Names come from the verified entry; a condition is the character's state at the **end of the shot** (a truncated
re-walk), never the next shot's first frame. ``shot_end_conditions`` keeps the typed parts; ``condition_of_v2`` is their
v1 string (``project_v1``, parts joined with "; "). Readers are registered only into a monkeypatched registry here.
Offline and $0: nothing calls a provider or Firestore."""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2 as v2
from tests import rc4_e1_support as s
from tests.rc4_e1_support import HOST, VISITOR, char, ev, graph, shot
from tests.test_rc3_state_v2_readers import BACKEND, _roundtrip, all_cases
from tests.test_rc3_state_v2_readers_b2 import _passthrough


def _doc(stamped: dict, scene_id: str) -> dict:
    return {"sceneGraphs": {scene_id: {"graph": stamped}}, "sceneGraphDigest": "d", "directionDigest": "d"}


def _ref(case: int):
    scenes = [s.scene_input(s.ref_s02(), "S02_MEETING", release="all"),
              s.scene_input(s.ref_s03(), "S03_WARNING", release="none")]
    res = s.ref_episode()["scenes"][case]
    return v2.scene_record(scenes[case]["graph"], res)["graph"], res


def _conditions_scene():
    """set_condition (until action, until time_skip), an action that ends one, injure, heal, then a time skip. The
    permanent scar is backed by a fact (S5 C5)."""
    g = graph("S02_MEETING", [char(HOST, "z_bed", conditions=[{"text": "drowsy", "kind": "temporary", "until": "time_skip"},
                                                               {"text": "scar over the eyebrow", "kind": "permanent"}])], [
        shot("SH1", kind="scene_change"),
        shot("SH2", [ev("set_condition", HOST, conditions=[{"text": "out of breath", "until": "action"},
                                                             {"text": "flushed", "until": "time_skip"}])]),
        shot("SH3", [ev("stand", HOST)]),
        shot("SH4", [ev("injure", HOST)]),
        shot("SH5", [ev("heal", HOST, target=HOST, refs=["P0036"])]),
        shot("SH6", kind="time_skip"),
    ], zones={"z_bed": "the bed"})
    facts = {HOST: [{"id": "f1", "kind": "permanent", "text": "scar over the eyebrow"}]}
    res = v2.evaluate_scene(s.scene_input(g, "S02_MEETING", release="all", with_room=False, with_beats=False), None,
                            facts=facts)
    return v2.scene_record(g, res)["graph"], res


def _twin():
    """A graph both models read the same way: one condition part at a time, an injure with no detail (v1 writes
    "injured", v2 a physical part "injured") and a sourced heal; no cut-time change."""
    return graph("S02_MEETING", [char(HOST, "z_bed", posture="lying"), char(VISITOR, None, present=False)], [
        shot("SH1", kind="scene_change"),
        shot("SH2", [ev("stand", HOST), ev("injure", HOST)]),
        shot("SH3", [ev("enter", VISITOR, to="z_bed")]),
        shot("SH4", [ev("heal", HOST, target=HOST, refs=["P0036"])]),
    ], zones={"z_bed": "the bed"})


@pytest.fixture
def registered(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})  # isolated: restored after the test
    v2.register_readers()
    return sg._V2_READERS


# --- names_for_shot -----------------------------------------------------------------------------------------------------


def test_names_twin_parity_with_v1():
    twin = _twin()
    res = v2.evaluate_scene(s.scene_input(twin, "S02_MEETING", release="all", with_room=False, with_beats=False), None)
    assert res["status"] == "accepted"
    stamped = v2.scene_record(twin, res)["graph"]
    for shot_id in ("SH1", "SH2", "SH3", "SH4"):
        assert v2.names_for_shot_v2(_doc(stamped, "S02_MEETING"), shot_id) == \
            sg.names_for_shot(_doc(twin, "S02_MEETING"), shot_id) == {HOST: HOST, VISITOR: VISITOR}


def test_names_include_an_inherited_character_staging_left_out():
    s03 = s.ref_s03()
    s03["scene"]["entry"]["characters"] = [c for c in s03["scene"]["entry"]["characters"] if c["entity_id"] != VISITOR]
    res = v2.evaluate_scene(s.scene_input(s03, "S03_WARNING", release="none"), s.ref_episode()["scenes"][0]["effectiveExit"])
    stamped = v2.scene_record(s03, res)["graph"]
    assert sg.names_for_shot(_doc(s03, "S03_WARNING"), "SH010") == {HOST: HOST}  # staging's own entry (v1)
    assert v2.names_for_shot_v2(_doc(stamped, "S03_WARNING"), "SH010") == {HOST: HOST, VISITOR: VISITOR}


def test_names_ignore_a_tampered_graph_entry():
    stamped, _ = _ref(1)
    tampered = copy.deepcopy(stamped)
    for c in tampered["scene"]["entry"]["characters"]:
        c["name"] = "Someone Else"
    assert v2.names_for_shot_v2(_doc(tampered, "S03_WARNING"), "SH010") == \
        v2.names_for_shot_v2(_doc(stamped, "S03_WARNING"), "SH010") == {HOST: HOST, VISITOR: VISITOR}


def test_names_skip_empty_names_and_fail_closed_on_malformed_data():
    stamped, _ = _ref(1)
    entry = stamped["stamp"]["reader"]["entry"]
    entry["characters"][VISITOR]["name"] = ""
    assert v2.names_for_shot_v2(_doc(stamped, "S03_WARNING"), "SH010") == {HOST: HOST}
    entry["characters"][VISITOR]["name"] = None
    assert v2.names_for_shot_v2(_doc(stamped, "S03_WARNING"), "SH010") == {HOST: HOST}
    for corrupt in (lambda e: e["characters"][HOST].update(name=5), lambda e: e["characters"].__setitem__(HOST, "x"),
                    lambda e: e.__setitem__("characters", [])):
        broken = copy.deepcopy(stamped)
        corrupt(broken["stamp"]["reader"]["entry"])
        with pytest.raises(sg.StampedGraphError):
            v2.names_for_shot_v2(_doc(broken, "S03_WARNING"), "SH010")


# --- condition_of: the end of the shot -------------------------------------------------------------------------------


def test_a_time_skip_condition_holds_to_the_end_of_the_shot_before_the_skip_and_ends_at_the_skip():
    stamped, _ = _ref(0)  # REF S02: HOST enters drowsy (temporary, until time_skip); SH006 opens on a time skip
    doc = _doc(stamped, "S02_MEETING")
    states, _ = v2.walk_v2(stamped)
    assert v2.condition_of_v2(doc, "SH005", HOST) == "drowsy"  # the end of SH005
    assert states[2]["characters"][HOST]["condition"] == ""  # SH006's first frame: ended at the cut
    assert v2.condition_of_v2(doc, "SH006", HOST) == ""
    assert states[1]["characters"][HOST]["condition"] == "drowsy"  # SH005's own first frame


def test_set_condition_until_action_injure_heal_and_a_time_skip_at_the_end_of_each_shot():
    stamped, res = _conditions_scene()
    doc = _doc(stamped, "S02_MEETING")
    expected = {
        "SH1": [("drowsy", "temporary", "time_skip"), ("scar over the eyebrow", "permanent", None)],
        # set_condition replaces the temporary parts (S5): drowsy ends, the two new ones start.
        "SH2": [("scar over the eyebrow", "permanent", None), ("out of breath", "temporary", "action"),
                ("flushed", "temporary", "time_skip")],
        "SH3": [("scar over the eyebrow", "permanent", None), ("flushed", "temporary", "time_skip")],  # the action ended one
        "SH4": [("scar over the eyebrow", "permanent", None), ("flushed", "temporary", "time_skip"),
                ("injured", "physical", None)],
        "SH5": [("scar over the eyebrow", "permanent", None), ("flushed", "temporary", "time_skip")],
        "SH6": [("scar over the eyebrow", "permanent", None)],  # the time skip ended flushed
    }
    for shot_id, parts in expected.items():
        typed = v2.shot_end_conditions(stamped, shot_id, HOST)
        assert [(p["text"], p["kind"], p.get("until")) for p in typed] == parts, shot_id
        assert v2.condition_of_v2(doc, shot_id, HOST) == "; ".join(p[0] for p in parts), shot_id
    states, _ = v2.walk_v2(stamped)  # the next shot's first frame is not this shot's end
    assert states[1]["characters"][HOST]["condition"] == "drowsy; scar over the eyebrow"  # SH2 starts before set_condition
    assert states[2]["characters"][HOST]["condition"] == "scar over the eyebrow; out of breath; flushed"
    assert v2.condition_of_v2(doc, "SH3", HOST) == "scar over the eyebrow; flushed"


def test_typed_parts_keep_their_metadata_and_are_copies():
    stamped, _ = _conditions_scene()
    before = v2.effective_states(stamped)
    typed = v2.shot_end_conditions(stamped, "SH4", HOST)
    injured = next(p for p in typed if p["text"] == "injured")
    assert injured["kind"] == "physical" and injured["source"]["shot"] == "SH4"
    assert next(p for p in typed if p["text"] == "flushed")["until"] == "time_skip"
    typed[0]["text"] = "changed"
    assert v2.effective_states(stamped) == before and v2.shot_end_conditions(stamped, "SH4", HOST)[0]["text"] != "changed"


def test_inherited_conditions_typed_and_untyped_stay_available():
    inherited = copy.deepcopy(s.ref_episode()["scenes"][0]["effectiveExit"])
    inherited["characters"][HOST]["conditions"] = [{"text": "bandaged wrist", "kind": "physical"},
                                                   {"text": "a cut lip", "kind": None}]  # untyped, as W0 hands it on
    s03 = s.ref_s03()
    s03["scene"]["entry"]["characters"][0]["conditions"] = [{"text": "a cut lip", "kind": "temporary", "until": "action"}]
    res = v2.evaluate_scene(s.scene_input(s03, "S03_WARNING", release="none"), inherited)
    stamped = v2.scene_record(s03, res)["graph"]
    typed = v2.shot_end_conditions(stamped, "SH010", HOST)
    assert [(p["text"], p["kind"]) for p in typed] == [("bandaged wrist", "physical"), ("a cut lip", None)]
    assert v2.condition_of_v2(_doc(stamped, "S03_WARNING"), "SH012", HOST) == "bandaged wrist; a cut lip"


def test_an_unknown_character_has_no_condition():
    stamped, _ = _conditions_scene()
    assert v2.condition_of_v2(_doc(stamped, "S02_MEETING"), "SH4", "C_NOBODY") == ""
    assert v2.shot_end_conditions(stamped, "SH4", "C_NOBODY") == []


def test_condition_twin_parity_with_v1():
    twin = _twin()
    res = v2.evaluate_scene(s.scene_input(twin, "S02_MEETING", release="all", with_room=False, with_beats=False), None)
    assert res["status"] == "accepted"
    stamped = v2.scene_record(twin, res)["graph"]
    seen = []
    for shot_id in ("SH1", "SH2", "SH3", "SH4"):
        for cid in (HOST, VISITOR, "C_NOBODY"):
            v1 = sg.condition_of(_doc(twin, "S02_MEETING"), shot_id, cid)
            assert v2.condition_of_v2(_doc(stamped, "S02_MEETING"), shot_id, cid) == v1, (shot_id, cid)
            seen.append(v1)
    assert "injured" in seen and "" in seen


def test_the_string_is_project_v1_s_and_matches_the_v1_caller_contract():
    stamped, _ = _conditions_scene()
    doc = _doc(stamped, "S02_MEETING")
    shots = [x["shot_id"] for x in stamped["scene"]["shots"]]
    for i, shot_id in enumerate(shots):
        text = v2.condition_of_v2(doc, shot_id, HOST)
        assert isinstance(text, str) and text == v2.project_v1(v2._shot_end_state(stamped, i))["characters"][HOST]["condition"]


def test_malformed_condition_data_fails_closed():
    stamped, _ = _conditions_scene()
    corruptions = [
        lambda c: c.__setitem__("conditions", "drowsy"),
        lambda c: c["conditions"].append({"text": 5, "kind": "physical"}),
        lambda c: c["conditions"].append({"text": "sad", "kind": "emotional"}),
        lambda c: c["conditions"].append({"text": "dizzy", "kind": "temporary", "until": "forever"}),
        lambda c: c["conditions"].append("drowsy"),
    ]
    for corrupt in corruptions:
        broken = copy.deepcopy(stamped)
        corrupt(broken["stamp"]["reader"]["entry"]["characters"][HOST])
        with pytest.raises(sg.StampedGraphError):
            v2.condition_of_v2(_doc(broken, "S02_MEETING"), "SH1", HOST)
        with pytest.raises(sg.StampedGraphError):
            v2.shot_end_conditions(broken, "SH1", HOST)
    broken = copy.deepcopy(stamped)
    broken["stamp"]["reader"]["entry"]["props"] = []
    with pytest.raises(sg.StampedGraphError):
        v2.condition_of_v2(_doc(broken, "S02_MEETING"), "SH1", HOST)


# --- fail closed: unwalked scenes, direct calls ----------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["ROOM_UNAVAILABLE", "ENGINE_ERROR"])
def test_both_readers_fail_closed_on_a_scene_the_engine_did_not_walk(kind, monkeypatch):
    res = _passthrough(kind, s.ref_episode()["scenes"][0]["effectiveExit"], monkeypatch)
    stamped = v2.scene_record(s.ref_s03(), res)["graph"]
    doc = _doc(stamped, "S03_WARNING")
    with pytest.raises(sg.StampedGraphError):
        v2.names_for_shot_v2(doc, "SH010")
    with pytest.raises(sg.StampedGraphError):
        v2.condition_of_v2(doc, "SH010", HOST)
    with pytest.raises(sg.StampedGraphError):
        v2.shot_end_conditions(stamped, "SH010", HOST)


def test_direct_calls_without_a_current_stamped_graph_or_shot_fail_closed():
    stamped, _ = _ref(0)
    no_graph = {"sceneGraphs": {}, "sceneGraphDigest": "d", "directionDigest": "d"}
    for doc, shot_id in ((no_graph, "SH005"), (_doc(s.ref_s02(), "S02_MEETING"), "SH005"),
                         (_doc(stamped, "S02_MEETING"), "SH999")):
        with pytest.raises(sg.StampedGraphError):
            v2.names_for_shot_v2(doc, shot_id)
        with pytest.raises(sg.StampedGraphError):
            v2.condition_of_v2(doc, shot_id, HOST)
    with pytest.raises(sg.StampedGraphError):
        v2.shot_end_conditions(stamped, "SH999", HOST)
    for index in (-1, 6, 99, True, "1"):
        with pytest.raises(sg.StampedGraphError):
            v2._shot_end_state(stamped, index)


# --- the truncated re-walk ---------------------------------------------------------------------------------------------


def test_the_truncated_re_walk_is_the_full_walk_s_prefix_on_every_fixture_scene():
    checked = 0
    for label, g, res in all_cases():
        if res["reader"]["passthrough"]:
            continue
        stamped = v2.scene_record(g, res)["graph"]
        full_states, full_exit = v2.effective_states(stamped)
        shots = stamped["scene"]["shots"]
        for i in range(len(shots)):
            prefix_states, _ = v2.effective_states({**stamped, "scene": {**stamped["scene"], "shots": shots[:i + 1]}})
            assert prefix_states == full_states[:i + 1], (label, i)
            checked += 1
        assert v2._shot_end_state(stamped, len(shots) - 1) == full_exit, label
    assert checked >= 60


# --- through rc3_scene_graph -------------------------------------------------------------------------------------------


def test_json_round_trips_through_the_dispatch(registered, monkeypatch):
    def forbidden(*a, **k):
        raise AssertionError("a v1 state body ran on a stamped graph")
    for internal in ("apply_event", "_entry_violations"):
        monkeypatch.setattr(sg, internal, forbidden)
    for stamped, scene_id in (_ref(0)[0], "S02_MEETING"), (_conditions_scene()[0], "S02_MEETING"):
        doc = _doc(stamped, scene_id)
        stored = _roundtrip(doc)
        for x in stamped["scene"]["shots"]:
            assert sg.names_for_shot(stored, x["shot_id"]) == v2.names_for_shot_v2(doc, x["shot_id"])
            for cid in (HOST, VISITOR, "C_NOBODY"):
                assert sg.condition_of(stored, x["shot_id"], cid) == v2.condition_of_v2(doc, x["shot_id"], cid)


def test_an_unknown_shot_through_the_dispatch_is_still_answered_by_v1(registered):
    doc = _doc(_ref(0)[0], "S02_MEETING")
    assert sg.names_for_shot(doc, "SH999") == {} and sg.condition_of(doc, "SH999", HOST) == ""


def test_a_fresh_process_registers_nothing_and_both_readers_fail_closed():
    code = (
        "import app.core.rc3_state_v2 as v2, app.core.rc3_scene_graph as sg\n"
        "import app.core.rc3_visual_qa, app.core.rc3_vocal_state, app.core.rc3_episode_state\n"
        "from tests import rc4_e1_support as s\n"
        "assert sg._V2_READERS == {}, sg._V2_READERS\n"
        "g = v2.scene_record(s.ref_s02(), s.ref_episode()['scenes'][0])['graph']\n"
        "doc = {'sceneGraphs': {'S02_MEETING': {'graph': g}}, 'sceneGraphDigest': 'd', 'directionDigest': 'd'}\n"
        "for read in (lambda: sg.names_for_shot(doc, 'SH005'), lambda: sg.condition_of(doc, 'SH005', s.HOST)):\n"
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


def test_the_typed_accessor_is_not_registered_and_nothing_in_app_calls_it():
    assert "shot_end_conditions" not in v2._READERS
    callers = [str(p) for p in (BACKEND / "app").rglob("*.py")
               if p.name != "rc3_state_v2.py" and "shot_end_conditions" in p.read_text()]
    assert callers == [] and json.dumps(sorted(v2._READERS)) == json.dumps(
        ["ability_events", "audio_events", "clip_checklist", "compile_performance", "compile_staging", "condition_of", "end_state", "episode_end_state",
         "handoff_facts", "initial_state", "keyframe_checklist", "ledger_events", "look_for_shot", "names_for_shot", "places_for_shot",
         "shot_spec", "vocal_events", "walk"])

"""SA-P4 P4-F.c-2b: the episode boundary wired into the engine's readers (owner decisions QFC-5, QFC-11, QFC-16).

``rc3_episode_state`` builds a stamped episode's end state from each stamped scene's verified typed exit through the
``episode_end_state`` reader (only when the last eligible main-timeline scene is stamped; QFC-11); unstamped episodes
are byte-identical (``test_rc3_episode_golden``). ``constrained_for_v4`` takes only the verified episode opening at an
episode start. Every reader reads an episode-opening stamp through the dispatch after a JSON round trip; invalid stamps
fail closed; nothing registers on import (explicit registration is not production activation). Offline and $0."""

from __future__ import annotations

import ast
import copy
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.core import rc3_episode_state, rc3_visual_qa
from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2 as v2
from tests import rc4_e1_support as s
from tests.rc4_e1_support import HOST, VISITOR, char, ev, graph, shot
from tests.test_rc3_state_v2_episode_carry import (
    ELSEWHERE_NOW,
    IDENTITY,
    NO_EVIDENCE,
    SAME_PLACE_NOW,
    SCRIPT,
    _doc,
    _exit,
    _ref,
)
from tests.test_rc3_state_v2_episode_entry import (
    BAG_WORN,
    PHONE_IN_BAG,
    UMBRELLA_HELD,
    _host,
    _open,
    _visitor,
)
from tests.test_rc3_state_v2_readers import BACKEND, _roundtrip
from tests.test_rc3_state_v2_readers_b2 import _passthrough

PHONE, BAG = "I_HOST_PHONE", "p_host_bag"
ROOMS = {"L_HOST_STUDIO_APARTMENT": s.bible_room()}


@pytest.fixture
def registered(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})  # isolated: restored after the test
    v2.register_readers()
    return sg._V2_READERS


def _stamped_doc(*scenes):
    doc = _doc(*scenes)
    doc["assets"] = []
    return doc


def _entries(state: dict, key: str = "characters") -> dict:
    return {x["entityId" if key == "characters" else "propId"]: x for x in state[key]}


# --- rc3_episode_state: a stamped episode's end state (QFC-5, QFC-11) ---------------------------------------------------


def test_a_stamped_episode_s_end_state_comes_from_verified_typed_state(registered):
    s02, s03, _ = _ref()
    out = rc3_episode_state.episode_end_state(_stamped_doc(("S02_MEETING", s02), ("S03_WARNING", s03)), SCRIPT)
    assert out["stateModel"] == "rc4.1" and out["version"] == 1 and out["note"] == rc3_episode_state.NOTE
    assert out["lastScene"] == {"sceneId": "S03_WARNING", "place": "", "time": "", "locationRef": "L_HOST_STUDIO_APARTMENT"}
    chars = _entries(out)
    host = chars[HOST]
    assert (host["lastScene"], host["outfit"], host["holding"], host["wearing"], host["pocketed"]) == \
        ("S03_WARNING", "day clothes", ["the host's phone"], ["the host's shoulder bag"], [])
    assert (host["condition"], host["conditions"], host["locationRef"]) == ("", [], "L_HOST_STUDIO_APARTMENT")
    assert chars[VISITOR]["lastScene"] == "S02_MEETING"  # left during S03: last seen at S02's end
    props = _entries(out, "props")
    assert (props[BAG]["carry"], props[BAG]["holder"], props[PHONE]["carry"], props[PHONE]["containedIn"]) == \
        ("worn", HOST, "hand", None)
    v1 = rc3_episode_state.episode_end_state(_stamped_doc(("S02_MEETING", s.ref_s02()), ("S03_WARNING", s.ref_s03())),
                                             SCRIPT)
    v1_host = _entries(v1)[HOST]
    assert set(v1_host) <= set(host) and set(v1) | {"stateModel"} == set(out)  # every v1 field is still there
    assert v1_host["holding"] == ["the host's shoulder bag", "the host's phone"]  # v1: worn and held alike


def test_only_lasting_conditions_and_no_temporary_or_untyped_part_reach_the_end_state_m77(registered):
    g = graph("S02_MEETING", [char(HOST, "z_bed", conditions=[{"text": "tired", "kind": "temporary",
                                                               "until": "time_skip"}])], [
        shot("SH1", kind="scene_change"), shot("SH2", [ev("injure", HOST, refs=["P1"], detail="sprained ankle")]),
    ], zones={"z_bed": "the bed"})
    facts = {HOST: [{"id": "f1", "text": "scar on the cheek", "kind": "permanent"}]}
    res = v2.evaluate_scene(s.scene_input(g, "S02_MEETING", release="all", with_room=False, with_beats=False), None,
                            facts=facts)
    stamped = v2.scene_record(g, res)["graph"]
    assert sorted(p["kind"] for p in res["effectiveExit"]["characters"][HOST]["conditions"]) == \
        ["permanent", "physical", "temporary"]
    host = _entries(rc3_episode_state.episode_end_state(_stamped_doc(("S02_MEETING", stamped))))[HOST]
    assert host["conditions"] == [{"text": "scar on the cheek", "kind": "permanent"},
                                  {"text": "sprained ankle", "kind": "physical"}]
    assert host["condition"] == "scar on the cheek; sprained ankle" and "tired" not in json.dumps(host)


def test_an_untyped_part_never_reaches_the_end_state(registered):
    legacy = char(HOST, "z_bed")
    del legacy["conditions"]
    legacy["condition"] = "alarmed"  # a legacy string: one untyped part (an emotion is never a condition)
    g = graph("S02_MEETING", [legacy], [shot("SH1", kind="scene_change")], zones={"z_bed": "the bed"})
    res = v2.evaluate_scene(s.scene_input(g, "S02_MEETING", release="all", with_room=False, with_beats=False), None)
    assert res["effectiveExit"]["characters"][HOST]["conditions"] == [{"text": "alarmed", "kind": None}]
    host = _entries(rc3_episode_state.episode_end_state(_stamped_doc(("S02_MEETING", v2.scene_record(g, res)["graph"]))))[HOST]
    assert (host["condition"], host["conditions"]) == ("", [])


def test_a_mixed_episode_with_a_stamped_last_scene_reads_each_scene_by_its_own_model(registered):
    _, s03, _ = _ref()
    out = rc3_episode_state.episode_end_state(_stamped_doc(("S02_MEETING", s.ref_s02()), ("S03_WARNING", s03)), SCRIPT)
    assert out["stateModel"] == "rc4.1"  # QFC-11: the last eligible scene is stamped
    visitor = _entries(out)[VISITOR]  # last seen in the unstamped S02: v1's own entry, untouched
    assert visitor["lastScene"] == "S02_MEETING" and "wearing" not in visitor
    assert "wearing" in _entries(out)[HOST]  # the stamped S03: its verified typed exit


def test_pocketed_and_contained_items_keep_their_carry_and_container(registered):
    g = graph("S02_MEETING", [char(HOST, "z_bed")], [shot("SH1", kind="scene_change")], props=[
        {"prop_id": "p_key", "description": "a door key", "zone": None, "holder": HOST, "carry": "pocket", "condition": ""},
        {"prop_id": "p_box", "description": "a tin box", "zone": "z_bed", "holder": None, "condition": ""},
        {"prop_id": "p_pen", "description": "", "zone": None, "holder": None, "contained_in": "p_box", "condition": ""}],
        zones={"z_bed": "the bed"})
    res = v2.evaluate_scene(s.scene_input(g, "S02_MEETING", release="all", with_room=False, with_beats=False), None)
    out = rc3_episode_state.episode_end_state(_stamped_doc(("S02_MEETING", v2.scene_record(g, res)["graph"])))
    host, props = _entries(out)[HOST], _entries(out, "props")
    assert (host["holding"], host["wearing"], host["pocketed"]) == ([], [], ["a door key"])
    assert (props["p_pen"]["containedIn"], props["p_box"]["place"], props["p_key"]["carry"]) == ("p_box", "the bed", "pocket")


def test_qfc_11_an_unstamped_last_scene_keeps_the_v1_summary(registered, monkeypatch):
    s02, _, _ = _ref()
    mixed = _stamped_doc(("S02_MEETING", s02), ("S03_WARNING", s.ref_s03()))

    def forbidden(*a, **k):
        raise AssertionError("the typed reader ran for an episode whose last scene is unstamped")
    monkeypatch.setitem(registered, "episode_end_state", forbidden)
    out = rc3_episode_state.episode_end_state(mixed, SCRIPT)
    assert "stateModel" not in out and "wearing" not in _entries(out)[HOST]


def test_unstamped_episodes_never_consult_the_registry(monkeypatch):
    plain = _stamped_doc(("S02_MEETING", s.ref_s02()), ("S03_WARNING", s.ref_s03()))
    before = rc3_episode_state.episode_end_state(plain, SCRIPT)

    def boom(*a, **k):
        raise AssertionError("v2 reached for an unstamped episode")
    monkeypatch.setattr(sg, "_v2", boom)
    assert rc3_episode_state.episode_end_state(plain, SCRIPT) == before and "stateModel" not in before


def test_before_registration_a_stamped_episode_s_end_state_fails_closed():
    s02, s03, _ = _ref()
    assert sg._V2_READERS == {}
    with pytest.raises(sg.StampedGraphError, match="episode_end_state"):
        rc3_episode_state.episode_end_state(_stamped_doc(("S02_MEETING", s02), ("S03_WARNING", s03)))


CORRUPTIONS = {
    "no reader context": lambda g: g.__setitem__("stamp", {"stateModel": "rc4.1", "doorModel": "v2"}),
    "unknown release": lambda g: g["stamp"]["reader"].__setitem__("release", "sideways"),
    "malformed entry character": lambda g: g["stamp"]["reader"]["entry"]["characters"].__setitem__(HOST, "x"),
    "malformed condition part": lambda g: g["stamp"]["reader"]["entry"]["characters"][HOST]["conditions"].append(
        {"text": "x", "kind": "mood"}),
}


@pytest.mark.parametrize("corruption", sorted(CORRUPTIONS))
def test_a_malformed_or_tampered_stamp_fails_closed_for_the_end_state(corruption, registered):
    s02, s03, _ = _ref()
    broken = copy.deepcopy(s03)
    CORRUPTIONS[corruption](broken)
    with pytest.raises(sg.StampedGraphError):
        rc3_episode_state.episode_end_state(_stamped_doc(("S02_MEETING", s02), ("S03_WARNING", broken)))


def test_an_unwalked_last_scene_gives_its_inherited_exit(registered, monkeypatch):
    s02, _, episode = _ref()
    unwalked = v2.scene_record(s.ref_s03(), _passthrough("ENGINE_ERROR", episode["scenes"][0]["effectiveExit"],
                                                         monkeypatch))["graph"]
    host = _entries(rc3_episode_state.episode_end_state(_stamped_doc(("S02_MEETING", s02), ("S03_WARNING", unwalked))))[HOST]
    assert (host["lastScene"], host["wearing"], host["holding"]) == ("S03_WARNING", ["the host's shoulder bag"], [])


def test_the_end_state_agrees_with_the_typed_exit(registered):
    exit_state = _exit()["exit"]
    host = _entries(rc3_episode_state.episode_end_state(_doc(*_ref_scenes()), SCRIPT))[HOST]
    carried = {pid: exit_state["props"][pid]["carry"] for pid in v2.carried_by(exit_state, HOST)}
    assert host["holding"] == [exit_state["props"][p]["description"] for p, c in carried.items() if c == "hand"]
    assert host["wearing"] == [exit_state["props"][p]["description"] for p, c in carried.items() if c == "worn"]


def _ref_scenes():
    s02, s03, _ = _ref()
    return ("S02_MEETING", s02), ("S03_WARNING", s03)


# --- constrained_for_v4: the episode start takes only the verified opening (QFC-16) -------------------------------------


def _bundle(first, id_map=None):
    exit_v2 = _exit()
    return {"exit": exit_v2, "release": v2.episode_release(exit_v2, first), "idMap": IDENTITY if id_map is None else id_map}


@pytest.mark.parametrize(("first", "mode"), [(SAME_PLACE_NOW, "episode_none"), (ELSEWHERE_NOW, "episode_positions")])
def test_the_episode_start_payload_is_the_verified_opening_s(first, mode):
    bundle = _bundle(first)
    built = v2.constrained_for_v4(ROOMS)({"scene_id": "S01_NEXT", "location_ref": "L_HOST_STUDIO_APARTMENT"},
                                         bundle, None, "main")
    opening = v2.episode_opening_state(bundle["exit"], bundle["release"], bundle["idMap"])
    assert built["initial_state"] == v2.initial_state_v2(opening["state"], mode, s.bible_room())
    assert built["initial_state"]["release"] == mode.removeprefix("episode_")
    assert built["room_context"] == v2.room_context_v2(s.bible_room())


def test_an_unverified_continuity_opens_with_nothing_and_anything_but_the_opening_is_refused():
    build = v2.constrained_for_v4(ROOMS)
    scene = {"scene_id": "S01_NEXT", "location_ref": "L_HOST_STUDIO_APARTMENT"}
    assert build(scene, _bundle(NO_EVIDENCE), None, "main")["initial_state"] == {"release": "all", "characters": [],
                                                                                   "objects": []}
    s02, s03, _ = _ref()
    w0 = rc3_episode_state.end_state_from_graphs(_doc(("S02_MEETING", s.ref_s02()))["direction"],
                                                 {"S02_MEETING": {"graph": s.ref_s02()}})
    for previous in (w0, sg.end_state(s.ref_s02()), _exit()["exit"], {**_bundle(SAME_PLACE_NOW), "extra": 1}):
        with pytest.raises(TypeError):
            build(scene, previous, None, "main")
    tampered = _bundle(NO_EVIDENCE)
    tampered["release"] = {**tampered["release"], "release": "none"}
    with pytest.raises(ValueError):
        build(scene, tampered, None, "main")


def test_the_builder_and_the_engine_take_the_same_opening():
    res, opening, scene = _open([_host(), _visitor()])  # the engine's input: scene["episodeOpening"]
    built = v2.constrained_for_v4(ROOMS)({"scene_id": "S01_NEXT", "location_ref": "L_HOST_STUDIO_APARTMENT"},
                                         scene["episodeOpening"], None, "main")
    assert built["initial_state"] == v2.initial_state_v2(opening["state"], "episode_none", s.bible_room())
    assert res["status"] == "accepted"


# --- every reader on an episode-opening stamp, through the dispatch, after a JSON round trip ----------------------------


def _episode_stamp(first):
    shots = [shot("SH1", kind="scene_change", in_frame=[{"entity_id": HOST, "screen": "left"}]),
             shot("SH2", [ev("sit", HOST, refs=["P1"])], in_frame=[{"entity_id": HOST}, {"entity_id": VISITOR}])]
    for x in shots:
        x["performances"] = [{"entity_id": HOST, "start_nuance": "calm", "end_nuance": "tense", "intensity": "low"}]
    res, _, scene = _open([_host(), _visitor()], (BAG_WORN, PHONE_IN_BAG, UMBRELLA_HELD), first=first, shots=shots)
    stamped = v2.scene_record(scene["graph"], res)["graph"]
    doc = _stamped_doc(("S01_NEXT", stamped))
    return stamped, doc, res


@pytest.mark.parametrize("first", [SAME_PLACE_NOW, ELSEWHERE_NOW])
def test_every_reader_reads_an_episode_opening_stamp_through_the_dispatch_after_json(first, registered, monkeypatch):
    stamped, doc, res = _episode_stamp(first)
    stored = _roundtrip(doc)
    graph_back = stored["sceneGraphs"]["S01_NEXT"]["graph"]
    for internal in ("apply_event", "_entry_violations", "_event_sentence", "changes_outfit_from_source"):
        monkeypatch.setattr(sg, internal, lambda *a, **k: (_ for _ in ()).throw(AssertionError("a v1 body ran")))
    assert _roundtrip(sg.walk(graph_back)) == _roundtrip(v2.walk_v2(stamped))
    assert sg.initial_state(graph_back) == _roundtrip(v2.initial_state_reader(stamped))
    assert sg.end_state(graph_back) == _roundtrip(v2.end_state_v2(stamped))
    for shot_id in ("SH1", "SH2"):
        for first_frame in (False, True):
            assert sg.compile_staging(graph_back, shot_id, {}, continuity=True, sheet_look=True, first_frame=first_frame) \
                == v2.compile_staging_v2(stamped, shot_id, {}, continuity=True, sheet_look=True, first_frame=first_frame)
            assert sg.compile_performance(graph_back, shot_id, {}, first_frame=first_frame) == \
                v2.compile_performance_v2(stamped, shot_id, {}, first_frame=first_frame)
            assert sg.look_for_shot(stored, shot_id, first_frame=first_frame) == \
                v2.look_for_shot_v2(doc, shot_id, first_frame=first_frame)
            assert sg.places_for_shot(stored, shot_id, first_frame=first_frame) == \
                v2.places_for_shot_v2(doc, shot_id, first_frame=first_frame)
        assert sg.names_for_shot(stored, shot_id) == v2.names_for_shot_v2(doc, shot_id)
        assert sg.condition_of(stored, shot_id, HOST) == v2.condition_of_v2(doc, shot_id, HOST)
        assert rc3_visual_qa.keyframe_checklist(stored, shot_id, conditions=True) == \
            v2.keyframe_checklist_v2(doc, shot_id, conditions=True)
        assert rc3_visual_qa.clip_checklist(stored, shot_id, HOST, timing=True, conditions=True) == \
            v2.clip_checklist_v2(doc, shot_id, HOST, timing=True, conditions=True)
    stored["direction"] = {"shots": [{"shot_id": x, "scene_id": "S01_NEXT"} for x in ("SH1", "SH2")]}
    end = rc3_episode_state.episode_end_state(stored)
    assert end["stateModel"] == "rc4.1" and _entries(end)[HOST]["wearing"] == ["the host's shoulder bag"]


@pytest.mark.parametrize("first", [SAME_PLACE_NOW, ELSEWHERE_NOW])
def test_an_episode_opening_stamp_re_walks_exactly_after_json(first):
    stamped, _, res = _episode_stamp(first)
    back = _roundtrip(stamped)
    states, exit_state = v2.effective_states(back)
    assert states == _roundtrip(res["states"]) and exit_state == _roundtrip(res["effectiveExit"])
    assert v2.reader_context(back)["release"] == f"episode_{'none' if first is SAME_PLACE_NOW else 'positions'}"


@pytest.mark.parametrize("corruption", sorted(CORRUPTIONS))
def test_an_invalid_episode_opening_stamp_fails_closed_for_every_reader(corruption, registered):
    stamped, doc, _ = _episode_stamp(SAME_PLACE_NOW)
    CORRUPTIONS[corruption](stamped)
    readers = [lambda: sg.walk(stamped), lambda: sg.initial_state(stamped), lambda: sg.end_state(stamped),
               lambda: sg.compile_staging(stamped, "SH2", {}), lambda: sg.look_for_shot(doc, "SH2"),
               lambda: rc3_visual_qa.clip_checklist(doc, "SH2"), lambda: rc3_visual_qa.keyframe_checklist(doc, "SH2")]
    for read in readers:
        with pytest.raises(sg.StampedGraphError):
            read()


@pytest.mark.parametrize("corruption", ["malformed entry character", "malformed condition part"])
def test_walk_initial_state_and_end_state_fail_closed_on_any_malformed_stamped_entry(corruption, registered):
    """The fix F.c-2b made for every stamp (a within-episode one here, REF S03): these three readers used to crash
    (``TypeError``, ``AttributeError``) or read a malformed entry; every other reader already failed closed."""
    _, s03, _ = _ref()
    broken = copy.deepcopy(s03)
    CORRUPTIONS[corruption](broken)
    for read in (sg.walk, sg.initial_state, sg.end_state, v2.effective_states):
        with pytest.raises(sg.StampedGraphError):
            read(broken)
    assert sg.walk(s03) and sg.initial_state(s03) and sg.end_state(s03)  # a well-formed stamp reads as before


# --- isolation: explicit registration is not production activation ------------------------------------------------------


def test_the_registry_has_the_episode_end_state_and_one_reader_alone_opens_nothing_else(monkeypatch):
    assert v2._READERS["episode_end_state"] is v2.episode_end_state_v2 and len(v2._READERS) == 18  # 18 with CD-105's handoff_facts
    monkeypatch.setattr(sg, "_V2_READERS", {})
    assert v2.register_readers(["episode_end_state"]) == ["episode_end_state"]
    s02, s03, _ = _ref()
    assert rc3_episode_state.episode_end_state(_stamped_doc(("S02_MEETING", s02), ("S03_WARNING", s03)))["stateModel"]
    with pytest.raises(sg.StampedGraphError):
        sg.walk(s03)


def test_a_fresh_process_registers_nothing_and_the_episode_end_state_fails_closed():
    code = (
        "import app.core.rc3_state_v2 as v2, app.core.rc3_scene_graph as sg, app.core.rc3_episode_state as es\n"
        "import app.workers.handlers.rc3_cut_generation, app.workers.handlers.rc3_script_generation\n"
        "import app.workers.handlers.rc3_direction_generation\n"
        "from tests import test_rc3_state_v2_episode_carry as t\n"
        "assert sg._V2_READERS == {}, sg._V2_READERS\n"
        "s02, s03, _ = t._ref()\n"
        "doc = t._doc(('S02_MEETING', s02), ('S03_WARNING', s03))\n"
        "try:\n"
        "    es.episode_end_state(doc)\n"
        "except sg.StampedGraphError:\n"
        "    pass\n"
        "else:\n"
        "    raise SystemExit('a stamped episode was read without registration')\n"
        "assert sg._V2_READERS == {}\n"
        "print('isolated')\n"
    )
    done = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True, check=False,
                          env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    assert done.returncode == 0 and done.stdout.strip() == "isolated", (done.stdout, done.stderr)


def test_rc3_episode_state_reaches_v2_only_through_the_registry_and_only_for_a_typed_episode():
    source = Path(rc3_episode_state.__file__).read_text()
    tree = ast.parse(source)
    imported = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | \
        {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert not any(str(m).endswith("rc3_state_v2") for m in imported)
    for name in ("register_v2_reader", "register_readers", "_V2_READERS"):
        assert name not in source
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
             and isinstance(n.func.value, ast.Name) and n.func.value.id == "sg" and n.func.attr == "_v2"]
    assert len(calls) == 1 and calls[0].args[0].value == "episode_end_state"
    guard = next(n for n in ast.walk(tree) if isinstance(n, ast.If) and calls[0] in list(ast.walk(n)))
    assert "typed" in ast.unparse(guard.test) and "_stamped" in ast.unparse(guard.test)


def test_the_typed_end_state_does_not_depend_on_the_hash_seed():
    code = (
        "import json, hashlib\n"
        "import app.core.rc3_state_v2 as v2, app.core.rc3_scene_graph as sg, app.core.rc3_episode_state as es\n"
        "from tests import test_rc3_state_v2_episode_carry as t\n"
        "v2.register_readers()\n"
        "s02, s03, _ = t._ref()\n"
        "out = es.episode_end_state(t._doc(('S02_MEETING', s02), ('S03_WARNING', s03)), t.SCRIPT)\n"
        "print(hashlib.sha256(json.dumps(out, sort_keys=True).encode()).hexdigest())\n"
    )
    digests = set()
    for seed in ("0", "1", "4242"):
        done = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True, check=False,
                              env={**os.environ, "PYTHONHASHSEED": seed, "PYTHONDONTWRITEBYTECODE": "1"})
        assert done.returncode == 0, done.stderr
        digests.add(done.stdout.strip())
    assert len(digests) == 1

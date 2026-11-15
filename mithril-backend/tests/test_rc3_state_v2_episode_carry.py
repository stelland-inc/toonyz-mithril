"""SA-P4 P4-F.c-1: the episode boundary, pure and unregistered (owner decisions QFC-1 to QFC-16).

``episode_exit_v2`` is the verified typed exit of an episode's last eligible main-timeline scene (QFC-10, QFC-11).
``episode_release`` decides how the next episode opens with ``rc3_scene_state.decide``; continuity counts only with its
positive evidence (QFC-12). ``episode_opening_state`` keeps only what the owner's episode-carry rules permit (QFC-2
rules 1-11, QFC-13 to QFC-15) and records the rest; IDs map only through an explicit map (QFC-7). No real second
episode exists: the next episode is synthetic (its first script scene), and the previous one is REF S02/S03 or a
synthetic scene. Offline and $0."""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_scene_state
from app.core import rc3_state_v2 as v2
from tests import rc4_e1_support as s
from tests.rc4_e1_support import HOST, VISITOR, char, ev, graph, shot
from tests.test_rc3_state_v2_readers import BACKEND
from tests.test_rc3_state_v2_readers_b2 import _passthrough

PHONE, BAG = "I_HOST_PHONE", "p_host_bag"
HOME = "L_HOST_STUDIO_APARTMENT"
SCRIPT = {"scenes": [{"scene_id": "S02_MEETING", "location_ref": HOME, "time_context": "아침"},
                     {"scene_id": "S03_WARNING", "location_ref": HOME, "time_context": "직전 장면과 이어짐"},
                     {"scene_id": "S04_DREAM", "location_ref": "L_DREAM_FIELD", "time_context": "꿈속"}]}
SAME_PLACE_NOW = {"scene_id": "S01_NEXT", "location_ref": HOME, "time_context": "직후, 현관 앞"}
ELSEWHERE_NOW = {"scene_id": "S01_NEXT", "location_ref": "L_SCHOOL", "time_context": "immediately after"}
NO_EVIDENCE = {"scene_id": "S01_NEXT", "location_ref": HOME, "time_context": "나린의 방, 저녁"}
NEXT_MORNING = {"scene_id": "S01_NEXT", "location_ref": HOME, "time_context": "다음 날 아침"}
IDENTITY = {HOST: HOST, VISITOR: VISITOR, PHONE: PHONE, BAG: BAG}


def _doc(*scenes: tuple[str, dict], **entries) -> dict:
    """A direction doc: the scenes' shots in the given order, and their graphs (``entries`` adds keys per scene)."""
    shots = [{"shot_id": x["shot_id"], "scene_id": sid} for sid, g in scenes for x in g["scene"]["shots"]]
    return {"direction": {"shots": shots},
            "sceneGraphs": {sid: {"graph": g, **entries.get(sid, {})} for sid, g in scenes},
            "sceneGraphDigest": "d", "directionDigest": "d"}


def _ref():
    """REF S02 and S03, stamped on the verified chain, and the episode's evaluation."""
    episode = s.ref_episode()
    return (v2.scene_record(s.ref_s02(), episode["scenes"][0])["graph"],
            v2.scene_record(s.ref_s03(), episode["scenes"][1])["graph"], episode)


def _ref_doc() -> dict:
    s02, s03, _ = _ref()
    return _doc(("S02_MEETING", s02), ("S03_WARNING", s03))


def _exit(skip=frozenset()) -> dict:
    return v2.episode_exit_v2(_ref_doc(), SCRIPT, skip)


def _opening(exit_v2, first_scene, id_map=None):
    return v2.episode_opening_state(exit_v2, v2.episode_release(exit_v2, first_scene), IDENTITY if id_map is None else id_map)


def _released(out: dict, attribute: str) -> list[dict]:
    return [r for r in out["released"] if r["attribute"] == attribute]


def _with(exit_v2: dict, edit) -> dict:
    """A copy of a verified exit with one edit (rule-level tests of the pure boundary logic)."""
    changed = copy.deepcopy(exit_v2)
    edit(changed["exit"])
    return changed


# --- the exit: the last eligible main-timeline scene (QFC-10, QFC-11) ---------------------------------------------------


def test_the_exit_is_the_verified_effective_exit_of_the_last_main_scene():
    _, _, episode = _ref()
    out = _exit()
    assert out["exit"] == episode["scenes"][1]["effectiveExit"] and out["passthrough"] is None
    assert out["lastScene"] == {"sceneId": "S03_WARNING", "timeline": "main", "locationRef": HOME, "timeOfDay": None}
    host = out["exit"]["characters"][HOST]
    assert host["outfit"] == "day clothes" and host["outfitChanged"] is True  # every v2 fact is kept
    assert out["exit"]["props"][BAG]["carry"] == "worn" and out["exit"]["props"][PHONE]["carry"] == "hand"
    assert v2.episode_exit_v2(_ref_doc())["lastScene"]["locationRef"] is None  # no script: no place


def test_dream_skipped_failed_or_skipped_last_scenes_move_the_exit_to_the_last_eligible_scene():
    s02, s03, episode = _ref()
    s02_exit = episode["scenes"][0]["effectiveExit"]
    assert _exit(frozenset({"S03_WARNING"}))["exit"] == s02_exit
    failed = _doc(("S02_MEETING", s02), ("S03_WARNING", s03), S03_WARNING={"error": "TimeoutError: staging"})
    assert v2.episode_exit_v2(failed, SCRIPT)["lastScene"]["sceneId"] == "S02_MEETING"
    dream = v2.scene_record(s.ref_s02(), episode["scenes"][0])["graph"]  # any stamped graph, as a dream at the end
    ends_in_a_dream = _doc(("S02_MEETING", s02), ("S03_WARNING", s03), ("S04_DREAM", dream))
    assert v2.episode_exit_v2(ends_in_a_dream, SCRIPT, frozenset({"S04_DREAM"}))["exit"] == \
        episode["scenes"][1]["effectiveExit"]  # W1: it ends where it woke up


def test_an_unstamped_last_eligible_scene_or_no_eligible_scene_gives_no_typed_export():
    s02, s03, _ = _ref()
    assert v2.episode_exit_v2(_doc(("S02_MEETING", s02), ("S03_WARNING", s.ref_s03())), SCRIPT) is None  # QFC-11
    assert v2.episode_exit_v2(_doc(("S02_MEETING", s.ref_s02()), ("S03_WARNING", s.ref_s03())), SCRIPT) is None
    assert v2.episode_exit_v2({**_ref_doc(), "directionDigest": "other"}, SCRIPT) is None  # stale
    assert v2.episode_exit_v2(_doc(("S02_MEETING", s02)), SCRIPT, frozenset({"S02_MEETING"})) is None
    assert v2.episode_exit_v2(None) is None


@pytest.mark.parametrize("kind", ["ENGINE_ERROR", "ROOM_UNAVAILABLE"])
def test_an_unwalked_last_scene_passes_on_its_inherited_exit(kind, monkeypatch):
    s02, _, episode = _ref()
    inherited = episode["scenes"][0]["effectiveExit"]
    unwalked = v2.scene_record(s.ref_s03(), _passthrough(kind, inherited, monkeypatch))["graph"]
    out = v2.episode_exit_v2(_doc(("S02_MEETING", s02), ("S03_WARNING", unwalked)), SCRIPT)
    assert out["exit"] == inherited and out["passthrough"] == kind
    nothing = v2.scene_record(s.ref_s03(), _passthrough(kind, None, monkeypatch))["graph"]
    assert v2.episode_exit_v2(_doc(("S03_WARNING", nothing)), SCRIPT) is None  # nothing verified to pass on


CORRUPTIONS = {
    "no reader context": lambda g: g.__setitem__("stamp", {"stateModel": "rc4.1", "doorModel": "v2"}),
    "unknown state model": lambda g: g["stamp"].__setitem__("stateModel", "rc9"),
    "malformed entry character": lambda g: g["stamp"]["reader"]["entry"]["characters"].__setitem__(HOST, "x"),
    "malformed condition part": lambda g: g["stamp"]["reader"]["entry"]["characters"][HOST]["conditions"].append(
        {"text": "x", "kind": "mood"}),
    "entry is not a state": lambda g: g["stamp"]["reader"].__setitem__("entry", ["x"]),
}


@pytest.mark.parametrize("corruption", sorted(CORRUPTIONS))
def test_a_malformed_or_tampered_last_stamp_fails_closed(corruption):
    s02, s03, _ = _ref()
    broken = copy.deepcopy(s03)
    CORRUPTIONS[corruption](broken)
    with pytest.raises(sg.StampedGraphError):
        v2.episode_exit_v2(_doc(("S02_MEETING", s02), ("S03_WARNING", broken)), SCRIPT)


# --- the release: decide() with positive evidence only (QFC-3, QFC-12) --------------------------------------------------


def test_verified_continuity_in_the_same_place_keeps_positions_and_in_another_place_releases_them():
    exit_v2 = _exit()
    same = v2.episode_release(exit_v2, SAME_PLACE_NOW)
    assert (same["release"], same["decision"], same["verified"], same["samePlace"]) == ("none", "continuous", True, True)
    assert same["evidence"] == ["time_context: '직후'"]
    other = v2.episode_release(exit_v2, ELSEWHERE_NOW)
    assert (other["release"], other["verified"], other["samePlace"]) == ("positions", True, False)
    unplaced = v2.episode_release(v2.episode_exit_v2(_ref_doc()), SAME_PLACE_NOW)  # no script: the place is unknown
    assert (unplaced["release"], unplaced["samePlace"]) == ("positions", False)


def test_decide_s_fallback_is_not_verified_continuity_and_a_time_skip_or_timeline_change_releases_all():
    exit_v2 = _exit()
    fallback = v2.episode_release(exit_v2, NO_EVIDENCE)
    assert (fallback["decision"], fallback["evidence"], fallback["release"], fallback["verified"]) == \
        ("continuous", ["no time skip found"], "all", False)  # QFC-12
    skip = v2.episode_release(exit_v2, NEXT_MORNING)
    assert (skip["decision"], skip["release"]) == ("ellipsis", "all")
    dream = v2.episode_release(exit_v2, SAME_PLACE_NOW, timeline="dream")
    assert (dream["decision"], dream["release"]) == ("timeline", "all")
    start = v2.episode_release(None, SAME_PLACE_NOW)
    assert (start["decision"], start["release"]) == ("episode_start", "all")


def test_the_positive_evidence_is_decide_s_own_continuity_branch():
    """Pins the coupling: only ``decide``'s continuity-word branch gives ``time_context:`` evidence with ``continuous``."""
    prev = {"timeline": "main", "timeOfDay": None, "place": {"locationRef": HOME}}
    cur = {"timeline": "main", "timeOfDay": None, "firstKind": None, "place": {"locationRef": HOME}}
    words = rc3_scene_state.decide(prev, {**cur, "timeContext": "바로 이어서"})
    assert words["decision"] == "continuous" and words["evidence"][0].startswith("time_context: ")
    skip = rc3_scene_state.decide(prev, {**cur, "timeContext": "the next morning"})
    assert skip["decision"] == "ellipsis" and skip["evidence"][0].startswith("time_context: ")
    assert rc3_scene_state.decide(prev, {**cur, "timeContext": ""})["evidence"] == ["no time skip found"]


def test_a_caller_cannot_bypass_the_evidence():
    exit_v2 = _exit()
    record = v2.episode_release(exit_v2, NO_EVIDENCE)
    with pytest.raises(TypeError):
        v2.episode_opening_state(exit_v2, "none", IDENTITY)  # a bare release
    forged = [
        {**record, "release": "none"},  # does not follow from its own evidence
        {**record, "verified": True},
        {**record, "evidence": ["time_context: '직후'"]},  # release "all" no longer follows
        {**record, "samePlace": False},
        {**v2.episode_release(exit_v2, SAME_PLACE_NOW), "firstLocationRef": "L_SCHOOL"},  # samePlace no longer follows
        {**record, "evidence": None},
        v2.episode_release(_exit(frozenset({"S03_WARNING"})), SAME_PLACE_NOW),  # another exit's record
    ]
    for bad in forged:
        with pytest.raises(ValueError):
            v2.episode_opening_state(exit_v2, bad, IDENTITY)
    edited = _with(exit_v2, lambda e: e["characters"][HOST].update(zone="z_bed"))  # the exit changed after the release
    with pytest.raises(ValueError):
        v2.episode_opening_state(edited, v2.episode_release(exit_v2, SAME_PLACE_NOW), IDENTITY)


# --- the opening state: the owner's episode-carry rules -----------------------------------------------------------------


def test_rule_1_a_non_continuous_opening_carries_nothing():
    exit_v2 = _exit()
    for first in (NO_EVIDENCE, NEXT_MORNING):
        out = _opening(exit_v2, first)
        assert out["release"] == "all" and out["state"] is None and out["dropped"] == []
        assert out["released"] == [{"entity": None, "attribute": "all", "reason": "rule 1: no verified continuity; "
                                    "last-seen values are context, not an initial state"}]
    assert v2.episode_opening_state(None, v2.episode_release(None, SAME_PLACE_NOW), {})["state"] is None


def test_rules_3_and_10_positions_and_movement_carry_only_with_verified_continuity_in_the_same_place():
    running = _with(_exit(), lambda e: e["characters"][HOST].update(movement="running", posture="standing"))
    same = _opening(running, SAME_PLACE_NOW)["state"]["characters"][HOST]
    assert (same["zone"], same["posture"], same["movement"], same["facing"], same["present"]) == \
        ("z_door", "standing", "running", VISITOR, True)
    other = _opening(running, ELSEWHERE_NOW)
    host = other["state"]["characters"][HOST]
    assert (host["zone"], host["movement"], host["facing"]) == (None, "stationary", "")
    assert [r["zone"] for r in _released(other, "position")] == ["z_door"]
    assert [r["value"] for r in _released(other, "movement")] == ["running"]
    assert VISITOR not in other["state"]["characters"]  # not present at the end: no last position


def test_rules_5_to_8_only_temporary_conditions_carry_and_only_with_verified_continuity():
    parts = [{"text": "out of breath", "kind": "temporary", "until": "time_skip"},
             {"text": "sleepy", "kind": "temporary", "until": "action"},
             {"text": "sprained ankle", "kind": "physical"},
             {"text": "scar on the cheek", "kind": "permanent"},
             {"text": "alarmed", "kind": None}]
    exit_v2 = _with(_exit(), lambda e: e["characters"][HOST].update(conditions=copy.deepcopy(parts)))
    for first, carried in ((SAME_PLACE_NOW, parts[:2]), (ELSEWHERE_NOW, parts[1:2])):
        out = _opening(exit_v2, first)
        # Rule 5, with their until; QFC-17 (S5 C3): another place is a released start, where until time_skip ends.
        assert out["state"]["characters"][HOST]["conditions"] == carried
        reasons = {r["value"]: r["reason"].split(":")[0] for r in _released(out, "condition") if r["entity"] == HOST}
        expected = {"sprained ankle": "rule 6", "scar on the cheek": "rule 7", "alarmed": "rule 8 or ambiguous"}
        if first is ELSEWHERE_NOW:
            expected["out of breath"] = "QFC-17 (S5 C3)"
        assert reasons == expected
    assert _opening(exit_v2, NEXT_MORNING)["state"] is None  # rule 5: never without continuity


def test_a_verified_injury_from_an_event_still_does_not_carry():
    g = graph("S02_MEETING", [char(HOST, "z_bed")], [
        shot("SH1", kind="scene_change"),
        shot("SH2", [ev("injure", HOST, refs=["P1"], detail="sprained ankle")]),
    ], zones={"z_bed": "the bed"})
    res = v2.evaluate_scene(s.scene_input(g, "S02_MEETING", release="all", with_room=False, with_beats=False), None)
    stamped = v2.scene_record(g, res)["graph"]
    exit_v2 = v2.episode_exit_v2(_doc(("S02_MEETING", stamped)), SCRIPT)
    assert [p["kind"] for p in exit_v2["exit"]["characters"][HOST]["conditions"]] == ["physical"]
    out = _opening(exit_v2, SAME_PLACE_NOW)
    assert out["state"]["characters"][HOST]["conditions"] == []
    assert [r["value"] for r in _released(out, "condition")] == ["sprained ankle"]  # rule 6: only as a ledger fact


def test_rules_9_and_11_outfit_hair_interaction_and_doors_reset():
    exit_v2 = _with(_exit(), lambda e: e["characters"][HOST].update(
        interaction={"with": "obj_door", "kind": "blocking"}, appearance="cropped hair"))
    out = _opening(exit_v2, SAME_PLACE_NOW)
    host = out["state"]["characters"][HOST]
    assert (host["outfit"], host["outfitChanged"], host["interaction"], host["appearance"]) == ("", False, None, None)
    assert [r["value"] for r in _released(out, "outfit")] == ["day clothes"]  # rule 9 (W0)
    assert _released(out, "interaction")[0]["reason"].startswith("rule 11")
    assert _released(out, "appearance")[0]["reason"].startswith("rule 6")
    assert out["state"]["openings"] == {}
    assert [(r["entity"], r["value"]) for r in _released(out, "opening")] == [("obj_door", "closed")]


def test_qfc_13_and_rule_4_carried_items_never_carry_but_verified_containment_does():
    s02_exit = _exit(frozenset({"S03_WARNING"}))  # S02's end: the phone in the worn bag
    assert s02_exit["exit"]["props"][PHONE]["contained_in"] == BAG and s02_exit["exit"]["props"][BAG]["carry"] == "worn"
    out = _opening(s02_exit, SAME_PLACE_NOW)
    assert out["state"]["props"] == {
        PHONE: {"description": "the host's phone", "holder": None, "carry": None, "contained_in": BAG, "zone": None,
                "condition": ""},
        BAG: {"description": "the host's shoulder bag", "holder": None, "carry": None, "contained_in": None, "zone": None,
              "condition": ""}}
    assert [(r["value"], r["carry"]) for r in _released(out, "carrying")] == [(BAG, "worn")]
    assert _opening(s02_exit, NEXT_MORNING)["state"] is None  # QFC-14: never across a non-continuous opening
    s03 = _opening(_exit(), SAME_PLACE_NOW)  # S03's end: the phone in hand, the bag worn
    assert s03["state"]["props"] == {}
    assert sorted((r["value"], r["carry"]) for r in _released(s03, "carrying")) == [(PHONE, "hand"), (BAG, "worn")]


def test_rejected_containment_is_not_containment():
    g = graph("S02_MEETING", [char(HOST, "z_bed")], [
        shot("SH1", kind="scene_change"),
        shot("SH2", [ev("put_down", HOST, target="p_key", to="p_box", refs=["P1"])]),  # not holding it: rejected
        shot("SH3", [ev("pick_up", HOST, target="p_pen", refs=["P1"]),
                     ev("put_down", HOST, target="p_pen", to="p_box", refs=["P1"])]),  # applied
    ], props=[{"prop_id": "p_box", "description": "a tin box", "zone": "z_bed", "holder": None, "condition": ""},
              {"prop_id": "p_key", "description": "a key", "zone": "z_bed", "holder": None, "condition": ""},
              {"prop_id": "p_pen", "description": "a pen", "zone": "z_bed", "holder": None, "condition": ""}],
        zones={"z_bed": "the bed"})
    res = v2.evaluate_scene(s.scene_input(g, "S02_MEETING", release="all", with_room=False, with_beats=False), None)
    assert "NOT_HOLDING" in [f["rule"] for f in res["findings"]]
    exit_v2 = v2.episode_exit_v2(_doc(("S02_MEETING", v2.scene_record(g, res)["graph"])), SCRIPT)
    out = _opening(exit_v2, SAME_PLACE_NOW, {HOST: HOST, "p_box": "p_box", "p_key": "p_key", "p_pen": "p_pen"})
    assert {pid: p["contained_in"] for pid, p in out["state"]["props"].items()} == {"p_pen": "p_box", "p_box": None}
    assert {r["entity"] for r in _released(out, "location")} == {"p_box", "p_key"}  # loose places reset


def test_qfc_15_object_and_place_conditions_do_not_carry():
    exit_v2 = _with(_exit(frozenset({"S03_WARNING"})), lambda e: (e["props"][BAG].update(condition="torn"),
                                                                  e["place"].update(condition="flooded")))
    out = _opening(exit_v2, SAME_PLACE_NOW)
    assert out["state"]["props"][BAG]["condition"] == "" and out["state"]["place"] == {"condition": ""}
    assert [(r["entity"], r["value"]) for r in _released(out, "condition") if r["entity"] == BAG] == [(BAG, "torn")]
    assert [r["value"] for r in _released(out, "place")] == ["flooded"]


# --- identity (QFC-7) ---------------------------------------------------------------------------------------------------


def test_ids_map_explicitly_and_unmapped_or_ambiguous_ids_are_dropped_and_recorded():
    s02_exit = _exit(frozenset({"S03_WARNING"}))
    renamed = {HOST: "C_NARIN_EP2", PHONE: "I_PHONE_EP2", BAG: "p_bag_ep2"}
    out = _opening(s02_exit, SAME_PLACE_NOW, renamed)
    assert set(out["state"]["characters"]) == {"C_NARIN_EP2"}
    assert out["state"]["props"]["I_PHONE_EP2"]["contained_in"] == "p_bag_ep2"
    no_bag = _opening(s02_exit, SAME_PLACE_NOW, {HOST: HOST, PHONE: PHONE})
    assert no_bag["state"]["props"] == {} and {"kind": "prop", "id": BAG, "reason": "unmapped"} in no_bag["dropped"]
    assert [r["container"] for r in _released(no_bag, "containment")] == [BAG]
    nobody = _opening(s02_exit, SAME_PLACE_NOW, {PHONE: PHONE, BAG: BAG})
    assert nobody["state"]["characters"] == {} and {"kind": "character", "id": HOST, "reason": "unmapped"} in nobody["dropped"]
    clash = _opening(s02_exit, SAME_PLACE_NOW, {HOST: HOST, PHONE: "p_same", BAG: "p_same"})
    assert clash["state"]["props"] == {}
    assert {(d["id"], d["reason"]) for d in clash["dropped"]} >= {(PHONE, "ambiguous"), (BAG, "ambiguous")}
    facing = _opening(_exit(), SAME_PLACE_NOW, {HOST: HOST})  # HOST faces the visitor, who has no current ID
    assert facing["state"]["characters"][HOST]["facing"] == ""
    assert {"kind": "character", "id": VISITOR, "reason": "unmapped"} in facing["dropped"]


@pytest.mark.parametrize("bad", [None, [], {HOST: None}, {HOST: ""}, {1: HOST}, "C_HOST_PRESENT"])
def test_a_malformed_id_map_is_refused(bad):
    exit_v2 = _exit()
    with pytest.raises(ValueError):
        v2.episode_opening_state(exit_v2, v2.episode_release(exit_v2, SAME_PLACE_NOW), bad)


# --- contracts: a v2 state, pure, unregistered, deterministic -----------------------------------------------------------


def test_the_opening_state_is_a_v2_state_the_engine_reads_and_the_inputs_are_not_changed():
    exit_v2 = _exit(frozenset({"S03_WARNING"}))
    before = copy.deepcopy(exit_v2)
    id_map = dict(IDENTITY)
    record = v2.episode_release(exit_v2, SAME_PLACE_NOW)
    out = v2.episode_opening_state(exit_v2, record, id_map)
    assert v2._is_v2_state(out["state"]) and v2._checked_state(out["state"], "test") is out["state"]
    assert v2.initial_state_v2(out["state"], "positions", None)["characters"][0]["entity_id"] == HOST
    assert exit_v2 == before and id_map == IDENTITY


def test_nothing_is_registered_and_the_registry_is_unchanged():
    for name in ("episode_exit_v2", "episode_release", "episode_opening_state", "episode_exit", "episode_opening"):
        assert name not in v2._READERS
    assert len(v2._READERS) == 17 and sg._V2_READERS == {}  # later increments registered other readers, not these


def test_the_results_do_not_depend_on_the_hash_seed():
    code = (
        "import json, hashlib\n"
        "from tests import test_rc3_state_v2_episode_carry as t\n"
        "e = t._exit(); s02 = t._exit(frozenset({'S03_WARNING'}))\n"
        "out = [e, s02] + [t._opening(x, f) for x in (e, s02) for f in (t.SAME_PLACE_NOW, t.ELSEWHERE_NOW, t.NO_EVIDENCE)]\n"
        "print(hashlib.sha256(json.dumps(out, sort_keys=True, default=str).encode()).hexdigest())\n"
    )
    digests = set()
    for seed in ("0", "1", "4242"):
        done = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True, check=False,
                              env={**os.environ, "PYTHONHASHSEED": seed, "PYTHONDONTWRITEBYTECODE": "1"})
        assert done.returncode == 0, done.stderr
        digests.add(done.stdout.strip())
    assert len(digests) == 1


def test_the_released_record_is_json_ready():
    out = _opening(_exit(), SAME_PLACE_NOW)
    assert json.loads(json.dumps(out)) == out

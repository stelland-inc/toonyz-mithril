"""SA-P4 P4-F.c-2a: the episode-opening entry modes (owner decisions QFC-16, QFC-17, C-i, C-ii). Pure, unregistered.

``episode_none`` and ``episode_positions`` compose an episode's first scene on ``episode_opening_state``: each is its base
release restricted to the owner's episode-carry matrix. ``episode_none`` compares presence, zone, posture, facing and
movement (D6), temporary conditions and verified containment; ``episode_positions`` only presence (as ``positions``
does), temporary conditions and verified containment. Outfit, interaction, held / worn / pocketed items, new props and
doors are staging's. An omitted contained item is recorded and kept off-screen (C-i); contradicted containment is an
integrity departure (C-ii). A mode needs the verified opening record bound to the inherited state, and an unknown release
fails closed. The existing releases are byte-identical (``test_rc3_state_v2_entry_golden``). The previous episode is
REF S02 (its exit: the host by the door, the phone in the worn bag, the visitor outside); the next one is synthetic.
Offline and $0."""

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
from tests.test_rc3_state_v2_episode_carry import (
    ELSEWHERE_NOW,
    IDENTITY,
    SAME_PLACE_NOW,
    _exit,
    _with,
)
from tests.test_rc3_state_v2_readers import BACKEND

PHONE, BAG, UMBRELLA = "I_HOST_PHONE", "p_host_bag", "p_umbrella"
ZONES = {"z_door": "inside the front door", "z_bed": "the bed"}
BAG_WORN = {"prop_id": BAG, "description": "the host's shoulder bag", "zone": None, "holder": HOST, "carry": "worn",
            "condition": ""}
PHONE_IN_BAG = {"prop_id": PHONE, "description": "the host's phone", "zone": None, "holder": None, "contained_in": BAG,
                "condition": ""}
UMBRELLA_HELD = {"prop_id": UMBRELLA, "description": "a black umbrella", "zone": None, "holder": HOST, "carry": "hand",
                 "condition": ""}


def _previous(edit=None) -> dict:
    exit_v2 = _exit(frozenset({"S03_WARNING"}))
    return _with(exit_v2, edit) if edit else exit_v2


def _host(**kw) -> dict:
    kw.setdefault("outfit", "school uniform")
    return char(HOST, kw.pop("zone", "z_door"), **kw)


def _visitor(**kw) -> dict:
    return char(VISITOR, kw.pop("zone", "ext_z_door"), outfit="dark coat", **kw)


def _open(characters, props=(BAG_WORN, PHONE_IN_BAG), *, first=SAME_PLACE_NOW, previous=None, shots=None,
          answers=None, facts=None, release=None, opening_record=True, inherited=None, openings=()):
    """The next episode's first scene, composed in its episode mode on the verified opening state."""
    exit_v2 = previous or _previous()
    record = v2.episode_release(exit_v2, first)
    opening = v2.episode_opening_state(exit_v2, record, IDENTITY)
    mode = release or f"episode_{opening['release']}"
    g = graph("S01_NEXT", list(characters), shots or [shot("SH1", kind="scene_change")], props=list(props),
              openings=list(openings), zones=ZONES)
    scene = s.scene_input(g, "S01_NEXT", release=mode, with_beats=False)
    if opening_record:
        scene["episodeOpening"] = {"exit": exit_v2, "release": record, "idMap": IDENTITY}
    state = opening["state"] if inherited is None else inherited
    return v2.evaluate_scene(scene, state, answers=answers, facts=facts), opening, scene


def _integrity(res) -> list[tuple]:
    return [(f["rule"], f.get("entity"), f.get("attribute")) for f in res["findings"] if f["level"] == "integrity"]


def _records(res) -> list[tuple]:
    return [(f.get("entity"), f.get("attribute")) for f in res["findings"] if f["level"] == "record"
            and f["rule"] == "ENTRY_DEPARTURE"]


def _open_items(res) -> list[tuple]:
    return [(i.get("entity"), i.get("attribute"), tuple(i["rules"])) for i in res["reviewItems"] if i["open"]]


def _entry(res) -> dict:
    return res["reader"]["entry"]


# --- QFC-16: released attributes never raise review items ---------------------------------------------------------------


def test_outfit_interaction_held_and_new_items_are_staging_s_at_an_episode_opening():
    staged = [_host(interaction={"with": "obj_door", "kind": "leaning"}), _visitor()]
    res, opening, scene = _open(staged, (BAG_WORN, PHONE_IN_BAG, UMBRELLA_HELD))
    assert res["status"] == "accepted" and _open_items(res) == [] and _integrity(res) == []
    assert _records(res) == []  # not even a record finding for the outfit
    host, props = _entry(res)["characters"][HOST], _entry(res)["props"]
    assert (host["outfit"], host["outfitChanged"], host["interaction"]) == \
        ("school uniform", False, {"with": "obj_door", "kind": "leaning"})
    assert (props[BAG]["holder"], props[BAG]["carry"], props[PHONE]["contained_in"]) == (HOST, "worn", BAG)
    assert props[UMBRELLA]["holder"] == HOST
    # The same staging composed with today's "none" on the same state: what QFC-16 resolves.
    plain = v2.evaluate_scene({**scene, "release": "none"}, opening["state"])
    assert sorted(_open_items(plain)) == sorted([(HOST, "interaction", ("ENTRY_DEPARTURE",)),
                                                 (UMBRELLA, "prop", ("NEW_PROP_IN_CONTINUOUS_ENTRY",)),
                                                 (BAG, "prop", ("ENTRY_DEPARTURE",))])


def test_doors_and_new_props_are_staging_s():
    res, _, _ = _open([_host(), _visitor()], (BAG_WORN, PHONE_IN_BAG, UMBRELLA_HELD),
                      openings=[{"opening_id": "obj_door", "state": "open"}])
    assert _integrity(res) == [] and _entry(res)["openings"]["obj_door"]["position"] == "open"


# --- the carry matrix: episode_none -------------------------------------------------------------------------------------


def test_episode_none_compares_presence_zone_and_posture_as_none_does():
    res, _, _ = _open([_host(zone="z_bed", posture="sitting"), _visitor(present=False, zone=None)])
    assert sorted(_integrity(res)) == sorted([("ENTRY_DEPARTURE", HOST, "zone"), ("CT23", HOST, "zone"),
                                              ("ENTRY_DEPARTURE", HOST, "posture"), ("CT07", HOST, "posture"),
                                              ("ENTRY_DEPARTURE", VISITOR, "presence")])
    host, visitor = _entry(res)["characters"][HOST], _entry(res)["characters"][VISITOR]
    assert (host["zone"], host["posture"], visitor["present"]) == ("z_door", "standing", True)  # not applied: review


def test_episode_none_keeps_an_omitted_character_off_screen_and_records_a_new_facing():
    res, _, _ = _open([_host(facing="z_bed")])
    assert _entry(res)["characters"][VISITOR]["present"] is True
    assert _entry(res)["prov"]["c:C_VISITOR_PRESENT:presence"]["provenance"] == "repaired"
    assert (HOST, "facing") in _records(res) and _integrity(res) == []
    assert _entry(res)["characters"][HOST]["facing"] == "z_bed"  # record level: staging's facing applies
    unchanged, _, _ = _open([_host(), _visitor()])
    assert _entry(unchanged)["characters"][HOST]["facing"] == VISITOR  # an unstated facing is the carried one


@pytest.mark.parametrize(("kind", "kept"), [("continuous", "running"), ("cut_in", "stationary")])
def test_movement_follows_d6(kind, kept):
    running = _previous(lambda e: e["characters"][HOST].update(movement="running"))
    res, _, _ = _open([_host(movement="running"), _visitor()], previous=running, shots=[shot("SH1", kind=kind)])
    assert _entry(res)["characters"][HOST]["movement"] == kept
    if kept == "stationary":
        assert _entry(res)["prov"]["c:C_HOST_PRESENT:movement"]["provenance"] == "movement_end"


# --- the carry matrix: episode_positions --------------------------------------------------------------------------------


def test_episode_positions_compares_no_position_and_carries_presence_as_positions_does():
    res, opening, _ = _open([_host(zone="z_bed", posture="sitting", facing="z_bed"), _visitor(present=False, zone=None)],
                            first=ELSEWHERE_NOW)
    assert opening["release"] == "positions" and _integrity(res) == [] and _records(res) == []
    host, visitor = _entry(res)["characters"][HOST], _entry(res)["characters"][VISITOR]
    assert (host["zone"], host["posture"], host["facing"], visitor["present"]) == ("z_bed", "sitting", "z_bed", False)
    omitted, _, _ = _open([_host(zone="z_bed")], first=ELSEWHERE_NOW)
    assert _entry(omitted)["characters"][VISITOR]["present"] is True  # carried presence: kept when staging is silent
    assert _entry(omitted)["characters"][VISITOR]["zone"] is None  # never a carried zone


# --- conditions (rules 5-8; QFC-17) -------------------------------------------------------------------------------------

BREATH = {"text": "out of breath", "kind": "temporary", "until": "time_skip"}
SLEEPY = {"text": "sleepy", "kind": "temporary", "until": "action"}


def _tired_previous():
    return _previous(lambda e: e["characters"][HOST].update(conditions=[copy.deepcopy(BREATH), copy.deepcopy(SLEEPY)]))


def test_temporary_conditions_at_episode_none_follow_none():
    restated, _, _ = _open([_host(conditions=[BREATH, SLEEPY]), _visitor()], previous=_tired_previous())
    assert [p["text"] for p in _entry(restated)["characters"][HOST]["conditions"]] == ["out of breath", "sleepy"]
    assert _records(restated) == []
    dropped, _, _ = _open([_host(conditions=[BREATH, {"text": "cold", "kind": "temporary"}]), _visitor()],
                          previous=_tired_previous())
    assert [p["text"] for p in _entry(dropped)["characters"][HOST]["conditions"]] == ["out of breath", "cold"]
    assert _records(dropped).count((HOST, "condition")) == 2 and _integrity(dropped) == []  # dropped and gained


def test_qfc_17_the_opening_state_and_the_engine_agree_at_a_released_episode_start():
    res, opening, _ = _open([_host(conditions=[SLEEPY]), _visitor()], previous=_tired_previous(), first=ELSEWHERE_NOW)
    assert [p["text"] for p in opening["state"]["characters"][HOST]["conditions"]] == ["sleepy"]
    assert [p["text"] for p in _entry(res)["characters"][HOST]["conditions"]] == ["sleepy"]
    assert not [k for k in _entry(res)["prov"] if ":condition:" in k]  # nothing for the engine to end: already ended


def test_physical_and_permanent_parts_still_need_evidence_or_an_approved_fact():
    ankle = {"text": "sprained ankle", "kind": "physical"}
    scar = {"text": "scar on the cheek", "kind": "permanent"}
    res, _, _ = _open([_host(conditions=[ankle, scar]), _visitor()])
    assert sorted(r for r, _, _ in _integrity(res)) == ["PERMANENT_WITHOUT_EVIDENCE", "PHYSICAL_WITHOUT_EVIDENCE"]
    assert _entry(res)["characters"][HOST]["conditions"] == []
    facts = {HOST: [{"id": "f1", "text": "sprained ankle", "kind": "physical"},
                    {"id": "f2", "text": "scar on the cheek", "kind": "permanent"}]}
    established, _, _ = _open([_host(conditions=[ankle, scar]), _visitor()], facts=facts)
    assert _integrity(established) == []
    assert sorted(p["text"] for p in _entry(established)["characters"][HOST]["conditions"]) == \
        ["scar on the cheek", "sprained ankle"]


# --- containment (rule 4; C-i, C-ii) ------------------------------------------------------------------------------------


def test_c_ii_contradicted_containment_is_an_integrity_departure_until_the_owner_accepts_it():
    phone_in_hand = {**PHONE_IN_BAG, "holder": HOST, "carry": "hand", "contained_in": None}
    res, _, _ = _open([_host(), _visitor()], (BAG_WORN, phone_in_hand))
    assert _integrity(res) == [("ENTRY_DEPARTURE", PHONE, "contained_in")]
    phone = _entry(res)["props"][PHONE]
    assert (phone["contained_in"], phone["holder"]) == (BAG, None)  # not applied: held for review
    item = next(i for i in res["reviewItems"] if i["open"])
    record = v2.build_answer_record(item, "accept_staged", reason="the owner checked the source", by={"uid": "owner-1"},
                                    at="2026-11-16T10:00:00Z", direction_digest="d")
    accepted, _, _ = _open([_host(), _visitor()], (BAG_WORN, phone_in_hand), answers={record["itemId"]: record})
    assert accepted["status"] == "accepted" and _entry(accepted)["props"][PHONE]["holder"] == HOST
    assert _entry(accepted)["prov"][f"p:{PHONE}:location"]["provenance"] == "owner"


def test_c_i_an_omitted_contained_item_and_its_container_are_recorded_and_kept_off_screen():
    res, opening, _ = _open([_host(), _visitor()], ())
    assert _integrity(res) == [] and sorted(_records(res)) == [(PHONE, "prop"), (BAG, "prop")]
    props = _entry(res)["props"]
    assert props == {pid: opening["state"]["props"][pid] for pid in (PHONE, BAG)}
    assert _entry(res)["prov"][f"p:{PHONE}:presence"]["provenance"] == "inherited"
    only_item, _, _ = _open([_host(), _visitor()], (PHONE_IN_BAG,))
    assert _records(only_item) == [(BAG, "prop")] and _entry(only_item)["props"][PHONE]["contained_in"] == BAG


# --- provenance ---------------------------------------------------------------------------------------------------------


def test_provenance_marks_what_carried_and_what_was_released():
    none, _, _ = _open([_host(), _visitor()])
    prov = _entry(none)["prov"]
    assert {a: prov[f"c:{HOST}:{a}"]["provenance"] for a in ("presence", "zone", "posture", "facing", "movement",
                                                              "outfit", "interaction")} == \
        {"presence": "inherited", "zone": "inherited", "posture": "inherited", "facing": "inherited",
         "movement": "inherited", "outfit": "release", "interaction": "release"}
    positions, _, _ = _open([_host(zone="z_bed"), _visitor()], first=ELSEWHERE_NOW)
    prov = _entry(positions)["prov"]
    assert {a: prov[f"c:{HOST}:{a}"]["provenance"] for a in ("presence", "zone", "outfit")} == \
        {"presence": "inherited", "zone": "release", "outfit": "release"}


# --- guards: the verified opening record, known releases ----------------------------------------------------------------


def _failed_closed(res) -> str:
    assert res["status"] == "review" and res["reader"]["passthrough"] == "ENGINE_ERROR" and res["states"] == []
    return res["findings"][0]["message"]


def test_an_episode_mode_without_its_verified_opening_record_fails_closed():
    res, _, _ = _open([_host(), _visitor()], opening_record=False)
    assert "episodeOpening" in _failed_closed(res)


def test_an_opening_record_that_does_not_match_the_inherited_state_fails_closed():
    _, opening, _ = _open([_host(), _visitor()])
    moved = copy.deepcopy(opening["state"])
    moved["characters"][HOST]["zone"] = "z_bed"
    assert "not the verified episode opening state" in _failed_closed(_open([_host(), _visitor()], inherited=moved)[0])
    other_mode = _open([_host(), _visitor()], release="episode_positions")[0]  # the record says "none"
    assert "not the verified episode opening state" in _failed_closed(other_mode)
    exit_v2 = _previous()
    for bad in ({"exit": exit_v2, "release": "none", "idMap": IDENTITY},  # a bare release
                {"exit": exit_v2, "release": v2.episode_release(exit_v2, ELSEWHERE_NOW), "idMap": {HOST: HOST}}):
        g = graph("S01_NEXT", [_host(), _visitor()], [shot("SH1", kind="scene_change")], zones=ZONES)
        scene = {**s.scene_input(g, "S01_NEXT", release="episode_none", with_beats=False), "episodeOpening": bad}
        _failed_closed(v2.evaluate_scene(scene, _open([_host(), _visitor()])[1]["state"]))


def test_an_unknown_release_fails_closed_and_a_stamp_with_one_is_unreadable():
    g = graph("S01_NEXT", [_host()], [shot("SH1", kind="scene_change")], zones=ZONES)
    res = v2.evaluate_scene(s.scene_input(g, "S01_NEXT", release="sideways", with_beats=False), _previous()["exit"])
    assert "unknown release 'sideways'" in _failed_closed(res)
    stamped = v2.scene_record(g, res)["graph"]
    with pytest.raises(sg.StampedGraphError):
        v2.reader_context(stamped)
    good, _, _ = _open([_host(), _visitor()])
    tampered = copy.deepcopy(v2.scene_record(g, good)["graph"])
    tampered["stamp"]["reader"]["release"] = "sideways"
    with pytest.raises(sg.StampedGraphError):
        v2.walk_v2(tampered)


# --- the stamp: re-walks and readers ------------------------------------------------------------------------------------


@pytest.mark.parametrize("first", [SAME_PLACE_NOW, ELSEWHERE_NOW])
def test_an_episode_opening_stamp_re_walks_exactly_and_the_readers_read_it(first):
    res, _, scene = _open([_host(), _visitor()], (BAG_WORN, PHONE_IN_BAG, UMBRELLA_HELD), first=first,
                          shots=[shot("SH1", kind="scene_change", in_frame=[{"entity_id": HOST}]),
                                 shot("SH2", [ev("sit", HOST)], in_frame=[{"entity_id": HOST}])])
    stamped = v2.scene_record(scene["graph"], res)["graph"]
    assert v2.reader_context(stamped)["release"] == scene["release"]
    states, exit_state = v2.effective_states(stamped)
    assert states == res["states"] and exit_state == res["effectiveExit"]
    assert len(v2.walk_v2(stamped)[0]) == 3 and v2.end_state_v2(stamped)["characters"][HOST]["posture"] == "sitting"
    assert "In frame: C_HOST_PRESENT" in v2.compile_staging_v2(stamped, "SH2", {})


@pytest.mark.parametrize(("first", "allowed"), [(SAME_PLACE_NOW, False), (ELSEWHERE_NOW, True)])
def test_a_time_passes_reblock_at_the_opening_follows_the_base_release(first, allowed):
    reblock = ev("reblock", None, reason="time_passes", refs=["P1"],
                 characters=[{"entity_id": HOST, "zone": "z_bed", "posture": "sitting"}])
    res, _, _ = _open([_host(), _visitor()], first=first, shots=[shot("SH1", [reblock], kind="cut_in")])
    assert ("REBLOCK_REASON_NOT_ALLOWED" in [f["rule"] for f in res["findings"]]) is not allowed


# --- the payload variant ------------------------------------------------------------------------------------------------


def test_the_episode_payload_carries_only_the_matrix_in_the_prompt_s_vocabulary():
    _, opening, _ = _open([_host(), _visitor()], previous=_tired_previous())
    none = v2.initial_state_v2(opening["state"], "episode_none", s.bible_room())
    host = next(c for c in none["characters"] if c["entity_id"] == HOST)
    assert none["release"] == "none"
    assert set(host) == {"entity_id", "conditions", "zone", "space", "side", "posture", "movement", "facing"}
    assert [p["text"] for p in host["conditions"]] == ["out of breath", "sleepy"]
    # No doors, no carrying; each listed item and container with its description (U2-O1 option C, v4.2).
    texts = {pid: opening["state"]["props"][pid]["description"] for pid in (PHONE, BAG)}
    assert all(t.strip() for t in texts.values())
    assert none["objects"] == [{"object_id": PHONE, "description": texts[PHONE], "contained_in": BAG},
                               {"object_id": BAG, "description": texts[BAG]}]
    _, opening_p, _ = _open([_host(), _visitor()], previous=_tired_previous(), first=ELSEWHERE_NOW)
    positions = v2.initial_state_v2(opening_p["state"], "episode_positions", s.bible_room())
    assert positions["release"] == "positions"
    assert all(set(c) == {"entity_id", "conditions"} for c in positions["characters"])
    assert [p["text"] for p in positions["characters"][0]["conditions"]] == ["sleepy"]


def test_the_payload_never_passes_a_zone_the_room_lacks_and_refuses_a_non_v2_state():
    _, opening, _ = _open([_host(), _visitor()])
    lost = copy.deepcopy(opening["state"])
    lost["characters"][HOST]["zone"] = "z_nowhere"
    host = next(c for c in v2.initial_state_v2(lost, "episode_none", s.bible_room())["characters"]
                if c["entity_id"] == HOST)
    assert host["zone"] is None and "space" not in host
    assert next(c for c in v2.initial_state_v2(lost, "episode_none", None)["characters"]
                if c["entity_id"] == HOST)["zone"] == "z_nowhere"  # roomless: staging's own zones
    with pytest.raises(TypeError):
        v2.initial_state_v2({"characters": {}}, "episode_none", None)


# --- contracts ----------------------------------------------------------------------------------------------------------


def test_nothing_is_registered_and_the_inputs_are_not_changed():
    previous = _previous()
    before = copy.deepcopy(previous)
    _, opening, _ = _open([_host(), _visitor()], previous=previous)
    state = copy.deepcopy(opening["state"])
    v2.initial_state_v2(opening["state"], "episode_none", s.bible_room())
    assert previous == before and opening["state"] == state
    assert len(v2._READERS) == 17 and sg._V2_READERS == {}  # later increments registered other readers, not these
    assert not {"episode_none", "episode_positions"} & set(v2._READERS)


def test_episode_entries_do_not_depend_on_the_hash_seed():
    code = (
        "import json, hashlib\n"
        "from tests import test_rc3_state_v2_episode_entry as t\n"
        "out = [t._open([t._host(), t._visitor()], (t.BAG_WORN, t.PHONE_IN_BAG, t.UMBRELLA_HELD))[0],\n"
        "       t._open([t._host(zone='z_bed')], (), first=t.ELSEWHERE_NOW)[0]]\n"
        "print(hashlib.sha256(json.dumps(out, sort_keys=True, default=str).encode()).hexdigest())\n"
    )
    digests = set()
    for seed in ("0", "1", "4242"):
        done = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True, check=False,
                              env={**os.environ, "PYTHONHASHSEED": seed, "PYTHONDONTWRITEBYTECODE": "1"})
        assert done.returncode == 0, done.stderr
        digests.add(done.stdout.strip())
    assert len(digests) == 1

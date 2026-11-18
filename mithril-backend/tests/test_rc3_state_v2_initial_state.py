"""SA-P4 increment 1 (P4-A): ``initial_state_v2``, the next v4 staging call's ``initial_state`` from the previous
scene's verified effective exit, and the v4 builder that feeds it. Offline and $0: nothing calls a provider or
Firestore. The dry run over the stored stagings (the closed ``z_corridor`` leak) is in ``test_rc3_staging_v4``."""

from __future__ import annotations

import copy
import json

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2 as v2
from tests import rc4_e1_support as s
from tests.rc4_e1_support import HOST, VISITOR, char, graph, shot

THIRD = "C_THIRD_ABSENT"


def room() -> dict:
    return s.bible_room()


def zones() -> set[str]:
    geo = s.room()
    return set(geo["zones"]) | set(geo["spaces"])


def s02_exit() -> dict:
    return s.ref_episode()["scenes"][0]["effectiveExit"]


def s03_exit() -> dict:
    return s.ref_episode()["scenes"][1]["effectiveExit"]


def rich_exit() -> dict:
    """A verified exit with every attribute the payload carries: typed parts of each kind and lifetime, movement, an
    interaction, hand, worn and pocket carries, containment, a loose prop, a blocked ajar door, an absent character."""
    state = copy.deepcopy(s02_exit())
    host, visitor = state["characters"][HOST], state["characters"][VISITOR]
    host.update(movement="running", interaction={"with": "obj_door", "kind": "leaning_on"}, conditions=[
        {"text": "drowsy", "kind": "temporary", "until": "time_skip"},
        {"text": "out of breath", "kind": "temporary", "until": "action"},
        {"text": "bandaged wrist", "kind": "physical"},
        {"text": "scar over the eyebrow", "kind": "permanent"},
    ])
    state["characters"][THIRD] = {**copy.deepcopy(visitor), "name": THIRD, "present": False, "zone": None}
    state["props"]["p_umbrella"] = {"description": "an umbrella", "holder": None, "carry": None, "contained_in": None,
                                    "zone": "z_desk", "condition": ""}
    state["props"]["p_visitor_key"] = {"description": "a key", "holder": VISITOR, "carry": "pocket",
                                       "contained_in": None, "zone": None, "condition": ""}
    state["props"]["p_host_pen"] = {"description": "a pen", "holder": HOST, "carry": "hand", "contained_in": None,
                                    "zone": None, "condition": ""}
    state["openings"]["obj_door"] = {"position": "ajar", "blockedBy": VISITOR}
    return state


def descriptions() -> dict:
    """``{prop_id: description}`` of ``rich_exit``: every one non-empty."""
    out = {pid: p["description"] for pid, p in rich_exit()["props"].items()}
    assert all(isinstance(x, str) and x.strip() for x in out.values()), out
    return out


# --- the payload, by release level ------------------------------------------------------------------------------------


def test_release_all_or_no_exit_starts_from_the_source_alone():
    empty = {"release": "all", "characters": [], "objects": []}
    assert v2.initial_state_v2(s02_exit(), "all", room()) == empty
    assert v2.initial_state_v2(None, "none", room()) == empty
    assert v2.initial_state_v2(None, "positions", None) == empty


def test_release_none_carries_every_verified_fact():
    payload = v2.initial_state_v2(rich_exit(), "none", room())
    assert payload["release"] == "none"
    chars = {c["entity_id"]: c for c in payload["characters"]}
    assert set(chars) == {HOST, VISITOR}  # present characters only
    host, visitor = chars[HOST], chars[VISITOR]
    assert (host["zone"], host["space"], host["side"]) == ("z_door", "room", "interior")
    assert (visitor["zone"], visitor["space"], visitor["side"]) == ("ext_z_door", "ext_z_door", "exterior")
    assert (host["posture"], host["movement"], host["facing"]) == ("standing", "running", VISITOR)
    assert host["interaction"] == {"with": "obj_door", "kind": "leaning_on"}
    assert host["outfit"] == s.OUTFIT_DAY
    assert host["conditions"] == [
        {"text": "drowsy", "kind": "temporary", "until": "time_skip"},
        {"text": "out of breath", "kind": "temporary", "until": "action"},
        {"text": "bandaged wrist", "kind": "physical", "until": None},
        {"text": "scar over the eyebrow", "kind": "permanent", "until": None},
    ]
    d = descriptions()
    assert host["carrying"] == [{"prop_id": "p_host_bag", "description": d["p_host_bag"], "carry": "worn"},
                                {"prop_id": "p_host_pen", "description": "a pen", "carry": "hand"}]
    assert visitor["carrying"] == [{"prop_id": "p_visitor_key", "description": "a key", "carry": "pocket"}]
    objects = {o["object_id"]: o for o in payload["objects"]}
    assert objects["obj_door"] == {"object_id": "obj_door", "state": "ajar", "blocked_by": VISITOR}
    assert objects["I_HOST_PHONE"] == {"object_id": "I_HOST_PHONE", "description": d["I_HOST_PHONE"], "zone": None,
                                       "holder": None, "carry": None, "contained_in": "p_host_bag"}
    assert objects["p_host_bag"] == {"object_id": "p_host_bag", "description": d["p_host_bag"], "zone": None,
                                     "holder": HOST, "carry": "worn", "contained_in": None}
    assert objects["p_umbrella"] == {"object_id": "p_umbrella", "description": "an umbrella", "zone": "z_desk",
                                     "holder": None, "carry": None, "contained_in": None}


def test_release_positions_drops_positions_and_loose_zones_and_keeps_containment_q10():
    payload = v2.initial_state_v2(rich_exit(), "positions", room())
    chars = {c["entity_id"]: c for c in payload["characters"]}
    for c in chars.values():
        assert not {"zone", "space", "side", "posture", "movement", "facing", "interaction"} & set(c), c
    # What is held, worn or pocketed stays; a temporary part that ends at a time skip ends at a released start.
    d = descriptions()
    assert chars[HOST]["carrying"] == [{"prop_id": "p_host_bag", "description": d["p_host_bag"], "carry": "worn"},
                                       {"prop_id": "p_host_pen", "description": "a pen", "carry": "hand"}]
    assert [p["text"] for p in chars[HOST]["conditions"]] == ["out of breath", "bandaged wrist", "scar over the eyebrow"]
    objects = {o["object_id"]: o for o in payload["objects"]}
    assert objects["I_HOST_PHONE"] == {"object_id": "I_HOST_PHONE", "description": d["I_HOST_PHONE"],
                                       "contained_in": "p_host_bag"}  # containment kept
    # The loose prop's zone is released; its ID and its description are not.
    assert objects["p_umbrella"] == {"object_id": "p_umbrella", "description": "an umbrella"}
    assert objects["p_host_bag"] == {"object_id": "p_host_bag", "description": d["p_host_bag"], "holder": HOST,
                                     "carry": "worn"}
    assert objects["obj_door"] == {"object_id": "obj_door", "state": "ajar", "blocked_by": VISITOR}
    assert "z_desk" not in json.dumps(payload)


def test_an_id_the_next_room_does_not_have_is_never_passed_on():
    state = rich_exit()
    state["characters"][HOST]["zone"] = "z_corridor"
    state["props"]["p_umbrella"]["zone"] = "z_corridor"
    state["openings"]["obj_hatch"] = {"position": "open", "blockedBy": None}
    payload = v2.initial_state_v2(state, "none", room())
    host = next(c for c in payload["characters"] if c["entity_id"] == HOST)
    assert host["zone"] is None and "space" not in host and "side" not in host
    assert "z_corridor" not in json.dumps(payload) and "obj_hatch" not in json.dumps(payload)
    # A roomless next scene has nothing to check against: its own geography is staging's, as with v1.
    roomless = v2.initial_state_v2(state, "none", None)
    host = next(c for c in roomless["characters"] if c["entity_id"] == HOST)
    assert host["zone"] == "z_corridor" and "space" not in host and "side" not in host
    assert any(o["object_id"] == "obj_hatch" for o in roomless["objects"])


def test_engine_internal_marks_never_reach_the_payload():
    text = json.dumps(v2.initial_state_v2(rich_exit(), "none", room()))
    for internal in ("prov", "stagedZone", "_default", "_rejected", "outfitChanged", "appearance"):
        assert internal not in text, internal


# --- U2-O1 option C (v4.2, owner decision 2026-11-18; V42_CHECKLIST.md §2): descriptions ---------------------------


@pytest.mark.parametrize("release", ["none", "positions"])
@pytest.mark.parametrize("blank", ["", "   ", None])
def test_an_empty_description_is_left_out_and_an_opening_never_has_one(release, blank):
    state = rich_exit()
    state["props"]["p_umbrella"]["description"] = blank
    state["props"]["p_host_pen"]["description"] = blank
    state["openings"]["obj_door"]["description"] = "a door with a text"  # never passed on, whatever the state holds
    payload = v2.initial_state_v2(state, release, room())
    objects = {o["object_id"]: o for o in payload["objects"]}
    assert "description" not in objects["p_umbrella"] and "description" not in objects["p_host_pen"]
    host = next(c for c in payload["characters"] if c["entity_id"] == HOST)
    pen = next(i for i in host["carrying"] if i["prop_id"] == "p_host_pen")
    assert pen == {"prop_id": "p_host_pen", "carry": "hand"}
    assert objects["obj_door"] == {"object_id": "obj_door", "state": "ajar", "blocked_by": VISITOR}
    assert objects["p_umbrella"] == ({"object_id": "p_umbrella", "zone": "z_desk", "holder": None, "carry": None,
                                      "contained_in": None} if release == "none" else {"object_id": "p_umbrella"})
    # The others keep theirs, verbatim (spaces included).
    state["props"]["p_visitor_key"]["description"] = "  a key  "
    payload = v2.initial_state_v2(state, release, room())
    visitor = next(c for c in payload["characters"] if c["entity_id"] == VISITOR)
    assert visitor["carrying"] == [{"prop_id": "p_visitor_key", "description": "  a key  ", "carry": "pocket"}]


def test_every_prop_and_carried_item_has_its_exit_description_and_nothing_else_does():
    state = rich_exit()
    for release in ("none", "positions"):
        payload = v2.initial_state_v2(state, release, room())
        props = {o["object_id"]: o for o in payload["objects"] if o["object_id"] in state["props"]}
        assert set(props) == set(state["props"])
        assert {pid: o["description"] for pid, o in props.items()} == descriptions()
        carried = [i for c in payload["characters"] for i in c["carrying"]]
        assert carried and all(i["description"] == state["props"][i["prop_id"]]["description"] for i in carried)
        assert all("description" not in c for c in payload["characters"])
        assert all("description" not in o for o in payload["objects"] if o["object_id"] in state["openings"])


def test_the_description_comes_from_the_verified_exit_never_from_staging_s_claim():
    # S03's reply re-describes the inherited phone: U2-O1 B keeps S02's text in the effective exit, so the next
    # payload carries S02's text, not the reply's.
    claim = s.ref_s03()
    phone = next(p for p in claim["scene"]["entry"]["props"] if p["prop_id"] == "I_HOST_PHONE")
    phone["description"] = "a different phone"
    res = v2.evaluate_scene(s.scene_input(claim, "S03_WARNING", release="none"), s02_exit())
    assert any(f["rule"] == v2.DESCRIPTION_KEPT for f in res["findings"])
    assert sg.end_state(claim)["props"]["I_HOST_PHONE"]["description"] == "a different phone"  # the claim
    before = s02_exit()["props"]["I_HOST_PHONE"]["description"]
    assert before != "a different phone"
    for release in ("none", "positions"):
        payload = v2.initial_state_v2(res["effectiveExit"], release, room())
        item = next(o for o in payload["objects"] if o["object_id"] == "I_HOST_PHONE")
        assert item["description"] == before and "a different phone" not in json.dumps(payload)


def test_the_episode_modes_carry_the_descriptions_of_the_items_they_list():
    state, d = rich_exit(), descriptions()
    for mode in ("episode_none", "episode_positions"):
        assert v2.initial_state_v2(state, mode, room())["objects"] == [
            {"object_id": "I_HOST_PHONE", "description": d["I_HOST_PHONE"], "contained_in": "p_host_bag"},
            {"object_id": "p_host_bag", "description": d["p_host_bag"]}]
    state["props"]["p_host_bag"]["description"] = " "
    assert v2.initial_state_v2(state, "episode_none", room())["objects"][1] == {"object_id": "p_host_bag"}


def test_the_payload_does_not_change_the_exit_it_reads():
    state = rich_exit()
    before = copy.deepcopy(state)
    v2.initial_state_v2(state, "none", room())
    v2.initial_state_v2(state, "positions", room())
    assert state == before


def test_a_v1_state_and_an_unknown_release_are_refused():
    staging_claim = sg.end_state(s.ref_s02())  # an unstamped graph's end state: staging's own claim, v1
    with pytest.raises(TypeError):
        v2.initial_state_v2(staging_claim, "none", room())
    with pytest.raises(ValueError):
        v2.initial_state_v2(s02_exit(), "later", room())


# --- the v4 builder: verified effective exits only ----------------------------------------------------------------


def _script_scene(scene_id: str) -> dict:
    return next(sc for sc in s.load("script_scenes.json") if sc["scene_id"] == scene_id)


def test_the_v4_builder_takes_only_the_verified_effective_exit_within_the_chain():
    rooms = s.load("bible_rooms.json")
    build = v2.constrained_for_v4(rooms)
    s02, s03 = _script_scene("S02_MEETING"), _script_scene("S03_WARNING")
    with pytest.raises(TypeError):
        build(s03, sg.end_state(s.ref_s02()), s02, "main")
    built = build(s03, s02_exit(), s02, "main")
    release = built["initial_state"]["release"]
    assert built["initial_state"] == v2.initial_state_v2(s02_exit(), release, rooms[s03["location_ref"]])
    assert built["room_context"] == v2.room_context_v2(rooms[s03["location_ref"]])


def test_the_episode_start_takes_only_the_verified_episode_opening():
    """SA-P4 P4-F.c-2b (QFC-16) replaced the increment-1 behaviour that converted a previous end state with
    ``from_v1_state`` at an episode start (release ``positions``, nothing verified): an episode's first scene now takes
    only the verified opening (``test_rc3_state_v2_episode_integration`` covers it)."""
    rooms = s.load("bible_rooms.json")
    v1_end = sg.end_state(s.ref_s02())
    with pytest.raises(TypeError):
        v2.constrained_for_v4(rooms)(_script_scene("S02_MEETING"), v1_end, None, "main")
    assert v2.constrained_for_v4(rooms)(_script_scene("S02_MEETING"), None, None, "main")["initial_state"]["release"] == "all"


def test_an_unverified_staged_change_never_reaches_the_next_payload_m01_m02_m13():
    # S03's staging claims the host starts in an unmapped corridor and drops her worn bag, with no event.
    claim = s.ref_s03()
    claim["scene"]["entry"]["characters"][0]["zone"] = "z_corridor"
    claim["scene"]["entry"]["props"] = [p for p in claim["scene"]["entry"]["props"] if p["prop_id"] != "p_host_bag"]
    claim["scene"]["entry"]["props"][0]["contained_in"] = None
    claim["scene"]["shots"] = claim["scene"]["shots"][:1]
    claim["scene"]["shots"][0]["events"] = []
    res = v2.evaluate_scene(s.scene_input(claim, "S03_WARNING", release="none"), s02_exit())
    assert res["status"] == "review"
    raw = sg.end_state(claim)  # what the v1 chain would have handed on
    assert raw["characters"][HOST]["zone"] == "z_corridor" and "p_host_bag" not in raw["props"]
    payload = v2.initial_state_v2(res["effectiveExit"], "none", room())
    host = next(c for c in payload["characters"] if c["entity_id"] == HOST)
    bag = {"prop_id": "p_host_bag", "description": s02_exit()["props"]["p_host_bag"]["description"], "carry": "worn"}
    assert host["zone"] == "z_door" and bag in host["carrying"]
    assert "z_corridor" not in json.dumps(payload)


# --- the echo property: copying initial_state into entry is never a departure ----------------------------------------


def _echo(payload: dict, exit_state: dict) -> dict:
    """The staging reply a model that follows "Start entry from initial_state and keep it" writes. Where the payload
    releases a position, it places the character or prop anywhere sensible in the room."""
    somewhere = sorted(s.room()["zones"])[0]
    characters = []
    for c in payload["characters"]:
        before = exit_state["characters"][c["entity_id"]]
        zone = c["zone"] if "zone" in c else (before["zone"] if before["zone"] in zones() else somewhere)
        characters.append({**char(c["entity_id"], zone, posture=c.get("posture", "standing"), outfit=c["outfit"],
                                  facing=c.get("facing", ""), conditions=copy.deepcopy(c["conditions"]),
                                  interaction=copy.deepcopy(c.get("interaction"))),
                           "name": before["name"], "movement": c.get("movement", "stationary")})
    props, openings = [], []
    for o in payload["objects"]:
        if "state" in o:
            openings.append({"opening_id": o["object_id"], "state": o["state"], "blocked_by": o["blocked_by"]})
            continue
        free = not o.get("holder") and not o.get("contained_in")
        props.append({"prop_id": o["object_id"], "description": o.get("description", ""),  # v4.2: copied (P-1)
                      "zone": o.get("zone", somewhere if free else None), "holder": o.get("holder"),
                      "carry": o.get("carry"), "contained_in": o.get("contained_in"), "condition": ""})
    return graph("S04_ECHO", characters, [shot("SH1", kind="cut_in")], props=props, openings=openings)


ECHO_STATES = {"REF S02 exit": s02_exit, "REF S03 exit": s03_exit, "every attribute": rich_exit}


@pytest.mark.parametrize("release", ["none", "positions", "all"])
@pytest.mark.parametrize("label", sorted(ECHO_STATES))
def test_echoing_initial_state_v2_is_never_a_departure_at_any_release(label, release):
    exit_state = ECHO_STATES[label]()
    payload = v2.initial_state_v2(exit_state, release, room())
    reply = _echo(payload, exit_state)
    res = v2.evaluate_scene(s.scene_input(reply, "S04_ECHO", release=release, with_beats=False), exit_state)
    flagged = [f for f in res["findings"] if f["level"] == "integrity" or f["rule"] == "ENTRY_DEPARTURE"]
    assert flagged == [] and res["departures"] == [] and res["reviewItems"] == [], flagged
    assert res["status"] == "accepted"
    if release != "all":  # v4.2: copying the payload's descriptions keeps every one, with no DESCRIPTION_KEPT
        assert not [f for f in res["findings"] if f["rule"] == v2.DESCRIPTION_KEPT]
        kept = res["effectiveExit"]["props"]
        assert {pid: kept[pid]["description"] for pid in exit_state["props"]} == \
            {pid: p["description"] for pid, p in exit_state["props"].items()}
    if release == "none":
        entry = res["reader"]["entry"]
        present = [cid for cid, c in exit_state["characters"].items() if c.get("present")]
        assert present and set(present) <= set(entry["characters"])
        for cid in present:
            before, now = exit_state["characters"][cid], entry["characters"][cid]
            for attr in ("zone", "posture", "facing", "outfit", "interaction"):
                assert now.get(attr) == before.get(attr), (cid, attr)
            assert [(p["text"], p["kind"]) for p in now["conditions"]] == \
                [(p["text"], p["kind"]) for p in before["conditions"]]
        for pid, p in exit_state["props"].items():
            assert {k: entry["props"][pid].get(k) for k in ("holder", "carry", "contained_in")} == \
                {k: p.get(k) for k in ("holder", "carry", "contained_in")}, pid
        assert {o: entry["openings"][o] for o in exit_state["openings"]} == exit_state["openings"]

"""Furniture reach (owner decision of 2026-11-25, Option A; BEDSIDE_REACHABILITY_AUDIT.md): a thing in another zone can be
picked up only when its own zone lists the actor's zone in ``reach``. Directional, never inferred, never through a door, and
a room that names no reach is exactly what it was. Offline, synthetic, $0."""

from __future__ import annotations

import copy
import json

import pytest

from app.core import rc3_blocking as blocking
from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2 as v2
from tests import rc3_blocking_support as t

N, G, PHONE, BAG = "C_NARIN", "C_GUEST", "I_PHONE", "P_BAG"
BEATS = [{"beat_id": "B1", "kind": "action", "actor_refs": [N], "text": "x", "source_refs": [t.REF]}]
ZONES = ("z_window", "z_door", "z_bed", "z_nightstand", "z_desk", "z_floor")
MISSING = object()


def room(**reach):
    """A bedroom: the bed on the W wall, the nightstand on the N wall at its head, the desk on the E wall, a door to outside.
    ``reach``: what a zone declares, by zone name without ``z_``."""
    def obj(oid, name, wall, order, category="furniture"):
        return {"objectId": f"obj_{oid}", "name": name, "category": category, "against": wall, "order": order}

    def zone(zid, label, anchor=None, **extra):
        return {"zoneId": zid, "label": label, "boundary": False, "connection": None, "anchors": [anchor] if anchor else [], **extra}

    zones = [zone("z_window", "window area", "obj_window"), zone("z_door", "front-door area", "obj_door"), zone("z_bed", "bed area", "obj_bed"),
             zone("z_nightstand", "nightstand area, at the head of the bed", "obj_nightstand"), zone("z_desk", "desk area", "obj_desk"),
             zone("z_floor", "open floor")]
    zones[1]["boundary"] = True
    for z in zones:
        declared = reach.get(z["zoneId"][2:], MISSING)
        if declared is not MISSING:
            z["reach"] = declared
    return {"envId": "env_t", "roomId": "room_t", "layoutVersion": 4, "approval": "approved", "connections": [], "zones": list(ZONES),
            "version": {"version": 4, "zones": zones, "objects": [
                obj("window", "window", "N", 1, "structural"), obj("nightstand", "nightstand", "N", 2), obj("door", "front door", "N", 3, "structural"),
                obj("bed", "bed", "W", 1), obj("desk", "desk", "E", 1)]}}


PLAIN, BEDSIDE = room(), room(nightstand=["z_bed"])
BAD = ["z_bed", {"z_bed": 1}, {"zone": "z_bed"}, 1, True, [None], [1], [["z_bed"]], [{"zoneId": "z_bed"}], ["z_nowhere"], ["Z_BED"], [" z_bed "],
       ["bed area"], ["obj_bed"], ["bed"], [""], ["ext_z_door"], ["z_nightstand"], ["outside"]]


def who(cid, zone, posture="standing", **kw):
    return t.who(cid, zone, posture=posture, facing="z_floor", **kw)


def staged(people, props, *events):
    return t.reply("S1", people, [t.take("SH001", [t.on(N)], *events, kind="scene_change")], props=props)


def walk(graph, at):
    return v2.evaluate_scene({"sceneId": "S1", "graph": graph, "room": v2.derive_room(at), "beats": BEATS, "release": "all",
                              "decisionContinuous": False}, None, previous_camera=None)


def rules(graph, at):
    return [f["rule"] for f in walk(graph, at)["findings"] if f["level"] == "integrity"]


def take(here, there, posture="standing", *more, **kw):
    return staged([who(N, here, posture)], [t.prop(PHONE, there)], t.do("pick_up", N, target=PHONE, **kw), *more)


# --- what is allowed ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("at", [PLAIN, BEDSIDE], ids=["no reach", "reach"])
@pytest.mark.parametrize("zone", ZONES)
def test_the_same_zone_is_always_in_reach(zone, at):
    assert rules(take(zone, zone), at) == []


@pytest.mark.parametrize("posture", ["lying", "sitting", "standing"])
def test_a_declared_zone_is_in_reach(posture):
    out = walk(take("z_bed", "z_nightstand", posture), BEDSIDE)
    assert [f["rule"] for f in out["findings"] if f["level"] == "integrity"] == [] and out["status"] == "accepted"
    end = out["effectiveExit"]
    assert (end["props"][PHONE]["holder"], end["props"][PHONE]["zone"], end["props"][PHONE]["carry"]) == (N, None, "hand")
    assert (end["characters"][N]["zone"], end["characters"][N]["posture"]) == ("z_bed", posture)  # nobody moved


def test_what_follows_the_pick_up_is_not_refused_either():
    graph = take("z_bed", "z_nightstand", "lying", t.do("stand", N), t.do("put_down", N, target=PHONE, to="z_bed"))
    assert rules(graph, PLAIN) == ["NOT_REACHABLE", "NOT_HOLDING"] and rules(graph, BEDSIDE) == []


def test_several_zones_can_be_declared():
    at = room(nightstand=["z_bed", "z_window"])
    assert [rules(take(here, "z_nightstand"), at) for here in ("z_bed", "z_window")] == [[], []]
    assert rules(take("z_desk", "z_nightstand"), at) == ["NOT_REACHABLE"]


def test_a_thing_inside_a_container_follows_its_outermost_container():
    inside = [t.prop(BAG, "z_nightstand"), {**t.prop(PHONE), "contained_in": BAG}]
    nested = [t.prop("P_BOX", "z_nightstand"), {**t.prop(BAG), "contained_in": "P_BOX"}, {**t.prop(PHONE), "contained_in": BAG}]
    # Owner decision of 2026-11-25 (boundaries 4 and 5): reach opens the container in reach, never one inside it.
    for props, within in ((inside, []), (nested, ["NOT_REACHABLE"])):
        graph = staged([who(N, "z_bed", "sitting")], props, t.do("pick_up", N, target=PHONE))
        assert rules(graph, PLAIN) == ["NOT_REACHABLE"] and rules(graph, BEDSIDE) == within
    carried = [t.prop(BAG, None, holder=G, carry="worn"), {**t.prop(PHONE), "contained_in": BAG}]
    graph = staged([who(N, "z_bed"), who(G, "z_nightstand", holding=[BAG])], carried, t.do("pick_up", N, target=PHONE))
    assert rules(graph, BEDSIDE) == ["NOT_REACHABLE"]  # somebody else's bag is not the furniture's


# --- a thing inside a container that stands in reach (owner decision of 2026-11-25) -------------------------------------


def packed(zone, *inner):
    """A container in ``zone`` and what is inside it: ``packed(z, BAG)`` a phone in a bag; ``packed(z, "P_BOX", BAG)`` a phone
    in a bag in a box."""
    chain, props = list(inner), []
    for i, cid in enumerate(chain):
        props.append({**t.prop(cid, None if i else zone), "contained_in": chain[i - 1] if i else None})
    return [*props, {**t.prop(PHONE), "contained_in": chain[-1]}]


def out_of(here, props, at, *more, people=None, posture="standing"):
    return walk(staged(people or [who(N, here, posture)], props, t.do("pick_up", N, target=PHONE), *more), at)


def broken(result):
    return [f["rule"] for f in result["findings"] if f["level"] == "integrity"]


@pytest.mark.parametrize("posture", ["lying", "sitting", "standing"])
def test_a_thing_in_a_container_in_reach_can_be_taken_and_nothing_else_moves(posture):
    out = out_of("z_bed", packed("z_nightstand", BAG), BEDSIDE, posture=posture)
    assert broken(out) == [] and out["status"] == "accepted"
    end = out["effectiveExit"]
    assert (end["props"][PHONE]["holder"], end["props"][PHONE]["contained_in"], end["props"][PHONE]["zone"]) == (N, None, None)
    assert (end["props"][BAG]["zone"], end["props"][BAG]["holder"], end["characters"][N]["zone"], end["characters"][N]["posture"]) == (
        "z_nightstand", None, "z_bed", posture)


@pytest.mark.parametrize("at", [PLAIN, BEDSIDE], ids=["no reach", "reach"])
@pytest.mark.parametrize("inner", [(BAG,), ("P_BOX", BAG), ("P_CASE", "P_BOX", BAG)], ids=["one", "two", "three levels"])
def test_in_the_same_zone_a_container_is_what_it_was_however_deep(inner, at):
    for zone in ZONES:
        assert broken(out_of(zone, packed(zone, *inner), at)) == []


@pytest.mark.parametrize("at", [PLAIN, BEDSIDE], ids=["no reach", "reach"])
@pytest.mark.parametrize("inner", [(BAG,), ("P_BOX", BAG)], ids=["one", "two levels"])
def test_a_container_the_actor_carries_is_what_it_was_however_deep(inner, at):
    props = packed(None, *inner)
    props[0].update(holder=N, carry="worn")
    assert broken(out_of("z_desk", props, at, people=[who(N, "z_desk", holding=[inner[0]])])) == []


@pytest.mark.parametrize("zone", [z for z in ZONES if z not in ("z_bed", "z_nightstand")])
def test_a_container_anywhere_else_stays_out_of_reach(zone):
    out = out_of("z_bed", packed(zone, BAG), BEDSIDE)
    assert [(f["rule"], f["message"]) for f in out["findings"]] == [
        ("NOT_REACHABLE", f"{N} takes {PHONE} out of {BAG}, which is out of reach")]
    assert out["effectiveExit"]["props"][PHONE]["contained_in"] == BAG and out["status"] == "review"


@pytest.mark.parametrize("here", [z for z in ZONES if z not in ("z_bed", "z_nightstand")])
def test_nobody_else_reaches_into_the_container(here):
    assert broken(out_of(here, packed("z_nightstand", BAG), BEDSIDE)) == ["NOT_REACHABLE"]


def test_the_container_s_zone_declares_it_and_the_other_way_round_grants_nothing():
    assert broken(out_of("z_nightstand", packed("z_bed", BAG), BEDSIDE)) == ["NOT_REACHABLE"]
    assert broken(out_of("z_bed", packed("z_nightstand", BAG), room(bed=["z_nightstand"]))) == ["NOT_REACHABLE"]


def test_reach_into_a_container_is_not_passed_on_between_zones():
    chained = room(nightstand=["z_bed"], window=["z_nightstand"])
    assert broken(out_of("z_bed", packed("z_window", BAG), chained)) == ["NOT_REACHABLE"]


@pytest.mark.parametrize("inner", [("P_BOX", BAG), ("P_CASE", "P_BOX", BAG)], ids=["two", "three levels"])
def test_a_container_in_reach_gives_no_access_to_what_is_inside_another_container_in_it(inner):
    out = out_of("z_bed", packed("z_nightstand", *inner), BEDSIDE)
    assert broken(out) == ["NOT_REACHABLE"]
    assert out["effectiveExit"]["props"][PHONE]["contained_in"] == BAG and out["effectiveExit"]["props"][PHONE]["holder"] is None


def test_the_inner_container_can_be_taken_out_first_and_then_opened_in_the_hand():
    """Two stated steps, each allowed by itself: the bag out of the box in reach, then the phone out of the carried bag."""
    graph = staged([who(N, "z_bed")], packed("z_nightstand", "P_BOX", BAG), t.do("pick_up", N, target=BAG), t.do("pick_up", N, target=PHONE))
    assert rules(graph, BEDSIDE) == [] and rules(graph, PLAIN) == ["NOT_REACHABLE", "NOT_REACHABLE"]
    three = staged([who(N, "z_bed")], packed("z_nightstand", "P_CASE", "P_BOX", BAG), t.do("pick_up", N, target=BAG))
    assert rules(three, BEDSIDE) == ["NOT_REACHABLE"]  # the bag itself is inside another container


def test_the_phone_beside_the_inner_container_is_one_level_and_in_reach():
    props = [t.prop("P_BOX", "z_nightstand"), {**t.prop(BAG), "contained_in": "P_BOX"}, {**t.prop(PHONE), "contained_in": "P_BOX"}]
    assert broken(out_of("z_bed", props, BEDSIDE)) == []


@pytest.mark.parametrize("carry", ["hand", "worn", "pocket"])
def test_a_container_another_person_carries_in_the_zone_in_reach_stays_theirs(carry):
    props = packed(None, BAG)
    props[0].update(holder=G, carry=carry)
    people = [who(N, "z_bed"), who(G, "z_nightstand", holding=[BAG])]
    assert broken(out_of("z_bed", props, BEDSIDE, people=people)) == ["NOT_REACHABLE"]


@pytest.mark.parametrize("bad", BAD, ids=repr)
def test_a_malformed_or_unknown_reference_never_opens_a_container(bad):
    assert broken(out_of("z_bed", packed("z_nightstand", BAG), room(nightstand=bad))) == ["NOT_REACHABLE"]


@pytest.mark.parametrize("declared", [["ext_z_door"], ["z_door", "ext_z_door"], ["z_bed", "ext_z_door"]])
def test_a_container_beyond_a_closed_door_stays_closed_off(declared):
    at = room(door=declared)
    assert broken(out_of("z_door", packed("ext_z_door", BAG), at)) == ["NOT_REACHABLE"]
    assert broken(out_of("ext_z_door", packed("z_door", BAG), at)) == ["NOT_REACHABLE"]


def test_a_container_whose_place_is_unknown_and_an_unknown_container_grant_nothing():
    for at in (PLAIN, BEDSIDE):
        assert broken(out_of("z_bed", packed(None, BAG), at)) == ["NOT_REACHABLE"]
        ghost = out_of("z_bed", [{**t.prop(PHONE), "contained_in": "P_GHOST"}], at)
        assert broken(ghost) == broken(out_of("z_bed", [{**t.prop(PHONE), "contained_in": "P_GHOST"}], PLAIN)) and "NOT_REACHABLE" in broken(ghost)


def test_containers_inside_each_other_grant_nothing_and_do_not_hang():
    loop = [{**t.prop(BAG, "z_nightstand"), "contained_in": "P_BOX"}, {**t.prop("P_BOX", "z_nightstand"), "contained_in": BAG}, {**t.prop(PHONE), "contained_in": BAG}]
    own = [{**t.prop(PHONE, "z_nightstand"), "contained_in": PHONE}]
    for props in (loop, own):
        assert "NOT_REACHABLE" in broken(out_of("z_bed", copy.deepcopy(props), BEDSIDE))
        assert broken(out_of("z_bed", copy.deepcopy(props), BEDSIDE)) == broken(out_of("z_bed", copy.deepcopy(props), PLAIN))


def test_the_other_rules_hold_inside_a_container_in_reach():
    people = [who(N, "z_bed")]
    unsourced = walk(staged(people, packed("z_nightstand", BAG), t.do("pick_up", N, target=PHONE, refs=False)), BEDSIDE)
    carry = walk(staged(people, packed("z_nightstand", BAG), t.do("pick_up", N, target=PHONE, carry="teeth")), BEDSIDE)
    assert [broken(unsourced), broken(carry)] == [["CHANGE_WITHOUT_SOURCE"], ["CARRY_INVALID"]]


def test_the_model_has_no_closed_or_locked_container_to_keep():
    """Nothing to preserve: a prop has a place, a holder, a carry, a container and a condition text. None is invented here."""
    prop = out_of("z_bed", packed("z_nightstand", BAG), PLAIN)["effectiveExit"]["props"][BAG]
    assert not [k for k in prop if any(w in k.lower() for w in ("lock", "closed", "open", "shut", "seal"))]


def test_what_is_stored_for_a_thing_taken_out_is_read_back_the_same():
    graph = staged([who(N, "z_bed")], packed("z_nightstand", BAG), t.do("pick_up", N, target=PHONE))
    nested = staged([who(N, "z_bed")], packed("z_nightstand", "P_BOX", BAG), t.do("pick_up", N, target=PHONE))
    for g, holder in ((graph, N), (nested, None)):
        states, _ = v2.walk_v2(v2.scene_record(g, walk(g, BEDSIDE), base={"error": None})["graph"])
        assert states[-1]["props"][PHONE]["holder"] == holder


# --- what is not ----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("at", [PLAIN, room(nightstand=[]), room(nightstand=None)], ids=["absent", "empty", "null"])
def test_without_permission_another_zone_is_refused(at):
    out = walk(take("z_bed", "z_nightstand", "lying"), at)
    assert [(f["rule"], f["message"]) for f in out["findings"]] == [
        ("NOT_REACHABLE", f"{N} in z_bed picks up {PHONE}, which is in z_nightstand")]
    assert out["status"] == "review" and out["effectiveExit"]["props"][PHONE]["zone"] == "z_nightstand"


def test_the_object_s_zone_declares_it_and_the_other_way_round_grants_nothing():
    assert rules(take("z_bed", "z_nightstand"), BEDSIDE) == []
    assert rules(take("z_nightstand", "z_bed"), BEDSIDE) == ["NOT_REACHABLE"]  # from the nightstand, a thing on the bed
    backwards = room(bed=["z_nightstand"])
    assert rules(take("z_bed", "z_nightstand"), backwards) == ["NOT_REACHABLE"]
    assert rules(take("z_nightstand", "z_bed"), backwards) == []


@pytest.mark.parametrize("here", [z for z in ZONES if z not in ("z_bed", "z_nightstand")])
def test_nobody_else_gains_reach(here):
    assert rules(take(here, "z_nightstand"), BEDSIDE) == ["NOT_REACHABLE"]


@pytest.mark.parametrize("there", [z for z in ZONES if z not in ("z_bed", "z_nightstand")])
def test_nothing_else_comes_into_reach(there):
    assert rules(take("z_bed", there), BEDSIDE) == ["NOT_REACHABLE"]


def test_reach_is_not_passed_on():
    chained = room(nightstand=["z_bed"], window=["z_nightstand"])
    assert rules(take("z_bed", "z_window"), chained) == ["NOT_REACHABLE"]
    assert rules(take("z_nightstand", "z_window"), chained) == []


@pytest.mark.parametrize("bad", BAD, ids=repr)
def test_a_malformed_or_unknown_reference_grants_nothing_and_breaks_nothing(bad):
    at = room(nightstand=bad)
    assert json.dumps(v2.derive_room(at), sort_keys=True) == json.dumps(v2.derive_room(PLAIN), sort_keys=True)
    assert rules(take("z_bed", "z_nightstand"), at) == ["NOT_REACHABLE"]


def test_a_good_entry_beside_bad_ones_still_counts_and_only_once():
    at = room(nightstand=["z_nowhere", "z_bed", None, "z_bed", {"a": 1}, "z_nightstand"])
    assert v2.derive_room(at)["reach"] == {"z_nightstand": ["z_bed"]} and rules(take("z_bed", "z_nightstand"), at) == []


def test_a_label_never_stands_for_a_zone():
    """Labels are accepted where staging names a zone; never in ``reach``."""
    assert v2.resolve_zone(v2.derive_room(PLAIN), "bed area") == ("z_bed", None)
    assert "reach" not in v2.derive_room(room(nightstand=["bed area"]))


# --- doors ------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("declared", [["ext_z_door"], ["z_door", "ext_z_door"], ["z_bed", "ext_z_door"]])
def test_reach_never_goes_through_a_door(declared):
    at = room(door=declared)
    assert rules(take("z_door", "ext_z_door"), at) == ["NOT_REACHABLE"]  # the thing is outside
    assert rules(take("ext_z_door", "z_door"), at) == ["NOT_REACHABLE"]  # the person is outside
    assert "ext_z_door" not in str(v2.derive_room(at).get("reach"))


def test_the_space_beyond_a_door_can_declare_nothing():
    at = room(door=["z_bed"])
    at["version"]["zones"].append({"zoneId": "", "reach": ["z_bed"]})
    assert v2.derive_room(at)["reach"] == {"z_door": ["z_bed"]} and rules(take("z_bed", "ext_z_door"), at) == ["NOT_REACHABLE"]


def test_a_zone_of_another_room_grants_nothing():
    at = room(nightstand=["z_kitchen"])
    at["version"]["zones"][1].update(connection={"toZone": "z_kitchen"})
    geo = v2.derive_room(at)
    assert geo["aliases"] == {"ext_z_door": "z_kitchen"} and "reach" not in geo


def test_the_door_rules_are_untouched():
    for at in (PLAIN, room(nightstand=["z_bed"], door=["z_bed"])):
        crossing = staged([who(N, "z_door")], [], t.do("cross", N, target="obj_door", to="ext_z_door"))
        handing = staged([who(N, "z_door", holding=[PHONE]), who(G, "ext_z_door")], [t.prop(PHONE, None, holder=N, carry="hand")],
                         t.do("hand_over", N, target=PHONE, to=G))
        blocking_it = staged([who(N, "z_bed")], [], t.do("block", N, target="obj_door"))
        assert [rules(g, at) for g in (crossing, handing)] == [["DOOR_PASSAGE_CLOSED"], ["CONTACT_NOT_ADJACENT"]]
        assert rules(blocking_it, at) == ["OPENING_NOT_ADJACENT"]


# --- every other rule of the event ------------------------------------------------------------------------------------------


def test_the_other_rules_of_a_pick_up_still_hold_within_reach():
    people = [who(N, "z_bed", "lying"), who(G, "z_nightstand", holding=[PHONE])]
    assert rules(staged(people, [t.prop(PHONE, None, holder=G, carry="hand")], t.do("pick_up", N, target=PHONE)), BEDSIDE) == ["HELD_BY_OTHER"]
    assert rules(take("z_bed", "z_nightstand", refs=False), BEDSIDE) == ["CHANGE_WITHOUT_SOURCE"]
    assert rules(take("z_bed", "z_nightstand", carry="teeth"), BEDSIDE) == ["CARRY_INVALID"]
    assert rules(staged([who(N, "z_bed")], [], t.do("pick_up", N, target=PHONE)), BEDSIDE) == ["UNKNOWN_ENTITY"]
    assert rules(staged([who(N, None, present=False)], [t.prop(PHONE, "z_nightstand")], t.do("pick_up", N, target=PHONE)), BEDSIDE) == ["ACTOR_ABSENT"]


def test_putting_into_a_container_and_putting_down_are_as_they_were():
    """Out of scope on purpose: only picking up reads ``reach``."""
    held = [t.prop(BAG, "z_nightstand"), t.prop(PHONE, None, holder=N, carry="hand")]
    into = staged([who(N, "z_bed", holding=[PHONE])], held, t.do("put_down", N, target=PHONE, to=BAG))
    down = staged([who(N, "z_bed", holding=[PHONE])], [held[1]], t.do("put_down", N, target=PHONE, to="z_desk"))
    for at in (PLAIN, BEDSIDE):
        assert rules(into, at) == ["NOT_REACHABLE"] and rules(down, at) == []


def test_the_owner_s_answers_are_as_they_were():
    assert "NOT_REACHABLE" in v2.INTEGRITY and "NOT_REACHABLE" in v2.NOT_ACCEPTABLE


# --- a room that names no reach, and what is stored ------------------------------------------------------------------------


def test_a_room_without_reach_derives_the_same_geography_as_before():
    geo = v2.derive_room(PLAIN)
    assert sorted(geo) == ["aliases", "findings", "labels", "openings", "roomId", "roomless", "spaces", "zones"]
    assert all(sorted(z) == ["anchors", "boundary", "connection", "label"] for z in geo["zones"].values())
    assert sorted(v2.derive_room(BEDSIDE)) == sorted([*geo, "reach"]) and v2.derive_room(BEDSIDE)["zones"] == geo["zones"]
    assert "reach" not in v2.derive_room(None)


def test_the_payload_the_model_is_sent_does_not_change():
    assert json.dumps(v2.room_context_v2(BEDSIDE), sort_keys=True) == json.dumps(v2.room_context_v2(PLAIN), sort_keys=True)


def test_the_room_is_never_written():
    before = copy.deepcopy(BEDSIDE)
    v2.derive_room(BEDSIDE)["reach"]["z_nightstand"].append("z_desk")
    assert BEDSIDE == before


def test_a_scene_with_no_bible_room_never_reads_a_reach_the_model_wrote():
    graph = t.reply("S1", [who(N, "z_a")], [t.take("SH001", [t.on(N)], t.do("pick_up", N, target=PHONE), kind="scene_change")],
                    props=[t.prop(PHONE, "z_b")], door="", zones=["z_a", "z_b"])
    for z in graph["scene"]["geography"]["zones"]:
        z["reach"] = ["z_a", "z_b"]
    assert rules(graph, None) == ["NOT_REACHABLE"]


def test_a_stored_scene_is_read_with_the_room_it_was_verified_in():
    """Stored with a reach: read again without today's room. Stored without: adding a reach to the room changes nothing."""
    graph = take("z_bed", "z_nightstand", "lying")
    for at, holder in ((BEDSIDE, N), (PLAIN, None)):
        record = v2.scene_record(graph, walk(graph, at), base={"error": None})
        json.dumps(record)  # plain data: dicts and lists of text
        stored = copy.deepcopy(record["graph"])
        assert ("reach" in stored["stamp"]["reader"]["geo"]) is (at is BEDSIDE)
        states, _ = v2.walk_v2(stored)
        assert states[-1]["props"][PHONE]["holder"] == holder


def test_no_list_holds_a_list_so_it_can_be_stored():
    reach = v2.derive_room(room(nightstand=["z_bed", "z_window"]))["reach"]
    assert all(isinstance(v, list) and all(isinstance(x, str) for x in v) for v in reach.values())


def test_the_blocking_plan_reads_a_scene_with_reach():
    graph = take("z_bed", "z_nightstand", "lying")
    record = v2.scene_record(graph, walk(graph, BEDSIDE), base={"error": None})
    doc = {"direction": {"shots": [{"shot_id": "SH001", "scene_id": "S1", "primary_beat_ids": [], "acting": [], "asset_ids": []}]},
           "sceneGraphs": {"S1": record}, "assets": [], "directionDigest": "d", "sceneGraphDigest": "d"}
    plan = blocking.plan(doc, {"scenes": [{"scene_id": "S1", "location_ref": "L_ROOM", "beats": BEATS}]}, {"L_ROOM": BEDSIDE})
    assert plan["scenes"][0]["status"] == "ok"
    change = plan["scenes"][0]["shots"][0]["changes"][0]
    assert (change["verb"], change["applied"]) == ("pick_up", True)


def test_v1_is_untouched():
    graph = {"scene": take("z_bed", "z_desk")["scene"]}
    states, violations = sg.walk(graph)
    assert not [v for v in violations if "REACH" in v["code"]] and states[-1]["props"][PHONE]["holder"] == N

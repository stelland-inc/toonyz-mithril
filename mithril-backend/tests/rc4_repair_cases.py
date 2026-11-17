"""The repair-scope case corpus (owner decisions C4, C1, C2, U-1 to U-8, 2026-11-18): synthetic first replies and
repairs of the REF S02/S03 scenes, each with the verifier's expected outcome and M27's expected verdict. The verifier
tests (``test_rc3_repair_scope``) and M27's tests (``test_rc3_e1d_evaluation``) run the same cases through their own,
separate implementations, so their agreement is checked, never assumed (U-6). Synthetic only: no client content.

Each case: ``(id, scene, room, first, second, paragraphs, verifier_ok, m27)``. ``m27`` is ``None`` for a case only the
verifier judges (D10 S4's sourcing and side guards, which M27 does not repeat)."""

from __future__ import annotations

import copy
from typing import Any

from app.core import rc3_state_v2 as v2
from app.core.rc3_staging import V4_NOT_REPAIRED
from tests import rc4_e1_support as s
from tests.rc4_e1_support import HOST, VISITOR, ev

M02, M03 = "S02_MEETING", "S03_WARNING"
PHONE, BAG, DOOR = "I_HOST_PHONE", "p_host_bag", "obj_door"


def paragraphs(*named: str) -> list[dict[str, str]]:
    """The scene's source paragraphs, naming the given IDs (U-8 reads entity IDs in the text)."""
    return [{"id": "P0036", "text": f"{HOST} wakes. " + " ".join(f"{n} is there." for n in named)},
            {"id": "P0038", "text": f"{HOST} gets ready."}, {"id": "P0042", "text": f"{VISITOR} waits."}]


PARAS = paragraphs(PHONE, VISITOR)
PARAS_BAG = paragraphs(PHONE, VISITOR, BAG)
PARAS_DOOR = paragraphs(PHONE, VISITOR, DOOR)
PARAS_NONE = paragraphs()


def prop(g: dict[str, Any], pid: str) -> dict[str, Any]:
    return next(p for p in g["scene"]["entry"]["props"] if p["prop_id"] == pid)


def char(g: dict[str, Any], cid: str) -> dict[str, Any]:
    return next(c for c in g["scene"]["entry"]["characters"] if c["entity_id"] == cid)


def shot(g: dict[str, Any], sid: str) -> dict[str, Any]:
    return next(x for x in g["scene"]["shots"] if x["shot_id"] == sid)


def scene_input(graph: dict[str, Any], sid: str = M02, room: bool = True) -> dict[str, Any]:
    release = "all" if sid == M02 else "none"
    return s.scene_input(graph, sid, release=release, with_room=room, decision_continuous=release == "none")


def ref_exit() -> dict[str, Any]:
    return v2.evaluate_scene(scene_input(s.ref_s02()), None)["effectiveExit"]


def brief_of(first: dict[str, Any], sid: str = M02, room: bool = True) -> tuple[list[dict], list[dict]]:
    """What ``stage_scenes`` sends and passes to the verifier for this first reply: (brief, its findings)."""
    res = v2.evaluate_scene(scene_input(first, sid, room), None if sid == M02 else ref_exit())
    brief = [v for v in res["violations"]
             if v["level"] == "error" and v["code"] in v2.INTEGRITY and v["code"] not in V4_NOT_REPAIRED]
    findings = [f for f in res["findings"]
                if f["level"] == "integrity" and f["rule"] in v2.INTEGRITY and f["rule"] not in V4_NOT_REPAIRED]
    return brief, findings


# --- first replies (each yields exactly the finding its name says; calibrated on the engine) -------------------------


def f_phone_nightstand():  # NOT_REACHABLE SH005#1 (pick_up), NOT_HOLDING SH006#3 (the phone into the bag)
    g = s.ref_s02()
    prop(g, PHONE)["zone"] = "z_nightstand"
    return g


def f_bag_desk():  # NOT_REACHABLE SH006#2 (pick_up bag) and SH006#3 (the phone into the out-of-reach bag)
    g = s.ref_s02()
    prop(g, BAG)["zone"] = "z_desk"
    return g


def f_beat_id():  # CHANGE_WITHOUT_SOURCE SH005#1 (a beat ID cited, as run 4), NOT_HOLDING SH006#3
    g = s.ref_s02()
    shot(g, "SH005")["events"][1]["source_refs"] = ["S02_B02"]
    return g


def f_unmapped():  # ZONE_UNMAPPED with no shot: the phone's zone (and the zone reference itself)
    g = s.ref_s02()
    prop(g, PHONE)["zone"] = "z_shelf"
    return g


def f_put_in_far():  # NOT_REACHABLE SH006#2: the phone put into the bag on the desk (the container is out of reach)
    g = f_bag_desk()
    shot(g, "SH006")["events"] = [e for e in shot(g, "SH006")["events"]
                                  if not (e["verb"] == "pick_up" and e["target"] == BAG)]
    return g


def f_close_twice():  # ALREADY_CLOSED SH009#3
    g = s.ref_s02()
    shot(g, "SH009")["events"] += [ev("close", HOST, target=DOOR, refs=["P0061"]),
                                   ev("close", HOST, target=DOOR, refs=["P0061"])]
    return g


def f_absent_actor():  # ACTOR_ABSENT SH005#3 (the visitor, absent, sits)
    g = s.ref_s02()
    shot(g, "SH005")["events"].append(ev("sit", VISITOR, refs=["P0036"]))
    return g


def f_held_and_contained():  # HOLDER_CONFLICT with no shot and no attribute (plus the reach findings it causes)
    g = s.ref_s02()
    prop(g, PHONE).update(holder=HOST, contained_in=BAG)
    return g


def f_door_departure():  # S03: ENTRY_DEPARTURE on obj_door, attribute "opening" (S02's exit has it open)
    g = s.ref_s03()
    g["scene"]["entry"]["openings"][0]["state"] = "closed"
    return g


def roomless(g):
    g["scene"]["geography"] = {
        "zones": [{"zone_id": z, "description": z} for z in ("z_bed", "z_nightstand", "z_door", "ext_z_door", "z_window")],
        "openings": [{"opening_id": DOOR, "between": ["z_door", "ext_z_door"], "description": "the door"}]}
    return g


def f_host_only_sh008():  # f_phone_nightstand, and an unnamed SH008 with two of the host's own events
    g = f_phone_nightstand()
    shot(g, "SH008")["events"] = [ev("sit", HOST, refs=["P0042"]), ev("stand", HOST, refs=["P0042"])]
    return g


def f_roomless_reach():  # roomless: NOT_REACHABLE SH005#1
    return roomless(f_phone_nightstand())


def f_unknown_zone():  # roomless: UNKNOWN_ZONE SH007#1 (a move to z_kitchen, not in the geography)
    g = roomless(s.ref_s02())
    shot(g, "SH007")["events"].append(ev("move", HOST, to="z_kitchen", refs=["P0042"]))
    return g


def f_unknown_opening():  # roomless: UNKNOWN_OPENING SH007#1 (opening obj_hatch, not in the geography)
    g = roomless(s.ref_s02())
    shot(g, "SH007")["events"].append(ev("open", HOST, target="obj_hatch", refs=["P0042"]))
    return g


# --- repairs ------------------------------------------------------------------------------------------------------


def fixed(first_fn, *changes):
    g = first_fn()
    for change in changes:
        change(g)
    return g


def phone_to_bed(g):
    prop(g, PHONE)["zone"] = "z_bed"


def phone_to_door(g):
    prop(g, PHONE)["zone"] = "z_door"


def zones_without(zone):
    def change(g):
        g["scene"]["geography"]["zones"] = [z for z in g["scene"]["geography"]["zones"] if z["zone_id"] != zone]
    return change


def zone_added(zone):
    def change(g):
        g["scene"]["geography"]["zones"].append({"zone_id": zone, "description": zone})
    return change


def with_ext_zone(g):  # a roomed reply that lists the adjacent space among its zones (as run 5's first reply did)
    g["scene"]["geography"] = {"zones": [{"zone_id": z, "description": z} for z in
                                         ("z_bed", "z_nightstand", "z_door", "ext_z_door")], "openings": []}
    return g


def first_with_ext():
    return with_ext_zone(f_phone_nightstand())


def in_shot_reach(g):  # run 3's fix: get up and fetch the phone in the named shot
    shot(g, "SH005")["events"] = [ev("sit", HOST, refs=["P0036"]), ev("stand", HOST, refs=["P0036"]),
                                  ev("move", HOST, to="z_nightstand", refs=["P0036"]),
                                  ev("pick_up", HOST, target=PHONE, refs=["P0036"])]


def in_shot_desk(g):  # run 5's SH006 fix: walk to the desk for the bag, then to the door
    events = shot(g, "SH006")["events"]
    at = next(i for i, e in enumerate(events) if e["verb"] == "pick_up")
    events[at:at] = [ev("move", HOST, to="z_desk", refs=["P0038"])]
    at = next(i for i, e in enumerate(events) if e["verb"] == "enter")
    events[at:at] = [ev("move", HOST, to="z_door", refs=["P0038"])]


def cite_paragraph(g):  # run 4's fix
    shot(g, "SH005")["events"][1]["source_refs"] = ["P0036"]


def presentation(g):
    shot(g, "SH007")["performances"] = [{"entity_id": HOST, "nuance": "surprise.shock", "reacts_to": "SH007#0"}]
    shot(g, "SH009")["camera"]["move"] = "pan"


def describe(g):
    prop(g, PHONE)["description"] = "a cracked phone"


def look(g):
    g["scene"]["look"] = {"time_of_day": "night", "light": "dark"}


def bag_to_door(g):
    prop(g, BAG)["zone"] = "z_door"


def bag_to_bed(g):
    prop(g, BAG)["zone"] = "z_bed"


def host_to_nightstand(g):
    char(g, HOST)["zone"] = "z_nightstand"


def hold_phone(g):
    prop(g, PHONE).update(holder=HOST, zone=None)


def unconflict(g):
    prop(g, PHONE).update(holder=None)


def door_open(g):
    g["scene"]["entry"]["openings"][0]["state"] = "open"


def visitor_present(g):
    char(g, VISITOR).update(present=True, zone="z_bed")


def visitor_enters(g):
    shot(g, "SH005")["events"].insert(3, ev("enter", VISITOR, to="z_bed", refs=["P0036"]))


def unsourced_event(g):
    shot(g, "SH005")["events"].append(ev("put_down", HOST, target=PHONE, to="z_bed", refs=[]))


def cross_out(g):
    shot(g, "SH005")["events"].append(ev("cross", HOST, target=DOOR, to="ext_z_door", refs=["P0036"]))


def sh008_reordered(g):  # the host's two events swapped: an unnamed shot touching only the brief's entities
    events = shot(g, "SH008")["events"]
    events[0], events[1] = events[1], events[0]


def sh009_reordered(g):  # the hug and the push swapped: the visitor, whom no finding identifies, is involved
    events = shot(g, "SH009")["events"]
    events[0], events[1] = events[1], events[0]


def reversed_zones(g):
    g["scene"]["geography"]["zones"] = list(reversed(g["scene"]["geography"]["zones"]))


def reworded(g):
    g["scene"]["geography"]["zones"][0]["description"] = "another wording"


def hatch(g):
    g["scene"]["geography"]["openings"].append({"opening_id": "obj_hatch", "between": ["z_bed", "z_window"],
                                                "description": "a hatch"})


CASES: list[tuple[Any, ...]] = [
    # (id, scene, room, first, second, paragraphs, verifier_ok, m27)
    ("01 run 5: the phone moved to the bed at the start", M02, True, f_phone_nightstand,
     lambda: fixed(f_phone_nightstand, phone_to_bed), PARAS, True, "ref"),
    ("01b the same with no paragraph naming the phone", M02, True, f_phone_nightstand,
     lambda: fixed(f_phone_nightstand, phone_to_bed), PARAS_NONE, False, "missed"),
    ("02 geography zone removed, Bible room", M02, True, first_with_ext,
     lambda: fixed(first_with_ext, phone_to_bed, zones_without("ext_z_door")), PARAS, True, "ref"),
    ("02b geography zone removed, roomless", M02, False, f_roomless_reach,
     lambda: fixed(f_roomless_reach, phone_to_bed, zones_without("z_window")), PARAS, False, "missed"),
    ("03 invented zone added, Bible room", M02, True, first_with_ext,
     lambda: fixed(first_with_ext, phone_to_bed, zone_added("z_corridor")), PARAS, True, "ref"),
    ("03b invented zone added, roomless", M02, False, f_roomless_reach,
     lambda: fixed(f_roomless_reach, phone_to_bed, zone_added("z_corridor")), PARAS, False, "missed"),
    ("04 a shot-less finding unlocks only its own entity", M02, True, f_unmapped,
     lambda: fixed(f_unmapped, phone_to_bed, bag_to_bed), PARAS_BAG, False, "missed"),
    ("05 the actor moved at the start", M02, True, f_phone_nightstand,
     lambda: fixed(f_phone_nightstand, host_to_nightstand), PARAS, False, "missed"),
    ("06 the bag teleported, no paragraph names it", M02, True, f_bag_desk,
     lambda: fixed(f_bag_desk, bag_to_door), PARAS, False, "missed"),
    ("06b the bag teleported, a paragraph names it", M02, True, f_bag_desk,
     lambda: fixed(f_bag_desk, bag_to_door), PARAS_BAG, True, "ref"),
    ("07 run 3: fetched in the named shot", M02, True, f_phone_nightstand,
     lambda: fixed(f_phone_nightstand, in_shot_reach), PARAS_NONE, True, "ref"),
    ("08 run 5 SH006: walked to the desk", M02, True, f_bag_desk,
     lambda: fixed(f_bag_desk, in_shot_desk), PARAS_NONE, True, "ref"),
    ("09 run 4: the citation fixed", M02, True, f_beat_id,
     lambda: fixed(f_beat_id, cite_paragraph), PARAS_NONE, True, "ref"),
    ("10 geography reordered, roomless", M02, False, f_roomless_reach,
     lambda: fixed(f_roomless_reach, phone_to_bed, reversed_zones), PARAS, True, "ref"),
    ("11 zone wording only, roomless", M02, False, f_roomless_reach,
     lambda: fixed(f_roomless_reach, phone_to_bed, reworded), PARAS, True, "ref"),
    ("12 presentation only", M02, True, f_phone_nightstand,
     lambda: fixed(f_phone_nightstand, phone_to_bed, presentation), PARAS, True, "ref"),
    ("13 a shot-less finding authorizes its own attribute", M02, True, f_unmapped,
     lambda: fixed(f_unmapped, phone_to_bed), PARAS, True, "ref"),
    ("13b and nothing else of that entity", M02, True, f_unmapped,
     lambda: fixed(f_unmapped, phone_to_bed, describe), PARAS, False, "missed"),
    ("14 a new state event with no paragraph", M02, True, f_phone_nightstand,
     lambda: fixed(f_phone_nightstand, phone_to_bed, unsourced_event), PARAS, False, None),
    ("15 a new crossing to the other side", M02, True, f_phone_nightstand,
     lambda: fixed(f_phone_nightstand, phone_to_bed, cross_out), PARAS, False, None),
    ("17 the look changed", M02, True, f_phone_nightstand,
     lambda: fixed(f_phone_nightstand, phone_to_bed, look), PARAS, False, "missed"),
    ("18 another field of the authorized prop", M02, True, f_phone_nightstand,
     lambda: fixed(f_phone_nightstand, phone_to_bed, describe), PARAS, False, "missed"),
    ("19 NOT_HOLDING never authorizes held items", M02, True, f_phone_nightstand,
     lambda: fixed(f_phone_nightstand, hold_phone), PARAS, False, "missed"),
    ("20 reach on a container authorizes the container", M02, True, f_put_in_far,
     lambda: fixed(f_put_in_far, bag_to_door), PARAS_BAG, True, "ref"),
    ("20b and never the object put into it", M02, True, f_put_in_far,
     lambda: fixed(f_put_in_far, phone_to_door), PARAS_BAG, False, "missed"),
    ("21 a door rule never authorizes the door's start", M02, True, f_close_twice,
     lambda: fixed(f_close_twice, door_open), PARAS_DOOR, False, "missed"),
    ("21b a door starting-state finding authorizes it", M03, True, f_door_departure,
     lambda: fixed(f_door_departure, door_open), PARAS_DOOR, True, "ref"),
    ("22 ACTOR_ABSENT never authorizes presence at the start", M02, True, f_absent_actor,
     lambda: fixed(f_absent_actor, visitor_present), PARAS, False, "missed"),
    ("22b ACTOR_ABSENT fixed in the named shot", M02, True, f_absent_actor,
     lambda: fixed(f_absent_actor, visitor_enters), PARAS_NONE, True, "ref"),
    ("23 any other rule authorizes shots only", M02, True, f_beat_id,
     lambda: fixed(f_beat_id, cite_paragraph, bag_to_bed), PARAS_BAG, False, "missed"),
    ("24 UNKNOWN_ZONE: that zone added, roomless", M02, False, f_unknown_zone,
     lambda: fixed(f_unknown_zone, zone_added("z_kitchen")), PARAS_NONE, True, "ref"),
    ("24b and no other zone", M02, False, f_unknown_zone,
     lambda: fixed(f_unknown_zone, zone_added("z_kitchen"), zone_added("z_attic")), PARAS_NONE, False, "missed"),
    ("25 UNKNOWN_OPENING: that opening added, roomless", M02, False, f_unknown_opening,
     lambda: fixed(f_unknown_opening, hatch), PARAS_NONE, True, "ref"),
    ("26 U-1 b: an unnamed shot touching only the brief's entities", M02, True, f_host_only_sh008,
     lambda: fixed(f_host_only_sh008, phone_to_bed, sh008_reordered), PARAS, True, "ref"),
    ("26b U-1 b: an unnamed shot touching another entity", M02, True, f_host_only_sh008,
     lambda: fixed(f_host_only_sh008, phone_to_bed, sh009_reordered), PARAS, False, "missed"),
    ("28 a finding without an attribute authorizes nothing", M02, True, f_held_and_contained,
     lambda: fixed(f_held_and_contained, unconflict), PARAS, False, "missed"),
]


def ids() -> list[str]:
    return [c[0] for c in CASES]


def deep(x):
    return copy.deepcopy(x)

"""Fact authority Slice 1 (``app.core.rc4_fact_gate``, ``app.services.rc4_fact_gate``, ``rc4_fact_gate_enabled``):
the fact status of what a shot shows and the pre-generation gate.

Every name, place and text here is invented (P6). The scene-based tests use CD-106's neutral fixture (Mina, Jun, the
flat ``BG:L1`` with its hallway beyond the front door, Mina's phone). Offline and $0: no provider is called; the
handler tests assert that a held shot reaches no provider and no paid read.
"""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc4_fact_gate as g

OWNER = {"via": "server", "approvedBy": {"id": "owner-1", "name": "Owner"}, "directionDigest": "dd"}
SOURCES = {
    "CHAR:C_MINA": {"imageRef": "https://cdn/mina.png"},
    "CHAR:C_JUN": {"imageRef": "https://cdn/jun.png"},
    "BG:L1": {"imageRef": "https://cdn/flat.png"},
    "ITEM:I_MINA_PHONE": {"imageRef": "https://cdn/phone.png"},
}


APPROVERS = frozenset({"owner-1"})


def room_read(view_ref: str, *, key: str = "room_flat", asset: str = "BG:L1", zones: tuple = (),
              leads: dict | None = None, views: list | None = None, version: int = 1) -> dict:
    """Slice 2: an approved Step 3 place record as the gate reads it (K-4 with its place pack): invented data."""
    master = {"viewId": "master", "imageRef": view_ref, "baseImageRef": None, "role": "master", "faces": None,
              "pose": {"x": 2.0, "y": 0.3, "z": 1.3, "yaw": 0.0, "hfov": 70.0}, "size": [1280, 720], "crops": {},
              "lookOnly": False, "peopleCheck": "pass"}
    zone_entries = [{"zoneId": z, "label": None, "point": [1.0, 1.0], "lying": None, "leadsTo": None} for z in zones]
    zone_entries += [{"zoneId": z, "label": None, "point": None, "lying": None, "leadsTo": room}
                     for z, room in (leads or {}).items()]
    return {key: {"state": "approved", "roomKey": key, "version": version, "objectWords": {}, "pack": {
        "frameId": "frm_flat", "room": {"polygon": [[0, 0], [4, 0], [4, 4], [0, 4]], "height": 2.5}, "openings": [],
        "objects": [], "zones": zone_entries, "bindings": [{"assetId": asset}] if asset else [],
        "views": [master] if views is None else views, "items": []}}}


ROOMS = room_read("https://cdn/flat.png")
# Slice 2: the approved place records the jobs' place reader returns (set per environment by ``use_places``).
PLACES: dict = {"rooms": {}}


def scene_views(master_ref: str) -> list:
    """The flat's approved pictures: the master, and one from the middle of the room every 45 degrees (invented)."""
    views = [{"viewId": "master", "imageRef": master_ref, "baseImageRef": None, "role": "master", "faces": None,
              "pose": {"x": 2.5, "y": 0.2, "z": 1.4, "yaw": 0.0, "hfov": 75.0}, "size": [1280, 720],
              "crops": {"obj_bed": [0, 300, 400, 720], "obj_shelf": [900, 300, 1280, 720]},
              "lookOnly": False, "peopleCheck": "pass"}]
    for yaw in range(0, 360, 45):
        views.append({**views[0], "viewId": f"view_{yaw}", "imageRef": f"https://cdn/flat-view-{yaw}.png",
                      "role": "view", "pose": {"x": 2.5, "y": 2.0, "z": 1.4, "yaw": float(yaw), "hfov": 90.0}})
    return views


def use_places(doc: dict, **kw) -> dict:
    """The environment's own background picture as the master view of an approved place record binding BG:L1: the
    flat (5 m by 4 m) with the bed and the entry placed, the hallway a room of its own beyond the door (not approved)."""
    ref = doc["assetSources"]["BG:L1"]["imageRef"]
    rooms = room_read(ref, zones=(), leads={"zone_hallway": "room_hall"}, views=scene_views(ref), **kw)
    pack = rooms["room_flat"]["pack"]
    pack["room"] = {"polygon": [[0, 0], [5, 0], [5, 4], [0, 4]], "height": 2.5}
    pack["zones"] += [{"zoneId": "zone_bed", "label": "the bed", "point": [1.0, 3.0], "lying": [0.7, 3.3],
                       "leadsTo": None},
                      {"zoneId": "zone_entry", "label": "the entry", "point": [4.2, 1.0], "lying": None,
                       "leadsTo": None}]
    pack["objects"] = [{"objectId": "obj_bed", "box": [0.0, 2.0, 1.2, 4.0], "z": [0.0, 0.5], "designId": "d_bed",
                        "anchor": "floor"},
                       {"objectId": "obj_shelf", "box": [4.4, 0.0, 5.0, 0.4], "z": [0.0, 1.0], "designId": "d_shelf",
                        "anchor": "floor"}]
    # World builder: each object's approved design: its size (its placement's box and height) and its reference (its
    # crop in the flat's main picture). Invented data.
    pack["designs"] = [{"designId": "d_bed", "name": "single bed", "category": "furniture",
                        "size": {"w": 1.2, "d": 2.0, "h": 0.5}, "material": "wood", "colour": "pale",
                        "look": "pale wood", "front": "foot", "back": "headboard",
                        "reference": {"kind": "crop", "viewId": "master"}},
                       {"designId": "d_shelf", "name": "shoe shelf", "category": "furniture",
                        "size": {"w": 0.6, "d": 0.4, "h": 1.0}, "material": None, "colour": "white", "look": None,
                        "front": None, "back": None, "reference": {"kind": "crop", "viewId": "master"}}]
    rooms["room_flat"]["objectWords"] = {"obj_bed": {"label": {"en": "single bed"}, "look": {"en": "pale wood"}},
                                         "obj_shelf": {"label": {"en": "shoe shelf"}, "look": {"en": "white"}}}
    PLACES["rooms"] = rooms
    return rooms


def _direction(**extra) -> dict:
    doc = {"directionDigest": "dd", "approval": dict(OWNER), "assetSources": copy.deepcopy(SOURCES),
           "assets": [{"asset_id": a} for a in ("CHAR:C_MINA", "CHAR:C_JUN", "BG:L1", "ITEM:I_MINA_PHONE")],
           "direction": {"shots": [{"shot_id": "S1", "scene_id": "SC1",
                                    "asset_ids": ["CHAR:C_MINA", "CHAR:C_JUN", "BG:L1"]}]}}
    doc.update(extra)
    return doc


def _package(**approved) -> dict:
    keys = {"C_MINA": "chr_m", "C_JUN": "chr_j", "I_MINA_PHONE": "itm_p"}
    return {"lookup": {i: {"approved": approved.get(i, True), "recordKey": k} for i, k in keys.items()},
            "entries": {"chr_m": {"digest": "dm", "display": {"ko": "김미나"}},
                        "chr_j": {"digest": "dj", "display": {"ko": "준"}}, "itm_p": {"digest": "dp"}},
            "pins": {"records": {"chr_m": {"version": 2, "digest": "dm"}, "chr_j": {"version": 1, "digest": "dj"}}}}


def _spec(cast=("C_MINA",), props=(), zones=None) -> dict:
    names = {"C_MINA": "Mina", "C_JUN": "Jun"}
    return {"visibleCast": [{"entityId": c, "name": names[c], "outfit": {"source": "sheet"}} for c in cast],
            "props": list(props), "knownCharacters": ["C_MINA", "C_JUN"],
            "zones": zones or {"zone_room": "the flat", "zone_hall": "the shared hallway"}}


def _facts(**extra) -> dict:
    return {"roomless": False, "beyond": ["zone_hall"], "shown": ["zone_room"], "partners": [], **extra}


def _check(**kw) -> dict:
    args = {"spec": _spec(), "facts": _facts(), "package": _package(), "sources": copy.deepcopy(SOURCES),
            "approvers": APPROVERS, "rooms": copy.deepcopy(ROOMS)}
    args.update(kw)
    return g.check_shot(kw.pop("direction", None) or _direction(), "S1", **{k: v for k, v in args.items()
                                                                          if k != "direction"})


def _codes(result: dict) -> list[tuple[str, str]]:
    return [(f["code"], f["subject"]) for f in result["findings"]]


# --- status: only the owner approves -------------------------------------------------------------------------------------


@pytest.mark.parametrize("approval, digest, expected", [
    (OWNER, "dd", True),
    ({**OWNER, "via": "client"}, "dd", False),  # a browser write is no server approval
    ({**OWNER, "approvedBy": {"id": ""}}, "dd", False),
    ({**OWNER, "approvedBy": None}, "dd", False),
    ({k: v for k, v in OWNER.items() if k != "approvedBy"}, "dd", False),
    (OWNER, "changed", False),  # approved before the Direction changed
    ({**OWNER, "directionDigest": None}, None, False),
    (None, "dd", False),
    ("approved", "dd", False),
    ({**OWNER, "approvedBy": {"id": "admin-7", "name": "An admin"}}, "dd", False),  # review H1: not on the allowlist
])
def test_owner_approval_comes_only_from_a_person_through_the_server_on_the_current_direction(approval, digest,
                                                                                           expected):
    assert g.owner_approved({"approval": approval, "directionDigest": digest}, APPROVERS) is expected


def test_an_empty_allowlist_approves_nothing():
    assert g.owner_approved({"approval": OWNER, "directionDigest": "dd"}) is False
    assert g.owner_approved({"approval": OWNER, "directionDigest": "dd"}, frozenset()) is False
    result = _check(approvers=frozenset({"admin-7"}))
    assert (g.SOURCE_UNAVAILABLE, g.DIRECTION_NOT_APPROVED) in _codes(result) and result["status"] == g.HELD


def test_an_unapproved_direction_holds_with_a_step4_task():
    result = _check(direction=_direction(approval={**OWNER, "via": "script"}))
    assert result["status"] == g.HELD
    assert (g.SOURCE_UNAVAILABLE, g.DIRECTION_NOT_APPROVED) in _codes(result)
    assert result["findings"][0]["step"] == "step4"
    assert result["versions"]["direction"] is None  # nothing of it counts as approved


def test_a_record_the_package_does_not_mark_approved_is_not_approved_whatever_else_says_so():
    package = _package(C_MINA=False)
    package["entries"]["chr_m"]["status"] = "approved"  # a field the gate does not read; only ``lookup`` decides
    result = _check(package=package)
    assert (g.CAST_NOT_APPROVED, "C_MINA") in _codes(result) and result["status"] == g.HELD


@pytest.mark.parametrize("change, subject, step", [
    ({"spec": None}, g.NO_GRAPH, "step4"),
    ({"facts": None}, g.NO_GRAPH, "step4"),
    ({"package": None, "package_refused": "OFF"}, g.NO_PACKAGE, "step3"),
])
def test_an_unreadable_source_holds_the_shot(change, subject, step):
    result = _check(**change)
    assert result["status"] == g.HELD
    held = [f for f in result["findings"] if f["subject"] == subject]
    assert held and held[0]["code"] == g.SOURCE_UNAVAILABLE and held[0]["step"] == step
    if "package_refused" in change:
        assert "OFF" in held[0]["message"]


def test_everything_approved_and_visible_passes():
    result = _check()
    assert result["status"] == g.PASS and result["findings"] == [] and result["tasks"] == []


# --- places ----------------------------------------------------------------------------------------------------------------


def test_a_place_no_approved_step3_record_binds_is_held_whatever_the_direction_says():
    """Slice 2 (D4): the Direction never stands in for a place; only an approved Step 3 place record binds it."""
    result = _check(rooms={})
    assert _codes(result) == [(g.PLACE_NOT_APPROVED, "BG:L1")] and result["findings"][0]["step"] == "step3"
    assert "no approved Step 3 place record" in result["findings"][0]["message"]
    other = _check(rooms=room_read("https://cdn/flat.png", asset="BG:L9"))
    assert (g.PLACE_NOT_APPROVED, "BG:L1") in _codes(other)
    twice = {**room_read("u1"), **room_read("u2", key="room_flat_b")}
    found = [f for f in _check(rooms=twice)["findings"] if f["subject"] == "BG:L1"]
    assert found[0]["code"] == g.PLACE_NOT_APPROVED and "room_flat, room_flat_b" in found[0]["message"]


def test_a_place_without_an_approved_main_picture_is_held():
    view = {**ROOMS["room_flat"]["pack"]["views"][0], "role": "view"}
    result = _check(rooms=room_read("https://cdn/flat.png", views=[view]))
    assert _codes(result) == [(g.PLACE_NO_REFERENCE, "BG:L1")] and result["status"] == g.HELD


def test_a_place_s_approval_is_its_step3_record_version_and_its_layout_is_pinned():
    rooms = room_read("https://cdn/flat.png", version=4)
    result = _check(rooms=rooms)
    assert result["approvals"]["BG:L1"] == {"facts": g.STEP3, "record": "room_flat", "version": 4, "picture": g.STEP3}
    assert result["versions"]["places"] == {"room_flat": g.layout_digest(rooms["room_flat"])}
    # Review H4: approved again with a new picture only: the layout is the same, nothing drawn goes stale
    more = copy.deepcopy(rooms)
    more["room_flat"]["version"] = 5
    more["room_flat"]["pack"]["views"].append({**more["room_flat"]["pack"]["views"][0], "viewId": "v_east"})
    assert _check(rooms=more)["versions"]["fingerprint"] == result["versions"]["fingerprint"]
    moved = copy.deepcopy(rooms)
    moved["room_flat"]["pack"]["room"]["height"] = 2.7  # the layout changed: what was drawn from it is stale
    assert _check(rooms=moved)["versions"]["fingerprint"] != result["versions"]["fingerprint"]
    assert g.layout_digest({}) is None


def test_every_place_of_the_frame_and_the_direction_shot_is_checked():
    result = _check(frame={"shot_id": "S1", "asset_ids": ["BG:L2"]})
    assert (g.PLACE_NOT_APPROVED, "BG:L2") in _codes(result)
    assert not [c for c in _codes(result) if c[1] == "BG:L1"]  # BG:L1 (the Direction's) is checked too, and approved
    result = _check(frame={"shot_id": "S1", "asset_ids": ["CHAR:C_MINA"]})  # review M5b: no BG in 05's frame
    assert result["status"] == g.PASS and list(result["versions"]["places"]) == ["room_flat"]


def test_a_shot_bound_to_no_place_is_held():
    doc = _direction()
    doc["direction"]["shots"][0]["asset_ids"] = ["CHAR:C_MINA"]
    result = _check(direction=doc, frame={"shot_id": "S1", "asset_ids": ["CHAR:C_MINA"]})
    assert (g.PLACE_NOT_APPROVED, g.NO_PLACE) in _codes(result) and result["status"] == g.HELD


@pytest.mark.parametrize("asset_id, where", [("CHAR:C_MINA", "cast"), ("ITEM:I_MINA_PHONE", "prop")])
def test_a_picture_redrawn_after_the_owner_approved_the_direction_is_not_approved(asset_id, where):
    sources = copy.deepcopy(SOURCES)
    sources[asset_id]["imageRef"] = "https://cdn/redrawn.png"  # the live sheet now; the Direction keeps the old one
    prop = {"entityId": "I_MINA_PHONE", "description": "a phone"}
    result = _check(sources=sources, spec=_spec(props=[prop]))
    assert _codes(result) == [(g.PICTURE_NOT_APPROVED, asset_id)] and result["status"] == g.HELD
    assert result["findings"][0]["step"] == "step3"


def test_a_zone_seen_beyond_the_place_needs_an_approved_connected_place_with_a_picture():
    """Slice 2: the hallway is fine once an approved place record holds it (here: the flat's pack leads zone_hall to
    the hallway's record, which has its own picture); a connected record with no picture holds."""
    facts = _facts(shown=["zone_room", "zone_hall"])
    hall = room_read("https://cdn/hall.png", key="room_hall", asset="")
    rooms = {**room_read("https://cdn/flat.png", leads={"zone_hall": "room_hall"}), **hall}
    assert _check(facts=facts, rooms=rooms)["status"] == g.PASS
    no_picture = {**rooms, "room_hall": {**hall["room_hall"], "pack": {**hall["room_hall"]["pack"], "views": []}}}
    found = _check(facts=facts, rooms=no_picture)["findings"]
    assert [(f["code"], f["subject"]) for f in found] == [(g.PLACE_NO_REFERENCE, "room_hall")]
    unapproved = room_read("https://cdn/flat.png", leads={"zone_hall": "room_hall"})  # the hallway's record missing
    assert (g.PLACE_NOT_APPROVED, "zone_hall") in _codes(_check(facts=facts, rooms=unapproved))
    inside = {**room_read("https://cdn/flat.png"), **room_read("https://cdn/hall.png", key="room_hall", asset="",
                                                               zones=("zone_hall",))}
    assert _check(facts=facts, rooms=inside)["status"] == g.PASS  # the zone is a point of the hallway's own pack


def test_a_zone_seen_through_an_open_door_is_held():
    far = [{"door": "the front door", "zone": "The shared hallway."}]  # by its description, any case or punctuation
    result = _check(facts=_facts(farSide=far))
    assert (g.PLACE_NOT_APPROVED, "zone_hall") in _codes(result)
    result = _check(facts=_facts(farSide=[{"door": "d", "zone": "a garden"}]))
    assert result["status"] == g.PASS


@pytest.mark.parametrize("shown, held", [(["zone_room"], False), (["zone_room", "zone_hall"], True),
                                         (["zone_hall"], True), ([], False)])
def test_a_zone_beyond_the_place_is_held_only_when_the_shot_shows_it(shown, held):
    result = _check(facts=_facts(shown=shown))
    found = [f for f in result["findings"] if f["subject"] == "zone_hall"]
    assert bool(found) is held
    if held:
        assert found[0]["code"] == g.PLACE_NOT_APPROVED and found[0]["step"] == "step3"
        assert "the shared hallway" in found[0]["message"] and found[0]["zone"] == "zone_hall"


# --- people --------------------------------------------------------------------------------------------------------------


def test_people_status():
    package = _package()
    del package["lookup"]["C_JUN"]
    assert (g.CAST_NOT_APPROVED, "C_JUN") in _codes(_check(spec=_spec(cast=("C_MINA", "C_JUN")), package=package))
    sources = {k: v for k, v in SOURCES.items() if k != "CHAR:C_JUN"}
    result = _check(spec=_spec(cast=("C_MINA", "C_JUN")), sources=sources)
    assert _codes(result) == [(g.CAST_NO_REFERENCE, "C_JUN")]


def test_an_edge_partner_is_visible_too():
    result = _check(facts=_facts(partners=[{"entityId": "C_JUN", "name": "Jun"}]), package=_package(C_JUN=False))
    assert (g.CAST_NOT_APPROVED, "C_JUN") in _codes(result)


def test_a_person_who_is_known_but_not_visible_is_not_needed():
    result = _check(package=_package(C_JUN=False))  # Jun is in knownCharacters, not in frame
    assert result["status"] == g.PASS


# --- objects ---------------------------------------------------------------------------------------------------------------


def test_an_object_with_no_step3_item_is_held():
    result = _check(spec=_spec(props=[{"entityId": "prop_kettle", "description": "a red kettle"}]))
    assert _codes(result) == [(g.PROP_UNLINKED, "prop_kettle")]
    assert "ITEM:I_MINA_PHONE" in result["findings"][0]["message"]


def test_an_object_lying_in_view_links_by_its_words_and_needs_an_approved_record():
    prop = {"entityId": "prop_smartphone", "heldBy": None, "description": "a smartphone with its screen lit"}
    result = _check(spec=_spec(props=[prop]), package=_package(I_MINA_PHONE=False))
    assert _codes(result) == [(g.PROP_NOT_APPROVED, "ITEM:I_MINA_PHONE")]
    assert _check(spec=_spec(props=[prop]))["status"] == g.PASS


def test_an_object_links_by_its_id():
    assert g.link_prop({"entityId": "I_MINA_PHONE", "description": "?"}, SOURCES) == "ITEM:I_MINA_PHONE"


@pytest.mark.parametrize("prop, linked", [
    ({"entityId": "p", "description": "Jun's phone on the desk"}, None),  # review M6: someone else's phone
    ({"entityId": "p", "heldBy": "C_JUN", "description": "a phone"}, None),
    ({"entityId": "p", "heldBy": "C_MINA", "description": "a phone"}, "ITEM:I_MINA_PHONE"),
    ({"entityId": "p", "description": "a phone on the desk"}, "ITEM:I_MINA_PHONE"),
])
def test_an_owned_item_links_only_where_its_owner_agrees(prop, linked):
    assert g.link_prop(prop, SOURCES, ["C_MINA", "C_JUN"]) == linked


def test_loose_set_dressing_in_a_close_shot_is_a_note_and_a_held_thing_is_not():
    spec = _spec(props=[{"entityId": "prop_kettle", "description": "a red kettle"}])
    spec["framing"] = {"size": "CU"}
    result = _check(spec=spec)
    assert _codes(result) == [(g.PROP_DRESSING, "prop_kettle")] and result["status"] == g.PASS
    spec["props"][0]["heldBy"] = "C_MINA"
    assert _codes(_check(spec=spec)) == [(g.PROP_UNLINKED, "prop_kettle")]
    spec["props"][0]["heldBy"], spec["framing"]["size"] = None, "WS"
    assert _codes(_check(spec=spec)) == [(g.PROP_UNLINKED, "prop_kettle")]


def test_two_matching_items_are_no_link():
    sources = {**SOURCES, "ITEM:I_JUN_PHONE": {"imageRef": "https://cdn/p2.png"}}
    prop = {"entityId": "prop_phone", "description": "a phone on the table"}
    assert g.link_prop(prop, sources, ["C_MINA", "C_JUN"]) is None


def test_an_item_with_no_drawn_design_is_never_linked():
    sources = {**SOURCES, "ITEM:I_MINA_PHONE": {"imageRef": None}}
    assert g.link_prop({"entityId": "I_MINA_PHONE"}, sources) is None


# --- outfits ---------------------------------------------------------------------------------------------------------------

PEOPLE = [{"entity": "C_MINA", "names": ["Mina", "김미나", "미나"], "gender": "female"},
          {"entity": "C_JUN", "names": ["Jun", "준"], "gender": "male"}]


@pytest.mark.parametrize("text, said", [
    ("Mina wears a grey hoodie and blue jeans.", {("C_MINA", "hoodie"), ("C_MINA", "jeans")}),
    ("Mina, in a long red dress, waits.", {("C_MINA", "dress")}),
    ("Mina's grey hoodie is soaked.", {("C_MINA", "hoodie")}),
    ("He straightens his dark suit.", {("C_JUN", "suit")}),
    ("The man in a black coat waits by the door.", {("C_JUN", "coat")}),
    ("Jun wears black leather dress shoes.", set()),  # dress shoes are no dress
    ("Jun is not wearing a suit.", set()),
    ("Mina stands in a small room near the coat rack.", set()),  # "in a" names a place, not a garment
    ("Mina stands in a small room near the old coat.", set()),
    ("Mina hangs her coat rack by the door.", set()),  # a coat rack is no coat
    ("A dark suit hangs on the wall.", set()),  # said of nobody
    ("남자의 검은 정장 가슴팍이 화면을 가린다.", {("C_JUN", "suit")}),
    ("미나의 이마가 검은 정장 가슴에 부딪힌다.", set()),  # her forehead, not her suit
    ("정장을 입은 남자가 서 있다.", {("C_JUN", "suit")}),
    ("미나의 회색 후드티가 젖었다.", {("C_MINA", "hoodie")}),
    ("Narin wears a dress.", set()),  # no visible person by that name
    # review M4: a third person, an object pronoun, an owned (not worn) thing
    ("Mina looks at the woman in a red dress.", set()),
    ("미나는 치마를 입은 여자를 본다.", set()),
    ("Jun hands her a coat.", set()),
    ("Mina's eyes on the suit.", set()),
    ("준이 미나의 코트를 집어 든다.", set()),
    ("Mina straightens her red skirt.", {("C_MINA", "skirt")}),
    ("He buttons his suit jacket.", {("C_JUN", "suit"), ("C_JUN", "jacket")}),
])
def test_said_garments(text, said):
    assert {(e, f) for e, f, _ in g.said_garments(text, PEOPLE)} == said


def test_a_pronoun_with_two_visible_people_of_its_gender_is_said_of_nobody():
    two = [*PEOPLE, {"entity": "C_SORA", "names": ["Sora"], "gender": "female"}]
    assert g.said_garments("She wears a red dress.", two) == []
    assert {(e, f) for e, f, _ in g.said_garments("She wears a red dress.", PEOPLE)} == {("C_MINA", "dress")}


def _looks(monkeypatch, outfits: dict[str, str | None]):
    from app.core import rc4_approved_look as looks_core

    genders = {"C_MINA": "female", "C_JUN": "male"}

    def looks_of(package, ids, scene, hidden):
        return ({i: {"parts": {"gender": genders[i], **({"outfit": outfits[i]} if outfits.get(i) else {})}}
                 for i in ids if i in outfits}, [], [])

    monkeypatch.setattr(looks_core, "looks_of", looks_of)


def test_direction_dressing_a_person_against_the_approved_outfit_is_a_step4_hold(monkeypatch):
    _looks(monkeypatch, {"C_MINA": "grey hoodie, blue jeans", "C_JUN": "long black coat, white shirt, black trousers"})
    doc = _direction()
    doc["direction"]["shots"][0]["composition"] = "남자의 검은 정장 가슴팍이 화면을 가린다."
    result = _check(direction=doc, spec=_spec(cast=("C_MINA", "C_JUN")))
    found = [f for f in result["findings"] if f["code"] == g.OUTFIT_CONFLICT]
    assert len(found) == 1 and found[0]["step"] == "step4" and found[0]["subject"] == "C_JUN"
    assert found[0]["family"] == "suit" and found[0]["path"] == "direction.composition"
    assert result["status"] == g.HELD


def test_storyboard_words_that_agree_with_the_approved_outfit_pass(monkeypatch):
    _looks(monkeypatch, {"C_MINA": "cream knit cardigan over a white T-shirt, light-blue jeans",
                         "C_JUN": "long black coat, white shirt, black trousers, black leather dress shoes"})
    frame = {"shot_id": "S1", "asset_ids": ["BG:L1"],
             "start_state": "Mina wears a cream cardigan over a white shirt and jeans; Jun, in a long black coat "
                            "over a white shirt and black trousers, wears dress shoes."}
    assert _check(spec=_spec(cast=("C_MINA", "C_JUN")), frame=frame)["status"] == g.PASS


def test_storyboard_words_against_the_approved_outfit_are_a_step5_hold(monkeypatch):
    _looks(monkeypatch, {"C_MINA": "grey hoodie, blue jeans"})
    frame = {"shot_id": "S1", "asset_ids": ["BG:L1"], "start_state": "Mina wears pajamas."}
    found = [f for f in _check(frame=frame)["findings"] if f["code"] == g.OUTFIT_CONFLICT]
    assert [(f["step"], f["family"], f["path"]) for f in found] == [("step5", "pajamas", "storyboard.start_state")]


def test_an_outfit_a_story_event_changed_is_no_conflict(monkeypatch):
    _looks(monkeypatch, {"C_MINA": "grey hoodie, blue jeans"})
    spec = _spec()
    spec["visibleCast"][0]["outfit"] = {"source": "event", "label": "pajamas"}
    frame = {"shot_id": "S1", "asset_ids": ["BG:L1"], "start_state": "Mina wears pajamas."}
    assert _check(spec=spec, frame=frame)["status"] == g.PASS


@pytest.mark.parametrize("approved, text", [
    ("navy school uniform", "Mina smooths her skirt."),
    ("navy school uniform", "Mina buttons her blazer."),
    ("black suit, white shirt", "Mina straightens her suit jacket and tie."),
])
def test_the_parts_of_an_approved_outfit_are_no_conflict(monkeypatch, approved, text):
    _looks(monkeypatch, {"C_MINA": approved})
    assert _check(frame={"shot_id": "S1", "asset_ids": ["BG:L1"], "start_state": text})["status"] == g.PASS


@pytest.mark.parametrize("approved, text", [
    # Run 16 Dec: the owner wrote the approved outfits in Korean; read only as English they named no garment
    ("단순한 셔츠와 반바지", "소년이 셔츠와 반바지 차림으로 서 있다."),
    ("흰 셔츠 위에 어두운 색 롱코트", "코트 차림 남자가 문 앞에 서 있다."),
    ("아침 등교 차림: 니트 상의, 청바지, 백팩", "Mina wears jeans."),
    ("수수한 잠옷 (Scene 2, 잠에서 깨는 장면)", "Mina wears pajamas."),
    ("하얀 티셔츠", "Mina tugs at her shirt."),
])
def test_an_outfit_written_in_korean_names_its_garments(monkeypatch, approved, text):
    _looks(monkeypatch, {"C_MINA": approved, "C_JUN": approved})
    frame = {"shot_id": "S1", "asset_ids": ["BG:L1"], "start_state": text}
    assert _check(spec=_spec(cast=("C_MINA", "C_JUN")), frame=frame)["status"] == g.PASS


def _outfit_result(monkeypatch, approved, text):
    """The families the gate holds for one person's outfit against what 05's start says."""
    _looks(monkeypatch, {"C_MINA": approved})
    frame = {"shot_id": "S1", "asset_ids": ["BG:L1"], "start_state": text}
    return [f["family"] for f in _check(frame=frame)["findings"] if f["code"] == g.OUTFIT_CONFLICT]


@pytest.mark.parametrize("approved, text", [
    # independent review 2026-12-17, H-1: common garments the reader did not know
    ("파자마", "Mina wears pajamas."),
    ("아침 등교 차림: 니트 상의, 청바지, 백팩", "Mina wears a cream sweater and jeans."),
    ("회색 후드 집업과 청바지", "Mina wears a grey hoodie."),
    ("회색 후드 티셔츠", "Mina wears a hoodie."),
    ("검은 롱패딩", "Mina wears a black padded coat."),
    ("검은 패딩", "Mina wears a puffer jacket."),
    ("a puffer jacket", "미나의 패딩이 구겨졌다."),
    ("검은 코트", "패딩을 입은 미나."),
    ("데님 팬츠와 티셔츠", "Mina wears jeans."),
    ("반팔 티와 반바지", "Mina wears a T-shirt."),
    ("검은 쟈켓", "Mina wears a black jacket."),
    ("하얀 목욕가운", "Mina wears a robe."),
    ("하얀 가운", "Mina wears a robe."),
    ("검은 트렌치코트", "Mina wears a coat."),
    # L-1: an English garment with a Korean particle written onto it
    ("검은 coat와 흰 shirt를 입음", "Mina wears a black coat and a shirt."),
    # what an outfit says is worn after a negation is still worn
    ("white shirt with no tie and black trousers", "Mina wears trousers."),
    ("not a suit but jeans", "Mina wears jeans."),
    ("재킷 없이 흰 셔츠", "Mina wears a white shirt."),
    # words of the shot's text that are no garment
    ("흰 셔츠", "미나의 가운데 손가락이 떨린다."),
    ("흰 셔츠", "미나의 드레스 셔츠가 구겨졌다."),
    ("흰 셔츠", "미나가 마스코트 차림으로 서 있다."),
])
def test_an_outfit_s_garments_are_read_in_korean_and_english(monkeypatch, approved, text):
    assert _outfit_result(monkeypatch, approved, text) == []


@pytest.mark.parametrize("approved, text, family", [
    # M-1: a garment word inside another word approved a garment nobody approved
    ("차가운 색 셔츠와 바지", "Mina wears a bathrobe.", "robe"),
    ("단추가 가운데 달린 셔츠", "Mina wears a robe.", "robe"),
    ("가죽 글로브와 셔츠", "Mina wears a robe.", "robe"),
    ("검은 드레스 셔츠와 바지", "Mina wears a long red dress.", "dress"),
    ("드레스 슈즈와 바지", "Mina wears a long red dress.", "dress"),
    ("한복판에 로고가 있는 셔츠", "Mina wears a hanbok.", "hanbok"),
    ("테니스 코트에서 입는 셔츠", "Mina wears a coat.", "coat"),
    ("마스코트가 그려진 셔츠", "Mina wears a coat.", "coat"),
    ("수트케이스를 든 셔츠 차림", "Mina wears a suit.", "suit"),
    ("점프수트", "Mina wears a suit.", "suit"),
    ("니트 조끼와 셔츠", "Mina wears a sweater.", "sweater"),
    ("후드가 달린 코트", "Mina wears a hoodie.", "hoodie"),
    # M-2: what the outfit says is not worn is not approved
    ("코트 없이 흰 셔츠와 바지", "Mina wears a long coat.", "coat"),
    ("재킷은 벗은 흰 셔츠 차림", "Mina wears a black jacket.", "jacket"),
    ("교복 대신 티셔츠와 청바지", "Mina wears a school uniform.", "uniform"),
    ("정장이 아닌 셔츠", "Mina wears a suit.", "suit"),
    ("코트를 입지 않은 셔츠 차림", "Mina wears a coat.", "coat"),
    ("white shirt, no coat", "Mina wears a long coat.", "coat"),
    ("white shirt without a black jacket", "Mina wears a jacket.", "jacket"),
    # L-3: Korean predicate clothing of the clause's subject
    ("흰 셔츠", "미나가 빨간 드레스를 입고 서 있다.", "dress"),
    ("흰 셔츠", "미나는 잠옷 차림입니다.", "pajamas"),
    ("흰 셔츠", "미나는 검은 코트를 걸쳤다.", "coat"),
])
def test_a_garment_nobody_approved_is_held(monkeypatch, approved, text, family):
    assert _outfit_result(monkeypatch, approved, text) == [family]


@pytest.mark.parametrize("text", [
    "미나가 드레스를 입고 있는 사람을 본다.",  # the words describe the person after them
    "미나가 드레스를 입은 손님을 본다.",
    "미나는 여자가 드레스를 입고 지나가는 것을 본다.",  # another person stands between
    "미나의 앞에 드레스를 입고 선 마네킹.",  # 미나 is not the clause's subject
    "미나가 드레스를 입고 있던 때를 떠올린다.",
])
def test_korean_clothing_of_someone_else_is_not_the_named_person_s(monkeypatch, text):
    assert _outfit_result(monkeypatch, "흰 셔츠", text) == []


def test_a_korean_outfit_still_holds_a_garment_it_does_not_have(monkeypatch):
    _looks(monkeypatch, {"C_MINA": "단순한 셔츠와 반바지"})
    frame = {"shot_id": "S1", "asset_ids": ["BG:L1"], "start_state": "Mina wears a long red dress."}
    found = [f for f in _check(frame=frame)["findings"] if f["code"] == g.OUTFIT_CONFLICT]
    assert [f["family"] for f in found] == ["dress"]


def test_a_person_without_an_approved_outfit_is_not_checked(monkeypatch):
    _looks(monkeypatch, {"C_MINA": None})
    frame = {"shot_id": "S1", "asset_ids": ["BG:L1"], "start_state": "Mina wears pajamas."}
    assert _check(frame=frame)["status"] == g.PASS


# --- doors ----------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("code, step", [("STEP45_DIRECTION_DOOR_MATERIAL", "step4"),
                                        ("STEP45_STORYBOARD_DOOR_MATERIAL", "step5")])
def test_a_door_material_finding_becomes_a_hold_for_its_step(monkeypatch, code, step):
    from app.core import rc3_handoff_carry as carry
    from app.core import rc3_step45_consistency as consistency

    finding = {"code": code, "shot_id": "S1", "explanation": "The door is metal; the record makes it wood.",
               "fields": [{"source": "direction", "path": "p", "value": "metal door"},
                          {"source": "place_record", "path": "assets[3].description", "value": "a wooden door"}]}
    other = {**finding, "code": "STEP45_DIRECTION_DOOR_STATE"}
    elsewhere = {**finding, "shot_id": "S2"}
    monkeypatch.setattr(carry, "shot_facts", lambda *a, **k: [{"shot_id": "S1"}])
    monkeypatch.setattr(consistency, "before_storyboard", lambda *a: [finding, other, elsewhere])
    monkeypatch.setattr(consistency, "after_storyboard", lambda *a: [])
    held = g.door_conflicts({}, "S1", {"shot_id": "S1"})
    assert [(f["code"], f["step"], f["subject"]) for f in held] == [(g.DOOR_CONFLICT, step, code)]
    result = _check(door=held)
    assert result["status"] == g.HELD and result["tasks"][0]["step"] == step
    staging_only = {**finding, "fields": [finding["fields"][0], {"source": "staging", "path": "s", "value": "wood"}]}
    monkeypatch.setattr(consistency, "before_storyboard", lambda *a: [staging_only])
    noted = g.door_conflicts({}, "S1", None)
    assert [(f["code"], f["level"]) for f in noted] == [(g.DOOR_UNCONFIRMED, g.NOTE)]  # review L8


def test_no_staged_facts_no_door_check(monkeypatch):
    from app.core import rc3_handoff_carry as carry

    monkeypatch.setattr(carry, "shot_facts", lambda *a, **k: [])
    assert g.door_conflicts({}, "S1", None) == []


# --- versions and staleness -----------------------------------------------------------------------------------------------


def test_versions_are_deterministic_and_follow_every_approved_input():
    one, two = _check()["versions"], _check()["versions"]
    assert one == two and one["records"] == {"chr_m": {"version": 2, "digest": "dm"}}
    assert one["pictures"] == {"CHAR:C_MINA": "https://cdn/mina.png"} and list(one["places"]) == ["room_flat"]
    package = _package()
    package["pins"]["records"]["chr_m"] = {"version": 3, "digest": "dm3"}
    assert _check(package=package)["versions"]["fingerprint"] != one["fingerprint"]
    sources = copy.deepcopy(SOURCES)
    sources["CHAR:C_MINA"]["imageRef"] = "https://cdn/mina-2.png"
    assert _check(sources=sources)["versions"]["fingerprint"] != one["fingerprint"]


def test_a_record_changed_since_05_is_stale_and_a_redrawn_picture_is_a_note():
    earlier = {"versions": _check()["versions"]}
    package = _package()
    package["pins"]["records"]["chr_m"] = {"version": 3, "digest": "dm3"}
    result = _check(package=package, earlier=earlier)
    assert _codes(result) == [(g.STALE, "chr_m")] and result["findings"][0]["step"] == "step5"
    assert result["findings"][0]["was"] == {"version": 2, "digest": "dm"}
    sources = copy.deepcopy(SOURCES)
    sources["CHAR:C_MINA"]["imageRef"] = "https://cdn/mina-2.png"
    doc = _direction()
    doc["assetSources"]["CHAR:C_MINA"]["imageRef"] = "https://cdn/mina-2.png"  # the owner approved the new picture
    result = _check(direction=doc, sources=sources, earlier=earlier)
    assert _codes(result) == [(g.PICTURE_CHANGED, "CHAR:C_MINA")] and result["status"] == g.PASS
    # Review H4: 05's words are not written from the place record: a place approved again never asks for a new 05
    moved = room_read("https://cdn/flat.png", version=2)
    moved["room_flat"]["pack"]["room"]["height"] = 2.7
    assert _check(rooms=moved, earlier=earlier)["findings"] == []


def test_no_05_record_no_stale_check():
    assert g.stale(None, {"records": {}}, "S1") == [] and g.stale({"versions": None}, {}, "S1") == []


# --- tasks and messages -------------------------------------------------------------------------------------------------------


def test_tasks_merge_across_shots_holds_first():
    hall = g._finding(g.PLACE_NOT_APPROVED, "step3", "zone_hall", "m")
    note = g._finding(g.PLACE_LAYOUT_UNAPPROVED, "step3", "BG:L1", "n")
    outfit = g._finding(g.OUTFIT_CONFLICT, "step4", "C_JUN", "o")
    tasks = g.tasks({"S1": [note, hall], "S2": [hall, outfit], "S3": [note]})
    assert [(t["code"], t["shots"]) for t in tasks] == [
        (g.PLACE_NOT_APPROVED, ["S1", "S2"]), (g.OUTFIT_CONFLICT, ["S2"]), (g.PLACE_LAYOUT_UNAPPROVED, ["S1", "S3"])]
    assert tasks[0]["stepName"] == "Step 3 (Characters & Places)"
    record = g.episode({"S1": {"status": g.HELD, "findings": [note, hall], "versions": {}},
                        "S2": {"status": g.PASS, "findings": [note], "versions": {}}})
    assert record["status"] == g.HELD and record["held"] == ["S1"]
    assert g.error_codes(record) == [g.PLACE_NOT_APPROVED]
    assert g.error_codes(g.episode({"S2": {"status": g.PASS, "findings": [note], "versions": {}}})) == []


def test_the_hold_message_names_the_codes_and_the_owning_step():
    result = _check(facts=_facts(shown=["zone_room", "zone_hall"]))
    message = g.hold_message(result)
    assert message.startswith(f"{g.ERROR}: {g.PLACE_NOT_APPROVED}.")
    assert "Step 3 (Characters & Places)" in message and "Nothing was drawn or charged." in message


def test_the_gate_never_changes_what_it_reads(monkeypatch):
    _looks(monkeypatch, {"C_MINA": "grey hoodie"})
    doc, package, sources = _direction(), _package(C_JUN=False), copy.deepcopy(SOURCES)
    spec, facts = _spec(cast=("C_MINA", "C_JUN")), _facts(shown=["zone_room", "zone_hall"])
    frame = {"shot_id": "S1", "asset_ids": ["BG:L1"], "start_state": "Mina wears pajamas."}
    before = copy.deepcopy((doc, package, sources, spec, facts, frame))
    g.check_shot(doc, "S1", spec=spec, facts=facts, package=package, sources=sources, frame=frame, approvers=APPROVERS)
    assert (doc, package, sources, spec, facts, frame) == before


# --- the scene: a stamped graph ----------------------------------------------------------------------------------------------


@pytest.fixture
def registered(monkeypatch):
    from app.config import get_settings
    from app.core import rc3_state_v2 as v2

    monkeypatch.setattr(sg, "_V2_READERS", {})  # isolated: restored after the test
    v2.register_readers()
    monkeypatch.setattr(get_settings(), "rc3_step3_approver_uids", "owner-1")
    _fake_places(monkeypatch)


def _fake_places(monkeypatch):
    from app.services import rc4_fact_gate as service

    PLACES["rooms"] = {}

    async def approved_places(project_id, strict=False):
        return copy.deepcopy(PLACES["rooms"])

    monkeypatch.setattr(service, "approved_places", approved_places)


def _scene():
    from tests.test_cd106_shot_facts_off_baseline import ITEM, ITEM_SOURCE, scene_doc

    doc = scene_doc()
    doc["assetSources"][ITEM] = dict(ITEM_SOURCE)
    doc["approval"] = {**OWNER, "directionDigest": doc["directionDigest"]}
    _bind(doc)
    return doc


def _bind(doc: dict) -> None:
    """Every shot bound to the flat, as a real Direction's shots are (the fixture's carry no ``asset_ids``)."""
    for shot in doc["direction"]["shots"]:
        ids = shot.get("asset_ids") or ["CHAR:C_MINA", "CHAR:C_JUN"]
        shot["asset_ids"] = ids if any(str(a).startswith("BG:") for a in ids) else [*ids, "BG:L1"]


SCENE_PACKAGE = {"lookup": {"C_MINA": {"approved": True, "recordKey": "chr_m"},
                            "C_JUN": {"approved": True, "recordKey": "chr_j"},
                            "I_MINA_PHONE": {"approved": True, "recordKey": "itm_p"}},
                 "entries": {}, "pins": {"records": {"chr_m": {"version": 1, "digest": "a"},
                                                     "chr_j": {"version": 1, "digest": "b"},
                                                     "itm_p": {"version": 1, "digest": "c"}}}}
# Someone stands in the hallway (``shown``) in SH01-04, SH06, SH07; SH05 looks at it through the open door
# (``farSide``, review M5a). S02's shots and S03_SH08 do not see it.
HALLWAY_SHOWN = {"S03_SH01", "S03_SH02", "S03_SH03", "S03_SH04", "S03_SH05", "S03_SH06", "S03_SH07"}


def test_the_scene_holds_exactly_the_shots_that_show_the_hallway(registered):
    from app.services import rc4_fact_gate as service
    from tests.test_cd105_handoff_off_baseline import SHOTS

    doc = _scene()
    record = service.storyboard_shots(doc, built=SCENE_PACKAGE, refused=None, sources=doc["assetSources"],
                                      frames=None, keyframe_fixes=True, rooms=use_places(doc))
    assert set(record["held"]) == HALLWAY_SHOWN and set(SHOTS) - HALLWAY_SHOWN
    hall = [t for t in record["tasks"] if t["code"] == g.PLACE_NOT_APPROVED]
    assert len(hall) == 1 and set(hall[0]["shots"]) == HALLWAY_SHOWN and hall[0]["step"] == "step3"


def test_an_unreadable_scene_is_held_never_passed(registered, monkeypatch):
    from app.core import rc3_shot_spec
    from app.services import rc4_fact_gate as service

    def broken(*_a, **_k):
        raise sg.StampedGraphError("no reader")

    monkeypatch.setattr(rc3_shot_spec, "build", broken)
    result = service.shot(_scene(), "S02_SH01", built=SCENE_PACKAGE, refused=None, sources=SOURCES, frame=None,
                          keyframe_fixes=True)
    assert (g.SOURCE_UNAVAILABLE, g.NO_GRAPH) in _codes(result) and result["status"] == g.HELD


def test_a_failing_door_check_is_held_never_passed(registered, monkeypatch):
    from app.services import rc4_fact_gate as service

    def broken(*_a, **_k):
        raise RuntimeError("door check")

    monkeypatch.setattr(g, "door_conflicts", broken)
    result = service.shot(_scene(), "S02_SH01", built=SCENE_PACKAGE, refused=None, sources=SOURCES, frame=None,
                          keyframe_fixes=True)
    assert (g.SOURCE_UNAVAILABLE, g.NO_GRAPH) in _codes(result)


@pytest.mark.asyncio
async def test_the_package_read_never_raises(monkeypatch):
    from app.services import rc4_fact_gate as service
    from app.services import rc4_render_pins

    async def broken(*_a, **_k):
        raise RuntimeError("store")

    monkeypatch.setattr(rc4_render_pins, "package_for", broken)
    assert await service.package(None, "p", "r") == (None, "READ_FAILED")


# --- the keyframe job ----------------------------------------------------------------------------------------------------------


async def _keyframe(monkeypatch, shot_id: str, package, prepare=None):
    from app.services import rc4_fact_gate as service
    from app.workers.handlers import rc3_frame_generation as handler
    from tests.test_cd105_handoff_off_baseline import DEMO_ON, keyframe_env
    from tests.test_cd106_shot_facts_off_baseline import ASSETS, ITEM, ITEM_SOURCE

    state, asked = keyframe_env(monkeypatch, shot_id)
    state.runs.direction["assets"] = copy.deepcopy(ASSETS)
    state.runs.direction["assetSources"][ITEM] = dict(ITEM_SOURCE)
    state.runs.direction["approval"] = {**OWNER, "directionDigest": state.runs.direction["directionDigest"]}
    use_places(state.runs.direction)
    for name in (*DEMO_ON, "rc3_handoff_carry_enabled", "rc3_step45_consistency_enabled", "rc4_fact_gate_enabled"):
        monkeypatch.setattr(handler.settings, name, True)
    reads: list[str] = []

    async def package_read(runs, project_id, run_id):
        reads.append(run_id)
        return package

    monkeypatch.setattr(service, "package", package_read)
    paid: list[str] = []
    real_people = handler.rc3_places_service.place_sources

    async def place_sources(*a, **k):
        paid.append("place_sources")  # the people check is a paid vision call
        return await real_people(*a, **k)

    monkeypatch.setattr(handler.rc3_places_service, "place_sources", place_sources)
    if prepare is not None:
        prepare(state)
    result = await handler.process_rc3_frame("frame-1")
    return state, asked, result, reads, paid


@pytest.mark.asyncio
async def test_a_held_keyframe_reaches_no_provider_and_no_paid_read(monkeypatch, registered):
    state, asked, result, reads, paid = await _keyframe(monkeypatch, "S03_SH02", (SCENE_PACKAGE, None))
    assert result["status"] == "failed" and result["error"].startswith(g.ERROR)
    assert g.PLACE_NOT_APPROVED in result["error"]
    assert state.provider.requests == [] and asked == [] and paid == []
    frame = state.runs.frame
    assert frame["status"] == "failed" and frame["factGate"]["status"] == g.HELD
    assert [t["subject"] for t in frame["factGate"]["tasks"] if t["level"] == g.HOLD] == ["zone_hallway"]
    assert state.queue.failures and state.queue.failures[0][0] == "invalid_request"
    assert len(reads) == 1  # the package is read once


@pytest.mark.asyncio
async def test_a_keyframe_without_the_step3_package_is_held(monkeypatch, registered):
    state, asked, result, _reads, paid = await _keyframe(monkeypatch, "S02_SH01", (None, "NOT_OPTED_IN"))
    assert result["status"] == "failed" and g.SOURCE_UNAVAILABLE in result["error"]
    assert state.provider.requests == [] and paid == []


@pytest.mark.asyncio
async def test_an_approved_keyframe_is_drawn_with_its_record(monkeypatch, registered):
    state, asked, result, _reads, paid = await _keyframe(monkeypatch, "S02_SH01", (SCENE_PACKAGE, None))
    assert result["status"] == "completed", state.queue.failures
    # Slice 2 (D6): with the gate on the place step (plates by wall, its paid people check) does not run.
    assert len(state.provider.requests) == 1 and paid == []
    assert state.runs.frame["factGate"]["status"] == g.PASS
    snap = state.runs.frame["factGate"]["snapshot"]
    assert snap["BG:L1"]["imageRef"] == state.runs.direction["assetSources"]["BG:L1"]["imageRef"]
    assert snap["BG:L1"]["source"] == g.STEP3 and g.frame_passed(state.runs.frame)  # Slice 2: the place record


@pytest.mark.asyncio
async def test_a_place_redrawn_after_its_record_was_approved_is_drawn_from_the_approved_picture(monkeypatch, registered):
    """Guardians ep.1: the corridor's sheet was redrawn after the owner chose the picture for its record. The Direction
    holds the redrawn one, so every shot there was held, with nothing the owner could approve to release them."""
    seen = {}

    def redrawn(state):
        seen["approved"] = state.runs.direction["assetSources"]["BG:L1"]["imageRef"]
        state.runs.direction["assetSources"]["BG:L1"]["imageRef"] = "https://cdn/flat-redrawn.png"

    state, _asked, result, _reads, _paid = await _keyframe(monkeypatch, "S02_SH01", (SCENE_PACKAGE, None), redrawn)
    assert result["status"] == "completed", state.queue.failures
    assert state.runs.frame["factGate"]["snapshot"]["BG:L1"] == {"imageRef": seen["approved"], "source": g.STEP3}
    assert "flat-redrawn" not in str(state.runs.frame["factGate"])


def test_only_a_place_s_own_redrawn_sheet_is_replaced_by_the_approved_picture():
    flat = {"imageRef": "https://cdn/flat.png", "docId": "b1"}
    extra = {**ROOMS["room_flat"]["pack"]["views"][0], "viewId": "v2", "imageRef": "https://cdn/flat-2.png", "role": "view"}
    two = room_read("", views=[ROOMS["room_flat"]["pack"]["views"][0], extra])
    for ref, rooms, expected in [
        ("https://cdn/new.png", ROOMS, "https://cdn/flat.png"),  # redrawn since: the approved one
        ("https://cdn/flat-2.png", two, "https://cdn/flat-2.png"),  # an approved view stays the one chosen
        ("https://cdn/new.png", room_read("", views=[extra]), "https://cdn/new.png"),  # no approved main picture
        ("https://cdn/new.png", {**ROOMS, **room_read("https://cdn/other.png", key="room_b")}, "https://cdn/new.png"),
        ("https://cdn/new.png", room_read("https://cdn/flat.png", asset="BG:L9"), "https://cdn/new.png"),  # not its record
        ("https://cdn/new.png", {}, "https://cdn/new.png"), ("https://cdn/new.png", None, "https://cdn/new.png"),
        (None, ROOMS, None),  # a place with no sheet gets none
    ]:
        sources = {"BG:L1": {**flat, "imageRef": ref}, "CHAR:C_MINA": {"imageRef": "https://cdn/mina.png"}}
        before = copy.deepcopy(sources)
        out = g.with_approved_places(sources, rooms)
        assert out == {**sources, "BG:L1": {**flat, "imageRef": expected}} and sources == before
    state = {"BG:L1": {"imageRef": "https://cdn/flat-burnt.png", "stateKey": "burnt"}}
    assert g.with_approved_places(state, ROOMS) == state  # a state sheet has an approval of its own
    assert g.with_approved_places(None, ROOMS) == {} and g.with_approved_places({"BG:L1": None}, ROOMS) == {"BG:L1": None}


# --- the storyboard (05) job -----------------------------------------------------------------------------------------------


def _storyboard(monkeypatch, package, reply_frames=None):
    from app.services import rc4_fact_gate as service
    from app.workers.handlers import rc3_storyboard_generation as handler
    from tests.test_cd106_shot_facts_off_baseline import ITEM, ITEM_SOURCE, storyboard_job

    state = storyboard_job(monkeypatch, ())
    state.runs.direction["assetSources"][ITEM] = dict(ITEM_SOURCE)
    _bind(state.runs.direction)
    use_places(state.runs.direction)
    state.runs.direction["approval"] = {**OWNER, "directionDigest": state.runs.direction["directionDigest"]}
    for name in ("rc3_handoff_carry_enabled", "rc4_fact_gate_enabled"):
        monkeypatch.setattr(handler.settings, name, True)
    monkeypatch.setattr(handler.settings, "rc3_sequential_keyframes_enabled", False)
    monkeypatch.setattr(handler.settings, "rc3_background_binding_check_enabled", False)

    async def package_read(runs, project_id, run_id):
        return package

    async def sources(runs, project_id, direction_doc):
        return copy.deepcopy(direction_doc["assetSources"])

    monkeypatch.setattr(service, "package", package_read)
    monkeypatch.setattr(handler, "live_asset_sources", sources)
    if reply_frames is not None:
        state.frame_jobs = []

        async def call_stage(recorder, **kwargs):
            state.sent.append(kwargs["payload"])
            return {"status": "ready", "payload": {"frames": copy.deepcopy(reply_frames)}, "issues": []}

        async def create_rc3_frame_job(request, user_id):
            state.frame_jobs.append(request.shot_id)
            return type("Job", (), {"id": f"frame-{request.shot_id}"})()

        monkeypatch.setattr(handler, "call_stage", call_stage)
        state.queue.create_rc3_frame_job = create_rc3_frame_job
    return state


def _final(state) -> dict:
    merged: dict = {}
    for write in state.runs.writes:
        merged.update(write)
    return merged


@pytest.mark.asyncio
async def test_the_storyboard_job_stops_before_05_with_its_tasks(monkeypatch, registered):
    from app.workers.handlers import rc3_storyboard_generation as handler

    state = _storyboard(monkeypatch, (SCENE_PACKAGE, None))
    result = await handler.process_rc3_storyboard("sb-1")
    assert result["status"] == "completed" and result["storyboard_status"] == "review"
    assert state.sent == []  # 05 was never called
    doc = _final(state)
    # Slice 3: S03_SH07 frames Jun in the hallway while Mina stands inside, with nobody in the foreground, so its camera
    # side is a Step 4 decision nobody made (FACT_VIEWPOINT_MISSING), held with the hallway shots.
    assert doc["status"] == "review" and doc["checkErrors"] == [g.PLACE_NOT_APPROVED, g.VIEWPOINT_MISSING]
    assert set(doc["factGate"]["held"]) == HALLWAY_SHOWN


@pytest.mark.asyncio
async def test_without_the_package_the_storyboard_job_stops_before_05(monkeypatch, registered):
    from app.workers.handlers import rc3_storyboard_generation as handler

    state = _storyboard(monkeypatch, (None, "OFF"))
    result = await handler.process_rc3_storyboard("sb-1")
    assert state.sent == [] and g.SOURCE_UNAVAILABLE in result["check_errors"]


@pytest.mark.asyncio
async def test_05_words_against_an_approved_outfit_in_every_shot_join_check_errors(monkeypatch, registered):
    from app.services import rc4_fact_gate as service
    from app.workers.handlers import rc3_storyboard_generation as handler

    shots = ["S02_SH01"]
    real = service.storyboard_shots

    def only_room_shots(direction_doc, **kw):  # the hallway shots are held above; this test is about 05's own words
        doc = copy.deepcopy(direction_doc)
        doc["direction"]["shots"] = [s for s in doc["direction"]["shots"] if s["shot_id"] in shots]
        return real(doc, **kw)

    _looks(monkeypatch, {"C_MINA": "grey hoodie, blue jeans", "C_JUN": "dark coat"})
    frames = [{"shot_id": "S02_SH01", "asset_ids": ["CHAR:C_MINA", "BG:L1"],
               "start_state": "Mina wears a long red dress.", "visual_instruction": "Draw the moment."}]
    state = _storyboard(monkeypatch, (SCENE_PACKAGE, None), reply_frames=frames)
    monkeypatch.setattr(service, "storyboard_shots", only_room_shots)
    await handler.process_rc3_storyboard("sb-1")
    assert len(state.sent) == 1  # 05 ran: Direction agreed with the facts
    doc = _final(state)
    assert g.OUTFIT_CONFLICT in doc["checkErrors"] and state.frame_jobs == []
    found = doc["factGate"]["shots"]["S02_SH01"]["findings"]
    assert [(f["code"], f["step"]) for f in found if f["level"] == g.HOLD] == [(g.OUTFIT_CONFLICT, "step5")]
    assert doc["factGate"]["shots"]["S02_SH01"]["versions"]["records"]


def _all_frames(doc: dict, **changed) -> list[dict]:
    """05's reply for every shot of the Direction; ``changed``: a shot's own start state."""
    return [{"shot_id": s["shot_id"], "asset_ids": list(s["asset_ids"]),
             "start_state": changed.get(s["shot_id"], "Mina waits."), "visual_instruction": "Draw the moment."}
            for s in doc["direction"]["shots"]]


async def _partial(monkeypatch, *, on=True, package=(SCENE_PACKAGE, None), status="ready", **changed):
    """The storyboard job on the scene whose hallway shots are held, with the person's choice to write it anyway."""
    from app.workers.handlers import rc3_storyboard_generation as handler

    doc = _scene()
    state = _storyboard(monkeypatch, package, reply_frames=_all_frames(doc, **changed))
    state.runs.storyboard["continueWithHeld"] = on
    return state, await handler.process_rc3_storyboard("sb-1")


@pytest.mark.asyncio
async def test_with_the_persons_choice_05_runs_and_the_held_shots_stay_held(monkeypatch, registered):
    """2026-12-17: one held shot stopped the whole episode before 05. With ``continueWithHeld`` the text is written; the
    held shots keep their holds and reasons, the others are clean, and still no keyframe is queued."""
    state, result = await _partial(monkeypatch)
    assert len(state.sent) == 1 and result["storyboard_status"] == "ready" and result["check_errors"] == []
    doc = _final(state)
    assert doc["status"] == "ready" and doc["checkErrors"] == [] and doc["storyboard"]["frames"]
    assert set(doc["factGate"]["held"]) == HALLWAY_SHOWN and doc["factGate"]["status"] == g.HELD
    assert state.frame_jobs == [] and result["frames_queued"] == []


@pytest.mark.asyncio
async def test_without_the_choice_a_held_shot_still_stops_before_05(monkeypatch, registered):
    state, result = await _partial(monkeypatch, on=False)
    assert state.sent == [] and result["storyboard_status"] == "review" and g.PLACE_NOT_APPROVED in result["check_errors"]


@pytest.mark.asyncio
async def test_the_choice_never_pays_for_a_storyboard_with_no_shot_to_draw(monkeypatch, registered):
    state, result = await _partial(monkeypatch, package=(None, "OFF"))
    assert state.sent == [] and g.SOURCE_UNAVAILABLE in result["check_errors"]


@pytest.mark.asyncio
async def test_a_word_05_got_wrong_in_one_shot_holds_that_shot_and_keeps_the_rest(monkeypatch, registered):
    """2026-12-17: one shot's outfit words put the code in ``checkErrors``, so the whole paid storyboard could not be
    used. The hold stays on the shot, with its step and reason; the storyboard is ready for the others."""
    _looks(monkeypatch, {"C_MINA": "grey hoodie, blue jeans", "C_JUN": "dark coat"})
    state, result = await _partial(monkeypatch, S02_SH01="Mina wears a long red dress.")
    doc = _final(state)
    assert result["check_errors"] == [] and doc["status"] == "ready"
    assert set(doc["factGate"]["held"]) == HALLWAY_SHOWN | {"S02_SH01"}
    assert (g.OUTFIT_CONFLICT, "step5") in {(f["code"], f["step"]) for f in
                                            doc["factGate"]["shots"]["S02_SH01"]["findings"]}


@pytest.mark.asyncio
async def test_a_held_shot_takes_no_earlier_picture(monkeypatch, registered):
    from app.workers.handlers import rc3_storyboard_generation as handler

    seen = {}

    async def carry(*_args, **kwargs):
        seen.update(kwargs)
        return []

    monkeypatch.setattr(handler.settings, "rc3_per_shot_currency_enabled", True)
    monkeypatch.setattr(handler, "carry_frames", carry)
    doc = _scene()
    state = _storyboard(monkeypatch, (SCENE_PACKAGE, None), reply_frames=_all_frames(doc))
    monkeypatch.setattr(handler.settings, "rc3_per_shot_currency_enabled", True)  # the harness turns it off
    state.runs.storyboard["continueWithHeld"] = True
    await handler.process_rc3_storyboard("sb-1")
    assert seen["skip"] == HALLWAY_SHOWN


@pytest.mark.asyncio
async def test_a_record_changed_after_05_holds_the_keyframe_as_stale(monkeypatch, registered):
    def older(state):
        state.runs.storyboard["factGate"] = {"shots": {"S02_SH01": {"versions": {
            "records": {"chr_m": {"version": 0, "digest": "older"}}, "pictures": {}}}}}

    state, _asked, result, _reads, paid = await _keyframe(monkeypatch, "S02_SH01", (SCENE_PACKAGE, None), older)
    assert result["status"] == "failed" and g.STALE in result["error"]
    assert state.provider.requests == [] and paid == []
    stale = [f for f in state.runs.frame["factGate"]["findings"] if f["code"] == g.STALE]
    assert stale[0]["was"] == {"version": 0, "digest": "older"} and stale[0]["now"] == {"version": 1, "digest": "a"}


def test_a_failing_storyboard_gate_holds_every_shot(registered, monkeypatch):
    from app.services import rc4_fact_gate as service

    def broken(*_a, **_k):
        raise RuntimeError("gate")

    monkeypatch.setattr(service, "_storyboard_shots", broken)
    doc = _scene()
    record = service.storyboard_shots(doc, built=SCENE_PACKAGE, refused=None, sources=SOURCES, frames=None,
                                      keyframe_fixes=True)
    assert record["status"] == g.HELD and set(record["held"]) == {s["shot_id"] for s in doc["direction"]["shots"]}
    assert g.error_codes(record) == [g.SOURCE_UNAVAILABLE]


# --- step-end mutation remediation: the branches the first campaigns left alive --------------------------------------------


def test_malformed_entries_are_skipped_and_the_rest_is_still_checked():
    spec = _spec(cast=("C_MINA",))
    spec["visibleCast"] += ["junk", {"name": "no id"}]
    spec["props"] = ["junk", {"description": "no id"}, {"entityId": "prop_kettle", "description": "a kettle"}]
    facts = _facts(partners=["junk", {"name": "no id"}], farSide=["junk"])
    doc = _direction()
    doc["assets"] += ["junk", {"name": "no id"}]
    doc["direction"]["shots"].insert(0, "junk")
    result = _check(direction=doc, spec=spec, facts=facts)
    assert _codes(result) == [(g.PROP_UNLINKED, "prop_kettle")]


def test_a_lookup_or_picture_of_the_wrong_shape_is_not_approved():
    package = _package()
    package["lookup"]["C_MINA"] = "approved"
    result = _check(package=package)
    assert _codes(result) == [(g.CAST_NOT_APPROVED, "C_MINA")]
    assert "has no Step 3 record" in result["findings"][0]["message"]
    assert "has no approved Step 3 version" in _check(package=_package(C_MINA=False))["findings"][0]["message"]
    sources = copy.deepcopy(SOURCES)
    sources["CHAR:C_MINA"]["imageRef"] = 123
    assert _codes(_check(sources=sources)) == [(g.CAST_NO_REFERENCE, "C_MINA")]


def test_names_in_messages_fall_back_to_the_id_and_a_visible_name_wins_over_a_partner_name():
    spec = _spec(cast=("C_MINA",))
    spec["visibleCast"][0]["name"] = None
    found = _check(spec=spec, package=_package(C_MINA=False))["findings"][0]
    assert found["message"].startswith("C_MINA is visible in S1")
    facts = _facts(partners=[{"entityId": "C_MINA", "name": "Edge"}, {"entityId": "C_JUN"}])
    messages = [f["message"] for f in _check(facts=facts, package=_package(C_MINA=False, C_JUN=False))["findings"]]
    assert messages[0].startswith("C_JUN is visible") and messages[1].startswith("Mina is visible")


def test_the_hold_messages_name_what_and_where():
    zone = _check(facts=_facts(shown=["zone_hall"]))["findings"][0]["message"]
    assert zone.startswith("S1 shows 'the shared hallway', outside its place")
    unlinked = _check(spec=_spec(props=[{"entityId": "p", "description": "a red kettle"}]))["findings"][0]["message"]
    assert unlinked.startswith("'a red kettle' is in S1 but is no Step 3 object (items: ITEM:I_MINA_PHONE).")
    sources = {k: v for k, v in SOURCES.items() if not k.startswith("ITEM:")}
    bare = _check(sources=sources, spec=_spec(props=[{"entityId": "p"}]))["findings"][0]["message"]
    assert bare.startswith("'p' is in S1 but is no Step 3 object. Add its design")
    prop = {"entityId": "p", "description": "a smartphone"}
    unapproved = _check(spec=_spec(props=[prop]), package=_package(I_MINA_PHONE=False))["findings"][0]["message"]
    assert unapproved == "'a smartphone' in S1 is ITEM:I_MINA_PHONE, whose Step 3 record is not approved."


def test_a_linked_object_enters_the_versions():
    prop = {"entityId": "p", "description": "a smartphone"}
    result = _check(spec=_spec(props=[prop]))
    assert result["versions"]["pictures"]["ITEM:I_MINA_PHONE"] == "https://cdn/phone.png"
    assert set(result["versions"]["records"]) == {"chr_m", "itm_p"}
    assert result["versions"]["records"]["itm_p"] == {"digest": "dp"}  # an unpinned record: its entry's digest


def test_the_versions_follow_the_owner_approval():
    approved = _check()["versions"]
    assert approved["direction"] == "dd"
    other = _check(approvers=frozenset({"someone-else"}))["versions"]
    assert other["direction"] is None and other["fingerprint"] != approved["fingerprint"]


def test_an_unowned_item_links_in_anyone_s_hands():
    sources = {**SOURCES, "ITEM:I_KETTLE": {"imageRef": "https://cdn/kettle.png"}}
    prop = {"entityId": "p", "heldBy": "C_JUN", "description": "a kettle"}
    assert g.link_prop(prop, sources, ["C_MINA", "C_JUN"]) == "ITEM:I_KETTLE"


def test_the_door_check_reads_05_only_when_there_is_a_frame(monkeypatch):
    from app.core import rc3_handoff_carry as carry
    from app.core import rc3_step45_consistency as consistency

    after = {"code": "STEP45_STORYBOARD_DOOR_MATERIAL", "shot_id": "S1", "explanation": "x",
             "fields": [{"source": "place_record", "path": "p", "value": "wood"}]}
    calls: list = []
    monkeypatch.setattr(carry, "shot_facts", lambda *a, **k: calls.append(k) or [{"shot_id": "S1"}])
    monkeypatch.setattr(consistency, "before_storyboard", lambda *a: [])
    monkeypatch.setattr(consistency, "after_storyboard", lambda *a: [after])
    assert g.door_conflicts({}, "S1", None) == []
    held = g.door_conflicts({}, "S1", {"shot_id": "S1"}, keyframe_fixes=False)
    assert [(f["code"], f["step"], f["fields"]) for f in held] == [(g.DOOR_CONFLICT, "step5", after["fields"])]
    assert calls == [{"keyframe_fixes": True}, {"keyframe_fixes": False}]


@pytest.mark.parametrize("outfit, has, lacks", [
    ("알파카 스웨터", {"sweater"}, {"coat", "jacket", "padded"}), ("검은 파카", {"padded", "coat"}, set()),
    ("정장 구두에 흰 셔츠", {"shirt"}, {"suit", "tie", "trousers"}), ("검은 정장", {"suit", "jacket"}, set()),
    ("a white shirt, never without a coat", {"shirt", "coat"}, set()),
    ("a white shirt, never a coat", {"shirt"}, {"coat"}), ("a white shirt without a coat", {"shirt"}, {"coat"}),
    ("재킷과 넥타이 없이 흰 셔츠", {"shirt"}, {"jacket", "tie"}), ("흰 셔츠에 재킷과 넥타이", {"shirt", "jacket", "tie"}, set()),
    ("재킷, 넥타이 없이", {"jacket"}, {"tie"}), ("재킷과 흰 셔츠, 넥타이 없이", {"jacket", "shirt"}, {"tie"}),
])
def test_an_approved_outfit_names_only_its_own_garments(outfit, has, lacks):
    families = g._families(outfit)
    assert has <= families and not lacks & families


@pytest.mark.parametrize("text, said", [
    ("미나는 엄마가 코트를 입고 있다고 느낀다.", set()),  # Mum's coat
    ("엄마가 미나가 입던 코트를 입고 있다.", set()),
    ("미나는 코트를 입고 싶어 한다.", set()), ("미나는 코트를 걸치고 싶다.", set()),
    ("미나가 같이 코트를 입고 나간다.", {("C_MINA", "coat")}),  # an adverb, not another subject
    ("미나는 코트를 입고 있다.", {("C_MINA", "coat")}),
    ("미나는 코트를 입고 있지 않다.", set()), ("미나는 코트를 걸치고 있지는 않다.", set()), ("미나는 코트를 입고 있지 못했다.", set()),
    ("미나는 코트를 입고 가고 싶다.", set()), ("미나는 코트를 입었으면 한다.", set()), ("미나는 코트를 입었다.", {("C_MINA", "coat")}),
    ("미나는 엄마는 코트를 입고 있다고 느낀다.", set()), ("미나는 민수도 코트를 입고 있다고 느낀다.", set()),
    ("엄마는 미나가 입던 코트를 입고 있다.", set()), ("민수도 미나가 아끼는 코트를 입고 있다.", set()),
    ("미나는 아직도 코트를 입고 있다.", {("C_MINA", "coat")}), ("미나가 사 준 코트를 입고 엄마가 웃는다.", set()),
    # A part of the garment or the body, or the weather, wears nothing.
    ("미나는 소매가 긴 드레스를 입고 있다.", {("C_MINA", "dress")}),
    ("미나는 어깨가 드러난 드레스를 입고 있다.", {("C_MINA", "dress")}),
    ("미나가 날씨가 추워 코트를 입고 있다.", {("C_MINA", "coat")}),
])
def test_a_garment_another_subject_wears_or_one_only_wished_for_is_not_hers(text, said):
    assert {(e, f) for e, f, _ in g.said_garments(text, PEOPLE)} == said


@pytest.mark.parametrize("text, said", [
    ("미나의 낡은 회색빛 후드티가 젖었다.", {("C_MINA", "hoodie")}),  # two words of colour or quality before it
    ("미나의 낡은 짙은 회색빛 후드티가 젖었다.", set()),  # three: too far to be hers
    ("정장을 입은 키 큰 남자가 서 있다.", {("C_JUN", "suit")}),
    ("정장을 입은 아주 아주 키가 큰 남자가 서 있다.", set()),  # the man is too far from the garment
    ("그녀의 원피스가 날린다.", {("C_MINA", "dress")}),
    ("The red dress Mina wears is new.", set()),  # the garment comes before anyone is named
    ("Minato wears a dress.", set()),  # a longer word is not her name
    ("Mina wears a dress. Mina's dress is red.", {("C_MINA", "dress")}),
])
def test_said_garments_edges(text, said):
    assert {(e, f) for e, f, _ in g.said_garments(text, PEOPLE)} == said


def test_said_garments_phrases_and_one_entry_per_person_and_garment():
    said = g.said_garments("미나의 낡은 후드티가 젖었다. 미나의 후드티.", PEOPLE)
    assert len(said) == 1 and said[0][2].startswith("미나의 낡은 후드티")
    said = g.said_garments("정장을 입은 남자가 서 있다.", PEOPLE)
    assert said == [("C_JUN", "suit", "정장을 입은 남자")]


def test_a_pronoun_needs_a_known_gender():
    people = [{"entity": "C_MINA", "names": ["Mina"], "gender": "unknown"}]
    assert g.said_garments("She wears a dress.", people) == []


@pytest.mark.parametrize("display, names", [(None, []), ({"ko": "  "}, []), ({"ko": 5}, []), ({"ko": "준"}, ["준"]),
                                            ({"ko": " 김미나 "}, ["김미나", "미나"]), ({"ko": "남궁미나"}, ["남궁미나"])])
def test_korean_names(display, names):
    assert g._ko_names(display) == names


def test_outfit_findings_name_both_texts_and_the_approved_outfit(monkeypatch):
    _looks(monkeypatch, {"C_MINA": "grey hoodie"})
    doc = _direction()
    doc["direction"]["shots"][0].update(entry_state="Mina wears a red dress and a red dress again.",
                                        acting=[{"instruction": "Mina, in a robe, waits."}, "junk"])
    frame = {"shot_id": "S1", "asset_ids": ["BG:L1"], "start_state": "Mina wears a red dress."}
    found = [f for f in _check(direction=doc, frame=frame)["findings"] if f["code"] == g.OUTFIT_CONFLICT]
    assert [(f["step"], f["family"], f["path"]) for f in found] == [
        ("step4", "dress", "direction.entry_state"), ("step4", "robe", "direction.acting[0]"),
        ("step5", "dress", "storyboard.start_state")]
    assert found[0]["message"] == (
        "Direction dresses Mina in dress ('dress') in S1, but the approved outfit is 'grey hoodie' and no story event "
        "changes it. Correct the text; if the outfit really changes, add that state at Step 3 and the event at Step 2.")
    assert found[2]["message"].startswith("The storyboard (05) dresses Mina in dress")


def test_the_end_of_a_shot_is_a_note_and_never_hides_a_hold(monkeypatch):
    _looks(monkeypatch, {"C_MINA": "grey hoodie"})
    doc = _direction()
    doc["direction"]["shots"][0].update(exit_state="Mina wears a coat.")
    result = _check(direction=doc)
    assert [(f["code"], f["level"]) for f in result["findings"]] == [(g.OUTFIT_LATER, g.NOTE)]
    assert result["status"] == g.PASS
    doc["direction"]["shots"][0].update(purpose="Mina wears a coat.")
    codes = [f["code"] for f in _check(direction=doc)["findings"]]
    assert codes == [g.OUTFIT_LATER, g.OUTFIT_CONFLICT]


def test_no_package_or_no_cast_no_outfit_check(monkeypatch):
    _looks(monkeypatch, {"C_MINA": "grey hoodie"})
    frame = {"shot_id": "S1", "asset_ids": ["BG:L1"], "start_state": "Mina wears a dress."}
    assert g.outfit_conflicts(_direction(), "S1", frame, _spec(), None) == []
    assert g.outfit_conflicts(_direction(), "S1", frame, _spec(cast=()), _package()) == []
    assert len(g.outfit_conflicts(_direction(), "S1", frame, _spec(), _package())) == 1


def test_a_record_gone_since_05_is_stale():
    earlier = {"versions": _check()["versions"]}
    package = _package()
    del package["lookup"]["C_MINA"]
    stale = [f for f in _check(package=package, earlier=earlier)["findings"] if f["code"] == g.STALE]
    assert stale[0]["subject"] == "chr_m" and stale[0]["now"] is None


def test_the_hold_message_uses_the_first_hold_not_a_note():
    note = g._finding(g.PLACE_LAYOUT_UNAPPROVED, "step3", "BG:L1", "n")
    hold = g._finding(g.OUTFIT_CONFLICT, "step4", "C_MINA", "Mina is in a dress.")
    message = g.hold_message({"findings": [note, hold]})
    assert message == (f"{g.ERROR}: {g.OUTFIT_CONFLICT}. Step 4 (Direction): Mina is in a dress. Nothing was drawn or "
                       "charged.")


@pytest.mark.parametrize("text, said", [
    # mutation triage G (2026-12-17): "garment + 입고 + name" is the subject's; only "입은/걸친/차림의 + name" is the name's
    ("미나가 코트를 입고 준이 웃는다.", {("C_MINA", "coat")}),
    # the coat is taken off: only the shirt is put on Jun
    ("코트를 벗고 셔츠를 입은 준이 들어온다.", {("C_JUN", "shirt")}),
    ("셔츠를 입은 준이 들어온다.", {("C_JUN", "shirt")}),
    ("정장 차림의 준이 들어온다.", {("C_JUN", "suit")}),
])
def test_a_korean_garment_goes_to_the_one_who_wears_it(text, said):
    assert {(e, f) for e, f, _ in g.said_garments(text, PEOPLE)} == said

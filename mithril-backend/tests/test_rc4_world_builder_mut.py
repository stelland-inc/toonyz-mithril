"""World builder, step-end mutation remediation (campaign on 0fd86f2f3): the room page's counts and stale list, a
height composed through the scene's states, picture stamping's edges, pack-set's linked entries, the newest Direction.
Invented data only (P6). Offline and $0.
"""

from __future__ import annotations

import copy

import pytest

from app.core import rc4_approved_look as look
from app.core import rc4_place_pack as pp
from app.core import rc4_room_page as page
from tests.test_rc4_world_builder import AC, AT, BED, MASTER, OWNER, SCRIPT, _pack

# --- the room page ---------------------------------------------------------------------------------------------------------


def test_the_page_lists_every_kind_and_counts_each_suggestion_once():
    pack = _pack()
    pack = pp.set_entry(pack, "zones", {"zoneId": "z1", "label": "a", "point": [1, 1], "lying": None, "leadsTo": None},
                        by=SCRIPT, at=AT)
    pack = pp.set_entry(pack, "items", {"objectId": "obj_bed", "itemId": "itm_pillow"}, by=SCRIPT, at=AT)
    pack = pp.set_entry(pack, "openings", {"openingId": "door_a", "objectId": None, "kind": "door", "label": "door",
                                           "span": [[4, 1], [4, 2]], "height": 2.0, "hinge": [4, 1], "swingInto": "here",
                                           "leadsTo": "outside", "stagingIds": []}, by=SCRIPT, at=AT)
    shown = page.pack_view(pack)
    assert {k: len(shown[k]) for k in ("openings", "objects", "zones", "bindings", "views", "items", "designs")} == {
        "openings": 1, "objects": 2, "zones": 1, "bindings": 1, "views": 1, "items": 1, "designs": 2}
    assert shown["suggested"] == 3 and all("by" not in e for e in shown["objects"])
    room_suggested = pp.set_entry(pack, "room", {"polygon": [[0, 0], [4, 0], [4, 5], [0, 5]], "height": 2.5},
                                  by=SCRIPT, at=AT)
    assert page.pack_view(room_suggested)["suggested"] == 4  # the layout itself is a suggestion too
    assert page.pack_view({**pack, "schema": "other"})["staleViews"] == []  # no pack to read: nothing stale


# --- heights through the scene's states -----------------------------------------------------------------------------------


def _package(facts, omitted=(), states=("st_adult",), member_states=None, approved=True):
    entry = {"kind": "person", "states": {s: {} for s in states}, "facts": facts, "omitted": list(omitted)}
    for s in states[1:]:
        entry["states"][s] = {"modifies": states[0], "appliesTo": "byId"}
    return {"lookup": {"C_A": {"recordKey": "chr_a", "stateKey": states[0], "approved": approved},
                       "C_T": {"recordKey": "chr_a", "stateKey": states[-1], "approved": approved}},
            "entries": {"chr_a": entry},
            "scenes": {"SC1": {"cast": [{"recordKey": "chr_a", "states": list(member_states or [])}]}}}


H = lambda n: {"ko": f"{n} cm", "en": f"{n} cm"}  # noqa: E731


def test_a_height_is_the_most_specific_layer_s_and_an_omitted_one_is_none():
    shared = _package({"shared.height": H(158)})
    assert look.height_of(shared, "C_A", "SC1") == "158 cm"
    two = ("st_adult", "st_tiny")
    tiny = _package({"shared.height": H(158), "states.st_tiny.height": H(12)}, states=two)
    assert look.height_of(tiny, "C_T", "SC1") == "12 cm" and look.height_of(tiny, "C_A", "SC1") == "158 cm"
    gone = _package({"shared.height": H(158)}, omitted=["states.st_tiny.height"], states=two)
    assert look.height_of(gone, "C_T", "SC1") is None  # the state says it has none: never the shared one
    own_only = _package({"states.st_adult.height": H(170)})
    assert look.height_of(own_only, "C_A", "SC1") == "170 cm"


@pytest.mark.parametrize("change", ["unapproved", "no_key", "no_entry", "not_person", "no_state", "no_scene",
                                    "not_in_scene", "bad_base", "blank"])
def test_no_height_unless_every_link_holds(change):
    pkg = _package({"shared.height": H(158)})
    item, entry = pkg["lookup"]["C_A"], pkg["entries"]["chr_a"]
    scene = "SC1"
    if change == "unapproved":
        item["approved"] = "yes"
    elif change == "no_key":
        item["recordKey"] = ""
    elif change == "no_entry":
        pkg["entries"] = {}
    elif change == "not_person":
        entry["kind"] = "prop"
    elif change == "no_state":
        item["stateKey"] = "st_other"
    elif change == "no_scene":
        scene = None
    elif change == "not_in_scene":
        pkg["scenes"]["SC1"]["cast"] = [{"recordKey": "chr_b"}]
    elif change == "bad_base":
        entry["states"]["st_adult"] = {"modifies": "st_adult"}
    elif change == "blank":
        entry["facts"]["shared.height"] = {"ko": " ", "en": "  "}
    assert look.height_of(pkg, "C_A", scene) is None
    assert look.height_of(_package({"shared.height": H(158)}), "C_A", "SC1") == "158 cm"


# --- stamping's edges -------------------------------------------------------------------------------------------------------


def test_a_previous_version_without_a_pack_or_of_another_schema_is_no_previous_layout():
    moved = pp.set_entry(_pack(), "objects", {**BED, "box": [0.3, 2.9, 1.3, 4.9]}, by=OWNER, at=AT)
    for previous in (None, "pack", {"schema": "rc4.place_pack.v0", "views": [MASTER]}):
        assert pp.stale_views(pp.read(pp.stamp_views(moved, previous))) == []


def test_only_a_previous_unstamped_picture_takes_the_previous_layout():
    previous = pp.stamp_views(_pack())  # stamped: it keeps its own stamp, never the previous version's
    moved = pp.set_entry(previous, "objects", {**BED, "box": [0.3, 2.9, 1.3, 4.9]}, by=OWNER, at=AT)
    other = {**MASTER, "viewId": "v_b", "imageRef": "https://cdn/b.png", "role": "view"}
    legacy = pp.set_entry(_pack(), "views", other, by=OWNER, at=AT)  # unstamped, held by the previous version
    now = pp.set_entry(moved, "views", other, by=OWNER, at=AT)
    stamped = {v["viewId"]: v["basis"]["layout"] for v in pp.stamp_views(now, legacy)["views"]}
    assert stamped["v_b"] == pp.layout_digest(pp.read(legacy))
    assert stamped["master"] == previous["views"][0]["basis"]["layout"]
    replaced = pp.set_entry(now, "views", {**other, "imageRef": "https://cdn/b2.png"}, by=OWNER, at=AT)
    assert {v["viewId"]: v["basis"]["layout"] for v in pp.stamp_views(replaced, legacy)["views"]}["v_b"] == \
        pp.layout_digest(pp.read(replaced))  # another picture under the same ID is new


def test_the_basis_kept_is_the_picture_s_own_and_a_script_never_says_who_is_in_it():
    stamped = pp.stamp_views(_pack())
    kept = pp.set_entry(stamped, "views", {**MASTER, "pose": {**MASTER["pose"], "yaw": 5.0}}, by=OWNER, at=AT)
    assert kept["views"][0]["basis"] == stamped["views"][0]["basis"]
    assert kept["views"][0]["basis"] is not stamped["views"][0]["basis"]  # a copy, never shared
    with pytest.raises(pp.PackError, match="PEOPLE_BY_SCRIPT"):
        pp.set_entry(_pack(), "views", {**MASTER, "peopleCheck": "pass"}, by=SCRIPT, at=AT)
    assert pp.set_entry(_pack(), "views", {**MASTER, "peopleCheck": None}, by=SCRIPT, at=AT)["views"][0]["origin"] == \
        pp.SUGGESTED
    with pytest.raises(pp.PackError, match="KIND"):
        pp.set_entry(_pack(), "nothing", {}, by=OWNER, at=AT)


def test_the_digest_reads_a_pack_and_nothing_else_and_whole_keeps_only_entries():
    assert pp.layout_digest(None) is None and pp.layout_digest("pack") is None
    assert len(pp.layout_digest(pp.read(_pack()))) == 16
    pack = _pack()
    pack["zones"] = ["not an entry"]
    assert pp.whole(pack)["zones"] == [] and pp.whole({**pack, "room": "x"})["room"] is None
    unordered = copy.deepcopy(pp.read(_pack()))
    unordered["objects"].reverse()
    unordered["designs"].reverse()
    assert pp.layout_digest(unordered) == pp.layout_digest(pp.read(_pack()))


@pytest.mark.parametrize("wall", [True, 1.0, "4"])
def test_a_wall_number_is_a_whole_number(wall):
    pack = _pack()
    pack["objects"] = [{**AC, "wall": wall, "origin": pp.DESIGN, "by": OWNER, "at": AT} if o["objectId"] == "obj_ac" else o
                       for o in pack["objects"]]
    assert {"code": "PACK_WALL", "id": "obj_ac", "wall": wall} in pp.wall_errors(pack)


# --- the routes --------------------------------------------------------------------------------------------------------------


def test_the_editor_reads_the_newest_direction_by_its_update_time(monkeypatch):
    from app.api.routes import rc4_room_records as route
    from app.services import rc4_fact_gate as service
    from tests.test_rc4_place_pack_routes import _with_suggested_pack, _Worlds

    api, key = _with_suggested_pack(monkeypatch)
    seen = []

    class Directions(_Worlds):
        async def list_directions(self, project_id, run_id):
            return [{"id": "old", "updatedAt": "2026-12-01"}, {"id": "new", "createdAt": "2026-12-09"},
                    {"id": "mid", "updatedAt": "2026-12-05"}]

    monkeypatch.setattr(route, "world_reader", lambda: Directions())
    monkeypatch.setattr(service, "staging_lists", lambda doc, places: seen.append((doc["id"], places)) or
                        {"zones": [{"zoneId": "z"}], "doors": []})
    out = api.get("/pack-staging", room_key=key, run_id="run1").json()
    assert seen == [("new", ["BG:L_ROOM"])] and out == {"direction": True, "directionSource": "newest",
                                                       "places": ["BG:L_ROOM"], "zones": [{"zoneId": "z"}],
                                                       "doors": []}


def test_linked_entries_are_each_checked_and_named_in_the_decision(monkeypatch):
    from tests.test_rc4_place_pack_routes import _builder, code

    api, key = _builder(monkeypatch)
    page_ = api.page(key)
    assert api.post("/pack-start", roomKey=key, decisions=page_["decisions"]).status_code == 200
    page_ = api.page(key)
    view = {"viewId": "v_s", "imageRef": "https://cdn.example/mithril/p1/backgrounds/b1/s.webp", "baseImageRef": None,
            "role": "view", "faces": None, "pose": {"x": 2, "y": 2, "z": 1.4, "yaw": 0, "hfov": 70}, "size": None,
            "crops": {}, "lookOnly": False, "peopleCheck": None}
    room = {"polygon": [[0, 0], [4, 0], [4, 3], [0, 3]], "height": 2.4}
    foreign = api.post("/pack-set", roomKey=key, decisions=page_["decisions"], kind="room", value=room,
                       also=[{"kind": "views", "value": {**view, "imageRef": "https://evil.example/x.webp"}}])
    assert (foreign.status_code, code(foreign)) == (422, "PICTURE_URL")  # a linked picture is checked like the first
    design = {"designId": "d_x", "name": "x", "category": "prop", "size": None, "material": None, "colour": None,
              "look": None, "front": None, "back": None, "reference": {"kind": "crop", "viewId": "v_s"}}
    ok = api.post("/pack-set", roomKey=key, decisions=page_["decisions"], kind="room", value=room,
                  also=[{"kind": "views", "value": view}, {"kind": "designs", "value": design}])
    assert ok.status_code == 200, ok.json()  # a crop reference names no address to check
    after = api.page(key)
    assert [v["viewId"] for v in after["pack"]["views"]] == ["v_s"] and after["pack"]["designs"][0]["designId"] == "d_x"
    many = api.post("/pack-set", roomKey=key, decisions=after["decisions"], kind="room", value=room,
                    also=[{"kind": "zones", "value": {}}] * 61)
    assert many.status_code == 422  # at most 60 linked entries

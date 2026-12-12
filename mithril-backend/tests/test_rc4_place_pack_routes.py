"""Slice 2 (D3, D8): the place pack on the room page: the owner accepts or removes the pending version's pack entries
(``POST /rc4-room-records/pack``) and approves the room with its pack through the existing decision, only with the room
records switch and the fact gate switch both on. The page shows the pack without any writer's account ID.

The routes as production mounts them, on the in-process Firestore of the room-record route tests. Invented data; offline,
$0.
"""

from __future__ import annotations

import asyncio
import copy

from tests.test_rc4_room_records_routes import OWNER, REF, STRANGER, Api, code

AT = "2026-12-10T10:00:00+07:00"
SCRIPT = "script:world_import"
ROOM = {"polygon": [[0, 0], [4, 0], [4, 3], [0, 3]], "height": 2.5}
VIEW = {"viewId": "master", "imageRef": "https://cdn/room.png", "baseImageRef": None, "role": "master", "faces": None,
        "pose": {"x": 2, "y": 0.3, "z": 1.3, "yaw": 0, "hfov": 70}, "size": [1280, 720], "crops": {},
        "lookOnly": False, "peopleCheck": None}


def _with_suggested_pack(monkeypatch, *, gate=True):
    # asyncio.run, not get_event_loop(): an earlier test in the same process may have closed and cleared the main
    # thread's loop (the phase gate of 2026-12-11 failed these tests in the full suite only)
    api = Api(monkeypatch)
    monkeypatch.setattr(api.settings, "rc4_fact_gate_enabled", gate)
    key = api.imported()
    page = api.page(key)
    ops = [{"op": "pack_start", "frameId": "frm_room"},
           {"op": "pack_set", "kind": "room", "value": ROOM},
           {"op": "pack_set", "kind": "bindings", "value": {"assetId": "BG:L_ROOM"}},
           {"op": "pack_set", "kind": "views", "value": VIEW},
           {"op": "pack_set", "kind": "zones", "value": {"zoneId": "zone_a", "label": None, "point": [1, 1], "lying": None,
                                                         "leadsTo": None}}]
    asyncio.run(api.store.submit(
        "projects/p1", key, "change", by=SCRIPT, at=AT, request_id="req_script_1",
        args={"ops": ops, "decisions": page["decisions"], "reason": "a world import suggests"},
        client={"clientId": "internal", "clientIdSource": "server"}))
    return api, key


def test_the_page_shows_the_pack_with_origins_and_no_writer(monkeypatch):
    api, key = _with_suggested_pack(monkeypatch)
    page = api.page(key)
    pack = page["pack"]
    assert pack["suggested"] == 4 and pack["views"][0]["origin"] == "suggested"
    assert all("by" not in e for kind in ("views", "bindings", "zones") for e in pack[kind]) and "by" not in pack["room"]


def test_the_owner_accepts_the_pack_and_approves_the_room_with_it(monkeypatch):
    api, key = _with_suggested_pack(monkeypatch)
    page = api.page(key)
    one = api.post("/pack", roomKey=key, decisions=page["decisions"], action="accept", kind="views", entryId="master")
    assert one.status_code == 200, one.json()
    page = api.page(key)
    assert page["pack"]["views"][0]["origin"] == "design" and page["pack"]["suggested"] == 3
    rest = api.post("/pack", roomKey=key, decisions=page["decisions"], action="accept_all")
    assert rest.status_code == 200, rest.json()
    page = api.page(key)
    assert page["pack"]["suggested"] == 0
    again = api.post("/pack", roomKey=key, decisions=page["decisions"], action="accept_all")
    assert (again.status_code, code(again)) == (409, "NOTHING_TO_ACCEPT")
    page = api.page(key)  # the record's own suggestions (the imported room), as the room page decides them
    for q in page["questions"]:
        page = api.page(key)
        assert api.post("/answer-count", roomKey=key, decisions=page["decisions"], questionId=q["questionId"],
                        keep=q["objects"][:1]).status_code == 200
    for wall in ("N", "E", "S", "W"):
        page = api.page(key)
        if page["walls"]["NESW".index(wall)]["accept"]:
            assert api.post("/accept-wall", roomKey=key, decisions=page["decisions"], wall=wall).status_code == 200
    page = api.page(key)
    api.ref = REF
    resp = api.post("/approve", roomKey=key, decisions=page["decisions"], version=page["pending"], reason="checked")
    assert resp.status_code == 200, resp.json()
    read = api.store.approved_room
    approved = asyncio.run(read("projects/p1", key))
    assert approved["state"] == "approved" and approved["pack"]["views"][0]["imageRef"] == VIEW["imageRef"]
    assert approved["approval"]["by"] == f"owner:{OWNER}"


def test_the_pack_and_the_decisions_wait_for_both_switches(monkeypatch):
    api, key = _with_suggested_pack(monkeypatch, gate=False)
    page = api.page(key)
    assert page["available"] == {"approve": False, "discard": False}
    resp = api.post("/pack", roomKey=key, decisions=page["decisions"], action="accept_all")
    assert (resp.status_code, code(resp)) == (409, "not_available_yet")
    resp = api.post("/approve", roomKey=key, decisions=page["decisions"], version=page["pending"], reason="x")
    assert (resp.status_code, code(resp)) == (409, "not_available_yet")


def test_only_the_project_s_owner_decides_the_pack(monkeypatch):
    api, key = _with_suggested_pack(monkeypatch)
    page = api.page(key)
    resp = api.as_user(STRANGER).post("/pack", roomKey=key, decisions=page["decisions"], action="accept_all")
    assert resp.status_code in (403, 404)
    assert api.as_user(OWNER).page(key)["pack"]["suggested"] == 4  # nothing was written


def test_a_bad_pack_decision_is_refused(monkeypatch):
    api, key = _with_suggested_pack(monkeypatch)
    page = api.page(key)
    resp = api.post("/pack", roomKey=key, decisions=page["decisions"], action="accept", kind="views", entryId="nope")
    assert resp.status_code == 422 and code(resp) == "NO_ENTRY"
    resp = api.post("/pack", roomKey=key, decisions=page["decisions"], action="approve")
    assert resp.status_code == 422


# --- review H5: building a pack in the product ---------------------------------------------------------------------------

WORLD = {"schema": "rc4.world.v1", "placeKey": "BG:L_ROOM", "status": "approved",
         "rooms": [{"roomId": "studio", "label": "studio", "height": 2.4,
                    "polygon": [[0, 0], [4, 0], [4, 3], [0, 3]]},
                   {"roomId": "corridor", "label": "corridor", "height": 2.4,
                    "polygon": [[4, 0], [8, 0], [8, 1.5], [4, 1.5]]}],
         "openings": [{"openingId": "door_front", "kind": "door", "label": "front door", "rooms": ["studio", "corridor"],
                       "span": [[4, 0.3], [4, 1.2]], "height": 2.0, "hinge": [4, 1.2], "swingInto": "corridor",
                       "stagingIds": ["door_front"]}],
         "objects": [{"objectId": "bed", "label": "bed", "room": "studio", "box": [0, 1.5, 1.2, 3], "z": [0, 0.5]},
                     {"objectId": "air_conditioner", "label": "ac", "room": "studio", "box": [1, 2.9, 2, 3],
                      "z": [2, 2.3]}],
         "zones": [{"zoneId": "zone_bed", "label": "the bed", "room": "studio", "at": [1.5, 2.2]}],
         "pictures": [{"pictureId": "master", "room": "studio", "imageKey": "backgrounds/b1/m.webp",
                       "pose": {"x": 2, "y": 0.3, "z": 1.3, "yaw": 0, "hfov": 70}, "size": [1280, 720],
                       "crops": {"bed": [0, 300, 400, 720]}},
                      {"pictureId": "hall_in", "room": "corridor", "imageRef": "https://cdn.example/rc3/p1/world/hall.png",
                       "pose": {"x": 7, "y": 0.8, "z": 1.4, "yaw": 270, "hfov": 90}, "size": [1280, 720]}]}


class _Worlds:
    async def get_world_record(self, project_id, key):
        return copy.deepcopy(WORLD) if key == WORLD["placeKey"] else None

    async def list_world_records(self, project_id):
        return [copy.deepcopy(WORLD)]

    async def list_backgrounds(self, project_id):
        return [{"id": "b1", "name": "the studio", "matchedLocationId": "L_ROOM", "angles": [{"imageRef": "https://x/a.png"}]},
                {"id": "b2", "name": "no picture yet", "matchedLocationId": "L_NONE", "angles": []}]


def _builder(monkeypatch, gate=True):
    from app.api.routes import rc4_room_records as route

    api = Api(monkeypatch)
    monkeypatch.setattr(api.settings, "rc4_fact_gate_enabled", gate)
    monkeypatch.setattr(api.settings, "cloudfront_domain", "cdn.example")
    monkeypatch.setattr(route, "world_reader", lambda: _Worlds())
    from app.services import s3

    monkeypatch.setattr(s3, "get_settings", lambda: api.settings)  # the trusted picture hosts (re-review N-3)
    return api, api.imported()


def test_the_measured_layouts_are_listed_by_their_rooms(monkeypatch):
    api, _key = _builder(monkeypatch)
    out = api.get("/pack-sources")
    assert out.status_code == 200 and out.json()["sources"] == [{"placeKey": "BG:L_ROOM", "rooms": [
        {"worldRoomId": "studio", "label": "studio"}, {"worldRoomId": "corridor", "label": "corridor"}]}]
    assert out.json()["backgrounds"] == [{"assetId": "BG:L_ROOM", "name": "the studio"}]  # re-review N-2


def test_an_import_suggests_the_room_s_layout_and_names_every_connected_space(monkeypatch):
    api, key = _builder(monkeypatch)
    page = api.page(key)
    unmapped = api.post("/pack-import", roomKey=key, decisions=page["decisions"], placeKey="BG:L_ROOM",
                        worldRoomId="studio")
    assert (unmapped.status_code, code(unmapped)) == (422, "UNMAPPED")
    hall = api.post("/new-space", name="the corridor")
    assert hall.status_code == 200, hall.json()
    hall_key = hall.json()["roomKey"]
    assert api.page(hall_key)["name"]["value"] == {"en": "the corridor"}
    page = api.page(key)
    done = api.post("/pack-import", roomKey=key, decisions=page["decisions"], placeKey="BG:L_ROOM",
                    worldRoomId="studio", linked={"corridor": hall_key})
    assert done.status_code == 200, done.json()
    pack = api.page(key)["pack"]
    assert pack["suggested"] > 0 and {e["origin"] for e in pack["views"]} == {"suggested"}
    assert pack["views"][0]["imageRef"] == "https://cdn.example/mithril/p1/backgrounds/b1/m.webp"
    assert pack["openings"][0]["leadsTo"] == hall_key and pack["openings"][0]["label"] == "front door"
    assert {o["objectId"] for o in pack["objects"]} == {"obj_bed"}  # the two air conditioners: no single match
    # review M1: accepting all leaves the pictures, each is accepted alone
    page = api.page(key)
    assert api.post("/pack", roomKey=key, decisions=page["decisions"], action="accept_all").status_code == 200
    pack = api.page(key)["pack"]
    assert pack["suggested"] == 1 and pack["views"][0]["origin"] == "suggested"
    page = api.page(key)
    assert api.post("/pack", roomKey=key, decisions=page["decisions"], action="accept", kind="views",
                    entryId="master").status_code == 200
    assert api.page(key)["pack"]["suggested"] == 0
    page = api.page(key)
    again = api.post("/pack-import", roomKey=key, decisions=page["decisions"], placeKey="BG:L_ROOM",
                     worldRoomId="studio", linked={"corridor": hall_key})
    assert (again.status_code, code(again)) == (409, "NOTHING_TO_IMPORT")  # decided entries are never overwritten


def test_the_owner_sets_an_entry_as_their_design(monkeypatch):
    api, key = _with_suggested_pack(monkeypatch)
    page = api.page(key)
    out = api.post("/pack-set", roomKey=key, decisions=page["decisions"], kind="zones",
                   value={"zoneId": "zone_b", "label": "by the window", "point": [3, 2], "lying": None, "leadsTo": None})
    assert out.status_code == 200, out.json()
    zones = {z["zoneId"]: z for z in api.page(key)["pack"]["zones"]}
    assert zones["zone_b"]["origin"] == "design" and zones["zone_b"]["label"] == "by the window"
    page = api.page(key)
    bad = api.post("/pack-set", roomKey=key, decisions=page["decisions"], kind="zones", value={"zoneId": "z"})
    assert bad.status_code == 422


def test_building_a_pack_is_the_owner_s_and_waits_for_both_switches(monkeypatch):
    api, key = _builder(monkeypatch, gate=False)
    page = api.page(key)
    for path, body in (("/pack-import", {"roomKey": key, "decisions": page["decisions"], "placeKey": "BG:L_ROOM",
                                         "worldRoomId": "studio"}),
                       ("/new-space", {"name": "x"}),
                       ("/pack-set", {"roomKey": key, "decisions": page["decisions"], "kind": "room",
                                      "value": {"polygon": [[0, 0], [1, 0], [1, 1]], "height": 2.4}})):
        out = api.post(path, **body)
        assert (out.status_code, code(out)) == (409, "not_available_yet"), path
    api2, key2 = _builder(monkeypatch)
    page = api2.page(key2)
    out = api2.as_user(STRANGER).post("/pack-import", roomKey=key2, decisions=page["decisions"], placeKey="BG:L_ROOM",
                                      worldRoomId="studio", linked={"corridor": "room_x"})
    assert out.status_code in (403, 404)
    assert api2.as_user(STRANGER).post("/new-space", name="x").status_code in (403, 404)


def test_a_bad_entry_kind_is_refused_before_the_store(monkeypatch):
    api, key = _with_suggested_pack(monkeypatch)
    page = api.page(key)
    out = api.post("/pack", roomKey=key, decisions=page["decisions"], action="accept", kind="schema", entryId="x")
    assert out.status_code == 422  # review L1: never a 500


# --- re-review R-1 / R-8: a pack started and filled by hand ----------------------------------------------------------------


def test_the_owner_starts_a_layout_by_hand_and_adds_a_picture_of_this_project(monkeypatch):
    api, key = _builder(monkeypatch)
    page = api.page(key)
    assert api.post("/pack-set", roomKey=key, decisions=page["decisions"], kind="room",
                    value={"polygon": [[0, 0], [4, 0], [4, 3], [0, 3]], "height": 2.4}).status_code == 409  # no pack yet
    started = api.post("/pack-start", roomKey=key, decisions=page["decisions"])
    assert started.status_code == 200, started.json()
    page = api.page(key)
    assert page["pack"]["frameId"].startswith("frm_") and page["pack"]["room"] is None
    twice = api.post("/pack-start", roomKey=key, decisions=page["decisions"])
    assert (twice.status_code, code(twice)) == (409, "PACK_TWICE")
    assert api.post("/pack-set", roomKey=key, decisions=page["decisions"], kind="room",
                    value={"polygon": [[0, 0], [4, 0], [4, 3], [0, 3]], "height": 2.4}).status_code == 200
    view = {"viewId": "v_south", "imageRef": "https://cdn.example/mithril/p1/backgrounds/b1/south.webp",
            "baseImageRef": None, "role": "view", "faces": None,
            "pose": {"x": 2, "y": 2.7, "z": 1.4, "yaw": 180, "hfov": 70}, "size": None, "crops": {},
            "lookOnly": False, "peopleCheck": None}
    page = api.page(key)
    foreign = api.post("/pack-set", roomKey=key, decisions=page["decisions"], kind="views",
                       value={**view, "imageRef": "https://cdn.example/mithril/other_project/x.webp"})
    assert (foreign.status_code, code(foreign)) == (422, "PICTURE_URL")  # review R-8: another project's picture
    elsewhere = api.post("/pack-set", roomKey=key, decisions=page["decisions"], kind="views",
                         value={**view, "imageRef": "https://evil.example/mithril/p1/x.webp"})
    assert (elsewhere.status_code, code(elsewhere)) == (422, "PICTURE_URL")
    nested = api.post("/pack-set", roomKey=key, decisions=page["decisions"], kind="views",
                      value={**view, "imageRef": "https://cdn.example/mithril/other/p1/x.webp"})
    assert (nested.status_code, code(nested)) == (422, "PICTURE_URL")  # re-review N-3: the project's own folder
    monkeypatch.setattr(api.settings, "pictures_bucket", "pics")
    bucket = api.post("/pack-set", roomKey=key, decisions=page["decisions"], kind="views",
                      value={**view, "viewId": "v_bucket",
                             "imageRef": f"https://pics.s3.{api.settings.aws_region}.amazonaws.com/mithril/p1/b.webp"})
    assert bucket.status_code == 200, bucket.json()  # the pictures bucket's address is the project's own picture too
    page = api.page(key)
    own = api.post("/pack-set", roomKey=key, decisions=page["decisions"], kind="views", value=view)
    assert own.status_code == 200, own.json()
    pack = api.page(key)["pack"]
    assert pack["room"]["origin"] == "design" and {v["origin"] for v in pack["views"]} == {"design"}
    page = api.page(key)
    bound = api.post("/pack-set", roomKey=key, decisions=page["decisions"], kind="bindings",
                     value={"assetId": "BG:L_ROOM"})
    assert bound.status_code == 200 and api.page(key)["pack"]["bindings"][0]["assetId"] == "BG:L_ROOM"


def test_a_connected_space_joins_the_layout_of_its_place(monkeypatch):
    api, key = _builder(monkeypatch)
    page = api.page(key)
    assert api.post("/pack-start", roomKey=key, decisions=page["decisions"]).status_code == 200
    frame = api.page(key)["pack"]["frameId"]
    hall_key = api.post("/new-space", name="the corridor").json()["roomKey"]
    hall = api.page(hall_key)
    none = api.post("/pack-start", roomKey=hall_key, decisions=hall["decisions"], joinRoomKey="room_nowhere")
    assert (none.status_code, code(none)) == (409, "NO_PACK")
    joined = api.post("/pack-start", roomKey=hall_key, decisions=hall["decisions"], joinRoomKey=key)
    assert joined.status_code == 200, joined.json()
    assert api.page(hall_key)["pack"]["frameId"] == frame


# --- world builder: the Direction's spots and doors, and confirming a picture ----------------------------------------------


def test_the_editor_lists_the_direction_s_spots_and_doors_of_this_place(monkeypatch):
    from app.api.routes import rc4_room_records as route

    api, key = _with_suggested_pack(monkeypatch)

    class Directions(_Worlds):
        def __init__(self, docs):
            self.docs = docs

        async def list_directions(self, project_id, run_id):
            return self.docs

    monkeypatch.setattr(route, "world_reader", lambda: Directions([]))
    out = api.get("/pack-staging", room_key=key, run_id="run1")
    assert out.status_code == 200 and out.json() == {"direction": False, "directionSource": None,
                                                      "places": ["BG:L_ROOM"], "zones": [], "doors": []}
    monkeypatch.setattr(route, "world_reader", lambda: Directions([{"id": "d1", "updatedAt": "1", "direction": {}}]))
    assert api.get("/pack-staging", room_key=key, run_id="run1").json()["direction"] is True
    assert api.get("/pack-staging", room_key="room_nothing", run_id="run1").status_code == 404


def test_the_owner_confirms_a_stale_picture(monkeypatch):
    api, key = _with_suggested_pack(monkeypatch)
    page = api.page(key)
    out = api.post("/pack-confirm", roomKey=key, decisions=page["decisions"], viewId="master")
    assert out.status_code == 200, out.json()
    page = api.page(key)
    missing = api.post("/pack-confirm", roomKey=key, decisions=page["decisions"], viewId="nothing")
    assert missing.status_code == 422
    api2, key2 = _with_suggested_pack(monkeypatch, gate=False)
    page = api2.page(key2)
    off = api2.post("/pack-confirm", roomKey=key2, decisions=page["decisions"], viewId="master")
    assert (off.status_code, code(off)) == (409, "not_available_yet")


def test_a_design_and_the_entries_it_goes_with_are_one_change(monkeypatch):
    """World builder review H2: a design and the entries written with it (``also``) are one new version, all or none;
    a design's reference picture is one of this project's own (review M4); a design is accepted or removed alone."""
    api, key = _builder(monkeypatch)
    page = api.page(key)
    assert api.post("/pack-start", roomKey=key, decisions=page["decisions"]).status_code == 200
    page = api.page(key)
    design = {"designId": "d_desk", "name": "desk", "category": "furniture", "size": {"w": 1.2, "d": 0.6, "h": 0.75},
              "material": None, "colour": None, "look": None, "front": None, "back": None,
              "reference": {"kind": "picture", "imageRef": "https://cdn.example/mithril/p1/backgrounds/b1/desk.webp"}}
    room = {"polygon": [[0, 0], [4, 0], [4, 3], [0, 3]], "height": 2.4}
    out = api.post("/pack-set", roomKey=key, decisions=page["decisions"], kind="room", value=room,
                   also=[{"kind": "designs", "value": design}])
    assert out.status_code == 200, out.json()
    after = api.page(key)
    assert after["decisions"] == page["decisions"] + 1  # one change
    assert after["pack"]["room"]["origin"] == "design" and after["pack"]["designs"][0]["designId"] == "d_desk"
    foreign = api.post("/pack-set", roomKey=key, decisions=after["decisions"], kind="designs",
                       value={**design, "reference": {"kind": "picture",
                                                      "imageRef": "https://cdn.example/mithril/other/x.webp"}})
    assert (foreign.status_code, code(foreign)) == (422, "PICTURE_URL")
    half = api.post("/pack-set", roomKey=key, decisions=after["decisions"], kind="designs", value={**design, "name": "x"},
                    also=[{"kind": "room", "value": {"polygon": [[0, 0], [1, 1], [1, 0], [0, 1]], "height": 2.4}}])
    assert half.status_code == 422  # the outline crosses itself: neither entry is written
    assert api.page(key)["pack"]["designs"][0]["name"] == "desk"
    removed = api.post("/pack", roomKey=key, decisions=after["decisions"], action="remove", kind="designs",
                       entryId="d_desk")
    assert removed.status_code == 200, removed.json()
    assert api.page(key)["pack"]["designs"] == []

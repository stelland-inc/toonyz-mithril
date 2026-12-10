"""Slice 2 (D3, D8): the place pack on the room page: the owner accepts or removes the pending version's pack entries
(``POST /rc4-room-records/pack``) and approves the room with its pack through the existing decision, only with the room
records switch and the fact gate switch both on. The page shows the pack without any writer's account ID.

The routes as production mounts them, on the in-process Firestore of the room-record route tests. Invented data; offline,
$0.
"""

from __future__ import annotations

from tests.test_rc4_room_records_routes import OWNER, REF, STRANGER, Api, code

AT = "2026-12-10T10:00:00+07:00"
SCRIPT = "script:world_import"
ROOM = {"polygon": [[0, 0], [4, 0], [4, 3], [0, 3]], "height": 2.5}
VIEW = {"viewId": "master", "imageRef": "https://cdn/room.png", "baseImageRef": None, "role": "master", "faces": None,
        "pose": {"x": 2, "y": 0.3, "z": 1.3, "yaw": 0, "hfov": 70}, "size": [1280, 720], "crops": {},
        "lookOnly": False, "peopleCheck": "pass"}


def _with_suggested_pack(monkeypatch, *, gate=True):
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
    import asyncio

    asyncio.get_event_loop().run_until_complete(api.store.submit(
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
    import asyncio

    approved = asyncio.get_event_loop().run_until_complete(read("projects/p1", key))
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

"""RC4 E2-4b (R-C): ``POST /rc3-bible/views/read`` and the reads in ``GET /rc3-bible/views``, mounted as production
mounts them, on the in-process fake Firestore. The provider steps are faked and a sentinel fails any real provider call.
"""

import asyncio

import pytest

from app.core import rc3_bible_read as bible_read
from app.services import credits
from app.services import rc3_bible_placement as placement
from tests.test_rc3_bible_view_routes import OWNER, STRANGER, ViewsApi, _code, _select

READ_USD = bible_read.read_estimate(credits.TOKEN_PRICING["gemini-3.5-flash-lite"])
REPLY = {"elements": [{"element": "desk", "identity": "light wooden desk", "wall": "far"},
                      {"element": "door", "identity": "white door", "wall": "left"},
                      {"element": "office chair", "identity": "black office chair", "wall": "far"}],
         "light": "afternoon sun"}


class ReadApi(ViewsApi):
    def __init__(self, monkeypatch, read_reply=REPLY, read_error=None, **kw):
        super().__init__(monkeypatch, **kw)
        self.reads = []

        async def read(plan, *, api_key, owner_uid, root, request_id):
            self.reads.append({"plan": plan, "owner": owner_uid, "root": root, "request": request_id})
            if read_error:
                raise placement.ViewProviderError(read_error, "blocked", 0.001)
            return {"reply": read_reply, "costUsd": 0.0021}

        monkeypatch.setattr(placement, "read", read)

    def read(self, view_id, request_id, confirm=READ_USD):
        return self.client.post("/api/v1/rc3-bible/views/read", json={**self.where(), "viewId": view_id,
                                                                      "requestId": request_id,
                                                                      "confirmCostUsd": confirm})


def _approved_east(api):
    view_id = api.draw("E", "req-draw-east").json()["viewId"]
    assert api.check(view_id, "req-check-east").status_code == 200
    resp = api.decide("approve_view", view_id, "req-approve-east")
    assert resp.status_code == 200, resp.json()
    return view_id


@pytest.fixture
def api(monkeypatch):
    a = ReadApi(monkeypatch)
    asyncio.run(_select(a))
    return a


def test_the_read_route_does_not_exist_unless_the_views_flag_is_on(monkeypatch):
    a = ReadApi(monkeypatch, views=False)
    resp = a.read("view_x", "req-read-0001")
    assert resp.status_code == 404 and _code(resp) == "not_found" and a.reads == []


def test_the_owner_reads_an_approved_view_once_and_sees_its_suggestions(api):
    view_id = _approved_east(api)
    resp = api.read(view_id, "req-read-east")
    out = resp.json()
    assert resp.status_code == 200, out
    assert (out["state"], out["readId"], out["cached"], out["elements"], out["costUsd"]) == (
        "done", "req-read-east", False, 3, 0.0021)
    [call] = api.reads
    assert call["plan"]["model"] == "gemini-3.5-flash-lite" and call["plan"]["promptVersion"] == placement.PROMPT.version
    assert call["owner"] == OWNER and call["root"] == api.r.root and call["plan"]["payload"]["notes"] == ""
    views = api.views().json()
    read = views["reads"][view_id]
    assert (read["readId"], read["faces"], read["light"], read["model"]) == (
        "req-read-east", "E", "afternoon sun", "gemini-3.5-flash-lite")
    assert [(s["kind"], s["element"], s["against"]) for s in read["suggestions"]] == [
        ("confirmed", "desk", "E"), ("confirmed", "door", "N"), ("new", "office chair", "E")]
    assert "suggestions" not in api.r.db.docs[f"{api.r.env_path}/views/{view_id}/reads/req-read-east"]
    assert views["models"]["readUsd"] == READ_USD


def test_the_same_image_is_not_read_twice_and_a_repeat_replays(api):
    view_id = _approved_east(api)
    api.read(view_id, "req-read-east")
    again = api.read(view_id, "req-read-again")
    assert again.status_code == 200 and again.json()["cached"] is True and again.json()["readId"] == "req-read-east"
    replay = api.read(view_id, "req-read-east")
    assert replay.status_code == 200 and replay.json()["replayed"] is True
    assert len(api.reads) == 1  # one paid call in all


def test_a_read_needs_the_estimate_confirmed_the_owner_and_an_approved_view(api):
    view_id = _approved_east(api)
    resp = api.read(view_id, "req-read-east", confirm=0.5)
    assert resp.status_code == 409 and _code(resp) == "cost_changed" and resp.json()["detail"]["estimateUsd"] == READ_USD
    assert api.as_user(STRANGER).read(view_id, "req-read-east").status_code == 403
    api.as_user(OWNER)
    draft = api.draw("S", "req-draw-south", note="a plain wall").json()["viewId"]
    resp = api.read(draft, "req-read-south")
    assert resp.status_code == 422 and _code(resp) == "VIEW_NOT_APPROVED"
    resp = api.read("view_nope", "req-read-nope")
    assert resp.status_code == 404 and _code(resp) == "NO_VIEW"
    assert api.reads == []


def test_a_read_and_a_check_never_share_a_request(api):
    view_id = _approved_east(api)
    resp = api.read(view_id, "req-check-east")  # the check's requestId, with the same body fields
    assert resp.status_code == 409 and _code(resp) == "request_mismatch" and api.reads == []


def test_a_frozen_room_still_reads(monkeypatch):
    a = ReadApi(monkeypatch)
    asyncio.run(_select(a))
    view_id = _approved_east(a)
    frozen = ReadApi(monkeypatch, frozen=f"{a.r.root}/environments/{a.r.env_id}/rooms/{a.r.room_id}")
    frozen.r = a.r
    resp = frozen.read(view_id, "req-read-frozen")
    assert resp.status_code == 200 and resp.json()["state"] == "done" and len(frozen.reads) == 1


def test_a_failed_read_is_recorded_with_what_it_cost(monkeypatch):
    a = ReadApi(monkeypatch, read_error="provider_error")
    asyncio.run(_select(a))
    view_id = _approved_east(a)
    resp = a.read(view_id, "req-read-east")
    assert resp.status_code == 502 and _code(resp) == "provider_error" and resp.json()["detail"]["costUsd"] == 0.001
    request = a.r.db.docs[f"{a.r.room_path}/viewRequests/req-read-east"]
    assert request["state"] == "failed" and not any("/reads/" in p for p in a.r.db.docs)
    replay = a.read(view_id, "req-read-east")
    assert replay.status_code == 200 and replay.json()["state"] == "failed" and len(a.reads) == 1

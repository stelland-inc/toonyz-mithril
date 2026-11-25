"""RC4 E2-4b (R-D, S-1): read suggestions the owner takes into the wall-order edit, saved through the existing
``edit_draft_objects`` / ``propose_objects`` decisions. Taken as suggested, an object is ``confidence: read``; changed
further, it is ``measured``; a hint that names no suggestion it takes is refused. Fake Firestore; no provider.
"""

import asyncio

import pytest

from app.core import rc3_bible_layout as layout
from app.core import rc3_bible_read as bible_read
from app.core.rc3_bible_bindings import BindingError
from tests.test_rc3_bible_read import narin
from tests.test_rc3_bible_read_routes import ReadApi, _approved_east
from tests.test_rc3_bible_transactions import Room
from tests.test_rc3_bible_view_routes import _code, _select
from tests.test_rc3_bible_view_transactions import (
    begin,
    checked,
    decide_view,
    drawn,
    finish,
    selected,
)

# Facing E: far E, left N. The test room has the door on N, the desk on E and the bed on W.
REPLY = {"elements": [{"element": "office chair", "identity": "black office chair", "wall": "far"},
                      {"element": "door", "identity": "white door", "wall": "left"},
                      {"element": "bed", "identity": "single bed", "wall": "far"}], "light": "day"}


async def read_east(r):
    started, _ = await drawn(r)
    view_id = started["plan"]["viewId"]
    await checked(r, view_id)
    await decide_view(r, "approve_view", "req-approve-east", viewId=view_id)
    await begin(r, "read_view", "req-read-east", viewId=view_id, promptVersion="v1")
    await finish(r, "req-read-east", reply=REPLY, cost_usd=0.002)
    return view_id


def current(r):
    return r.db.docs[f"{r.room_path}/versions/{r.room['currentVersion']}"]


def taken(r, view_id, moved_chair=False, chair_index=0):
    """The editor's objects after taking the chair (new, end of E) and the bed (moved W to E) from the read."""
    hint = {"viewId": view_id, "readId": "req-read-east"}
    items = [{"objectId": "obj_door", "against": "N", "order": 1},
             {"objectId": "obj_desk", "against": "E", "order": 1},
             {"objectId": "obj_bed", "against": "E", "order": 3, "fromRead": {**hint, "index": 2}},
             {"name": "office chair", "category": "furniture", "description": "black office chair", "against": "E",
              "order": 2, "fromRead": {**hint, "index": chair_index}}]
    if moved_chair:
        items[3]["moved"] = True
    return items


def by_id(version):
    return {o["objectId"]: o for o in version["objects"]}


@pytest.mark.asyncio
async def test_suggestions_taken_into_a_draft_edit_are_saved_as_read_with_the_read_as_source():
    r = await selected()
    view_id = await read_east(r)
    read = r.db.docs[f"{r.env_path}/views/{view_id}/reads/req-read-east"]
    kinds = [(s["kind"], s["element"], s["against"], s.get("order")) for s in bible_read.suggestions(read, current(r))]
    assert kinds == [("new", "office chair", "E", 2), ("confirmed", "door", "N", None), ("conflict", "bed", "E", 3)]
    out = await r.decide("edit_draft_objects", 1, "req-edit-read", objects=taken(r, view_id))
    assert out["decision"]["kind"] == "edit_layout"
    saved = by_id(current(r))
    source = f"read:{view_id}/req-read-east"
    chair = next(o for o in saved.values() if o["name"] == "office chair")
    assert (chair["confidence"], chair["source"], chair["against"], chair["order"]) == ("read", source, "E", 2)
    assert (saved["obj_bed"]["confidence"], saved["obj_bed"]["source"], saved["obj_bed"]["against"]) == (
        "read", source, "E")
    assert saved["obj_door"]["confidence"] == saved["obj_desk"]["confidence"] == "inferred"  # untouched
    assert not any("fromRead" in o or "moved" in o for o in saved.values())  # hints are never stored


@pytest.mark.asyncio
async def test_a_suggestion_changed_further_is_measured():
    r = await selected()
    view_id = await read_east(r)
    await r.decide("edit_draft_objects", 1, "req-edit-moved", objects=taken(r, view_id, moved_chair=True))
    chair = next(o for o in current(r)["objects"] if o["name"] == "office chair")
    assert chair["confidence"] == "measured" and chair["source"].startswith("owner:")


@pytest.mark.asyncio
async def test_a_hint_that_names_no_suggestion_it_takes_is_refused_and_nothing_is_saved():
    r = await selected()
    view_id = await read_east(r)
    before = r.room["currentVersion"]
    with pytest.raises(BindingError, match="READ_HINT"):  # element 1 is the confirmed door, not a new chair
        await r.decide("edit_draft_objects", 1, "req-edit-forged", objects=taken(r, view_id, chair_index=1))
    missing = taken(r, view_id)
    missing[3]["fromRead"] = {"viewId": view_id, "readId": "req-read-none", "index": 0}
    with pytest.raises(BindingError, match="READ_HINT"):
        await r.decide("edit_draft_objects", 1, "req-edit-missing", objects=missing)
    other_view = taken(r, view_id)
    other_view[3]["fromRead"] = {"viewId": "view_other", "readId": "req-read-east", "index": 0}
    with pytest.raises(BindingError, match="READ_HINT"):
        await r.decide("edit_draft_objects", 1, "req-edit-other", objects=other_view)
    assert r.room["currentVersion"] == before


@pytest.mark.asyncio
async def test_an_approved_room_takes_read_suggestions_as_a_pending_version():
    r = Room()
    await r.approved()
    view_id = await read_east(r)
    await r.decide("propose_objects", 2, "req-prop-read", objects=taken(r, view_id))
    pending = r.db.docs[f"{r.room_path}/versions/{r.room['pendingVersion']}"]
    assert r.room["currentVersion"] == 2 and by_id(pending)["obj_bed"]["confidence"] == "read"


def test_without_a_checker_any_hint_is_refused_and_an_edit_without_hints_is_unchanged():
    base = narin()
    edited = [{k: o[k] for k in ("objectId", "against", "order")} for o in base["objects"]]
    edited.append({"name": "rug", "category": "decor", "against": "S", "order": 1,
                   "fromRead": {"viewId": "v", "readId": "r", "index": 0}})
    with pytest.raises(BindingError, match="READ_HINT"):
        layout.validate_objects(base, edited, [base], source="owner:u1 v4")
    edited[-1].pop("fromRead")
    rug = next(o for o in layout.validate_objects(base, edited, [base], source="owner:u1 v4") if o["name"] == "rug")
    assert (rug["confidence"], rug["source"]) == ("measured", "owner:u1 v4")


def test_the_decision_route_passes_hints_through_and_refuses_a_bad_one(monkeypatch):
    api = ReadApi(monkeypatch)
    asyncio.run(_select(api))
    view_id = _approved_east(api)
    assert api.read(view_id, "req-read-east").status_code == 200
    body = {**api.where(), "action": "edit_draft_objects", "expectedDecisionVersion": 1, "reason": "from the read"}
    bad = [{"objectId": "obj_door", "against": "N", "order": 1}, {"objectId": "obj_desk", "against": "E", "order": 1},
           {"objectId": "obj_bed", "against": "W", "order": 1},
           {"name": "lamp", "category": "functional", "against": "E", "order": 2,
            "fromRead": {"viewId": view_id, "readId": "req-read-east", "index": 0}}]
    resp = api.client.post("/api/v1/rc3-bible/decisions", json={**body, "requestId": "req-edit-bad1", "objects": bad})
    assert resp.status_code == 422 and _code(resp) == "READ_HINT"
    good = api.views().json()["reads"][view_id]["suggestions"]
    chair = next(s for s in good if s["kind"] == "new")
    bad[3] = {"name": chair["element"], "category": chair["category"], "description": chair["description"],
              "against": chair["against"], "order": chair["order"],
              "fromRead": {"viewId": view_id, "readId": "req-read-east", "index": chair["index"]}}
    resp = api.client.post("/api/v1/rc3-bible/decisions", json={**body, "requestId": "req-edit-good", "objects": bad})
    assert resp.status_code == 200, resp.json()
    version = api.r.db.docs[f"{api.r.room_path}/versions/{api.r.room['currentVersion']}"]
    assert next(o for o in version["objects"] if o["name"] == chair["element"])["confidence"] == "read"

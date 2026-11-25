"""RC4 E2-4b (R-B): reading an approved Bible view as a view request (begin, provider, finish), on the in-process fake
Firestore through the real ``async_transactional`` retry loop. No provider is called here.
"""

import pytest

from app.core import rc3_bible_read as bible_read
from app.core import rc3_bible_review as review
from app.core.rc3_bible_bindings import BindingError
from app.services import rc3_bible_transactions as tx
from app.services.rc3_background_bible import is_bible_path
from tests.test_rc3_bible_transactions import AT, OWNER
from tests.test_rc3_bible_view_transactions import (
    LATER,
    MUCH_LATER,
    VISION_MODEL,
    begin,
    checked,
    decide_view,
    drawn,
    finish,
    selected,
    view_doc,
)

READ = {"elements": [{"element": "desk", "identity": "light wooden desk", "wall": "far"},
                     {"element": "door", "identity": "white door", "wall": "left"},
                     {"element": "office chair", "identity": "black office chair", "wall": "far"},
                     {"element": "x", "wall": "behind"}], "light": "daylight"}


async def approved_east(r):
    started, _ = await drawn(r)
    view_id = started["plan"]["viewId"]
    await checked(r, view_id)
    await decide_view(r, "approve_view", "req-approve-east", viewId=view_id)
    return view_id


async def begin_read(r, request_id, view_id, at=AT, frozen=frozenset(), prompt="v1"):
    return await begin(r, "read_view", request_id, at=at, frozen=frozen, viewId=view_id, promptVersion=prompt)


def reads_of(r, view_id):
    prefix = f"{r.env_path}/views/{view_id}/reads/"
    return {p[len(prefix):]: d for p, d in r.db.docs.items() if p.startswith(prefix)}


@pytest.mark.asyncio
async def test_a_read_is_recorded_before_any_provider_step_and_stored_after_it_without_touching_the_view():
    r = await selected()
    view_id = await approved_east(r)
    view_before = dict(view_doc(r, view_id))
    docs_before = {p: d for p, d in r.db.docs.items() if "/reads/" not in p and "viewRequests" not in p
                   and "bibleRuns" not in p}
    out = await begin_read(r, "req-read-east", view_id)
    plan = out["plan"]
    assert out["state"] == "started"
    assert (plan["viewId"], plan["wall"], plan["model"], plan["promptVersion"]) == (view_id, "E", VISION_MODEL, "v1")
    assert plan["imageRef"] == view_before["imageRef"] and plan["payload"]["notes"] == ""
    assert not any("/viewLocks/" in p for p in out["written"])  # a read takes no wall lock
    assert r.db.docs[f"{r.room_path}/viewRequests/req-read-east"]["state"] == "started"

    done = await finish(r, "req-read-east", reply=READ, cost_usd=0.002)
    assert (done["state"], done["readId"], done["cached"], done["elements"], done["costUsd"]) == (
        "done", "req-read-east", False, 3, 0.002)
    stored = reads_of(r, view_id)["req-read-east"]
    assert stored["record"]["elements"][0] == {"element": "desk", "identity": "light wooden desk", "wall": "far"}
    assert [(m["element"], m["against"]) for m in stored["mapped"]] == [("desk", "E"), ("door", "N"),
                                                                       ("office chair", "E")]
    assert (stored["roomId"], stored["layoutVersion"], stored["model"]) == (r.room_id, r.room["currentVersion"],
                                                                           VISION_MODEL)
    assert view_doc(r, view_id) == view_before  # a read never writes the view
    for path, doc in docs_before.items():  # nor the room, its versions or anything else that was there
        assert r.db.docs[path] == doc
    assert all(is_bible_path(p, [r.root]) for p in done["written"])
    assert not any("rc3Places" in p for p in r.db.docs)
    assert f"{r.root}/bibleRuns/api_read_view_req-read-east" in r.db.docs


@pytest.mark.asyncio
async def test_only_an_approved_view_of_the_room_is_read():
    r = await selected()
    started, _ = await drawn(r)
    with pytest.raises(BindingError, match="VIEW_NOT_APPROVED"):
        await begin_read(r, "req-read-draft", started["plan"]["viewId"])
    with pytest.raises(BindingError, match="VIEW_NOT_APPROVED"):  # the selected master is still a draft
        await begin_read(r, "req-read-master", r.room["masterSelection"]["viewId"])
    with pytest.raises(BindingError, match="NO_VIEW"):
        await begin_read(r, "req-read-none", "view_nope")
    assert not any("/reads/" in p for p in r.db.docs)


@pytest.mark.asyncio
async def test_a_frozen_room_still_allows_a_read():
    r = await selected()
    view_id = await approved_east(r)
    ref = review.room_ref(r.root, r.env_id, r.room_id)
    out = await begin_read(r, "req-read-frozen", view_id, frozen={ref})
    assert out["state"] == "started"


@pytest.mark.asyncio
async def test_the_same_image_prompt_and_model_is_never_read_twice():
    r = await selected()
    view_id = await approved_east(r)
    await begin_read(r, "req-read-1", view_id)
    await finish(r, "req-read-1", reply=READ, cost_usd=0.002)
    again = await begin_read(r, "req-read-2", view_id, at=LATER)
    assert (again["state"], again["readId"], again["cached"], again["costUsd"]) == ("done", "req-read-1", True, 0.0)
    assert "plan" not in again and list(reads_of(r, view_id)) == ["req-read-1"]
    assert r.db.docs[f"{r.room_path}/viewRequests/req-read-2"]["state"] == "done"
    replay = await begin_read(r, "req-read-2", view_id, at=LATER)  # a repeat replays the cached answer
    assert (replay["replayed"], replay["readId"]) == (True, "req-read-1")
    other = await begin_read(r, "req-read-3", view_id, at=LATER, prompt="v2")  # another prompt version is a new read
    assert other["state"] == "started"


@pytest.mark.asyncio
async def test_a_read_request_replays_and_is_never_restarted():
    r = await selected()
    view_id = await approved_east(r)
    await begin_read(r, "req-read-east", view_id)
    with pytest.raises(tx.DecisionRefusedError, match="request_in_progress"):
        await begin_read(r, "req-read-east", view_id, at=LATER)
    with pytest.raises(tx.DecisionRefusedError, match="request_abandoned"):
        await begin_read(r, "req-read-east", view_id, at=MUCH_LATER)
    with pytest.raises(tx.DecisionRefusedError, match="request_mismatch"):
        await begin_read(r, "req-read-east", view_id, prompt="v9")
    await finish(r, "req-read-east", reply=READ, cost_usd=0.002)
    replay = await finish(r, "req-read-east", reply=READ, cost_usd=0.002)
    assert (replay["state"], replay["replayed"]) == ("done", True) and len(reads_of(r, view_id)) == 1


@pytest.mark.asyncio
async def test_an_unusable_reply_is_refused_and_a_failed_read_is_recorded_with_its_cost():
    r = await selected()
    view_id = await approved_east(r)
    await begin_read(r, "req-read-east", view_id)
    for bad in (None, {"elements": "x"}, {"elements": [{"element": "desk", "wall": "up"}]}):
        with pytest.raises(tx.DecisionRefusedError, match="read_reply"):
            await finish(r, "req-read-east", reply=bad, cost_usd=0.002)
    failed = await tx.fail_view_request(r.db, root=r.root, env_id=r.env_id, room_id=r.room_id,
                                        request_id="req-read-east", at=LATER, error="provider_error", cost_usd=0.001)
    assert (failed["state"], failed["costUsd"]) == ("failed", 0.001)
    assert not any("/viewLocks/" in p for p in failed["written"]) and reads_of(r, view_id) == {}
    replay = await begin_read(r, "req-read-east", view_id, at=MUCH_LATER)
    assert (replay["state"], replay["replayed"]) == ("failed", True)


@pytest.mark.asyncio
async def test_a_request_id_used_by_a_check_never_replays_as_a_read_even_with_the_same_body():
    r = await selected()
    view_id = await approved_east(r)
    same = tx.request_hash({"viewId": view_id, "confirmCostUsd": 0.004})  # the routes hash the body, not the action
    where = {"root": r.root, "env_id": r.env_id, "room_id": r.room_id, "by": OWNER, "at": AT,
             "request_id": "req-shared-1", "body_hash": same, "frozen": frozenset()}
    started, _ = await drawn(r, wall="S", request_id="req-draw-south", note="a plain wall")
    await tx.begin_view_request(r.db, **where, action="check_view",
                                args={"viewId": started["plan"]["viewId"], "model": VISION_MODEL})
    with pytest.raises(tx.DecisionRefusedError, match="request_mismatch"):
        await tx.begin_view_request(r.db, **where, action=bible_read.READ_ACTION,
                                    args={"viewId": view_id, "model": VISION_MODEL, "promptVersion": "v1"})


def test_read_view_is_a_view_action_a_frozen_room_allows():
    assert bible_read.READ_ACTION in tx.bible_views.VIEW_ACTIONS
    assert tx.bible_views.frozen_refusal(bible_read.READ_ACTION, "series/S1/r", ["series/S1/r"]) is None

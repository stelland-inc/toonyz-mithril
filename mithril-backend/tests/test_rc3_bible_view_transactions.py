"""RC4 E2-6 (V-C): view requests, drawn views, checks and view decisions as Firestore transactions.

Run against the in-process fake (``tests/rc3_bible_fake_firestore.py``) through the real ``async_transactional`` retry
loop, on the E0b test room (series ``S1``). No provider is called here: the provider step sits between the
transactions, in the route (V-E).
"""

import pytest

from app.core import rc3_bible_drafts as drafts
from app.core import rc3_bible_views as views
from app.core.rc3_bible_bindings import BindingError
from app.services import rc3_bible_transactions as tx
from app.services.rc3_background_bible import BibleStore, is_bible_path
from tests.test_rc3_bible_drafts import RANKED, narin
from tests.test_rc3_bible_transactions import AT, CHECKLIST, OWNER, Room

IMAGE_MODEL, VISION_MODEL = "gemini-3-pro-image", "gemini-3.5-flash-lite"
LATER = "2026-11-17T00:05:00Z"
MUCH_LATER = "2026-11-17T00:30:00Z"  # past the 15-minute TTL
CLEAN = {"counts": [{"element": "desk", "count": 1}], "extra": [], "people": 0}


async def selected():
    r = Room()
    await r.decide("select_master", 0, "req-select-a", group="A")
    return r


async def begin(r, action, request_id, at=AT, frozen=frozenset(), by=OWNER, **args):
    model = IMAGE_MODEL if action == "draw_view" else VISION_MODEL
    body = {"action": action, **args}
    return await tx.begin_view_request(r.db, root=r.root, env_id=r.env_id, room_id=r.room_id, action=action, by=by,
                                       at=at, request_id=request_id, body_hash=tx.request_hash(body), frozen=frozen,
                                       args={"model": model, "estimateUsd": 0.16, **args})


async def uploaded(r, request_id, image_ref="s3://bible/view.png", cost=0.155):
    return await tx.mark_view_uploaded(r.db, root=r.root, env_id=r.env_id, room_id=r.room_id, request_id=request_id,
                                       image_ref=image_ref, cost_usd=cost, model=IMAGE_MODEL)


async def finish(r, request_id, at=AT, **kw):
    return await tx.finish_view_request(r.db, root=r.root, env_id=r.env_id, room_id=r.room_id, request_id=request_id,
                                        at=at, **kw)


async def decide_view(r, action, request_id, frozen=frozenset(), by=OWNER, **args):
    body = {"action": action, **args}
    return await tx.view_decision(r.db, root=r.root, env_id=r.env_id, room_id=r.room_id, action=action, by=by, at=AT,
                                  request_id=request_id, body_hash=tx.request_hash(body), frozen=frozen,
                                  args={"reason": "r", **args})


async def drawn(r, wall="E", request_id="req-draw-east", **args):
    started = await begin(r, "draw_view", request_id, wall=wall, **args)
    await uploaded(r, request_id)
    done = await finish(r, request_id)
    return started, done


async def checked(r, view_id, request_id="req-check-east", reply=CLEAN, at=AT):
    await begin(r, "check_view", request_id, at=at, viewId=view_id)
    return await finish(r, request_id, at=at, reply=reply, cost_usd=0.004)


def coverage(r):
    rows = [v for p, v in r.db.docs.items() if p.startswith(f"{r.env_path}/views/") and p.count("/") == 5]
    return {w: c["state"] for w, c in views.coverage(rows).items()}


def view_doc(r, view_id):
    return r.db.docs[f"{r.env_path}/views/{view_id}"]


# --- drawing -------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_drawing_is_recorded_and_its_wall_locked_before_any_provider_step():
    r = await selected()
    assert coverage(r) == {"N": "drafted", "E": "uncovered", "S": "uncovered", "W": "drafted"}
    out = await begin(r, "draw_view", "req-draw-east", wall="E")
    plan = out["plan"]
    assert out["state"] == "started" and plan["wall"] == "E" and plan["viewId"] == views.view_id(r.room_id, "req-draw-east")
    assert plan["imageKey"].startswith(f"rc3-bible/{r.root}/environments/{r.env_id}/views/")
    assert "show its E wall" in plan["prompt"] and plan["referenceViewId"] == r.room["masterSelection"]["viewId"]
    # F-3: the side walls, from the room's current layout version (facing E: N on the left, S on the right)
    version = r.db.docs[f"{r.room_path}/versions/{r.room['currentVersion']}"]
    left = ", ".join(o["name"] for o in views.wall_objects(version, "N")) or "nothing"
    right = ", ".join(o["name"] for o in views.wall_objects(version, "S")) or "nothing"
    assert (f"on the left, the N wall, with {left} against it; on the right, the S wall, with {right} against it."
            in plan["prompt"])
    request = r.db.docs[f"{r.room_path}/viewRequests/req-draw-east"]
    assert (request["state"], request["model"], request["by"]) == ("started", IMAGE_MODEL, OWNER)
    assert r.db.docs[f"{r.room_path}/viewLocks/E"] == {"wall": "E", "requestId": "req-draw-east", "state": "active",
                                                       "startedAt": AT}
    assert all(is_bible_path(p, [r.root]) for p in out["written"])
    assert not [p for p in r.db.docs if p.startswith(f"{r.env_path}/views/") and "req-draw-east" in str(r.db.docs[p])]


@pytest.mark.asyncio
async def test_a_repeat_never_draws_twice_and_a_different_body_is_refused():
    r = await selected()
    await begin(r, "draw_view", "req-draw-east", wall="E")
    with pytest.raises(tx.DecisionRefusedError, match="request_in_progress"):
        await begin(r, "draw_view", "req-draw-east", at=LATER, wall="E")
    with pytest.raises(tx.DecisionRefusedError, match="request_mismatch"):
        await begin(r, "draw_view", "req-draw-east", wall="S", note="plain wall")
    with pytest.raises(tx.DecisionRefusedError, match="request_abandoned"):  # never restarts: a new requestId pays
        await begin(r, "draw_view", "req-draw-east", at=MUCH_LATER, wall="E")


@pytest.mark.asyncio
async def test_one_wall_is_drawn_by_one_request_at_a_time_until_its_lock_goes_stale():
    r = await selected()
    await begin(r, "draw_view", "req-draw-east", wall="E")
    with pytest.raises(tx.DecisionRefusedError, match="wall_busy"):
        await begin(r, "draw_view", "req-draw-east-2", at=LATER, wall="E")
    out = await begin(r, "draw_view", "req-draw-east-3", at=MUCH_LATER, wall="E")  # a crashed worker's lock
    assert out["state"] == "started" and r.db.docs[f"{r.room_path}/viewLocks/E"]["requestId"] == "req-draw-east-3"
    # another wall is not blocked
    assert (await begin(r, "draw_view", "req-draw-south", wall="S", note="a plain wall"))["state"] == "started"


@pytest.mark.asyncio
@pytest.mark.parametrize("args,code", [
    ({"wall": "N"}, "WALL_COVERED"), ({"wall": "W"}, "WALL_COVERED"), ({"wall": "S"}, "WALL_NEEDS_NOTE"),
    ({"wall": "X"}, "WALL"), ({"wall": "S", "note": "x" * 601}, "NOTE_TOO_LONG"),
])
async def test_a_drawing_follows_the_wall_rules(args, code):
    r = await selected()
    with pytest.raises(BindingError, match=code):
        await begin(r, "draw_view", "req-draw-x", **args)
    assert f"{r.room_path}/viewRequests/req-draw-x" not in r.db.docs


@pytest.mark.asyncio
async def test_nothing_is_drawn_before_a_master_is_selected_or_by_anyone_but_the_owner():
    r = Room()
    with pytest.raises(BindingError, match="NO_MASTER_VIEW"):
        await begin(r, "draw_view", "req-draw-east", wall="E")
    r = await selected()
    with pytest.raises(BindingError, match="OWNER"):
        await begin(r, "draw_view", "req-draw-east", by="owner:u9", wall="E")


@pytest.mark.asyncio
async def test_a_drawn_view_is_registered_as_a_new_draft_after_its_image_is_stored():
    r = await selected()
    before = {p: v for p, v in r.db.docs.items() if p.startswith(f"{r.env_path}/views/")}
    started, done = await drawn(r)
    vid = started["plan"]["viewId"]
    doc = view_doc(r, vid)
    assert (doc["kind"], doc["faces"], doc["approval"], doc["checkStatus"], doc["imageRef"]) == (
        "coverage", "E", {"state": "draft"}, "unchecked", "s3://bible/view.png")
    assert doc["drawn"]["model"] == IMAGE_MODEL and doc["drawn"]["costUsd"] == 0.155 and "latestCheck" not in doc
    assert done["state"] == "done" and done["viewId"] == vid and done["costUsd"] == 0.155
    assert {p: r.db.docs[p] for p in before} == before  # no other view changed
    assert r.db.docs[f"{r.room_path}/viewLocks/E"]["state"] == "released"
    assert f"{r.root}/bibleRuns/api_draw_view_req-draw-east" in r.db.docs
    assert coverage(r)["E"] == "drafted"
    # a repeat replays: no second drawing, nothing written
    replay = await begin(r, "draw_view", "req-draw-east", at=MUCH_LATER, wall="E")
    assert replay["replayed"] and replay["state"] == "done" and replay["written"] == []
    assert (await finish(r, "req-draw-east"))["replayed"]


@pytest.mark.asyncio
async def test_a_stored_image_is_never_drawn_again_when_registration_must_resume():
    r = await selected()
    await begin(r, "draw_view", "req-draw-east", wall="E")
    await uploaded(r, "req-draw-east")
    resume = await begin(r, "draw_view", "req-draw-east", at=LATER, wall="E")  # the worker died before step 3
    assert resume["resume"] and resume["state"] == "uploaded" and resume["request"]["imageRef"] == "s3://bible/view.png"
    assert (await finish(r, "req-draw-east"))["state"] == "done"
    with pytest.raises(tx.DecisionRefusedError, match="request_state"):
        await uploaded(r, "req-draw-east")


@pytest.mark.asyncio
async def test_a_failed_drawing_releases_its_wall_and_replays_its_failure():
    r = await selected()
    await begin(r, "draw_view", "req-draw-east", wall="E")
    failed = await tx.fail_view_request(r.db, root=r.root, env_id=r.env_id, room_id=r.room_id,
                                        request_id="req-draw-east", at=AT, error="ContentPolicyBlockedError: blocked")
    assert failed["state"] == "failed" and r.db.docs[f"{r.room_path}/viewLocks/E"]["state"] == "released"
    replay = await begin(r, "draw_view", "req-draw-east", at=LATER, wall="E")
    assert replay["replayed"] and replay["state"] == "failed" and "blocked" in replay["error"]
    assert (await begin(r, "draw_view", "req-draw-east-2", at=LATER, wall="E"))["state"] == "started"


# --- checks --------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_check_is_stored_in_its_own_document_and_never_on_the_view():
    r = await selected()
    started, _ = await drawn(r)
    vid = started["plan"]["viewId"]
    view_before = dict(view_doc(r, vid))
    begun = await begin(r, "check_view", "req-check-east", viewId=vid)
    assert begun["plan"]["payload"]["expected"] == [{"element": "desk", "count": 1}]
    side = begun["plan"]["payload"]["otherWalls"][0]  # an object of another wall, named at the picture's edge
    reply = {"counts": [{"element": "desk", "count": 2}], "people": 0,
             "extra": [{"element": "tv", "kind": "furniture"}, {"element": side.upper(), "kind": "furniture"}]}
    out = await finish(r, "req-check-east", reply=reply, cost_usd=0.004)
    assert [(f["code"], f["element"]) for f in out["findings"]] == [("ENV_OBJECT_DUPLICATED", "desk"),
                                                                    ("ENV_VIEW_EXTRA", "tv")]
    stored = r.db.docs[f"{r.env_path}/views/{vid}/checks/req-check-east"]
    assert stored["reply"] == reply and stored["findings"] == out["findings"]
    assert (stored["layoutVersion"], stored["model"], stored["costUsd"]) == (r.room["currentVersion"], VISION_MODEL, 0.004)
    assert view_doc(r, vid) == view_before
    ctx = await BibleStore(r.db).room_context(r.root, r.env_id, r.room_id)
    assert next(v for v in ctx["views"] if v["viewId"] == vid)["latestCheck"]["checkId"] == "req-check-east"


@pytest.mark.asyncio
async def test_an_e0b_plate_can_be_checked_and_a_bad_reply_is_not_stored():
    r = await selected()
    plate = next(v for p, v in r.db.docs.items() if p.startswith(f"{r.env_path}/views/") and v.get("faces") == "W")
    await begin(r, "check_view", "req-check-west", viewId=plate["viewId"])
    with pytest.raises(tx.DecisionRefusedError, match="check_reply"):
        await finish(r, "req-check-west", reply={"counts": "x"})
    assert not [p for p in r.db.docs if p.startswith(f"{r.env_path}/views/{plate['viewId']}/checks/")]


# --- view decisions ------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_checked_view_is_approved_and_covers_its_wall_and_then_never_changes():
    r = await selected()
    started, _ = await drawn(r)
    vid = started["plan"]["viewId"]
    with pytest.raises(BindingError, match="VIEW_UNCHECKED"):
        await decide_view(r, "approve_view", "req-approve-east", viewId=vid)
    await checked(r, vid)
    out = await decide_view(r, "approve_view", "req-approve-east-2", viewId=vid)
    doc = view_doc(r, vid)
    assert out["approval"]["state"] == "approved" and doc["approval"]["checkId"] == "req-check-east"
    assert "latestCheck" not in doc and coverage(r)["E"] == "approved"
    assert all(is_bible_path(p, [r.root]) for p in out["written"])
    assert (await decide_view(r, "approve_view", "req-approve-east-2", viewId=vid))["replayed"]
    for action in ("approve_view", "reject_view"):
        with pytest.raises(BindingError, match="VIEW_NOT_DRAFT"):
            await decide_view(r, action, f"req-{action}-again", viewId=vid)
    with pytest.raises(BindingError, match="VIEW_NOT_DRAFT"):
        await begin(r, "check_view", "req-check-again", viewId=vid)
    with pytest.raises(BindingError, match="WALL_COVERED"):
        await begin(r, "draw_view", "req-draw-east-again", wall="E")


@pytest.mark.asyncio
async def test_findings_need_an_override_and_a_stale_check_is_refused():
    r = await selected()
    started, _ = await drawn(r)
    vid = started["plan"]["viewId"]
    await checked(r, vid, reply={"counts": [], "extra": [], "people": 0})  # the desk is missing
    with pytest.raises(BindingError, match="VIEW_FINDINGS_OPEN"):
        await decide_view(r, "approve_view", "req-approve-1", viewId=vid)
    # the owner edits the layout (one object's essential flag): the check no longer describes the current version
    version = r.db.docs[f"{r.room_path}/versions/{r.room['currentVersion']}"]
    objects = [{"objectId": o["objectId"], "against": o["against"], "order": o.get("order"),
                "permanence": o.get("permanence"),
                "continuityEssential": (not o.get("continuityEssential")) if i == 0 else o.get("continuityEssential")}
               for i, o in enumerate(version["objects"])]
    await r.decide("edit_draft_objects", r.room["decisionVersion"], "req-edit-1", objects=objects, kind="correction")
    assert r.room["currentVersion"] != version["version"]
    with pytest.raises(BindingError, match="VIEW_CHECK_STALE"):
        await decide_view(r, "approve_view", "req-approve-2", viewId=vid, overrideReason="known")


@pytest.mark.asyncio
async def test_an_override_approves_findings_and_the_rooms_conflict_check_then_opens():
    r = await selected()
    started, _ = await drawn(r)
    vid = started["plan"]["viewId"]
    await checked(r, vid, reply={"counts": [], "extra": [], "people": 0})
    out = await decide_view(r, "approve_view", "req-approve-1", viewId=vid, overrideReason="redraw later")
    assert out["approval"]["override"] == {"reason": "redraw later", "codes": ["ENV_VIEW_CONFLICT"]}
    with pytest.raises(BindingError, match="CHECKS_OPEN"):  # the room's own approval now sees the conflict
        await r.decide("approve", r.room["decisionVersion"], "req-approve-room", checklist=CHECKLIST)
    await r.decide("approve", r.room["decisionVersion"], "req-approve-room-2", checklist=CHECKLIST,
                   override_reason="accepted for now")
    assert r.room["approval"]["state"] == "approved"


@pytest.mark.asyncio
async def test_a_rejected_view_stays_and_frees_its_wall():
    r = await selected()
    started, _ = await drawn(r)
    vid = started["plan"]["viewId"]
    await decide_view(r, "reject_view", "req-reject-east", viewId=vid, reason="wrong door")
    assert view_doc(r, vid)["approval"]["state"] == "rejected" and coverage(r)["E"] == "uncovered"
    assert (await begin(r, "draw_view", "req-draw-east-2", wall="E"))["state"] == "started"


@pytest.mark.asyncio
async def test_a_frozen_room_draws_checks_and_rejects_but_never_approves_a_view():
    r = await selected()
    frozen = frozenset({r.ref()})
    started = await begin(r, "draw_view", "req-draw-east", frozen=frozen, wall="E")
    await uploaded(r, "req-draw-east")
    await finish(r, "req-draw-east")
    vid = started["plan"]["viewId"]
    await begin(r, "check_view", "req-check-east", frozen=frozen, viewId=vid)
    await finish(r, "req-check-east", reply=CLEAN, cost_usd=0.004)
    reads = r.db.reads
    with pytest.raises(tx.DecisionRefusedError, match="ROOM_FROZEN"):
        await decide_view(r, "approve_view", "req-approve-east", frozen=frozen, viewId=vid)
    assert r.db.reads == reads  # refused before any read
    assert (await decide_view(r, "reject_view", "req-reject-east", frozen=frozen, viewId=vid))["approval"]["state"] == "rejected"


@pytest.mark.asyncio
async def test_a_migration_rerun_never_touches_an_approved_view():
    r = await selected()
    plate = next(v for p, v in r.db.docs.items() if p.startswith(f"{r.env_path}/views/") and v.get("faces") == "W")
    payload = (await begin(r, "check_view", "req-check-west", viewId=plate["viewId"]))["plan"]["payload"]
    await finish(r, "req-check-west", reply={"counts": payload["expected"], "extra": [], "people": 0}, cost_usd=0.004)
    approved = await decide_view(r, "approve_view", "req-approve-west", viewId=plate["viewId"])
    assert approved["approval"]["state"] == "approved"
    stored = dict(view_doc(r, plate["viewId"]))
    draft = drafts.draft_place(RANKED, narin(), "script:e0b", AT)
    plan = await BibleStore(r.db).plan(draft, "script:e0b", AT)
    view_path = f"{r.env_path}/views/{plate['viewId']}"
    assert view_path not in [op["path"] for op in plan["ops"]] and view_doc(r, plate["viewId"]) == stored


@pytest.mark.asyncio
async def test_unknown_actions_are_refused_before_any_read():
    r = await selected()
    reads = r.db.reads
    with pytest.raises(tx.DecisionRefusedError, match="action_not_allowed"):
        await begin(r, "approve_view", "req-x-00001", viewId="v")
    with pytest.raises(tx.DecisionRefusedError, match="action_not_allowed"):
        await decide_view(r, "draw_view", "req-x-00002", viewId="v")
    assert r.db.reads == reads

"""RC4 E2-2: one owner decision as one Firestore transaction (Q5, Q6, Q11; E2-D1, E2-D2).

Run against the in-process fake (``tests/rc3_bible_fake_firestore.py``) through the real
``google.cloud.firestore.async_transactional`` retry loop. Fixture: the existing E0b test room (series ``S1``).
"""

import pytest

from app.core import rc3_bible_bindings as b
from app.core import rc3_bible_drafts as drafts
from app.core import rc3_bible_review as review
from app.core.rc3_bible_bindings import BindingError
from app.services import rc3_bible_transactions as tx
from app.services.rc3_background_bible import BibleStore, is_bible_path
from tests.rc3_bible_fake_firestore import FakeFirestore
from tests.test_rc3_bible_drafts import RANKED, narin

AT = "2026-11-17T00:00:00Z"
OWNER_ID = "u1"
OWNER = b.owner_actor(OWNER_ID)
CHECKLIST = dict.fromkeys(review.CHECKLIST_ITEMS, "ok")


class Room:
    """The E0b fixture room in a fake Firestore, and a helper to decide on it."""

    def __init__(self, owner=OWNER_ID):
        d = drafts.draft_place(RANKED, narin(), "script:e0b", AT)
        self.root, self.env_id, self.room_id = d["root"], d["environment"]["envId"], d["room"]["roomId"]
        self.env_path = f"{self.root}/environments/{self.env_id}"
        self.room_path = f"{self.env_path}/rooms/{self.room_id}"
        docs = {self.root: {"name": "series", **({"ownerId": owner} if owner else {})},
                self.env_path: d["environment"], self.room_path: d["room"], f"{self.room_path}/versions/1": d["version"]}
        for view in d["views"]:
            docs[f"{self.env_path}/views/{view['viewId']}"] = view
        for item in d["bindings"]:
            path = f"{self.root}/backgroundBindings/{item['binding']['bindingId']}"
            docs[path], docs[f"{path}/versions/1"] = item["binding"], item["entry"]
        self.db = FakeFirestore(docs)

    @property
    def room(self):
        return self.db.docs[self.room_path]

    def log(self):
        return [p for p in self.db.docs if p.startswith(f"{self.room_path}/decisions/")]

    async def decide(self, action, expected, request_id, frozen=frozenset(), by=OWNER, **args):
        body = {"action": action, "expectedDecisionVersion": expected, **args}
        return await tx.decide(self.db, root=self.root, env_id=self.env_id, room_id=self.room_id, action=action,
                               by=by, at=AT, expected_decision_version=expected, request_id=request_id,
                               body_hash=tx.request_hash(body), frozen=frozen, args={"reason": "r", **args})

    async def approved(self):
        await self.decide("select_master", 0, "req-select-a", group="A")
        await self.decide("approve", 1, "req-approve-1", checklist=CHECKLIST)
        assert self.room["approval"]["state"] == "approved" and self.room["decisionVersion"] == 2

    def ref(self):
        return review.room_ref(self.root, self.env_id, self.room_id)


# --- atomic decisions --------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_decision_writes_the_plan_an_audit_record_and_the_request_record_in_one_commit():
    r = Room()
    out = await r.decide("select_master", 0, "req-select-a", group="A")
    assert (out["decision"]["n"], out["decision"]["kind"], out["decisionVersion"], out["replayed"]) == (1, "select_master", 1, False)
    assert r.db.commits == 1 and r.room["masterSelection"]["state"] == "selected" and r.room["decisionVersion"] == 1
    assert f"{r.room_path}/decisions/0001" in r.db.docs and f"{r.room_path}/decisionRequests/req-select-a" in r.db.docs
    assert f"{r.root}/bibleRuns/api_select_master_req-select-a" in r.db.docs
    assert out["written"] and all(is_bible_path(p, [r.root]) for p in out["written"])
    assert r.db.docs[f"{r.room_path}/decisions/0001"]["by"] == OWNER


@pytest.mark.asyncio
async def test_the_transaction_plans_from_the_same_context_as_the_store():
    r = Room()
    await r.approved()
    store_ctx = await BibleStore(r.db).room_context(r.root, r.env_id, r.room_id)
    txn = r.db.transaction()
    tx_ctx = await tx._context(tx._Reads(r.db, txn), r.root, r.env_id, r.room_id, r.room)
    assert tx_ctx == store_ctx


# --- conflict detection (Q6) -------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_stale_expected_decision_version_is_a_conflict_and_writes_nothing():
    r = Room()
    await r.decide("select_master", 0, "req-1", group="A")
    before = r.db.snapshot()
    with pytest.raises(tx.DecisionRefusedError) as err:
        await r.decide("select_master", 0, "req-2", group="B")  # decided on the view before decision 1
    assert (err.value.status, err.value.code, err.value.extra) == (409, "decision_conflict", {"currentDecisionVersion": 1})
    assert r.db.snapshot() == before


@pytest.mark.asyncio
async def test_interleaved_decisions_never_overwrite_each_other():
    """A reads, then B commits before A's commit: A's commit aborts, the retry re-reads, sees decision 1, and refuses.
    The room keeps B's decision only."""
    r = Room()

    async def competitor():
        await r.decide("select_master", 0, "req-b", group="B")

    r.db.before_commit = competitor
    with pytest.raises(tx.DecisionRefusedError) as err:
        await r.decide("select_master", 0, "req-a", group="A")
    assert (err.value.code, err.value.extra["currentDecisionVersion"]) == ("decision_conflict", 1)
    assert r.room["masterSelection"]["group"] == "B" and r.log() == [f"{r.room_path}/decisions/0001"]
    assert r.db.docs[f"{r.room_path}/decisions/0001"]["group"] == "B"
    assert f"{r.room_path}/decisionRequests/req-a" not in r.db.docs
    assert r.db.attempts == 3 and r.db.commits == 1  # A twice (aborted, then refused), B once


@pytest.mark.asyncio
async def test_contention_without_a_competing_decision_retries_and_commits_once():
    r = Room()
    r.db.abort_commits = 2
    out = await r.decide("select_master", 0, "req-1", group="A")
    assert out["decision"]["n"] == 1 and r.db.attempts == 3 and r.db.commits == 1 and len(r.log()) == 1


@pytest.mark.asyncio
async def test_exhausted_retries_are_busy_and_write_nothing():
    r = Room()
    before = r.db.snapshot()
    r.db.abort_commits = tx.MAX_ATTEMPTS
    with pytest.raises(tx.DecisionRefusedError) as err:
        await r.decide("select_master", 0, "req-1", group="A")
    assert (err.value.status, err.value.code) == (503, "bible_busy")
    assert r.db.snapshot() == before and r.db.attempts == tx.MAX_ATTEMPTS


@pytest.mark.asyncio
async def test_a_decision_number_taken_by_someone_else_is_a_conflict():
    r = Room()
    r.db.write(f"{r.room_path}/decisions/0001", {"n": 1, "kind": "foreign"})  # the room's counter was not moved
    before = r.db.snapshot()
    with pytest.raises(tx.DecisionRefusedError) as err:
        await r.decide("select_master", 0, "req-1", group="A")
    assert (err.value.status, err.value.code) == (409, "decision_conflict") and r.db.snapshot() == before


# --- idempotency (Q5) --------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_repeated_request_is_replayed_and_makes_no_second_decision():
    r = Room()
    first = await r.decide("select_master", 0, "req-1", group="A")
    after_first = r.db.snapshot()
    again = await r.decide("select_master", 0, "req-1", group="A")
    assert again["replayed"] is True and again["written"] == [] and again["decision"] == first["decision"]
    assert r.db.snapshot() == after_first and len(r.log()) == 1
    await r.decide("approve", 1, "req-2", checklist=CHECKLIST)  # the room moves on
    later = await r.decide("select_master", 0, "req-1", group="A")
    assert later["replayed"] is True and later["decision"]["n"] == 1 and len(r.log()) == 2


@pytest.mark.asyncio
async def test_a_reused_request_id_with_another_body_is_refused():
    r = Room()
    await r.decide("select_master", 0, "req-1", group="A")
    before = r.db.snapshot()
    with pytest.raises(tx.DecisionRefusedError) as err:
        await r.decide("select_master", 0, "req-1", group="B")
    assert (err.value.status, err.value.code) == (409, "request_mismatch") and r.db.snapshot() == before


def test_the_request_hash_ignores_only_the_request_id():
    body = {"action": "approve", "expectedDecisionVersion": 1, "checklist": CHECKLIST}
    assert tx.request_hash({**body, "requestId": "a"}) == tx.request_hash({**body, "requestId": "b"}) == tx.request_hash(body)
    assert tx.request_hash({**body, "expectedDecisionVersion": 2}) != tx.request_hash(body)


# --- rollback and failure ----------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("nth", [1, 3, 6])
async def test_a_failure_while_staging_any_write_leaves_every_document_unchanged(nth):
    r = Room()
    before = r.db.snapshot()
    r.db.fail_on_write = nth
    with pytest.raises(RuntimeError, match="injected failure"):
        await r.decide("select_master", 0, "req-1", group="A")
    assert r.db.snapshot() == before and r.db.commits == 0 and r.db.rollbacks == 1


@pytest.mark.asyncio
async def test_a_refusal_by_the_pure_rules_inside_the_transaction_writes_nothing():
    r = Room()
    await r.decide("select_master", 0, "req-1", group="A")
    before = r.db.snapshot()
    with pytest.raises(BindingError, match="CHECKLIST_INCOMPLETE"):
        await r.decide("approve", 1, "req-2")  # no checklist (E2-1 Q2)
    assert r.db.snapshot() == before


@pytest.mark.asyncio
async def test_a_write_outside_the_bible_refuses_the_whole_decision(monkeypatch):
    r = Room()
    real = BibleStore.plan_decision

    def leaky(*a, **k):
        plan = real(*a, **k)
        plan["ops"].append({"op": "update", "path": "projects/Jxe/bgSheet/settings/backgrounds/APl", "data": {"x": 1},
                            "what": "background"})
        return plan

    monkeypatch.setattr(BibleStore, "plan_decision", staticmethod(leaky))
    before = r.db.snapshot()
    with pytest.raises(tx.DecisionRefusedError) as err:
        await r.decide("select_master", 0, "req-1", group="A")
    assert (err.value.status, err.value.code) == (500, "bible_path_refused") and r.db.snapshot() == before


@pytest.mark.asyncio
async def test_a_decision_over_the_write_limit_is_refused(monkeypatch):
    r = Room()
    real = BibleStore.plan_decision

    def huge(*a, **k):
        plan = real(*a, **k)
        plan["ops"] += [{"op": "create", "path": f"{r.room_path}/decisions/x{i}", "data": {}, "what": "x"}
                        for i in range(tx.WRITE_LIMIT)]
        return plan

    monkeypatch.setattr(BibleStore, "plan_decision", staticmethod(huge))
    before = r.db.snapshot()
    with pytest.raises(tx.DecisionRefusedError) as err:
        await r.decide("select_master", 0, "req-1", group="A")
    assert (err.value.status, err.value.code) == (422, "too_many_writes") and r.db.snapshot() == before


# --- freeze (E2-D1), action set (Q4) ------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("action,args", [
    ("select_master", {"group": "B"}),
    ("approve", {"checklist": CHECKLIST}),
    ("approve_change", {"version": 3, "checklist": CHECKLIST}),
    ("revert", {"to": 1}),
])
async def test_a_frozen_room_refuses_the_four_actions_before_any_read(action, args):
    r = Room()
    await r.approved()
    before, reads, attempts = r.db.snapshot(), r.db.reads, r.db.attempts
    with pytest.raises(tx.DecisionRefusedError) as err:
        await r.decide(action, 2, f"req-{action}", frozen=frozenset({r.ref()}), **args)
    assert (err.value.status, err.value.code) == (409, "ROOM_FROZEN")
    assert (r.db.reads, r.db.attempts, r.db.snapshot()) == (reads, attempts, before)


@pytest.mark.asyncio
async def test_a_frozen_room_still_takes_a_pending_change_and_nothing_e1_reads_moves():
    r = Room()
    await r.approved()
    frozen = frozenset({r.ref()})
    store = BibleStore(r.db)
    rooms_before = await store.rooms_by_place(r.root)
    current = r.db.docs[f"{r.room_path}/versions/2"]
    out = await r.decide("propose_change", 2, "req-prop", frozen=frozen, version={**current, "kind": "correction"})
    assert out["decision"]["kind"] == "propose_change" and r.room["pendingVersion"] == 3
    assert r.room["currentVersion"] == 2 and r.room["approval"]["version"] == 2
    assert await store.rooms_by_place(r.root) == rooms_before  # E1 reads the current version only
    with pytest.raises(tx.DecisionRefusedError, match="ROOM_FROZEN"):
        await r.decide("approve_change", 3, "req-apc", frozen=frozen, version=3, checklist=CHECKLIST)
    assert r.room["currentVersion"] == 2


@pytest.mark.asyncio
async def test_another_room_is_not_frozen_by_the_list():
    r = Room()
    out = await r.decide("select_master", 0, "req-1", frozen=frozenset({"series/S1/environments/e/rooms/other"}), group="A")
    assert out["decision"]["kind"] == "select_master"


@pytest.mark.asyncio
async def test_recommend_stays_a_cli_action():
    r = Room()
    with pytest.raises(tx.DecisionRefusedError) as err:
        await r.decide("recommend", 0, "req-1", group="A", reasons=["x"], source="s")
    assert (err.value.status, err.value.code, r.db.reads) == (422, "action_not_allowed", 0)


@pytest.mark.asyncio
async def test_the_freeze_argument_cannot_be_left_out():
    r = Room()
    with pytest.raises(TypeError):
        await tx.decide(r.db, root=r.root, env_id=r.env_id, room_id=r.room_id, action="approve", by=OWNER, at=AT,
                        expected_decision_version=0, request_id="req-1", body_hash="h", args={})


# --- pending vs active, coordinates, story changes ----------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_proposal_with_coordinates_or_a_story_kind_is_refused_and_writes_nothing():
    r = Room()
    await r.approved()
    current = r.db.docs[f"{r.room_path}/versions/2"]
    placed = {**current, "kind": "correction",
              "objects": [{**o, "position": {"x": 1, "y": 2, "z": 0}} for o in current["objects"]]}
    before = r.db.snapshot()
    with pytest.raises(BindingError, match="NO_COORDINATES"):
        await r.decide("propose_change", 2, "req-1", version=placed)
    with pytest.raises(BindingError, match="STORY_CHANGE_NEEDS_LEDGER"):
        await r.decide("propose_change", 2, "req-2", version={**current, "kind": "destruction"})
    assert r.db.snapshot() == before


@pytest.mark.asyncio
async def test_only_the_owner_decides_inside_the_transaction_too():
    r = Room()
    with pytest.raises(BindingError, match="OWNER"):
        await r.decide("select_master", 0, "req-1", by=b.owner_actor("u2"), group="A")
    r2 = Room(owner=None)
    with pytest.raises(BindingError, match="OWNER_UNKNOWN"):
        await r2.decide("select_master", 0, "req-1", group="A")


# --- RC4 E2-4: the wall-order edit through the transaction (safeguards 1, 2, 4, 5) ------------------------------------


def _edit_of(version, toggle=0):
    """Every object of the version as the editor sends it, with one object's essential flag flipped."""
    items = [{"objectId": o["objectId"], "against": o.get("against"), "order": o.get("order"),
              "permanence": o.get("permanence"), "continuityEssential": bool(o.get("continuityEssential"))}
             for o in version["objects"]]
    items[toggle]["continuityEssential"] = not items[toggle]["continuityEssential"]
    return items


async def _e1_view(r):
    """What E1 reads of the room: ``rooms_by_place`` and the staging ``room_context`` it builds from it."""
    from app.core import rc3_scene_state

    rooms = await BibleStore(r.db).rooms_by_place(r.root)
    entry = next(iter(rooms.values()))
    return rooms, rc3_scene_state.room_context(entry)


@pytest.mark.asyncio
async def test_a_draft_edit_changes_the_current_version_and_what_e1_reads_at_once():
    """Safeguard 1: a draft room's edit is its new current version, and E1's input follows immediately."""
    r = Room()
    await r.decide("select_master", 0, "req-select-a", group="A")
    rooms_before, e1_before = await _e1_view(r)
    v2 = r.db.docs[f"{r.room_path}/versions/2"]
    out = await r.decide("edit_draft_objects", 1, "req-edit-1", objects=_edit_of(v2), kind="correction")
    assert (out["decision"]["kind"], out["decisionVersion"]) == ("edit_layout", 2)
    assert (r.room["currentVersion"], r.room["approval"]["state"], r.room.get("pendingVersion")) == (3, "draft", None)
    v3 = r.db.docs[f"{r.room_path}/versions/3"]
    assert v3["basedOn"] == 2 and v3["changes"] and v3["changes"][0]["change"] == "essential"
    rooms_after, e1_after = await _e1_view(r)
    assert next(iter(rooms_after.values()))["layoutVersion"] == 3 != next(iter(rooms_before.values()))["layoutVersion"]
    assert e1_after["essential_objects"] != e1_before["essential_objects"]  # E1's staging input changed with it
    # Revert brings E1's input back too.
    await r.decide("revert", 2, "req-revert-1", to=1)
    assert r.room["currentVersion"] == 2 and (await _e1_view(r))[1] == e1_before


@pytest.mark.asyncio
async def test_an_approved_room_edit_stays_pending_and_e1_reads_nothing_new_until_approval():
    """Safeguard 4: the approved room's edit is a pending version; only approve_change (with its checklist) applies
    it, and E1's input moves only then."""
    r = Room()
    await r.approved()
    room_before, e1_before = r.room, await _e1_view(r)
    v2 = r.db.docs[f"{r.room_path}/versions/2"]
    out = await r.decide("propose_objects", 2, "req-prop-1", objects=_edit_of(v2), kind="renovation")
    assert (out["decision"]["kind"], r.room["pendingVersion"], r.room["currentVersion"]) == ("propose_change", 3, 2)
    assert r.room["approval"] == room_before["approval"] and r.room["reviewChecklist"] == room_before["reviewChecklist"]
    assert await _e1_view(r) == e1_before
    log = r.db.docs[f"{r.room_path}/decisions/0003"]
    assert set(log) == {"n", "kind", "by", "at", "reason", "before", "after", "version"}  # no extra log field
    assert r.db.docs[f"{r.room_path}/versions/3"]["changes"]  # the edit's changes live on the version
    with pytest.raises(BindingError, match="CHECKLIST_INCOMPLETE"):
        await r.decide("approve_change", 3, "req-apc-0", version=3)
    await r.decide("approve_change", 3, "req-apc-1", version=3, checklist=CHECKLIST)
    assert r.room["currentVersion"] == 3
    approved = r.db.docs[f"{r.room_path}/versions/3"]
    fields = ("against", "order", "continuityEssential", "permanence")
    kept = {o["objectId"]: tuple(o[f] for f in fields) for o in approved["objects"]}
    assert kept == {i["objectId"]: tuple(i[f] for f in fields) for i in _edit_of(v2)}  # ids, order, flags exactly
    assert (await _e1_view(r))[1] != e1_before[1]


@pytest.mark.asyncio
async def test_withdrawing_changes_nothing_e1_reads_and_the_number_is_never_reused():
    """Safeguard 2."""
    r = Room()
    await r.approved()
    e1_before = await _e1_view(r)
    room_before = r.room
    v2 = r.db.docs[f"{r.room_path}/versions/2"]
    await r.decide("propose_objects", 2, "req-prop-1", objects=_edit_of(v2))
    out = await r.decide("withdraw_change", 3, "req-wd-1")
    assert (out["decision"]["kind"], r.room["pendingVersion"]) == ("withdraw_change", None)
    for key in ("approval", "currentVersion", "reviewChecklist", "masterSelection"):
        assert r.room[key] == room_before[key]
    assert await _e1_view(r) == e1_before
    assert f"{r.room_path}/versions/3" in r.db.docs  # kept, not deleted
    await r.decide("propose_objects", 4, "req-prop-2", objects=_edit_of(v2, toggle=1))
    assert r.room["pendingVersion"] == 4


@pytest.mark.asyncio
async def test_on_a_frozen_room_only_the_pending_path_is_open():
    r = Room()
    await r.approved()
    frozen = frozenset({r.ref()})
    v2 = r.db.docs[f"{r.room_path}/versions/2"]
    reads = r.db.reads
    with pytest.raises(tx.DecisionRefusedError, match="ROOM_FROZEN"):
        await r.decide("edit_draft_objects", 2, "req-x", frozen=frozen, objects=_edit_of(v2))
    assert r.db.reads == reads  # refused before any read
    await r.decide("propose_objects", 2, "req-prop", frozen=frozen, objects=_edit_of(v2))
    assert (r.room["pendingVersion"], r.room["currentVersion"]) == (3, 2)
    await r.decide("withdraw_change", 3, "req-wd", frozen=frozen)
    assert r.room["pendingVersion"] is None
    with pytest.raises(tx.DecisionRefusedError, match="ROOM_FROZEN"):
        await r.decide("approve_change", 4, "req-apc", frozen=frozen, version=3, checklist=CHECKLIST)


@pytest.mark.asyncio
async def test_the_edit_actions_check_the_room_state_owner_and_edit():
    r = Room()
    await r.decide("select_master", 0, "req-1", group="A")
    v2 = r.db.docs[f"{r.room_path}/versions/2"]
    before = r.db.snapshot()
    with pytest.raises(BindingError, match="NOT_APPROVED"):
        await r.decide("propose_objects", 1, "req-2", objects=_edit_of(v2))
    with pytest.raises(BindingError, match="OWNER"):
        await r.decide("edit_draft_objects", 1, "req-3", by=b.owner_actor("u2"), objects=_edit_of(v2))
    unchanged = [dict(i, continuityEssential=not i["continuityEssential"]) if n == 0 else i
                 for n, i in enumerate(_edit_of(v2))]
    with pytest.raises(BindingError, match="NO_CHANGE"):
        await r.decide("edit_draft_objects", 1, "req-4", objects=unchanged)
    assert r.db.snapshot() == before
    await r.decide("approve", 1, "req-5", checklist=CHECKLIST)
    with pytest.raises(BindingError, match="APPROVED"):
        await r.decide("edit_draft_objects", 2, "req-6", objects=_edit_of(v2))


@pytest.mark.asyncio
async def test_an_object_edit_is_idempotent_and_conflict_safe():
    r = Room()
    await r.approved()
    v2 = r.db.docs[f"{r.room_path}/versions/2"]
    first = await r.decide("propose_objects", 2, "req-prop-1", objects=_edit_of(v2))
    snapshot = r.db.snapshot()
    again = await r.decide("propose_objects", 2, "req-prop-1", objects=_edit_of(v2))
    assert again["replayed"] is True and again["decision"] == first["decision"] and r.db.snapshot() == snapshot
    with pytest.raises(tx.DecisionRefusedError, match="decision_conflict"):
        await r.decide("withdraw_change", 2, "req-wd-stale")  # decided on the view before the proposal
    assert r.db.snapshot() == snapshot

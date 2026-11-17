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

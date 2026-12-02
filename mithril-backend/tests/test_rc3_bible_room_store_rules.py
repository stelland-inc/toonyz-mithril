"""Step 3 M4 (S3-301, S3-304): the rules of ``app.services.rc3_bible_room_store`` one by one, from the phase-end mutation
campaign on ``e11f4340`` (every survivor analysed in the review packet, ``03-evidence.md`` §4.6).

The acceptance tests are in ``test_rc3_bible_room_store``. This file pins the status of every refusal, the request
document and the result, the order a history is read in whatever order the documents come back, the two guards on what a
request writes, and how a busy or a lost race is reported. On the in-process Firestore of the Bible tests; $0.
"""

from __future__ import annotations

import google.api_core.exceptions as gexc
import pytest

from app.core import rc3_bible_room_records as rooms
from app.services import rc3_bible_room_store as store
from tests.rc3_bible_fake_firestore import FakeDocRef, FakeFirestore, FakeSnapshot
from tests.test_rc3_bible_room_store import (  # noqa: F401 (configured_allowlist is an autouse fixture)
    AT,
    CLIENT,
    KEY,
    OPS,
    OPTED_IN,
    OWNER,
    PIN,
    ROOM_PATH,
    ROOT,
    configured_allowlist,
    existing_docs,
    on,
    submit,
)

BASE = f"{ROOT}/roomRecords/{KEY}"
RENAME = [{"op": "set", "field": "name", "value": {"en": "renamed"}}]


async def refusal(coro):
    with pytest.raises(store.RoomStoreRefused) as err:
        await coro
    return err.value


@pytest.mark.asyncio
async def test_every_refusal_has_its_status_and_names_its_code_first():
    s = on()
    cases = [
        (s.submit("projects/a/b", KEY, "create", by=OWNER, at=AT, client=CLIENT, request_id="req_00001", args={}), 422, "ROOT"),
        (s.submit(ROOT, "kitchen", "create", by=OWNER, at=AT, client=CLIENT, request_id="req_00001", args={}), 422, "ROOM_KEY"),
        (s.submit(ROOT, KEY, "delete", by=OWNER, at=AT, client=CLIENT, request_id="req_00001", args={}), 422, "ACTION"),
        (s.submit(ROOT, KEY, "create", by=OWNER, at=AT, client=CLIENT, request_id="short", args={}), 422, "REQUEST_ID"),
        (s.submit(ROOT, KEY, "create", by=OWNER, at=AT, client=CLIENT, request_id="req_00001", args=[]), 422, "ARGS"),
        (submit(s, "change", {"ops": RENAME, "decisions": 0, "reason": "x"}, "req_00001"), 404, "NO_RECORD"),
        (submit(s, "create", {"ops": [], "reason": "x"}, "req_00002"), 422, "OPS"),
    ]
    for coro, status, code in cases:
        err = await refusal(coro)
        assert (err.status, err.code) == (status, code), err
        assert str(err).startswith(f"{code}: ")
    await submit(s, "create", {"ops": OPS, "reason": "x"}, "req_00003")
    err = await refusal(submit(s, "create", {"ops": OPS, "reason": "x"}, "req_00004"))
    assert (err.status, err.code) == (409, "EXISTS")
    err = await refusal(submit(s, "create", {"ops": OPS, "reason": "y"}, "req_00003"))
    assert (err.status, err.code) == (409, "REQUEST_MISMATCH")


@pytest.mark.asyncio
async def test_the_request_document_and_the_result_name_what_was_decided():
    db = FakeFirestore(existing_docs())
    args = {"ops": OPS[:2], "reason": "x"}
    made = await on(db).submit(ROOT, KEY, "create", by=OWNER, at=AT, client=CLIENT, request_id="req_create_1", args=args)
    assert made == {"decision": 1, "decisions": 1, "approved": None, "pending": 1, "replayed": False,
                    "written": [BASE, f"{BASE}/versions/1", f"{BASE}/decisions/1", f"{BASE}/requests/req_create_1",
                                PIN]}  # B-PIN: the project's first write pins it
    assert db.docs[f"{BASE}/requests/req_create_1"] == {
        "requestId": "req_create_1", "requestHash": rooms.digest({"action": "create", "args": args}), "by": OWNER,
        "at": AT, "action": "create",
        "result": {"decision": 1, "decisions": 1, "approved": None, "pending": 1}, **CLIENT}


@pytest.mark.asyncio
async def test_every_document_carries_the_servers_client_and_never_the_requests():
    """P4 (review-d M-1): head, version, decision and request documents, from the first write; args cannot set it."""
    db = FakeFirestore(existing_docs())
    s = on(db)
    before = set(db.snapshot())
    theirs = {"clientId": "client_b", "clientIdSource": "browser"}
    await submit(s, "create", {"ops": OPS[:2], "reason": "x", **theirs, "client": theirs}, "req_create_1")
    await submit(s, "change", {"ops": RENAME, "decisions": 1, "reason": "x", **theirs}, "req_change_1")
    written = {p: d for p, d in db.snapshot().items() if p not in before}
    assert sorted(written) == sorted([BASE, f"{BASE}/versions/1", f"{BASE}/decisions/1", f"{BASE}/decisions/2",
                                      f"{BASE}/requests/req_create_1", f"{BASE}/requests/req_change_1", PIN])
    pin = written.pop(PIN)  # B-PIN: the pin is Store A's document, exactly as Store A writes it, with no client label
    assert set(pin) == {"doc", "meta"}
    assert all({k: d[k] for k in store.CLIENT_FIELDS} == CLIENT for d in written.values())
    history = await s.history(ROOT, KEY)  # read as the room rules read it: the label is the store's, not the rules'
    assert all("clientId" not in d for d in [history["head"], *history["versions"], *history["decisions"]])
    assert rooms.history_errors(history) == []
    assert store.CLIENT_FIELDS == ("clientId", "clientIdSource")


@pytest.mark.asyncio
async def test_a_request_without_the_servers_client_is_refused_before_anything_is_read():
    db = FakeFirestore(existing_docs())
    for client in (None, {}, {"clientId": "internal"}, {**CLIENT, "x": "y"}, {**CLIENT, "clientId": ""},
                   {**CLIENT, "clientId": "a b"}, {**CLIENT, "clientIdSource": 5}, {**CLIENT, "clientId": "x" * 65}):
        err = await refusal(on(db).submit(ROOT, KEY, "create", by=OWNER, at=AT, client=client, request_id="req_00001",
                                          args={"ops": OPS, "reason": "x"}))
        assert (err.status, err.code) == (500, "CLIENT"), client
    assert db.reads == 0 and db.commits == 0
    assert store.require_client({"clientId": "x" * 64, "clientIdSource": "a:b_c-d"}) == {
        "clientId": "x" * 64, "clientIdSource": "a:b_c-d"}


@pytest.mark.asyncio
async def test_a_record_is_created_with_the_room_fields_it_is_given_or_their_defaults():
    s = on()
    await submit(s, "create", {"ops": OPS[:1], "reason": "x"}, "req_create_1")
    content = (await s.history(ROOT, KEY))["versions"][0]["content"]
    assert (content["roomType"], content["setting"], content["recurring"], content["placeIds"]) == (
        "unknown", "unknown", True, [])
    other = "room_other"
    await s.submit(ROOT, other, "create", by=OWNER, at=AT, client=CLIENT, request_id="req_create_2",
                   args={"ops": OPS[:1], "reason": "x", "roomType": "kitchen", "setting": "interior",
                         "recurring": False, "placeIds": ["L_KITCHEN"]})
    content = (await s.history(ROOT, other))["versions"][0]["content"]
    assert (content["roomType"], content["setting"], content["recurring"], content["placeIds"]) == (
        "kitchen", "interior", False, ["L_KITCHEN"])


@pytest.mark.asyncio
async def test_a_history_is_read_in_its_numbers_order_whatever_order_the_documents_come_in():
    db = FakeFirestore(existing_docs())
    s = on(db)
    await submit(s, "create", {"ops": OPS[:2], "reason": "x"}, "req_create_1")
    for n in range(1, 11):  # ten more decisions: decisions/10 sorts before decisions/2 by name
        await submit(s, "change", {"ops": [{"op": "set", "field": "name", "value": {"en": f"name {n}"}}],
                                   "decisions": n, "reason": "x"}, f"req_change_{n:02d}")
    await submit(s, "approve", {"version": 1, "decisions": 11, "reason": "x"}, "req_approve_1")
    await submit(s, "change", {"ops": RENAME, "decisions": 12, "reason": "x"}, "req_change_99")
    reversed_db = FakeFirestore(dict(reversed(list(db.docs.items()))))
    history = await on(reversed_db).history(ROOT, KEY)
    assert [d["n"] for d in history["decisions"]] == list(range(1, 14))
    assert [v["number"] for v in history["versions"]] == [1, 2]
    assert rooms.history_errors(history) == []
    assert (await on(reversed_db).approved_room(ROOT, KEY))["state"] == "approved"


@pytest.mark.asyncio
async def test_switched_off_the_read_is_not_approved_and_names_nothing_else():
    off = store.RoomRecordStore(FakeFirestore(existing_docs()), enabled=False)
    assert await off.approved_room(ROOT, KEY) == {"schema": "rc4.room_record.read.v1", "kind": "rc4.room_record",
                                                  "state": "not_approved"}


def _planned_with(monkeypatch, change_writes):
    """``_plan`` as it is, with its writes changed: what no plan makes today, which the store must still refuse."""
    real = store._plan

    def plan(*a, **k):
        planned = real(*a, **k)
        planned["writes"] = change_writes(planned["writes"])
        return planned

    monkeypatch.setattr(store, "_plan", plan)


@pytest.mark.asyncio
async def test_a_write_outside_the_record_refuses_the_whole_request(monkeypatch):
    db = FakeFirestore(existing_docs())
    before = db.snapshot()
    _planned_with(monkeypatch, lambda writes: [*writes, {"path": "../../environments/env_x", "op": "set", "data": {}}])
    err = await refusal(submit(on(db), "create", {"ops": OPS, "reason": "x"}, "req_create_1"))
    assert (err.status, err.code) == (500, "PATH_REFUSED")
    assert db.snapshot() == before


@pytest.mark.asyncio
async def test_a_version_that_is_not_pending_is_never_written_again(monkeypatch):
    plan_as_is = store._plan
    db = FakeFirestore(existing_docs())
    s = on(db)
    await submit(s, "create", {"ops": OPS[:2], "reason": "x"}, "req_create_1")
    await submit(s, "approve", {"version": 1, "decisions": 1, "reason": "x"}, "req_approve_1")
    before = db.snapshot()
    version_1 = before[f"{BASE}/versions/1"]
    _planned_with(monkeypatch, lambda writes: [*writes, {"path": "versions/1", "op": "set", "data": version_1}])
    err = await refusal(submit(s, "change", {"ops": RENAME, "decisions": 2, "reason": "x"}, "req_change_1"))
    assert (err.status, err.code) == (500, "VERSION_LOCKED")
    monkeypatch.setattr(store, "_plan", plan_as_is)  # the second case alone: a version never stored, not version 1 again
    _planned_with(monkeypatch, lambda writes: [*writes, {"path": "versions/9", "op": "set",
                                                         "data": {**version_1, "number": 9}}])
    err = await refusal(submit(s, "change", {"ops": RENAME, "decisions": 2, "reason": "x"}, "req_change_2"))
    assert (err.status, err.code) == (500, "VERSION_LOCKED")
    assert db.snapshot() == before


@pytest.mark.asyncio
async def test_a_document_created_twice_is_a_lost_race(monkeypatch):
    db = FakeFirestore(existing_docs())
    s = on(db)
    await submit(s, "create", {"ops": OPS[:2], "reason": "x"}, "req_create_1")
    _planned_with(monkeypatch, lambda writes: [{**w, "op": "create"} if w["path"] == "" else w for w in writes])
    err = await refusal(submit(s, "change", {"ops": RENAME, "decisions": 1, "reason": "x"}, "req_change_1"))
    assert (err.status, err.code) == (409, "STALE")


@pytest.mark.asyncio
async def test_a_request_document_is_created_never_written_over_even_when_a_read_missed_it(monkeypatch):
    request = f"{BASE}/requests/req_create_1"
    theirs = {"requestId": "req_create_1", "requestHash": "theirs", "by": OWNER, "at": AT, "action": "create",
              "result": {}}
    db = FakeFirestore({**existing_docs(), request: theirs})
    real_get = FakeDocRef.get

    async def missed(self, transaction=None):
        snap = await real_get(self, transaction)
        return FakeSnapshot(self.path, None) if self.path == request else snap  # a read that did not see it

    monkeypatch.setattr(FakeDocRef, "get", missed)
    err = await refusal(submit(on(db), "create", {"ops": OPS, "reason": "x"}, "req_create_1"))
    assert (err.status, err.code) == (409, "STALE")
    assert db.snapshot()[request] == theirs and f"{BASE}" not in db.snapshot()


@pytest.mark.asyncio
async def test_a_record_busy_on_every_attempt_is_busy_after_five():
    db = FakeFirestore(existing_docs())
    db.abort_commits = 99
    err = await refusal(submit(on(db), "create", {"ops": OPS, "reason": "x"}, "req_create_1"))
    assert (err.status, err.code) == (503, "BUSY") and db.attempts == 5
    assert store.MAX_ATTEMPTS == 5


@pytest.mark.asyncio
async def test_a_busy_read_is_busy_and_any_other_failure_is_not_hidden(monkeypatch):
    request = f"{BASE}/requests/req_create_1"

    async def aborted(self, transaction=None):
        if self.path == request:
            raise gexc.Aborted("contention while reading")
        return await real_get(self, transaction)

    real_get = FakeDocRef.get
    monkeypatch.setattr(FakeDocRef, "get", aborted)
    err = await refusal(submit(on(), "create", {"ops": OPS, "reason": "x"}, "req_create_1"))
    assert (err.status, err.code) == (503, "BUSY")
    monkeypatch.setattr(FakeDocRef, "get", real_get)

    def broken(*a, **k):
        raise ValueError("a defect")

    monkeypatch.setattr(store, "_plan", broken)
    with pytest.raises(ValueError, match="a defect") as err:
        await submit(on(), "create", {"ops": OPS, "reason": "x"}, "req_create_1")
    assert not isinstance(err.value, store.RoomStoreRefused)


@pytest.mark.asyncio
async def test_an_import_reads_the_rooms_current_version_or_its_first_and_names_each_refusal():
    db = FakeFirestore(existing_docs())
    room = db.docs[ROOM_PATH]
    db.docs[ROOM_PATH] = {k: v for k, v in room.items() if k != "currentVersion"}
    db.docs[f"{ROOM_PATH}/versions/1"] = {**db.docs[f"{ROOM_PATH}/versions/3"], "version": 1}
    plan = await on(db).plan_import(ROOT, "env_x", "room_x", at=AT, opted_in=OPTED_IN)
    assert plan["existing"]["layoutVersion"] == 1
    for env_id, room_id, status, code in (("env_x", "room_none", 404, "NO_ROOM"), ("env/x", "room_x", 422, "ROOM")):
        err = await refusal(on(db).plan_import(ROOT, env_id, room_id, at=AT, opted_in=OPTED_IN))
        assert (err.status, err.code) == (status, code)
    db.docs.pop(f"{ROOM_PATH}/versions/1")
    err = await refusal(on(db).plan_import(ROOT, "env_x", "room_x", at=AT, opted_in=OPTED_IN))
    assert (err.status, err.code) == (404, "NO_VERSION")
    db.docs[ROOM_PATH] = {"roomId": 5, "currentVersion": 3}
    err = await refusal(on(db).plan_import(ROOT, "env_x", "room_x", at=AT, opted_in=OPTED_IN))
    assert (err.status, err.code) == (422, "NOT_A_ROOM")
    frozen = "IvPqLgt2BOLTYtxQHMAu"
    err = await refusal(on(db).plan_import(f"projects/{frozen}", "env_x", "room_x", at=AT,
                                           opted_in=frozenset({frozen})))
    assert (err.status, err.code) == (403, "FROZEN")


@pytest.mark.asyncio
async def test_a_stored_document_that_lost_its_number_is_read_first_and_the_seal_breaks():
    db = FakeFirestore(existing_docs())
    s = on(db)
    await submit(s, "create", {"ops": OPS[:2], "reason": "x"}, "req_create_1")
    db.write(f"{BASE}/versions/stray", {"schema": rooms.VERSION_SCHEMA})
    db.write(f"{BASE}/decisions/stray", {"schema": rooms.DECISION_SCHEMA})
    history = await s.history(ROOT, KEY)
    assert [v.get("number") for v in history["versions"]] == [None, 1]
    assert [d.get("n") for d in history["decisions"]] == [None, 1]
    assert rooms.history_errors(history) == ["decisions.1: ENTRY"]
    assert (await s.approved_room(ROOT, KEY))["state"] == "broken"

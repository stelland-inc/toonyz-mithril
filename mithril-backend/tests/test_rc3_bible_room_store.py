"""Step 3 M4 (S3-301, S3-304): the room-record store, ``app.services.rc3_bible_room_store``, on the in-process Firestore
of the Bible tests (``tests.rc3_bible_fake_firestore``, driven by the real ``async_transactional`` loop). No emulator, no
network, $0.

What is proved: with the switch off nothing answers and nothing is read; a room record is created and approved with no
picture; every write lands in ``projects/{p}/roomRecords`` and no existing Background Bible document changes; an import
is a dry run that only reads; a series root is refused; requests replay and stale requests are refused. B-PIN's own
tests are in ``test_rc3_bible_room_store_pin``.
"""

from __future__ import annotations

import pytest

from app.core import rc3_bible_room_records as rooms
from app.services import rc3_bible_room_store as store
from tests.rc3_bible_fake_firestore import FakeFirestore
from tests.test_rc3_camera import narin_room

ROOT = "projects/p1"
AT = "2026-11-30T10:00:00+07:00"
LATER = "2026-11-30T11:00:00+07:00"
OWNER = "owner:uid_owner"
APPROVERS = frozenset({"uid_owner"})
REF = "k1:" + "b" * 64
# P4: the server's client, as the route gives it (rc4_room_records.client_of)
CLIENT = {"clientId": "internal", "clientIdSource": "server_internal_default"}  # a session reference as Store A's configured_reference makes it
KEY = "room_test_room"
ROOM_PATH = f"{ROOT}/environments/env_x/rooms/room_x"
OPTED_IN = frozenset({"p1"})
PIN = f"{ROOT}/rc3Step3/scope"  # B-PIN: Store A's scope pin of the project (``rc3_step3_scope.pin_path``)


def existing_docs():
    """An existing Background Bible room (the recorded test room) and a sheet beside it."""
    room = narin_room()
    version = room.pop("version")
    return {f"{ROOT}": {"ownerId": "uid_browser_set"},
            f"{ROOT}/environments/env_x": {"envId": "env_x", "placeIds": ["L_ROOM"]},
            ROOM_PATH: {**room, "roomId": "room_x", "currentVersion": 3},
            f"{ROOM_PATH}/versions/3": version,
            f"{ROOT}/backgroundSheets/bg1": {"name": "room"}}


OPS = [{"op": "set", "field": "name", "value": {"en": "test room"}},
       {"op": "add_object", "objectId": "obj_air_conditioner", "kindKey": "air_conditioner", "category": "fixture",
        "name": {"en": "air conditioner"}},
       {"op": "add_object", "objectId": "obj_air_conditioner_2", "kindKey": "air_conditioner", "category": "fixture",
        "name": {"en": "air conditioner"}},
       {"op": "add_constraint", "constraintId": "cnt_air_conditioner", "type": "count", "kindKey": "air_conditioner",
        "equals": 1, "stated": {"en": "one unit"}}]


def allow(monkeypatch, uids):
    """The server's approver allowlist, as Store A's guard parses it; the store reads it itself (SA-2).
    ``test_the_store_reads_the_allowlist_from_the_servers_settings`` goes through the setting itself."""
    from app.core import rc3_step3_approvers as guard

    monkeypatch.setattr(guard, "configured", lambda: guard.allowlist(uids))


@pytest.fixture(autouse=True)
def configured_allowlist(monkeypatch):
    allow(monkeypatch, ",".join(sorted(APPROVERS)))


def on(db=None):
    return store.RoomRecordStore(db or FakeFirestore(existing_docs()), enabled=True)


async def submit(s, action, args, request_id, by=OWNER, **extra):
    return await s.submit(ROOT, KEY, action, by=by, at=LATER, client=CLIENT, request_id=request_id, args=args,
                          **{"session_ref": REF, **extra})


def refused(code, err):
    assert err.value.code == code, err.value
    return err.value


@pytest.mark.asyncio
async def test_switched_off_nothing_answers_and_nothing_is_read():
    db = FakeFirestore(existing_docs())
    off = store.RoomRecordStore(db, enabled=False)
    for call in (off.submit(ROOT, KEY, "create", by=OWNER, at=AT, client=CLIENT, request_id="req_00001", args={"ops": OPS}),
                 off.history(ROOT, KEY), off.plan_import(ROOT, "env_x", "room_x", at=AT, opted_in=OPTED_IN)):
        with pytest.raises(store.RoomStoreRefused) as err:
            await call
        assert refused("ROOM_RECORDS_OFF", err).status == 404
    assert (await off.approved_room(ROOT, KEY))["state"] == "not_approved"
    assert db.reads == 0 and db.commits == 0


@pytest.mark.asyncio
async def test_the_switch_defaults_off(monkeypatch):
    from app.config import Settings, get_settings

    assert Settings.model_fields["rc4_room_records_enabled"].default is False
    monkeypatch.delenv("RC4_ROOM_RECORDS_ENABLED", raising=False)
    get_settings.cache_clear()
    try:
        assert store.RoomRecordStore(FakeFirestore()).enabled is False
        monkeypatch.setenv("RC4_ROOM_RECORDS_ENABLED", "true")
        get_settings.cache_clear()
        assert store.RoomRecordStore(FakeFirestore()).enabled is True
    finally:
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_created_and_approved_with_no_picture_and_only_its_own_documents_written():
    db = FakeFirestore(existing_docs())
    before = db.snapshot()
    s = on(db)
    made = await submit(s, "create", {"ops": OPS, "reason": "the room before any picture"}, "req_create_1")
    assert made["decisions"] == 1 and made["pending"] == 1 and made["replayed"] is False
    with pytest.raises(store.RoomStoreRefused) as err:
        await submit(s, "approve", {"version": 1, "decisions": 1, "reason": "x"}, "req_approve_1")
    assert refused("NOT_APPROVABLE", err).extra["refused"][0]["code"] == "COUNT"
    await submit(s, "change", {"ops": [{"op": "remove_object", "object": "obj_air_conditioner_2", "reason": "one"}],
                               "decisions": 1, "reason": "one unit"}, "req_change_1")
    done = await submit(s, "approve", {"version": 1, "decisions": 2, "reason": "checked"}, "req_approve_2",
                        session_ref=REF)
    assert done["approved"] == 1 and done["pending"] is None
    after = db.snapshot()
    assert {p: d for p, d in after.items() if p in before} == before  # no existing document changed
    assert all(p.startswith(f"{ROOT}/roomRecords/{KEY}") for p in after.keys() - before.keys() - {PIN})
    assert PIN in after.keys() - before.keys()  # B-PIN: and the project's scope pin, Store A's marker
    read = await s.approved_room(ROOT, KEY)
    assert read["state"] == "approved" and read["counts"] == {"air_conditioner": 1}
    assert read["approval"] == {"by": OWNER, "at": LATER, "identity": "unverified", "session": REF}
    history = await s.history(ROOT, KEY)
    assert rooms.history_errors(history) == []


@pytest.mark.asyncio
async def test_a_request_replays_and_another_under_its_id_is_refused():
    s = on()
    first = await submit(s, "create", {"ops": OPS, "reason": "x"}, "req_create_1")
    again = await submit(s, "create", {"ops": OPS, "reason": "x"}, "req_create_1")
    assert again == {**first, "replayed": True, "written": []}
    with pytest.raises(store.RoomStoreRefused) as err:
        await submit(s, "create", {"ops": OPS, "reason": "other"}, "req_create_1")
    refused("REQUEST_MISMATCH", err)
    with pytest.raises(store.RoomStoreRefused) as err:
        await submit(s, "create", {"ops": OPS, "reason": "x"}, "req_create_1", by="script:rc4_room_import")
    refused("REQUEST_MISMATCH", err)
    with pytest.raises(store.RoomStoreRefused) as err:
        await submit(s, "create", {"ops": OPS, "reason": "x"}, "req_create_2")
    refused("EXISTS", err)


@pytest.mark.asyncio
async def test_a_stale_change_and_a_competing_commit_are_refused():
    db = FakeFirestore(existing_docs())
    s = on(db)
    await submit(s, "create", {"ops": OPS, "reason": "x"}, "req_create_1")
    rename = {"ops": [{"op": "set", "field": "name", "value": {"en": "renamed"}}], "decisions": 0, "reason": "x"}
    with pytest.raises(store.RoomStoreRefused) as err:
        await submit(s, "change", rename, "req_change_1")
    assert refused("STALE", err).status == 409

    async def competitor():  # another change is committed between this one's read and its commit
        await submit(s, "change", {**rename, "decisions": 1, "reason": "the other one"}, "req_other_1")

    attempts = db.attempts
    db.before_commit = competitor
    with pytest.raises(store.RoomStoreRefused) as err:
        await submit(s, "change", {**rename, "decisions": 1}, "req_change_2")
    assert refused("STALE", err).extra == {"decisions": 2}
    assert db.attempts - attempts == 3  # this one, the competitor's, and this one's retry, which read it all again
    history = await s.history(ROOT, KEY)
    assert [d["reason"] for d in history["decisions"]] == ["x", "the other one"]
    assert f"{ROOT}/roomRecords/{KEY}/requests/req_change_2" not in db.docs


@pytest.mark.asyncio
async def test_series_roots_and_bad_names_are_refused():
    s = on()
    with pytest.raises(store.RoomStoreRefused) as err:
        await s.submit("series/s1", KEY, "create", by=OWNER, at=AT, client=CLIENT, request_id="req_create_1", args={"ops": OPS})
    assert refused("SERIES_GATE_CLOSED", err).status == 403
    assert (await s.approved_room("series/s1", KEY))["state"] == "gate_closed"
    for root, key, code in (("projects/p1/x", KEY, "ROOT"), ("projects/p1", "kitchen", "ROOM_KEY")):
        with pytest.raises(store.RoomStoreRefused) as err:
            await s.submit(root, key, "create", by=OWNER, at=AT, client=CLIENT, request_id="req_create_1", args={})
        refused(code, err)
    for action, request_id, args, code in (("delete", "req_00001", {}, "ACTION"), ("create", "short", {}, "REQUEST_ID"),
                                           ("create", "req_00001", [], "ARGS"),
                                           ("change", "req_00001", {"decisions": 0}, "NO_RECORD")):
        with pytest.raises(store.RoomStoreRefused) as err:
            await s.submit(ROOT, KEY, action, by=OWNER, at=AT, client=CLIENT, request_id=request_id, args=args)
        refused(code, err)
    with pytest.raises(store.RoomStoreRefused) as err:
        await s.plan_import("series/s1", "env_x", "room_x", at=AT, opted_in=frozenset({"s1"}))
    refused("SERIES_GATE_CLOSED", err)


@pytest.mark.asyncio
async def test_the_store_reads_the_allowlist_from_the_servers_settings(monkeypatch):
    from app import config
    from app.core import rc3_step3_approvers as guard

    monkeypatch.undo()  # the real guard, read from the settings
    import inspect

    assert {"approvers", "identity_verified"}.isdisjoint(inspect.signature(store.RoomRecordStore.submit).parameters)
    settings = {"uids": ""}
    monkeypatch.setattr(config, "get_settings",
                        lambda: config.Settings(_env_file=None, rc3_step3_approver_uids=settings["uids"]))
    s = on()
    with pytest.raises(store.RoomStoreRefused) as err:
        await submit(s, "create", {"ops": OPS[:2], "reason": "x"}, "req_create_1")
    refused("NOT_APPROVER", err)
    settings["uids"] = " uid_other , uid_owner "
    assert guard.configured() == frozenset({"uid_other", "uid_owner"})
    assert (await submit(s, "create", {"ops": OPS[:2], "reason": "x"}, "req_create_2"))["pending"] == 1


@pytest.mark.asyncio
async def test_approval_needs_the_servers_allowlist_never_the_environment_owner(monkeypatch):
    s = on()
    await submit(s, "create", {"ops": OPS[:2], "reason": "x"}, "req_create_1")
    # the project document names a browser-set ownerId; it decides nothing here
    with pytest.raises(store.RoomStoreRefused) as err:
        await s.submit(ROOT, KEY, "approve", by="owner:uid_browser_set", at=LATER, client=CLIENT, request_id="req_approve_1",
                       args={"version": 1, "decisions": 1, "reason": "x"}, session_ref=REF)
    refused("NOT_APPROVER", err)
    allow(monkeypatch, "")  # no allowlist configured: the owner is on none
    with pytest.raises(store.RoomStoreRefused) as err:
        await s.submit(ROOT, KEY, "approve", by=OWNER, at=LATER, client=CLIENT, request_id="req_approve_2",
                       args={"version": 1, "decisions": 1, "reason": "x"}, session_ref=REF)
    refused("NOT_APPROVER", err)
    with pytest.raises(store.RoomStoreRefused) as err:
        await s.submit(ROOT, KEY, "approve", by="script:rc4_room_import", at=LATER, client=CLIENT, request_id="req_approve_3",
                       args={"version": 1, "decisions": 1, "reason": "x"}, session_ref=REF)
    refused("NO_APPROVER", err)
    allow(monkeypatch, "uid_owner")
    with pytest.raises(store.RoomStoreRefused) as err:
        await s.submit(ROOT, KEY, "approve", by=OWNER, at=LATER, client=CLIENT, request_id="req_approve_4",
                       args={"version": 1, "decisions": 1, "reason": "x"})
    refused("SESSION_REF", err)  # a decision without the session reference
    out = await submit(s, "discard", {"version": 1, "decisions": 1, "reason": "start again"}, "req_discard_1")
    assert out["pending"] is None and out["approved"] is None


@pytest.mark.asyncio
async def test_a_quote_is_refused_while_no_text_is_given():
    s = on()
    ops = [*OPS[:1], {**OPS[1], "quote": "에어컨", "paragraph": "P0001", "episode": "1"}]
    with pytest.raises(store.RoomStoreRefused) as err:
        await submit(s, "create", {"ops": ops, "reason": "x"}, "req_create_1")
    refused("NO_TEXT", err)


@pytest.mark.asyncio
async def test_an_import_is_a_dry_run_that_only_reads():
    db = FakeFirestore(existing_docs())
    before = db.snapshot()
    plan = await on(db).plan_import(ROOT, "env_x", "room_x", at=AT, opted_in=OPTED_IN, name={"en": "the test room"})
    assert db.snapshot() == before and db.commits == 0 and db.staged == 0
    assert plan["writes"] == [] and [q["kindKey"] for q in plan["questions"]] == ["air_conditioner"]
    assert plan["existing"]["layoutVersion"] == 3
    for env_id, room_id, code in (("env_x", "room_none", "NO_ROOM"), ("env/x", "room_x", "ROOM")):
        with pytest.raises(store.RoomStoreRefused) as err:
            await on(db).plan_import(ROOT, env_id, room_id, at=AT, opted_in=OPTED_IN)
        refused(code, err)
    db.docs.pop(f"{ROOM_PATH}/versions/3")
    with pytest.raises(store.RoomStoreRefused) as err:
        await on(db).plan_import(ROOT, "env_x", "room_x", at=AT, opted_in=OPTED_IN)
    refused("NO_VERSION", err)


def test_a_record_writes_only_its_own_documents():
    base = f"{ROOT}/roomRecords/{KEY}"
    assert store.is_record_path(base, ROOT, KEY)
    for ok in ("versions/1", "decisions/12", "requests/req_00001"):
        assert store.is_record_path(f"{base}/{ok}", ROOT, KEY)
    for bad in (f"{base}/views/1", f"{base}/versions/1/x", f"{ROOT}/roomRecords/room_other",
                f"{ROOT}/environments/env_x/rooms/room_x", f"{base}x"):
        assert not store.is_record_path(bad, ROOT, KEY)


@pytest.mark.asyncio
async def test_a_person_not_on_the_allowlist_writes_nothing_and_is_refused_before_any_read():
    db = FakeFirestore(existing_docs())
    s = on(db)
    for action in ("create", "change", "approve", "discard"):
        with pytest.raises(store.RoomStoreRefused) as err:
            await s.submit(ROOT, KEY, action, by="owner:uid_browser_set", at=AT, client=CLIENT, request_id="req_00001",
                           args={"ops": OPS, "reason": "x"}, session_ref=REF)
        assert refused("NOT_APPROVER", err).status == 403
    assert db.reads == 0 and db.commits == 0
    # a machine writer may create, and only suggests
    made = await s.submit(ROOT, KEY, "create", by="script:rc4_room_import", at=AT, client=CLIENT, request_id="req_00002",
                          args={"ops": OPS[:2], "reason": "x"})
    history = await s.history(ROOT, KEY)
    assert made["pending"] == 1 and history["versions"][0]["content"]["objects"][0]["name"]["origin"] == "suggested"


@pytest.mark.asyncio
async def test_a_machine_write_names_the_approver_who_asked_for_it(monkeypatch):
    """Review B-4: an import is written as the importer (a machine), and the request document names the person who
    asked (``requestedBy``). Only an approver may be named; a repeat by anyone else under the same id is refused."""
    machine = "script:rc4_room_import"
    allow(monkeypatch, "uid_owner,uid_other")
    db = FakeFirestore(existing_docs())
    s = on(db)
    with pytest.raises(store.RoomStoreRefused) as err:  # a person not on the allowlist: before any read
        await s.submit(ROOT, KEY, "create", by=machine, at=AT, client=CLIENT, request_id="req_00001",
                       args={"ops": OPS[:2], "reason": "x"}, requested_by="owner:uid_browser_set")
    assert refused("NOT_APPROVER", err).status == 403 and (db.reads, db.commits) == (0, 0)
    made = await s.submit(ROOT, KEY, "create", by=machine, at=AT, client=CLIENT, request_id="req_00002",
                          args={"ops": OPS[:2], "reason": "x"}, requested_by=OWNER)
    request = db.docs[f"{ROOT}/roomRecords/{KEY}/requests/req_00002"]
    assert (request["by"], request["requestedBy"]) == (machine, OWNER)
    assert "requestedBy" not in db.docs[f"{ROOT}/roomRecords/{KEY}/decisions/1"]  # the record's history is unchanged
    again = await s.submit(ROOT, KEY, "create", by=machine, at=AT, client=CLIENT, request_id="req_00002",
                           args={"ops": OPS[:2], "reason": "x"}, requested_by=OWNER)
    assert again == {**made, "replayed": True, "written": []}
    for other in ("owner:uid_other", None):
        with pytest.raises(store.RoomStoreRefused) as err:
            await s.submit(ROOT, KEY, "create", by=machine, at=AT, client=CLIENT, request_id="req_00002",
                           args={"ops": OPS[:2], "reason": "x"}, requested_by=other)
        refused("REQUEST_MISMATCH", err)
    plain = await submit(s, "change", {"ops": [{"op": "set", "field": "name", "value": {"en": "x"}}], "decisions": 1,
                                       "reason": "x"}, "req_00003")
    assert plain["replayed"] is False
    assert "requestedBy" not in db.docs[f"{ROOT}/roomRecords/{KEY}/requests/req_00003"]


@pytest.mark.asyncio
async def test_an_import_reads_nothing_unless_the_project_is_opted_in_and_never_the_frozen_project():
    db = FakeFirestore(existing_docs())
    for opted_in, code in ((frozenset(), "NOT_OPTED_IN"), (frozenset({"p2"}), "NOT_OPTED_IN"), (None, "NOT_OPTED_IN"),
                           (["p1"], "NOT_OPTED_IN")):
        with pytest.raises(store.RoomStoreRefused) as err:
            await on(db).plan_import(ROOT, "env_x", "room_x", at=AT, opted_in=opted_in)
        assert refused(code, err).status == 403
    frozen = "IvPqLgt2BOLTYtxQHMAu"
    with pytest.raises(store.RoomStoreRefused) as err:
        await on(db).plan_import(f"projects/{frozen}", "env_x", "room_x", at=AT, opted_in=frozenset({frozen}))
    refused("FROZEN", err)
    assert db.reads == 0


@pytest.mark.asyncio
async def test_a_production_read_counts_no_approval_made_before_design_a():
    s = on()
    await submit(s, "create", {"ops": OPS[:2], "reason": "x"}, "req_create_1")
    await submit(s, "approve", {"version": 1, "decisions": 1, "reason": "x"}, "req_approve_1")
    assert (await s.approved_room(ROOT, KEY))["state"] == "approved"
    assert await s.approved_room(ROOT, KEY, production=True) == {
        "schema": rooms.READ_SCHEMA, "kind": "rc4.room_record", "state": "not_approved", "roomKey": KEY,
        "why": "unverified"}


def test_the_frozen_project_is_the_one_m1_5_never_imports():
    from app.core import rc3_step3_import

    assert store.FROZEN == rc3_step3_import.FROZEN


@pytest.mark.asyncio
async def test_the_page_lists_only_room_records_and_existing_rooms_with_ids_of_their_form():
    """S3-302: ``record_keys`` and ``existing_rooms`` answer nothing with the switch off, and leave out a document whose
    id is not of a room record's (or an environment's or room's) form."""
    docs = existing_docs()
    docs[ROOM_PATH]["name"] = {"en": "test room"}
    docs = {**docs,
            f"{ROOT}/roomRecords/notes": {"x": 1},
            f"{ROOT}/environments/env x": {"envId": "env x"},
            f"{ROOT}/environments/env x/rooms/room_y": {"name": {"en": "hidden"}, "currentVersion": 1},
            f"{ROOT}/environments/env_x/rooms/room z": {"name": {"en": "hidden"}, "currentVersion": 1}}
    db = FakeFirestore(docs)
    off = store.RoomRecordStore(db, enabled=False)
    for call in (off.record_keys(ROOT), off.existing_rooms(ROOT)):
        with pytest.raises(store.RoomStoreRefused) as err:
            await call
        assert refused("ROOM_RECORDS_OFF", err).status == 404
    assert db.reads == 0
    s = on(db)
    await submit(s, "create", {"ops": OPS[:2], "reason": "x"}, "req_create_1")
    assert await s.record_keys(ROOT) == [KEY]
    assert await s.existing_rooms(ROOT) == [{"envId": "env_x", "roomId": "room_x", "name": {"en": "test room"},
                                             "currentVersion": 3}]

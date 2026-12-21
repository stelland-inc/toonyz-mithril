"""B-PIN (CD-39, A09-R-M1): the room-record store keeps Store A's scope rule (Q13 D) and writes Store A's scope pin.

The Q13-a membership guard of the proposed rules r3 (A-09) keys on one document: ``projects/{p}/rc3Step3/scope``
(``hasStep3Records``). Store A creates it with a project's first record; before B-PIN the room store wrote room records
without it and never read the project's ``seriesId``. What is proved here, on the in-process Firestore of the Bible
tests (driven by the real ``async_transactional`` loop; no emulator, no network, $0):

- the project's first room write creates the pin, in the same commit, exactly as Store A writes it (``scope.pin_doc``:
  no client label), so Store A's own scope check takes it; every later write, and a project Store A pinned first, gets
  no new pin, and the pin is never written again;
- a project whose document names a series is refused before anything is written (``SERIES_GATE_CLOSED``), as are a
  missing project, a malformed series name, a pin for another root and a pin that is not the store's; each before a
  replay is answered too, as Store A answers a repeat only after its scope check;
- room records written before B-PIN (no pin) are pinned at the project's next write, as Store A's are;
- the import's dry run checks the scope before it reads any room, and the import's write carries the pin;
- the scope is read in the write transaction: a project that joins a series, or a pin another store creates, between
  the read and the commit makes the commit read again;
- the room store mirrors Store A's rule rather than importing it (only Store A may read ``rc3_step3_scope`` and the
  planner: ``test_rc3_step3_store_plan::test_the_planner_only_reads_the_pure_modules_and_nothing_reads_it``), so every
  value and verdict of the mirror is held equal to Store A's own functions here, case by case.
"""

from __future__ import annotations

import pytest

from app.core import rc3_step3_scope as scope
from app.core import rc3_step3_store_plan as planner
from app.services import rc3_bible_room_store as store
from tests.rc3_bible_fake_firestore import FakeFirestore
from tests.test_rc3_bible_room_store import (  # noqa: F401 (configured_allowlist is an autouse fixture)
    AT,
    CLIENT,
    KEY,
    LATER,
    OPS,
    OPTED_IN,
    OWNER,
    PIN,
    REF,
    ROOT,
    configured_allowlist,
    existing_docs,
    on,
    submit,
)

BASE = f"{ROOT}/roomRecords/{KEY}"
RENAME = [{"op": "set", "field": "name", "value": {"en": "renamed"}}]
IMPORTER = "script:rc4_room_import"


async def refusal(coro):
    with pytest.raises(store.RoomStoreRefused) as err:
        await coro
    return err.value


def db_with(**project_fields):
    """The existing documents, the project's own document changed by ``project_fields`` (None removes a field)."""
    docs = existing_docs()
    docs[ROOT] = {k: v for k, v in {**docs[ROOT], **project_fields}.items() if v is not None}
    return FakeFirestore(docs)


async def create(s, request_id="req_create_1", by=OWNER):
    return await s.submit(ROOT, KEY, "create", by=by, at=AT, client=CLIENT, request_id=request_id,
                          args={"ops": OPS[:2], "reason": "x"}, session_ref=REF)


# --- the mirror is Store A's rule ----------------------------------------------------------------------------------


def store_a_verdict(root, project, pin):
    try:
        scope.scope_of(root, project, pin)
    except planner.PlanError as err:
        return "ROOT" if err.code == "ADDRESS" else err.code
    return None


def room_verdict(root, project, pin):
    try:
        store.scope_check(root, project, pin)
    except store.RoomStoreRefused as err:
        return err.code
    return None


GOOD_PIN = scope.pin_doc(ROOT, "p1", by=OWNER, at=AT)
CASES = [
    (ROOT, {}, None), (ROOT, {"ownerId": "u"}, GOOD_PIN), (ROOT, None, None), (ROOT, None, GOOD_PIN), (ROOT, [], None),
    (ROOT, "x", None), (ROOT, {"seriesId": None}, None), (ROOT, {"seriesId": ""}, GOOD_PIN),
    (ROOT, {"seriesId": "s1"}, None), (ROOT, {"seriesId": "s1"}, GOOD_PIN), (ROOT, {"seriesId": "s_1-2"}, None),
    (ROOT, {"seriesId": "__s__"}, None), (ROOT, {"seriesId": "s/1"}, None), (ROOT, {"seriesId": "s" * 129}, None),
    (ROOT, {"seriesId": "s" * 128}, None), (ROOT, {"seriesId": 0}, None), (ROOT, {"seriesId": False}, None),
    (ROOT, {"seriesId": 3}, None), (ROOT, {"seriesId": ["s1"]}, None), (ROOT, {"seriesId": " "}, None),
    (ROOT, {}, scope.pin_doc("series/s1", "p1", by=OWNER, at=AT)),
    (ROOT, {}, scope.pin_doc("projects/p2", "p1", by=OWNER, at=AT)),
    (ROOT, {}, scope.pin_doc(ROOT, "p2", by=OWNER, at=AT)), (ROOT, {}, {**GOOD_PIN, **CLIENT}),
    (ROOT, {}, {"doc": GOOD_PIN["doc"]}), (ROOT, {}, {"doc": None, "meta": {}}), (ROOT, {}, GOOD_PIN["doc"]),
    (ROOT, {}, {"doc": {**GOOD_PIN["doc"], "extra": 1}, "meta": {}}),
    (ROOT, {}, {"doc": {**GOOD_PIN["doc"], "schema": "rc3Step3Scope/2"}, "meta": {}}),
    (ROOT, {}, {"doc": {**GOOD_PIN["doc"], "root": 7}, "meta": {}}), (ROOT, {}, {"doc": {**GOOD_PIN["doc"]}, "meta": None}),
    (ROOT, {}, []), (ROOT, {}, "pin"), (ROOT, {"seriesId": 3}, {**GOOD_PIN, **CLIENT}), (ROOT, None, "pin"),
    ("projects/__p1__", {}, None), ("projects/__p1", {}, None), ("projects/p__1__", {}, None), ("projects/" + "p" * 128, {}, None),
]


def in_a_series(project):
    return isinstance(project, dict) and project.get("seriesId") not in (None, "")


@pytest.mark.parametrize(("root", "project", "pin"), [c for c in CASES if in_a_series(c[1])])
def test_an_episode_of_a_series_has_cards_but_no_room_records_yet(root, project, pin):
    """Owner decision 2026-12-19 opened the character cards to the episodes of a series, not the room records: those still
    refuse every series, by the rule both stores had."""
    assert room_verdict(root, project, pin) in ("SERIES_GATE_CLOSED", "SERIES_ID")
    assert store_a_verdict(root, project, pin) in (None, scope.PIN_STORED)


@pytest.mark.parametrize(("root", "project", "pin"), [c for c in CASES if not in_a_series(c[1])])
def test_the_room_stores_verdict_is_store_as_case_by_case(root, project, pin):
    assert room_verdict(root, project, pin) == store_a_verdict(root, project, pin)


def test_the_mirrored_values_are_store_as():
    assert (store.PIN_SCHEMA, store.PIN_RULES, store._PIN_FIELDS) == (scope.SCOPE_SCHEMA, planner.RULES, scope._PIN_FIELDS)
    assert store._SCOPE_ID.pattern == planner._ID and scope.SERIES_GATE_OPEN is False
    for project_id, root in (("p1", ROOT), ("p_2-x", "projects/p_2-x")):
        assert store.pin_path(project_id) == scope.pin_path(project_id)
        for by, at in ((OWNER, AT), (IMPORTER, LATER), ("model:room_reader", "2026-11-30T10:00:00.5Z")):
            assert store.pin_doc(root, project_id, by=by, at=at) == scope.pin_doc(root, project_id, by=by, at=at)


@pytest.mark.parametrize(("project", "pin", "status", "detail"), [
    (None, None, 404, {"project": "p1"}), ({}, {**GOOD_PIN, **CLIENT}, 409, {"project": "p1"}),
    ({}, scope.pin_doc("series/s1", "p1", by=OWNER, at=AT), 409, {"root": ROOT, "pinned": "series/s1"}),
])
def test_each_refusal_has_its_status_and_store_as_detail(project, pin, status, detail):
    with pytest.raises(store.RoomStoreRefused) as err:
        store.scope_check(ROOT, project, pin)
    with pytest.raises(planner.PlanError) as theirs:
        scope.scope_of(ROOT, project, pin)
    assert (err.value.status, err.value.extra, err.value.code) == (status, detail, theirs.value.code)
    assert theirs.value.detail == detail
    assert str(err.value) == str(theirs.value)  # the same words


# --- the pin -------------------------------------------------------------------------------------------------------


def test_the_pin_is_the_document_the_proposed_rules_guard_reads():
    """r3's ``hasStep3Records(projectId)`` is ``exists(.../projects/$(projectId)/rc3Step3/scope)``: the same address."""
    assert PIN == "projects/p1/rc3Step3/scope" == scope.pin_path("p1")


@pytest.mark.asyncio
async def test_the_first_write_creates_store_as_pin_in_the_same_commit():
    db = FakeFirestore(existing_docs())
    made = await create(on(db))
    assert db.commits == 1 and made["written"][-1] == PIN
    assert db.docs[PIN] == scope.pin_doc(ROOT, "p1", by=OWNER, at=AT)  # Store A's form: no client label
    assert not set(store.CLIENT_FIELDS) & set(db.docs[PIN])
    assert scope.pinned("p1", db.docs[PIN]) == ROOT
    assert scope.scope_of(ROOT, db.docs[ROOT], db.docs[PIN]) == "p1"  # Store A's own check takes the room store's pin
    assert scope.scope_writes(ROOT, db.docs[ROOT], db.docs[PIN], by=OWNER, at=LATER) == []  # and pins nothing again


@pytest.mark.asyncio
async def test_a_failed_commit_writes_neither_the_record_nor_the_pin():
    db = FakeFirestore(existing_docs())
    before = db.snapshot()
    db.fail_on_write = 5  # the pin is the fifth write staged: head, version, decision, request, pin
    with pytest.raises(RuntimeError, match=r"staging write 5 \(create projects/p1/rc3Step3/scope\)"):
        await create(on(db))
    assert db.snapshot() == before and db.commits == 0


@pytest.mark.asyncio
async def test_later_writes_keep_the_pin_and_never_write_it_again():
    db = FakeFirestore(existing_docs())
    s = on(db)
    await create(s)
    pinned = (db.docs[PIN], db.versions[PIN])
    changed = await submit(s, "change", {"ops": RENAME, "decisions": 1, "reason": "x"}, "req_change_1")
    approved = await submit(s, "approve", {"version": 1, "decisions": 2, "reason": "checked"}, "req_approve_1")
    assert approved["approved"] == 1
    assert PIN not in changed["written"] + approved["written"]
    assert (db.docs[PIN], db.versions[PIN]) == pinned


@pytest.mark.asyncio
async def test_a_project_store_a_pinned_first_gets_no_new_pin():
    first = scope.pin_doc(ROOT, "p1", by="model:step3_reader", at="2026-11-29T09:00:00+07:00")
    db = FakeFirestore({**existing_docs(), PIN: first})
    made = await create(on(db))
    assert PIN not in made["written"] and db.docs[PIN] == first and db.versions[PIN] == 1


@pytest.mark.asyncio
async def test_records_written_before_the_pin_are_pinned_at_the_next_write():
    """Store A's rule for a project with records and no pin (``scope_of`` is None, ``scope_writes`` creates it)."""
    db = FakeFirestore(existing_docs())
    s = on(db)
    await create(s)
    del db.docs[PIN]  # a room record stored before B-PIN
    changed = await submit(s, "change", {"ops": RENAME, "decisions": 1, "reason": "x"}, "req_change_1")  # at LATER
    assert changed["written"][-1] == PIN
    assert db.docs[PIN] == scope.pin_doc(ROOT, "p1", by=OWNER, at=LATER)


# --- refused before anything is written ------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(("project", "status", "code"), [
    ({"seriesId": "s1"}, 403, "SERIES_GATE_CLOSED"),
    ({"seriesId": 3}, 409, "SERIES_ID"),
    ({"seriesId": "s/1"}, 409, "SERIES_ID"),
])
async def test_a_project_in_a_series_is_refused_before_any_write(project, status, code):
    db = db_with(**project)
    before = db.snapshot()
    err = await refusal(create(on(db)))
    assert (err.status, err.code) == (status, code) and str(err).startswith(f"{code}: ")
    assert not str(err).startswith(f"{code}: {code}")
    assert db.snapshot() == before and db.commits == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("series", [None, ""])
async def test_a_project_in_no_series_is_written(series):
    """Store A's ``root_of``: an absent, null or empty ``seriesId`` is no series."""
    db = db_with(seriesId=series)
    assert (await create(on(db)))["pending"] == 1 and PIN in db.docs


@pytest.mark.asyncio
async def test_a_project_that_is_not_there_is_refused():
    docs = existing_docs()
    del docs[ROOT]
    db = FakeFirestore(docs)
    err = await refusal(create(on(db)))
    assert (err.status, err.code) == (404, "NO_PROJECT") and err.extra == {"project": "p1"}
    assert db.commits == 0 and PIN not in db.docs


@pytest.mark.asyncio
@pytest.mark.parametrize(("pin", "code"), [
    (scope.pin_doc("series/s1", "p1", by=OWNER, at=AT), "SCOPE_MOVED"),
    ({**scope.pin_doc(ROOT, "p1", by=OWNER, at=AT), **CLIENT}, "PIN_STORED"),  # a pin with the client label is not one
    (scope.pin_doc("projects/p2", "p2", by=OWNER, at=AT), "PIN_STORED"),  # another project's
])
async def test_a_pin_the_store_does_not_hold_is_refused(pin, code):
    db = FakeFirestore({**existing_docs(), PIN: pin})
    before = db.snapshot()
    err = await refusal(create(on(db)))
    assert (err.status, err.code) == (409, code)
    assert db.snapshot() == before and db.commits == 0


@pytest.mark.asyncio
async def test_a_project_id_the_scope_does_not_take_is_refused_before_anything_is_read():
    db = FakeFirestore(existing_docs())
    s = on(db)
    for call in (s.submit("projects/__p1__", KEY, "create", by=OWNER, at=AT, client=CLIENT, request_id="req_create_1",
                          args={"ops": OPS[:2], "reason": "x"}),
                 s.plan_import("projects/__p1__", "env_x", "room_x", at=AT, opted_in=frozenset({"__p1__"}))):
        err = await refusal(call)
        assert (err.status, err.code) == (422, "ROOT")
    assert db.reads == 0 and db.commits == 0


@pytest.mark.asyncio
async def test_a_record_of_a_project_that_joined_a_series_is_not_written_or_replayed():
    """Under the deployed rules (R1) the membership guard does not exist: the project may join a series after its room
    records were written. Store A then refuses every write and answers no repeat; so does the room store."""
    db = FakeFirestore(existing_docs())
    s = on(db)
    made = await create(s)
    assert (await create(s))["replayed"] is True  # the same request again, while the project is in no series
    db.write(ROOT, {**db.docs[ROOT], "seriesId": "s1"})
    before = db.snapshot()
    for call in (create(s), submit(s, "change", {"ops": RENAME, "decisions": 1, "reason": "x"}, "req_change_1"),
                 submit(s, "discard", {"version": 1, "decisions": 1, "reason": "x"}, "req_discard_1")):
        err = await refusal(call)
        assert (err.status, err.code) == (403, "SERIES_GATE_CLOSED")
    assert db.snapshot() == before and made["decisions"] == 1


# --- the scope is read in the write transaction ----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_project_that_joins_a_series_before_the_commit_is_refused():
    db = FakeFirestore(existing_docs())

    async def join():
        db.write(ROOT, {**db.docs[ROOT], "seriesId": "s1"})

    db.before_commit = join
    before_attempts = db.attempts
    err = await refusal(create(on(db)))
    assert (err.status, err.code) == (403, "SERIES_GATE_CLOSED")
    assert db.attempts - before_attempts == 2  # the commit found the project changed, and the retry read it again
    assert db.commits == 0 and PIN not in db.docs and BASE not in db.docs


@pytest.mark.asyncio
async def test_a_pin_another_store_creates_before_the_commit_is_kept():
    db = FakeFirestore(existing_docs())
    theirs = scope.pin_doc(ROOT, "p1", by="model:step3_reader", at=AT)

    async def store_a_pins():
        db.write(PIN, theirs)

    db.before_commit = store_a_pins
    made = await create(on(db))
    assert PIN not in made["written"] and db.docs[PIN] == theirs and db.versions[PIN] == 1


# --- the import ------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_an_import_checks_the_scope_before_it_reads_a_room():
    db = db_with(seriesId="s1")
    err = await refusal(on(db).plan_import(ROOT, "env_x", "room_x", at=AT, opted_in=OPTED_IN))
    assert (err.status, err.code) == (403, "SERIES_GATE_CLOSED")
    assert db.reads == 2 and db.commits == 0  # the project and its pin, never the room
    docs = existing_docs()
    del docs[ROOT]
    db = FakeFirestore(docs)
    err = await refusal(on(db).plan_import(ROOT, "env_x", "room_x", at=AT, opted_in=OPTED_IN))
    assert (err.status, err.code, db.reads) == (404, "NO_PROJECT", 2)


@pytest.mark.asyncio
async def test_an_import_reads_only_and_its_write_carries_the_pin():
    db = FakeFirestore(existing_docs())
    s = on(db)
    before = db.snapshot()
    plan = await s.plan_import(ROOT, "env_x", "room_x", at=AT, opted_in=OPTED_IN)
    assert db.snapshot() == before and db.commits == 0
    made = await s.submit(ROOT, plan["roomKey"], "create", by=IMPORTER, at=AT, client=CLIENT, request_id="req_import_1",
                          requested_by=OWNER, args={"ops": plan["ops"], "reason": "brought in"})
    assert made["written"][-1] == PIN
    assert db.docs[PIN] == scope.pin_doc(ROOT, "p1", by=IMPORTER, at=AT)


def test_the_pins_rules_are_store_as_own_number_read_from_one_place():
    """Batch gate 14: the room store's pin records Store A's rules, read from ``rc3_step3_rules`` (which the room store may
    read: it is not Store A's planner or scope), never a copied number; that module imports nothing."""
    import ast
    import pathlib

    from app.core import rc3_step3_rules as store_rules

    assert store.PIN_RULES is store_rules.STORE_RULES is planner.RULES
    assert store.pin_doc(ROOT, "p1", by=IMPORTER, at=AT)["meta"] == scope.pin_doc(ROOT, "p1", by=IMPORTER, at=AT)["meta"]
    source = pathlib.Path(store_rules.__file__).read_text(encoding="utf-8")
    assert not [n for n in ast.walk(ast.parse(source)) if isinstance(n, (ast.Import, ast.ImportFrom))
                and getattr(n, "module", None) != "__future__"]
    imported = {n.module for n in ast.walk(ast.parse(pathlib.Path(store.__file__).read_text(encoding="utf-8")))
                if isinstance(n, ast.ImportFrom)} | {a.name for n in ast.walk(ast.parse(pathlib.Path(store.__file__)
                                                                               .read_text(encoding="utf-8")))
                                                    if isinstance(n, ast.Import) for a in n.names}
    assert not imported & {"app.core.rc3_step3_store_plan", "app.core.rc3_step3_scope"}  # still mirrored, not imported

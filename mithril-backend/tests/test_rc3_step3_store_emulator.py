"""Step 3 M1-6 (S3-101), phase 2: the store against a Firestore EMULATOR. Step 2.2: reading. Step 2.3: writing, one
writer, one attempt; requests done once.

What only Firestore itself can show: that a record reads back exactly as it was written (no number made another kind,
nothing added or dropped), that a read-only transaction reads one moment and holds no lock, and that reading writes
nothing. **An emulator is not Firestore**: nothing here is evidence of a real Firestore's behaviour (case 21).

For the reading tests the documents are put in place by the tests themselves, with the client directly; the writing
tests write through the store, and put in place directly only what another writer would have done meanwhile. Skipped unless ``FIRESTORE_EMULATOR_HOST`` names this machine. It can never reach a real project: each test
builds its own client with anonymous credentials and a ``demo-`` project of its own, never through ``get_db``.

    java -jar ~/.cache/firebase/emulators/cloud-firestore-emulator-v1.22.0.jar --host 127.0.0.1 --port 8086 &
    FIRESTORE_EMULATOR_HOST=127.0.0.1:8086 python -m pytest -q -rs tests/test_rc3_step3_store_emulator.py

(JDK 21 or newer. A run that skips proves nothing: every test must PASS.)
"""

from __future__ import annotations

import asyncio
import copy
import json
import os
import random
import time
import unicodedata
import uuid
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from google.api_core import exceptions as gexc
from google.cloud import firestore
from google.cloud.firestore_v1.async_transaction import AsyncTransaction, async_transactional

from app.core import rc3_step3_facts as facts
from app.core import rc3_step3_records as records
from app.core import rc3_step3_store_plan as P
from app.core import rc3_step3_versions as versions
from app.services import rc3_step3_store as S
from tests.test_rc3_step3_store_plan import (
    CHOOSE,
    CHOOSE_AND_OVERRIDE,
    KEY,
    MACHINES,
    MODEL,
    OTHER,
    OWNER,
    OWNER_ID,
    PROJECT,
    READ,
    SCRIPT,
    SERIES,
    Db,
    Grown,
    add_rule,
    add_state,
    approved,
    conflicted,
    decidable,
    design,
    documented,
    empties_of,
    filled_to,
    made,
    many_empties_at_the_line,
    sized,
    op,
    person,
    spread,
    state,
    suggest,
    words,
)

HOST = os.environ.get("FIRESTORE_EMULATOR_HOST", "")
LOCAL = HOST.rsplit(":", 1)[0] in ("localhost", "127.0.0.1", "[::1]")
pytestmark = pytest.mark.skipif(not LOCAL, reason="no local Firestore emulator (FIRESTORE_EMULATOR_HOST)")
NOW = "2026-11-26T09:30:15.123456+00:00"


@pytest.fixture(autouse=True)
def _the_two_people_of_these_tests_are_approvers(monkeypatch):
    """Phase 5 (A-08): the store writes for a person only when they are on the approver allowlist. These tests' two people
    (``OWNER``, ``OTHER``) are, so that what they prove of people (decision C's lines among them) stays proven; a person
    who is not is refused, in ``test_rc3_step3_store_decisions.py``."""
    from app.core import rc3_step3_approvers

    monkeypatch.setattr(rc3_step3_approvers, "configured", lambda: frozenset({OWNER.partition(":")[2],
                                                                             OTHER.partition(":")[2]}))


def make_client():
    from google.auth.credentials import AnonymousCredentials

    assert os.environ.get("FIRESTORE_EMULATOR_HOST") == HOST, "the emulator host changed since these tests were collected"
    project = f"demo-rc3s-{uuid.uuid4().hex[:8]}"
    # Phase 4 (A-07): the store writes a project's records only while the project is there. Its document, with no series,
    # is put in place first, as the page would have made it (a plain client, before the test's own).
    plain = firestore.Client(project=project, credentials=AnonymousCredentials())
    plain.document(PROJECT).set({})
    plain.close()
    return firestore.AsyncClient(project=project, credentials=AnonymousCredentials())


async def seed(client, docs):
    """Documents put in place as they are (the store does not write in this step)."""
    items = list(docs.items())
    for i in range(0, len(items), 400):
        batch = client.batch()
        for path, data in items[i:i + 400]:
            batch.set(client.document(path), data)
        await batch.commit()


async def everything(client, root, key):
    """Every document of a record, as it is now: its head and whatever its collections hold."""
    head_ref = client.document(P.record_path(root, key))
    out = {}
    head = await head_ref.get()
    if head.exists:
        out[head_ref.path] = head.to_dict()
    async for collection in head_ref.collections():
        for snap in await collection.get():
            out[snap.reference.path] = snap.to_dict()
    return out


def canonical(value):
    """Equal only when equal in kind too: 1 and 1.0 are not the same here."""
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def a_prop():
    db = Db()
    db.create(records.new_record("prop", "itm_1", {"ko": "핸드폰"}))
    db.do("change", key="itm_1", by=MODEL, ops=[suggest("look.marks[+]", "금이 간 화면")])
    return db, "itm_1"


def discarded_and_changed():
    db = approved()
    db.change(design("shared.build", "큰 키"))
    db.do("discard")
    db.change(design("shared.skin", "흰"))
    return db, KEY


def states_and_rules():
    db = made()
    db.change(add_state("st_new"), add_rule("vis_1"), by=MODEL)
    db.do("approve")
    return db, KEY


HISTORIES = {
    "made": lambda: (made(), KEY),
    "approved": lambda: (approved(), KEY),
    "a story conflict": lambda: (conflicted(root=PROJECT), KEY),  # a series root before phase 4
    "states and rules, approved": states_and_rules,
    "a prop": a_prop,
    "discarded, then changed": discarded_and_changed,
    "about 40 KB": lambda: (decidable(40), KEY),
    "a log of 99 entries": lambda: (Db(root=PROJECT).put(Grown().approve().rename(97).history), KEY),  # a series root before phase 4
}


@pytest.mark.asyncio
@pytest.mark.parametrize("name", HISTORIES)
async def test_a_record_reads_back_exactly_as_it_was_written(name):
    db, key = HISTORIES[name]()
    client = make_client()
    store = S.Rc3Step3Store(client)
    await seed(client, db.docs)
    snap = await store.snapshot(db.root, key)
    assert snap.errors == [] and snap.repeat is None
    assert canonical(snap.stored) == canonical(db.read(key))  # the same documents, the same kinds of value
    history = P.history_of(snap.stored)
    assert versions.digest(history) == versions.digest(db.history(key)) and versions.history_errors(history) == []
    read = await store.read_record(db.root, key, replay=True)
    assert (read.exists, read.newer_rules, read.stored_errors, read.seal_errors, read.history_errors) == (True, False, [], [], [])
    for path in [p for p in db.docs if "/requests/" in p]:
        snap = await store.snapshot(db.root, key, path.rsplit("/", 1)[1])
        assert canonical(snap.repeat) == canonical(db.docs[path])
    assert await everything(client, db.root, key) == db.docs  # reading wrote nothing


@pytest.mark.asyncio
async def test_no_number_is_made_another_kind_and_a_float_is_not_forgiven():
    """Preflight P2, through the store: a whole number written as 2.0 comes back as 2.0, and the record says so."""
    db = approved()
    head = P.record_path(db.root, KEY)
    for change, expect_plan in (("decisions as a float", "refused"), ("a stored sum beyond 2**62", "write")):
        docs = copy.deepcopy(db.docs)
        if change == "decisions as a float":
            docs[head]["doc"]["decisions"] = float(docs[head]["doc"]["decisions"])
        else:
            docs[head]["meta"]["work"] = 2**62 + 1
        client = make_client()
        store = S.Rc3Step3Store(client)
        await seed(client, docs)
        snap = await store.snapshot(db.root, KEY)
        assert canonical(snap.stored["head"]) == canonical(docs[head])
        request = db.ask("change", ops=[design("shared.build", "큰 키")])
        if expect_plan == "refused":
            assert type(snap.stored["head"]["doc"]["decisions"]) is float
            read = await store.read_record(db.root, KEY, replay=True)
            assert read.seal_errors or read.history_errors
            with pytest.raises(P.PlanError):
                S.plan_request(request, root=db.root, by=OWNER, at=NOW, stored=snap.stored, repeat=snap.repeat)
        else:
            assert snap.stored["head"]["meta"]["work"] == 2**62 + 1 and type(snap.stored["head"]["meta"]["work"]) is int
            planned = S.plan_request(request, root=db.root, by=OWNER, at=NOW, stored=snap.stored, repeat=snap.repeat)
            assert [n["code"] for n in planned["notes"]] == ["WORK_SUM"]  # case 18: a stored sum is shown and never trusted
        assert await everything(client, db.root, KEY) == docs


@pytest.mark.asyncio
async def test_one_field_more_makes_a_record_unreadable_and_it_stays_as_it_is():
    """Preflight P3, through the store: in M1-3's document, or beside it in the store's form."""
    db = approved()
    head = P.record_path(db.root, KEY)
    for where in ("doc", "envelope"):
        docs = copy.deepcopy(db.docs)
        (docs[head]["doc"] if where == "doc" else docs[head])["updatedAt"] = "2026-11-26"
        client = make_client()
        store = S.Rc3Step3Store(client)
        await seed(client, docs)
        read = await store.read_record(db.root, KEY, replay=True)
        if where == "doc":
            assert read.exists and (read.seal_errors or read.history_errors)
        else:
            assert read.exists and read.history is None and read.stored_errors[-1].startswith("STORED")
        snap = await store.snapshot(db.root, KEY)
        with pytest.raises(P.PlanError) as refused:
            S.plan_request(db.ask("change", ops=[design("shared.build", "큰 키")]), root=db.root, by=OWNER, at=NOW,
                           stored=snap.stored, repeat=None)
        assert refused.value.code in ("HISTORY", "STORED")
        assert await everything(client, db.root, KEY) == docs  # never repaired


@pytest.mark.asyncio
async def test_a_missing_or_an_extra_document_is_seen_and_nothing_is_planned_on_it():
    db = approved()
    db.change(design("shared.build", "큰 키"))
    head = P.record_path(db.root, KEY)
    version_1, entry_2 = P.version_path(db.root, KEY, 1), P.decision_path(db.root, KEY, 2)
    last = max(p for p in db.docs if "/decisions/" in p)
    spoil = {
        "a version gone": lambda d: d.pop(version_1),
        "an entry gone from the middle": lambda d: d.pop(entry_2),
        "an entry too many": lambda d: d.__setitem__(P.decision_path(db.root, KEY, 99), copy.deepcopy(d[last])),
        "a version under a number of its own": lambda d: d.__setitem__(f"{head}/versions/1", copy.deepcopy(d[version_1])),
        "no head": lambda d: d.pop(head),
    }
    for name, change in spoil.items():
        docs = copy.deepcopy(db.docs)
        change(docs)
        client = make_client()
        store = S.Rc3Step3Store(client)
        await seed(client, docs)
        read = await store.read_record(db.root, KEY, replay=True)
        assert read.stored_errors or read.seal_errors or read.history_errors, name
        snap = await store.snapshot(db.root, KEY)
        with pytest.raises(P.PlanError):
            S.plan_request(db.ask("change", ops=[design("shared.skin", "흰")]), root=db.root, by=OWNER, at=NOW,
                           stored=snap.stored, repeat=None)
        assert await everything(client, db.root, KEY) == docs, name


@pytest.mark.asyncio
async def test_newer_codes_record_is_read_and_never_planned_on():
    db = approved()
    head = P.record_path(db.root, KEY)
    docs = copy.deepcopy(db.docs)
    docs[head]["meta"]["rules"] = P.RULES + 1
    client = make_client()
    store = S.Rc3Step3Store(client)
    await seed(client, docs)
    read = await store.read_record(db.root, KEY)
    assert read.exists and read.newer_rules and read.history is not None and read.stored_errors == []
    snap = await store.snapshot(db.root, KEY)
    with pytest.raises(P.PlanError) as refused:
        S.plan_request(db.ask("change", ops=[design("shared.build", "큰 키")]), root=db.root, by=OWNER, at=NOW,
                       stored=snap.stored, repeat=None)
    assert refused.value.code == "NEWER_RULES"


@pytest.mark.asyncio
async def test_a_time_firestore_wrote_is_read_as_it_is():
    """The store writes no time of Firestore's. One in the store's own part is read and harms nothing; one in M1-3's
    document makes the record unreadable, and reading it does not fail."""
    db = approved()
    head = P.record_path(db.root, KEY)
    for where in ("meta", "doc"):
        docs = copy.deepcopy(db.docs)
        client = make_client()
        store = S.Rc3Step3Store(client)
        await seed(client, docs)
        stamped = copy.deepcopy(docs[head])
        if where == "meta":
            stamped["meta"]["writtenAt"] = firestore.SERVER_TIMESTAMP
        else:
            stamped["doc"]["lastDecision"] = firestore.SERVER_TIMESTAMP
        await client.document(head).set(stamped)
        read = await store.read_record(db.root, KEY, replay=True)
        snap = await store.snapshot(db.root, KEY)
        request = db.ask("change", ops=[design("shared.build", "큰 키")])
        if where == "meta":
            assert read.exists and (read.stored_errors, read.seal_errors, read.history_errors) == ([], [], [])
            planned = S.plan_request(request, root=db.root, by=OWNER, at=NOW, stored=snap.stored, repeat=None)
            new_head = next(w for w in planned["writes"] if w["path"] == head)
            assert "writtenAt" not in new_head["data"]["meta"]  # what the planner writes is its own, and only its own
        else:
            assert read.exists and (read.seal_errors or read.history_errors)
            with pytest.raises(P.PlanError):
                S.plan_request(request, root=db.root, by=OWNER, at=NOW, stored=snap.stored, repeat=None)


async def _outside_write(ref, data):
    started = time.monotonic()
    try:
        await asyncio.wait_for(ref.set(data), timeout=10)
        return "written", time.monotonic() - started
    except Exception as exc:  # noqa: BLE001 - what the write met is the result
        return type(exc).__name__, time.monotonic() - started


@pytest.mark.asyncio
async def test_a_read_only_transaction_holds_no_lock_and_one_that_may_write_does():
    """While a transaction has read a head, another write of that head: it goes through at once when the transaction is
    read-only, and waits or is refused when the transaction may write (preflight P14)."""
    db = approved()
    head = P.record_path(db.root, KEY)
    client = make_client()
    await seed(client, db.docs)
    ref = client.document(head)

    @async_transactional
    async def hold(transaction):
        await ref.get(transaction=transaction)
        return await _outside_write(ref, db.docs[head])

    read_only = await hold(client.transaction(read_only=True, max_attempts=1))
    try:
        read_write = await hold(client.transaction(max_attempts=1))
    except Exception as exc:  # noqa: BLE001 - its own commit may be refused instead
        read_write = (f"the transaction: {type(exc).__name__}", None)
    print(f"\n[emulator] outside write while a read-only transaction holds the head: {read_only}")
    print(f"[emulator] outside write while a read-write transaction holds the head: {read_write}")
    assert read_only[0] == "written" and read_only[1] < 1.0
    assert read_write[0] != "written" or read_write[1] >= 1.0


@pytest.mark.asyncio
async def test_a_read_only_transaction_reads_one_moment_and_reads_one_by_one_do_not():
    """A commit between two reads: inside one read-only transaction the second read still sees the moment of the first;
    read one by one, it sees the new entry beside the old head (the history the planner would call broken)."""
    db = approved()
    head = P.record_path(db.root, KEY)
    later = copy.deepcopy(db)
    planned = later.change(design("shared.build", "큰 키"))
    count = db.history()["head"]["decisions"]

    async def commit_next(client):
        batch = client.batch()
        for w in planned["writes"]:
            batch.set(client.document(w["path"]), w["data"])
        await batch.commit()

    client = make_client()
    await seed(client, db.docs)
    ref = client.document(head)

    @async_transactional
    async def in_one(transaction):
        first = await ref.get(transaction=transaction)
        await commit_next(client)
        entries = await ref.collection("decisions").get(transaction=transaction)
        return first.to_dict(), [s.to_dict() for s in entries]

    first, entries = await in_one(client.transaction(read_only=True, max_attempts=1))
    assert first == db.docs[head] and len(entries) == count  # one moment
    snap = await S.Rc3Step3Store(client).snapshot(db.root, KEY)
    assert canonical(snap.stored) == canonical(later.read())  # and the next moment, whole

    client = make_client()  # one by one, for comparison
    await seed(client, db.docs)
    ref = client.document(head)
    first = (await ref.get()).to_dict()
    await commit_next(client)
    entries = await ref.collection("decisions").get()
    assert first == db.docs[head] and len(entries) == count + 1  # a head and a log of two moments


@pytest.mark.asyncio
async def test_every_snapshot_is_one_moment_while_a_writer_commits():
    db = approved()
    initial = copy.deepcopy(db.docs)
    moments, steps = [canonical(db.read())], []
    for i in range(12):
        steps.append(db.change(suggest("shared.marks[+]", f"점 {i}"), by=MODEL)["writes"])
        moments.append(canonical(db.read()))
    client = make_client()
    store = S.Rc3Step3Store(client)
    await seed(client, initial)
    seen, done = [], asyncio.Event()

    async def writer():
        for writes in steps:
            batch = client.batch()
            for w in writes:
                batch.set(client.document(w["path"]), w["data"])
            await batch.commit()
            await asyncio.sleep(0.01)
        done.set()

    async def reader():
        while not done.is_set():
            snap = await store.snapshot(db.root, KEY)
            seen.append((canonical(snap.stored), snap.errors))

    await asyncio.gather(writer(), *(reader() for _ in range(4)))
    print(f"\n[emulator] {len(seen)} snapshots during 12 commits; {len({s for s, _ in seen})} different moments seen")
    assert seen and all(stored in moments and errors == [] for stored, errors in seen)
    assert len({s for s, _ in seen}) >= 2  # the reads did overlap the commits


@pytest.mark.asyncio
async def test_a_request_record_is_read_by_its_id_and_a_repeat_is_answered_without_writing():
    db = approved()
    request = db.ask("change", ops=[design("shared.build", "큰 키")])
    asked = S.intake(json.dumps(request).encode())
    repeat_path = P.request_path(db.root, KEY, asked["requestId"])
    planned = S.plan_request(asked, root=db.root, by=OWNER, at=NOW, stored=db.read(), repeat=None)
    db.commit(planned)
    client = make_client()
    store = S.Rc3Step3Store(client)
    await seed(client, db.docs)
    snap = await store.snapshot(db.root, KEY, asked["requestId"])
    assert canonical(snap.repeat) == canonical(db.docs[repeat_path])
    again = S.plan_request(asked, root=db.root, by=OWNER, at=NOW, stored=snap.stored, repeat=snap.repeat)
    assert again == {"outcome": "repeat", "answer": planned["answer"]}
    assert (await store.snapshot(db.root, KEY, "request_never_made")).repeat is None
    with pytest.raises(P.PlanError) as mismatch:
        S.plan_request(asked, root=db.root, by=SCRIPT, at=NOW, stored=snap.stored, repeat=snap.repeat)
    assert mismatch.value.code == "REQUEST_MISMATCH"
    assert await everything(client, db.root, KEY) == db.docs


@pytest.mark.asyncio
async def test_an_address_the_planner_refuses_is_not_read():
    store = S.Rc3Step3Store(make_client())
    for root, key, request_id in (("nonsense", KEY, None), ("projects/p1", "1chr", None), ("projects/p1", KEY, "short"),
                                  ("projects/p1/x", KEY, None), ("series/__s__", KEY, None)):
        with pytest.raises(P.PlanError) as refused:
            await store.snapshot(root, key, request_id)
        assert refused.value.code == "ADDRESS"
    with pytest.raises(ValueError):
        S.Rc3Step3Store(None)


@pytest.mark.asyncio
async def test_the_stores_read_is_a_read_only_transaction_without_the_sdks_retry():
    db = approved()
    client = make_client()
    await seed(client, db.docs)
    asked, real = [], client.transaction

    def transaction(**options):
        asked.append(options)
        return real(**options)

    client.transaction = transaction
    store = S.Rc3Step3Store(client)
    await store.snapshot(db.root, KEY, "request_000001")
    await store.read_record(db.root, KEY, replay=True)
    assert asked == [{"read_only": True, "max_attempts": 1}] * 2
    tx = real(read_only=True, max_attempts=1)  # and Firestore's SDK refuses any write in such a transaction
    with pytest.raises(ValueError):
        tx.set(client.document(P.record_path(db.root, KEY)), {"x": 1})


# --- step 2.3: writing, one writer, one attempt -------------------------------------------------------------------

START = datetime(2026, 11, 26, 9, 30, 15, 123456, tzinfo=timezone.utc)


class Clock:
    """The server's time, as a test sets it: what the store stamps a decision with."""

    def __init__(self):
        self.moment = START

    def __call__(self):
        return self.moment

    def tick(self, n=1):
        self.moment = self.moment + timedelta(seconds=n)
        return S.server_time(self)


def raw(request):
    return json.dumps(request, ensure_ascii=False).encode("utf-8")


def twin_plan(twin, request, by, at):
    """What the store must write for a request: the same request planned on the same record in memory, as the store plans it."""
    planned = S.plan_request(S.intake(raw(request)), root=twin.root, by=by, at=at, stored=twin.read(request["recordKey"]), repeat=None)
    twin.commit(planned)
    return planned


async def written_through_the_store(client, root=PROJECT, steps=None, **options):
    """A record made and changed through the store, and its twin in memory planned the same way, with the same times."""
    clock, twin = Clock(), Db(root=root)
    store = S.Rc3Step3Store(client, now=clock, **options)
    for kind, given, by in steps or (("create", {"content": person()}, SCRIPT), ("change", {"ops": [suggest("shared.skin", "흰")]}, MODEL)):
        request = twin.ask(kind, **given)
        expected = twin_plan(twin, request, by, clock.tick())
        result = await store.submit(raw(request), root=root, by=by)
        assert result == S.StoreResult("written", answer=expected["answer"], notes=expected["notes"], attempts=1), (kind, by, result)
    return store, twin, clock


async def no_wait(seconds):
    """The retries' wait, for tests with one writer: nothing to wait for."""


@pytest.mark.asyncio
async def test_a_series_root_is_refused_and_nothing_is_written():
    """Phase 4 (Q13 condition 4): a series' records are out of reach until design A, whatever the request. (Before phase 4
    the test below also wrote under a series root.)"""
    client = make_client()
    store = S.Rc3Step3Store(client)
    result = await store.submit(raw(Db(root=SERIES).ask("create", content=person())), root=SERIES, by=SCRIPT)
    assert (result.outcome, result.code, result.attempts) == ("refused", "SERIES_GATE_CLOSED", 0)
    assert await everything(client, SERIES, KEY) == {}


PIN = "projects/p1/rc3Step3/scope"


@pytest.mark.asyncio
async def test_two_first_writes_of_one_project_at_once_leave_one_pin_and_both_records():
    """Phase 4 (A-07): the pin is created in the transaction of the project's first write. Two first writes at once, of two
    records: one creates the pin, the other collides on it, is planned again on the pin it then reads, and is written.

    With the store's own waits (batch gate 14): the emulator locks what a transaction reads, so two first writes that read
    the pin at once deadlock until its lock timeout (about 2 s) ends both. Without a wait both start again at the same
    moment and meet again, attempt after attempt, until the attempts are used up (``busy``, in doubt). The random wait
    before each further attempt (``wait_before``) is what parts them, in production and here."""
    client = make_client()
    store = S.Rc3Step3Store(client)
    other = person()
    other["recordKey"] = "chr_2"
    asks = [Db().ask("create", content=person()), Db().ask("create", content=other, key="chr_2")]
    results = await asyncio.gather(*(store.submit(raw(r), root=PROJECT, by=SCRIPT) for r in asks))
    assert [r.outcome for r in results] == ["written", "written"]
    pin = (await client.document(PIN).get()).to_dict()
    assert pin["doc"]["root"] == PROJECT and pin["doc"]["by"] == SCRIPT and pin["meta"] == {"rules": P.RULES}
    assert all(1 <= r.attempts <= S.ATTEMPTS for r in results)  # collisions are tried again, as many times as it takes
    scope_docs = [d.id async for d in client.collection("projects/p1/rc3Step3").list_documents()]
    assert scope_docs == ["scope"]


@pytest.mark.asyncio
async def test_the_pin_holds_when_the_project_is_gone_or_its_pin_names_another_root():
    """Phase 4 (A-07, Q13-a): records are never moved. A series the project names changes nothing (owner decision
    2026-12-19); with no project, or a pin of another root, nothing is written or read. The pin is never written again."""
    client = make_client()
    store, twin, _ = await written_through_the_store(client)
    pinned = (await client.document(PIN).get()).to_dict()
    before = await everything(client, PROJECT, KEY)
    await client.document(PROJECT).set({"seriesId": "s1"})  # as the page would (the browser writes it)
    assert (await store.read_record(PROJECT, KEY)).exists
    await client.document(PROJECT).delete()
    result = await store.submit(raw(twin.ask("change", ops=[suggest("shared.face", "둥근")])), root=PROJECT, by=MODEL)
    assert (result.outcome, result.code) == ("refused", "NO_PROJECT")
    with pytest.raises(P.PlanError, match="NO_PROJECT"):
        await store.read_record(PROJECT, KEY)
    await client.document(PROJECT).set({})
    await client.document(PIN).set({**pinned, "doc": {**pinned["doc"], "root": "projects/p9"}})
    result = await store.submit(raw(twin.ask("change", ops=[suggest("shared.face", "둥근")])), root=PROJECT, by=MODEL)
    assert (result.outcome, result.code) == ("refused", "SCOPE_MOVED")
    assert await everything(client, PROJECT, KEY) == before


@pytest.mark.asyncio
@pytest.mark.parametrize("root", [PROJECT])
async def test_each_request_is_written_exactly_as_it_was_planned(root):
    steps = (("create", {"content": person()}, SCRIPT), ("change", {"ops": [suggest("shared.skin", "흰")]}, MODEL),
             ("change", {"ops": [design("shared.build", "큰 키")]}, OWNER), ("change", {"ops": [suggest("shared.outfit", "교복")]}, OTHER),
             ("change", {"ops": [suggest("shared.face", "둥근")]}, READ), ("change", {"ops": [add_state("st_new")]}, MODEL),
             ("change", {"ops": [design("shared.eyes", "갈색"), suggest("shared.marks[+]", "점")]}, OWNER))
    client = make_client()
    store, twin, _ = await written_through_the_store(client, root, steps)
    stored = await everything(client, root, KEY)
    assert canonical(stored) == canonical(twin.docs)  # every document, each value of its own kind: nothing added, nothing lost
    assert sum("/decisions/" in p for p in stored) == len(steps) == sum("/requests/" in p for p in stored)  # one each per request
    read = await store.read_record(root, KEY, replay=True)
    assert (read.stored_errors, read.seal_errors, read.history_errors) == ([], [], [])


@pytest.mark.asyncio
async def test_a_request_done_before_is_answered_from_its_record_and_another_under_its_id_is_refused():
    client = make_client()
    store, twin, clock = await written_through_the_store(client)
    request = twin.ask("change", ops=[design("shared.build", "큰 키")])
    expected = twin_plan(twin, request, OWNER, clock.tick())
    assert (await store.submit(raw(request), root=PROJECT, by=OWNER)).outcome == "written"
    done = await everything(client, PROJECT, KEY)
    clock.tick()
    again = await store.submit(raw(request), root=PROJECT, by=OWNER)
    assert again == S.StoreResult("repeat", answer=expected["answer"], attempts=0)  # no transaction begun
    for other, by in (({**request, "reason": "다른 이유"}, OWNER), (request, OTHER), (request, MODEL)):
        refused = await store.submit(raw(other), root=PROJECT, by=by)
        assert (refused.outcome, refused.code, refused.attempts) == ("refused", "REQUEST_MISMATCH", 0)
    later = twin.ask("change", ops=[design("shared.face", "둥근 얼굴")])  # shared.skin holds a suggestion: not unknown
    twin_plan(twin, later, OWNER, clock.tick())
    assert (await store.submit(raw(later), root=PROJECT, by=OWNER)).outcome == "written"
    assert (await store.submit(raw(request), root=PROJECT, by=OWNER)).answer == expected["answer"]  # still, after more changes
    assert canonical(await everything(client, PROJECT, KEY)) == canonical(twin.docs) and len(twin.docs) > len(done)


@pytest.mark.asyncio
async def test_an_answer_lost_after_the_commit_is_found_by_its_record_on_the_next_attempt(monkeypatch):
    client = make_client()
    store, twin, clock = await written_through_the_store(client, sleep=no_wait)
    request = twin.ask("change", ops=[design("shared.build", "큰 키")])
    expected = twin_plan(twin, request, OWNER, clock.tick())
    real, lost = AsyncTransaction._commit, []

    async def commit_then_lose(self):
        written = await real(self)
        if not self._read_only and not lost:
            lost.append(True)
            raise gexc.ServiceUnavailable("the answer was lost on the way back")
        return written

    monkeypatch.setattr(AsyncTransaction, "_commit", commit_then_lose)
    result = await store.submit(raw(request), root=PROJECT, by=OWNER)
    assert result == S.StoreResult("written", answer=expected["answer"], detail={"found": "its request record", "notes": "not kept"},
                                   attempts=1)
    assert canonical(await everything(client, PROJECT, KEY)) == canonical(twin.docs)  # written once
    again = await store.submit(raw(request), root=PROJECT, by=OWNER)
    assert again == S.StoreResult("repeat", answer=expected["answer"], attempts=0)
    assert canonical(await everything(client, PROJECT, KEY)) == canonical(twin.docs)


@pytest.mark.asyncio
async def test_a_commit_that_always_fails_is_tried_within_its_budget_and_writes_nothing(monkeypatch):
    client = make_client()
    store, twin, clock = await written_through_the_store(client, sleep=no_wait)
    before = await everything(client, PROJECT, KEY)
    commits = []

    async def refused(self):
        if not self._read_only:
            commits.append(True)
            raise gexc.Aborted("the commit collided")
        return await real(self)

    real = AsyncTransaction._commit
    monkeypatch.setattr(AsyncTransaction, "_commit", refused)
    clock.tick()
    result = await store.submit(raw(twin.ask("change", ops=[design("shared.build", "큰 키")])), root=PROJECT, by=OWNER)
    # each commit was handed to Firestore and answered Aborted: that answer proves nothing of it (re-review N1), so the end
    # is in doubt, never "not written"; and nothing was stored
    assert (result.outcome, result.code, result.detail, result.attempts) == (
        "busy", "IN_DOUBT", {"written": "unknown", "commit": "Aborted", "then": "Aborted"}, 8)
    # one commit per attempt: the SDK's transaction-level retry is off (max_attempts=1) and the store's attempts are counted
    # (this stub replaces the commit above the SDK's transport, so the transport's own retry is not reached here)
    assert len(commits) == 8
    assert await everything(client, PROJECT, KEY) == before


@pytest.mark.asyncio
async def test_firestores_refusal_at_the_commit_writes_nothing_is_logged_and_stays_in_doubt(monkeypatch, caplog):
    """A document over Firestore's own 1 MiB (preflight P4), as a wrong plan would make it: refused at the commit, whole,
    and logged as a defect. The refusal came after the commit was handed over, and an answer there proves nothing of it
    (it may be the answer to the transport's second sending; re-review N1): the request ends in doubt, never "not written"."""
    client = make_client()
    store, twin, clock = await written_through_the_store(client)
    before = await everything(client, PROJECT, KEY)
    real = S.plan_request

    def too_big(request, **given):
        planned = real(request, **given)
        head = next(w for w in planned["writes"] if w["path"] == P.record_path(PROJECT, KEY))
        head["data"]["meta"]["x"] = "가" * 400_000  # 1.2 MB of UTF-8
        return planned

    monkeypatch.setattr(S, "plan_request", too_big)
    clock.tick()
    result = await store.submit(raw(twin.ask("change", ops=[design("shared.build", "큰 키")])), root=PROJECT, by=OWNER)
    assert (result.outcome, result.code, result.detail, result.attempts) == (
        "busy", "IN_DOUBT", {"written": "unknown", "commit": "InvalidArgument", "then": "FIRESTORE_REFUSED"}, 1)
    assert any("Firestore refused a write" in r.getMessage() for r in caplog.records if r.levelname == "ERROR")
    assert await everything(client, PROJECT, KEY) == before


@pytest.mark.asyncio
async def test_a_failure_while_the_writes_are_staged_writes_none_of_them(monkeypatch):
    client = make_client()
    store, twin, clock = await written_through_the_store(client)
    before = await everything(client, PROJECT, KEY)
    real = S.stage_writes

    def half(transaction, document, writes):
        real(transaction, document, writes[:2])
        raise S.StoreDefect("STORE_WRITES", "stopped half way")

    monkeypatch.setattr(S, "stage_writes", half)
    clock.tick()
    result = await store.submit(raw(twin.ask("change", ops=[design("shared.build", "큰 키")])), root=PROJECT, by=OWNER)
    assert (result.outcome, result.code, result.defect) == ("refused", "STORE_WRITES", True)
    assert await everything(client, PROJECT, KEY) == before  # all or nothing


def _interfere(monkeypatch, client, change):
    """Another writer's commit between the store's first plan and its first transaction; once only. Since step 2.6 the
    store plans in a planning thread, where no event loop runs: the commit is started on the test's loop from there
    (``call_soon_threadsafe``), which runs it before the plan's own result reaches the loop."""
    real, pending, started, loop = S.plan_request, [], [], asyncio.get_running_loop()

    def plan_then_another_commits(request, **given):
        planned = real(request, **given)
        if not started:
            started.append(True)
            loop.call_soon_threadsafe(lambda: pending.append(loop.create_task(change(client, planned))))
        return planned

    monkeypatch.setattr(S, "plan_request", plan_then_another_commits)
    return pending


THEN = {  # what becomes of the request when it is planned again on what the other writer left
    "the head changed": ("written", None),  # only the store's own sum moved: the plan made again is good
    "a number of the head made a float": ("refused", "HISTORY"),
    "the pending version changed": ("refused", "HISTORY"),
    "the request's record made meanwhile": ("refused", "REQUEST_MISMATCH"),
    "the new entry's number taken meanwhile": ("refused", "STORED"),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("what", list(THEN))
async def test_what_changed_after_the_plan_is_never_written_over(monkeypatch, what):
    client = make_client()
    store, twin, clock = await written_through_the_store(client, sleep=no_wait, steps=(
        ("create", {"content": person()}, SCRIPT), ("change", {"ops": [suggest("shared.skin", "흰")]}, MODEL)))
    head = P.record_path(PROJECT, KEY)
    seen = {}

    async def change(client, planned):
        paths = {w["path"]: w for w in planned["writes"]}
        if what == "the head changed":
            target, data = head, {**twin.docs[head], "meta": {**twin.docs[head]["meta"], "work": 1}}
        elif what == "a number of the head made a float":
            target = head
            data = copy.deepcopy(twin.docs[head])
            data["doc"]["decisions"] = float(data["doc"]["decisions"])
        elif what == "the pending version changed":
            target = next(p for p, w in paths.items() if "/versions/" in p and w["op"] == "set")
            data = copy.deepcopy(twin.docs[target])
            data["doc"]["reason"] = "someone else"
        elif what == "the request's record made meanwhile":
            target = next(p for p in paths if "/requests/" in p)
            data = {"doc": {"requestId": "someone else"}, "meta": {"rules": 1}}
        else:
            target = next(p for p in paths if "/decisions/" in p)
            data = {"doc": {"n": 0}, "meta": {"rules": 1}}
        seen["path"], seen["data"] = target, data
        await client.document(target).set(data)

    pending = _interfere(monkeypatch, client, change)
    real_write = store._write

    async def write_after(writes, before, sent, watched=None):
        await asyncio.gather(*pending)  # the other writer's commit lands first
        return await real_write(writes, before, sent, watched)

    monkeypatch.setattr(store, "_write", write_after)
    clock.tick()
    caught = []
    monkeypatch.setattr(S, "result_of_ending", lambda exc, attempts, real=S.result_of_ending: caught.append(real(exc, attempts)) or caught[-1])
    result = await store.submit(raw(twin.ask("change", ops=[design("shared.build", "큰 키")])), root=PROJECT, by=OWNER)
    first = caught[0]
    assert (first.outcome, first.code, first.detail) == ("busy", "COLLIDED", {"path": seen["path"], "written": False}), what
    outcome, code = THEN[what]
    assert (result.outcome, result.attempts) == (outcome, 2 if outcome == "written" else 1), (what, result)
    stored = await everything(client, PROJECT, KEY)
    if outcome == "written":
        assert [n["code"] for n in result.notes] == ["WORK_SUM"]  # the sum it met was not the log's, and was not trusted
        history = P.history_of({"head": stored[head], "versions": [d for p, d in sorted(stored.items()) if "/versions/" in p],
                                "decisions": [d for p, d in sorted(stored.items()) if "/decisions/" in p]})
        assert versions.history_errors(history) == [] and history["head"]["decisions"] == twin.history()["head"]["decisions"] + 1
    else:
        assert result.code == code, (what, result)
        assert canonical(stored) == canonical({**twin.docs, seen["path"]: seen["data"]}), what  # nothing of this request


@pytest.mark.asyncio
async def test_a_record_made_by_another_after_the_plan_is_not_created_again(monkeypatch):
    client = make_client()
    twin = Db()
    store = S.Rc3Step3Store(client, now=Clock(), sleep=no_wait)
    request = twin.ask("create", content=person())
    other = Db()
    other.ids = 100  # its own request ID: under the same one it would be REQUEST_MISMATCH, rightly
    other.create(person(), by=MODEL)

    async def change(client, planned):
        await seed(client, other.docs)

    pending = _interfere(monkeypatch, client, change)
    real_write = store._write

    async def write_after(writes, before, sent, watched=None):
        await asyncio.gather(*pending)
        return await real_write(writes, before, sent, watched)

    monkeypatch.setattr(store, "_write", write_after)
    result = await store.submit(raw(request), root=PROJECT, by=SCRIPT)
    assert (result.outcome, result.code, result.attempts) == ("refused", "EXISTS", 1)  # collided, then planned again
    assert await everything(client, PROJECT, KEY) == other.docs  # the other's record, untouched


@pytest.mark.asyncio
async def test_refusals_write_nothing_and_begin_no_write_transaction(caplog):
    client = make_client()
    store, twin, clock = await written_through_the_store(client)
    asked, real = [], client.transaction

    def transaction(**options):
        asked.append(options)
        return real(**options)

    client.transaction = transaction
    before = await everything(client, PROJECT, KEY)
    refusals = {
        "SESSION_REF": raw(twin.ask("approve")),  # phase 5: NOT_IN_PHASE before
        "REQUEST": b"{",
        "REQUEST_SIZE": raw({**twin.ask("change", ops=[design("shared.build", "큰 키")]), "reason": "가" * 90_000}),
        "STALE": raw(twin.ask("change", ops=[design("shared.build", "큰 키")], decisions=1)),
        "TEXT_UNKNOWN": raw(twin.ask("change", ops=[state("shared.eyes", "갈색", "갈색 머리")])),
        "ADDRESS": raw({**twin.ask("change", ops=[design("shared.build", "큰 키")]), "recordKey": "1bad"}),
    }
    for code, body in refusals.items():
        clock.tick()
        result = await store.submit(body, root=PROJECT, by=OWNER)
        assert (result.outcome, result.code, result.attempts) == ("refused", code, 0), code
    assert all(options.get("read_only") for options in asked)  # only reads were begun
    assert await everything(client, PROJECT, KEY) == before
    # a record with a document where it does not belong is refused before any transaction that writes, and said loudly
    await client.document(f"{P.record_path(PROJECT, KEY)}/decisions/x").set({"doc": {"n": 1}, "meta": {"rules": 1}})
    caplog.clear()
    result = await store.submit(raw(twin.ask("change", ops=[design("shared.build", "큰 키")])), root=PROJECT, by=OWNER)
    assert (result.outcome, result.code, result.detail["errors"]) == ("refused", "STORED", ["decisions/x: not the number of a document"])
    assert any(r.levelname == "ERROR" and "do not belong" in r.getMessage() for r in caplog.records)
    assert all(options.get("read_only") for options in asked)


@pytest.mark.asyncio
async def test_the_store_touches_only_its_records_documents():
    client = make_client()
    touched, real, asked, real_transaction = [], client.document, [], client.transaction

    def document(*path):
        touched.append("/".join(path))
        return real(*path)

    def transaction(**options):
        asked.append(options)
        return real_transaction(**options)

    client.document, client.transaction = document, transaction
    store, twin, _ = await written_through_the_store(client, PROJECT, (
        ("create", {"content": person()}, SCRIPT), ("change", {"ops": [suggest("shared.skin", "흰")]}, MODEL),
        ("change", {"ops": [design("shared.build", "큰 키")]}, OWNER)))
    record = P.record_path(PROJECT, KEY)
    # phases 3 and 4: besides the record, its project (read), the project's pin and its link to the record
    around = {PROJECT, "projects/p1/rc3Step3/scope", P.link_path(PROJECT, KEY)}
    assert touched and all(p == record or p.startswith(f"{record}/") or p in around for p in touched)
    assert asked == [{"read_only": True, "max_attempts": 1}, {"max_attempts": 1}] * 3  # per request: a read, then one write
    assert [c.id async for c in client.collections()] == ["projects"]
    assert (await real(PROJECT).get()).to_dict() == {}  # the project document is read, never written
    assert sorted([c.id async for c in real(PROJECT).collections()]) == ["rc3Characters", "rc3Step3"]
    assert [d.id for d in await client.collection(f"{PROJECT}/rc3Characters").get()] == [KEY]


# --- step 2.4: retries and writers at the same time (the real random waits) ----------------------------------------


async def seeded_store(db):
    client = make_client()
    await seed(client, db.docs)
    return client, S.Rc3Step3Store(client)


async def whole(client, root=PROJECT, key=KEY):
    """The record as it is now, checked: its history and every document of it."""
    stored = await everything(client, root, key)
    store = S.Rc3Step3Store(client)
    read = await store.read_record(root, key, replay=True)
    assert (read.stored_errors, read.seal_errors, read.history_errors) == ([], [], []), read
    return stored, read.history


def request_of(base, n, ops):
    return {"requestId": f"request_w{n:03d}_{uuid.uuid4().hex[:6]}", "kind": "change", "recordKey": KEY, "reason": "why",
            "decisions": base, "ops": ops}


@pytest.mark.asyncio
@pytest.mark.parametrize("writers", [2, 6, 12])
async def test_writers_from_one_reading_one_is_written_and_every_other_is_stale(writers):
    """Preflight P7 with the store: all ask from the same reading; one commit wins, the others meet it and are STALE."""
    db = approved()
    client, store = await seeded_store(db)
    base = db.history()["head"]["decisions"]
    requests = [request_of(base, n, [suggest("shared.marks[+]", f"점 {n}")]) for n in range(writers)]
    started = time.monotonic()
    results = await asyncio.gather(*(store.submit(raw(r), root=PROJECT, by=MODEL) for r in requests))
    took = time.monotonic() - started
    outcomes = sorted((r.outcome, r.code) for r in results)
    print(f"\n[emulator] {writers} writers from one reading: {outcomes.count(('written', None))} written, "
          f"{outcomes.count(('refused', 'STALE'))} stale, attempts {[r.attempts for r in results]}, {took:.2f}s")
    assert outcomes == [("refused", "STALE")] * (writers - 1) + [("written", None)]
    stored, history = await whole(client)
    assert history["head"]["decisions"] == base + 1  # one entry more, not two, not none
    winner = next(r for r, res in zip(requests, results, strict=True) if res.outcome == "written")
    assert [p.rsplit("/", 1)[1] for p in stored if "/requests/" in p and p not in db.docs] == [winner["requestId"]]
    assert set(stored) - set(db.docs) == {P.decision_path(PROJECT, KEY, base + 1), P.request_path(PROJECT, KEY, winner["requestId"])} | (
        {P.version_path(PROJECT, KEY, history["head"]["pendingVersion"])} - set(db.docs))


@pytest.mark.asyncio
@pytest.mark.parametrize("writers", [2, 6, 12])
async def test_writers_that_read_and_ask_again_are_each_written_once(writers):
    """Machines as M2 will be: on STALE (or busy) each reads the record again and asks again. Every one gets through once;
    the log has every entry, none twice, none missing."""
    db = approved()
    client, store = await seeded_store(db)
    base = db.history()["head"]["decisions"]
    rounds, written = {}, {}

    async def writer(n):
        for round_ in range(1, 60):
            snap = await store.snapshot(PROJECT, KEY)
            request = request_of(P.history_of(snap.stored)["head"]["decisions"], n, [suggest("shared.marks[+]", f"점 {n}")])
            result = await store.submit(raw(request), root=PROJECT, by=(MODEL, SCRIPT, READ)[n % 3])
            if result.outcome == "written":
                rounds[n], written[n] = round_, (request["requestId"], result)
                return
            assert (result.outcome, result.code) in (("refused", "STALE"), ("busy", "COLLIDED"), ("busy", "Aborted")), result
            await asyncio.sleep(random.uniform(0, 0.05))
        raise AssertionError(f"writer {n} was never written")

    started = time.monotonic()
    await asyncio.gather(*(writer(n) for n in range(writers)))
    took = time.monotonic() - started
    print(f"\n[emulator] {writers} writers asking until written: all written in {took:.2f}s; rounds {sorted(rounds.values())}; "
          f"write attempts of the winning submits {sorted(r.attempts for _, r in written.values())}")
    stored, history = await whole(client)
    assert history["head"]["decisions"] == base + writers
    new_requests = sorted(p.rsplit("/", 1)[1] for p in stored if "/requests/" in p and p not in db.docs)
    assert new_requests == sorted(rid for rid, _ in written.values())  # one record per written request, and no other
    entries = [stored[P.decision_path(PROJECT, KEY, n)]["doc"] for n in range(base + 1, base + writers + 1)]
    assert sorted(e["n"] for e in entries) == list(range(base + 1, base + writers + 1))
    marks = [s["text"]["ko"] for s in history["versions"][-1]["content"]["shared"]["marks"]]
    assert sorted(marks) == sorted(f"점 {n}" for n in range(writers))  # each writer's statement once


@pytest.mark.asyncio
async def test_creations_of_one_record_at_once_make_it_once():
    """Preflight P8 with the store: six creations of one key; one is the record, the others meet it."""
    client = make_client()
    store = S.Rc3Step3Store(client)
    requests = [{"requestId": f"request_c{n:03d}", "kind": "create", "recordKey": KEY, "reason": "why", "content": person()}
                for n in range(6)]
    results = await asyncio.gather(*(store.submit(raw(r), root=PROJECT, by=SCRIPT) for r in requests))
    assert sorted((r.outcome, r.code) for r in results) == [("refused", "EXISTS")] * 5 + [("written", None)]
    stored, history = await whole(client)
    assert history["head"]["decisions"] == 1 and sum("/requests/" in p for p in stored) == 1


@pytest.mark.asyncio
async def test_one_request_sent_many_times_at_once_is_done_once():
    db = approved()
    client, store = await seeded_store(db)
    base = db.history()["head"]["decisions"]
    request = request_of(base, 0, [design("shared.build", "큰 키")])
    results = await asyncio.gather(*(store.submit(raw(request), root=PROJECT, by=OWNER) for _ in range(6)))
    # one copy commits and is "written"; every other copy is a "repeat", also one whose own commit was sent and failed:
    # the record it then finds is the other copy's, told apart by its time (re-review N3)
    assert sorted((r.outcome, json.dumps(r.detail)) for r in results) == [("repeat", "{}")] * 5 + [("written", "{}")]
    assert len({json.dumps(r.answer, sort_keys=True) for r in results}) == 1  # one answer for all
    stored, history = await whole(client)
    assert history["head"]["decisions"] == base + 1 and sum("/requests/" in p for p in stored if p not in db.docs) == 1


@pytest.mark.asyncio
async def test_case_22_and_23_two_changes_that_fit_alone_and_not_together():
    """Decision 7, cases 22 and 23, with real concurrency (the emulator's): at 899 entries two machines each send a change
    that fits alone. One is written; the other meets it, is STALE, asks again and is refused for the line: counted again.
    The written one sent again is a repeat: counted nothing, refused nothing."""
    db = Db(root=PROJECT).put(Grown().approve().rename(897).history)
    client, store = await seeded_store(db)
    base = db.history()["head"]["decisions"]
    assert base == 899
    first = [request_of(base, n, [suggest("shared.build" if n else "shared.skin", "x")]) for n in range(2)]
    results = await asyncio.gather(*(store.submit(raw(r), root=PROJECT, by=by) for r, by in zip(first, (MODEL, SCRIPT), strict=True)))
    assert sorted((r.outcome, r.code) for r in results) == [("refused", "STALE"), ("written", None)]
    loser = next(n for n, r in enumerate(results) if r.outcome == "refused")
    again = request_of(base + 1, loser, first[loser]["ops"])
    refused = await store.submit(raw(again), root=PROJECT, by=(MODEL, SCRIPT)[loser])
    assert (refused.outcome, refused.code, refused.detail, refused.attempts) == ("refused", "ENTRIES", {"limit": 900, "value": 901}, 0)
    winner = 1 - loser
    repeat = await store.submit(raw(first[winner]), root=PROJECT, by=(MODEL, SCRIPT)[winner])
    assert (repeat.outcome, repeat.answer) == ("repeat", results[winner].answer)
    _, history = await whole(client)
    assert history["head"]["decisions"] == 900


@pytest.mark.asyncio
@pytest.mark.parametrize("machines", [6, 12])
async def test_case_24_a_person_is_written_while_machines_at_their_line_keep_asking(machines):
    """Decision 7, case 24, with real concurrency (the emulator's), and decision C: at 900 entries machines are refused
    before any transaction that writes, so however many keep asking, a person's change goes through at once.

    Review F3: the person begins only once every machine has asked; every machine asks at least twice, and again after
    any STALE. A machine's request is refused with no write begun: ENTRIES at its line, or STALE, and STALE only for a
    request asked from the reading before the person's change (900), after which that machine reads again and is refused
    ENTRIES. Nothing else is accepted."""
    db = Db(root=PROJECT).put(Grown().approve().rename(898).history)
    client, store = await seeded_store(db)
    asked, real = [], client.transaction

    def transaction(**options):
        asked.append(options)
        return real(**options)

    client.transaction = transaction
    base = db.history()["head"]["decisions"]
    assert base == 900
    stop, each = asyncio.Event(), {n: [] for n in range(machines)}
    every_machine_asked = asyncio.Event()

    async def machine(n):
        mine = each[n]
        while not stop.is_set() or len(mine) < 2 or mine[-1][1] == "STALE":
            snap = await store.snapshot(PROJECT, KEY)
            current = P.history_of(snap.stored)["head"]["decisions"]
            result = await store.submit(raw(request_of(current, n, [suggest("shared.marks[+]", f"m{n}")])), root=PROJECT,
                                        by=(MODEL, SCRIPT, READ)[n % 3])
            mine.append((current, result.code, result.outcome, result.detail.get("limit"), result.attempts))
            if all(each.values()):
                every_machine_asked.set()
            await asyncio.sleep(0)

    async def person():
        await asyncio.wait_for(every_machine_asked.wait(), 120)  # every machine is at it
        started = time.monotonic()
        result = await store.submit(raw(request_of(base, 99, [design("shared.build", "큰 키")])), root=PROJECT, by=OWNER)
        took = time.monotonic() - started
        stop.set()
        return result, took

    *_, (result, took) = await asyncio.gather(*(machine(n) for n in range(machines)), person())
    requests = [r for mine in each.values() for r in mine]
    stale = [r for r in requests if r[1] == "STALE"]
    print(f"\n[emulator] {machines} machines at their line sent {len(requests)} requests ({len(stale)} STALE), per machine "
          f"{[len(m) for m in each.values()]}; the person's change: {result.outcome} in {took:.3f}s after {result.attempts} "
          f"write attempt(s)")
    assert (result.outcome, result.attempts) == ("written", 1)
    for n, mine in each.items():
        assert len(mine) >= 2, (n, mine)  # every machine kept asking
        for i, (current, code, outcome, limit, attempts) in enumerate(mine):
            assert (outcome, attempts) == ("refused", 0), (n, mine)  # refused before any transaction that writes
            if code == "STALE":  # only a request asked from the reading before the person's change, then asked again
                assert current == base and i + 1 < len(mine) and mine[i + 1][:2] == (base + 1, "ENTRIES"), (n, mine)
            else:
                assert (code, limit) == ("ENTRIES", 900) and current in (base, base + 1), (n, mine)
    assert sum(not o.get("read_only") for o in asked) == 1  # the one write transaction is the person's
    _, history = await whole(client)
    assert history["head"]["decisions"] == base + 1


@pytest.mark.asyncio
async def test_case_24_a_machine_that_read_before_the_persons_change_is_stale_then_refused_at_its_line():
    """Review F3, the ordering made certain: a machine at its 900-entry line reads, the person's change is written (at the
    first attempt), then the machine sends what it read from: STALE, with no write begun. It reads again and asks again:
    refused ENTRIES at its line. The person's change stands, and the machine never wrote."""
    db = Db(root=PROJECT).put(Grown().approve().rename(898).history)
    client, store = await seeded_store(db)
    asked, real = [], client.transaction

    def transaction(**options):
        asked.append(options)
        return real(**options)

    client.transaction = transaction
    base = db.history()["head"]["decisions"]
    old = P.history_of((await store.snapshot(PROJECT, KEY)).stored)["head"]["decisions"]  # the machine reads
    person = await store.submit(raw(request_of(base, 99, [design("shared.build", "큰 키")])), root=PROJECT, by=OWNER)
    stale = await store.submit(raw(request_of(old, 1, [suggest("shared.marks[+]", "m1")])), root=PROJECT, by=MODEL)
    new = P.history_of((await store.snapshot(PROJECT, KEY)).stored)["head"]["decisions"]  # it reads again
    again = await store.submit(raw(request_of(new, 2, [suggest("shared.marks[+]", "m1")])), root=PROJECT, by=MODEL)
    assert (old, new) == (base, base + 1)
    assert (person.outcome, person.attempts) == ("written", 1)
    assert (stale.outcome, stale.code, stale.attempts) == ("refused", "STALE", 0)
    assert (again.outcome, again.code, again.detail.get("limit"), again.attempts) == ("refused", "ENTRIES", 900, 0)
    assert sum(not o.get("read_only") for o in asked) == 1  # the one write transaction is the person's
    _, history = await whole(client)
    assert history["head"]["decisions"] == base + 1



# --- the review of step 2.4: commits that may be stored, the transaction's own reads, time, processes ---------------


def lose_commit_answers(client, decide):
    """Wraps the commit call at the wire, below the SDK's transaction object and below its transport's own retry (which
    the SDK then rebuilds around this stub with its defaults). ``decide(request)`` for each commit carrying writes: "pass",
    "abort" (Firestore answers Aborted, nothing applied) or "lose" (applied, then the answer is lost). Returns the
    transaction of every commit sent with writes. Uses the SDK's internals: a test of the fault, never a way of working."""
    from google.api_core import gapic_v1

    transport = client._firestore_api._client._transport
    real, sent = transport.commit, []

    async def commit(request, **options):
        if not len(request.writes):
            return await real(request, **options)
        sent.append(bytes(request.transaction))
        what = decide(request)
        if what == "abort":
            raise gexc.Aborted("collided at the commit (nothing applied)")
        if what == "lose":
            await real(request, **options)
            raise gexc.ServiceUnavailable("the answer was lost on the wire")
        return await real(request, **options)

    transport._stubs["commit"] = commit
    transport._prep_wrapped_messages(gapic_v1.client_info.ClientInfo())
    return sent


@pytest.mark.asyncio
@pytest.mark.parametrize("lost_at", [1, 8], ids=["first attempt", "eighth attempt"])
async def test_a_commit_stored_while_its_answer_is_lost_on_the_wire_is_written_once(lost_at):
    """Review finding 1, its exact scenario: the commit is stored, its answer is lost at the wire, the SDK's transport sends
    the same commit again (Firestore answers the resend Aborted), and the Store says ``written``, settled by the request
    record. Never "busy, not written", never "repeat" for a first sending, never twice."""
    client = make_client()
    await client.document("warm/up").get()  # the transport is built
    store = S.Rc3Step3Store(client, now=Clock(), sleep=no_wait)
    transactions, lost = [], []

    def decide(request):
        tx = bytes(request.transaction)
        if tx not in transactions:
            transactions.append(tx)
        attempt = transactions.index(tx) + 1
        if attempt < lost_at:
            return "abort"
        if attempt == lost_at and not lost:
            lost.append(tx)
            return "lose"
        return "pass"  # the transport's resend of the lost one goes through to Firestore

    sent = lose_commit_answers(client, decide)
    request = Db().ask("create", content=person())
    result = await store.submit(raw(request), root=PROJECT, by=SCRIPT)
    per_transaction = [sent.count(t) for t in dict.fromkeys(sent)]
    print(f"\n[emulator] answer lost at attempt {lost_at}: {result.outcome} {result.detail} after {result.attempts} write attempts; "
          f"commits sent per transaction {per_transaction}")
    assert (result.outcome, result.detail, result.attempts) == ("written", {"found": "its request record", "notes": "not kept"}, lost_at)
    assert per_transaction[-1] == 2  # the SDK's transport did send that commit twice
    stored, history = await whole(client)
    assert history["head"]["decisions"] == 1 and sum("/requests/" in p for p in stored) == 1  # stored once
    again = await store.submit(raw(request), root=PROJECT, by=SCRIPT)
    assert (again.outcome, again.answer) == ("repeat", result.answer)


@pytest.mark.asyncio
async def test_a_commit_between_the_transactions_reads_and_its_commit_is_never_written_over():
    """Review finding 3: the documents a plan writes are read INSIDE the write transaction. Another writer's commit that
    comes after those reads and before the commit is held back by Firestore (the emulator refuses it after its lock wait,
    preflight P14), or the store's own commit fails and is planned again on top of it. With the reads taken outside the
    transaction, the other's write goes through and the store's commit writes over it: this test fails."""
    db = approved()
    client, store = await seeded_store(db)
    head = P.record_path(PROJECT, KEY)
    real_document, armed, other = client.document, [], {}

    class Watched:
        def __init__(self, ref):
            self._ref = ref

        def __getattr__(self, name):
            return getattr(self._ref, name)

        async def get(self, *args, **kwargs):
            found = await self._ref.get(*args, **kwargs)
            if armed and self._ref.path == head and "outcome" not in other:  # the write transaction has read the head
                marked = copy.deepcopy(db.docs[head])
                marked["meta"]["work"] = 4242
                try:
                    await asyncio.wait_for(real_document(head).set(marked), timeout=15)
                    other["outcome"] = "written"
                except Exception as exc:  # noqa: BLE001 - held back is a right ending for it
                    other["outcome"] = type(exc).__name__
            return found

    client.document = lambda *path: Watched(real_document(*path))
    real_write = store._write

    async def write_armed(writes, before, sent, watched=None):
        armed.append(True)
        return await real_write(writes, before, sent, watched)

    store._write = write_armed
    request = request_of(db.history()["head"]["decisions"], 0, [design("shared.build", "큰 키")])
    result = await store.submit(raw(request), root=PROJECT, by=OWNER)
    print(f"\n[emulator] another writer's commit after the transaction's reads: {other.get('outcome')}; the store's request: "
          f"{result.outcome} {result.code} after {result.attempts} write attempts, notes {[n['code'] for n in result.notes]}")
    assert "outcome" in other  # the other writer did try, between the reads and the commit
    assert not (other["outcome"] == "written" and result.outcome == "written" and result.attempts == 1), \
        "a commit after the transaction's reads was written over"
    if other["outcome"] == "written":  # then the store planned again on top of it, and saw it
        assert result.outcome == "written" and "WORK_SUM" in [n["code"] for n in result.notes]
    _, history = await whole(client)
    assert history["head"]["decisions"] == db.history()["head"]["decisions"] + 1


@pytest.mark.asyncio
async def test_a_request_against_a_dead_port_ends_within_its_time(monkeypatch):
    """Review finding 2: nothing answers (a closed local port). Each Firestore operation of the request is cut off at
    CALL_S and none runs past TOTAL_S: the request ends ``busy``, nothing sent, well inside the page proxy's 60 s (it took
    48.4 s before)."""
    from google.auth.credentials import AnonymousCredentials

    monkeypatch.setenv("FIRESTORE_EMULATOR_HOST", "127.0.0.1:9")
    client = firestore.AsyncClient(project=f"demo-rc3s-{uuid.uuid4().hex[:8]}", credentials=AnonymousCredentials())
    monkeypatch.setenv("FIRESTORE_EMULATOR_HOST", HOST)
    store = S.Rc3Step3Store(client)
    started = time.monotonic()
    result = await store.submit(raw(Db().ask("create", content=person())), root=PROJECT, by=SCRIPT)
    took = time.monotonic() - started
    print(f"\n[emulator] a dead port: {result.outcome} {result.code} {result.detail} after {result.attempts} write attempts in {took:.1f}s")
    assert (result.outcome, result.code, result.detail["written"], result.attempts) == ("busy", "StoreTimeout", False, 0)
    assert took < S.TOTAL_S + 2


@pytest.mark.asyncio
async def test_a_repeat_is_answered_on_a_record_with_a_stray_document(caplog):
    """Review finding 7: the same request again gets its stored answer; a new request is refused STORED; both logged."""
    client = make_client()
    store, twin, clock = await written_through_the_store(client)
    request = twin.ask("change", ops=[design("shared.build", "큰 키")])
    expected = twin_plan(twin, request, OWNER, clock.tick())
    assert (await store.submit(raw(request), root=PROJECT, by=OWNER)).outcome == "written"
    await client.document(f"{P.record_path(PROJECT, KEY)}/decisions/x").set({"doc": {"n": 1}, "meta": {"rules": 1}})
    caplog.clear()
    again = await store.submit(raw(request), root=PROJECT, by=OWNER)
    assert (again.outcome, again.answer) == ("repeat", expected["answer"])
    refused = await store.submit(raw(twin.ask("change", ops=[design("shared.face", "둥근 얼굴")])), root=PROJECT, by=OWNER)
    assert (refused.outcome, refused.code) == ("refused", "STORED")
    assert sum("do not belong" in r.getMessage() for r in caplog.records if r.levelname == "ERROR") == 2


MACHINE_PROCESS = r"""
import asyncio, collections, json, os, sys, traceback, uuid
from google.auth.credentials import AnonymousCredentials
from google.cloud import firestore
from app.services import rc3_step3_store as S
from tests.test_rc3_step3_store_plan import KEY, MODEL, READ, SCRIPT, PROJECT, suggest
project, n, stop, ready = sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4]

async def main(seen):
    store = S.Rc3Step3Store(firestore.AsyncClient(project=project, credentials=AnonymousCredentials()))
    while not os.path.exists(stop):
        try:
            snap = await store.snapshot(PROJECT, KEY)
            body = json.dumps({"requestId": f"request_m{n:02d}_{uuid.uuid4().hex[:6]}", "kind": "change", "recordKey": KEY,
                               "reason": "why", "decisions": snap.stored["head"]["doc"]["decisions"],
                               "ops": [suggest("shared.marks[+]", f"m{n}")]}).encode()
            r = await store.submit(body, root=PROJECT, by=(MODEL, SCRIPT, READ)[n % 3])
            seen[f"{r.outcome}|{r.code}|{r.attempts}"] += 1
        except Exception as exc:  # never a silent death: counted, named, and its trace kept for the test to show
            seen[f"error|{type(exc).__name__}|-"] += 1
            traceback.print_exc()
        if sum(seen.values()) == 1:
            open(ready, "w").close()  # this machine is asking: the person may begin

seen = collections.Counter()
try:
    asyncio.run(main(seen))
finally:
    print(json.dumps(seen), flush=True)
"""


@pytest.mark.asyncio
@pytest.mark.parametrize("machines", [6, 12])
async def test_case_24_a_person_is_written_while_machine_processes_at_their_line_keep_asking(machines, tmp_path, monkeypatch):
    """Review finding 4: machines in processes of their own, asking without pause at their 900-entry line, while a person
    sends 5 changes: each of the person's is written at the first attempt; every machine is refused before any write.

    Re-review N9. Its one failure was a machine process that crashed before it ran: forked from this test's own process,
    which holds gRPC clients, it ran a gRPC thread resolving a name between its fork and its exec and macOS stopped it
    (the crash report: "crashed on child side of fork pre-exec", libdispatch). So the machines are started by posix_spawn,
    never by a fork of this process, and the fork path is refused here so that it cannot come back. The person begins only
    once EVERY machine process is asking (each says so after its first request), so how fast processes start no longer
    decides what is tested, and every machine asks at least twice. A machine process never dies unseen: one that ended
    without its counts is named first, with its stderr; an error one meets is counted under its name."""
    import subprocess
    import sys
    from pathlib import Path

    db = Db(root=PROJECT).put(Grown().approve().rename(898).history)
    client, store = await seeded_store(db)
    stop = tmp_path / "stop"
    ready = [tmp_path / f"ready-{n}" for n in range(machines)]
    backend = Path(__file__).resolve().parents[1]
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "FIRESTORE_EMULATOR_HOST": HOST, "PYTHONPATH": str(backend)}

    def no_fork(*args, **kwargs):
        raise AssertionError("a machine process was about to be forked from this test's process (re-review N9)")

    monkeypatch.setattr(subprocess, "_fork_exec", no_fork)  # subprocess takes posix_spawn: no cwd, close_fds=False
    procs = [subprocess.Popen([sys.executable, "-c", MACHINE_PROCESS, client.project, str(n), str(stop), str(ready[n])],
                              env=env, close_fds=False, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
             for n in range(machines)]
    person, waited = [], time.monotonic()
    try:
        while not all(r.exists() for r in ready) and time.monotonic() - waited < 120 and all(p.poll() is None for p in procs):
            await asyncio.sleep(0.1)
        asking, all_asking_after = [r.exists() for r in ready], time.monotonic() - waited
        if all(asking):
            await asyncio.sleep(1)  # every machine at it
            for i in range(5):
                snap = await store.snapshot(PROJECT, KEY)
                request = request_of(snap.stored["head"]["doc"]["decisions"], 100 + i, [design("shared.build", f"키 {i}")])
                result = await store.submit(raw(request), root=PROJECT, by=OWNER)
                person.append((result.outcome, result.code, result.attempts))
                await asyncio.sleep(0.2)
    finally:
        stop.touch()
        outputs = [p.communicate(timeout=120) for p in procs]
    each = []
    for n, (out, err) in enumerate(outputs):
        lines = out.strip().splitlines()
        counts = json.loads(lines[-1]) if lines else None
        each.append({"machine": n, "exit": procs[n].returncode, "counts": counts,
                     "stderr": err[-400:] if counts is None or any(k.startswith("error") for k in counts) else ""})
    seen = {}
    for machine in each:
        for k, v in (machine["counts"] or {}).items():
            seen[k] = seen.get(k, 0) + v
    print(f"\n[emulator] {machines} machine processes (waited {all_asking_after:.1f}s for them, all asking: {all(asking)}): {seen}; "
          f"requests per machine {[sum((m['counts'] or {}).values()) for m in each]}; the person's 5 changes: {person}")
    assert all(m["counts"] is not None for m in each), [m for m in each if m["counts"] is None]  # none ended unseen
    assert all(asking), ("not every machine process was asking", [m for m, a in zip(each, asking, strict=True) if not a])
    assert person == [("written", None, 1)] * 5, (person, each)
    assert set(seen) <= {"refused|ENTRIES|0", "refused|STALE|0"}, each  # refused at their line, no write begun
    assert all(sum(m["counts"].values()) >= 2 for m in each), each  # every machine kept asking
    _, history = await whole(client)
    assert history["head"]["decisions"] == 905


# --- the re-review of step 2.4: an answer that proves nothing, an abandoned transaction, reads on their own -----------


async def on_the_wire(client, commit=None, rollback=None):
    """Replaces the commit and rollback calls at the wire, below the SDK's transport and its own retry (which the SDK then
    rebuilds around them). ``commit(real, request, **options)`` and ``rollback(...)`` decide what the wire does. Uses the
    SDK's internals: a test of the fault, never a way of working."""
    from google.api_core import gapic_v1

    await client.document("warm/up").get()  # the transport is built
    transport = client._firestore_api._client._transport
    real_commit, real_rollback = transport.commit, transport.rollback
    if commit is not None:
        async def commit_stub(request, **options):
            return await commit(real_commit, request, **options)
        transport._stubs["commit"] = commit_stub
    if rollback is not None:
        async def rollback_stub(request, **options):
            return await rollback(real_rollback, request, **options)
        transport._stubs["rollback"] = rollback_stub
    transport._prep_wrapped_messages(gapic_v1.client_info.ClientInfo())


@pytest.mark.asyncio
async def test_a_snapshot_names_every_document_that_is_there():
    """What settles a commit in doubt at a later reading: the documents that were there (``present``), by their full
    address as Firestore names them: the head, every version and entry, and the request record asked for, nothing else."""
    client = make_client()
    store, twin, clock = await written_through_the_store(client)
    asked = sorted(p for p in twin.docs if "/requests/" in p)[0]
    record = {p for p in twin.docs if "/requests/" not in p} | {PIN}  # phase 4: the project's pin, read with the record
    assert (await store.snapshot(PROJECT, KEY, asked.rsplit("/", 1)[1])).present == record | {asked}
    assert (await store.snapshot(PROJECT, KEY)).present == record
    assert (await store.snapshot(PROJECT, KEY, "request_never_made")).present == record
    assert (await store.snapshot(PROJECT, "chr_9")).present == {PIN}
    assert any("/decisions/" in p for p in record) and any("/versions/" in p for p in record)


@pytest.mark.asyncio
@pytest.mark.parametrize("late_at", [1, 8], ids=["first attempt", "eighth attempt"])
async def test_a_first_sending_applied_after_its_resend_was_answered_is_never_called_not_written(late_at):
    """Re-review N1, its ordering, simulated at the wire (whether a real Firestore allows it is not known, case 21): the
    first sending of a commit gets no answer, the SDK's transport sends it again and that resend is answered Aborted, the
    SDK's rollback is answered without effect, and the first sending is applied 0.4 s later, after the settling reading.
    The store keeps the commit in doubt: on the first attempt the next reading finds this call's own record (``written``,
    never ``repeat``); on the last, the request ends ``IN_DOUBT`` (never "not written"). Stored once either way."""
    client = make_client()
    sends, pending = {}, []

    async def commit(real, request, **options):
        if not len(request.writes):
            return await real(request, **options)
        tx = bytes(request.transaction)
        sends[tx] = sends.get(tx, 0) + 1
        if len(sends) > late_at:
            return await real(request, **options)
        if sends[tx] == 1:
            if len(sends) < late_at:
                raise gexc.Aborted("collided (nothing applied)")

            async def late():
                await asyncio.sleep(0.4)
                await real(request, **options)

            pending.append(asyncio.get_running_loop().create_task(late()))
            raise gexc.ServiceUnavailable("no answer to the first sending")
        raise gexc.Aborted("the answer to the transport's second sending")

    async def rollback(real, request, **options):
        if pending:
            return None  # answered, and without effect on the first sending, which is being applied
        return await real(request, **options)

    await on_the_wire(client, commit=commit, rollback=rollback)

    async def wait(seconds):
        await asyncio.sleep(1.0 if pending else 0)  # after the late one, long enough for it to land

    store = S.Rc3Step3Store(client, sleep=wait)
    request = Db().ask("create", content=person())
    result = await store.submit(raw(request), root=PROJECT, by=SCRIPT)
    await asyncio.gather(*pending)
    per_transaction = list(sends.values())
    print(f"\n[emulator] first sending applied after its resend was answered, attempt {late_at}: {result.outcome} {result.code} "
          f"{result.detail} after {result.attempts} write attempts; sends per transaction {per_transaction}")
    if late_at == 1:
        assert (result.outcome, result.detail, result.attempts) == ("written", {"found": "its request record", "notes": "not kept"}, 1)
    else:
        assert (result.outcome, result.code, result.detail["written"], result.detail["commit"], result.attempts) == (
            "busy", "IN_DOUBT", "unknown", "Aborted", 8)
    assert per_transaction[late_at - 1] == 2  # the transport did send that commit twice
    stored, history = await whole(client)
    assert history["head"]["decisions"] == 1 and sum("/requests/" in p for p in stored) == 1  # stored once
    again = await store.submit(raw(request), root=PROJECT, by=SCRIPT)  # another call of the same request
    assert (again.outcome, again.attempts) == ("repeat", 0)


@pytest.mark.asyncio
async def test_a_stored_commit_found_by_the_settling_reading_is_written_whatever_planning_would_do(monkeypatch):
    """Review F1 (b), at the wire: this call's commit is stored and its answer lost; the transport's resend is answered
    Aborted; the settling reading finds this call's own request record. The answer is ``written`` (found), taken from what
    this call planned, though the planner would raise if it were asked about that record now: nothing is planned again."""
    client = make_client()
    await client.document("warm/up").get()  # the transport is built
    store = S.Rc3Step3Store(client, now=Clock(), sleep=no_wait)
    lost = []

    def decide(request):
        if not lost:
            lost.append(bytes(request.transaction))
            return "lose"
        return "pass"  # the transport's resend of the lost one, which Firestore answers Aborted

    sent = lose_commit_answers(client, decide)
    real, asked = S.plan_request, []

    def plan(request, **given):
        asked.append(given.get("repeat") is not None)
        if given.get("repeat") is not None:
            raise KeyError("a planner bug")
        return real(request, **given)

    monkeypatch.setattr(S, "plan_request", plan)
    request = Db().ask("create", content=person())
    result = await store.submit(raw(request), root=PROJECT, by=SCRIPT)
    print(f"\n[emulator] a stored commit, its answer lost, the planner failing on its record: {result.outcome} {result.detail}; "
          f"planned {asked}; commits sent {[sent.count(t) for t in dict.fromkeys(sent)]}")
    assert (result.outcome, result.detail, result.attempts, asked) == (
        "written", {"found": "its request record", "notes": "not kept"}, 1, [False])
    stored, history = await whole(client)
    assert history["head"]["decisions"] == 1 and sum("/requests/" in p for p in stored) == 1


@pytest.mark.asyncio
async def test_the_settling_reading_is_one_moment():
    """The reading that settles a commit in doubt reads this request's record and what the commit would create at ONE
    moment. Here this call's own commit, held back on the wire, is applied just after that reading has read the request
    record (absent) and before it reads the rest. Read at one moment, the rest is absent too: still in doubt, and the next
    reading finds this call's record (``written``). Read one by one, this call's own entry would look like another's taken
    place, the doubt would be dropped, and the next reading would call this call's write a ``repeat``."""
    client = make_client()
    held, release, applied = [], asyncio.Event(), []

    async def commit(real, request, **options):
        if not len(request.writes):
            return await real(request, **options)
        if not held:  # the first sending: held back without an answer; the transport sends it again
            async def later():
                await release.wait()
                await real(request, **options)
                applied.append(True)

            held.append(asyncio.get_running_loop().create_task(later()))
            raise gexc.ServiceUnavailable("no answer to the first sending")
        if not applied:
            raise gexc.Aborted("the answer to the transport's second sending")
        return await real(request, **options)

    async def rollback(real, request, **options):
        if held and not applied:
            return None  # answered, and without effect on the first sending, which is held
        return await real(request, **options)

    await on_the_wire(client, commit=commit, rollback=rollback)
    request = Db().ask("create", content=person())
    at = P.request_path(PROJECT, KEY, request["requestId"])
    real_document = client.document

    class Between:
        def __init__(self, ref):
            self._ref = ref

        def __getattr__(self, name):
            return getattr(self._ref, name)

        async def get(self, *args, **kwargs):
            found = await self._ref.get(*args, **kwargs)
            if self._ref.path == at and held and not release.is_set():  # the settling reading has read the record
                release.set()
                await held[0]  # this call's commit is applied now, before the reading goes on
            return found

    client.document = lambda *path: Between(real_document(*path))
    store = S.Rc3Step3Store(client, now=Clock(), sleep=no_wait)
    result = await store.submit(raw(request), root=PROJECT, by=SCRIPT)
    print(f"\n[emulator] this call's commit applied inside the settling reading: {result.outcome} {result.detail} "
          f"after {result.attempts} write attempts")
    assert applied and (result.outcome, result.detail, result.attempts) == (
        "written", {"found": "its request record", "notes": "not kept"}, 1)
    stored, history = await whole(client)
    assert history["head"]["decisions"] == 1 and sum("/requests/" in p for p in stored) == 1


@pytest.mark.asyncio
async def test_a_write_transaction_abandoned_during_its_reads_never_sends_its_commit(monkeypatch):
    """Re-review N2 (the reviewer's probe p10): a read inside the first write transaction hangs past CALL_S. The store
    abandons that transaction, cancelled, as "nothing handed to Firestore", and writes in a second one. Counted at the wire:
    the abandoned transaction never sends a commit, and its hung read never goes on."""
    monkeypatch.setattr(S, "CALL_S", 2.0)
    client = make_client()
    commits = []

    async def commit(real, request, **options):
        if len(request.writes):
            commits.append(bytes(request.transaction))
        return await real(request, **options)

    await on_the_wire(client, commit=commit)
    real_document, hung, went_on = client.document, [], []

    class Slow:
        def __init__(self, ref):
            self._ref = ref

        def __getattr__(self, name):
            return getattr(self._ref, name)

        async def get(self, *args, **kwargs):
            found = await self._ref.get(*args, **kwargs)
            transaction = kwargs.get("transaction")
            if transaction is not None and not transaction._read_only and "/requests/" in self._ref.path and not hung:
                hung.append(bytes(transaction._id))
                await asyncio.sleep(5)  # more than twice its time
                went_on.append(True)
            return found

    client.document = lambda *path: Slow(real_document(*path))
    store = S.Rc3Step3Store(client, sleep=no_wait)
    request = Db().ask("create", content=person())
    result = await store.submit(raw(request), root=PROJECT, by=SCRIPT)
    await asyncio.sleep(6)  # past the hung read's own end
    print(f"\n[emulator] a read hung in the first write transaction: {result.outcome} after {result.attempts} write attempts; "
          f"commits with writes {len(commits)}; the hung one sent {commits.count(hung[0]) if hung else '-'}; went on {went_on}")
    assert result.outcome == "written" and result.attempts >= 2  # written by a later transaction
    assert hung and hung[0] not in commits and went_on == []  # the abandoned one sent nothing, and its read never went on
    stored, history = await whole(client)
    assert history["head"]["decisions"] == 1 and sum("/requests/" in p for p in stored) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("port", ["closed", "never answers"])
async def test_a_snapshot_and_a_page_read_on_their_own_end_within_their_time(monkeypatch, port):
    """Re-review N7: ``snapshot`` and ``read_record`` called on their own (as the machines and pages call them) give up
    at CALL_S, against a closed local port and against one that takes the connection and never answers (the snapshot took
    56.8 s there before). Only 127.0.0.1 is reached."""
    import socket
    import threading

    from google.auth.credentials import AnonymousCredentials

    held = []
    if port == "closed":
        address = "127.0.0.1:9"
    else:
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(50)

        def accept():
            while True:
                try:
                    held.append(listener.accept()[0])
                except OSError:
                    return

        threading.Thread(target=accept, daemon=True).start()
        address = f"127.0.0.1:{listener.getsockname()[1]}"
    monkeypatch.setattr(S, "CALL_S", 2.0)
    monkeypatch.setenv("FIRESTORE_EMULATOR_HOST", address)
    client = firestore.AsyncClient(project=f"demo-rc3s-{uuid.uuid4().hex[:8]}", credentials=AnonymousCredentials())
    monkeypatch.setenv("FIRESTORE_EMULATOR_HOST", HOST)
    store = S.Rc3Step3Store(client)
    took = {}
    try:
        for name, call in (("snapshot", lambda: store.snapshot(PROJECT, KEY, "request_1")),
                           ("read_record", lambda: store.read_record(PROJECT, KEY))):
            started = time.monotonic()
            with pytest.raises(S.StoreTimeout):
                await asyncio.wait_for(call(), 30)
            took[name] = round(time.monotonic() - started, 1)
        # what the store abandoned is cancelled and not waited for; here it is given a moment to end before the test's loop
        # closes (on a server the loop lives on, and the SDK's cancelled read ends on its own)
        await asyncio.sleep(0.5)
    finally:
        if port != "closed":
            listener.close()
            for connection in held:
                connection.close()
    print(f"\n[emulator] a port that is {port}: {took}")
    assert all(seconds < S.CALL_S + 1 for seconds in took.values())


# --- step 2.5: the lines through the Store (decision 7, decisions C and A; cases 8 and 24) -----------------------------
# No new mechanism: the Store gives the planner its decided limits and no owner (``planner_inputs``). These tests show, on
# the emulator, that what is written through the Store keeps the planner's lines exactly, per writer.


async def store_at_the_line(db):
    """A store on a fresh ``demo-`` project seeded with ``db``'s documents, on a clock the test sets, counting the
    transactions it begins."""
    client = make_client()
    await seed(client, db.docs)
    asked, real = [], client.transaction

    def transaction(**options):
        asked.append(options)
        return real(**options)

    client.transaction = transaction
    clock = Clock()
    return client, S.Rc3Step3Store(client, now=clock, sleep=no_wait), clock, asked


def writes_begun(asked):
    return sum(not o.get("read_only") for o in asked)


async def written_at_the_line(db, request, by, client, store, clock):
    """``request`` through the Store, and its twin planned in memory on the same record at the same time. Returns what is
    stored (which must be exactly the plan, equal in kind too: integers stay integers), the version written, the result, and
    the twin as it is now (to ask the next request of)."""
    twin = copy.deepcopy(db)
    expected = twin_plan(twin, request, by, clock.tick())
    result = await store.submit(raw(request), root=db.root, by=by)
    assert result == S.StoreResult("written", answer=expected["answer"], notes=expected["notes"], attempts=1), result
    stored = await everything(client, db.root, KEY)
    assert canonical(stored) == canonical(twin.docs)
    return stored, next(w["path"] for w in expected["writes"] if "/versions/" in w["path"]), result, twin


def _generated(rng, i, emptied=False):
    """Case 8: a document of the kinds Firestore holds, varied: maps and lists (never a list in a list; none empty, or with
    ``emptied`` of 0 to 4 values, so that empty ones come at every depth: phase 2.5a), words in three scripts and four-byte
    ones, whole and decimal numbers, true, false, none, times; field names in two scripts."""
    def name():
        return rng.choice(["k", "키", "field_", "이름"]) + str(rng.randrange(10**4))

    def word():
        return "".join(rng.choice(rng.choice(["aZ09 _-", "가나다라마바사", "😀🌙✨", "é ü ß"])) for _ in range(rng.randrange(0, 30)))

    def value(depth, in_list=False):
        kinds = ["int", "float", "flag", "word", "word", "time"] + (["map", "list"] if depth < 4 else [])
        if in_list:
            kinds = [k for k in kinds if k != "list"]
        kind = rng.choice(kinds)
        if kind == "int":
            return rng.randrange(-2**63, 2**63)
        if kind == "float":
            return rng.random() * 10.0 ** rng.randrange(-5, 15)
        if kind == "flag":
            return rng.choice([True, False, None])
        if kind == "word":
            return word()
        if kind == "time":
            return datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(microseconds=rng.randrange(10**15))
        if kind == "map":
            return {name(): value(depth + 1) for _ in range(rng.randrange(0 if emptied else 1, 5))}
        return [value(depth + 1, in_list=True) for _ in range(rng.randrange(0 if emptied else 1, 5))]

    data = {name(): value(0) for _ in range(rng.randrange(1, 8))}
    if emptied:  # and a list of up to 1,500 maps, empty or holding an empty list or map: past the 1,025 bytes of room too
        data[name()] = [rng.choice([{}, {name(): []}, {name(): {}}]) for _ in range(rng.randrange(1, 1500))]
    data["pad"] = ""
    path = rng.choice([f"projects/p{i}/rc3Characters/chr_{i}", f"series/s{i}/rc3Items/itm_{i}/versions/{i:06d}",
                       f"projects/프로젝트{i}/rc3Characters/chr_{i}/decisions/{i:06d}"])
    return path, data


@pytest.mark.asyncio
async def test_case_8_firestore_counts_a_document_as_the_planner_counts_it():
    """Decision 7, case 8 (emulator half): 100 generated documents, each written at exactly Firestore's 1 MiB as the
    planner's ``document_size`` counts it (accepted) and one byte over (refused): 200 documents. What comes back is that
    size again. And the planner's own edge, ``FIRESTORE_DOCUMENT - KB - 1``, leaves room under Firestore's. The emulator's
    counting, not a real Firestore's (case 21)."""
    client = make_client()
    rng = random.Random(8)
    accepted = refused = 0
    for i in range(100):
        path, data = _generated(rng, i)
        missing = P.FIRESTORE_DOCUMENT - P.document_size(path, data)
        assert missing > 0, (i, missing)
        for extra, ok in ((0, True), (1, False)):
            data["pad"] = "x" * (missing + extra)
            assert P.document_size(path, data) == P.FIRESTORE_DOCUMENT + extra
            try:
                await client.document(path).set(data)
                outcome = True
            except gexc.InvalidArgument:
                outcome = False
            assert outcome is ok, (i, path, extra)
            accepted, refused = accepted + ok, refused + (not ok)
        back = (await client.document(path).get()).to_dict()
        assert P.document_size(path, back) == P.FIRESTORE_DOCUMENT, (i, path)  # what was kept is the size that was asked
    edge = P.FIRESTORE_DOCUMENT - P.KB - 1
    path, data = _generated(rng, 100)
    data["pad"] = "x" * (edge - P.document_size(path, data))
    await client.document(path).set(data)
    assert P.document_size(path, (await client.document(path).get()).to_dict()) == edge < P.FIRESTORE_DOCUMENT
    print(f"\n[emulator] case 8: {accepted} documents of exactly 1 MiB accepted, {refused} of one byte more refused")
    assert (accepted, refused) == (100, 100)


# --- phase 2.5a (owner decision 2026-11-26, finding S25-1): the planner counts an empty list or map 1 byte, as measured here

EMPTIES = {"an empty list": ({"a": []}, 1), "two empty lists": ({"a": [], "b": []}, 2), "an empty map": ({"a": {}}, 1),
           "a list holding an empty map": ({"a": [{}]}, 1), "a map holding an empty list": ({"a": {"b": []}}, 1),
           "a map holding an empty map": ({"a": {"b": {}}}, 1), "ten empty lists": ({f"a{i}": [] for i in range(10)}, 10),
           "five empty maps in a list": ({"a": [{}] * 5}, 5), "an empty list four maps deep": ({"a": {"b": {"c": {"d": []}}}}, 1),
           "empty and full side by side": ({"a": [{}, {"k": "x"}, {"k": []}], "b": {}, "c": ["x"]}, 3),
           "1,806 empty maps in a list": ({"a": [{} for _ in range(1806)]}, 1806),
           "a list of one word": ({"a": ["x"]}, 0), "a map of one word": ({"a": {"b": "x"}}, 0), "nothing more": ({}, 0)}


@pytest.mark.asyncio
async def test_case_8_the_emulator_and_the_planner_count_each_empty_list_or_map_alike():
    """Phase 2.5a (S25-1). Measured on the emulator by the longest pad it still accepts under 1 MiB: what it counts beyond
    the planner is nothing, for every document here, empty lists and maps at every depth included. And each of them is,
    by the planner, the documented count and 1 byte for each empty list or map (step 2.5 measured those bytes as the
    emulator's beyond the documented count). Which count a real Firestore keeps is case 21."""
    client = make_client()
    path = "projects/p1/rc3Characters/chr_1/versions/000001"
    beyond = {}
    for label, (data, held) in EMPTIES.items():
        data = {**data, "pad": ""}
        assert empties_of(data) == held and P.document_size(path, data) == documented(path, data) + held, label
        low, high = 0, P.FIRESTORE_DOCUMENT
        while low < high:  # the longest pad the emulator accepts
            middle = (low + high + 1) // 2
            data["pad"] = "x" * middle
            try:
                await client.document(path).set(data)
                low = middle
            except gexc.InvalidArgument:
                high = middle - 1
        data["pad"] = "x" * low
        beyond[label] = P.FIRESTORE_DOCUMENT - P.document_size(path, data)  # what the emulator counts beyond the planner
    print(f"\n[emulator] bytes the emulator counts beyond the planner: {beyond}")
    assert beyond == dict.fromkeys(EMPTIES, 0)


@pytest.mark.asyncio
async def test_case_8_with_empty_lists_and_maps_firestore_counts_a_document_as_the_planner_counts_it():
    """Phase 2.5a: case 8 again, on 100 generated documents with empty lists and maps at every depth: each written at
    exactly 1 MiB as the planner counts it (accepted) and one byte over (refused); what comes back is that size again."""
    client = make_client()
    rng = random.Random(25)
    accepted = refused = held = past = 0
    for i in range(100):
        path, data = _generated(rng, i, emptied=True)
        held, past = held + empties_of(data), past + (empties_of(data) > P.FIRESTORE_DOCUMENT - (P.FIRESTORE_DOCUMENT - P.KB - 1))
        missing = P.FIRESTORE_DOCUMENT - P.document_size(path, data)
        for extra, ok in ((0, True), (1, False)):
            data["pad"] = "x" * (missing + extra)
            assert P.document_size(path, data) == P.FIRESTORE_DOCUMENT + extra
            try:
                await client.document(path).set(data)
                outcome = True
            except gexc.InvalidArgument:
                outcome = False
            assert outcome is ok, (i, path, extra, empties_of(data))
            accepted, refused = accepted + ok, refused + (not ok)
        back = (await client.document(path).get()).to_dict()
        assert P.document_size(path, back) == P.FIRESTORE_DOCUMENT and empties_of(back) == empties_of(data), (i, path)
    print(f"\n[emulator] case 8 with {held} empty lists and maps ({past} documents of more than 1,025): {accepted} documents "
          f"of exactly 1 MiB accepted, {refused} of one byte more refused")
    assert (accepted, refused) == (100, 100) and held > 50_000 and past > 10


@pytest.mark.asyncio
async def test_s25_1_decision_a_room_holds_on_the_emulator_for_a_record_of_many_empty_lists_and_maps():
    """Phase 2.5a, the case S25-1 found, on the emulator. The record's pending version holds 1,106 empty lists and maps,
    more than the 1,025 bytes Firestore's edge keeps under 1 MiB. The owner's settle at that edge (planned with the owner
    told, as phase 5 will; the Store tells no one yet, so it is written here as planned, not through the Store), and the
    approval and the discard after it, are written to the emulator and kept as planned. For the widest document of each,
    the emulator's count is the planner's to the byte: padded to exactly 1 MiB as the planner counts it, accepted; one byte
    more, refused. The room under 1 MiB is the room the planner keeps."""
    db, line = many_empties_at_the_line()
    settled = db.plan(db.ask("change", ops=CHOOSE))  # Db plans with the owner told (owner_id), as phase 5 would
    assert settled["outcome"] == "write" and "SETTLED_BEYOND" in {n["code"] for n in settled["notes"]}
    after = copy.deepcopy(db)
    after.commit(settled)
    longest = unicodedata.normalize("NFD", words(1000, "각"))
    closings = {kind: copy.deepcopy(after).plan(copy.deepcopy(after).ask(kind, reason=longest), by="owner:" + OWNER_ID,
                                                at="2026-11-25T00:00:00.123456+09:00") for kind in ("approve", "discard")}
    measured = {}
    for label, before, planned in (("settle", db, settled), ("approve", after, closings["approve"]),
                                   ("discard", after, closings["discard"])):
        assert planned["outcome"] == "write", label
        client = make_client()
        await seed(client, before.docs)
        for w in planned["writes"]:
            await client.document(w["path"]).set(w["data"])
        for w in planned["writes"]:  # kept as planned, and the size the planner counted
            back = (await client.document(w["path"]).get()).to_dict()
            assert P.document_size(w["path"], back) == P.document_size(w["path"], w["data"]) <= line, (label, w["path"])
        widest = max(planned["writes"], key=lambda w: P.document_size(w["path"], w["data"]))
        data = {**widest["data"], "pad": ""}
        missing = P.FIRESTORE_DOCUMENT - P.document_size(widest["path"], data)
        for extra, ok in ((0, True), (1, False)):
            data["pad"] = "x" * (missing + extra)
            try:
                await client.document(widest["path"]).set(data)
                outcome = True
            except gexc.InvalidArgument:
                outcome = False
            assert outcome is ok, (label, widest["path"], extra)
        measured[label] = (P.document_size(widest["path"], widest["data"]), empties_of(widest["data"]))
    print(f"\n[emulator] decision A on 1,106 empties: widest document (planner bytes, empties) {measured}; each padded to "
          f"exactly 1 MiB accepted, one byte more refused")
    assert measured["settle"][1] == 1106 and all(held > P.FIRESTORE_DOCUMENT - line for _, held in measured.values())


@pytest.mark.asyncio
@pytest.mark.parametrize(("limit", "by"), [(512_000, MODEL), (512_000, SCRIPT), (512_000, READ), (716_800, OWNER), (716_800, OTHER)])
async def test_a_version_is_written_through_the_store_up_to_its_writers_line_and_not_one_byte_beyond(limit, by):
    """Decision 7 (500 KB for machines, 700 KB for people) and decision C, through the Store, per writer: the change that
    makes the pending version exactly its writer's line is written, and the version stored is that size as Firestore counts
    it, equal in kind to the plan; one byte more is refused DOCUMENT_SIZE with no transaction that writes begun and nothing
    stored. Past a machine's line, a person goes on."""
    db, ops = _filled_as_the_store_plans(limit, by)
    longer = ops[:-1] + [suggest("behaviour.personality[+]", ops[-1]["text"]["ko"] + "z")]
    client, store, clock, asked = await store_at_the_line(db)
    before = await everything(client, db.root, KEY)
    over = await store.submit(raw(db.ask("change", ops=longer)), root=db.root, by=by)
    assert (over.outcome, over.code, over.detail.get("limit"), over.detail.get("value"), over.attempts) == (
        "refused", "DOCUMENT_SIZE", limit, limit + 1, 0)
    assert await everything(client, db.root, KEY) == before and writes_begun(asked) == 0
    stored, version, _, _ = await written_at_the_line(db, db.ask("change", ops=ops), by, client, store, clock)
    assert P.document_size(version, stored[version]) == limit and writes_begun(asked) == 1
    if by not in (OWNER, OTHER):  # past the machines' line, a person goes on (decision C): one byte past it, written
        db, ops = _filled_as_the_store_plans(limit + 1, OWNER)
        client, store, clock, _ = await store_at_the_line(db)
        stored, version, _, _ = await written_at_the_line(db, db.ask("change", ops=ops), OWNER, client, store, clock)
        assert P.document_size(version, stored[version]) == limit + 1
    print(f"\n[emulator] {by}: a version of exactly {limit:,} bytes written through the Store; one byte more refused")


def _filled_as_the_store_plans(limit, by):
    """The planner tests' ``filled_to``, planned as the Store plans: with the Store's own planner inputs and a server time
    of its form (to the microsecond), so that the pending version is exactly ``limit`` bytes as the Store writes it. (The
    planner tests' clock writes shorter times.)"""
    db = sized(limit // P.KB - 8)
    wide = replace(P.LIMITS, document=10 * P.MB, document_machine=10 * P.MB)
    fill = [suggest("behaviour.speech[+]", f"{i:02d}" + "x" * 998) for i in range(8)]
    at = S.server_time(Clock())

    def after(k, n, m):
        ops = [*fill[:k], suggest("behaviour.personality[+]", "y" * n), suggest("behaviour.personality[+]", "z" * m)]
        given = {**S.planner_inputs(root=db.root, by=by, at=at, stored=db.read(KEY), repeat=None), "limits": wide}
        writes = P.plan(S.intake(raw(db.ask("change", ops=ops))), **given)["writes"]
        return ops, next(P.document_size(w["path"], w["data"]) for w in writes if "/versions/" in w["path"])

    gaps = [limit - after(k, 1, 1)[1] for k in range(8)]
    k = next(i for i, gap in enumerate(gaps) if 0 <= gap <= 1900)
    ops, size = after(k, 1 + gaps[k] // 2, 1 + gaps[k] - gaps[k] // 2)
    assert size == limit
    return db, ops


def _at_the_fields_line(people):
    """A record and a change that makes its pending version exactly a writer's fields line (as the planner counts it):
    machines 16,000 (the planner test's own construction), people 18,000 (22 facts and a display name; no quotes, as the
    Store takes none); and one fact more."""
    fact = lambda n: suggest("behaviour.speech[+]", f"{n}")  # noqa: E731
    if people:
        db = Db().put(Grown(spread(1800, 10)).history)
        return db, [*map(fact, range(22)), op("name", display={"ko": "나린", "en": "Narin"})], fact(99)
    db = Db().put(Grown(spread(1590, 10)).edit(*(add_state(f"st_x{i}") for i in range(8)), by=MODEL).history)
    return db, list(map(fact, range(23))), fact(99)


@pytest.mark.asyncio
@pytest.mark.parametrize(("line", "by"), [(16_000, MODEL), (16_000, SCRIPT), (16_000, READ), (18_000, OWNER), (18_000, OTHER)])
async def test_a_version_is_written_through_the_store_up_to_its_writers_fields_line_and_not_one_field_beyond(line, by):
    """Decision C, through the Store, per writer: machines stop at 16,000 fields, people at 18,000. The change that makes
    the pending version exactly its writer's line is written (the version stored holds that many fields, equal in kind to
    the plan); one fact more is refused LEAVES before any transaction that writes. Past the machines' line a person goes
    on; at the people's line a machine is refused at its own."""
    db, ops, one_more = _at_the_fields_line(people=line == 18_000)
    client, store, clock, asked = await store_at_the_line(db)
    before = await everything(client, db.root, KEY)
    over = await store.submit(raw(db.ask("change", ops=[*ops, one_more])), root=db.root, by=by)
    assert (over.outcome, over.code, over.detail.get("limit"), over.detail.get("value"), over.attempts) == ("refused", "LEAVES", line, line + 9, 0)
    assert await everything(client, db.root, KEY) == before and writes_begun(asked) == 0
    if line == 18_000:  # a machine at the people's line: refused at its own (it may send the facts, not the name)
        machine = await store.submit(raw(db.ask("change", ops=ops[:-1])), root=db.root, by=MODEL)
        assert (machine.outcome, machine.code, machine.detail.get("limit"), machine.attempts) == ("refused", "LEAVES", 16_000, 0)
    stored, version, _, _ = await written_at_the_line(db, db.ask("change", ops=ops), by, client, store, clock)
    assert P.leaves(stored[version]) == line and writes_begun(asked) == 1
    if line == 16_000:  # past the machines' line, a person goes on (decision C)
        client, store, clock, _ = await store_at_the_line(db)
        stored, version, _, _ = await written_at_the_line(db, db.ask("change", ops=[*ops, one_more]), OWNER, client, store, clock)
        assert P.leaves(stored[version]) == line + 9
    print(f"\n[emulator] {by}: a version of exactly {line:,} fields written through the Store; one fact more refused")


@pytest.mark.asyncio
@pytest.mark.parametrize("people", [False, True], ids=["machines at 900", "people at 1,000"])
async def test_the_entries_lines_through_the_store_machines_at_900_people_at_1000(people):
    """Decision C, through the Store: a machine writes the 900th entry and every machine is refused the 901st; a person
    writes past it, up to the 1,000th, and is refused the 1,001st. Each refusal begins no transaction that writes."""
    grown = Grown(person())
    grown.edit(state("shared.eyes", "갈색", "갈색 머리"), by=MODEL).approve()
    grown.edit(state("shared.eyes", "검은색", "검은 머리", "ep2"), suggest("shared.skin", "흰"), by=MODEL).rename(995 if people else 895)
    db = Db().put(grown.history)
    line = 1000 if people else 900
    assert db.history()["head"]["decisions"] == line - 1
    client, store, clock, asked = await store_at_the_line(db)
    first = OWNER if people else SCRIPT
    _, _, written, now = await written_at_the_line(db, db.ask("change", ops=[suggest("shared.build", "큰 키")]), first, client, store,
                                                   clock)
    assert written.answer["decisions"] == line  # the last entry this writer may write
    for by in (*MACHINES, *((OTHER, OWNER) if people else ())):  # asked of the record as it is now: refused at the line
        result = await store.submit(raw(now.ask("change", ops=[suggest("shared.outfit", "x")])), root=db.root, by=by)
        refused_at = 900 if by in MACHINES else 1000
        assert (result.outcome, result.code, result.detail, result.attempts) == (
            "refused", "ENTRIES", {"limit": refused_at, "value": line + 1}, 0), by
    assert writes_begun(asked) == 1
    if not people:  # past the machines' line a person goes on
        accepted = await store.submit(raw(now.ask("change", ops=[op("accept", where="shared.skin")])), root=db.root, by=OTHER)
        assert (accepted.outcome, accepted.answer["decisions"], accepted.attempts) == ("written", 901, 1)


def _decision_a_records():
    """Records where the owner's settling would pass a decided line (decision A's tests at the decided values): the
    people's 1,000 entries, the 700 KB document, the 60,000 of replay work (provisional, decision B); and the change that
    settles there."""
    grown = Grown(person())
    grown.edit(state("shared.eyes", "갈색", "갈색 머리"), by=MODEL).approve()
    grown.edit(state("shared.eyes", "검은색", "검은 머리", "ep2"), suggest("shared.skin", "흰"), by=MODEL).rename(996)
    entries = Db().put(grown.history)
    document = decidable(699)
    document.do("approve", named=["record"])
    document.change(state("shared.eyes", "푸른색", "얼굴", "ep2"), by=MODEL, limits=replace(P.LIMITS, document_machine=10 * P.MB))
    long_ = [op("choose", where="shared.eyes", reason=words(1000)),
             op("override", where="shared.eyes", text={"ko": words(1000), "en": words(1000)}, reason=words(1000))]
    grown = Grown(spread(240, 10))
    grown.edit(state("shared.eyes", "갈색", "갈색 머리"), by=MODEL).approve().rename(244)
    grown.edit(state("shared.eyes", "검은색", "검은 머리", "ep2"), by=MODEL)
    work = Db().put(grown.history)
    return {"ENTRIES": (entries, CHOOSE, 1000), "DOCUMENT_SIZE": (document, long_, 716_800), "WORK": (work, CHOOSE_AND_OVERRIDE, 60_000)}


@pytest.mark.asyncio
@pytest.mark.parametrize("line", ["ENTRIES", "DOCUMENT_SIZE", "WORK"])
async def test_decision_a_through_the_store_is_the_allowlisted_owners_alone(line):
    """Decision A through the store (phase 5): the allowlisted owner's settle past each decided line is written, with its
    SETTLED_BEYOND note, as the planner told the owner plans it. A person not on the allowlist is refused before anything
    is read (before phase 5, when the store told the planner no owner, the owner's settle was refused at the line)."""
    db, ops, limit = _decision_a_records()[line]
    request = db.ask("change", ops=ops)
    trusted = db.plan(request, by=OWNER, owner_id=OWNER_ID)
    assert [(n["code"], n["rule"]) for n in trusted["notes"] if n["code"] == "SETTLED_BEYOND"] == [("SETTLED_BEYOND", line)]
    client, store, clock, asked = await store_at_the_line(db)
    before = await everything(client, db.root, KEY)
    refused = await store.submit(raw(request), root=db.root, by="owner:u9")
    assert (refused.outcome, refused.code, refused.attempts) == ("refused", "NOT_APPROVER", 0)
    assert await everything(client, db.root, KEY) == before and writes_begun(asked) == 0
    result = await store.submit(raw(request), root=db.root, by=OWNER)
    assert (result.outcome, result.attempts) == ("written", 1)
    assert [(n["code"], n["rule"]) for n in result.notes if n["code"] == "SETTLED_BEYOND"] == [("SETTLED_BEYOND", line)]
    read = await store.read_record(db.root, KEY, replay=True)
    assert read.history_errors == []
    print(f"\n[emulator] decision A at {line} {limit:,}: the allowlisted owner's settle written through the Store")


@pytest.mark.asyncio
async def test_decision_a_inside_the_lines_a_settle_through_the_store_is_an_ordinary_change():
    """Inside the lines the owner's settle through the Store is an ordinary change: written, with no SETTLED_BEYOND note."""
    db = conflicted(root=PROJECT)
    client, store, clock, asked = await store_at_the_line(db)
    _, _, result, now = await written_at_the_line(db, db.ask("change", ops=CHOOSE), OWNER, client, store, clock)
    assert "SETTLED_BEYOND" not in [n["code"] for n in result.notes] and writes_begun(asked) == 1
    assert not facts.open_conflicts(versions.facts_of(now.content())["shared.eyes"])  # settled, as an ordinary change


FIELDS_MACHINE_PROCESS = r"""
import asyncio, json, os, sys, traceback, uuid
from google.auth.credentials import AnonymousCredentials
from google.cloud import firestore
from app.services import rc3_step3_store as S
from tests.test_rc3_step3_store_plan import KEY, MODEL, READ, SCRIPT, PROJECT, suggest
project, n, stop, ready = sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4]
mine = []

async def main():
    store = S.Rc3Step3Store(firestore.AsyncClient(project=project, credentials=AnonymousCredentials()))
    while not os.path.exists(stop) or len(mine) < 2 or mine[-1][1] == "STALE":
        try:
            snap = await store.snapshot(PROJECT, KEY)
            current = snap.stored["head"]["doc"]["decisions"]
            body = json.dumps({"requestId": f"request_f{n:02d}_{uuid.uuid4().hex[:6]}", "kind": "change", "recordKey": KEY,
                               "reason": "why", "decisions": current, "ops": [suggest("behaviour.speech[+]", f"m{n}")]}).encode()
            r = await store.submit(body, root=PROJECT, by=(MODEL, SCRIPT, READ)[n % 3])
            mine.append([current, r.code, r.outcome, r.detail.get("limit"), r.attempts])
        except Exception as exc:  # never a silent death: named, with its trace kept for the test to show
            mine.append([None, "error:" + type(exc).__name__, "error", None, None])
            traceback.print_exc()
        if len(mine) == 1:
            open(ready, "w").close()  # this machine is asking: the person may begin

try:
    asyncio.run(main())
finally:
    print(json.dumps(mine), flush=True)
"""


@pytest.mark.asyncio
@pytest.mark.parametrize("machines", [6, 12])
async def test_case_24_a_person_is_written_while_machine_processes_at_their_fields_line_keep_asking(machines, tmp_path, monkeypatch):
    """Decision 7, case 24, the fields half (the entries half is in step 2.4): a version at the machines' 16,000 fields;
    machines, each in a process of its own (started by posix_spawn, as the entries half's process test), keep sending one
    fact more. Each request is refused with no write transaction begun: LEAVES at its line, or STALE only when it was read
    before the person's change, after which that machine reads again and is refused LEAVES. The person's change is written
    beside them at the first attempt. Every machine asks at least twice, and every request is recorded and judged.

    Step 2.5 finding S25-2: the same test with the machines as coroutines in this test's own process failed once in three
    seeds at 12 machines. Each plans a 16,000-field record on the one event loop, and a machine's read could not get the
    loop within CALL_S (StoreTimeout). That is planning on the event loop (case 19, step 2.6), not case 24's claim."""
    import subprocess
    import sys
    from pathlib import Path

    db, ops, _ = _at_the_fields_line(people=False)
    db.commit(db.plan(db.ask("change", ops=ops), by=READ))  # a machine filled the version to its 16,000
    client, store, clock, asked = await store_at_the_line(db)
    base = db.history()["head"]["decisions"]
    stop, ready = tmp_path / "stop", [tmp_path / f"ready-{n}" for n in range(machines)]
    backend = Path(__file__).resolve().parents[1]
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "FIRESTORE_EMULATOR_HOST": HOST, "PYTHONPATH": str(backend)}

    def no_fork(*args, **kwargs):
        raise AssertionError("a machine process was about to be forked from this test's process (re-review N9)")

    monkeypatch.setattr(subprocess, "_fork_exec", no_fork)  # subprocess takes posix_spawn: no cwd, close_fds=False
    procs = [subprocess.Popen([sys.executable, "-c", FIELDS_MACHINE_PROCESS, client.project, str(n), str(stop), str(ready[n])],
                              env=env, close_fds=False, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
             for n in range(machines)]
    person, waited, took = None, time.monotonic(), None
    try:
        while not all(r.exists() for r in ready) and time.monotonic() - waited < 120 and all(p.poll() is None for p in procs):
            await asyncio.sleep(0.1)
        asking = [r.exists() for r in ready]
        if all(asking):
            await asyncio.sleep(1)  # every machine at it
            started = time.monotonic()
            person = await store.submit(raw(request_of(base, 99, [design("shared.face", "둥근 얼굴")])), root=PROJECT, by=OWNER)
            took = time.monotonic() - started
    finally:
        stop.touch()
        outputs = [p.communicate(timeout=300) for p in procs]
    each = []
    for n, (out, err) in enumerate(outputs):
        lines = out.strip().splitlines()
        mine = json.loads(lines[-1]) if lines else None
        each.append({"machine": n, "exit": procs[n].returncode, "requests": mine,
                     "stderr": err[-400:] if mine is None or any(r[2] == "error" for r in mine) else ""})
    requests = [r for m in each for r in (m["requests"] or [])]
    print(f"\n[emulator] {machines} machine processes at their 16,000 fields sent {len(requests)} requests "
          f"({sum(r[1] == 'STALE' for r in requests)} STALE), per machine {[len(m['requests'] or []) for m in each]}; the person's "
          f"change: {person and person.outcome} in {took and round(took, 3)}s after {person and person.attempts} write attempt(s)")
    assert all(m["requests"] is not None for m in each), [m for m in each if m["requests"] is None]  # none ended unseen
    assert all(asking), ("not every machine process was asking", [m for m, a in zip(each, asking, strict=True) if not a])
    assert (person.outcome, person.attempts) == ("written", 1), (person, each)
    for m in each:
        mine = m["requests"]
        assert len(mine) >= 2, m  # every machine kept asking
        for i, (current, code, outcome, limit, attempts) in enumerate(mine):
            assert (outcome, attempts) == ("refused", 0), m  # refused before any transaction that writes
            if code == "STALE":  # only a request read before the person's change, then read again and refused at the line
                assert current == base and i + 1 < len(mine) and mine[i + 1][:2] == [base + 1, "LEAVES"], m
            else:
                assert (code, limit) == ("LEAVES", 16_000) and current in (base, base + 1), m
    assert writes_begun(asked) == 1  # in this process, the person's; each machine's attempts are 0 above
    _, history = await whole(client)
    assert history["head"]["decisions"] == base + 1


# --- step 2.6: planning off the event loop (case 19) ------------------------------------------------------------------


@pytest.mark.slow
@pytest.mark.asyncio
@pytest.mark.parametrize("machines", [6, 12])
async def test_case_19_machines_in_this_process_at_their_fields_line_read_and_are_answered_with_the_loop_free(machines):
    """Step 2.6, the shape of step 2.5's finding S25-2: machines as coroutines of this test's one process, each reading a
    version at their 16,000 fields on its own and then sending one fact more, twice. With planning in the store's planning
    threads, every read is answered within CALL_S (in step 2.5, planned on the loop, a read waited past it: StoreTimeout),
    every request is refused LEAVES at 16,000 with no transaction that writes, and a coroutine that asks to wake every 5 ms
    keeps waking. The record is as it was. This Mac's numbers, not representative."""
    db, ops, _ = _at_the_fields_line(people=False)
    db.commit(db.plan(db.ask("change", ops=ops), by=READ))  # a machine filled the version to its 16,000
    client, _, _, asked = await store_at_the_line(db)
    base = db.history()["head"]["decisions"]
    before = await everything(client, PROJECT, KEY)
    loop, late, done = asyncio.get_running_loop(), [], []

    async def beat():
        while not done:
            started = loop.time()
            await asyncio.sleep(0.005)
            late.append(loop.time() - started - 0.005)

    async def machine(n):
        store, mine = S.Rc3Step3Store(client), []
        for _ in range(2):
            snap = await store.snapshot(PROJECT, KEY)  # the machine's own read: bounded by CALL_S
            current = snap.stored["head"]["doc"]["decisions"]
            result = await store.submit(raw(request_of(current, n, [suggest("behaviour.speech[+]", f"m{n}")])), root=PROJECT,
                                        by=MACHINES[n % 3])
            mine.append((current, result.outcome, result.code, result.detail.get("limit"), result.attempts))
        return mine

    beating = asyncio.create_task(beat())
    started = time.monotonic()
    try:
        each = await asyncio.gather(*(machine(n) for n in range(machines)), return_exceptions=True)
    finally:
        took = time.monotonic() - started
        done.append(True)
        await beating
    print(f"\n[emulator] case 19: {machines} machines in this process at their 16,000 fields, 2 reads and 2 requests each, in "
          f"{took:.1f} s; latest wake-up of the loop {max(late) * 1000:.0f} ms (this Mac: not representative)")
    assert not [e for e in each if isinstance(e, BaseException)], each  # no StoreTimeout, nothing raised
    assert all(r == (base, "refused", "LEAVES", 16_000, 0) for mine in each for r in mine), each
    assert writes_begun(asked) == 0 and await everything(client, PROJECT, KEY) == before
    assert max(late) < S.CALL_S / 4  # the loop was never held for anything near a read's time


# --- phase 3 (A-06): an episode's links through the store ---------------------------------------------------------

LINK_REF = "k1:" + "ab" * 32


def link_body(kind, n, glossary, **more):
    from tests.fixtures.rc3_step3_links import qa_s1_runs as qa

    return {"requestId": f"{kind}_{n:06d}", "kind": kind, "reason": "the test's", "run": qa.run(glossary), **more}


async def record_keys(client):
    return sorted([d.id async for d in client.collection("projects/p1/rc3Characters").list_documents()] +
                  [d.id async for d in client.collection("projects/p1/rc3Items").list_documents()])


async def episode_now(client):
    from app.core import rc3_step3_link_plan as L

    links = [(d.id, d.to_dict()) for d in await client.collection("projects/p1/rc3Links").get()]
    return L.episode_of(PROJECT, links, (await client.document(L.guard_path(PROJECT)).get()).to_dict())


async def resolved_twice(client):
    from app.core import rc3_step3_resolver as resolver
    from tests.fixtures.rc3_step3_links import qa_s1_runs as qa

    store = S.Rc3Step3Store(client, sleep=no_wait)
    first = await store.submit_links(link_body("resolve", 1, qa.RUN_1), root=PROJECT, by=resolver.RESOLVER)
    second = await store.submit_links(link_body("resolve", 2, qa.RUN_2), root=PROJECT, by=resolver.RESOLVER)
    return store, first, second


@pytest.mark.asyncio
async def test_a1_the_second_run_on_the_first_through_the_store():
    """M1 criterion A1 on QA-S1 (hand-written runs): one set of records, the new IDs attached in the links, and a question
    only where name and age do not match (태오). The owner's answer is logged; the next run asks nothing more."""
    from app.core import rc3_step3_link_plan as L
    from tests.fixtures.rc3_step3_links import qa_s1_runs as qa

    client = make_client()
    store, first, second = await resolved_twice(client)
    assert (first.outcome, first.answer) == ("written", {"kind": "resolve", "held": 0, "attached": 0, "new": 4,
                                                         "questions": 0, "links": 4, "places": {"held": 0, "attached": 0, "new": 0, "questions": 0}})
    keys = await record_keys(client)
    assert len(keys) == 4
    assert (second.outcome, second.answer) == ("written", {"kind": "resolve", "held": 1, "attached": 2, "new": 0,
                                                           "questions": 1, "links": 2, "places": {"held": 0, "attached": 0, "new": 0, "questions": 0}})
    assert await record_keys(client) == keys  # one set of records
    episode = await episode_now(client)
    assert {"C_HAYUN", "C_YUN", "I_NECKLACE", "I_PENDANT", "C_MIRA", "C_DOGYEOM"} == set(episode.ids)
    assert episode.ids["C_YUN"] == episode.ids["C_HAYUN"] and episode.ids["I_PENDANT"] == episode.ids["I_NECKLACE"]
    report = await store.questions(PROJECT, qa.run(qa.RUN_2))
    assert [q["name"] for q in report["questions"]] == ["태오"]
    answered = await store.submit_links(link_body("answer", 3, qa.RUN_2, questionIds=["C_TAEO"], reply={"answer": "new"}),
                                        root=PROJECT, by=OWNER, session_ref=LINK_REF)
    assert (answered.outcome, answered.answer) == ("written", {"kind": "answer", "answered": 1, "records": 1, "states": 0,
                                                               "links": 1})
    assert len(await record_keys(client)) == 5
    assert (await store.questions(PROJECT, qa.run(qa.RUN_2)))["questions"] == []
    log = (await client.document(L.answers_path(PROJECT, 1)).get()).to_dict()
    assert log["meta"] == {"rules": P.RULES, "identity": "unverified", "session": LINK_REF}
    assert [e["id"] for e in log["doc"]["entries"]] == ["C_TAEO"]
    episode = await episode_now(client)
    assert (episode.answers, episode.history) == (1, 7)
    # done once: the same requests again get their stored answers; another body under one of their IDs is refused
    again = await store.submit_links(link_body("resolve", 2, qa.RUN_2), root=PROJECT, by="script:resolver")
    assert (again.outcome, again.answer) == ("repeat", second.answer)
    other = await store.submit_links(link_body("resolve", 2, qa.RUN_1), root=PROJECT, by="script:resolver")
    assert (other.outcome, other.code) == ("refused", "REQUEST_MISMATCH")
    for key in await record_keys(client):
        read = await store.read_record(PROJECT, key, replay=True)
        assert (read.stored_errors, read.seal_errors, read.history_errors) == ([], [], []), key


@pytest.mark.asyncio
@pytest.mark.parametrize("answers", [2, 6])
async def test_a6_answers_at_once_that_would_give_one_id_to_two_records_leave_one(answers):
    """M1 criterion A6 under simultaneous saves: several answers about 태오's ID at once, each naming another record (or a
    new one). They meet at the guard: exactly one is written; each other is planned again, finds the question gone and
    is refused. No ID is held by two records."""
    from app.core import rc3_step3_records as records
    from tests.fixtures.rc3_step3_links import qa_s1_runs as qa

    client = make_client()
    await resolved_twice(client)
    store = S.Rc3Step3Store(client)  # several writers at once: the store's own random waits part them (batch gate 14)
    episode = await episode_now(client)
    people = sorted({k for i, k in episode.ids.items() if i.startswith("C_")})
    replies = [{"answer": "new"}] + [{"answer": "same", "recordKey": key, "states": {"C_TAEO": None}} for key in people]
    bodies = [link_body("answer", 10 + n, qa.RUN_2, questionIds=["C_TAEO"], reply=replies[n % len(replies)])
              for n in range(answers)]
    results = await asyncio.gather(*(store.submit_links(b, root=PROJECT, by=OWNER, session_ref=LINK_REF) for b in bodies))
    outcomes = sorted((r.outcome, r.code) for r in results)
    assert outcomes.count(("written", None)) == 1, outcomes
    assert all(r.outcome == "written" or (r.outcome, r.code) == ("refused", "QUESTION_GONE") for r in results), outcomes
    episode = await episode_now(client)  # episode_of refuses an ID held twice: reading it is the check
    assert "C_TAEO" in episode.ids and records.id_conflicts(list(episode.links.values())) == []
    assert episode.answers == 1


@pytest.mark.asyncio
async def test_only_an_approver_answers_and_a_person_not_on_the_list_resolves_nothing():
    from tests.fixtures.rc3_step3_links import qa_s1_runs as qa

    client = make_client()
    store, _, _ = await resolved_twice(client)
    body = link_body("answer", 20, qa.RUN_2, questionIds=["C_TAEO"], reply={"answer": "new"})
    for by, ref, code in ((MODEL, LINK_REF, "NOT_APPROVER"), ("owner:u9", LINK_REF, "NOT_APPROVER"), (OWNER, None, "SESSION_REF")):
        result = await store.submit_links(body, root=PROJECT, by=by, session_ref=ref)
        assert (result.outcome, result.code, result.attempts) == ("refused", code, 0), by
    result = await store.submit_links(link_body("resolve", 21, qa.RUN_2), root=PROJECT, by="owner:u9")
    assert (result.outcome, result.code) == ("refused", "NOT_APPROVER")
    result = await store.submit_links(link_body("resolve", 22, qa.RUN_2), root=SERIES, by="script:resolver")
    assert (result.outcome, result.code) == ("refused", "SERIES_GATE_CLOSED")

"""Step 3 M0 (S3-005, fix pass 5): an identity record save is checked and written in ONE transaction.

Run against the in-memory Firestore of ``tests/rc4_ledger_firestore.py`` through the real
``Rc3RunService.save_identity_record`` and the fake's stand-in for ``firestore.async_transactional`` (each attempt runs
afresh; ``Aborted`` at commit is retried, as the SDK retries it). The fake is deliberately no stronger than Firestore's
documented guarantees: by default it does not notice a new document matching a query a transaction read, nor a
document created after a transaction read it as missing. Each concurrency test runs with those defaults AND with both
switched on, so the result does not depend on them. What only a real Firestore can show (lock waits, the server's own
contention handling) is not established here.

Every interleaving is forced, not left to chance: ``between`` runs another save after an attempt's reads and before its
commit, or holds every first attempt until all of them have read.
"""

from __future__ import annotations

import asyncio
import random
from types import SimpleNamespace

import grpc
import pytest
from google.api_core.exceptions import (
    Aborted,
    AlreadyExists,
    DeadlineExceeded,
    InvalidArgument,
    PermissionDenied,
    ServiceUnavailable,
)

from app.core import rc3_identity as identity
from app.services import firestore as fs
from tests import rc4_ledger_firestore as fake

P = "p"
EDITOR = {"id": "u1", "name": "PD"}
IDS = ("C_A", "C_B", "C_C", "C_D", "C_E")
KNOWN = set(IDS)
RECORDS = ("projects", P, "rc3Identity")
OPTIONS = ({}, {"phantom_protection": True, "missing_reads_conflict": True})
WAIT_S = fs.IDENTITY_SAVE_WAIT_S  # as shipped; ``make`` turns the waits off


def make(monkeypatch, **options):
    db = fake.FakeLedgerFirestore(**options)
    service = fs.Rc3RunService.__new__(fs.Rc3RunService)
    service.db = db
    monkeypatch.setattr(fs, "get_db", lambda: (_ for _ in ()).throw(AssertionError("a real client was asked for")))
    monkeypatch.setattr(fs.firestore, "async_transactional", fake.async_transactional(db))
    monkeypatch.setattr(fs, "IDENTITY_SAVE_WAIT_S", 0.0)  # the waits have tests of their own below
    return db, service


def record(base, age=""):
    return {"inheritsFrom": base, "ageNote": age, "constraints": []}


async def save(service, entity, base, known=KNOWN, **kw):
    return await service.save_identity_record(P, entity, record(base, kw.pop("age", "")), known, EDITOR, **kw)


def links(db) -> dict[str, str | None]:
    return {parts[-1]: data.get("inheritsFrom") for parts, data in db.docs.items() if parts[:3] == RECORDS}


def has_loop(found: dict[str, str | None]) -> bool:
    graph = {k: {"inheritsFrom": v} for k, v in found.items()}
    return any(identity.leads_to(base, entity, graph) for entity, base in found.items() if base)


def hold_first_attempts(db, n):
    """Every one of the next ``n`` first attempts waits after its reads until all ``n`` have read; retries pass."""
    first, arrived, ready = db.attempts, [0], asyncio.Event()

    async def hook(attempt):
        if first <= attempt < first + n:
            arrived[0] += 1
            if arrived[0] == n:
                ready.set()
            await ready.wait()

    db.between = hook


@pytest.mark.asyncio
async def test_control_a_read_then_write_without_a_transaction_stores_a_loop(monkeypatch):
    """The fix pass 4 order of steps (read the links, check, then write), under the interleaving below: both checks
    pass and both writes land, so the two cards loop. The tests after this one must never end like this."""
    db, _ = make(monkeypatch)
    col = db.collection("projects").document(P).collection("rc3Identity")
    read = {s.id: s.to_dict() for s in await col.get()}
    first = identity.clean_record(record("C_B"), "C_A", KNOWN, read)
    second = identity.clean_record(record("C_A"), "C_B", KNOWN, read)
    assert first[1] == [] and second[1] == []
    await col.document("C_A").set(first[0])
    await col.document("C_B").set(second[0])
    assert has_loop(links(db))


@pytest.mark.asyncio
async def test_a_save_that_lands_between_the_reads_and_the_commit_is_seen_and_the_loop_refused(monkeypatch):
    """Child → Adult and Adult → Child at once, on a project with no saves yet (the guard does not exist) and on one
    that has saved before (it does): one link is stored, the other save is checked again and refused."""
    for options in OPTIONS:
        for seeded in (False, True):
            db, service = make(monkeypatch, **options)
            if seeded:
                db.put(f"projects/{P}/rc3IdentityLinks/guard", {"saves": 1})
                db.put(f"projects/{P}/rc3Identity/C_E", {"inheritsFrom": None, "version": 1})
            outcome = {}

            async def other(attempt):
                outcome["other"] = await save(service, "C_B", "C_A")

            db.once(other)
            stored, errors = await save(service, "C_A", "C_B")
            assert outcome["other"][1] == [], (options, seeded)
            assert (stored, errors) == (None, ["INHERITS_FROM_LOOP"]), (options, seeded)
            assert links(db) == ({"C_B": "C_A", "C_E": None} if seeded else {"C_B": "C_A"}), (options, seeded)
            assert not has_loop(links(db))
            # The refused save was decided on the other one's link: it was run again, not decided on its first read.
            assert db.attempts >= 3


@pytest.mark.asyncio
async def test_three_saves_that_would_close_a_circle_together_never_all_commit(monkeypatch):
    for options in OPTIONS:
        db, service = make(monkeypatch, **options)
        hold_first_attempts(db, 3)
        results = await asyncio.gather(save(service, "C_A", "C_B"), save(service, "C_B", "C_C"), save(service, "C_C", "C_A"))
        accepted = [r for r in results if r[1] == []]
        refused = [r for r in results if r[1] != []]
        assert len(accepted) == 2 and [r[1] for r in refused] == [["INHERITS_FROM_LOOP"]], options
        assert not has_loop(links(db)), options


@pytest.mark.asyncio
async def test_many_rounds_of_overlapping_saves_never_leave_a_new_loop(monkeypatch):
    """Seeded rounds of two to four saves that all read before any commits; after every round the stored links hold
    no loop, every refusal is a named check, and every accepted save is counted on the guard."""
    for options in OPTIONS:
        rng = random.Random(20261122)
        db, service = make(monkeypatch, **options)
        accepted = 0
        for _ in range(60):
            batch = [(rng.choice(IDS), rng.choice((*IDS, None))) for _ in range(rng.randint(2, 4))]
            hold_first_attempts(db, len(batch))
            results = await asyncio.gather(*(save(service, entity, base) for entity, base in batch))
            db.between = None
            for (stored, errors) in results:
                assert set(errors) <= {"INHERITS_FROM_LOOP", "INHERITS_FROM_UNKNOWN"}, (options, batch, errors)
                accepted += stored is not None
            assert not has_loop(links(db)), (options, batch, links(db))
        assert db.get(f"projects/{P}/rc3IdentityLinks/guard")["saves"] == accepted


@pytest.mark.asyncio
async def test_a_form_older_than_the_stored_record_writes_nothing(monkeypatch):
    """Two edits of one card from forms that both started at version 1: the first is stored, the second is refused
    (RECORD_CHANGED) and the first one's values stay. Without a base version both are stored in order, and neither
    decision is lost from the trail."""
    db, service = make(monkeypatch)
    await save(service, "C_A", "C_B", age="adult")
    outcome = {}

    async def other(attempt):
        outcome["other"] = await save(service, "C_A", "C_B", age="from tab 2", base_version=1)

    db.once(other)
    assert await save(service, "C_A", "C_B", age="from tab 1", base_version=1) == (None, ["RECORD_CHANGED"])
    assert outcome["other"][1] == []
    assert db.get(f"projects/{P}/rc3Identity/C_A")["ageNote"] == "from tab 2"
    assert db.get(f"projects/{P}/rc3Identity/C_A")["version"] == 2

    async def third(attempt):
        await save(service, "C_A", "C_B", age="third")

    db.once(third)
    await save(service, "C_A", "C_B", age="fourth")
    stored = db.get(f"projects/{P}/rc3Identity/C_A")
    assert (stored["ageNote"], stored["version"]) == ("fourth", 4)
    assert [d["record"]["ageNote"] for d in stored["decisions"]] == ["adult", "from tab 2", "third", "fourth"]


@pytest.mark.asyncio
async def test_stored_records_are_never_rewritten_to_repair_them(monkeypatch):
    """Links stored as a loop before M0 (C_A ↔ C_B): an edit that keeps C_A's link is stored with the link as it was;
    nothing touches C_B; changing the link is checked; None removes it."""
    db, service = make(monkeypatch)
    db.put(f"projects/{P}/rc3Identity/C_A", {"inheritsFrom": "C_B", "ageNote": "", "constraints": [], "version": 3})
    db.put(f"projects/{P}/rc3Identity/C_B", {"inheritsFrom": "C_A", "ageNote": "", "constraints": [], "version": 2})
    b_before = db.get(f"projects/{P}/rc3Identity/C_B")
    stored, errors = await save(service, "C_A", "C_B", age="aged 30", base_version=3)
    assert errors == [] and stored["inheritsFrom"] == "C_B" and stored["ageNote"] == "aged 30" and stored["version"] == 4
    assert db.get(f"projects/{P}/rc3Identity/C_B") == b_before
    # Linking another card to a card of the loop adds no loop of its own: allowed.
    assert (await save(service, "C_C", "C_A"))[1] == []
    # A CHANGED link is checked on everything stored: C_B → C_C would close C_B → C_C → C_A → C_B. Refused; C_B as was.
    assert await save(service, "C_B", "C_C", base_version=2) == (None, ["INHERITS_FROM_LOOP"])
    assert db.get(f"projects/{P}/rc3Identity/C_B") == b_before
    stored, errors = await save(service, "C_A", None)
    assert errors == [] and links(db)["C_A"] is None


@pytest.mark.asyncio
async def test_a_saved_base_with_no_sheet_is_kept_while_other_fields_are_saved(monkeypatch):
    db, service = make(monkeypatch)
    db.put(f"projects/{P}/rc3Identity/C_A", {"inheritsFrom": "C_B", "ageNote": "", "constraints": [], "version": 1})
    no_b = KNOWN - {"C_B"}
    stored, errors = await service.save_identity_record(
        P, "C_A", {"inheritsFrom": "C_B", "ageNote": "", "constraints": [{"kind": "face_hidden"}]}, no_b, EDITOR, 1)
    assert errors == [] and stored["inheritsFrom"] == "C_B" and stored["constraints"] == [{"kind": "face_hidden"}]
    # A NEW link to a base with no sheet is refused, on a card with or without a record; nothing is written.
    assert await save(service, "C_D", "C_B", known=no_b) == (None, ["INHERITS_FROM_UNKNOWN"])
    assert await save(service, "C_A", "C_X", known=no_b, base_version=2) == (None, ["INHERITS_FROM_UNKNOWN"])
    assert links(db) == {"C_A": "C_B"}
    # Changing to another base with a sheet, and removing the link, both work.
    assert (await save(service, "C_A", "C_C", known=no_b, base_version=2))[1] == []
    assert (await save(service, "C_A", None, known=no_b, base_version=3))[1] == []
    assert links(db) == {"C_A": None}


def test_plan_save_decides_from_what_it_is_given():
    records = {"C_A": {"inheritsFrom": "C_B", "version": 2, "decisions": [{"version": v} for v in range(1, 21)]}}
    stored, errors = identity.plan_save(record("C_B", " 30 "), "C_A", KNOWN, records, EDITOR, 2)
    assert errors == [] and stored["version"] == 3 and stored["ageNote"] == "30"
    assert len(stored["decisions"]) == identity.MAX_DECISIONS and stored["decisions"][-1]["version"] == 3
    assert identity.plan_save(record("C_B"), "C_A", KNOWN, records, EDITOR, 1) == (None, ["RECORD_CHANGED"])
    assert identity.plan_save(record("C_X"), "C_N", KNOWN, records, EDITOR, 0)[1] == ["INHERITS_FROM_UNKNOWN"]
    assert identity.plan_save(record("C_A"), "C_B", KNOWN, records, EDITOR, 0)[1] == ["INHERITS_FROM_LOOP"]


# --- O-14 (2026-11-25): saves that keep colliding ---------------------------------------------------


class Clock:
    """The save's clock and its waits. A wait really asked of ``asyncio.sleep`` moves the clock and is recorded with the
    reads made so far and the limit its random time was drawn from; nothing really waits."""

    def __init__(self, monkeypatch, db, draw=lambda limit: limit, then=None):
        self.now = 100.0
        self.limits: list[float] = []
        self.slept: list[float] = []
        self.reads: list[int] = []

        def uniform(low, high):
            assert low == 0
            self.limits.append(high)
            return draw(high)

        async def sleep(seconds):
            self.slept.append(seconds)
            self.reads.append(db.reads)
            self.now += seconds
            if then is not None:
                await then()

        loop = SimpleNamespace(time=lambda: self.now)
        monkeypatch.setattr(fs, "random", SimpleNamespace(uniform=uniform))
        monkeypatch.setattr(fs, "asyncio", SimpleNamespace(**{**vars(asyncio), "sleep": sleep, "get_running_loop": lambda: loop}))
        monkeypatch.setattr(fs, "IDENTITY_SAVE_WAIT_S", WAIT_S)


def rpc_error():
    return grpc.aio.AioRpcError(grpc.StatusCode.UNKNOWN, grpc.aio.Metadata(), grpc.aio.Metadata(), "as the server sent it")


def api_error(error, message="lock timeout"):
    """One of the SDK's errors as the SDK raises it: made from a gRPC error, which is its cause and its context."""
    try:
        try:
            raise rpc_error()
        except grpc.RpcError as exc:
            raise error(message) from exc
    except error as made:
        return made


def fail_commits(db, count, error=Aborted):
    """The next ``count`` commits fail with ``error``."""
    db.commit_errors = {n: api_error(error) for n in range(db.attempts, db.attempts + count)}


def collide(db, error=Aborted):
    """Every commit from now on fails with ``error``."""
    fail_commits(db, 50, error)


def decisions(monkeypatch):
    """The entities ``plan_save`` decided, one entry per attempt that read the records."""
    made: list[str] = []
    real = identity.plan_save
    monkeypatch.setattr(identity, "plan_save", lambda raw, entity, *a, **k: (made.append(entity), real(raw, entity, *a, **k))[1])
    return made


@pytest.mark.asyncio
async def test_a_save_that_collides_more_often_than_the_sdk_retries_is_still_stored_once(monkeypatch):
    """O-14: the SDK gives up after five collisions; the save goes on in a new transaction, decided afresh each time."""
    for collisions in (1, 4, 5, 6, fs.IDENTITY_SAVE_ATTEMPTS - 1):
        db, service = make(monkeypatch)
        db.put(f"projects/{P}/rc3IdentityLinks/guard", {"saves": 4})
        made = decisions(monkeypatch)
        fail_commits(db, collisions)
        stored, errors = await save(service, "C_A", "C_B")
        assert errors == [] and stored["version"] == 1, collisions
        assert links(db) == {"C_A": "C_B"} and db.get(f"projects/{P}/rc3IdentityLinks/guard")["saves"] == 5, collisions
        assert made == ["C_A"] * (collisions + 1), collisions
        monkeypatch.undo()


@pytest.mark.asyncio
async def test_a_save_whose_every_attempt_collides_is_refused_busy_and_writes_nothing(monkeypatch):
    db, service = make(monkeypatch)
    db.put(f"projects/{P}/rc3Identity/C_E", {"inheritsFrom": None, "version": 1})
    db.put(f"projects/{P}/rc3IdentityLinks/guard", {"saves": 1})
    before = dict(db.docs)
    made = decisions(monkeypatch)
    collide(db)
    assert await save(service, "C_A", "C_B") == (None, ["RECORD_BUSY"])
    assert made == ["C_A"] * fs.IDENTITY_SAVE_ATTEMPTS and db.docs == before


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [Aborted, AlreadyExists])
async def test_the_first_attempt_never_waits_and_a_colliding_one_waits_before_it_reads(monkeypatch, error):
    """The wait's limit doubles up to its cap, past the 2 s a colliding commit waits for a lock on the emulator; each wait
    is over before that attempt's first read, so it holds no lock."""
    db, service = make(monkeypatch)
    clock = Clock(monkeypatch, db, draw=lambda limit: limit / 100)
    assert (await save(service, "C_A", "C_B"))[1] == [] and clock.slept == []
    per_attempt, before = db.reads, dict(db.docs)
    db.reads = 0
    collide(db, error)
    assert await save(service, "C_B", "C_C") == (None, ["RECORD_BUSY"])
    assert clock.limits == [2.0, 4.0, 8.0, 8.0, 8.0, 8.0, 8.0] and len(clock.limits) == fs.IDENTITY_SAVE_ATTEMPTS - 1
    assert clock.slept == [limit / 100 for limit in clock.limits]
    assert clock.reads == [per_attempt * (n + 1) for n in range(len(clock.reads))]
    assert db.docs == before


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [Aborted, AlreadyExists])
async def test_no_attempt_starts_after_the_deadline_and_no_wait_passes_it(monkeypatch, error):
    """Counted from the save's start, also across transactions (each ``AlreadyExists`` ends one)."""
    db, service = make(monkeypatch)
    made = decisions(monkeypatch)
    clock = Clock(monkeypatch, db)
    collide(db, error)
    assert await save(service, "C_A", "C_B") == (None, ["RECORD_BUSY"])
    assert clock.slept == [2.0, 4.0, 8.0, 6.0] and sum(clock.slept) == fs.IDENTITY_SAVE_DEADLINE_S
    assert made == ["C_A"] * 5 and db.docs == {}
    # A last attempt that starts at the deadline and waits the emulator's longest (about 30 s) ends before the proxy's 60 s.
    assert fs.IDENTITY_SAVE_DEADLINE_S + 30 < 60


@pytest.mark.asyncio
async def test_the_first_attempt_runs_however_late_it_starts_and_time_spent_in_an_attempt_counts(monkeypatch):
    db, service = make(monkeypatch)
    made = decisions(monkeypatch)
    clock = Clock(monkeypatch, db)

    async def slow(attempt):
        clock.now += fs.IDENTITY_SAVE_DEADLINE_S + 1

    db.between = slow
    collide(db)
    assert await save(service, "C_A", "C_B") == (None, ["RECORD_BUSY"])
    assert made == ["C_A"] and clock.slept == [] and db.docs == {}


@pytest.mark.asyncio
async def test_a_conflict_raised_by_a_read_is_run_again(monkeypatch):
    """The SDK does not retry an error a read raises; nothing was written, so the save runs again itself."""
    db, service = make(monkeypatch)
    db.fail_reads = {f"projects/{P}/rc3IdentityLinks": api_error(Aborted)}

    async def over():
        db.fail_reads.clear()

    clock = Clock(monkeypatch, db, then=over)
    stored, errors = await save(service, "C_A", "C_B")
    assert errors == [] and stored["version"] == 1 and len(clock.slept) == 1
    assert db.get(f"projects/{P}/rc3IdentityLinks/guard")["saves"] == 1
    other, service = make(monkeypatch)
    other.fail_reads = {f"projects/{P}/rc3Identity": api_error(Aborted)}
    assert await save(service, "C_A", "C_B") == (None, ["RECORD_BUSY"])
    assert other.docs == {}


@pytest.mark.asyncio
async def test_a_save_cancelled_while_it_waits_is_cancelled_not_answered(monkeypatch):
    db, service = make(monkeypatch)
    waiting = asyncio.Event()

    async def then():
        waiting.set()
        await asyncio.Event().wait()

    Clock(monkeypatch, db, then=then)
    collide(db)
    task = asyncio.ensure_future(save(service, "C_A", "C_B"))
    await waiting.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert db.docs == {}


def failing_rollback(monkeypatch, db, rollback):
    """The SDK rolls back before it raises; here that rollback fails too, so its error carries the first one (under the
    rollback's own gRPC error) as its context."""
    inner = fake.async_transactional(db)

    def decorator(fn):
        run = inner(fn)

        async def outer(transaction):
            try:
                return await run(transaction)
            except BaseException:
                try:
                    raise rpc_error()
                except grpc.RpcError as exc:
                    raise rollback("rollback failed") from exc

        return outer

    monkeypatch.setattr(fs.firestore, "async_transactional", decorator)


@pytest.mark.asyncio
async def test_a_conflict_is_still_one_when_the_rollback_after_it_fails_too(monkeypatch):
    for collisions, error in ((5, Aborted), (7, Aborted), (1, AlreadyExists)):
        db, service = make(monkeypatch)
        failing_rollback(monkeypatch, db, InvalidArgument)
        fail_commits(db, collisions, error)
        stored, errors = await save(service, "C_A", "C_B")
        assert errors == [] and stored["version"] == 1, (collisions, error)
        assert db.get(f"projects/{P}/rc3IdentityLinks/guard")["saves"] == 1, (collisions, error)
    db, service = make(monkeypatch)
    failing_rollback(monkeypatch, db, InvalidArgument)
    collide(db)
    assert await save(service, "C_A", "C_B") == (None, ["RECORD_BUSY"]) and db.docs == {}


@pytest.mark.asyncio
async def test_a_commit_that_may_have_landed_is_never_run_again(monkeypatch):
    """A commit whose reply was lost may be stored: whatever the rollback then raises, also a conflict, the save does not
    run again."""
    for lost in (DeadlineExceeded, ServiceUnavailable):
        for rollback in (None, Aborted, AlreadyExists, InvalidArgument):
            db, service = make(monkeypatch)
            if rollback is not None:
                failing_rollback(monkeypatch, db, rollback)
            made = decisions(monkeypatch)
            fail_commits(db, 1, lost)
            with pytest.raises(rollback or lost):
                await save(service, "C_A", "C_B")
            assert made == ["C_A"], (lost, rollback)
            monkeypatch.undo()


@pytest.mark.asyncio
async def test_a_bug_or_a_cancelled_commit_is_not_a_conflict_because_its_rollback_met_one(monkeypatch):
    db, service = make(monkeypatch)
    failing_rollback(monkeypatch, db, Aborted)
    made = []

    def broken(*args, **kwargs):
        made.append("broken")
        raise KeyError("a bug")

    monkeypatch.setattr(identity, "plan_save", broken)
    with pytest.raises(Aborted):
        await save(service, "C_A", "C_B")
    assert made == ["broken"] and db.docs == {}
    monkeypatch.undo()
    db, service = make(monkeypatch)
    failing_rollback(monkeypatch, db, Aborted)
    made = decisions(monkeypatch)
    db.commit_errors = {0: asyncio.CancelledError()}
    with pytest.raises(Aborted):
        await save(service, "C_A", "C_B")
    assert made == ["C_A"] and db.docs == {}


@pytest.mark.asyncio
async def test_a_transaction_that_never_begins_ends_busy_after_as_many_tries(monkeypatch):
    """A conflict when the transaction begins: the SDK then raises its own ``ValueError``, as it has nothing to roll back."""
    db, service = make(monkeypatch)
    begun = []

    def decorator(fn):
        async def run(transaction):
            begun.append(1)
            try:
                raise api_error(Aborted)
            except Aborted:
                raise ValueError("The transaction has no transaction ID, so it cannot be rolled back.")  # noqa: B904

        return run

    monkeypatch.setattr(fs.firestore, "async_transactional", decorator)
    assert await save(service, "C_A", "C_B") == (None, ["RECORD_BUSY"])
    assert len(begun) == fs.IDENTITY_SAVE_ATTEMPTS and db.docs == {}


@pytest.mark.asyncio
async def test_the_guard_created_by_others_again_and_again_ends_busy_not_in_an_error(monkeypatch):
    db, service = make(monkeypatch)
    made = decisions(monkeypatch)
    collide(db, AlreadyExists)
    assert await save(service, "C_A", "C_B") == (None, ["RECORD_BUSY"])
    assert made == ["C_A"] * fs.IDENTITY_SAVE_ATTEMPTS and db.docs == {}


@pytest.mark.asyncio
async def test_an_error_that_is_no_conflict_is_raised_at_once(monkeypatch):
    """Only a conflict is run again: any other error, also a ``ValueError`` that is not the SDK's, is raised unchanged."""
    for error in (PermissionDenied, InvalidArgument):
        db, service = make(monkeypatch)
        made = decisions(monkeypatch)
        fail_commits(db, 1, error)
        with pytest.raises(error):
            await save(service, "C_A", "C_B")
        assert made == ["C_A"] and db.docs == {}
        monkeypatch.undo()
    db, service = make(monkeypatch)

    def broken(*args, **kwargs):
        made.append("broken")
        raise ValueError("a bug") from Aborted("an unrelated cause")

    made.clear()
    monkeypatch.setattr(identity, "plan_save", broken)
    with pytest.raises(ValueError, match="a bug"):
        await save(service, "C_A", "C_B")
    assert made == ["broken"] and db.docs == {}


@pytest.mark.asyncio
async def test_a_retried_save_is_decided_on_what_the_others_stored_and_a_stale_form_is_refused(monkeypatch):
    """Past the SDK's own retries too: a loop and a form older than the record are seen, and refused as such."""
    for base, base_version, expected in (("C_B", None, "INHERITS_FROM_LOOP"), (None, 0, "RECORD_CHANGED")):
        db, service = make(monkeypatch)
        calls = []

        async def between(attempt, db=db, service=service, calls=calls):
            calls.append(attempt)
            if len(calls) <= 5:
                raise_at = attempt
                db.commit_errors[raise_at] = Aborted("lock timeout")
            if len(calls) == 6:
                db.between = None
                if expected == "INHERITS_FROM_LOOP":
                    await save(service, "C_B", "C_A")
                else:
                    await save(service, "C_A", "C_C")
                db.commit_errors[attempt] = Aborted("lock timeout")

        db.between = between
        assert await save(service, "C_A", base, base_version=base_version) == (None, [expected])
        assert links(db) == ({"C_B": "C_A"} if expected == "INHERITS_FROM_LOOP" else {"C_A": "C_C"})
        assert len(calls) == 6


@pytest.mark.asyncio
async def test_eight_saves_at_once_are_all_stored_and_counted_once(monkeypatch):
    for options in OPTIONS:
        db, service = make(monkeypatch, **options)
        ids = [f"C_{n}" for n in range(8)]
        hold_first_attempts(db, 8)
        results = await asyncio.gather(*(save(service, e, None, known=set(ids)) for e in ids))
        assert all(errors == [] for _, errors in results), options
        assert set(links(db)) == set(ids) and db.get(f"projects/{P}/rc3IdentityLinks/guard")["saves"] == 8, options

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

import pytest

from app.core import rc3_identity as identity
from app.services import firestore as fs
from tests import rc4_ledger_firestore as fake

P = "p"
EDITOR = {"id": "u1", "name": "PD"}
IDS = ("C_A", "C_B", "C_C", "C_D", "C_E")
KNOWN = set(IDS)
RECORDS = ("projects", P, "rc3Identity")
OPTIONS = ({}, {"phantom_protection": True, "missing_reads_conflict": True})


def make(monkeypatch, **options):
    db = fake.FakeLedgerFirestore(**options)
    service = fs.Rc3RunService.__new__(fs.Rc3RunService)
    service.db = db
    monkeypatch.setattr(fs, "get_db", lambda: (_ for _ in ()).throw(AssertionError("a real client was asked for")))
    monkeypatch.setattr(fs.firestore, "async_transactional", fake.async_transactional(db))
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

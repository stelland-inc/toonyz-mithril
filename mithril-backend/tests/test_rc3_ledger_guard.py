"""RC4 SA-P4 N2-1a-3b-1: the ledger's condition guard (D-3b-3, D-3b1-2, D-3b1-3) and the fake it is tested on.

One guard document per series (per project without one), read and updated inside the very transaction of a guarded
write: created when missing, then a new revision per write, never repaired when malformed (503 ``ledger_guard_invalid``).
``_run_guarded`` lets the SDK retry contention, maps only its exhausted retries to 503 ``ledger_busy``, passes a
``LedgerFactRefused`` through, and runs once more only when another writer created the missing guard first. The race
tests run with the fake's phantom protection and missing-read conflicts OFF: the guard alone keeps two guarded writers
from committing on the same stale view. Offline: an in-memory Firestore, no real client."""

from __future__ import annotations

import google.cloud.firestore_v1 as firestore_v1
import pytest
from google.api_core.exceptions import Aborted, AlreadyExists, NotFound, PermissionDenied
from google.cloud.firestore_v1.base_transaction import _EXCEED_ATTEMPTS_TEMPLATE

from app.core.rc3_ledger import LedgerFactRefused
from app.services import firestore as fs
from tests import rc4_ledger_firestore as fake

OWNER = "u-owner"
SERIES_GUARD = "series/s1/rc3LedgerGuards/conditions"
PROJECT_GUARD = "projects/solo/rc3LedgerGuards/conditions"


@pytest.fixture(autouse=True)
def no_real_client(monkeypatch):
    def refused():
        raise AssertionError("a real Firestore client was asked for")

    monkeypatch.setattr(fs, "get_db", refused)


def make(monkeypatch, **options):
    db = fake.FakeLedgerFirestore(**options)
    service = fs.Rc3RunService.__new__(fs.Rc3RunService)
    service.db = db
    monkeypatch.setattr(fs.firestore, "async_transactional", fake.async_transactional(db))
    settings = fs.get_settings()
    monkeypatch.setattr(settings, "rc3_story_timeline_enabled", False)
    monkeypatch.setattr(settings, "rc3_entity_registry_mode", "off")
    db.put("projects/p1", {"ownerId": OWNER, "seriesId": "s1"})
    db.put("projects/p2", {"ownerId": OWNER, "seriesId": "s1", "predecessorId": "p1"})
    db.put("projects/other", {"ownerId": OWNER, "seriesId": "s2"})
    db.put("projects/solo", {"ownerId": OWNER})
    return service, db


@pytest.fixture
def env(monkeypatch):
    return make(monkeypatch)


def guarded(service, project="p1", *, op="entry_update", entry="e1", actor=OWNER, then=None):
    """A guarded write that only updates the guard (and runs ``then(transaction, attempt, context)`` after it)."""

    async def fn(transaction, attempt):
        context = await service._read_condition_snapshot(transaction, project, actor, with_facts=False)
        revision = service._write_condition_guard(transaction, context.guard, attempt, op=op, project_id=project,
                                                  entry_id=entry, actor_uid=actor)
        if then is not None:
            await then(transaction, attempt, context)
        return revision

    return service._run_guarded(fn)


def valid_guard(**changes):
    return {"schema": 1, "scope": "series", "scopeId": "s1", "revision": 3, "updatedAt": "t", "updatedByUid": OWNER,
            "lastWrite": {"op": "entry_update", "projectId": "p1", "entryId": "e0"}, **changes}


# --- the guard's place --------------------------------------------------------------------------------------------------


def test_one_guard_per_series_and_one_per_project_without_a_series(env):
    service, _ = env
    assert service._condition_guard_ref("p1", "s1").path == SERIES_GUARD
    assert service._condition_guard_ref("p2", "s1").path == SERIES_GUARD  # the whole series shares it
    assert service._condition_guard_ref("solo", None).path == PROJECT_GUARD
    assert service._condition_guard_ref("p1", "s2").path != SERIES_GUARD
    assert service._condition_guard_ref("p9", None).path != PROJECT_GUARD


@pytest.mark.parametrize(("project", "series"), [("", None), (None, None), ("a/b", None), ("p", ""), ("p", "s/1"),
                                                 ("p", 3), (3, "s")])
def test_a_guard_needs_plain_ids(env, project, series):
    with pytest.raises(TypeError):
        env[0]._condition_guard_ref(project, series)


# --- creating and updating it --------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_first_guarded_write_creates_the_guard_with_its_audit_fields(env):
    service, db = env
    assert await guarded(service, entry="e1") == 1
    # the sentinel as it is now: another test module replaces SERVER_TIMESTAMP for good, so it is looked up here
    assert db.get(SERIES_GUARD) == {"schema": 1, "scope": "series", "scopeId": "s1", "revision": 1,
                                    "updatedAt": firestore_v1.SERVER_TIMESTAMP, "updatedByUid": OWNER,
                                    "lastWrite": {"op": "entry_update", "projectId": "p1", "entryId": "e1"}}


@pytest.mark.asyncio
async def test_each_guarded_write_takes_the_next_revision(env):
    service, db = env
    await guarded(service, entry="e1")
    assert await guarded(service, "p2", op="heal_approve", entry="h1") == 2
    assert await guarded(service, op="episode_order", entry=None) == 3
    guard = db.get(SERIES_GUARD)
    assert (guard["revision"], guard["lastWrite"]) == (3, {"op": "episode_order", "projectId": "p1", "entryId": None})


@pytest.mark.asyncio
async def test_series_and_projects_keep_separate_guards(env):
    service, db = env
    await guarded(service, "p1")
    await guarded(service, "other")
    await guarded(service, "solo")
    assert db.get(SERIES_GUARD)["revision"] == 1
    assert db.get("series/s2/rc3LedgerGuards/conditions")["revision"] == 1
    assert db.get(PROJECT_GUARD) | {"updatedAt": None} == {
        "schema": 1, "scope": "project", "scopeId": "solo", "revision": 1, "updatedAt": None, "updatedByUid": OWNER,
        "lastWrite": {"op": "entry_update", "projectId": "solo", "entryId": "e1"}}


@pytest.mark.parametrize(("changes", "reason"), [
    ({"schema": 2}, "schema"), ({"schema": "1"}, "schema"), ({"schema": True}, "schema"), ({"schema": None}, "schema"),
    ({"scope": "project"}, "scope"), ({"scopeId": "s9"}, "scopeId"),
    ({"revision": 0}, "revision"), ({"revision": -1}, "revision"), ({"revision": "3"}, "revision"),
    ({"revision": True}, "revision"), ({"revision": 2.0}, "revision"),
    ({"updatedByUid": ""}, "fields"), ({"lastWrite": None}, "fields"), ({"lastWrite": {"op": "rewrite"}}, "fields"),
    ({"lastWrite": {"op": "entry_update", "projectId": "", "entryId": None}}, "fields"),
    ({"lastWrite": {"op": "entry_update", "projectId": "p1", "entryId": 3}}, "fields"),
])
@pytest.mark.asyncio
async def test_a_malformed_guard_fails_closed_and_is_never_repaired(env, changes, reason):
    service, db = env
    db.put(SERIES_GUARD, valid_guard(**changes))
    before = db.get(SERIES_GUARD)
    with pytest.raises(LedgerFactRefused) as info:
        await guarded(service)
    assert (info.value.code, info.value.status, info.value.detail["reason"]) == ("ledger_guard_invalid", 503, reason)
    assert db.get(SERIES_GUARD) == before and db.commits == 5  # the setup writes only: nothing more was written


@pytest.mark.asyncio
async def test_a_guard_missing_a_field_or_not_a_mapping_fails_closed(env):
    service, db = env
    for broken in ({k: v for k, v in valid_guard().items() if k != "updatedAt"}, {"schema": 1}):
        db.put(SERIES_GUARD, broken)
        with pytest.raises(LedgerFactRefused) as info:
            await guarded(service)
        assert info.value.code == "ledger_guard_invalid"


@pytest.mark.asyncio
async def test_a_valid_guard_with_extra_fields_is_updated(env):
    service, db = env
    db.put(SERIES_GUARD, valid_guard(note="kept"))
    assert await guarded(service) == 4
    assert db.get(SERIES_GUARD)["note"] == "kept"


@pytest.mark.asyncio
async def test_a_failed_guarded_write_leaves_the_guard_as_it_was(env):
    service, db = env
    await guarded(service)
    before = db.get(SERIES_GUARD)

    async def boom(transaction, attempt, context):
        raise ValueError("the decision failed after the guard was queued")

    with pytest.raises(ValueError, match="decision failed"):
        await guarded(service, then=boom)
    assert db.get(SERIES_GUARD) == before


@pytest.mark.asyncio
async def test_a_guarded_transaction_must_write_its_guard_once(env):
    service, db = env

    async def no_guard(transaction, attempt):
        await service._read_condition_snapshot(transaction, "p1", OWNER, with_facts=False)
        transaction.set(db.document("projects/p1/marks/m"), {"x": 1})

    with pytest.raises(RuntimeError):
        await service._run_guarded(no_guard)
    assert db.get("projects/p1/marks/m") is None

    async def twice(transaction, attempt, context):
        service._write_condition_guard(transaction, context.guard, attempt, op="entry_update", project_id="p1",
                                       entry_id="e2", actor_uid=OWNER)

    with pytest.raises(TypeError):
        await guarded(service, then=twice)
    assert db.get(SERIES_GUARD) is None


@pytest.mark.parametrize("kwargs", [{"op": "rewrite"}, {"actor_uid": ""}, {"actor_uid": None}, {"project_id": "a/b"},
                                    {"entry_id": 3}])
def test_the_guard_write_checks_its_arguments(env, kwargs):
    service, _ = env
    state = fs.LedgerGuardState(service._condition_guard_ref("p1", "s1"), "series", "s1", False, 0)
    fields = {"op": "entry_update", "project_id": "p1", "entry_id": "e1", "actor_uid": OWNER, **kwargs}
    with pytest.raises(TypeError):
        service._write_condition_guard(fake.Txn(env[1]), state, fs.LedgerGuardAttempt(), **fields)
    with pytest.raises(TypeError):
        service._write_condition_guard(fake.Txn(env[1]), {"exists": False}, fs.LedgerGuardAttempt(), op="entry_update",
                                       project_id="p1", entry_id="e1", actor_uid=OWNER)


# --- the first-creation race (D-3b1-2) ------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_guard_created_first_by_another_writer_is_updated_on_one_more_run(monkeypatch):
    service, db = make(monkeypatch)  # missing-read conflicts off: the commit's create fails with AlreadyExists
    db.once(lambda attempt: guarded(service, "p2", entry="rival"))
    assert await guarded(service, entry="mine") == 2
    guard = db.get(SERIES_GUARD)
    assert (guard["revision"], guard["lastWrite"]["entryId"]) == (2, "mine")


@pytest.mark.asyncio
async def test_the_same_race_is_an_sdk_retry_when_missing_reads_conflict(monkeypatch):
    service, db = make(monkeypatch, missing_reads_conflict=True)
    db.once(lambda attempt: guarded(service, "p2", entry="rival"))
    assert await guarded(service, entry="mine") == 2
    assert db.get(SERIES_GUARD)["revision"] == 2


@pytest.mark.asyncio
async def test_a_duplicate_of_another_document_is_never_retried_as_a_guard_race(env):
    service, db = env
    db.put("projects/p1/rc3Ledger/dup", {"attribute": "condition"})
    runs = []

    async def duplicate(transaction, attempt, context):
        runs.append(attempt.created)
        attempt.other_creates += 1
        transaction.create(db.document("projects/p1/rc3Ledger/dup"), {"attribute": "condition"})

    with pytest.raises(AlreadyExists):
        await guarded(service, then=duplicate)
    assert runs == [True] and db.get(SERIES_GUARD) is None  # one run, nothing written


@pytest.mark.asyncio
async def test_already_exists_with_an_existing_guard_is_not_retried(env):
    service, db = env
    await guarded(service)
    db.put("projects/p1/rc3Ledger/dup", {"attribute": "condition"})
    runs = []

    async def duplicate(transaction, attempt, context):
        runs.append(attempt.created)
        transaction.create(db.document("projects/p1/rc3Ledger/dup"), {"attribute": "condition"})

    with pytest.raises(AlreadyExists):
        await guarded(service, then=duplicate)
    assert runs == [False] and db.get(SERIES_GUARD)["revision"] == 1


@pytest.mark.asyncio
async def test_the_guard_race_is_retried_once_only(env):
    service, db = env
    db.commit_errors = {0: AlreadyExists("guard"), 1: AlreadyExists("guard again")}
    with pytest.raises(AlreadyExists, match="again"):
        await guarded(service)
    assert db.attempts == 2 and db.get(SERIES_GUARD) is None


# --- contention, exhaustion and refusals (D-3b1-3) ------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_exhausted_retries_are_ledger_busy(env):
    service, db = env
    await guarded(service)

    async def rival(attempt):
        await db.document(SERIES_GUARD).update({"revision": 100 + attempt})

    db.between = rival
    with pytest.raises(LedgerFactRefused) as info:
        await guarded(service)
    assert (info.value.code, info.value.status) == ("ledger_busy", 503)
    assert isinstance(info.value.__cause__, ValueError) and isinstance(info.value.__cause__.__cause__, Aborted)
    assert db.attempts == 1 + 5


@pytest.mark.asyncio
async def test_one_contended_attempt_is_retried_and_succeeds(env):
    service, db = env
    await guarded(service)
    db.once(lambda attempt: guarded(service, "p2", entry="rival"))
    assert await guarded(service, entry="mine") == 3  # read 1, lost to the rival's 2, then wrote 3


@pytest.mark.asyncio
async def test_a_refusal_passes_through_unchanged(env):
    service, _ = env

    async def refuse(transaction, attempt, context):
        raise LedgerFactRefused("heal_target_inactive", "gone", status=409)

    with pytest.raises(LedgerFactRefused) as info:
        await guarded(service, then=refuse)
    assert (info.value.code, info.value.status) == ("heal_target_inactive", 409)


@pytest.mark.parametrize("error", [
    ValueError("Failed to commit transaction in 5 attempts."),  # the message without Aborted behind it
    ValueError("something else"),
])
@pytest.mark.asyncio
async def test_other_value_errors_are_never_contention(env, error):
    async def fail(transaction, attempt, context):
        raise error

    with pytest.raises(ValueError) as info:
        await guarded(env[0], then=fail)
    assert info.value is error and not isinstance(info.value, LedgerFactRefused)


def test_only_the_sdks_exhaustion_error_is_recognised():
    exhausted = ValueError(_EXCEED_ATTEMPTS_TEMPLATE.format(5))
    exhausted.__cause__ = Aborted("contention")
    assert fs._is_retry_exhaustion(exhausted)
    assert fs._RETRIES_EXHAUSTED == _EXCEED_ATTEMPTS_TEMPLATE.split("{")[0]  # pinned to the SDK's own message
    other = ValueError("bad value")
    other.__cause__ = Aborted("x")
    refusal = LedgerFactRefused("ledger_busy", "x")
    refusal.__cause__ = Aborted("x")
    plain = ValueError(_EXCEED_ATTEMPTS_TEMPLATE.format(5))
    assert not any(fs._is_retry_exhaustion(e) for e in (other, refusal, plain, Aborted("x")))


# --- the guard closes the insert race (phantom protection and missing-read conflicts off) ----------------------------------


def validator(service, db, seen):
    """A guarded decision over the condition entries: records how many it saw, as a later transaction would decide."""

    async def then(transaction, attempt, context):
        seen.append(len(context.entries))
        transaction.set(db.document("projects/p2/marks/decision"), {"saw": len(context.entries)})

    async def fn(transaction, attempt):
        context = await service._read_condition_snapshot(transaction, "p2", OWNER)
        service._write_condition_guard(transaction, context.guard, attempt, op="heal_approve", project_id="p2",
                                       entry_id="h1", actor_uid=OWNER)
        await then(transaction, attempt, context)

    return service._run_guarded(fn)


async def insert_condition(service, db, guarded_insert):
    entry = {"attribute": "condition", "value": "blind", "key": "vision", "permanence": "permanent",
             "status": "approved", "entityId": "C_A", "validFrom": {"sceneId": "S01"}}
    if not guarded_insert:
        await db.document("projects/p1/rc3Ledger/blind").create(entry)
        return

    async def then(transaction, attempt, context):
        attempt.other_creates += 1
        transaction.create(db.document("projects/p1/rc3Ledger/blind"), entry)

    await guarded(service, "p1", op="fact_create", entry="blind", then=then)


@pytest.mark.asyncio
async def test_a_guarded_insert_between_a_decisions_reads_and_its_commit_forces_a_fresh_decision(env):
    service, db = env
    await guarded(service)  # the guard exists
    seen = []
    db.once(lambda attempt: insert_condition(service, db, guarded_insert=True))
    await validator(service, db, seen)
    assert seen == [0, 1] and db.get("projects/p2/marks/decision") == {"saw": 1}  # decided again on the new fact


@pytest.mark.asyncio
async def test_without_the_guard_the_same_insert_would_go_unseen(env):
    """Why every inserting writer must take the guard: the fake, like Firestore's documented guarantees, does not
    protect a query read from a new matching document."""
    service, db = env
    await guarded(service)
    seen = []
    db.once(lambda attempt: insert_condition(service, db, guarded_insert=False))
    await validator(service, db, seen)
    assert seen == [0] and db.get("projects/p2/marks/decision") == {"saw": 0}  # a stale decision committed


@pytest.mark.asyncio
async def test_a_change_to_a_document_it_read_is_seen_even_without_the_guard(env):
    service, db = env
    await guarded(service)
    db.put("projects/p1/rc3Ledger/arm", {"attribute": "condition", "value": "injured", "status": "approved"})
    seen = []
    db.once(lambda attempt: db.document("projects/p1/rc3Ledger/arm").update({"status": "retired"}))
    await validator(service, db, seen)
    assert seen == [1, 1] and db.attempts > 2  # Aborted on the changed document, then decided again


# --- the fake itself --------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_fake_buffers_writes_and_refuses_a_read_after_a_write(env):
    service, db = env

    async def fn(transaction):
        transaction.set(db.document("projects/p1/marks/a"), {"x": 1})
        assert db.get("projects/p1/marks/a") is None  # not visible before the commit
        await db.document("projects/p1").get(transaction=transaction)

    with pytest.raises(fake.ReadAfterWrite):
        await fake.async_transactional(db)(fn)(db.transaction())
    assert db.get("projects/p1/marks/a") is None


@pytest.mark.asyncio
async def test_the_fake_commits_all_or_nothing(env):
    _, db = env
    db.put("projects/p1/marks/b", {"y": 1})

    async def fn(transaction):
        transaction.set(db.document("projects/p1/marks/a"), {"x": 1})
        transaction.create(db.document("projects/p1/marks/b"), {"y": 2})

    with pytest.raises(AlreadyExists):
        await fake.async_transactional(db)(fn)(db.transaction())
    assert db.get("projects/p1/marks/a") is None and db.get("projects/p1/marks/b") == {"y": 1}

    async def update_missing(transaction):
        transaction.update(db.document("projects/p1/marks/none"), {"z": 1})

    with pytest.raises(NotFound):
        await fake.async_transactional(db)(update_missing)(db.transaction())


@pytest.mark.asyncio
async def test_the_fake_counts_and_orders_and_fails_reads(env):
    _, db = env
    for doc_id in ("c", "a", "b"):
        db.put(f"projects/p1/rc3Ledger/{doc_id}", {"attribute": "condition", "n": doc_id})
    reads, writes = db.reads, db.writes
    found = await db.collection("projects").document("p1").collection("rc3Ledger").where(
        "attribute", "==", "condition").get()
    assert [s.id for s in found] == ["a", "b", "c"] and db.reads == reads + 3 and db.writes == writes
    assert [s.id for s in await db.collection("projects").where("seriesId", "in", ["s2"]).get()] == ["other"]
    db.fail_reads["projects/p1/rc3Ledger"] = PermissionDenied("no")
    with pytest.raises(PermissionDenied):
        await db.document("projects/p1/rc3Ledger/a").get()
    with pytest.raises(AlreadyExists):
        await db.document("projects/p1").create({})


@pytest.mark.asyncio
async def test_the_fakes_phantom_protection_can_be_switched_on(monkeypatch):
    service, db = make(monkeypatch, phantom_protection=True)
    await guarded(service)
    seen = []
    db.once(lambda attempt: insert_condition(service, db, guarded_insert=False))
    await validator(service, db, seen)
    assert seen == [0, 1]  # with it on, even an unguarded insert is caught: the guard tests above keep it off

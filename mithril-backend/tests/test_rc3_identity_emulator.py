"""Step 3 M0 (S3-005), O-14: the identity record save against a Firestore EMULATOR.

``test_rc3_identity_links.py`` forces every interleaving on an in-memory store; what only Firestore itself can show is
checked here: lock waits and conflicts between real transactions, the error a failed create surfaces at commit, that a
failed commit writes nothing, and the installed SDK's own retry loop.

Skipped unless ``FIRESTORE_EMULATOR_HOST`` names this machine. It can never reach a real project: the client is built
here with anonymous credentials and a ``demo-`` project (which Firebase tools treat as emulator-only), never through
``get_db``. Each test uses a project of its own, so nothing needs cleaning up.

    npx firebase emulators:exec --only firestore --project demo-rc3 \\
        "cd mithril-backend && python -m pytest -q -rs -s tests/test_rc3_identity_emulator.py"

(needs JDK 21 or newer and the emulator download: owner approval O-14. A run that skips proves nothing: every test must
PASS. An emulator lock can take up to about 30 seconds to be released, so a run may take minutes.)
"""

from __future__ import annotations

import asyncio
import os
import uuid

import pytest

from app.core import rc3_identity as identity
from app.services import firestore as fs

HOST = os.environ.get("FIRESTORE_EMULATOR_HOST", "")
LOCAL = HOST.rsplit(":", 1)[0] in ("localhost", "127.0.0.1", "[::1]")
pytestmark = pytest.mark.skipif(not LOCAL, reason="no local Firestore emulator (FIRESTORE_EMULATOR_HOST; O-14)")

EDITOR = {"id": "u1", "name": "PD"}
IDS = tuple(f"C_{c}" for c in "ABCDEFGH")
KNOWN = set(IDS)


def record(base, age=""):
    return {"inheritsFrom": base, "ageNote": age, "constraints": []}


def make_client():
    from google.auth.credentials import AnonymousCredentials

    assert os.environ.get("FIRESTORE_EMULATOR_HOST") == HOST, "the emulator host changed since these tests were collected"
    return fs.firestore.AsyncClient(project=f"demo-rc3-{uuid.uuid4().hex[:8]}", credentials=AnonymousCredentials())


def make_service(client):
    service = fs.Rc3RunService.__new__(fs.Rc3RunService)
    service.db = client
    return service


@pytest.fixture
def no_real_client(monkeypatch):
    monkeypatch.setattr(fs, "get_db", lambda: (_ for _ in ()).throw(AssertionError("a real client was asked for")))


async def save(service, entity, base, **kw):
    return await service.save_identity_record("p", entity, record(base), KNOWN, EDITOR, **kw)


async def links(service):
    return {k: v.get("inheritsFrom") for k, v in (await service.list_identity_records("p")).items()}


async def guard(service):
    snapshot = await service._identity_links_guard("p").get()
    return snapshot.to_dict() if snapshot.exists else None


def has_loop(found):
    graph = {k: {"inheritsFrom": v} for k, v in found.items()}
    return any(identity.leads_to(base, entity, graph) for entity, base in found.items() if base)


@pytest.mark.asyncio
@pytest.mark.parametrize("guard_exists", [False, True])
async def test_two_saves_that_would_make_a_loop_never_both_commit(no_real_client, guard_exists):
    """The guard's conflict detection, also when the guard does not exist yet (the very first saves of a project)."""
    service = make_service(make_client())
    if guard_exists:
        assert (await save(service, "C_H", None))[1] == []
    results = await asyncio.gather(save(service, "C_A", "C_B"), save(service, "C_B", "C_A"))
    stored = [r for r, errors in results if not errors]
    refused = [errors for _, errors in results if errors]
    assert len(stored) == 1 and len(refused) == 1
    assert "INHERITS_FROM_LOOP" in " ".join(refused[0])
    found = await links(service)
    assert not has_loop(found)
    assert (await guard(service))["saves"] == len(found)


@pytest.mark.asyncio
async def test_many_first_saves_at_once_are_all_stored_and_counted_once(no_real_client):
    """Saves that conflict on the guard, with whatever the SDK retries (the installed one retries ``Aborted`` at commit; what
    a conflict during reads raises is for this run to show): none is lost, none is counted twice. Eight contenders and the
    SDK's five attempts: a failure here is a finding to read, not a flake to rerun."""
    service = make_service(make_client())
    results = await asyncio.gather(*(save(service, entity, None) for entity in IDS), return_exceptions=True)
    assert [r for r in results if isinstance(r, BaseException)] == []
    assert all(errors == [] for _, errors in results)
    assert set(await links(service)) == KNOWN
    assert (await guard(service))["saves"] == len(IDS)


@pytest.mark.asyncio
@pytest.mark.parametrize("guard_exists", [False, True])
@pytest.mark.parametrize("begins", ["between the reads", "after the reads"])
async def test_a_save_that_begins_while_another_reads_cannot_make_a_loop(no_real_client, monkeypatch, guard_exists, begins):
    """The interleaving is forced: B starts after A read the guard, before A reads the records or right after it read them.
    What Firestore then does is not forced: it may make one wait, raise an abort at a read or at commit, fail a create, or
    see no conflict at all (B commits first). The plans printed show which decisions were made again, not why; a wait leaves
    no trace. Whatever it does, the two must never both commit and no error may escape the save."""
    plans: list[str] = []
    real_plan = identity.plan_save
    monkeypatch.setattr(
        identity, "plan_save", lambda raw, entity_id, *a, **k: (plans.append(entity_id), real_plan(raw, entity_id, *a, **k))[1]
    )
    client = make_client()
    other = make_service(client)
    if guard_exists:
        assert (await save(other, "C_H", None))[1] == []
    service = make_service(client)
    records = service._identity_records
    started: list[asyncio.Future] = []

    class Interleaved:
        def __init__(self, ref):
            self._ref = ref

        def __getattr__(self, name):
            return getattr(self._ref, name)

        async def get(self, *args, **kwargs):
            async def begin():
                if not started:
                    started.append(asyncio.ensure_future(save(other, "C_B", "C_A")))
                    await asyncio.sleep(0.5)

            if begins == "between the reads":
                await begin()
            read = await self._ref.get(*args, **kwargs)
            if begins == "after the reads":
                await begin()
            return read

    service._identity_records = lambda project_id: Interleaved(records(project_id))
    try:
        # Ample for two contenders, also on locks the emulator takes up to about 30 seconds to release.
        first = await asyncio.wait_for(save(service, "C_A", "C_B"), 300)
        assert started, "the second save never began"
        second = await asyncio.wait_for(started[0], 300)
    finally:
        for task in started:
            task.cancel()
        await asyncio.gather(*started, return_exceptions=True)
        print(f"guard_exists={guard_exists}, B begins {begins}: plans {plans}")
    results = [first, second]
    assert sum(1 for _, errors in results if not errors) == 1
    assert "INHERITS_FROM_LOOP" in " ".join(e for _, errors in results for e in errors)
    found = await links(other)
    assert not has_loop(found)
    assert (await guard(other))["saves"] == len(found)


@pytest.mark.asyncio
async def test_every_attempt_of_a_retried_save_is_decided_afresh(no_real_client, monkeypatch):
    """The installed SDK's retry loop: a ring of links saved at once ends without a loop, with one save refused. The guard
    exists before the first save, so no save runs its own second time (that follows a failed create only): more plans than
    saves, as printed, means the SDK retried; as many means it did not have to, which this test also allows."""
    service = make_service(make_client())
    await service._identity_links_guard("p").set({"saves": 0})
    plans: list[str] = []
    real = identity.plan_save

    def counted(raw, entity_id, *args, **kwargs):
        plans.append(entity_id)
        return real(raw, entity_id, *args, **kwargs)

    monkeypatch.setattr(identity, "plan_save", counted)
    ring = list(zip(IDS, IDS[1:] + IDS[:1]))
    results = await asyncio.gather(*(save(service, entity, base) for entity, base in ring), return_exceptions=True)
    print(f"{len(IDS)} saves, {len(plans)} plans")
    assert [r for r in results if isinstance(r, BaseException)] == []
    found = await links(service)
    assert not has_loop(found)
    assert len(found) == len(IDS) - 1 == sum(1 for _, errors in results if not errors)
    assert set(plans) == KNOWN and len(plans) >= len(IDS)


@pytest.mark.asyncio
async def test_a_failed_create_surfaces_as_already_exists_and_writes_nothing(no_real_client):
    """The error ``save_identity_record`` catches when another save created the guard first, and the rollback with it."""
    from google.api_core.exceptions import AlreadyExists

    client = make_client()
    service = make_service(client)
    guard_ref = service._identity_links_guard("p")
    await guard_ref.set({"saves": 7})
    attempts = 0

    @fs.firestore.async_transactional
    async def body(transaction):
        nonlocal attempts
        attempts += 1
        transaction.set(service._identity_records("p").document("C_A"), {"inheritsFrom": "C_B"})
        transaction.create(guard_ref, {"saves": 1})

    with pytest.raises(AlreadyExists):
        await body(client.transaction())
    assert attempts == 1  # not a conflict: the SDK does not retry it, so the caller must
    assert await links(service) == {}
    assert await guard(service) == {"saves": 7}


@pytest.mark.asyncio
async def test_the_guard_created_between_the_read_and_the_commit_the_save_runs_again(no_real_client, monkeypatch):
    """``save_identity_record``'s own second run, on a real store. The first commit's failure is raised by hand (what a real
    failed create raises is the test above)."""
    from google.api_core.exceptions import AlreadyExists

    service = make_service(make_client())
    real = fs.firestore.async_transactional
    failed = []

    def once_already_exists(to_wrap):
        inner = real(to_wrap)

        async def run(transaction):
            if not failed:
                failed.append(True)
                await service._identity_links_guard("p").set({"saves": 3})  # another save, first
                raise AlreadyExists("guard")
            return await inner(transaction)

        return run

    monkeypatch.setattr(fs.firestore, "async_transactional", once_already_exists)
    stored, errors = await save(service, "C_A", "C_B")
    assert errors == [] and stored["inheritsFrom"] == "C_B"
    assert (await guard(service))["saves"] == 4


@pytest.mark.asyncio
async def test_a_form_older_than_the_record_is_refused_and_nothing_is_written(no_real_client):
    service = make_service(make_client())
    first, _ = await save(service, "C_A", "C_B")
    assert (await save(service, "C_A", "C_C", base_version=first["version"]))[1] == []
    before = await links(service), await guard(service)
    stored, errors = await save(service, "C_A", "C_D", base_version=first["version"])
    assert stored is None and errors
    after = await links(service), await guard(service)
    assert after == before

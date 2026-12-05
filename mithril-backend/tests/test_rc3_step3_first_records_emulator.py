"""First records (finding M1V-D1, CD-79) against a Firestore EMULATOR: simultaneous starts of one project make one set of
records (the Store's transactions and link guard, A6), and a start after them makes nothing new.

The project's own data comes from the in-memory fake of the Firestore services (``test_rc3_step3_first_records.Sources``):
what is concurrent here is the Store's side. **An emulator is not Firestore**: nothing here is evidence of a real
Firestore's behaviour. Skipped unless ``FIRESTORE_EMULATOR_HOST`` names this machine (see
``test_rc3_step3_store_emulator.py`` for how to start one); each test builds its own client with anonymous credentials
and a ``demo-`` project of its own. Run only under the heavy-test lock. A run that skips proves nothing.
"""

from __future__ import annotations

import asyncio
import copy

import pytest

from app.core import rc3_step3_link_plan as L
from app.core import rc3_step3_store_plan as P
from app.core import rc3_step3_versions as versions
from app.services import rc3_step3_first_records as first
from app.services import rc3_step3_store as S
from tests.fixtures.rc3_step3_links import qa_s1_runs as qa
from tests.test_rc3_step3_first_records import HAYUN_CARD, MIRA_AGE, NECKLACE_CARD, Sources, given
from tests.test_rc3_step3_store_emulator import LOCAL, make_client
from tests.test_rc3_step3_store_plan import OWNER_ID, PROJECT

pytestmark = [pytest.mark.skipif(not LOCAL, reason="no local Firestore emulator (FIRESTORE_EMULATOR_HOST)"),
              pytest.mark.slow]
PROJECT_ID = P.episode_of(PROJECT)
STARTER = f"owner:{OWNER_ID}"


async def keys_of(client):
    found = []
    for name in ("rc3Characters", "rc3Items"):
        found += [d.id for d in await client.collection(f"{PROJECT}/{name}").get()]
    return sorted(found)


async def episode_of(client):
    links = [(d.id, d.to_dict()) for d in await client.collection(L.links_collection(PROJECT)).get()]
    guard = await client.document(L.guard_path(PROJECT)).get()
    return L.episode_of(PROJECT, links, guard.to_dict() if guard.exists else None)


@pytest.mark.asyncio
@pytest.mark.parametrize("starts", [2, 6])
@pytest.mark.xfail(strict=True, reason="CD-81 planned links: expected values sealed before the code")
async def test_simultaneous_starts_make_one_set_of_records(monkeypatch, starts):
    given(monkeypatch, Sources(qa.RUN_1, cards=[HAYUN_CARD, NECKLACE_CARD], identity=MIRA_AGE))
    client = make_client()
    store = S.Rc3Step3Store(client, approvers=(OWNER_ID,))
    results = await asyncio.gather(*(first.start(store, PROJECT, PROJECT_ID, STARTER) for _ in range(starts)))
    outcomes = sorted(result.outcome for result, _ in results)
    assert all(o in (S.WRITTEN, S.REPEAT) for o in outcomes), [(r.outcome, r.code, r.detail) for r, _ in results]
    keys = await keys_of(client)
    assert len(keys) == 4, keys
    episode = await episode_of(client)
    # with the older ID of 하윤's card, which the ``plan`` request writes (FR-D1, CD-81)
    assert sorted(episode.ids) == ["C_DOGYEOM", "C_HAYUN", "C_HAYUN_OLD", "C_MIRA", "I_NECKLACE"]
    assert set(episode.ids.values()) == set(keys)
    requests = await client.collection(f"{PROJECT}/{S.LINK_REQUESTS}").get()
    assert len(requests) == 2  # the resolve and the plan request (FR-D1) were each written once, whoever wrote them
    filled = 0
    for key in keys:
        read = await store.read_record(PROJECT, key, replay=True)
        assert (read.stored_errors, read.seal_errors, read.history_errors) == ([], [], []), key
        assert read.history["head"]["decisions"] in (1, 2), key  # its create, and at most one change
        assert read.history["head"]["approvedVersion"] is None
        filled += read.history["head"]["decisions"] == 2
    assert filled == 3  # 하윤's sheet, the necklace's sheet, 미라's age: each added once
    assert sum(s["made"] for _, s in results) >= 4  # each start answers what its resolve's record says
    before = {k: (await store.read_record(PROJECT, k)).history for k in keys}
    again, summary = await first.start(store, PROJECT, PROJECT_ID, STARTER)
    assert again.outcome == S.WRITTEN and summary["made"] == summary["filled"] == 0
    assert {k: (await store.read_record(PROJECT, k)).history for k in keys} == before
    assert len(await client.collection(f"{PROJECT}/{S.LINK_REQUESTS}").get()) == 2


@pytest.mark.asyncio
@pytest.mark.xfail(strict=True, reason="CD-81 planned links: expected values sealed before the code")
async def test_a_start_and_another_writers_resolve_at_once_keep_one_record_per_id(monkeypatch):
    """A6 under a start and a resolve of the same run by another writer at the same moment: whichever lands first, every
    ID stands for one record, and nobody is made twice."""
    given(monkeypatch, Sources(qa.RUN_1, cards=[HAYUN_CARD], identity=copy.deepcopy(MIRA_AGE)))
    client = make_client()
    store = S.Rc3Step3Store(client, approvers=(OWNER_ID,))
    other = {"requestId": "other_resolve_1", "kind": "resolve", "reason": "another writer", "run": qa.run(qa.RUN_1)}
    (started, _), resolved = await asyncio.gather(first.start(store, PROJECT, PROJECT_ID, STARTER),
                                                  store.submit_links(other, root=PROJECT, by="script:resolver"))
    assert started.outcome in (S.WRITTEN, S.REPEAT) and resolved.outcome == S.WRITTEN
    keys = await keys_of(client)
    assert len(keys) == 4, keys
    episode = await episode_of(client)
    assert len(episode.ids) == 5 and set(episode.ids.values()) == set(keys)  # with C_HAYUN_OLD (FR-D1)
    for key in keys:
        read = await store.read_record(PROJECT, key, replay=True)
        assert read.history_errors == [] and versions.current(read.history)["recordKey"] == key


@pytest.mark.asyncio
async def test_a_start_that_failed_part_way_is_completed_by_the_next_and_a_third_changes_nothing(monkeypatch):
    """FRR-1 on a real Firestore: the resolve lands, every fill answers busy; the next start fills each record once (its
    own request ID), and a third start writes nothing."""
    given(monkeypatch, Sources(qa.RUN_1, cards=[HAYUN_CARD, NECKLACE_CARD], identity=MIRA_AGE))
    client = make_client()
    store = S.Rc3Step3Store(client, approvers=(OWNER_ID,))
    real = store.submit

    async def busy(raw, *, root, by, session_ref=None):
        return S.StoreResult(S.BUSY, code="IN_DOUBT", detail={"written": "unknown"})

    monkeypatch.setattr(store, "submit", busy)
    result, summary = await first.start(store, PROJECT, PROJECT_ID, STARTER)
    assert result.outcome == S.WRITTEN and summary["filled"] == 0 and summary["notWritten"]["records"] == 3
    keys = await keys_of(client)
    assert [(await store.read_record(PROJECT, k)).history["head"]["decisions"] for k in keys] == [1, 1, 1, 1]
    monkeypatch.setattr(store, "submit", real)
    again = await asyncio.gather(first.start(store, PROJECT, PROJECT_ID, STARTER),
                                 first.start(store, PROJECT, PROJECT_ID, STARTER))
    assert sum(s["filled"] for _, s in again) >= 3 and all(s["notWritten"]["records"] == 0 for _, s in again)
    decisions = {k: (await store.read_record(PROJECT, k, replay=True)).history for k in keys}
    assert sorted(h["head"]["decisions"] for h in decisions.values()) == [1, 2, 2, 2]  # each filled once
    assert all(h is not None and h["head"]["approvedVersion"] is None for h in decisions.values())
    third, summary = await first.start(store, PROJECT, PROJECT_ID, STARTER)
    assert summary["made"] == summary["filled"] == 0
    assert {k: (await store.read_record(PROJECT, k)).history for k in keys} == decisions

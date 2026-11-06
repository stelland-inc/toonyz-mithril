"""Series-scoped location registry (#769 B1-a) — LocationRegistryService.

The allocation rules live in the pure `_apply` step, so they're tested directly.
`allocate` itself is tested for the one thing that isn't pure: read and write must
happen inside a single Firestore transaction, which is what makes concurrent jobs
on the same series safe.
"""

import asyncio

import pytest

from app.services import firestore as firestore_module
from app.services.firestore import LocationRegistryService as Registry


def _commit(data: dict | None, keys: list[str]) -> tuple[dict[str, int], dict]:
    """Apply keys to a registry doc and return (mapping, the doc as committed)."""
    mapping, update = Registry._apply(data, keys)
    return mapping, (update if update is not None else (data or {}))


# ---------------------------------------------------------------------------
# normalize_key
# ---------------------------------------------------------------------------


def test_normalize_key_folds_case_prefix_and_separators():
    assert Registry.normalize_key("l_cafe") == "CAFE"
    assert Registry.normalize_key("L_CAFE") == "CAFE"
    assert Registry.normalize_key("CAFE") == "CAFE"
    assert Registry.normalize_key("L_COFFEE-SHOP") == "COFFEE_SHOP"
    assert Registry.normalize_key("  L_COFFEE SHOP  ") == "COFFEE_SHOP"
    assert Registry.normalize_key("") == ""


def test_variants_of_one_room_share_a_number():
    mapping, doc = _commit(None, ["L_CAFE", "cafe", "L_CAFE-DOWNTOWN"])
    # L_CAFE and cafe normalize to the same slug; CAFE_DOWNTOWN is its own room.
    assert mapping["L_CAFE"] == mapping["cafe"] == 1
    assert mapping["L_CAFE-DOWNTOWN"] == 2
    assert doc["slugs"] == {"CAFE": 1, "CAFE_DOWNTOWN": 2}
    # Raw spellings are kept for debugging.
    assert sorted(doc["rawVariants"]["CAFE"]) == ["L_CAFE", "cafe"]


# ---------------------------------------------------------------------------
# Acceptance criteria (#769)
# ---------------------------------------------------------------------------


def test_same_room_in_two_episodes_gets_the_same_number():
    ep1, doc = _commit(None, ["L_CAFE", "L_BEDROOM"])
    ep2, _ = _commit(doc, ["L_ROOFTOP", "L_CAFE"])
    assert ep1["L_CAFE"] == ep2["L_CAFE"] == 1
    # A new room in episode 2 takes the next free number, not one already owned.
    assert ep2["L_ROOFTOP"] == 3


def test_glossary_reordering_changes_no_existing_number():
    first, doc = _commit(None, ["L_CAFE", "L_BEDROOM", "L_ROOFTOP"])
    reordered, _ = _commit(doc, ["L_ROOFTOP", "L_CAFE", "L_BEDROOM"])
    assert reordered == first


def test_numbers_are_never_recycled():
    _, doc = _commit(None, ["L_CAFE", "L_BEDROOM"])
    # Episode 5 drops BEDROOM entirely...
    _, doc = _commit(doc, ["L_CAFE"])
    # ...and episode 6 introduces a new room. It must not inherit BEDROOM's 2.
    ep6, doc = _commit(doc, ["L_ATTIC"])
    assert ep6["L_ATTIC"] == 3
    assert doc["slugs"]["BEDROOM"] == 2
    assert doc["nextNumber"] == 4


def test_empty_glossary_job_still_numbers_from_the_registry():
    # No detected_locations: the keys come from whatever the clips reference.
    _, doc = _commit(None, ["L_CAFE", "L_BEDROOM"])
    mapping, _ = _commit(doc, ["L_BEDROOM"])
    assert mapping == {"L_BEDROOM": 2}


def test_reusing_known_locations_writes_nothing():
    _, doc = _commit(None, ["L_CAFE"])
    mapping, update = Registry._apply(doc, ["L_CAFE"])
    assert mapping == {"L_CAFE": 1}
    assert update is None


def test_aliases_resolve_to_the_canonical_slug():
    doc = {"slugs": {"CAFE": 1}, "aliases": {"COFFEE_SHOP": "CAFE"}, "nextNumber": 2}
    mapping, _ = Registry._apply(doc, ["L_COFFEE_SHOP"])
    assert mapping == {"L_COFFEE_SHOP": 1}


def test_numeric_keys_are_never_registered():
    # A bare "3" is a location *number*, not an identity: episode 1's "3" and
    # episode 2's "3" are different rooms. Registering it would alias them and
    # renumber a project on re-run.
    mapping, update = Registry._apply(None, ["3", "L_CAFE", "12"])
    assert mapping == {"L_CAFE": 1}
    assert update["slugs"] == {"CAFE": 1}


def test_conflict_split_slug_gets_its_own_number():
    # The slug minted by _fix_background_id_conflicts (#769 B1-b) flows through
    # the registry like any other location, and is stable on a re-run.
    run1, doc = _commit(None, ["L_CAFE", "L_CAFE__SPLIT1"])
    assert run1["L_CAFE__SPLIT1"] == 2
    run2, _ = _commit(doc, ["L_CAFE", "L_CAFE__SPLIT1"])
    assert run2 == run1


def test_new_place_keys_are_never_registered():
    # __NEW keys name a place for one job only (#985): a slug entry would let another
    # project's different room share the number.
    mapping, update = Registry._apply(None, ["__NEW_SPLIT1", "__NEW3", "L_CAFE"])
    assert mapping == {"L_CAFE": 1}
    assert update["slugs"] == {"CAFE": 1}
    assert "__NEW_SPLIT1" not in update["rawVariants"]


def test_only_new_place_keys_means_no_write():
    mapping, update = Registry._apply(None, ["__NEW_SPLIT1"])
    assert mapping == {} and update is None


# ---------------------------------------------------------------------------
# reserve() — numbers for places with no stable identity (#985)
# ---------------------------------------------------------------------------


def test_reserve_starts_at_next_number_and_bumps_it():
    numbers, update = Registry._reserve({"nextNumber": 6, "slugs": {"CAFE": 1}}, 3)
    assert numbers == [6, 7, 8]
    assert update["nextNumber"] == 9
    assert "slugs" not in update  # records nothing else


def test_reserve_on_empty_registry_starts_at_one():
    numbers, update = Registry._reserve(None, 2)
    assert numbers == [1, 2] and update["nextNumber"] == 3


def test_reserve_zero_writes_nothing():
    assert Registry._reserve({"nextNumber": 4}, 0) == ([], None)
    assert Registry._reserve({"nextNumber": 4}, -1) == ([], None)


def test_reserved_numbers_are_not_reused_by_allocate():
    numbers, update = Registry._reserve(None, 2)
    doc = {"nextNumber": update["nextNumber"]}
    mapping, _ = Registry._apply(doc, ["L_CAFE"])
    assert mapping["L_CAFE"] not in numbers


# ---------------------------------------------------------------------------
# allocate() — the transaction is the concurrency guarantee
# ---------------------------------------------------------------------------


class _FakeSnapshot:
    def __init__(self, data: dict | None):
        self._data = data
        self.exists = data is not None

    def to_dict(self) -> dict | None:
        return self._data


class _FakeTransaction:
    def __init__(self, store: dict):
        self.store = store
        self.writes: list[dict] = []

    def set(self, doc_ref, data, merge=False):  # noqa: ARG002 - mirrors the real signature
        self.writes.append(data)
        self.store["doc"] = data


class _FakeDocRef:
    def __init__(self, store: dict):
        self.store = store
        self.reads_in_transaction = 0

    async def get(self, transaction=None):
        assert transaction is not None, "registry read must happen inside the transaction"
        self.reads_in_transaction += 1
        # A real transaction serializes concurrent jobs; yield to make sure the
        # test's two coroutines actually interleave around the read.
        await asyncio.sleep(0)
        return _FakeSnapshot(self.store.get("doc"))


class _FakeDb:
    def __init__(self, store: dict):
        self.store = store
        self.doc_ref = _FakeDocRef(store)
        self.transactions: list[_FakeTransaction] = []

    def transaction(self) -> _FakeTransaction:
        txn = _FakeTransaction(self.store)
        self.transactions.append(txn)
        return txn


@pytest.fixture
def registry(monkeypatch):
    """A LocationRegistryService over a fake, in-memory doc.

    The real `async_transactional` needs a live Firestore backend, so it's stubbed
    with a decorator that serializes the wrapped read-modify-write behind a lock —
    the guarantee Firestore provides by aborting and retrying a transaction whose
    read set changed underneath it. What's under test is that the service does its
    read *and* its write inside that window.
    """
    lock = asyncio.Lock()

    def _serializing(fn):
        async def _wrapper(transaction, *args, **kwargs):
            async with lock:
                return await fn(transaction, *args, **kwargs)

        return _wrapper

    monkeypatch.setattr(firestore_module.firestore, "async_transactional", _serializing)

    service = object.__new__(Registry)
    store: dict = {}
    service.db = _FakeDb(store)
    monkeypatch.setattr(service, "_doc_ref", lambda series_id: service.db.doc_ref)
    service._store = store
    return service


@pytest.mark.asyncio
async def test_allocate_reads_and_writes_inside_one_transaction(registry):
    mapping = await registry.allocate("series-1", ["L_CAFE"])
    assert mapping == {"L_CAFE": 1}
    assert registry.db.doc_ref.reads_in_transaction == 1
    # The write went through the same transaction that did the read.
    assert registry.db.transactions[0].writes[0]["slugs"] == {"CAFE": 1}
    assert registry.db.transactions[0].writes[0]["nextNumber"] == 2


@pytest.mark.asyncio
async def test_allocate_persists_across_jobs_on_the_same_series(registry):
    first = await registry.allocate("series-1", ["L_CAFE", "L_BEDROOM"])
    second = await registry.allocate("series-1", ["L_ATTIC", "L_CAFE"])
    assert first["L_CAFE"] == second["L_CAFE"]
    assert second["L_ATTIC"] not in first.values()


@pytest.mark.asyncio
async def test_concurrent_jobs_on_one_series_never_share_a_number(registry):
    # Two parts of the same series submitting at once. Firestore serializes the
    # read-modify-write (the fake awaits inside get() so the coroutines interleave),
    # so the shared room collapses to one number and the distinct rooms don't collide.
    part_a, part_b = await asyncio.gather(
        registry.allocate("series-1", ["L_CAFE", "L_BEDROOM"]),
        registry.allocate("series-1", ["L_CAFE", "L_ATTIC"]),
    )
    assert part_a["L_CAFE"] == part_b["L_CAFE"]
    distinct = {part_a["L_BEDROOM"], part_b["L_ATTIC"]}
    assert len(distinct) == 2
    assert part_a["L_CAFE"] not in distinct


@pytest.mark.asyncio
async def test_allocate_without_series_returns_empty_map_and_touches_nothing(registry):
    assert await registry.allocate(None, ["L_CAFE"]) == {}
    assert await registry.allocate("", ["L_CAFE"]) == {}
    # Purely-numeric keys are not registry material either.
    assert await registry.allocate("series-1", ["1", "2"]) == {}
    assert registry.db.transactions == []


@pytest.mark.asyncio
async def test_reserve_climbs_and_never_reuses(registry):
    first = await registry.reserve("series-1", 2)
    second = await registry.reserve("series-1", 3)
    assert first == [1, 2]
    assert second == [3, 4, 5]
    assert registry._store["doc"]["nextNumber"] == 6


@pytest.mark.asyncio
async def test_reserve_reads_and_writes_inside_one_transaction(registry):
    await registry.reserve("series-1", 1)
    assert registry.db.doc_ref.reads_in_transaction == 1
    assert len(registry.db.transactions[0].writes) == 1


@pytest.mark.asyncio
async def test_parallel_reserves_never_overlap(registry):
    parts = await asyncio.gather(*(registry.reserve("series-1", 3) for _ in range(5)))
    flat = [n for part in parts for n in part]
    assert len(flat) == len(set(flat)) == 15
    assert registry._store["doc"]["nextNumber"] == 16


@pytest.mark.asyncio
async def test_reserve_and_allocate_in_parallel_never_share_a_number(registry):
    reserved, mapping = await asyncio.gather(
        registry.reserve("series-1", 3),
        registry.allocate("series-1", ["L_CAFE", "L_BEDROOM"]),
    )
    assert set(reserved).isdisjoint(mapping.values())


@pytest.mark.asyncio
async def test_reserve_without_series_or_count_touches_nothing(registry):
    assert await registry.reserve(None, 2) == []
    assert await registry.reserve("", 2) == []
    assert await registry.reserve("series-1", 0) == []
    assert registry.db.transactions == []

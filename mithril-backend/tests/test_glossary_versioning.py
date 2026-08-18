"""Glossary versioning + location alias table (#771 B2-a/B2-b).

The rename detection lives in the pure `_diff_location_glossary`, so it's tested
directly. `add_aliases` is tested through the same fake-transaction harness style
as `test_location_registry.py` — what matters there is the append-only rule and
that the read-modify-write happens inside one transaction.
"""

import asyncio

import pytest

from app.services import firestore as firestore_module
from app.services.firestore import LocationRegistryService as Registry
from app.services.firestore import _diff_location_glossary


def _loc(name: str, variants: list[tuple[str, str]]) -> dict:
    return {
        "name": name,
        "type": "LOCATION",
        "variants": [{"id": vid, "description": desc} for vid, desc in variants],
    }


# ---------------------------------------------------------------------------
# _diff_location_glossary
# ---------------------------------------------------------------------------


def test_no_change_produces_an_empty_diff():
    glossary = [_loc("Cafe", [("L_CAFE", "도심 카페")])]
    diff, aliases = _diff_location_glossary(glossary, glossary)
    assert diff == {"added": [], "removed": [], "renamed": []}
    assert aliases == {}


def test_first_ever_glossary_is_all_added():
    diff, aliases = _diff_location_glossary(None, [_loc("Cafe", [("L_CAFE", "도심 카페")])])
    assert diff["added"] == ["L_CAFE"]
    assert diff["removed"] == []
    assert aliases == {}


def test_only_location_entities_are_diffed():
    old = [{"name": "Elisa", "type": "CHARACTER", "variants": [{"id": "C_ELISA"}]}]
    new = [{"name": "Elisa", "type": "CHARACTER", "variants": [{"id": "C_ELISA_PRESENT"}]}]
    diff, aliases = _diff_location_glossary(old, new)
    assert diff == {"added": [], "removed": [], "renamed": []}
    assert aliases == {}


def test_same_entity_name_pairs_a_rename():
    old = [_loc("Cafe", [("L_CAFE", "도심 카페")])]
    new = [_loc("Cafe", [("L_COFFEE_SHOP", "완전히 다른 설명")])]
    diff, aliases = _diff_location_glossary(old, new)
    assert diff["renamed"] == [{"from": "L_CAFE", "to": "L_COFFEE_SHOP"}]
    # A rename is not also an add + a remove.
    assert diff["added"] == []
    assert diff["removed"] == []
    assert aliases == {"L_COFFEE_SHOP": "L_CAFE"}


def test_similar_description_pairs_a_rename_across_entity_names():
    old = [_loc("Cafe", [("L_CAFE", "도심의 작은 카페, 낮")])]
    new = [_loc("Coffee Shop", [("L_COFFEE_SHOP", "도심의 작은 카페, 낮 시간")])]
    diff, aliases = _diff_location_glossary(old, new)
    assert diff["renamed"] == [{"from": "L_CAFE", "to": "L_COFFEE_SHOP"}]
    assert aliases == {"L_COFFEE_SHOP": "L_CAFE"}


def test_unrelated_rooms_are_add_and_remove_not_a_rename():
    old = [_loc("Cafe", [("L_CAFE", "도심의 작은 카페")])]
    new = [_loc("Rooftop", [("L_ROOFTOP", "황궁 옥상, 밤")])]
    diff, aliases = _diff_location_glossary(old, new)
    assert diff == {"added": ["L_ROOFTOP"], "removed": ["L_CAFE"], "renamed": []}
    assert aliases == {}


def test_empty_descriptions_never_match_each_other():
    old = [_loc("Cafe", [("L_CAFE", "")])]
    new = [_loc("Rooftop", [("L_ROOFTOP", "")])]
    diff, aliases = _diff_location_glossary(old, new)
    assert diff["renamed"] == []
    assert aliases == {}


def test_multiple_variants_of_one_entity_pair_in_order():
    old = [_loc("Palace", [("L_PALACE_DAY", "낮"), ("L_PALACE_NIGHT", "밤")])]
    new = [_loc("Palace", [("L_IMPERIAL_DAY", "낮"), ("L_IMPERIAL_NIGHT", "밤")])]
    diff, aliases = _diff_location_glossary(old, new)
    assert aliases == {"L_IMPERIAL_DAY": "L_PALACE_DAY", "L_IMPERIAL_NIGHT": "L_PALACE_NIGHT"}
    assert diff["added"] == [] and diff["removed"] == []


def test_kept_ids_are_untouched_while_one_is_renamed():
    old = [_loc("Cafe", [("L_CAFE", "카페")]), _loc("Attic", [("L_ATTIC", "다락방")])]
    new = [_loc("Cafe", [("L_CAFE", "카페")]), _loc("Attic", [("L_LOFT", "다락방")])]
    diff, aliases = _diff_location_glossary(old, new)
    assert aliases == {"L_LOFT": "L_ATTIC"}
    assert diff["added"] == [] and diff["removed"] == []


# ---------------------------------------------------------------------------
# add_aliases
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
        self.store["doc"] = {**(self.store.get("doc") or {}), **data} if merge else data


class _FakeDocRef:
    def __init__(self, store: dict):
        self.store = store
        self.reads_in_transaction = 0

    async def get(self, transaction=None):
        assert transaction is not None, "alias read must happen inside the transaction"
        self.reads_in_transaction += 1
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
    """A LocationRegistryService over a fake, in-memory doc (see test_location_registry)."""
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
async def test_add_aliases_writes_normalized_pairs_in_one_transaction(registry):
    added = await registry.add_aliases("series-1", {"L_COFFEE-SHOP": "l_cafe"})
    assert added == 1
    assert registry.db.doc_ref.reads_in_transaction == 1
    assert registry.db.transactions[0].writes[0]["aliases"] == {"COFFEE_SHOP": "CAFE"}


@pytest.mark.asyncio
async def test_renamed_room_keeps_its_number(registry):
    before = await registry.allocate("series-1", ["L_CAFE"])
    await registry.add_aliases("series-1", {"L_COFFEE_SHOP": "L_CAFE"})
    after = await registry.allocate("series-1", ["L_COFFEE_SHOP"])
    assert after["L_COFFEE_SHOP"] == before["L_CAFE"]


@pytest.mark.asyncio
async def test_aliases_are_append_only(registry):
    await registry.add_aliases("series-1", {"L_COFFEE_SHOP": "L_CAFE"})
    # A later re-scout must not re-point an alias jobs have already numbered against.
    added = await registry.add_aliases("series-1", {"L_COFFEE_SHOP": "L_ATTIC"})
    assert added == 0
    assert registry._store["doc"]["aliases"] == {"COFFEE_SHOP": "CAFE"}


@pytest.mark.asyncio
async def test_chained_rename_points_at_the_canonical_root(registry):
    await registry.add_aliases("series-1", {"L_COFFEE_SHOP": "L_CAFE"})
    await registry.add_aliases("series-1", {"L_ESPRESSO_BAR": "L_COFFEE_SHOP"})
    assert registry._store["doc"]["aliases"]["ESPRESSO_BAR"] == "CAFE"


@pytest.mark.asyncio
async def test_add_aliases_no_ops_without_series_or_pairs(registry):
    assert await registry.add_aliases(None, {"L_A": "L_B"}) == 0
    assert await registry.add_aliases("series-1", {}) == 0
    # A pair that normalizes to itself is not an alias.
    assert await registry.add_aliases("series-1", {"L_CAFE": "cafe"}) == 0
    # Nothing added means nothing written, and the registry doc stays absent.
    assert all(not txn.writes for txn in registry.db.transactions)
    assert registry._store == {}

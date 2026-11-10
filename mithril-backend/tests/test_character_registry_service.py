"""CharacterRegistryService (#984): transactional resolve, seeding from series glossaries."""

import asyncio
from datetime import UTC, datetime

import pytest

from app.services import firestore as firestore_module
from app.services.firestore import CharacterRegistryService as Service


def char(name: str, ids: list[str], role: str = "main") -> dict:
    return {"type": "CHARACTER", "name": name, "role": role, "variants": [{"id": i} for i in ids]}


class _Snapshot:
    def __init__(self, data, doc_id=""):
        self._data = data
        self.exists = data is not None
        self.id = doc_id

    def to_dict(self):
        return self._data


class _Txn:
    def __init__(self, store):
        self.store = store
        self.writes: list[dict] = []

    def set(self, doc_ref, data, merge=False):  # noqa: ARG002
        self.writes.append(data)
        doc = self.store.setdefault("doc", {})
        for key, value in data.items():
            if isinstance(value, dict) and isinstance(doc.get(key), dict):
                doc[key].update(value)
            else:
                doc[key] = value


class _DocRef:
    def __init__(self, store):
        self.store = store
        self.txn_reads = 0

    async def get(self, transaction=None):
        if transaction is not None:
            self.txn_reads += 1
            await asyncio.sleep(0)
        doc = self.store.get("doc")
        return _Snapshot(None if doc is None else {k: (dict(v) if isinstance(v, dict) else v)
                                                   for k, v in doc.items()})


class _Query:
    def __init__(self, projects):
        self.projects = projects

    def where(self, *_args):
        return self

    async def stream(self):
        for pid, data in self.projects.items():
            yield _Snapshot(data, pid)


class _Db:
    def __init__(self, store, projects):
        self.doc_ref = _DocRef(store)
        self.store = store
        self.projects = projects
        self.transactions: list[_Txn] = []

    def transaction(self):
        txn = _Txn(self.store)
        self.transactions.append(txn)
        return txn

    def collection(self, name):
        assert name == "projects"
        return _Query(self.projects)


class _IdConverter:
    def __init__(self, glossaries):
        self.glossaries = glossaries
        self.read: list[str] = []

    async def get_data(self, project_id):
        self.read.append(project_id)
        glossary = self.glossaries.get(project_id)
        return None if glossary is None else {"glossary": glossary}


def make(monkeypatch, projects=None, glossaries=None, doc=None):
    lock = asyncio.Lock()

    def _serializing(fn):
        async def _wrapper(transaction, *args, **kwargs):
            async with lock:
                return await fn(transaction, *args, **kwargs)

        return _wrapper

    monkeypatch.setattr(firestore_module.firestore, "async_transactional", _serializing)
    store = {} if doc is None else {"doc": doc}
    service = object.__new__(Service)
    service.db = _Db(store, projects or {})
    monkeypatch.setattr(service, "_doc_ref", lambda _sid: service.db.doc_ref)
    converter = _IdConverter(glossaries or {})
    monkeypatch.setattr(firestore_module, "get_id_converter_service", lambda: converter)
    service.converter = converter
    return service


def at(day: int) -> dict:
    return {"createdAt": datetime(2026, 10, day, tzinfo=UTC)}


@pytest.mark.asyncio
async def test_no_series_does_nothing(monkeypatch):
    service = make(monkeypatch)
    rewrites, report = await service.resolve(None, "p1", [char("유라", ["C_YOORA_PRESENT"])])
    assert rewrites == {}
    assert report["joins"] == report["registered"] == []
    assert service.db.transactions == []


@pytest.mark.asyncio
async def test_register_then_hit_across_projects(monkeypatch):
    service = make(monkeypatch)
    first, _ = await service.resolve("s1", "p1", [char("유라", ["C_YURA_PRESENT"])])
    assert first == {}
    assert service.db.store["doc"]["names"] == {"유라": "YURA"}
    second, report = await service.resolve("s1", "p2", [char("유라", ["C_YOORA_TEEN"])])
    assert second == {"C_YOORA_TEEN": "C_YURA_TEEN"}
    assert report["joins"][0]["to"] == "YURA"


@pytest.mark.asyncio
async def test_read_and_write_share_one_transaction(monkeypatch):
    service = make(monkeypatch)
    await service.resolve("s1", "p1", [char("유라", ["C_YURA_PRESENT"])])
    assert service.db.doc_ref.txn_reads == 1
    assert len(service.db.transactions[0].writes) == 1


@pytest.mark.asyncio
async def test_known_names_write_nothing(monkeypatch):
    service = make(monkeypatch, doc={"names": {"유라": "YURA"}})
    await service.resolve("s1", "p2", [char("유라", ["C_YOORA_PRESENT"])])
    assert service.db.transactions[0].writes == []


@pytest.mark.asyncio
async def test_alias_and_split_honoured(monkeypatch):
    doc = {"names": {"이수완": "SUWAN", "민": "MIN"},
           "nameAliases": {"수완": "이수완"}, "nameSplits": {"p2": ["민"]}}
    service = make(monkeypatch, doc=doc)
    rewrites, _ = await service.resolve(
        "s1", "p2", [char("수완", ["C_SOOWAN_PRESENT"]), char("민", ["C_MIN_PRESENT"])])
    assert rewrites == {"C_SOOWAN_PRESENT": "C_SUWAN_PRESENT", "C_MIN_PRESENT": "C_MIN_2_PRESENT"}


@pytest.mark.asyncio
async def test_seed_folds_oldest_first_and_first_spelling_wins(monkeypatch):
    projects = {"new": at(9), "late": at(5), "early": at(1)}
    glossaries = {
        "early": [char("유라", ["C_YURA_PRESENT"])],
        "late": [char("유라", ["C_YOORA_PRESENT"]), char("민", ["C_MIN_PRESENT"])],
    }
    service = make(monkeypatch, projects=projects, glossaries=glossaries)
    rewrites, _ = await service.resolve("s1", "new", [char("유라", ["C_YOORA_PRESENT"])])
    assert rewrites == {"C_YOORA_PRESENT": "C_YURA_PRESENT"}
    assert service.converter.read == ["early", "late"]  # oldest first, current project excluded
    assert service.db.store["doc"]["names"] == {"유라": "YURA", "민": "MIN"}
    assert service.db.store["doc"]["seededFrom"] == "series-glossaries"


@pytest.mark.asyncio
async def test_seed_skipped_when_doc_exists(monkeypatch):
    service = make(monkeypatch, projects={"old": at(1)},
                   glossaries={"old": [char("유라", ["C_OLD_PRESENT"])]}, doc={"names": {"민": "MIN"}})
    await service.resolve("s1", "p2", [char("민", ["C_MIN_PRESENT"])])
    assert service.converter.read == []


@pytest.mark.asyncio
async def test_empty_series_seed_still_registers_current(monkeypatch):
    service = make(monkeypatch, projects={"p1": at(1)})  # only the current project
    await service.resolve("s1", "p1", [char("유라", ["C_YURA_PRESENT"])])
    assert service.db.store["doc"]["names"] == {"유라": "YURA"}
    assert "seededFrom" not in service.db.store["doc"]


@pytest.mark.asyncio
async def test_concurrent_resolves_never_share_a_name_part(monkeypatch):
    service = make(monkeypatch)
    a, b = await asyncio.gather(
        service.resolve("s1", "pa", [char("김민", ["C_MIN_PRESENT"])]),
        service.resolve("s1", "pb", [char("이민", ["C_MIN_PRESENT"])]),
    )
    names = service.db.store["doc"]["names"]
    assert sorted(names.values()) == ["MIN", "MIN_2"]
    assert a[0] == {} or b[0] == {}  # the first to commit keeps its spelling

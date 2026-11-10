"""PlaceRegistryService (#985): #984's transactional registry, for single-variant places."""

import asyncio
from datetime import UTC, datetime

import pytest

from app.services import firestore as firestore_module
from app.services.firestore import CharacterRegistryService, PlaceRegistryService
from tests.test_character_registry_service import _Db, _IdConverter


def place(name: str, ids: list[str]) -> dict:
    return {"type": "LOCATION", "name": name, "variants": [{"id": i} for i in ids]}


def char(name: str, ids: list[str]) -> dict:
    return {"type": "CHARACTER", "name": name, "role": "main", "variants": [{"id": i} for i in ids]}


def make(monkeypatch, projects=None, glossaries=None, doc=None):
    lock = asyncio.Lock()

    def _serializing(fn):
        async def _wrapper(transaction, *args, **kwargs):
            async with lock:
                return await fn(transaction, *args, **kwargs)

        return _wrapper

    monkeypatch.setattr(firestore_module.firestore, "async_transactional", _serializing)
    store = {} if doc is None else {"doc": doc}
    service = object.__new__(PlaceRegistryService)
    service.db = _Db(store, projects or {})
    monkeypatch.setattr(service, "_doc_ref", lambda _sid: service.db.doc_ref)
    converter = _IdConverter(glossaries or {})
    monkeypatch.setattr(firestore_module, "get_id_converter_service", lambda: converter)
    service.converter = converter
    return service


def at(day: int) -> dict:
    return {"createdAt": datetime(2026, 10, day, tzinfo=UTC)}


class _PathRecorder:
    def __init__(self):
        self.path: list[str] = []

    def collection(self, name):
        self.path.append(name)
        return self

    def document(self, name):
        self.path.append(name)
        return self


def test_doc_path_is_place_registry_not_location_numbers():
    service = object.__new__(PlaceRegistryService)
    service.db = _PathRecorder()
    service._doc_ref("s1")
    assert service.db.path == ["series", "s1", "placeRegistry", "map"]
    characters = object.__new__(CharacterRegistryService)
    characters.db = _PathRecorder()
    characters._doc_ref("s1")
    assert characters.db.path == ["series", "s1", "characterRegistry", "map"]


@pytest.mark.asyncio
async def test_no_series_does_nothing(monkeypatch):
    service = make(monkeypatch)
    rewrites, report = await service.resolve(None, "p1", [place("다낭 공항", ["L_DA_NANG_AIRPORT"])])
    assert rewrites == {}
    assert report["registered"] == []
    assert service.db.transactions == []


@pytest.mark.asyncio
async def test_register_then_hit_across_projects(monkeypatch):
    service = make(monkeypatch)
    first, _ = await service.resolve("s1", "p1", [place("다낭 공항", ["L_DANANG_AIRPORT_PRESENT"])])
    assert first == {}
    assert service.db.store["doc"]["names"] == {"다낭공항": "DANANG_AIRPORT_PRESENT"}
    second, report = await service.resolve("s1", "p2", [place("다낭 공항", ["L_DA_NANG_AIRPORT"])])
    assert second == {"L_DA_NANG_AIRPORT": "L_DANANG_AIRPORT_PRESENT"}
    assert report["joins"][0]["to"] == "DANANG_AIRPORT_PRESENT"


@pytest.mark.asyncio
async def test_characters_and_generic_and_multi_variant_never_written(monkeypatch):
    service = make(monkeypatch)
    entities = [
        char("유라", ["C_YURA_PRESENT"]),
        place("카페", ["L_CAFE"]),
        place("튜토리얼 타워", ["L_TUTORIAL_TOWER_F1", "L_TUTORIAL_TOWER_F2"]),
    ]
    rewrites, report = await service.resolve("s1", "p1", entities)
    assert rewrites == {}
    assert "doc" not in service.db.store
    assert {s["reason"] for s in report["skipped"]} == {"generic_place", "multi_variant"}


@pytest.mark.asyncio
async def test_alias_and_split_honoured(monkeypatch):
    doc = {"names": {"한시장": "HAN_MARKET", "해변": "BEACH"},
           "nameAliases": {"한시시장": "한시장"}, "nameSplits": {"p2": ["리조트해변"]}}
    service = make(monkeypatch, doc=doc)
    rewrites, _ = await service.resolve(
        "s1", "p2", [place("한시시장", ["L_HANSI_MARKET"]), place("리조트 해변", ["L_BEACH"])])
    assert rewrites == {"L_HANSI_MARKET": "L_HAN_MARKET", "L_BEACH": "L_BEACH_2"}
    assert service.db.store["doc"]["names"]["리조트해변#p2"] == "BEACH_2"


@pytest.mark.asyncio
async def test_seed_folds_oldest_first_and_first_slug_wins(monkeypatch):
    projects = {"new": at(9), "late": at(5), "early": at(1)}
    glossaries = {
        "early": [place("핑크 성당", ["L_PINK_CATHEDRAL"])],
        "late": [place("핑크 성당", ["L_PINK_CHURCH_PRESENT"]), place("수완의 집", ["L_SUWAN_HOUSE"])],
    }
    service = make(monkeypatch, projects=projects, glossaries=glossaries)
    rewrites, _ = await service.resolve("s1", "new", [place("핑크 성당", ["L_PINKCATHEDRAL_PRESENT"])])
    assert rewrites == {"L_PINKCATHEDRAL_PRESENT": "L_PINK_CATHEDRAL"}
    assert service.converter.read == ["early", "late"]
    assert service.db.store["doc"]["names"] == {"핑크성당": "PINK_CATHEDRAL", "수완의집": "SUWAN_HOUSE"}
    assert service.db.store["doc"]["seededFrom"] == "series-glossaries"


@pytest.mark.asyncio
async def test_seed_skipped_when_doc_exists(monkeypatch):
    service = make(monkeypatch, projects={"old": at(1)},
                   glossaries={"old": [place("수완의 집", ["L_OLD"])]},
                   doc={"names": {"수완의집": "SUWAN_HOUSE"}})
    await service.resolve("s1", "p2", [place("수완의 집", ["L_SUWAN_HOUSE"])])
    assert service.converter.read == []


@pytest.mark.asyncio
async def test_concurrent_resolves_never_share_a_slug(monkeypatch):
    service = make(monkeypatch)
    a, b = await asyncio.gather(
        service.resolve("s1", "pa", [place("다낭 카페", ["L_CAFE_PRESENT"])]),
        service.resolve("s1", "pb", [place("서울 카페", ["L_CAFE_PRESENT"])]),
    )
    names = service.db.store["doc"]["names"]
    assert sorted(names.values()) == ["CAFE_PRESENT", "CAFE_PRESENT_2"]
    assert a[0] == {} or b[0] == {}
